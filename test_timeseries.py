"""TimescaleDB upgrades, row policies, UTC reporting and usage identities."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from threading import Barrier
import unittest
from unittest.mock import patch

import psycopg
from psycopg import sql

from calder import operations, storage, telemetry, usage
from calder.testing import workspace


def charge(status="ok", cost=0.02, tokens=10):
    return dict(role="writer", profile="local", model="demo", prompt=6, completion=4,
                total=tokens, cost_usd=cost, status=status, ms=25)


class TimeSeriesTests(unittest.TestCase):
    def setUp(self):
        self.schema = self.enterContext(workspace())
        self.owner = operations.Owner("alice", self.schema)
        self.today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    def test_pgvector_only_database_reports_unready_before_creating_tables(self):
        with patch.object(storage, "_pool_for_app") as pool:
            db = pool.return_value.connection.return_value.__enter__.return_value
            db.execute.return_value = [("vector",)]
            with self.assertRaisesRegex(ValueError, "timescaledb, vectorscale.*upgrade"):
                with storage.connect(self.schema):
                    self.fail("Missing extensions must prevent startup")
            with self.assertLogs(storage.__name__, level="ERROR") as details:
                self.assertFalse(storage.health(self.schema))
                self.assertFalse(operations.healthy(self.schema))
            self.assertIn("upgrade instructions", details.output[0])
            for statement in db.execute.call_args_list:
                self.assertEqual(statement.args[0], "SELECT extname FROM pg_extension")

    def test_populated_upgrade_keeps_rows_keys_utc_and_scope(self):
        # Recreate the preceding public release in an isolated schema.
        with storage._pool_for_app().connection() as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
            db.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(self.schema)))
            db.execute("""CREATE TABLE schema_migrations (
                version text PRIMARY KEY, checksum text NOT NULL, applied timestamptz DEFAULT now())""")
            migrations = Path(storage.__file__).parent / "migrations"
            for path in sorted(migrations.glob("00[1-4]_*.sql")):
                script = path.read_text(encoding="utf8")
                db.execute(script)
                db.execute("INSERT INTO schema_migrations(version, checksum) VALUES (%s,%s)",
                           (path.name, sha256(script.encode()).hexdigest()))
            db.execute("SELECT set_config('calder.service','yes',true)")
            for name, stamp in (("alice", "2026-01-01T00:30:00+01:00"), ("bob", "2025-01-01T12:00:00Z")):
                db.execute("""INSERT INTO calder_activity(owner, project, id, created)
                              VALUES (%s,'atlas',%s,%s)""", (name, name, stamp))
                usage.save(db, name, "atlas", "team", "same", stamp, [charge()])
        with storage.connect(self.schema, owner=self.owner) as db:
            chunks = dict(db.execute("""SELECT hypertable_name, num_chunks
                FROM timescaledb_information.hypertables WHERE hypertable_schema = current_schema()
                AND hypertable_name IN ('calder_activity','calder_usage')"""))
            self.assertEqual(chunks, {"calder_activity": 2, "calder_usage": 2})
            for table in ("calder_activity", "calder_usage", "activity_identity", "usage_identity"):
                rows = db.execute(sql.SQL("SELECT owner FROM {}").format(sql.Identifier(table))).fetchall()
                self.assertEqual(rows, [("alice",)])
            expected = datetime(2025, 12, 31, 23, 30, tzinfo=timezone.utc)
            self.assertEqual(db.execute("SELECT created FROM calder_activity").fetchone(), (expected,))
            self.assertEqual(db.execute("SELECT created FROM calder_usage").fetchone(), (expected,))
            with self.assertRaises(psycopg.errors.UniqueViolation), db.transaction():
                usage.save(db, self.owner, "atlas", "team", "same", "2027-01-01", [charge()])
            with self.assertRaises(psycopg.errors.UniqueViolation), db.transaction():
                db.execute("""INSERT INTO calder_activity(owner,project,id,created)
                              VALUES ('alice','atlas','alice','2027-01-01')""")
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                usage.save(db, "bob", "atlas", "team", "other", "2027-01-01", [charge()])
        with storage.connect(self.schema, owner="bob") as db:
            self.assertEqual(db.execute("SELECT id FROM calder_activity").fetchall(), [("bob",)])
            self.assertEqual(db.execute("SELECT owner FROM calder_usage").fetchall(), [("bob",)])

    def test_two_workers_cannot_charge_one_ordinal_in_different_chunks(self):
        start = Barrier(2, timeout=15)

        def bill(timestamp):
            try:
                with storage.connect(self.schema, owner=self.owner) as db:
                    start.wait()
                    usage.save(db, self.owner, "atlas", "team", "same-run", timestamp, [charge()])
                return "recorded"
            except psycopg.errors.UniqueViolation:
                return "duplicate"

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(bill, (self.today, self.today - timedelta(days=10))))
        self.assertCountEqual(results, ["recorded", "duplicate"])
        with storage.connect(self.schema, owner=self.owner) as db:
            ledger = usage.history(db, self.owner, "atlas")
            self.assertEqual((ledger["calls"], ledger["known_usd"]), (1, 0.02))

    def test_monitor_buckets_are_utc_and_resumed_team_is_one_run(self):
        yesterday = (self.today - timedelta(minutes=30)).astimezone(timezone(timedelta(hours=2)))
        with storage.connect(self.schema, owner=self.owner) as db:
            db.execute("SET LOCAL TIME ZONE 'America/New_York'")
            db.execute("""INSERT INTO calder_activity(owner,project,id,created,engine,status,ms,first_ms)
                SELECT 'alice','atlas',n::text,%s,'team',CASE WHEN n=20 THEN 'limited' ELSE 'ok' END,
                       n, CASE WHEN n<=2 THEN n END FROM generate_series(1,20) n""", (yesterday,))
            usage.save(db, self.owner, "atlas", "team", "resumed", yesterday, [charge()])
            usage.save(db, self.owner, "atlas", "team", "resumed", self.today,
                       [charge("error", None, None)], first=1)
            usage.save(db, self.owner, "other", "team", "resumed", self.today, [charge()])
            result = telemetry.report(db, self.owner, "atlas", 7)
            self.assertEqual(result["summary"], dict(count=20, failures=1, p95=19, first=1.5))
            self.assertEqual(result["outcomes"], dict(limited=1, ok=19))
            self.assertEqual(len(result["series"]), 7)
            empty, prior, today = result["series"][-3:]
            self.assertEqual((empty["calls"], empty["count"], empty["p95"]), (0, 0, None))
            self.assertEqual((prior["count"], prior["p95"], prior["known"]), (20, 19, 0.02))
            self.assertEqual((today["calls"], today["errors"], today["unpriced"]), (1, 1, 1))
            self.assertEqual(result["engines"][0]["tokens"], 10)
            self.assertEqual(result["model_errors"][0]["created"], self.today.isoformat())
            self.assertEqual(result["failures"][0]["id"], "20")
            ledger = usage.history(db, self.owner, "atlas")
            self.assertEqual((ledger["runs"], ledger["calls"], ledger["known_usd"]), (1, 2, 0.02))
            self.assertIsNone(ledger["cost_usd"])
            self.assertIsNone(ledger["total"])
            self.assertEqual(ledger["recent"][0]["calls"], 2)
            self.assertEqual(ledger["recent"][0]["created"], self.today.isoformat())
            json.dumps((result, ledger), allow_nan=False)

    def test_retention_removes_only_selected_rows_and_their_keys(self):
        old = self.today - timedelta(days=60)
        with storage.connect(self.schema, owner=self.owner) as db:
            for key, created in (("old", old), ("new", self.today)):
                db.execute("""INSERT INTO calder_activity(owner,project,id,created)
                              VALUES ('alice','atlas',%s,%s)""", (key, created))
                usage.save(db, self.owner, "atlas", "team", key, created, [charge()])
            plan = operations._history(db, self.owner, "atlas", 30, None)
            for table in ("calder_activity", "calder_usage"):
                self.assertEqual(plan["counts"][table], 1)
            operations._history(db, self.owner, "atlas", 30, plan["token"])
            for table, key in (("activity_identity", "id"), ("usage_identity", "run"),
                               ("calder_activity", "id"), ("calder_usage", "run")):
                query = sql.SQL("SELECT {} FROM {}").format(sql.Identifier(key), sql.Identifier(table))
                self.assertEqual(db.execute(query).fetchall(), [("new",)])

    def test_full_period_counts_precede_bounded_detail_queries(self):
        with storage.connect(self.schema, owner=self.owner) as db:
            db.execute("""INSERT INTO calder_activity(owner,project,id,created,engine,status,ms)
                SELECT 'alice','atlas',n::text,%s,'team','failed',n FROM generate_series(1,65) n""",
                       (self.today,))
            usage.save(db, self.owner, "atlas", "team", "errors", self.today, [charge("error")] * 35)
            result = telemetry.report(db, self.owner, "atlas", 1)
            self.assertEqual((result["summary"]["failures"], result["usage"]["errors"]), (65, 35))
            self.assertEqual([len(result[k]) for k in ("recent", "failures", "model_errors")], [50, 30, 30])
