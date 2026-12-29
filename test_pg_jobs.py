"""Exercise competing schedulers using isolated schemas and real database locks."""
from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier
import unittest
from unittest.mock import patch

from calder import operations, storage, teams, worker
from calder.testing import workspace


class PostgreSQLQueueTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CALDER_ACCOUNTS=""))
        self.database = self.enterContext(workspace())
        self.owner = operations.Owner("private", self.database)

    def submit(self, index):
        return operations.handle(self.owner, dict(action="enqueue", project="atlas",
            key=f"investigation-{index}", question="When is the order due?"))["id"]

    def test_locked_oldest_job_does_not_block_other_work(self):
        first, second = self.submit(1), self.submit(2)
        with storage.connect(self.database) as busy:
            busy.execute("SELECT id FROM ops_jobs WHERE id=%s FOR UPDATE", (first,))
            with storage.connect(self.database) as available:
                available.execute("SET LOCAL lock_timeout = '1s'")
                job = worker.claim(available, "next", ["atlas"])
                self.assertEqual(job["id"], second)
        with storage.connect(self.database) as available:
            self.assertEqual(worker.claim(available, "later", ["atlas"])["id"], first)

    def test_concurrent_claims_are_unique_and_lease_is_committed(self):
        expected = {self.submit(i) for i in range(12)}
        ready = Barrier(4, timeout=10)

        def consume(index):
            claimed = []
            with storage.connect(self.database) as db:
                ready.wait()
                while job := worker.claim(db, f"worker-{index}", ["atlas"]):
                    claimed.append(job["id"])
                    self.assertTrue(worker.finish(db, job, {"answer": "Done"}))
            return claimed

        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = [key for batch in pool.map(consume, range(4)) for key in batch]
        self.assertCountEqual(ids, expected)
        with storage.connect(self.database, owner=self.owner) as db:
            self.assertEqual(db.execute(
                "SELECT count(*) FROM ops_jobs WHERE state='completed' AND attempts=1"
            ).fetchone()[0], len(expected))

    def test_redis_election_and_postgres_team_fences(self):
        with storage.connect(self.database, owner=self.owner) as db:
            db.execute("""INSERT INTO calder_team_runs(owner, project, id, updated, status, wake)
                VALUES (%s, 'atlas', 'first', '2026-01-01', 'ready', 0),
                       (%s, 'atlas', 'second', '2026-01-02', 'ready', 0)""",
                (self.owner, self.owner))
        with storage.redis_client().lock(f"calder:{self.database}:scheduler", timeout=10):
            self.assertIsNone(teams._poll(self.database))
        with storage.connect(self.database) as busy:
            busy.execute("SELECT id FROM calder_team_runs WHERE id='first' FOR UPDATE")
            with storage.connect(self.database) as available:
                available.execute("SET LOCAL lock_timeout = '1s'")
                self.assertEqual(teams.claim(available)[2], "second")
        self.assertEqual(teams._poll(self.database)[2], "first")
        self.assertIsNone(teams._poll(self.database))


if __name__ == "__main__":
    unittest.main()
