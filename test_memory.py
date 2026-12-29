"""Isolated tests for the append-only Calder memory store."""

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import psycopg

from calder import storage
from calder.testing import workspace
from calder.memory import Memory


class MemoryTests(unittest.TestCase):
    def setUp(self):
        database = self.enterContext(workspace())
        self.db = self.enterContext(storage.connect(database))
        self.book = Memory(self.db, "tenant-a", "hotel")

    def test_scope_isolates_reads_writes_counts_and_retirement(self):
        foreign_owner = Memory(self.db, "tenant-b", "hotel")
        foreign_project = Memory(self.db, "tenant-a", "restaurant")
        spaces = [self.book, foreign_owner, foreign_project]
        entries = [m.remember("semantic", f"invoice review {i}", "PO-007", "policy")
                   for i, m in enumerate(spaces)]
        for i, m in enumerate(spaces):
            self.assertEqual(m.recent(), [entries[i]])
            self.assertEqual(m.stats(), {"semantic": 1, "episodic": 0, "procedural": 0})
            self.assertEqual([hit["id"] for hit in m.recall("invoice")], [entries[i]["id"]])
            self.assertFalse(m.forget(entries[(i+1) % len(spaces)]["id"]))
        self.assertTrue(foreign_owner.forget(entries[1]["id"]))
        self.assertEqual(foreign_owner.recent(), [])
        self.assertEqual(self.book.recent(), [entries[0]])
        self.assertEqual(foreign_project.recent(), [entries[2]])

    def test_corrections_preserve_history_without_revealing_stale_versions(self):
        old = self.book.remember("semantic", "Original contract", "RFP p4", "rate")
        current = self.book.remember("semantic", "New contract", "Signed supplement", "rate")
        other = self.book.remember("procedural", "Check contract first", "Review manual", "rate")
        self.assertEqual((current["version"], current["previous_id"]), (2, old["id"]))
        self.assertEqual((other["version"], other["previous_id"]), (1, None))
        self.assertEqual(self.book.recent(kind="semantic"), [current])
        self.assertEqual(self.book.recall("original"), [])
        self.assertFalse(self.book.forget(old["id"]))
        self.assertTrue(self.book.forget(current["id"]))
        self.assertFalse(self.book.forget(current["id"]))
        self.assertEqual(self.book.recent(), [other])
        self.assertEqual(self.book.recall("contract", kind="semantic"), [])
        self.assertEqual(self.book.stats()["semantic"], 0)
        restored = self.book.remember("semantic", "Restored contract", "RFP p5", "rate")
        journal = self.db.execute(
            "SELECT id, version, operation, body, previous_id FROM calder_memory_journal "
            "WHERE kind='semantic' ORDER BY version").fetchall()
        self.assertEqual([row[2] for row in journal], ["remember", "remember", "forget", "remember"])
        self.assertEqual([row[1] for row in journal], [1, 2, 3, 4])
        self.assertEqual([row[3] for row in journal], ["Original contract", "New contract", None, "Restored contract"])
        self.assertEqual([row[4] for row in journal[1:]], [row[0] for row in journal[:-1]])
        self.assertEqual(restored["version"], 4)
        self.assertEqual(self.book.recent(kind="semantic"), [restored])

    def test_generated_keys_and_utc_provenance_round_trip(self):
        self.db.row_factory = psycopg.rows.dict_row
        first = self.book.remember("episodic", "One event\nTwo lines", "CASE/7")
        second = self.book.remember("episodic", "One event\nTwo lines")
        self.assertNotEqual(first["key"], second["key"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(datetime.fromisoformat(first["created"]).utcoffset(), timedelta(0))
        self.assertEqual(first["source"], "CASE/7")
        self.assertEqual(second["source"], "")
        first["text"] = "Mutated a returned dict"
        self.assertEqual(self.book.recent(1), [second])
        self.assertEqual(self.book.recent()[1]["text"], "One event\nTwo lines")
        self.assertIs(self.db.row_factory, psycopg.rows.dict_row)
        results = self.book.recall("event")
        self.assertEqual(json.loads(json.dumps(results, allow_nan=False)), results)

    def test_retrieval_uses_existing_corpus_not_just_recent_entries(self):
        target = self.book.remember("procedural", "Inspect the warranty seal", "manual §8")
        for n in range(125):
            self.book.remember("episodic", f"Shift {n} completed")
        self.assertEqual(len(self.book.recent()), 20)
        self.assertEqual(len(self.book.recent(100)), 100)
        self.assertEqual(len(self.book.recall("shift")), 5)
        self.assertEqual(self.book.recall("warranty seal", 1)[0]["id"], target["id"])
        self.assertEqual(self.book.recall("warranty seal", kind="episodic"), [])
        self.assertEqual(self.book.recall("quasars"), [])
        self.assertEqual(self.book.recall("the a or"), [])

    def test_similarity_can_outweigh_recency_and_ties_use_insertion_order(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch("calder.memory._utcnow", return_value=now):
            first = self.book.remember("procedural", "Validate invoice price")
        with patch("calder.memory._utcnow", return_value=now + timedelta(days=30)):
            self.book.remember("episodic", "Validate invoice price")
            newest = self.book.remember("episodic", "Validate invoice price")
            partial = self.book.remember("episodic", "Price alone")
            hits = self.book.recall("Validate invoice price")
        self.assertEqual(hits[0]["id"], newest["id"])
        self.assertEqual(hits[2]["id"], first["id"])
        self.assertEqual(hits[3]["id"], partial["id"])
        self.assertEqual(hits[0]["recency"], 1)
        self.assertEqual(hits[2]["recency"], 0.5)
        self.assertEqual(hits[2]["similarity"], 1)
        self.assertEqual(hits[2]["matched"], ["invoice", "price", "validate"])
        self.assertGreater(hits[0]["score"], hits[2]["score"])
        self.assertGreater(hits[2]["score"], hits[3]["score"])

    def test_unicode_terms_and_normalized_phrase_order(self):
        target = self.book.remember("episodic", "Café service at Hotel １２")
        self.book.remember("episodic", "Service café at Hotel 12")
        hits = self.book.recall("CAFE\u0301 SERVICE hotel 12")
        self.assertEqual(hits[0]["id"], target["id"])
        self.assertEqual(hits[0]["matched"], ["12", "café", "hotel", "service"])

    def test_transactions_belong_to_the_caller(self):
        self.db.execute("CREATE TABLE unrelated(value INTEGER)")
        self.db.commit()
        self.db.execute("INSERT INTO unrelated VALUES(1)")
        second = Memory(self.db, "tenant-a", "hotel")
        item = second.remember("semantic", "Uncommitted decision")
        self.assertEqual(self.db.info.transaction_status, psycopg.pq.TransactionStatus.INTRANS)
        self.assertEqual(self.book.recent(), [item])
        self.db.rollback()
        self.assertEqual(self.book.recent(), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM unrelated").fetchone()[0], 0)
        stable = self.book.remember("semantic", "Committed decision")
        self.db.commit()
        self.assertTrue(self.book.forget(stable["id"]))
        self.assertEqual(self.book.recent(), [])
        self.db.rollback()
        self.assertEqual(self.book.recent(), [stable])

    def test_journal_blocks_updates_and_deletes_in_isolated_database(self):
        item = self.book.remember("procedural", "Preserve original")
        for statement in ("UPDATE calder_memory_journal SET body='changed' WHERE id=%s",
                          "DELETE FROM calder_memory_journal WHERE id=%s"):
            with self.assertRaisesRegex(psycopg.IntegrityError, "append-only"), self.db.transaction():
                self.db.execute(statement, (item["id"],))
        self.assertEqual(self.book.recent(), [item])

    def test_rejects_malformed_or_excessive_arguments(self):
        for bad in ("", " ", None, False, 1, "bad\x00name", "\ud800", "x" * 129):
            with self.assertRaises(ValueError):
                Memory(self.db, bad, "hotel")
            with self.assertRaises(ValueError):
                Memory(self.db, "tenant-a", bad)
            with self.assertRaises(ValueError):
                self.book.forget(bad)
            if bad is not None:
                with self.assertRaises(ValueError):
                    self.book.remember("episodic", "event", key=bad)
        for bad in (False, "invalid", {}, 1, "", "Episodic"):
            with self.assertRaises(ValueError):
                self.book.remember(bad, "event")
            with self.assertRaises(ValueError):
                self.book.recent(kind=bad)
            with self.assertRaises(ValueError):
                self.book.recall("query", kind=bad)
        for bad in (-1, 0, 2.5, True, None, "5", 101):
            with self.assertRaises(ValueError):
                self.book.recent(bad)
            with self.assertRaises(ValueError):
                self.book.recall("the", bad)
        for bad in ("", " \n ", False, None, "x" * 4097, "bad\x00text", "\udfff"):
            with self.assertRaises(ValueError):
                self.book.remember("episodic", bad)
        for bad in ("", "  ", None, "x" * 513):
            with self.assertRaises(ValueError):
                self.book.recall(bad)
        for bad in ("bad\nsource", False, "x" * 513):
            with self.assertRaises(ValueError):
                self.book.remember("semantic", "event", source=bad)
        self.assertEqual(self.book.recent(), [])


if __name__ == "__main__":
    unittest.main()
