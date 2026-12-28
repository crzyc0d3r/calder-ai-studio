"""Append-only, tenant-scoped memory backed by a caller-owned SQLite connection."""

from __future__ import annotations

import heapq
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from secrets import token_hex


KINDS = ("episodic", "semantic", "procedural")
_FIELDS = ("id", "kind", "text", "source", "key", "created", "version", "previous_id")
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS calder_memory_journal (
        seq INTEGER PRIMARY KEY,
        id TEXT NOT NULL UNIQUE,
        owner TEXT NOT NULL,
        project TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('episodic','semantic','procedural')),
        item_key TEXT NOT NULL,
        version INTEGER NOT NULL CHECK (version >= 1),
        previous_id TEXT,
        created TEXT NOT NULL,
        operation TEXT NOT NULL CHECK (operation IN ('remember','forget')),
        body TEXT,
        source TEXT NOT NULL,
        CHECK ((operation='remember' AND body IS NOT NULL) OR
               (operation='forget' AND body IS NULL)),
        UNIQUE(owner, project, kind, item_key, version)
    )""",
    """CREATE INDEX IF NOT EXISTS calder_memory_recent
       ON calder_memory_journal(owner, project, seq DESC)""",
    """CREATE TRIGGER IF NOT EXISTS calder_memory_no_update
       BEFORE UPDATE ON calder_memory_journal
       BEGIN SELECT RAISE(ABORT, 'Memory journal is append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS calder_memory_no_delete
       BEFORE DELETE ON calder_memory_journal
       BEGIN SELECT RAISE(ABORT, 'Memory journal is append-only'); END""",
)
_COLUMNS = "m.id, m.kind, m.body, m.source, m.item_key, m.created, m.version, m.previous_id"
# Check all later events, including retirements, before exposing a record.
_ACTIVE = """
    FROM calder_memory_journal AS m
    WHERE m.owner = :owner AND m.project = :project
      AND m.operation = 'remember'
      AND NOT EXISTS (
          SELECT 1 FROM calder_memory_journal AS newer
          WHERE newer.owner=m.owner AND newer.project=m.project
            AND newer.kind=m.kind AND newer.item_key=m.item_key AND newer.version>m.version
      )
"""
_INSERT = """INSERT INTO calder_memory_journal
    (id,owner,project,kind,item_key,version,previous_id,created,operation,body,source)
"""
_STOP = frozenset("a an and are as at be by can do does for from how i in is it of on or the to we what when where which who with".split())


def _utcnow():
    return datetime.now(timezone.utc)


def _string(value, field, maximum, *, empty=False, multiline=False):
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError(f"{field} must be text up to {maximum} characters.")
    if not value.strip() and not (empty and value == ""):
        raise ValueError(f"{field} cannot be blank.")
    if any(unicodedata.category(c) in ("Cc", "Cs") and not (multiline and c in "\r\n\t") for c in value):
        raise ValueError(f"{field} contains an invalid character.")
    return value


def _kind(value):
    if value not in KINDS:
        raise ValueError("Choose episodic, semantic or procedural memory.")
    return value


def _terms(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return [word for word in re.findall(r"[^\W_]+", text) if word not in _STOP]


class Memory:
    """A single (owner, project) namespace. The caller owns all transaction boundaries."""

    def __init__(self, connection: sqlite3.Connection, owner: str, project: str):
        self._db = connection
        self._scope = {"owner": _string(owner, "owner", 128),
                       "project": _string(project, "project", 128)}
        # executescript() can commit a caller's active transaction.
        for statement in _SCHEMA:
            self._db.execute(statement)

    def _rows(self, sql, args):
        cursor = self._db.cursor()
        try:
            cursor.row_factory = None
            cursor.execute(sql, args)
            yield from cursor
        finally:
            cursor.close()

    def _records(self, limit, kind, *, all_matches=False):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer from 1 to 100.")
        params = dict(self._scope)
        sql = "SELECT " + _COLUMNS + ", m.seq " + _ACTIVE
        if kind is not None:
            params["kind"] = _kind(kind)
            sql += " AND m.kind=:kind"
        if not all_matches:
            params["limit"] = limit
            sql += " ORDER BY m.seq DESC LIMIT :limit"
        return ((dict(zip(_FIELDS, row[:-1], strict=True)), row[-1])
                for row in self._rows(sql, params))

    def remember(self, kind, text, source="", key=None):
        """Append a version. Omitting key creates a new independent memory."""
        entry_id = token_hex(16)
        params = dict(self._scope, id=entry_id, kind=_kind(kind),
                      body=_string(text, "text", 4096, multiline=True),
                      source=_string(source, "source", 512, empty=True),
                      key=entry_id if key is None else _string(key, "key", 128),
                      created=_utcnow().isoformat())
        # Resolve the predecessor inside the insert, under SQLite's writer lock.
        self._db.execute(_INSERT + """
            SELECT :id, :owner, :project, :kind, :key, coalesce(p.version,0)+1,
                   p.id, :created, 'remember', :body, :source
            FROM (SELECT 1) LEFT JOIN calder_memory_journal AS p ON p.seq=(
                SELECT seq FROM calder_memory_journal
                WHERE owner=:owner AND project=:project AND kind=:kind AND item_key=:key
                ORDER BY version DESC LIMIT 1
            )""", params)
        row, = self._rows("SELECT " + _COLUMNS + """ FROM calder_memory_journal AS m
                           WHERE m.id=:id AND m.owner=:owner AND m.project=:project""", params)
        return dict(zip(_FIELDS, row, strict=True))

    def forget(self, id):
        """Retire the exact active version. Stale or out-of-scope IDs return False."""
        params = dict(self._scope, target=_string(id, "id", 128),
                      id=token_hex(16), created=_utcnow().isoformat())
        result = self._db.execute(_INSERT + """
            SELECT :id, m.owner, m.project, m.kind, m.item_key, m.version+1,
                   m.id, :created, 'forget', NULL, ''
            """ + _ACTIVE + " AND m.id=:target", params)
        return result.rowcount == 1

    def recent(self, limit=20, kind=None):
        """Return active entries in descending insertion order, independent of clock skew."""
        return [item for item, _ in self._records(limit, kind)]

    def stats(self):
        """Return active counts, including memory kinds with no entries."""
        counts = dict.fromkeys(KINDS, 0)
        counts.update(self._rows("SELECT m.kind, count(*) " + _ACTIVE + " GROUP BY m.kind", self._scope))
        return counts

    def recall(self, query, limit=5, kind=None):
        """Score all active candidates in scope, retaining only the best limit items."""
        words = _terms(_string(query, "query", 512, multiline=True))
        wanted = set(words)
        candidates = self._records(limit, kind, all_matches=True)
        if not wanted:
            return []
        phrase = " " + " ".join(words) + " "
        now = _utcnow()

        def matches():
            for item, seq in candidates:
                tokens = _terms(item["text"])
                vocab = set(tokens)
                overlap = wanted & vocab
                if not overlap:
                    continue
                coverage = len(overlap) / len(wanted)
                density = len(overlap) / len(vocab)
                exact = phrase in (" " + " ".join(tokens) + " ")
                similarity = 0.65 * coverage + 0.20 * density + 0.15 * exact
                age = max(0, (now - datetime.fromisoformat(item["created"])).total_seconds())
                recency = 1 / (1 + age / (30 * 86400))
                score = 0.92 * similarity + 0.08 * recency
                item.update(matched=sorted(overlap), score=round(score, 6),
                            similarity=round(similarity, 6), recency=round(recency, 6))
                yield score, seq, item

        return [item for _, _, item in heapq.nlargest(limit, matches())]
