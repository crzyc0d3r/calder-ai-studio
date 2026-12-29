# Project memory

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → More → Memory → Notes

Use **Notes** to remember something for a later investigation. Use **Explorer** to see which notes were active at a particular time. When you need to prove a claim, cite the [original document](evidence.md). A note can help a search find that document, but the note itself cannot serve as evidence.

## Save and find a note

Try this with the sample **RevenueGuard** project. You need permission to edit memory. Use synthetic text because the journal keeps old versions.

1. Open **Memory → Notes → New memory**. Choose **Semantic · reference note**.
2. Enter *Check the countersigned amendment before waiving the Hotel 12 fee.* In **Source ID or reference**, enter `W12`, the sample waiver document ID. Choose **Save memory**.
3. Search for `amendment` and select **Recall**. Look for your text, source and version **v1**. Search uses the note body. Searching only for the source ID can miss the note. Choose **Clear** to see recent notes.
4. Select **Revise**, add *Verify the hotel number.*, then select **Save revision**. You should now see **v2** in place of v1.
5. In **Explorer**, choose the earlier entry under **As of**. Search for `amendment` and choose **Explore**. The older text should appear. Return to **Now** to see the revision.

To remove the exercise note from future searches, use **Retire** on that specific note in **Notes**. Retirement keeps the history and leaves the underlying waiver document unchanged.

## Choose a memory type

| Memory type | What to save | How the built-in agents use it |
| --- | --- | --- |
| Episodic · prior event | An earlier investigation and its outcome | Completed investigations record the question and search method. In **Auto route**, asking a similar question with “again” can reuse a recalled method. |
| Semantic · reference note | A reminder linked to a source ID, such as `W12` | A matching note can give an eligible document a small ranking boost. |
| Procedural · search rule | A preference such as `For waiver questions use search=lexical` | A matching rule can choose a search method in **Auto route** when recall runs before search. |

A rule has no effect if the relevant note is outside the current account or project. To understand why a document was chosen, check **Playground → Evidence → Recalled notes** and compare the [search methods](retrieval.md#choosing-a-mode).

## Semantic memory in Studio

The **Semantic** note type describes what you saved. **Semantic search** is a separate option in **Explorer** that finds notes with similar meanings. Ordinary **Recall** uses words and needs no model.

- **Explore** shows matching notes and their connections. Read both sides of a possible conflict before relying on either note. Confidence reflects source information, freshness and possible conflicts.
- **Semantic search** requires model permission and a configured [local embedding model](evidence.md#opt-in-to-local-inference). The first search converts the query and previously unseen notes into vectors, which are lists of numbers representing their content.
- PostgreSQL compares the normalized vectors using pgvector. The cache separates notes by owner, project, immutable note ID and model ID. An earlier checkpoint compares only versions active at that time.
- Explorer inspects up to 500 journal events and ranks up to 100 active entries. During migration, existing embedding arrays become native vectors. Journal sequence numbers preserve checkpoint order.

## Try it

**For Python developers.** This example creates a temporary PostgreSQL schema. It saves three types of notes, revises one by reusing its key, then retires its active version. Run it from the repository root after the quick start. Supply the authenticated owner and project from trusted application state in your own code.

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

### Choose a key

A key groups revisions of one note. Omit it for an independent event, use a contract and clause ID for a fact, or use a policy ID for a recurring procedure. You can write a note in the same PostgreSQL transaction as the business action it records.

## Identity and transactions

- Versioned migrations create the journal, indexes and database trigger when a schema first opens. `storage.connect` checks out a pooled connection and binds the owner. It commits a normal exit or rolls back on an exception. `Memory` leaves transaction boundaries to the caller. A transaction-level advisory lock serializes concurrent writes within a single owner and project so two edits cannot claim the same predecessor.
- An explicit key identifies one history within an exact `(owner, project, kind)` scope. Omitting the key generates an independent one. Inspect the returned `key` to correct that entry later. Each write creates a fresh `id`, a UTC `created` timestamp, a monotonically increasing `version` and a link to `previous_id`.
- `forget(id)` appends a retirement event for the exact active version. It returns `False` if the ID is stale, unknown or belongs to another scope. Prior versions stay hidden. Reusing the same key creates a new active version after retirement. Retirement also consumes a version number.
- Memory functions filter every read and write by owner and project. PostgreSQL row-level policies also constrain requests to the bound owner. The append-only trigger rejects updates, deletes and truncation. Privileged operators still control the journal, and historical text remains readable in database backups. Keep secrets and material requiring permanent erasure outside this store.

## Retrieval and limits

`recent(limit=20, kind=None)` orders active records by insertion, newest first. `stats()` counts active entries only. `recall(query, limit=5, kind=None)` compares the query with each active body in scope. It normalizes Unicode, removes common English function words and requires at least one overlapping term. No match yields an empty list. The source field records provenance and is excluded from ranking.

Each result includes sorted `matched` terms and three diagnostic values. Similarity combines query coverage (65%), overlap as a fraction of the document vocabulary (20%) and a normalized phrase bonus (15%). Recency starts at 1 and falls to 0.5 after 30 days. The final score weights similarity at 92% and recency at 8%, with newer insertions breaking ties. These scores measure lexical relevance. Verify the source before using a recalled claim.

Lexical recall evaluates all active candidates and retains the requested result count. It uses no embeddings or remote model. Inputs use character counts, with 128 characters each for owner, project and key, 4,096 for text, and 512 each for source and query. Supply a limit from 1 to 100. Invalid arguments raise `ValueError`.

## Check the implementation

Run `python -B -m unittest test_memory test_pg_vectors test_designer.DesignerMemoryTests` to exercise revision races, historical results, row visibility and semantic ranking in disposable schemas. Run `python -B -m doctest calder/memory.md` for the example.
