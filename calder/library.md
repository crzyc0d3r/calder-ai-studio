# Search the vector library

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → More → Knowledge → Vector library

Use **Knowledge → Vector library** to find the passage that supports a decision, read the full document and compare revisions. A **vector** is a list of numbers that represents the content of a passage. Calder compares your question with the passages it can access. The default search runs without a language model.

## Find a waiver

1. Open **RevenueGuard → Knowledge → Vector library**. With edit access, Calder prepares the current project documents automatically. Wait for **Indexed documents** to populate.
2. Under **Search and review**, set **Search mode** to **Exact**. Leave **Use local neural embeddings** off if you see it.
3. Enter *When is the installation fee at Hotel 12 waived?* and select **Search**. Look for **Waiver W-12** (source ID `W12`). The sample passage says the countersigned amendment must be on file.
4. Select the waiver under **Indexed documents**. Check its complete wording and use the version list to inspect earlier revisions if present. No feedback is required.

If the list is empty, check the selected project and your permissions. Read-only users can search existing indexes. If the search returns no matches, try a shorter phrase such as `installation fee`. Check the full passage before acting on a match.

## Pick a search mode

Start with **Exact**. Repeat the same question with a different mode and compare the document IDs, source text and passage count. Approximate modes check a smaller set of candidates and can miss relevant passages.

| Search mode | Use it for | Supported vector sizes |
| --- | --- | --- |
| Exact | A reference search across every current passage you can access | All supported sizes |
| HNSW | Following a graph of similar passages to find nearby matches | 384 or 768 numbers |
| StreamingDiskANN | Searching a compressed index and checking the best candidates again | 384 or 768 numbers |
| Multi-probe LSH | Grouping similar vectors into buckets and looking in nearby buckets | All supported sizes |

