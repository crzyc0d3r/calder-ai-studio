# Calder AI memory

Use `Memory` to keep a project’s events, facts and procedures in the same SQLite transaction as the business action that produced them. The module uses Python 3.11’s standard library. Supply the authenticated tenant ID and the project ID from trusted application state.

| Kind | Example | Typical key |
| --- | --- | --- |
| `episodic` | A dispatcher booked a visit | Omit for an independent event |
| `semantic` | The accepted installation rate | A contract and clause ID |
| `procedural` | How to review a credit | A policy ID |

## Try it

Run this example in a Python shell from the project root.

```pycon
>>> import sqlite3
>>> from calder.memory import Memory
>>> db = sqlite3.connect(":memory:")
>>> memory = Memory(db, owner="calder", project="meridian")
>>> with db:
...     event = memory.remember("episodic", "A clerk opened the invoice.", source="INV-884")
...     first = memory.remember("semantic", "Allow 48 hours for review.", source="AP v1", key="review")
...     latest = memory.remember("semantic", "Allow 24 hours for review.", source="AP v2", key="review")
...     rule = memory.remember("procedural", "Check a signed waiver before billing.", source="AP §4")
>>> latest["version"], latest["previous_id"] == first["id"]
(2, True)
>>> memory.recall("review hours", kind="semantic")[0]["source"]
'AP v2'
>>> memory.recent(1)[0]["id"] == rule["id"]
True
>>> memory.forget(first["id"])
False
>>> memory.forget(latest["id"])
True
>>> db.commit()
>>> memory.stats()
{'episodic': 1, 'semantic': 0, 'procedural': 1}
>>> db.close()

```

## Identity and transactions

- Construction creates the journal, index and write guards if needed. The connection belongs to the caller. The module never commits, rolls back or closes it. Use a transaction around related actions and configure SQLite’s locking policy in your application.
- An explicit key identifies one history within an exact `(owner, project, kind)` scope. Omitting the key generates an independent one. Inspect the returned `key` to correct that entry later. Each write creates a fresh `id`, a UTC `created` timestamp, a monotonically increasing `version` and a link to `previous_id`.
- `forget(id)` appends a retirement event for the exact active version. It returns `False` if the ID is stale, unknown or belongs to another scope. Prior versions stay hidden. Reusing the same key creates a new active version after retirement. Retirement also consumes a version number.
- Memory functions filter every read and write by scope. Restrict direct access to the SQLite file. The database retains historical text, including retired content, in plaintext. The append-only triggers reject ordinary updates and deletes. File owners and privileged database users still control the journal. Keep secrets and material requiring permanent erasure outside this store.

## Retrieval and limits

`recent(limit=20, kind=None)` orders active records by insertion, newest first. `stats()` counts active entries only. `recall(query, limit=5, kind=None)` compares the query with each active body in scope. It normalizes Unicode, removes common English function words and requires at least one overlapping term. No match yields an empty list. The source field records provenance and is excluded from ranking.

Each result includes sorted `matched` terms and three diagnostic values. Similarity combines query coverage (65%), overlap as a fraction of the document vocabulary (20%) and a normalized phrase bonus (15%). Recency starts at 1 and falls to 0.5 after 30 days. The final score weights similarity at 92% and recency at 8%, with newer insertions breaking ties. These scores measure lexical relevance. Verify the source before using a recalled claim.

The search streams all active candidates and retains only the requested result count. It suits small local projects. It uses no embeddings or remote model. Inputs use character counts, with 128 characters each for owner, project and key, 4,096 for text, and 512 each for source and query. Supply a limit from 1 to 100. Invalid arguments raise `ValueError`.

Run `python -B -m unittest test_memory` for isolated in-memory tests and `python -B -m doctest calder/memory.md` for the example.
