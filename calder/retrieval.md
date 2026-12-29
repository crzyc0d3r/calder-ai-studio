# Calder AI retrieval

Choose the retrieval path that matches the lifetime of the data. Follow the [quick start](../README.md#quick-start) for Python dependencies, the PostgreSQL and Redis services.

| Collection | Where search happens |
| --- | --- |
| Agent run or evaluation snapshot | `HybridIndex` fits a small concept space in Python from the documents in that snapshot. It can run without a model endpoint. |
| [Vector library](library.md) | PostgreSQL stores versioned passages and native vectors. pgvector scores all authorized current passages or candidates from HNSW, StreamingDiskANN or multi-probe LSH. |
| [Semantic memory](memory.md#semantic-memory-in-studio) | pgvector scores embeddings for the chosen versions of a project’s notes. |
| [Knowledge graph](knowledge.md#how-the-traversal-runs) | Studio uses recursive SQL to expand an authorized set of document links. |

During migration, saved library and memory vectors move into PostgreSQL. The snapshot index described below is built from its original documents and can also be serialized by an SDK caller.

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

## Choosing a mode

| Mode | How it ranks | Useful for |
| --- | --- | --- |
| `lexical` | BM25 postings with length normalization and title terms counted twice | Names, codes and exact policy wording |
| `dense` | Cosine neighbors in a corpus-fitted concept space, reranked for concept coverage and proximity | Paraphrases and documents that share context |
| `hybrid` | Adaptive reciprocal rank fusion, then reranking with strength, coverage, proximity, title and phrase evidence | General questions |

Each hit includes the source `id`, `title`, `text`, a 0–100 `score`, raw `lexical` BM25, `dense` cosine, optional one-based ranks, `fusion`, matching literal `terms` and a `phrase` flag. Scores rank results within one mode. Use `minimum=40` to filter weak results and tune this value against separate development examples.

Three additional diagnostics explain why a query matched. `semantic_terms` maps each recognized query expression to the first equivalent expression in the passage. `coverage` measures the fraction of distinct query concepts in that passage. `query_coverage` measures the fraction found anywhere in the index. These diagnostics are included with the literal baseline as well. Only BM25 determines the baseline ranking.

## Adapt the vocabulary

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

## How it learns and searches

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
- Run `python -B -m unittest test_retrieval test_pg_vectors` and `python -B -m doctest calder/retrieval.md` from the project root. The suite checks answer ranking, language normalization, withheld results, malformed snapshots and recall against exhaustive cosine search on a seeded synthetic collection.
