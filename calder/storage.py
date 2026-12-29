"""PostgreSQL workspace pools, ordered migrations and Redis coordination."""
import atexit
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
from threading import RLock

from dotenv import dotenv_values
import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool
import redis

_ROOT = Path(__file__).resolve().parent
_ENV = dotenv_values(_ROOT.parent / ".env", interpolate=False)
_current = ContextVar("connection", default=None)
_ready = set()
_guard = RLock()
_pool = None


def _get(key, default=None):
    return os.environ.get(key, _ENV.get(key, default))


def schema_name(value):
    name = str(value)
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name) or name in {
        "public", "information_schema"
    } or name.startswith("pg_"):
        raise ValueError("Choose a lowercase workspace name, starting with a letter.")
    return name


def database(default="workspace"):
    return schema_name(_get("CALDER_WORKSPACE", default))


def _pool_for_app():
    global _pool
    with _guard:
        if _pool is None:
            url = _get("CALDER_DATABASE_URL")
            params = {} if url else dict(
                host=_get("CALDER_PG_HOST", "127.0.0.1"),
                port=int(_get("CALDER_PG_PORT", 55432)),
                dbname="calder", user="calder_app", password=_get("CALDER_DB_PASSWORD"))
            _pool = ConnectionPool(
                url or "", kwargs=dict(**params, connect_timeout=4, prepare_threshold=None,
                                       application_name="calder"),
                min_size=1, max_size=int(_get("CALDER_POOL_SIZE", 16)),
                timeout=8, max_waiting=64, open=True,
                check=ConnectionPool.check_connection)
            atexit.register(_pool.close)
        return _pool


@lru_cache(maxsize=1)
def redis_client():
    opts = dict(socket_timeout=2, socket_connect_timeout=2, decode_responses=True)
    if url := _get("CALDER_REDIS_URL"):
        return redis.Redis.from_url(url, **opts)
    return redis.Redis(host=_get("CALDER_REDIS_HOST", "127.0.0.1"),
                       port=int(_get("CALDER_REDIS_PORT", 56379)),
                       password=_get("CALDER_REDIS_PASSWORD"), **opts)


def current():
    return _current.get()


def lock(db, *keys):
    """Serialize an aggregate, including competing first inserts, until commit."""
    key = json.dumps(keys, separators=(",", ":"), ensure_ascii=True)
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || %s, 0))", (key,))


class MissingExtensions(ValueError):
    """This database needs the TimescaleDB stack before migrations can run."""


def _migrate(db, schema):
    with db.transaction():
        extensions = {row[0] for row in db.execute("SELECT extname FROM pg_extension")}
        missing = {"timescaledb", "vector", "vectorscale"} - extensions
        if missing:
            raise MissingExtensions(
                "Missing PostgreSQL extensions: " + ", ".join(sorted(missing))
                + ". Follow the database upgrade instructions in README.md.")
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))", (schema,))
        db.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        db.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(schema)))
        db.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version text PRIMARY KEY, checksum text NOT NULL, applied timestamptz DEFAULT now())""")
        applied = dict(db.execute("SELECT version, checksum FROM schema_migrations"))
        files = sorted((_ROOT / "migrations").glob("[0-9][0-9][0-9]_*.sql"))
        if not files or set(applied) - {p.name for p in files}:
            raise RuntimeError("Missing migration files for this workspace.")
        for path in files:
            script = path.read_text(encoding="utf8")
            digest = sha256(script.encode()).hexdigest()
            if path.name in applied:
                if applied[path.name] != digest:
                    raise RuntimeError("Changed migration " + path.name)
                continue
            db.execute(script)
            db.execute("INSERT INTO schema_migrations(version,checksum) VALUES (%s,%s)",
                       (path.name, digest))


@contextmanager
def connect(database, *, owner=None):
    """Bind one schema and tenant for the entire checkout, including explicit commits.

    Internal services and maintenance intentionally omit owner. Browser requests
    bind the authenticated owner. Reset session state before reuse by the pool.
    """
    schema = schema_name(database)
    pool = _pool_for_app()
    with pool.connection() as db:
        if schema not in _ready:
            _migrate(db, schema)
            _ready.add(schema)
        token = _current.set(db)
        try:
            db.execute("SET TIME ZONE 'UTC'")
            db.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
            db.execute("""SELECT set_config('calder.owner', %s, false),
                                 set_config('calder.service', %s, false)""",
                       (str(owner) if owner is not None else "", "yes" if owner is None else "no"))
            db.commit()
            yield db
            db.commit()
        finally:
            _current.reset(token)
            if not db.closed:
                db.row_factory = psycopg.rows.tuple_row
                db.rollback()
                db.execute("RESET ALL")
                db.commit()


def drop_test_schema(database):
    if not re.fullmatch(r"test_[0-9a-f]{32}", database):
        raise ValueError("Only isolated test schemas can be removed.")
    with _pool_for_app().connection() as db:
        db.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(database)))
    _ready.discard(database)


def health(database):
    try:
        with connect(database) as db:
            ready = db.execute("""SELECT current_schema(), vector_dims('[1]'::vector),
                (SELECT count(*) FROM timescaledb_information.hypertables
                 WHERE hypertable_schema=current_schema() AND hypertable_name IN ('calder_activity','calder_usage')),
                EXISTS (SELECT 1 FROM pg_am WHERE amname='diskann')""").fetchone()
        return ready == (database, 1, 2, True) and bool(redis_client().ping())
    except MissingExtensions as exc:
        logging.getLogger(__name__).error("%s", exc)
        return False
    except (OSError, ValueError, psycopg.Error, redis.RedisError):
        return False


def cached_state(database, owner, product, revision, snapshot, build):
    """Cache derived, read-only case views. The authoritative revision comes from PG."""
    key = sha256(json.dumps([database, str(owner), product, revision, snapshot],
                            separators=(",", ":"), sort_keys=True).encode()).hexdigest()
    key = "calder:case:v1:" + key
    cache = redis_client()
    value = cache.get(key)
    if value is not None:
        return json.loads(value)
    payload = json.dumps(build(), allow_nan=False)
    cache.set(key, payload, ex=120)
    return json.loads(payload)
