# Check an answer against its sources

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · RevenueGuard → Playground

A **citation** is the numbered link beside a claim. Follow it to see exactly what the writer used. In this example you will check one supported answer and one question that should go unanswered.

## Try a question with and without enough evidence

1. Select **RevenueGuard**. For an offline example, open **Settings → Models**, choose **All offline** and select **Save choices**. In **Playground**, choose **Project agents** and **Hybrid**.
2. Ask *When is the installation fee at Hotel 12 waived?* Choose **Run agents**. Under **Answer**, open the citation for the waiver. Find **Waiver W-12** (source ID `W12`) and check the words “only when the countersigned amendment is on file.” A rule describing the waiver does not prove that anyone signed it.
3. Open **Evidence** to see what search returned. Open **Review** to inspect the individual claims and any issues Calder detected.
4. Ask *When is payment due for WO-812?* and select **Run agents** again. The sample records give no payment deadline. Expect **Abstained**. In **Evidence → Evidence selection → Queries, channels and ranking**, check `missing` for `payment due`. Withholding the answer is the intended result.

## Inspect the source trail

For **Project agents**, open **Evidence → Evidence selection**. For a chain, look below the answer. The same information appears under `evidence` in the run data.

| On screen | In the data | What it tells you |
| --- | --- | --- |
| Retrieved | `retrieved` | Which document IDs survived ranking and filters? |
| Available to cite | `offered` | Which passages reached the writer? Their order determines the citation numbers. |
| Cited | `cited` | Which source IDs did the final answer actually reference? |
| Character count | `used` and `budget` | How much source text fit into the available space? |
| Queries, channels and ranking | `trace` | Which searches ran, what was missing and how many candidates were considered? A generated search hint can appear here. |

Project agents can cite current case facts as `case:live`. The Ask chain displays the case record separately from its numbered passages.

### Check a disputed price

In **Evaluate → Stress tests**, create the synthetic contract suite. In **Configure**, start at question 2 and request one question. The question mentions a price that belongs to another customer. Check that the answer gives the named customer's recorded fee, payment condition and work order. The other customer's order can appear under **Retrieved** without reaching the writer.

For an open question about a reported price, Calder marks the amount as unverified in the writer and reviewer prompts. The original question stays in the run. A price used as a search limit or a direct yes/no comparison stays visible to the model. The name checks use words in the question, headings and passages. Check the cited record yourself when customers have similar names or the text uses aliases.

When **Writer style** is **Direct quotations**, a single short sentence gives the writer two choices. It can quote the entire sentence with its citation or abstain. The server copies the selected text exactly. Multiple passages still support multiple claims. Project agents check the answer against the question and run the configured reviewer. A repair keeps the original citation numbers and goes through review again.

## When something is missing

