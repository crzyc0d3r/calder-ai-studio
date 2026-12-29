# Vector library and feedback

Follow the [quick start](../README.md#quick-start) and open **Knowledge → Vector library**. With edit access, you can search the current project immediately. Calder checks the project on open, before a search and when a Designer or team workflow requests a library snapshot. You can run a workflow before ever opening the library. Existing snapshots stay frozen.

## How documents stay current

- **Project** documents follow the current records you have permission to see. New or changed text gets indexed on the next check. Unchanged passages reuse their stored vectors. When a source leaves the project, it disappears from active searches and its revisions remain stored.
- **Manual** documents include your uploads and edits. Choose **Add document** to type text or read a UTF-8 file or simple text PDF. Check the source ID, title and text, then choose **Save document**. Editing a project document makes your copy manual, so a later project refresh preserves your text.
- **Existing libraries** keep their saved revisions. On first refresh, Calder links an older copy to a project record only when the ID, title and text match. It preserves differing copies as manual documents.

**Use local neural embeddings** prepares missing passage vectors on the first neural search, including vectors for manual documents. The search also embeds the question. Repeating a search with unchanged records and the same model only embeds the question. Generating vectors leaves the document revision unchanged. Read-only users can search existing indexes but cannot add missing document vectors.

## Verify storage and search

Run this example in a Python shell at the repository root. It opens a disposable PostgreSQL schema, publishes a source, then opens another connection to search the saved revision. No model credentials are needed.

```pycon
>>> from calder import storage
>>> from calder.library import Index
>>> from calder.testing import workspace
>>> source = dict(id="F1", title="Express freight", text="Oakland orders arrive by noon.")
>>> with workspace() as schema:
...     with storage.connect(schema, owner="dispatch") as db:
...         index = Index(db, "dispatch", "supplypilot")
...         print(index.upsert([source], neural=False)["computed"])
...     with storage.connect(schema, owner="dispatch") as db:
...         print(db.execute("SELECT vector_dims(vector) FROM library_vectors").fetchone()[0])
...         index = Index(db, "dispatch", "supplypilot")
...         result = index.search("When do Oakland orders arrive?")
...         print(result["hits"][0]["id"], result["hits"][0]["text"])
1
384
F1 Oakland orders arrive by noon.

```

## How search works

Every source version has a stable document ID, a revision, a content digest and an index epoch. A batch publishes atomically. Readers can inspect earlier versions and use an old revision as the starting point for a new one. Stale edits fail. A source splits at word or sentence boundaries into passages of up to 1,000 characters. Each passage records its exact parent offset. The vector cache key includes owner, project, embedding model and a digest of the title and passage. An unchanged passage reuses its stored vector across versions.

The offline engine uses a custom 384-dimensional signed projection of words and character trigrams. Enabling local neural embeddings additionally indexes passages using the configured local embedding model. Its model ID must be stable and unique for that embedding space. When changing weights or dimensions, use a new model ID and restart Calder. The next neural search prepares the active sources for that model. Explicit neural requests use the local endpoint, require model permission and consume model quota. Passive views and library selection in Builder make no model calls.

PostgreSQL stores each embedding in a native pgvector `vector` column. **Exact** is the default. One SQL query joins authorized revisions to their offsets and embeddings. It uses the negative inner product operator `<#>` with a leading minus to obtain cosine similarity for normalized vectors. An empty feature vector scores zero. The ranker receives passage text, offsets and scores. Exact search cost grows with the number and dimension of visible passages.

When importing a previous workspace, the importer converts its little-endian float32 embeddings to `vector` entries. Keep the original model IDs and compare a known result before and after import.

Choose a mode in **Vector library** or supply `mode` as `exact`, `hnsw`, `diskann` or `lsh` in the search request. The server reads `CALDER_LIBRARY_SEARCH` when the caller omits the mode. The UI control changes the current search. Library-backed workflow snapshots follow the server setting. In-memory retrieval and semantic note search have their own ranking paths.

**HNSW** searches a pgvector graph with a search breadth of 100 and strict iterative scans. **StreamingDiskANN** uses a pgvectorscale index with a search list and rescoring budget of 250. Each query restricts candidates to the owner, project, model and authorized current revisions before the result limit. The ranker then scores the selected passages against the original vectors. Explicit record IDs retain all authorized offsets for that record. Restrictive filters and approximate search can reduce recall. Compare against Exact with your own questions.

Both indexes cover 384- and 768-dimensional vectors. For other dimensions choose Exact or LSH. Changing the search mode does not rebuild the library. The [migration](migrations/006_library_ann.sql) builds both indexes and stores one dimension-specific copy per supported vector for DiskANN. Allow disk space and time for the initial build and for subsequent writes. The [benchmark](../README.md#vector-search-benchmark) measures each index separately.

**Multi-probe LSH** uses locality-sensitive hashing. Each new vector receives eight eight-bit signatures from 64 deterministic sparse random projections. The postings live in a PostgreSQL primary-key index keyed by user, project, model, bucket and content digest. A second index maps matching digests to passage offsets. The first LSH query on an older library indexes any missing signatures from stored vectors without calling the model.

For each signature the query probes its own bucket and all eight one-bit neighbors. Exact bucket matches get three votes and neighboring matches get one. Only the current, authorized document revisions can reach the shortlist. The interface rescores up to 64 candidate passages using exact cosine similarity and the learned ranker. Exact record IDs in the question additionally pin those records for scoring. The passage counter shows vectors scored against the available current passages. It excludes bucket probes and metadata reads. This mode can miss relevant results. Compare it against exact search on your own queries before relying on it.

Candidates need a content match or a neural cosine of at least 0.55. The base score combines cosine, query term coverage and title coverage with weights 0.5, 0.4 and 0.1. The best passage represents each document. Exact record and field checks still apply after learned ranking. The UI shows up to eight results. An evidence graph freezes up to twelve passages using the server’s default library mode before running its own workflow. A question with no supporting passages stops before answer generation.

## What changes when you review a result

1. **Accept** supplies a positive label. **Reject or correct** supplies a negative one and can designate another visible result as positive. Notes are audit context only. Each search can be rated once against the same source and model generation.
2. The server records the original and learned rank and binary cross entropy before fitting that review. Shared match features and signed hashed interactions between query words and document revisions feed a logistic model. Each update takes a stochastic gradient step with weight decay. Search scores indicate relative relevance. They cannot establish factual accuracy.
3. Search again to inspect the new ranking. Mean reciprocal rank uses accepted and corrected results. A missing baseline result contributes zero. Log loss includes negative votes and averages the labels within each review. These measurements include repeat searches and selection bias. Use separately reviewed questions for generalization estimates.
4. Evidence graph ratings independently train a search-method selector. It replays current votes from up to 100 recent matching runs, so changing a vote replaces the old signal. A matching explicit procedural rule takes priority. The memory response reports sample count, scores and pre-update loss against a constant 0.5 prior. Neither learner updates a language model.

## Scope, storage and limits

Libraries are scoped by user and project. Document permissions apply on reads, imports, search and snapshot creation. PostgreSQL row-level policies scope document rows to the bound owner. A narrower policy ties searches, model weights, reviews and index markers to a digest of the owner, project and document allowlist. Changing the allowlist selects a different ranking history. Concurrent edits and reviews take a transaction-level advisory lock on that owner and project, then check revision and generation before writing. The memory capability is required. Edits and reviews require edit permission. Search, explicit imports and document saves reserve run quota. Opening the library and refreshing offline project documents use no model or run quota. Running an evidence graph reserves a workflow run. PostgreSQL retains document revisions, query text, feedback and model weights. Protect the database accordingly. The standard UI limits are 100,000 characters per document, 128 sources per upload, 256 new neural passages per batch, 1,024 current documents and two million active source characters.

The JSON endpoint is `POST /lab/api/library`. Every body includes `project` and `action`. Use `status` to refresh and list documents or `search` to retrieve passages directly. Search returns the refreshed `library` alongside its hits. The optional `seed` action requests an explicit refresh. Other actions include `upsert`, `history`, `read` and `feedback`. For updates supply each document's current `base` revision. A review must supply the returned query token, the chosen source ID and a rating of 1 or −1. A rejection may include a correction ID and a short note.

## Stress tests and external reviews

**Evaluate → Stress tests** creates either 120 draft questions over 40 synthetic contract records, or fresh adversarial variants from a saved suite. The fixture interleaves direct, false premise, conflicting instruction, multi-source, missing identifier and absent field cases. Expected sources and reference text come from the structured terms used to construct the documents. Questions created this way are correlated. They are useful regression controls and offer limited evidence about production performance.

**Reviewed dataset** imports a separate source snapshot and up to 200 questions. The importer must have approval permission and attest to independent review. Each case requires an author, a different named reviewer and a past timestamp with time zone. Source IDs must resolve. Positive cases need reference answers. Negative cases have empty expected IDs and no reference text. These declarations are recorded without independent identity verification. Ordinary label imports and synthetic labels still start as drafts.

```json
{
  "name": "Review collection",
  "docs": [{"id": "A", "title": "Document title", "text": "Source text"}],
  "cases": [{
    "question": "Question under review",
    "expected": ["A"],
    "reference": "Supported reference answer",
    "author": "Label author",
    "review": {"reviewer": "Independent reviewer", "at": "2025-01-01T12:00:00Z"}
  }]
}
```

Under **Agent or team**, select **Project agents** to compare retrieval methods or select a saved agent, team workflow or evidence graph to run its own settings once per question. Use **Configure** to limit a run to an ordered range within the chosen label group. With project models enabled, you can compare up to three additional writers on the first retrieval method with the same coordinator, reviewer and workflow settings. Each method runs independently. Check the [evaluation report](experiments.md#check-actual-model-use) for measured calls and costs at the configured rates.

**Hallucination checks** separates four signals. False answers are responses on expected abstentions. Unsupported answers contain at least one claim without sufficient cited support. Reference conflicts measure disagreement with a positive label's reference answer. Contradictions measure conflicts among comparable claims. Each rate has its own eligible population. The checks use conservative text, numeric and polarity comparisons. A response can accurately quote a document yet fail to answer the question. Inspect category-level results and traces to distinguish these cases.

Run `python -B -m doctest calder/library.md` and `python -B -m unittest test_library test_challenges test_pg_vectors`. The database tests use isolated PostgreSQL schemas. They cover concurrent revisions, document access, vector dimensions, model changes and feedback. Neural calls in these tests use simulated responses.