Changing the dropdown affects this library search. It leaves [Playground and Evaluate methods](retrieval.md#choosing-a-mode) and [memory search](memory.md#semantic-memory-in-studio) alone. See [server defaults](../docs/reference.md#choose-a-vector-search-mode) and the [vector search benchmark](../docs/reference.md#vector-search-benchmark) for configuration and timing results.

## How documents stay current

Calder checks for changes when you open the library, search or start a workflow that needs a library snapshot. Earlier runs keep the records they originally used.

- **Project** documents follow the current records you can access. New or changed text gets indexed on the next check. Unchanged passages reuse their stored vectors. When a source leaves the project, active searches stop showing it. Its older revisions remain stored.
- **Manual** documents include your uploads and edits. Editing a project document turns your copy into a manual document. A later project refresh preserves your edits.
- **Existing libraries** keep saved revisions. On the first refresh, Calder links an older copy to a project record only when its ID, title and text match. It keeps differing copies as manual documents.

### Add or revise a document

With edit access, choose **Add document**. Paste synthetic text or select a UTF-8 text, CSV, Markdown or text-based PDF file up to 5 MB. Verify **Source ID**, **Title** and **Text**, then choose **Save document**. Search for a distinctive phrase to confirm it is available.

To revise a manual document, select it under **Indexed documents** and choose **Edit current text**. To start from an earlier version, select that version and choose **Use this text in a new revision**. If another person changed the record while you were editing it, reopen the latest version before trying again.

### Use a local embedding model

The optional **Use local neural embeddings** setting requires a [configured model](evidence.md#opt-in-to-local-inference), model permission and available quota. For a [network server](../docs/calder.md#use-lm-studio-on-another-computer), allow network embeddings first and then choose **Use network neural embeddings**. The first neural search converts the question and any missing passages into vectors, including manual documents. Repeat searches with unchanged records and the same model only embed the question. Read-only users cannot create missing document vectors.

Opening the library or selecting it in Builder makes no model calls. Generating vectors leaves document revisions unchanged. When changing model weights or vector sizes, set a new model ID and restart Calder. The next neural search prepares the active documents for that model.

## What changes when you review a result

**Accept** tells Calder a result was useful. **Reject or correct** opens **Better result**, where you can select another visible hit. Add an optional **Reviewer note** and choose **Record rejection** to submit. A search can receive one review while its source versions and ranking model remain current. Review notes stay in the audit record.

Search again to see how the ranking changes. Under **Learning from feedback**, compare **Original** and **Learned**. Each measurement uses the scores *before* that review was applied.

| Measure | How to read it |
| --- | --- |
| Mean reciprocal rank | Higher is better. An accepted or corrected result in first place earns 1, second place earns ½ and a missing baseline result earns zero. |
| Log loss | Lower is better. This measures how well the predicted relevance agreed with the votes, including rejections. It averages the labels within each review. |

These figures reflect the reviewed searches, which can include repeated questions. Use a separate [reviewed evaluation suite](experiments.md) to see how well the search works on new questions. Voting changes local ranking behavior. It leaves the language model and source documents untouched.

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

### Storage and revisions

Every version has a stable document ID, a revision, a content digest and an index epoch. A batch becomes visible in one transaction. Each passage holds up to 1,000 characters and records its exact starting position in the parent document. Splits respect word or sentence boundaries.

The vector cache key includes the owner, project, embedding model and a digest of the title and passage. Unchanged passages can reuse vectors across revisions. The offline engine uses a 384-dimensional signed projection of words and three-character sequences. Neural search adds vectors from the configured embedding model.

PostgreSQL stores embeddings in native pgvector `vector` columns. When importing a previous workspace, the importer converts little-endian float32 embeddings to these columns. Preserve the original model IDs and compare a known result before and after the import.

### How candidates are selected

A search request accepts `mode` values `exact`, `hnsw`, `diskann` or `lsh`. If omitted, the server uses `CALDER_LIBRARY_SEARCH`, which defaults to `exact`. Library-backed workflows use the server setting.

**Exact** joins authorized current revisions, offsets and embeddings in one query. With normalized vectors, negating the pgvector negative inner product operator `<#>` gives cosine similarity. An empty feature vector scores zero. Search time grows with the number and size of visible vectors.

**HNSW** searches a pgvector graph with a search breadth of 100 and strict iterative scans. **StreamingDiskANN** uses a pgvectorscale index with a search list and rescoring budget of 250. Each query restricts candidates to the owner, project, model and authorized current revisions before the result limit. The ranker then scores the selected passages against the original vectors. Explicit record IDs retain all authorized offsets for that record. Restrictive filters and approximate search can reduce recall. Compare against Exact with your own questions.

Both indexes cover 384- and 768-dimensional vectors. For other dimensions choose Exact or LSH. Changing the search mode does not rebuild the library. The [migration](migrations/006_library_ann.sql) builds both indexes and stores one dimension-specific copy per supported vector for DiskANN. Allow disk space and time for the initial build and for subsequent writes. The [benchmark](../docs/reference.md#vector-search-benchmark) measures each index separately.

**Multi-probe LSH** uses locality-sensitive hashing. Each new vector receives eight eight-bit signatures from 64 deterministic sparse random projections. The postings live in a PostgreSQL primary-key index keyed by user, project, model, bucket and content digest. A second index maps matching digests to passage offsets. The first LSH query on an older library indexes any missing signatures from stored vectors without calling the model.

For each signature the query probes its own bucket and all eight one-bit neighbors. Exact bucket matches get three votes and neighboring matches get one. Only the current, authorized document revisions can reach the shortlist. The interface rescores up to 64 candidate passages using exact cosine similarity and the learned ranker. Exact record IDs in the question additionally pin those records for scoring. The passage counter shows vectors scored against the available current passages. It excludes bucket probes and metadata reads. This mode can miss relevant results. Compare it against exact search on your own queries before relying on it.

Candidates need a content match or a neural cosine of at least 0.55. The base score combines cosine, query term coverage and title coverage with weights 0.5, 0.4 and 0.1. The best passage represents each document. Exact record and field checks still apply after learned ranking. The UI shows up to eight results. An evidence graph freezes up to twelve passages using the server’s default library mode before running its own workflow. A question with no supporting passages stops before answer generation.

### How feedback changes ranking

The library records the original and learned rank and binary cross entropy before applying each review. A logistic model combines shared match features with signed, hashed interactions between query words and document revisions. Each review updates the model with one stochastic gradient step and weight decay. Scores indicate relative relevance.

Ratings in the [evidence graph](designer.md) train a separate search-method selector. It replays the current votes from up to 100 recent matching runs. Changing a vote replaces the previous signal. A matching procedural rule takes priority. The memory response reports sample count, scores and pre-update loss against a constant 0.5 prior.

## Scope, storage and limits

- **Access.** The memory capability is required. Edits and reviews also need edit permission. Document permissions apply to reads, imports, searches and snapshot creation. PostgreSQL row policies limit documents to the bound owner.
- **History.** Searches, model weights, reviews and index markers use a digest of the owner, project and permitted document list. Changing that list selects a different ranking history. PostgreSQL retains document revisions, query text, feedback and model weights. Protect this database.
- **Concurrency.** Concurrent edits and reviews take a transaction-level advisory lock on the owner and project and check both revision and generation before writing.
- **Quota.** Search, explicit imports and document saves reserve run quota. Opening the library and refreshing offline project records use no model or run quota. An evidence graph reserves a workflow run.
- **Capacity.** The standard limits are 100,000 characters per document, 128 sources per upload, 256 new neural passages per batch, 1,024 current documents and two million active source characters.

### Library API

Send JSON to `POST /lab/api/library`. Every body includes `project` and `action`. For example, this request searches the current RevenueGuard library with the offline engine.

```json
{
  "project": "revenueguard",
  "action": "search",
  "mode": "exact",
  "question": "When is the installation fee at Hotel 12 waived?"
}
```

| Action | Purpose |
| --- | --- |
| `status` or `seed` | `status` refreshes and lists the documents. `seed` requests an explicit refresh. |
| `search` | Retrieve passages. The result includes the refreshed `library` and matching `hits`. |
| `upsert` | Save a document. Supply its current `base` revision when updating. |
| `history` or `read` | List versions or read one revision. |
| `feedback` | Send the returned query token, selected source ID and a rating of 1 or −1. A rejection may include a correction ID and short note. |

## Stress tests and external reviews

Library feedback ranks search results. Review the questions and their expected answers independently in [Evaluate](experiments.md).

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

## Check the implementation

Run `python -B -m doctest calder/library.md` and `python -B -m unittest test_library test_challenges test_pg_vectors`. The database tests use isolated PostgreSQL schemas. They cover concurrent revisions, document access, vector dimensions, model changes and feedback. Neural calls in these tests use simulated responses.
