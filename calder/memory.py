"""Append-only, tenant-scoped memory backed by a caller-owned PostgreSQL connection."""

from __future__ import annotations

import heapq
import re
import unicodedata
from datetime import datetime, timezone
from secrets import token_hex

from psycopg import Connection
from psycopg.rows import tuple_row

from . import storage


KINDS = ("episodic", "semantic", "procedural")
_FIELDS = ("id", "kind", "text", "source", "key", "created", "version", "previous_id")
_COLUMNS = "m.id, m.kind, m.body, m.source, m.item_key, m.created, m.version, m.previous_id"
# Check all later events, including retirements, before exposing a record.
_ACTIVE = """
    FROM calder_memory_journal AS m
    WHERE m.owner = %(owner)s AND m.project = %(project)s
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

    def __init__(self, connection: Connection, owner: str, project: str):
        self._db = connection
        self._scope = {"owner": _string(owner, "owner", 128),
                       "project": _string(project, "project", 128)}

    def _rows(self, sql, args):
        with self._db.cursor(row_factory=tuple_row) as cursor:
            cursor.execute(sql, args)
            yield from cursor

    def _lock(self):
        # Serialize only this journal, including when the first version does not yet exist.
        storage.lock(self._db, "memory", self._scope["owner"], self._scope["project"])

    def _records(self, limit, kind, *, all_matches=False):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be an integer from 1 to 100.")
        params = dict(self._scope)
        sql = "SELECT " + _COLUMNS + ", m.seq " + _ACTIVE
        if kind is not None:
            params["kind"] = _kind(kind)
            sql += " AND m.kind=%(kind)s"
        if not all_matches:
            params["limit"] = limit
            sql += " ORDER BY m.seq DESC LIMIT %(limit)s"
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
        self._lock()
        self._db.execute(_INSERT + """
            SELECT %(id)s, %(owner)s, %(project)s, %(kind)s, %(key)s, coalesce(p.version,0)+1,
                   p.id, %(created)s, 'remember', %(body)s, %(source)s
            FROM (SELECT 1) AS singleton LEFT JOIN calder_memory_journal AS p ON p.seq=(
                SELECT seq FROM calder_memory_journal
                WHERE owner=%(owner)s AND project=%(project)s AND kind=%(kind)s AND item_key=%(key)s
                ORDER BY version DESC LIMIT 1
            )""", params)
        row, = self._rows("SELECT " + _COLUMNS + """ FROM calder_memory_journal AS m
                           WHERE m.id=%(id)s AND m.owner=%(owner)s AND m.project=%(project)s""", params)
        return dict(zip(_FIELDS, row, strict=True))

    def forget(self, id):
        """Retire the exact active version. Stale or out-of-scope IDs return False."""
        params = dict(self._scope, target=_string(id, "id", 128),
                      id=token_hex(16), created=_utcnow().isoformat())
        self._lock()
        result = self._db.execute(_INSERT + """
            SELECT %(id)s, m.owner, m.project, m.kind, m.item_key, m.version+1,
                   m.id, %(created)s, 'forget', NULL, ''
            """ + _ACTIVE + " AND m.id=%(target)s", params)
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
