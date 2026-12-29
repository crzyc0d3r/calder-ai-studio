# Knowledge graph

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → More → Knowledge → Knowledge graph

A knowledge graph is a map of records and the people, places or things they mention. Each point is a **node**. A line between two points is an **edge**. Use the map when a customer appears in one record and their equipment appears in another.

## Find the Hotel 12 waiver

1. Select **RevenueGuard → Knowledge → Knowledge graph**. In **Find a node**, type `Waiver` and choose **Waiver W-12**.
2. Select **Isolate neighbors**. Look for **Hotel 12** among the connections. Follow a connection to inspect the other end, then use **Show all** to restore the map.
3. Under **Indexed sources**, open **Waiver W-12**. The text says the waiver requires a countersigned amendment on file. The connection tells you where to look. It cannot tell you whether someone has actually signed the amendment.
4. To try a different view, switch from **Force** to **Layered**, **Radial** or **Circle**. These controls change the layout and leave the records unchanged. See the [graph viewer guide](../docs/viewer.md) for navigation and export.

If the map is sparse, search for a document title and read its text under **Indexed sources**. Common terms can be omitted to keep the map readable. The [vector library](library.md) searches stored passages separately.

## When to use GraphRAG

Select **Project agents** and **GraphRAG** in **Playground**. Run a question, then inspect the retrieved passages under **Evidence**. GraphRAG expands a search by following links from matching records. Each jump to another record is a **hop**. A longer path can uncover supporting information or introduce unrelated records. Check [what reached the writer](evidence.md#inspect-the-source-trail).

## Follow a two-step connection

**For Python developers.** Run this example after the quick start. It uses a temporary PostgreSQL schema. Search for the supplier *Lark Systems* and follow the records to sensor *HZ-430*.

```pycon
>>> from calder import storage
>>> from calder.knowledge import KnowledgeGraph
>>> from calder.testing import workspace
>>> docs = [
...     {"id": "A", "title": "Design", "text": "Lark Systems supplies Blue Cedar."},
...     {"id": "B", "title": "Production", "text": "Blue Cedar operates Grey Harbor."},
...     {"id": "C", "title": "Telemetry", "text": "Grey Harbor uses HZ-430."},
... ]
>>> g = KnowledgeGraph(docs)
>>> with workspace() as schema, storage.connect(schema, owner="reviewer"):
...     hits = g.search("Lark Systems", hops=2, limit=3)
>>> sensor = next(hit for hit in hits if hit["id"] == "C")
>>> sensor["path"]
['A', 'B', 'C']
>>> sensor["expanded_terms"]
['Blue Cedar', 'Grey Harbor']
>>> [(step["source"], step["target"]) for step in sensor["steps"]]
[('A', 'B'), ('B', 'C')]

```

The first step links A to B through Blue Cedar. The second links B to C through Grey Harbor. The result for C has no direct match for the original name. Its path explains why a reader might want to inspect the sensor record. A connection alone cannot establish that Lark Systems purchased that specific sensor.

## Supply a domain vocabulary

Continue in the same Python session. Add alternate names for one company so searches for its code and its full name can reach the same records.

```python
g = KnowledgeGraph(
    docs,
    aliases={"Blue Cedar": ["BC Trading", "BC-101"]},
    domains={"supplier": ["Lark Systems"], "operator": ["Blue Cedar"]},
)
assert g.search("BC-101", hops=0)
print(g.stats())
network = g.network()
```

An alias key is the name to display for all of its spellings. Each spelling can resolve to one label. Matching is case insensitive. The recognizer also reads parenthesized acronyms when the initials match and the expansion is unambiguous in the corpus. Explicit vocabulary takes precedence. Other candidates include capitalized names, model numbers, identifier references, domain names, monetary amounts and recurring terms. Basic English plural variants share a lexical term.

## Inspect evidence

The graph viewer accepts the JSON object from `network()`. Document nodes use `doc:` IDs and entity nodes use `entity:` IDs. Each entity includes its domain, observed spellings and supporting document IDs.

| Edge kind | Meaning |
| --- | --- |
| `mention` | A document names an entity. |
| `relation` | A sentence connects two entities with a recognized predicate such as “supplies” or “operates.” |
| `shared` | Two documents mention a common entity. This undirected association appears once in the export and works in either direction during retrieval. |

Each edge includes a `provenance` list. Its `document` and `field` identify the source. Python character offsets `start` and `end` use an exclusive end, so `record[field][start:end]` reproduces the exact quote. A relation retains up to four supporting sentences. Review the original wording, including qualifications and dates. The English predicate rules skip common negations, conditionals, questions and sentences longer than 1,500 characters. They can miss relationships or identify an ambiguous subject. The graph does not establish the truth or current validity of a source.

## Rank records

- `search(question, seeds=(), hops=2, limit=5)` returns full documents with scores and paths. An explicit list of seed IDs restricts initial anchors to those records. Earlier seeds have higher initial weight. With no seeds, matching words and entities anchor the search. With no matches, the result is empty.
- Direct relevance gives more weight to rare terms and named entities. A title match contributes twice the term count of a body match. Expansion follows the strongest shared-entity paths, discounting each hop. Links backed by local predicates receive extra weight. The final score combines 60% direct relevance and 40% path strength on a 0–100 scale. Scores rank candidates and carry no probability interpretation.
- `matched_terms`, `matched_entities` and `evidence` describe direct matches. `path` holds document IDs. `steps` contain the bridge names, supporting mention offsets and any selected local relations. `expanded_terms` lists the unique bridge labels. A direct hit has a one-document path.
- `stats()` counts documents, entities, mentions, predicates, shared links, nodes and edges. The relationship count includes predicates and shared links.

## How the traversal runs

For a request with a PostgreSQL connection or workspace identity, Calder submits only the authorized graph’s node IDs, edge strengths and initial weights to a `WITH RECURSIVE` query. It skips cycles and keeps the strongest path per destination at each depth. The final query chooses the best depth per destination. Calder then attaches the original excerpts and offsets. Zero-hop and disconnected requests need no SQL traversal.

PostgreSQL stores the underlying business records and library revisions. The graph is derived from each request’s source snapshot. An import preserves those records, so no separate graph file needs to be migrated. Replaying a frozen evaluation cannot pull in an edge from a newer source. An SDK call outside a workspace and a remote worker without database credentials walk their supplied links in memory.

## Operating limits

Build separate snapshots for each authorized set of records. The index trusts the records passed to it and keeps the graph in memory for that snapshot. Rebuild after a permission or source change. Exports and hits contain original text and should stay within the same access boundary.

Use unique nonempty string IDs, nonblank titles and string text. A snapshot accepts up to 500 records and two million combined title and text characters. Queries allow 4,000 characters, zero to six hops and one to 100 results. Use zero hops to inspect lexical or seed-only results.

The viewer budget is 1,000 nodes and 4,000 edges. The graph prioritizes explicit and shared entities, keeping up to eight concepts per document, two ordinary repeated topics, five cross-document links per record and 650 predicate links overall. Broad boilerplate connections are suppressed. A document can still match lexical search when its entity was omitted. Change the vocabulary or split a large library into focused collections to improve recall.

## Check the implementation

Run `python -B -m doctest calder/knowledge.md` and `python -B -m unittest test_knowledge test_pg_vectors` from the project root. The tests compare SQL and in-process paths, inspect proof offsets and check that a removed bridge cannot connect two records.
