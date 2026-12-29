# Your first investigation in Studio

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · SupplyPilot → Playground

Suppose a dispatcher needs to deliver two machines by noon. The cheapest quote is USD 95. Can the dispatcher take it? In this exercise you will find the answer, check the source and see how Calder reached its decision. Use the original SupplyPilot sample.

[First run](#check-a-delivery-quote) · [Choose a screen](#where-to-go-next) · [Models](#connect-a-model) · [Glossary](#glossary) · [Python API](#use-the-runtime-in-python)

## Check a delivery quote

1. In **Playground**, check that the project is **SupplyPilot** and the **Run** selector shows **Project agents**. If you opened a saved run, select **Return to current case**.
2. Enter **Which freight route meets the deadline?** Keep **Auto route** and choose **Run agents**. The first run needs no model.
3. In **Answer**, look for **Peninsula loop**, **USD 185** and **11:20**. Select the numbered citation beside that route. Check the last stop against noon. The cheaper Consolidated run reaches its last stop at **13:05**.
4. Choose **Evidence** to inspect the sources. **Review** shows the automated checks. A check can miss a subtle mistake, so read the passage yourself.
5. Choose **Inspect calls**. Open the search step to see which records were available and what the step returned. The [trace viewer guide](viewer.md) explains how to follow the exchanges.

![SupplyPilot question, execution steps and cited answer in Playground](screens/playground.png)

**Try changing the case.** Open **SupplyPilot** in the same browser profile and try the road closure in the [dispatch guide](../supplypilot/product.md). Ask again using the current case. Opening a saved run still shows the original route because Calder kept a copy of the records used at the time.

## Where to go next

The project selector controls which records and saved work you see. On a narrow screen open **Menu** first. On a wider screen look under **More** for Knowledge, Memory, Rollout and Settings.

| I want to… | Open | What to look for |
| --- | --- | --- |
| See what happened recently | **Overview** | Case preview, recent runs, calls, time and recorded costs |
| Define or edit what will run | **Builder** | Agents, tools, prompts, workflows, chains and saved versions |
| Ask one question | **Playground** | Which agent, team or chain will run, plus the answer and sources |
| Test many questions | **Evaluate** | The target, model, [reviewed labels and draft previews](../calder/experiments.md) |
| Understand a decision | **Observability** | **Runs** for saved work, **Traces** for steps, **Live monitor** for activity |
| Search the records | **Knowledge** | [Connections between documents](../calder/knowledge.md) and [passage search](../calder/library.md) |
| Find or change a note | **Memory** | [Notes and Explorer](../calder/memory.md) |
| Follow one contract across the five apps | **Rollout** | [Shared decisions](rollout.md) across departments |
| Choose a model or manage access | **Settings** | **Models** for assignments, **Operations** for [accounts and jobs](../calder/operations.md) |

## From Builder to a trace

You can start with the built-in project agents. Open Builder when you need to change what they do or create your own.

| What you need | Where to build it | Example |
| --- | --- | --- |
| A single specialist | [Agents](../calder/teams.md), then **Tools** and **Prompts** | Check delivery quotes using only the allowed documents. |
| Several people or agents taking turns | [Workflows → Team workflows](../calder/teams.md) | A planner proposes a route and a reviewer approves it. |
| A different search order for the built-in agents | **Workflows → Project agents** | Try document search before following links between records. |
| Several searches that feed one answer | [Workflows → Evidence graph](../calder/designer.md) | Compare two searches and send the combined evidence for review. |
| A repeatable sequence to answer a question | [Chains](chains.md) | Search, filter and supply up to three passages to the writer. |

Save an agent or workflow, then choose **Open in Playground**. Run it once and check the version in **Observability → Runs**. A saved version keeps its own settings. To test a revision, save and select the new version. Teams keep their original specialists until you update the steps that use them.

For a chain, use **Open in Playground** or **Use in Evaluate** to apply the current draft. The same project and browser tab carry the selection to **Ask agent**. Trial notes stay out of the product and saved evaluations. For an older single-passage chain, open **Compose the answer → Max passages for the writer** to change the limit.

### Repeat a run without changing the records

- **Replay** steps through recorded events without making new calls.
- **Fork run** runs again on a saved copy. Change one setting, such as the search method, so you can explain the difference.
- **Rerun from step** reuses earlier results and timings and runs the remaining steps again. Some older records only support starting over.
- **Run chain on snapshot** uses the saved agent sources and case facts. In the other direction, **Run project agents** in a chain trace uses the same question, eligible sources, trial passages, facts and checks with the agents’ own search settings and project memory.

New runs can make model calls. A failed chain remains available in the current view until you switch runs. Only completed chains enter history.

## Connect a model

**Offline** uses local rules and source excerpts. To generate answers with a large language model (LLM), start a model server separately. Calder includes no model weights. You can still use search, citations, traces and evaluations offline.

### Docker Desktop and LM Studio

1. In LM Studio on your computer, load one chat model and start the local server on port `1234`. For neural search, install an embedding model too.
2. Start the [Docker workspace](../README.md#quick-start). After updating an existing install, run `docker compose up -d --build --wait workspace` from the project folder. Use the same Compose project as before.
3. Open **More → Settings → Models**. Look for the chat model under LM Studio. Check **More → Knowledge → Vector library** for the embedding model. If LM Studio started late, wait ten seconds and refresh.

Calder uses Docker Desktop’s `host.docker.internal` address. It looks for a single loaded instance of each kind. If none is loaded, it uses the sole installed model of that kind. LM Studio may load that model on first use. If there are several candidates, choose an identifier explicitly. If the server is unavailable, you can work offline.

**Switching chat models** — With automatic discovery, load one chat model, wait ten seconds and refresh Studio. Check **Settings → Models** and choose the new model for the roles you want. For Chain Studio, choose **Chain writer** and save your choices. Runs already in progress keep their original model.

**Reasoning models** — Calder leaves the reasoning setting to LM Studio. When discovery reports reasoning enabled, Calder allows up to 2,048 additional tokens on standard chat tasks. Workflow limits still apply. If the model runs out of tokens, lower the reasoning effort in LM Studio or narrow the question. Calder rejects incomplete tool calls and keeps the model’s private reasoning out of the trace.

### Use LM Studio on another computer

1. Start LM Studio on the model computer. Confirm its server accepts connections from the computer running Calder. Load one chat model. Keep access limited to the machines you trust.
2. In **More → Settings → Models → LM Studio connection**, enter the **Address** and **Port** separately. For example, enter `192.168.1.25` and `1234`. Leave out `http://`, brackets and `/v1`. Use your own server’s address.
3. Select **HTTP** or **HTTPS**. HTTP sends data unencrypted. Use it only on a trusted private network. Public IPs require HTTPS and a certificate valid for that IP.
4. Choose **Test connection**. Calder reads the model list without sending your records. Check that you see the intended model. If the check fails, verify the IP, port, protocol and network access. The built-in connection expects LM Studio’s `/api/v1/models` endpoint without authentication.
5. Leave network embeddings off for chat alone. To use the server for vector search or semantic memory, allow it to receive queries, document text and notes. Choose **Save connection** and confirm the destination. Calder checks the server again before changing the address.
6. Under **Model assignments**, select **Remote · LM Studio** for the roles you want and choose **Save choices**. Try a question in Playground and [inspect the calls](#check-which-model-ran). Remote chat requires explicit selection. HyDE and watched folders remain local-only.

Your saved address applies to all five projects for your browser identity or signed-in account. It survives a container restart. Reload other open tabs after changing servers. **Use server default** clears your override. In deployments with accounts, only administrators with model access can change their own connection.

### Set the server default

Docker Desktop uses `host.docker.internal` for LM Studio on the same computer. Python uses `127.0.0.1`. To change the default for users without an override, add the settings you need to the private `.env` file next to `compose.yaml`. Keep the existing passwords. For example, to use a private network server with automatic model discovery, replace this example IP.

```dotenv
CALDER_LM_STUDIO_HOST=192.168.1.25
CALDER_LM_STUDIO_PORT=1234
CALDER_LM_STUDIO_SCHEME=http
CALDER_LM_STUDIO_DISCOVER=1
CALDER_LM_STUDIO_NETWORK_EMBEDDINGS=0
```

Set `CALDER_LM_STUDIO_NETWORK_EMBEDDINGS=1` only if you want the network server to receive text for embeddings. You can pin the default chat and embedding IDs with `CALDER_MODEL` and `CALDER_EMBED_MODEL`. Set `CALDER_LM_STUDIO_DISCOVER=0` to use only pinned models. A connection saved in Studio uses discovery at its own address and takes precedence over these defaults.

Run `docker compose up -d --wait workspace` after editing `.env`, or restart your Python process. Reload Studio. Saved offline choices stay offline.

### Python and LM Studio or Ollama

1. Follow the [Python setup](reference.md#run-the-app-with-python). Leave PostgreSQL and Redis running. Stop the Python web server with **Ctrl+C** before restarting it.
2. In LM Studio, load a model and start its local server on port `1234`. Alternatively, start Ollama on port `11434` with an installed model. Copy the exact model ID or tag.
3. In the same terminal where you will run Calder, use **one** of the settings below. Replace the example value. Then start Calder.

**Windows PowerShell**

```powershell
$env:CALDER_MODEL = 'your-loaded-model-id'
python -B run.py
```

For Ollama, replace the first line with `$env:CALDER_OLLAMA_MODEL = 'your-installed-model-tag'`.

**macOS or Linux with Bash or Zsh**

```sh
export CALDER_MODEL='your-loaded-model-id'
python -B run.py
```

For Ollama, replace the first line with `export CALDER_OLLAMA_MODEL='your-installed-model-tag'`.

Both servers can be available together. Set both variables before launching Calder. Restart the Python server when the variables change. For the standalone museum case, use `python -B -m calder` instead of `python -B run.py`.

### Decide which step uses the model

Open **More → Settings → Models**. For the simplest first test, select **All offline**, assign a model to **Writer** alone and choose **Save choices**. Stay in this project and browser tab. A fresh project can default to the first configured local model.

| Role | What the model does | What it needs |
| --- | --- | --- |
| Coordinator | Requests a permitted tool. Calder checks its arguments and returns a result with the call ID. | Native tool calling |
| Writer | Drafts an answer from numbered sources. A failed check can trigger a repair using the original excerpts. | Streaming and structured output |
| Reviewer | Checks which claims the sources support. A failed citation check still blocks the answer. | Structured output |
| Chain writer | Answers from the passages selected by the product Ask chain. Case facts appear separately. | Its own model selection and structured output |

### Check which model ran

1. Return to **Playground → Project agents** and repeat the delivery question. Opening the preview alone makes no model call.
2. Choose **Inspect calls** and open the writer’s request. Check the model name and the returned text. **Settings → Models** summarizes saved calls and token counts by role.
3. For **Evaluate**, check **Agent or team** and **Inference**. With **Project agents**, choose **Project models** for your assignments, one profile for all agent roles, or **Offline** for a comparison. A saved version uses its own settings. For chains, check **Chain writer** separately.

A missing record can stop a run before it reaches the writer. A saved report always shows the settings used at the time. **0 model calls** means no recorded request. **USD 0** can mean a local model ran at zero API cost. Calder counts reused steps once. Unknown token usage or prices can leave costs incomplete. Hardware and unsaved attempts are excluded.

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

Keep the actual credential in the named environment variable on the server. Custom HTTP profiles require a loopback address. For other custom profiles use HTTPS and select the provider explicitly. Use synthetic data and check your provider's rates before enabling it.

When you select your configured [private-network LM Studio connection](#use-lm-studio-on-another-computer), chat and evaluations can send questions, selected evidence and tool results without asking on every run. On a shared installation this applies only to an administrator’s personally saved connection. Studio still asks before using other remote providers, including in mixed workflows. RevenueGuard asks separately before sending uploaded evidence.

For optional neural search, set `CALDER_EMBED_MODEL` to a loaded embedding model’s identifier. The `CALDER_RERANK_MODEL` setting `nomic-pairs` fits a small local model that reorders title and passage matches. A separate cross-encoder can also do this. See [Evidence selection](../calder/evidence.md) for the settings and call costs.

## Glossary

| Term | Meaning in Calder |
| --- | --- |
| Agent | A role with instructions, allowed tools and an optional model. |
| Tool | An operation an agent can request, such as searching the documents. |
| Chain | A sequence of steps that turns a question and records into an answer. |
| Workflow | A set of decisions and actions. It can branch, pause or wait for approval. |
| Retrieval | Finding the records most likely to answer a question. |
| RAG | Retrieval-augmented generation. A model receives selected passages before writing an answer. |
| Citation | A numbered link to the passage used to support a claim. |
| Snapshot | A copy of the records used for a particular run. |
| Trace | The recorded steps, inputs, outputs and timings for a run. |
| Suite and labels | A set of test questions and the sources or answers each one should need. Generated labels require review. |
| Abstention | The system withheld an answer because it lacked enough evidence. |

## Start with a late shipment

**Optional standalone demo.** If you only want to explore Studio, [prepare the Python environment and services](reference.md#run-the-app-with-python) and run `python -B -m calder`. Open **Atlas Museum** at `http://127.0.0.1:48851/lab/?project=atlas&view=playground`. This case has its own records, separate from the five business apps.

1. Select **Project agents** and ask **How many projectors are ready at Harbor Depot?** Choose **Step** to follow the plan and **Continue** to finish. The stock ledger lists eight ready out of twelve ordered.
2. In **Knowledge**, select Harbor Depot to find linked records. Try another graph layout or export the view as SVG.
3. In **Observability → Runs**, open the saved investigation. Choose **BM25** and **Fork run**. Compare the documents and times for the two searches.
4. In **Evaluate**, create and preview a draft suite. Inspect a saved answer in **Claim checker**. Change a cited quantity to `999` and select **Check claims**. The original answer stays intact.
5. In **Memory**, save a procedural note with `For freight use search=lexical`. Return to the current case and ask **When does standard freight leave?** With **Auto route** selected, inspect the recall and search steps.
6. Ask **Where is SO-7777?** Atlas has order `SO-318`. The agent should withhold an answer for the missing order.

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

This example runs the built-in team without a web server. From the project folder, open Python and enter the lines after `>>>` and `...`. The first question has a source. The second asks about a missing order.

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

A passing review means automated checks found no blocking issue. Read the cited records before acting. This system is designed for small English collections. It can miss contradictions and misread quantities. Rebuild any earlier v1 index snapshots from the original text. Use independently reviewed questions when comparing methods. Search timings exclude index construction.

Standalone Studio stores records in PostgreSQL under the `calder` schema. The local demo separates projects and browser sessions. **Observability → Runs** shows the most recent 50 agent snapshots and 60 chain runs. Earlier runs and retired notes can remain in storage. Use synthetic records and inspect exported traces before sharing them.

[Run the tests](reference.md#running-the-tests) · [Read the architecture guide](reference.md#how-the-runtime-works) · [Manage access](../calder/operations.md#enable-accounts)
