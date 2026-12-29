"""One-way, verified import of a stopped Calder installation into a fresh schema."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct

from psycopg import sql
from . import storage


def _vector(value):
    if isinstance(value, bytes):
        values = struct.unpack(f"<{len(value) // 4}f", value)
    else:
        values = json.loads(value)
    return json.dumps(values, allow_nan=False, separators=(",", ":"))


def _fingerprint(row, names):
    """Compare all fields including binary payloads and pgvector float32 coordinates."""
    digest = sha256()
    for field, value in zip(names, row):
        if field == "vector" and value is not None:
            coords = json.loads(value)
            value = struct.pack(f"<{len(coords)}f", *coords)
        data = value if isinstance(value, bytes) else repr(value).encode()
        if isinstance(value, datetime):
            data = value.astimezone(timezone.utc).isoformat().encode()
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.digest()


def _org_map(account_source, account_schema):
    if not account_source:
        return {}
    path = Path(account_source).resolve(strict=True)
    schema = storage.schema_name(account_schema)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as accounts:
        def scope(name, org):
            return "org:" + sha256((str(name) + "\0" + org).encode()).hexdigest()
        return {scope(path, org): scope(schema, org)
                for org, in accounts.execute("SELECT DISTINCT org FROM ops_accounts")}


def _copy(source, target, table, groups):
    # Table and column names are checked against the migrated destination.
    columns = [r[1] for r in source.execute(f'PRAGMA table_info("{table}")')]
    expected = [r[0] for r in target.execute(
        """SELECT column_name FROM information_schema.columns
           WHERE table_schema=current_schema() AND table_name=%s
             AND is_generated='NEVER' ORDER BY ordinal_position""", (table,))]
    sequenced = table in {"ops_jobs", "hotel_proposals"}
    if (columns + (["seq"] if sequenced else [])) != expected:
        raise ValueError(f"Unexpected legacy columns in {table}. Import cancelled.")
    order = " ORDER BY rowid" if sequenced else ""
    if sequenced:
        columns.append("seq")
    names = sql.SQL(",").join(map(sql.Identifier, columns))
    projection = sql.SQL("{} FROM {}").format(names, sql.Identifier(table))
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table), names, sql.SQL(",").join(sql.Placeholder() for _ in columns))
    checks = Counter()
    batch = []
    next_sequence = 1
    with target.cursor() as cursor:
        for row in source.execute(f'SELECT * FROM "{table}"' + order):
            values = list(row)
            if sequenced:
                values.append(next_sequence)
                next_sequence += 1
            for i, column in enumerate(columns):
                if column == "created" and table in {"calder_activity", "calder_usage"}:
                    stamp = datetime.fromisoformat(values[i])
                    values[i] = (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
                if column == "vector":
                    values[i] = _vector(values[i])
                if column == "owner" and table.startswith("hotel_") and str(values[i]).startswith("org:"):
                    if values[i] not in groups:
                        raise ValueError("Supply the original account file and destination account schema.")
                    values[i] = groups[values[i]]
            checks[_fingerprint(values, columns)] += 1
            batch.append(values)
            if len(batch) == 256:
                cursor.executemany(statement, batch)
                batch.clear()
        if batch:
            cursor.executemany(statement, batch)
    rows = sum(checks.values())
    for row in target.execute(sql.SQL("SELECT ") + projection):
        checks[_fingerprint(row, columns)] -= 1
    if any(checks.values()):
        raise ValueError(f"Content mismatch in {table}. Import cancelled.")
    identity = {"ops_audit": "id", "calder_memory_journal": "seq"}.get(table)
    if sequenced:
        identity = "seq"
    if identity and rows:
        # RESTART is transactional, including when the rehearsal is rolled back.
        next_value = target.execute(sql.SQL("SELECT max({}) + 1 FROM {}")
                                    .format(sql.Identifier(identity), sql.Identifier(table))).fetchone()[0]
        target.execute(sql.SQL("ALTER TABLE {} ALTER COLUMN {} RESTART WITH {}")
                       .format(sql.Identifier(table), sql.Identifier(identity), sql.Literal(next_value)))
    return rows


def transfer(path, schema, *, apply=False, account_source=None, account_schema=None):
    """Keep the source read-only and commit only after every record matches."""
    path = Path(path).resolve(strict=True)
    if not path.is_file() or bool(account_source) != bool(account_schema):
        raise ValueError("Select a file and provide both account options together.")
    groups = _org_map(account_source, account_schema)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("PRAGMA query_only=ON")
        source.execute("PRAGMA trusted_schema=OFF")
        source.execute("BEGIN")
        if source.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("Legacy database integrity check failed.")
        tables = [row[0] for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        if not tables:
            raise ValueError("No legacy records found.")
        with storage.connect(schema) as db, db.transaction(force_rollback=not apply):
            storage.lock(db, "legacy import")
            available = [r[0] for r in db.execute(
                """SELECT tablename FROM pg_tables WHERE schemaname=current_schema()
                   AND tablename <> 'schema_migrations' ORDER BY tablename""")]
            if set(tables) - (set(available) - {'usage_identity', 'activity_identity', 'library_sources'}):
                raise ValueError("Unrecognized source tables. No records imported.")
            # Prevent a concurrent first write between the empty check and verification.
            db.execute(sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(
                sql.SQL(",").join(map(sql.Identifier, available))))
            for table in available:
                if db.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(table))).fetchone():
                    raise ValueError("Destination contains records. Use a fresh workspace.")
            return {name: _copy(source, db, name, groups) for name in tables}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--schema", required=True)
    parser.add_argument("--account-source", type=Path)
    parser.add_argument("--account-schema")
    parser.add_argument("--apply", action="store_true", help="Commit the verified import. Default is a rehearsal.")
    args = parser.parse_args()
    result = transfer(args.source, args.schema, apply=args.apply,
                      account_source=args.account_source, account_schema=args.account_schema)
    print(f"{args.schema}: {sum(result.values())} records verified in {len(result)} tables. "
          + ("Committed." if args.apply else "Rehearsal rolled back."))


if __name__ == "__main__":
    main()
