# Calder AI memory

Use `Memory` to keep a project’s events, facts and procedures in the same PostgreSQL transaction as the business action that produced them. Supply the authenticated tenant ID and the project ID from trusted application state.

| Kind | Example | Typical key |
| --- | --- | --- |
| `episodic` | A dispatcher booked a visit | Omit for an independent event |
| `semantic` | The accepted installation rate | A contract and clause ID |
| `procedural` | How to review a credit | A policy ID |

## Try it

Complete the [quick start](../README.md#quick-start) first. Run this example in a Python shell from the project root. It uses a temporary PostgreSQL schema and leaves your normal workspace alone.

```pycon
>>> from calder import storage
>>> from calder.memory import Memory
>>> from calder.testing import workspace
>>> with workspace() as schema:
...     with storage.connect(schema, owner="calder") as db:
...         memory = Memory(db, owner="calder", project="meridian")
...         event = memory.remember("episodic", "A clerk opened the invoice.", source="INV-884")
...         first = memory.remember("semantic", "Allow 48 hours for review.", source="AP v1", key="review")
...         latest = memory.remember("semantic", "Allow 24 hours for review.", source="AP v2", key="review")
...         rule = memory.remember("procedural", "Check a signed waiver before billing.", source="AP section 4")
...         print(latest["version"], latest["previous_id"] == first["id"])
...         print(memory.recall("review hours", kind="semantic")[0]["source"])
...         print(memory.forget(first["id"]), memory.forget(latest["id"]))
...     with storage.connect(schema, owner="calder") as db:
...         print(Memory(db, "calder", "meridian").stats())
2 True
AP v2
False True
{'episodic': 1, 'semantic': 0, 'procedural': 1}

```

## Identity and transactions

- Versioned migrations create the journal, indexes and database trigger when a schema first opens. `storage.connect` checks out a pooled connection and binds the owner. It commits a normal exit or rolls back on an exception. `Memory` leaves transaction boundaries to the caller. A transaction-level advisory lock serializes concurrent writes within a single owner and project so two edits cannot claim the same predecessor.
- An explicit key identifies one history within an exact `(owner, project, kind)` scope. Omitting the key generates an independent one. Inspect the returned `key` to correct that entry later. Each write creates a fresh `id`, a UTC `created` timestamp, a monotonically increasing `version` and a link to `previous_id`.
- `forget(id)` appends a retirement event for the exact active version. It returns `False` if the ID is stale, unknown or belongs to another scope. Prior versions stay hidden. Reusing the same key creates a new active version after retirement. Retirement also consumes a version number.
- Memory functions filter every read and write by owner and project. PostgreSQL row-level policies also constrain requests to the bound owner. The append-only trigger rejects updates, deletes and truncation. Privileged operators still control the journal, and historical text remains readable in database backups. Keep secrets and material requiring permanent erasure outside this store.

## Retrieval and limits

`recent(limit=20, kind=None)` orders active records by insertion, newest first. `stats()` counts active entries only. `recall(query, limit=5, kind=None)` compares the query with each active body in scope. It normalizes Unicode, removes common English function words and requires at least one overlapping term. No match yields an empty list. The source field records provenance and is excluded from ranking.

Each result includes sorted `matched` terms and three diagnostic values. Similarity combines query coverage (65%), overlap as a fraction of the document vocabulary (20%) and a normalized phrase bonus (15%). Recency starts at 1 and falls to 0.5 after 30 days. The final score weights similarity at 92% and recency at 8%, with newer insertions breaking ties. These scores measure lexical relevance. Verify the source before using a recalled claim.

Lexical recall evaluates all active candidates and retains the requested result count. It uses no embeddings or remote model. Inputs use character counts, with 128 characters each for owner, project and key, 4,096 for text, and 512 each for source and query. Supply a limit from 1 to 100. Invalid arguments raise `ValueError`.

## Semantic memory in Studio

**Memory → Explorer** can also compare a query with active note versions. With model permission and `CALDER_EMBED_MODEL` configured, semantic search embeds the query and any previously unseen notes. Each note vector is keyed by owner, project, immutable note ID and model ID. PostgreSQL scores normalized embeddings using pgvector. Selecting an earlier checkpoint restricts comparisons to the note versions active at that time. The explorer inspects up to 500 journal events and ranks up to 100 active entries. During migration, existing embedding arrays become native vectors. Existing journal sequence numbers preserve the checkpoint order.

Run `python -B -m unittest test_memory test_pg_vectors test_designer.DesignerMemoryTests` to exercise revision races, historical results, row visibility and semantic ranking in disposable schemas. Run `python -B -m doctest calder/memory.md` for the example.
