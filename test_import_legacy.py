"""Only the import tool reads files from earlier Calder versions."""
import hashlib
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
import unittest
from contextlib import closing

from calder import storage
from calder.import_legacy import transfer
from calder.testing import workspace


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "legacy.sqlite3"
        self.schema = self.enterContext(workspace())
        with closing(sqlite3.connect(self.path)) as src, src:
            src.executescript("""
                CREATE TABLE ops_audit(id INTEGER PRIMARY KEY, owner TEXT, created TEXT, event TEXT, detail TEXT);
                INSERT INTO ops_audit VALUES (27,'user','2026-01-01','review','approved');
                CREATE TABLE library_vectors(owner TEXT,project TEXT,model TEXT,key TEXT,vector BLOB);
                CREATE TABLE designer_vectors(owner TEXT,project TEXT,id TEXT,model TEXT,vector TEXT);
                INSERT INTO designer_vectors VALUES ('user','bidforge','answer','local','[0.125,-0.75]');
            """)
            src.execute("INSERT INTO library_vectors VALUES ('user','bidforge','local','key',?)",
                        (struct.pack("<ff", 0.125, -0.75),))

    def test_atomic_import_converts_vectors_and_preserves_identity(self):
        before = hashlib.sha256(self.path.read_bytes()).digest()
        counts = transfer(self.path, self.schema)
        with storage.connect(self.schema) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM ops_audit").fetchone())
        self.assertEqual(transfer(self.path, self.schema, apply=True), counts)
        with self.assertRaisesRegex(ValueError, "contains records"):
            transfer(self.path, self.schema, apply=True)
        with storage.connect(self.schema) as db:
            self.assertEqual(db.execute("""SELECT vector_dims(l.vector),l.vector <-> d.vector
                                           FROM library_vectors l CROSS JOIN designer_vectors d""").fetchone(),
                             (2, 0.0))
            next_id = db.execute("""INSERT INTO ops_audit(owner,created,event,detail)
                                    VALUES ('user','today','test','ok') RETURNING id""").fetchone()
            self.assertEqual(next_id, (28,))
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).digest(), before)

    def test_import_converts_local_and_naive_telemetry_to_utc(self):
        with closing(sqlite3.connect(self.path)) as src, src:
            src.executescript("""
                CREATE TABLE calder_activity(owner TEXT, project TEXT, id TEXT, created TEXT,
                    engine TEXT, status TEXT, ms REAL, events INTEGER, first_ms REAL, reason TEXT);
                INSERT INTO calder_activity(owner,project,id,created) VALUES
                    ('user','bidforge','a','2026-01-01T01:10:00+02:00'),
                    ('user','bidforge','b','2026-01-01T01:10:00');
            """)
        transfer(self.path, self.schema, apply=True)
        with storage.connect(self.schema) as db:
            rows = db.execute("SELECT created FROM calder_activity ORDER BY id")
            self.assertEqual([row[0].isoformat() for row in rows],
                             ["2025-12-31T23:10:00+00:00", "2026-01-01T01:10:00+00:00"])

    def test_unrecognized_columns_roll_back_preceding_inserts(self):
        with closing(sqlite3.connect(self.path)) as src:
            src.execute("ALTER TABLE ops_audit ADD COLUMN unexpected TEXT")
        with self.assertRaisesRegex(ValueError, "Unexpected legacy columns"):
            transfer(self.path, self.schema, apply=True)
        with storage.connect(self.schema) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM designer_vectors").fetchone())
