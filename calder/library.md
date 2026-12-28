# Vector library and feedback

Open **Knowledge → Vector library**. Choose **Index project** to capture the current allowed records. You can also add a source by typing its text or reading a UTF-8 text file or a simple text PDF. Check the ID, title and extracted text before indexing. The project import skips unchanged records. When a project record conflicts with a manual edit, inspect that document and explicitly save the desired revision.

## How search works

Every source version has a stable document ID, a revision, a content digest and an index epoch. A batch publishes atomically. Readers can inspect earlier versions and use an old revision as the starting point for a new one. Stale edits fail. A source splits at word or sentence boundaries into passages of up to 1,000 characters. Each passage records its exact parent offset. The vector cache key includes owner, project, embedding model and a digest of the title and passage. An unchanged passage reuses its stored vector across versions.

The offline engine uses a custom 384-dimensional signed projection of words and character trigrams. Enabling local neural embeddings additionally indexes passages using the configured local embedding model. Its model ID must be stable and unique for that embedding space. Changing weights or dimensions requires a fresh model ID and reindex. For a neural query, all active sources must have vectors from that model. Explicit neural requests use the local endpoint, require model permission and consume model quota. Passive views and library selection in Builder make no model calls.

SQLite stores the normalized vectors as little-endian float32 arrays. **Exact** is the default search mode. It computes cosine similarity over all visible current passages. Cost scales linearly with the number and dimension of those passages.

**Approximate** uses multi-probe locality-sensitive hashing. Each new vector receives eight eight-bit signatures from 64 deterministic sparse random projections. The postings live in a SQLite primary-key index keyed by user, project, model, bucket and content digest. A second index maps matching digests to passage offsets. The first approximate query on an older library indexes any missing signatures from stored vectors without calling the model.

For each signature the query probes its own bucket and all eight one-bit neighbors. Exact bucket matches get three votes and neighboring matches get one. Only the current, authorized document revisions can reach the shortlist. The interface rescores up to 64 candidate passages using exact cosine similarity and the learned ranker. Exact record IDs in the question additionally pin those records for scoring. The passage counter shows vectors scored against the available current passages. It excludes bucket probes and metadata reads. This mode can miss relevant results. Compare it against exact search on your own queries before relying on it. At the API, supply `mode` as `lsh` or `exact` with a search request.

Candidates need a content match or a neural cosine of at least 0.55. The base score combines cosine, query term coverage and title coverage with weights 0.5, 0.4 and 0.1. The best passage represents each document. Exact record and field checks still apply after learned ranking. The UI shows up to eight results. An evidence graph freezes up to twelve passages from exact search before running its own workflow. A question with no supporting passages stops before answer generation.

## What changes when you review a result

1. **Accept** supplies a positive label. **Reject or correct** supplies a negative one and can designate another visible result as positive. Notes are audit context only. Each search can be rated once against the same source and model generation.
2. The server records the original and learned rank and binary cross entropy before fitting that review. Shared match features and signed hashed interactions between query words and document revisions feed a logistic model. Each update takes a stochastic gradient step with weight decay. Search scores are ranking signals, not calibrated likelihoods of factual correctness.
3. Search again to inspect the new ranking. Mean reciprocal rank uses accepted and corrected results. A missing baseline result contributes zero. Log loss includes negative votes and averages the labels within each review. These measurements include repeat searches and selection bias. Use separately reviewed questions for generalization estimates.
4. Evidence graph ratings independently train a search-method selector. It replays current votes from up to 100 recent matching runs, so changing a vote replaces the old signal. A matching explicit procedural rule takes priority. The memory response reports sample count, scores and pre-update loss against a constant 0.5 prior. Neither learner updates a language model.

## Scope, storage and limits

Libraries are scoped by user and project. Document permissions apply on reads, imports, search and snapshot creation. Ranking weights and feedback use an additional source-policy scope. The memory capability is required. Edits and reviews require edit permission. Search and indexing reserve run quota. Running an evidence graph reserves a workflow run. Local SQLite journals retain document revisions, query text, feedback and model weights. Protect the database accordingly. The standard UI limits are 100,000 characters per document, 128 sources per upload, 256 new neural passages per batch, 1,024 current documents and two million active source characters.

The JSON endpoint is `POST /lab/api/library`. Every body includes `project` and `action`. Actions include `status`, `seed`, `upsert`, `history`, `read`, `search` and `feedback`. For updates supply each document's current `base` revision. A review must supply the returned query token, the chosen source ID and a rating of 1 or −1. A rejection may include a correction ID and a short note.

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

Run the isolated regression tests with `python -B -S -m unittest test_library test_challenges`. They use temporary databases and simulated model responses.
