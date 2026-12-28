"""Exercise pool reuse, isolation, migrations, cache keys and handler rollback."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import psycopg
from psycopg.rows import dict_row

from calder import storage
from calder.testing import workspace


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.schema = self.enterContext(workspace())

    def test_first_checkout_is_safe_during_parallel_startup(self):
        def start(_):
            with storage.connect(self.schema) as db:
                return db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
        with ThreadPoolExecutor(max_workers=6) as pool:
            actual = list(pool.map(start, range(6)))
        versions = [(p.name,) for p in sorted((storage._ROOT / "migrations").glob("*.sql"))]
        self.assertGreaterEqual(len(versions), 4)
        self.assertEqual(actual, [versions] * 6)

    def test_session_state_cannot_leak_between_checkouts(self):
        # One backend for all requests forces the pool to reuse it.
        from psycopg_pool import ConnectionPool
        base = storage._pool_for_app()
        with ConnectionPool(base.conninfo, kwargs=base.kwargs, min_size=1, max_size=1) as pool, \
                patch.object(storage, "_pool_for_app", return_value=pool):
            with storage.connect(self.schema, owner="alice") as db:
                db.execute('INSERT INTO cases VALUES (%s,%s,0,%s)', ("alice", "invoiceiq", "{}"))
                db.row_factory = dict_row
                db.commit()
                self.assertEqual(db.execute('SELECT "user" FROM cases').fetchone(), {"user": "alice"})
            self.assertIsNone(storage.current())
            with storage.connect(self.schema, owner="bob") as db:
                self.assertEqual(db.execute("SELECT count(*) FROM cases").fetchone(), (0,))
                with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                    db.execute('INSERT INTO cases VALUES (%s,%s,1,%s)', ("alice", "bidforge", "{}"))
            with storage.connect(self.schema) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM cases").fetchone(), (1,))

    def test_schema_boundaries_and_rollback(self):
        with self.assertRaises(RuntimeError), storage.connect(self.schema, owner="one") as db:
            db.execute("INSERT INTO cases VALUES ('one','bidforge',0,'{}')")
            raise RuntimeError("abort")
        with storage.connect(self.schema) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM cases").fetchone(), (0,))
        for name in ("public", "pg_catalog", "../demo", "a;b", "information_schema"):
            with self.assertRaises(ValueError):
                storage.schema_name(name)
        with self.assertRaises(ValueError):
            storage.drop_test_schema("workspace")

    def test_real_cache_isolated_by_owner_product_state_and_revision(self):
        build = Mock(side_effect=lambda: {"index": build.call_count})

        def read(owner="one", product="invoiceiq", revision=0, value="a"):
            return storage.cached_state(self.schema, owner, product, revision, {"key": value}, build)["index"]

        self.assertEqual([read(), read(), read("two"), read(product="bidforge"),
                          read(revision=1), read(value="b")], [1, 1, 2, 3, 4, 5])
        self.assertTrue(storage.health(self.schema))
