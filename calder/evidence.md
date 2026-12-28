# Finding and citing evidence

Both the project agents and the product Ask chain validate order codes and numbered entities against the current source snapshot. For example, asking for order WO-899 cannot match an installation policy simply because it mentions a fee. When the record is absent, the trace identifies the missing code and the application withholds an answer. A source title or text can also supply an identifier. This check establishes that the identifier occurs in the collection. It does not verify ownership or authenticity.

Writers in agents, the Ask chain, evidence graphs and teams can explicitly decline a question by returning `{"claims":null}`. The run preserves the retrieved records for inspection, cites none of them, and skips automatic repair. A malformed answer or empty array still fails validation. Offline extraction can return a related passage that omits the requested fact. Check both retrieval and the final answer on questions about known entities with missing details.

For direct questions asking for an identifier, date, duration, deadline or address, the shared checker also looks for a compatible value. An order code alone cannot support a requested mailing address. The rules recognize a subset of English formats. They can miss uncommon formats or mistake another field of the same type for the requested one. Inspect the actual quotation. Synthetic stress tests are regression checks and should be supplemented with independently reviewed data.

## Inspect the source trail

Each completed run includes an `evidence` object.

| Field | Meaning |
| --- | --- |
| `retrieved` | Ranked parent IDs that survived the cutoff and filters |
| `offered` | IDs shown to the writer, in citation order |
| `cited` | IDs actually referenced by the final answer |
| `used` and `budget` | Characters in the offered source text and the configured limit |
| `trace` | Search terms, missing records, retrieval channels, candidate counts and any hypothetical search passage |

Agent runs can cite current case facts under `case:live`. In chains, the case record appears separately from the numbered sources. The budget applies to source text. Instructions, templates, tool history and the response take additional model context. The default budget is 6,400 characters. Allowed values range from 256 through 8,000. Each source can supply up to 2,400 characters. If no complete statement fits, the workflow withholds the answer. Check the source text before acting on an answer. The audit tests citation numbers, overlap, amounts, negation and common conditions such as “only when” and “unless”. It can still miss a change of meaning.

## Try the shared retriever

The basic options run entirely within Python. This example does not call any model.

```python
>>> from calder.evidence import retrieve, select
>>> docs = [dict(id="WO-241", title="Loading bay", text="WO-241 covers a replacement valve.")]
>>> question = "What does WO-241 cover?"
>>> options = dict(advanced=True, budget=1200)
>>> results = retrieve(question, docs, options=options)
>>> [row["id"] for row in select(question, results["hits"], options=options)]
['WO-241']
>>> retrieve("What does WO-298 cover?", docs)["trace"]["missing"]
['WO-298']

```

Pass the options as `config["evidence"]` to a team or chain. Set the top-level `mode` to `lexical`, `dense`, `hybrid` or `graph`. Agents also accept `auto`. Set `limit` to the number of parent sources to retain. In a chain, `passages` caps how many selected sources enter the prompt. For three independent clauses, set both to at least three. In the default chain, lexical scoring uses domain term expansion. Advanced mode uses the same child index and fusion algorithm across the team and chain.

Advanced mode separates explicit clauses in a compound question and searches both the full question and up to five additional queries. Each query scores smaller child passages. The strongest child represents its parent in that query. When the original query also matches the whole parent, 60% of the score comes from that match and 40% from combined child rankings. Otherwise the child score stands alone. The retriever checks the requested record IDs and reserves space for distinct clauses. The selected context contains source excerpts with offsets into the parent. Neighboring sentences may be included when they match the question or add a condition. This implementation targets small English collections of up to 512 child passages.

## Opt in to local inference

Set server environment variables before launching the suite or standalone workbench. The examples below use model IDs from your own local servers. Replace them with the IDs you have installed.

```powershell
$env:CALDER_EMBED_MODEL = 'text-embedding-nomic-embed-text-v1.5'
$env:CALDER_MODEL = 'your-loaded-local-chat-model'
$env:CALDER_RERANK_MODEL = 'nomic-pairs'
```

Select only the features needed for this run. All three options below require `advanced=True`. A configured server alone never activates them.

| Evidence option | Operation |
| --- | --- |
| `neural=True` | Submit the original queries and document passages to LM Studio on loopback port 1234 in batches of up to 16. Normalize embeddings, compute cosine similarity and combine the scores with the selected search method. The input prefixes target Nomic embeddings. |
| `hyde=True` | Ask the local LM Studio chat model for a hypothetical passage generated from the question alone. Use it as a lower-weight search query. It may contain invented facts. It is retained in the trace and excluded from the numbered evidence. The call is metered as `model.hyde`. |
| `cross_encoder=True` | Rerank up to 24 parent candidates. The `nomic-pairs` setting fits a small linear head with weak title and passage labels over jointly encoded pairs. Its score contributes 25% of the combined ranking. |

To use a separately hosted cross-encoder, set `CALDER_RERANK_URL` to a full loopback HTTP URL such as `http://127.0.0.1:8989/v1/rerank` and `CALDER_RERANK_MODEL` to the identifier exposed by that server. Senders use JSON fields `model`, `query`, `documents` and `top_n`. The response must include one entry per candidate in `results` with a zero-based `index` and finite `relevance_score`. No external reranking service is bundled. Inference options require working servers and valid responses. The local embedding and reranking endpoints do not accept credentials or user-supplied URLs.

Evaluate retrieval changes on independently reviewed examples using a frozen collection. In **Evaluate → Configure**, choose a small range first. Keep the agent model assignments and questions fixed while comparing retrieval settings. See [Check actual model use](experiments.md#check-actual-model-use) for the difference between executions and model calls.
