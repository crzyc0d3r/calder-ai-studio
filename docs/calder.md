# Calder AI Studio

Investigate a business question, follow its sources and replay the decision one step at a time. Follow the [quick start](../README.md#quick-start) to install the Python dependencies and start PostgreSQL with pgvector and Redis. The standalone investigation can run without an API key or model download.

## Start with a late shipment

From the project root, run the following command.

```sh
python -B -m calder
```

Open the [Atlas Museum Playground](http://127.0.0.1:48851/lab/?project=atlas&view=playground) and select **Project agents**. The museum needs twelve projectors for a Friday installation. Harbor Depot has eight ready. Can a reviewer tell which parts of the answer come from the stock ledger, the supply order or the current case?

1. Choose **Step** to see why the coordinator picked a search method. Step once more and inspect **Recall memory**. Choose **Continue** to finish. Click a numbered citation to read its source.
2. In **Knowledge**, select Harbor Depot. Switch between Force, Layered, Radial and Circle to see the same network from different angles. Export the current view as SVG.
3. Open **Observability → Runs** and reopen the completed investigation. Select **BM25**, then **Fork run**. Compare the two finished runs to see which documents and timings changed. The fork uses the original records and captured memories.
4. In **Evaluate**, check **Agent or team** and **Inference** before choosing **Save & run**. Review the recorded model calls and open a failed question to compare retrieved and expected sources. In **Claim checker** for a saved answer, change the quantity in a cited line to `999` and choose **Check claims**. The check leaves the original answer intact.
5. Return to the current case. In **Memory**, save a procedural note containing `For freight use search=lexical`. Ask `When does standard freight leave?` in **Auto route**. Inspect the archivist's output, then the search step.
6. Try `Where is SO-7777?`. The demo has order SO-318. The team should withhold an answer for the missing order.

![Planning, search, evidence review and repair in Calder AI](calder.svg)

## Create your own team

Open **Builder → Agents** to define a role, writing style and tool permissions. Use **Builder → Workflows → Team workflows** for branches, loops, delegation and checkpoints. Open **Knowledge → Vector library** to index your sources, then review results. **Observability → Live monitor** shows live work and past requests.

[Team guide](../calder/teams.md) · [Vector library and evaluations](../calder/library.md) · [MCP, workers and identity](../calder/operations.md)

## From Builder to a trace

1. In **Builder → Agents**, create a specialist. Use **Tools** to choose sources and call order, and **Prompts** to set responsibilities and writing instructions. Save the agent. Open **Versions** to find it again or edit a copy.
2. Select **Open in Playground**, ask a question and run the selected version. Choose **Evaluate** to check that version against a collection of frozen cases. The selection also follows you to the product’s **Ask agent** panel in the same project and browser tab.
3. Under **Observability → Runs**, open the workflow run. Inspect calls, handoffs, citations and token counts in **Traces**. Choose **Open in Builder** to return to the workflow.

**Builder → Workflows** has three editors. Use **Builder → Workflows → Team workflows** for branching and delegation, **Project agents** for the built-in investigation order, and **Evidence graph** for parallel investigations and review. In an evidence graph, open **Run settings** to change the model or prompt and compare two runs on the same snapshot.

[Evidence graphs and memory](../calder/designer.md) · [Shared retrieval and citations](../calder/evidence.md) · [Accounts, connectors and workers](../calder/operations.md)

For local neural retrieval, load a suitable embedding model in LM Studio. Before starting the server, set `CALDER_EMBED_MODEL` to its identifier. The optional `CALDER_RERANK_MODEL` value `nomic-pairs` trains a small local ranking head from title and passage pairs. A separately hosted cross-encoder can be configured instead. Select the desired options under **Evidence selection**. Previewing a case stays offline.

## Trace a conversation

In **Playground**, select **Project agents**, choose **Run agents**, then **Inspect calls**. Select a handoff or tool to see the exact request and response. Use **Sequence** to see measured message order or **Trace** to search requests, responses and errors. Switch to **Raw JSON** for the complete selected record. Model calls show the submitted messages and any token counts reported by the provider.

**Rerun from step** starts a new agent run at the selected checkpoint. The trace marks reused steps and includes their original timings. Older snapshots may only support restarting from step one. **Run chain on snapshot** runs the default chain against the archived agent sources and case facts. **Builder → Chains** lets you change filters, ranking and the response template.

To go the other way, open **Playground**, select **Product Ask chain** and choose **Run chain**. Choose **Inspect trace** and then **Run project agents** in the inspector. The agents receive the same question, eligible library, trial passages, facts and checks. They use their own retrieval settings and project memory. A chain that fails remains inspectable in the browser until you switch runs. Only completed chains enter history.

## Connect a model

Load a model in LM Studio, start its local server on port 1234, then start Calder from the same PowerShell session in which you set the model ID. Substitute the identifier reported by your server.

```powershell
$env:CALDER_MODEL = 'your-loaded-model-id'
python -B -m calder
```

For Ollama on port 11434, set `CALDER_OLLAMA_MODEL` to a model tag. Both servers can be configured together. The integrated suite starts with `python -B run.py`. The standalone command above starts only Calder. Restart the application after changing the environment. Model weights are separate.

In **Settings → Models**, choose a profile for each role and select **Save choices**. The first configured local model is the initial selection for new Studio runs. **All offline** followed by **Save choices** restores rule-based scheduling and source excerpts. Choices apply to this project in this tab. A paused run keeps its original settings. Opening a preview never starts inference.

In **Evaluate**, select **Project agents** and **Inference → Project models** to use those assignments. Choose **Offline** to run a baseline, or use one profile for the coordinator, writer and reviewer. The selection stays in effect across runs. Saved agents, team workflows and evidence graphs use the models and tools from the specific version you select. A saved report describes the run that produced it, even after you change the settings for the next run.

| Role | What to inspect |
| --- | --- |
| Coordinator | Requests a permitted function through native tool calling. Calder checks the name and arguments, executes the tool and returns the result with its call ID. |
| Writer | Streams a draft of structured claims with numbered citations. A failed citation check can trigger a repair using source excerpts. |
| Reviewer | Examines the claims against selected evidence. A model cannot override a failed citation check. |
| Chain writer | Uses passages selected by the chain. Case facts remain separate from generated claims. |

Open **Inspect calls** to follow requests, tool results, draft text and review decisions. **Settings → Models** totals saved calls for the current browser session and project, with input and output tokens by role. Reused steps count once. API costs use configured USD rates per million tokens. Missing usage or rates can make a total unknown. Local presets use zero API rates. The estimate excludes hardware and unsaved attempts.

### Additional providers

Set `CALDER_PROVIDERS_JSON` to an array of server profiles. Each endpoint must implement Chat Completions at `base_url/chat/completions`. Choose a model that supports streaming, the structured output format for its role and native tool calls for the coordinator. This example uses a placeholder host and illustrative rates.

```powershell
$env:CALDER_PROVIDERS_JSON = @'
[{
  "id": "review",
  "label": "Review model",
  "provider": "Example",
  "model": "your-review-model-id",
  "base_url": "https://api.example.com/v1",
  "key_env": "REVIEW_API_KEY",
  "input_per_million": 1.25,
  "output_per_million": 5
}]
'@
```

Keep the actual credential in the named environment variable on the server. Only loopback endpoints may use HTTP. Remote endpoints require HTTPS and explicit selection. Studio asks for confirmation before sending questions, selected records or tool results to a remote provider. Use synthetic data and check your provider's rates before enabling it.

## What runs locally

| Component | How it works |
| --- | --- |
| [Agent runtime](../calder/runtime.py) | A coordinator hands shared state to specialists for recall, search, graph traversal, case analysis, writing and review. It can skip a tool, change strategy on weak evidence, retry once, repair a draft once or abstain. A run has a 14-action ceiling. |
| [Retrieval](../calder/retrieval.md) | BM25 handles exact terms. A latent embedding model learns co-occurrence patterns from this collection. An HNSW index finds cosine neighbors. Hybrid search fuses ranks and reranks for coverage, phrases and title matches. |
| [GraphRAG](../calder/knowledge.md) | English extraction rules identify entities, references and relationships. Shared entities connect documents. Results retain paths and supporting quotes, including character offsets. |
| [Memory](../calder/memory.md) | PostgreSQL records episodes, versioned reference notes and procedural rules. Recall uses term overlap and recency. A relevant reference note can promote an eligible source. A memory never becomes a citation. |
| [Evaluation](../calder/experiments.md) | Generate and review cases, freeze the sources, run specialist workflows and compare versions. Inspect retrieval, claim support, contradictions, tool use and regressions. |
| [Workbench](../calder/lab.py) | Edit the workflow, inspect actual step outputs and timings, resume checkpoints, compare runs and download a JSON trace. Open a trace in the [offline viewer](../viewer/trace.html). |

**Builder → Workflows → Project agents** lets you drag or move tools, disable optional roles, choose a score floor and limit the graph to one through three hops. Search must precede graph traversal. The editor also accepts up to eight additional passages with a combined limit of 10,000 characters. Start each with a title and separate passages with a line containing `---`. Additions belong to that experiment.

The framework includes a [chain engine](chains.md) for composable tools, parallel branches and routes, plus a [workflow engine](graph.md) for state transitions and human approval checkpoints. These can run independently of the agent team.

## Use the runtime in Python

```pycon
>>> from calder.runtime import Team
>>> docs = [
...     {"id": "PO-18", "title": "Courier agreement",
...      "text": "A courier upgrade costs $240 and requires approval."},
...     {"id": "STOCK", "title": "Warehouse inventory",
...      "text": "Eight projectors are ready at Harbor Depot."}]
>>> team = Team(docs)
>>> first = team.advance(team.start("What does PO-18 say about the courier?"))
>>> first["events"][0]["agent"], first["method"]
('Coordinator', 'lexical')
>>> state = first
>>> while state["status"] == "running":
...     state = team.advance(state)
>>> state["answer"]
'A courier upgrade costs $240 and requires approval. [1]'
>>> state["audit"]["passed"], state["sources"][0]["id"]
(True, 'PO-18')
>>> team.run("Where is PO-99?")["status"]
'abstained'
>>> trace = team.trace(state)
>>> len(trace["spans"]) == len(state["events"])
True

```

Keep checkpoints on the trusted side of your application. Resume them with the same documents, facts and checks. To integrate a new case, supply `Workbench` with a project catalog and a `capture(owner, project, question)` function. For full-project evaluation the question can be `None`. Return a dictionary with `version`, `docs`, `facts` and `checks`. The [museum sample](../calder/lab.py) shows the expected data. Use an empty expected-ID list for a question that should have no evidence.

## How to interpret a result

- A review pass indicates that the text passed heuristics. A passage can share words with a question yet concern a different subject. The checker can miss contradictions and misinterpret quantities. Review the underlying records before acting.
- The workbench targets small English collections. The embedding model combines a business vocabulary, aliases and corpus co-occurrence. Rebuild any earlier v1 index snapshots from their source text. Generated examples need independent review. Timings exclude index construction, and measurements on one project do not establish performance on other organizations’ data.
- Use synthetic data only. Standalone mode listens on loopback and saves runs and notes to PostgreSQL schema `calder`. A browser cookie scopes data by session and project. **Observability → Runs** shows the latest 50 agent snapshots and 60 chain runs. Retired notes and older snapshots remain on disk. The database and downloaded traces can contain original text. This demo has no production identity system.

## Check your copy

```sh
python -B -m unittest test_calls test_providers test_usage test_designer test_teams test_cluster test_library test_challenges test_operations test_evidence test_comparison test_pairwise test_agent_models test_team_calls test_studio_bridge test_calder_runtime test_retrieval test_knowledge test_memory test_lab test_graph test_chain test_datasets test_judging test_experiments test_target_eval test_launch
python -B -m doctest docs/calder.md docs/graph.md docs/chains.md calder/memory.md calder/experiments.md calder/retrieval.md calder/evidence.md
node --test test_graph_layout.js test_graph_model.js
```

The browser uses plain JavaScript. Node is only needed for the JavaScript test suites. The integration tests for the business apps skip when the app adapter is absent.

[MIT license](../LICENSE)
