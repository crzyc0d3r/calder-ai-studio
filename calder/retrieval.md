# How Calder finds documents

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → Playground

**Retrieval** means choosing documents that might answer your question. The search method controls which records rise to the top. A separate writer uses those records to produce an answer. You can try all four search methods below without a language model.

## Try two ways to ask a receipt question

1. Select **RevenueGuard**. For the offline example, open **Settings → Models**, choose **All offline** and select **Save choices**. In **Playground**, select **Project agents** under **Run**.
2. Select **BM25**, ask *Can a receipt exceed the open amount?* and choose **Run agents**.
3. Open **Evidence**. Look for **Collections · §3** (source ID `CASH`). Its text says a receipt cannot exceed the open amount.
4. Change the question to *What is the upper limit for a receipt?* Select **Hybrid** and run again. Check whether the same source still appears despite the different wording.
5. Open **Answer** and select a numbered citation. Verify the quoted rule. A passage can rank highly and still leave part of the question unanswered.

## Choosing a mode

| Select in Playground | Use it when | What to watch for |
| --- | --- | --- |
| **BM25** | You know the words, name or code in the document. | Exact terms matter. A paraphrase may miss the right passage. |
| **Dense** | The wording changes, such as “bike booking” and “bicycle reservation.” | It learns from the current records and uses a small built-in vocabulary. An unfamiliar synonym may need an alias. |
| **Hybrid** | You want a starting point for natural questions. | It combines word matches and related meanings. Inspect the sources before trusting the answer. |
| **GraphRAG** | One record points to another through a shared name or identifier. | Check each link in the [knowledge graph](knowledge.md). Two records can mention the same company for different reasons. |

**Auto route** lets the project agents choose a method. Select one explicitly for a controlled comparison. In **Builder → Workflows → Project agents**, **Top results** sets the maximum number of results, and **Score floor** discards lower scores. Start with the default floor. Raising it can remove a source needed for part of the answer.

## Which records are being searched?

A **snapshot** is the set of records captured for a particular run. Older snapshots keep the original records. An **index** is the lookup structure built from those records.