| What you see | What to check next |
| --- | --- |
| A source is missing from **Retrieved** | Verify the project, spelling and record ID. Try [Hybrid search](retrieval.md#choosing-a-mode), a lower score floor or more results. A missing work order such as `WO-899` should stay unanswered. |
| A record was retrieved but unavailable to cite | Inspect the passage limit and evidence budget. Make room for the complete sentence and qualifying conditions. |
| A source was available but never cited | Check whether the answer covers every part of the question. The writer may have used another document or declined the question. |
| A model was selected but there were zero calls | A missing required detail can stop a run before inference. Check the [recorded calls](experiments.md#check-actual-model-use) and the missing fields in the trace. |

### Give the chain enough passages

In **Builder → Chains**, check **Retrieve evidence → Max sources** and **Compose the answer → Max passages for the writer**. For a three-source question, set both to three. New chains allow up to three passages by default. A saved chain can still specify one.

Choose **Open in Playground**. Enter *When is the installation fee at Hotel 12 waived, and how much is proposed for Hotel 12 in Oakland?* and select **Run chain**. Compare **Retrieved**, **Available to cite** and **Cited**. In the original demo, look for the condition in `W12` and the proposed \$1,200 in `WO-812`.

Filters and the evidence budget can reduce the passage count. The budget defaults to 6,400 characters and accepts 256–8,000. Each source supplies at most 2,400 characters. If no complete statement fits, the workflow withholds the answer. Instructions, templates, tool history and the response require additional space in the model.

## What the checks can catch

- **Wrong record.** The agents and Ask chain check codes and numbered entities against the current records. An identifier can appear in an ID, title or text. A match establishes that the identifier occurs in the collection. Ownership and authenticity still need verification.
- **Missing fact.** The checker looks for an appropriate value in the sources and again in the answer, including after a repair. An invoice amount and issue date cannot establish a payment deadline. The checker also looks for coverage of individual clauses.
- **Misleading quotation.** The audit checks citation numbers, word overlap, amounts, negation and conditions such as “only when” and “unless.” A change in meaning, an uncommon format or a nearby value of the same type can still fool these checks. Verify the original wording and test with independently reviewed examples.

For model integrations, writers in agents, chains, evidence graphs and teams can return `{"claims":null}` to decline. The run retains the retrieved records for inspection, cites none and skips automatic repair. Malformed output and an empty array fail validation.

## Try the shared retriever

Run this Python example from the repository root. It finds one order and reports a second, missing order without calling a model.

```pycon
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

Pass the options as `config["evidence"]` to a team or chain. Set the top-level `mode` to `lexical`, `dense`, `hybrid` or `graph`. Agents also accept `auto`. Set `limit` to the number of parent sources to retain. In a chain, `passages` caps how many selected sources enter the prompt. For three independent clauses, set `passages=3` and `limit` to at least three. In the default chain, lexical scoring uses domain term expansion. Advanced mode uses the same child index and fusion algorithm across the team and chain.

### What advanced retrieval changes

In **Evidence selection**, choose **Split questions and compress matching passages** to enable advanced retrieval. A *parent* is a whole document. A *child* is a shorter passage from it.

1. Calder searches the whole question and up to five additional queries drawn from its individual clauses.
2. Each query scores the child passages. The strongest child represents its parent. When the original query also matches the whole parent, 60% of the score comes from that match and 40% from the combined child rankings. Otherwise the child score stands alone.
3. The retriever checks the requested record IDs and reserves space for each clause. It keeps the position of each excerpt in its parent, including neighboring sentences when they match the question or add a condition.

This mode targets small English collections of up to 512 child passages.

## Opt in to local inference

Docker Desktop can [discover LM Studio models](../docs/calder.md#docker-desktop-and-lm-studio). Check **Knowledge → Vector library** for the embedding model. To enable Nomic pair scoring, add `CALDER_RERANK_MODEL=nomic-pairs` to your private `.env` and run `docker compose up -d --wait workspace`.

For a [private network server](../docs/calder.md#use-lm-studio-on-another-computer), load one chat model and one embedding model. In **Settings → Models**, test the connection, select **Allow network retrieval** and save. Reload open tabs. Embeddings and Nomic pair scoring use the embedding model. HyDE sends the question to the chat model for a search hint. In **Evaluate**, select LM Studio under **Inference**, then choose **Configure → Evidence selection**. Selecting **Offline** disables all three options.

For a Python server, load the models in LM Studio and replace the example IDs below. Set the variables in the same PowerShell window where you start Python. Restart the server if it is already running.

```powershell
$env:CALDER_EMBED_MODEL = 'text-embedding-nomic-embed-text-v1.5'
$env:CALDER_MODEL = 'your-loaded-local-chat-model'
$env:CALDER_RERANK_MODEL = 'nomic-pairs'
```

In **Builder → Workflows → Project agents → Evidence selection**, select only the features you need and choose **Apply & open Playground**. These features run only when enabled. Studio switches on advanced retrieval for you. In Python, include `advanced=True`.

| Evidence option | Operation |
| --- | --- |
| Neural embeddings · `neural=True` | Submit the original queries and document passages to the configured LM Studio server in batches of up to 16. Normalize embeddings, compute cosine similarity and combine the scores with the selected search method. The input prefixes target Nomic embeddings. |
| HyDE query expansion · `hyde=True` | Ask the configured LM Studio chat model for a hypothetical passage generated from the question alone. Use it as a lower-weight search query. It may contain invented facts. It is retained in the trace and excluded from the numbered evidence. The call is metered as `model.hyde`. |
| Cross-encoder reranking or Nomic joint pair scoring · `cross_encoder=True` | Rerank up to 24 parent candidates. The `nomic-pairs` setting fits a small linear head with weak title and passage labels over jointly encoded pairs. Its score contributes 25% of the combined ranking. |

To use a separately hosted cross-encoder, set `CALDER_RERANK_URL` to a full loopback HTTP URL such as `http://127.0.0.1:8989/v1/rerank` and `CALDER_RERANK_MODEL` to the identifier exposed by that server. Senders use JSON fields `model`, `query`, `documents` and `top_n`. The response must include one entry per candidate in `results` with a zero-based `index` and finite `relevance_score`. No external reranking service is bundled. Inference options require working servers and valid responses. The local embedding and reranking endpoints do not accept credentials or user-supplied URLs.

Evaluate retrieval changes on independently reviewed examples using a frozen collection. In **Evaluate → Configure**, choose a small range first. Keep the agent model assignments and questions fixed while comparing retrieval settings. See [Check actual model use](experiments.md#check-actual-model-use) for the difference between executions and model calls.