| Where you are | What the search uses |
| --- | --- |
| Playground or Evaluate | The selected project’s permitted records or a frozen test collection. The Python `HybridIndex` can rank these without a model service. |
| [Vector library](library.md) | Saved versions of passages in PostgreSQL. The Exact, HNSW, StreamingDiskANN and Multi-probe LSH controls apply to this library. |
| [Memory → Explorer](memory.md#semantic-memory-in-studio) | Project notes active at the chosen time. Optional semantic search compares their numerical representations with pgvector. |
| [Knowledge graph](knowledge.md#how-the-traversal-runs) | Connections derived from accessible records. Studio uses a recursive database query to follow them. |

Seeing the right source in search is only the first step. Use the [evidence guide](evidence.md#inspect-the-source-trail) to check whether the writer received it and used it. To compare many questions against the same records, use the [evaluation guide](experiments.md).

## Build an index in Python

Run this example from the repository root after the quick start. It finds the freight policy, returns no results for an unrelated question and saves a copy of the index in memory. During a database migration, saved library and memory vectors move into PostgreSQL. You can rebuild or serialize this separate snapshot index directly from Python.

```python
from calder.retrieval import HybridIndex

docs = [
    {"id": "A", "title": "Depot stock", "text": "Reserve both spare machines together."},
    {"id": "B", "title": "Approval", "text": "Freight above $300 requires supervisor approval."},
    {"id": "C", "title": "Delivery", "text": "Confirm receipt at each hotel."},
]
index = HybridIndex(docs)
hits = index.search("Who approves freight above $300?", mode="hybrid", limit=2)
assert hits[0]["id"] == "B"
assert index.search("snowfall") == []
print(index.stats())

snapshot = index.dumps()
restored = HybridIndex.loads(snapshot)
assert restored.search("delivery") == index.search("delivery")
```

### Read a search result

The three modes below are arguments to `HybridIndex.search`. For GraphRAG use the [shared retriever](evidence.md#try-the-shared-retriever) with `mode="graph"`.

| Mode | How it ranks | Useful for |
| --- | --- | --- |
| `lexical` | BM25 postings with length normalization and title terms counted twice | Names, codes and exact policy wording |
| `dense` | Cosine neighbors in a corpus-fitted concept space, reranked for concept coverage and proximity | Paraphrases and documents that share context |
| `hybrid` | Adaptive reciprocal rank fusion, then reranking with strength, coverage, proximity, title and phrase evidence | General questions |

Each result includes the source `id`, `title`, `text`, a 0–100 `score`, raw `lexical` BM25, `dense` cosine, optional one-based ranks, `fusion`, matching literal `terms` and a `phrase` flag. Compare scores within the same mode. A score of 90 does not mean an answer is 90% likely to be correct. Use `minimum=40` to filter weak results and tune this value against separate development examples.

Three additional diagnostics explain why a query matched. `semantic_terms` maps each recognized query expression to the first equivalent expression in the passage. `coverage` measures the fraction of distinct query concepts in that passage. `query_coverage` measures the fraction found anywhere in the index. These diagnostics are included with the literal baseline as well. Only BM25 determines the baseline ranking.

## Adapt the vocabulary

Use an alias to teach the index that two names mean the same thing. Here, literal search cannot find “junction valve” in a record that says “manifold.” Dense search uses the alias to find the record.

```pycon
>>> from calder.retrieval import HybridIndex
>>> records = [
...     {"id": "1", "title": "Workshop", "text": "Repair the manifold before the exhibition."},
...     {"id": "2", "title": "Hall", "text": "A bicycle reservation requires staff approval."},
... ]
>>> db = HybridIndex(records, aliases={"manifold": ["junction valve"]})
>>> db.search("junction valve", mode="lexical")
[]
>>> db.search("junction valve", mode="dense")[0]["semantic_terms"]
{'junction valve': 'manifold'}
>>> db.search("bike booking")[0]["semantic_terms"]
{'bike': 'bicycle', 'booking': 'reservation'}

```

The supplied vocabulary is local to the index. Use up to 200 labels and 1–16 variants per label. A spelling may contain up to eight words and 100 characters. A normalized spelling can have only one owner. Explicit spellings take precedence over automatically recognized definitions and the built-in English vocabulary.

### Search by meaning

Dense and hybrid search can match a phrase such as “upper bound” to a passage that says “cannot exceed”. The index resolves these alternatives at query time after fitting the document vectors. Existing terms and explicit aliases take precedence. An inferred phrase alone cannot establish a match to an unknown subject.

When a question asks for the meaning of a single quoted expression, the index searches that expression. BM25 also checks its inflections and dense ranking gives extra weight to the quoted spelling. A specific qualifier such as “for satellite routing” keeps the whole question in the search. Ordinary BM25 searches still use literal terms.

```pycon
>>> limits = HybridIndex([dict(id="policy", title="Travel", text="Reimbursement cannot exceed the allowance.")])
>>> limits.search("What is the upper bound for reimbursement?")[0]["semantic_terms"]["upper bound"]
'exceed'
>>> limits.search("What is the upper bound for snowfall?")
[]

```

The answer checker uses `calder.retrieval.concepts(text)` to recognize shared English word families. Project-specific aliases stay in the index. A shared concept signals a possible match and cannot prove a claim.

## How it learns and searches

This section explains the ranking algorithm for developers. The [mode picker](#choosing-a-mode) covers the everyday decisions.

1. Normalize Unicode, case-fold, split words and discard common English function words. Build literal postings and BM25 document lengths.
2. Separately, fold English inflections and number words zero through twenty. A small hand-written vocabulary relates common words and phrases across business, transport, equipment and other subjects. Calder scans the collection for unambiguous acronym definitions such as “Small Craft Permit (SCP)”. Recognized phrases take precedence over individual words. Their constituents remain searchable. There are no evaluation questions, relevance labels or document IDs in this vocabulary.
3. Build unit-length, log-frequency TF-IDF rows over concepts. Six rounds of block power iteration and modified Gram–Schmidt on the document similarity matrix learn the projection. It uses up to 24 dimensions and can collapse to fewer dimensions for repeated content.
4. Insert projected document vectors into a layered proximity graph. Random heights use a fixed seed. Each insertion performs greedy descent, then a best-first neighborhood search and bounded reciprocal linking. Adjacent insertion positions stay connected at the base layer.
5. Project the query using the same basis. Dense candidates require a cosine of at least 0.20. Reranking rewards rare concepts and adjacent expressions from the same sentence. Hybrid fusion gives the lexical vote up to 55% weight, reduced in proportion to how many mapped expressions need expansion. The dense vote receives the remainder. Literal matches in a title and exact phrases add small bonuses. Input order breaks ties.
6. Dense and hybrid searches with no recognized concepts return an empty list. If at least three concepts were requested and no more than half are recognized, one candidate must cover at least two of them. This heuristic reduces matches on incidental words. Short ambiguous questions can still retrieve unrelated passages, and very specific questions can miss useful single-term evidence.

For a precomputed vector collection, `HNSW(dimensions)` exposes `add(vector)` and `search(vector, limit=5, ef=32)`. Insertions return zero-based row IDs. Results are pairs of row ID and cosine. Higher `ef` broadens the search and can improve recall at the cost of more comparisons. Vectors must be nonzero lists or tuples with finite coordinates.

## Boundaries

- Supply 1–512 documents as a list or tuple. Each needs a unique nonblank string ID, string title and text, and at least one indexable token. The collection is capped at one million characters and 20,000 distinct terms. Questions can contain up to 10,000 characters.
- This is a small-collection model. Training stores a quadratic document matrix. Rebuild after changes to the corpus or vocabulary. Contextual matches depend on co-occurrence in your collection. Unknown synonyms need an alias or more examples. Stemming and word families can conflate different meanings. Approximate search can miss neighbors. Test with human-reviewed examples kept separate from vocabulary development.
- Version 2 snapshots contain original text, explicit aliases, the projection and graph in UTF-8 JSON with a CRC for accidental corruption. Rebuild version 1 term-based indexes from the source texts. Load only trusted local snapshots. Protect them like the original documents. The loader checks lengths, finite coordinates, neighbor bounds and graph connectivity, then reconstructs postings and vectors without retraining.

## Check the implementation

Run `python -B -m unittest test_retrieval test_pg_vectors` and `python -B -m doctest calder/retrieval.md` from the project root. The suite checks answer ranking, language normalization, withheld results, malformed snapshots and recall against exhaustive cosine search on a seeded synthetic collection.
