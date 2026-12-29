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

Calder sends requests to a model server using **Chat Completions**. You can use a local model, a hosted provider or both. **All offline** uses rules and source excerpts without calling a model.

### Add a model manually

1. Open **More → Settings → Models**. Switch off **Automatic discovery** if you want to skip LM Studio checks. Profiles you add manually and models pinned in the server environment remain available.
2. Choose **Add model** and enter the model ID your server expects. You can give the profile a display name and provider name. They are labels. The URL determines where the request goes.
3. Select the URL type and paste your server address. Check the request URL shown below the field.

   | URL type | Example input | Where Calder sends the POST |
   | --- | --- | --- |
   | Base URL | `http://127.0.0.1:1234/v1` | `http://127.0.0.1:1234/v1/chat/completions` |
   | Exact endpoint | `https://gateway.example.org/team/infer?api-version=2025-01-01` | The same address, including the path and API version |

   Use the exact option for custom gateways. A standard URL ending in `/chat/completions` works without repeating the suffix. The endpoint must accept Chat Completions messages and return Chat Completions JSON or a compatible event stream. Legacy text completions and Responses use different formats.

4. Choose **Authentication**. For a server that needs no key, keep **No credential**. To enter a key directly, select **API key until server restart**. Choose **Bearer token**, **api-key**, **x-api-key** or **Custom header**. A custom header sends the value as entered. For example, use `Authorization` and include the prefix yourself if the server uses another scheme. You can also select a credential configured on the server.
5. Set any **Generation and reasoning** options. Under **Pricing and API options**, choose the token field and structured response mode the server supports. For remote workflows with a spending limit, enter both rates in USD per million tokens. Use zero only when the model is free.
6. Select **Save model**. You can save while the provider is offline. Open the saved profile and choose **Test connection** to send one short synthetic prompt. This uses the saved settings and sends no project documents. A remote test requires confirmation and may incur a charge.
7. Choose the model under **Model assignments** and select **Save choices**. Ask a sample question in **Playground** and open **Inspect calls**. Check tool calls and structured answers for the role you selected. The connection test only checks a text response.

Use HTTPS for public servers. From Docker Desktop, `http://host.docker.internal:1234/v1` reaches a server on your computer. Private IPs and container service names can use HTTP without a key. Credentials require HTTPS outside the local computer. Keep secrets out of URLs. Query parameters are limited to API version selectors such as `api-version` and `version`.

Open a saved profile to edit, duplicate or remove it. **Duplicate** lets you compare two settings for the same model. Give each version a descriptive name, such as *Short answers* and *Detailed review*. In **Evaluate → Configure**, add the other profile as a comparison writer. Saved workflows reference profiles by ID. Editing a profile affects later runs. Removing a profile leaves the past results in place and requires a new selection for future runs.

| Setting | Effect |
| --- | --- |
| Temperature | Overrides the workflow temperature. Leave it blank to use the workflow value. Choose **Omit temperature** for servers that reject this parameter. |
| Top k, Top p, Min p | Limit which tokens the model considers. Leave a field blank to omit it. Start by changing one setting at a time. |
| Seed and penalties | Set a sampling seed or adjust repetition, frequency and presence penalties. The server decides which options it supports. |
| Reasoning depth | **Provider default** sends no effort override. Choose **Off** or an effort level supported by your model. |
| Max tokens and extra reasoning tokens | A specified maximum replaces the normal allowance for each role. Extra tokens are added when reasoning is enabled. The workflow budget still applies. |
| Streaming | **Off** requests one complete JSON response. **On** requests server-sent events. Disable the usage option separately if a server rejects it. |
| Structured responses | **JSON schema** requests the schema directly. **JSON object** asks for JSON and puts the schema in the prompt. **Prompt only** omits the response format field. Calder still validates the answer. |

**Temporary keys** stay in the running Calder server’s memory. They are specific to your account, workspace, profile, URL and header. Re-enter the key after restarting the server, duplicating the profile or changing its destination or header. Use a server credential for separate worker processes or a persistent setup.

**Server credentials** stay outside the browser and saved run reports. For a custom provider, add a binding to your private `.env` beside `compose.yaml`. Replace these placeholders with the actual API base URL and key. Use a distinct binding name for each endpoint. Never commit this file.

```dotenv
CALDER_MODEL_KEYS_JSON='{"gateway":{"label":"Team gateway","base_url":"https://api.example.com/v1","api_key":"replace-with-your-private-key"}}'
```

Restart the Python process or run `docker compose up -d --wait workspace` after changing server credentials. The **Team gateway** entry only works with the matching request URL. To bind a key to a custom path, use the full URL in `base_url` and add `"url_mode":"exact"`. For a raw key header, add `"auth_header":"api-key","auth_scheme":"raw"`. The default is a Bearer token in `Authorization`. Adding or changing a model in Studio requires no server restart.

### Docker Desktop and LM Studio

1. In LM Studio on your computer, load one chat model and start the local server on port `1234`. For neural search, install an embedding model too.
2. Start the [Docker workspace](../README.md#quick-start). After updating an existing install, run `docker compose up -d --build --wait workspace` from the project folder. Use the same Compose project as before.
3. Open **More → Settings → Models**. Look for the chat model under LM Studio. Check **More → Knowledge → Vector library** for the embedding model. If LM Studio started late, wait ten seconds and refresh.

Calder uses Docker Desktop’s `host.docker.internal` address. You can load several chat models together. Wait ten seconds and refresh **Settings → Models**. Use **Test connection** to list them, then choose a primary model if you want a default for local chat or HyDE. With several chat models and no primary, assign each role explicitly.

Open a model under **Model settings**. Choose its reasoning effort, tool behavior and writer style, then select **Save model settings**. These settings apply to your projects on this server. **Provider default** leaves the corresponding option out of the request. Supported effort levels vary by model. Extra tokens increase the output allowance when reasoning is explicitly enabled or the server reports it enabled. Workflow budgets still apply.

**Parallel** lets a coordinator request independent tools in the same turn. For example, it can look up documents and read case facts together. A graph search that needs the lookup result must wait for it. **One at a time** limits that model to a single tool per turn. **Required** asks the coordinator to call a tool. Use it only with models that support that option.

### Use LM Studio on another computer

1. Start LM Studio on the model computer. Confirm its server accepts connections from the computer running Calder. Load one chat model. Keep access limited to the machines you trust.
2. In **More → Settings → Models → LM Studio connection**, enter the **Address** and **Port** separately. For example, enter `192.168.1.25` and `1234`. Leave out `http://`, brackets and `/v1`. Use your own server’s address.
3. Select **HTTP** or **HTTPS**. HTTP sends data unencrypted. Use it only on a trusted private network. Public IPs require HTTPS and a certificate valid for that IP.
4. Choose **Test connection**. Calder reads the model list without sending your records. Check that you see the intended model. If the check fails, verify the IP, port, protocol and network access. The built-in connection expects LM Studio’s `/api/v1/models` endpoint without authentication.
5. Leave **Allow network retrieval** off for chat alone. To use the server for vector search or semantic memory, load one embedding model and allow it to receive queries, document text and notes. On a trusted private network this also permits HyDE to send questions to the chat model when you select that option. Choose **Save connection** and confirm the destination.
6. Under **Model assignments**, select **Remote · LM Studio** for the roles you want and choose **Save choices**. Try a question in Playground and [inspect the calls](#check-which-model-ran). Remote chat requires explicit selection. Watched folders remain local-only.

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

Set `CALDER_LM_STUDIO_NETWORK_EMBEDDINGS=1` only if you want the network server to receive text for embeddings and, on a trusted private network, questions for HyDE. For Nomic pair scoring, also set `CALDER_RERANK_MODEL=nomic-pairs` and load a Nomic embedding model.

You can pin the default chat and embedding IDs with `CALDER_MODEL` and `CALDER_EMBED_MODEL`. Set `CALDER_LM_STUDIO_DISCOVER=0` to use only pinned models. A connection saved in Studio uses discovery at its own address and takes precedence over these defaults.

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

Open **More → Settings → Models**. For the simplest first test, select **All offline**, assign a model to **Writer** alone and choose **Save choices**. Stay in this project and browser tab. For Chain Studio, select **Chain writer** separately.

| Role | What the model does | What it needs |
| --- | --- | --- |
| Coordinator | Requests permitted tools. Calder checks dependencies and returns a result for each call ID. | Native tool calling |
| Writer | Drafts an answer from numbered sources. A failed check can trigger a repair using the original excerpts. | Streaming and structured output |
| Reviewer | Checks which claims the sources support. A failed citation check still blocks the answer. | Structured output |
| Chain writer | Answers from the passages selected by the product Ask chain. Case facts appear separately. | Its own model selection and structured output |

### Check which model ran

1. Return to **Playground → Project agents** and repeat the delivery question. Opening the preview alone makes no model call.
2. Choose **Inspect calls** and open the writer’s request. Check the model name and the returned text. **Settings → Models** summarizes saved calls and token counts by role.
3. For **Evaluate**, check **Agent or team** and **Inference**. With **Project agents**, choose **Project models** for your assignments, one profile for all agent roles, or **Offline** for a comparison. A saved version uses its own settings. For chains, check **Chain writer** separately.

A missing record can stop a run before it reaches the writer. A saved report always shows the settings used at the time. **0 model calls** means no recorded request. **USD 0** can mean a local model ran at zero API cost. Calder counts reused steps once. Unknown token usage or prices can leave costs incomplete. Hardware and unsaved attempts are excluded.

### Connect Cerebras

1. Pick a model ID your account can access from the [Cerebras model catalog](https://inference-docs.cerebras.ai/models/overview). Check that it supports the [Chat Completions options](https://inference-docs.cerebras.ai/api-reference/chat-completions) needed for its role.
2. Add `CEREBRAS_API_KEY=your-private-key` to the server’s private `.env`. Restart the Python server or run `docker compose up -d --wait workspace`. Keep the key out of Git.
3. Open **Settings → Models → Add model**. Select **Server · Cerebras** under **Authentication** to fill in the base URL. Under **Pricing and API options** choose **max_completion_tokens**. Enter the display name, model ID and, for budgeted workflows, the model’s input and output rates under **Pricing and API options**. Choose the generation options the model supports and save.
4. Assign the model to **Writer** and select **Save choices**. Try a sample question in **Playground**. Review the confirmation before sending evidence to the provider, then open **Inspect calls** to verify the model and usage.

To define several models on the server instead, set `CALDER_CEREBRAS_MODELS` to their comma-separated IDs. The optional `CALDER_CEREBRAS_INPUT_PER_MILLION` and `CALDER_CEREBRAS_OUTPUT_PER_MILLION` values apply to that entire list. Use manual profiles for individual rates.

### Choose a workflow strategy

In **Builder**, open the workflow graph and choose **Run settings**. Assign the models, choose a **Reasoning strategy** and check the call, token and cost limits. The strategy controls how models collaborate. Each model’s reasoning effort is a separate setting.

| Strategy | How the answer is produced |
| --- | --- |
| Direct | The writer drafts from the evidence. With no writer, Calder returns excerpts. |
| Plan and answer | A coordinator plans lookups and the writer uses that plan to cover each part of the question. |
| Reflect and revise | A critic checks the first draft and the writer revises it. The writer can also serve as critic. |
| Debate | Two to four profiles draft concurrently. A critic identifies disagreements and the writer synthesizes the answer. |
| Evidence consensus | A record needs support from a strict majority of the checked drafts. The writer can cite only those records. With no majority, Calder abstains. Two configurations of one model can share the same errors. Agreement on sources does not prove a claim. |
| Route to one model | Pick a writer and alternatives. Route by question complexity, enabled reasoning, measured project latency or estimated cost. The selected model also handles any repair. |

With two participants, debate needs four calls for drafting, critique and synthesis. A model planner, review or repair can add calls. Check **Inspect trace** for the actual requests. Choose **Save version** to run the same graph in **Playground** or **Evaluate**. For a fair comparison, run two versions on the same reviewed questions and inspect errors, citations, time and usage. Frozen evaluations exclude live project memory and feedback-based rerouting.

### Additional providers

Set `CALDER_PROVIDERS_JSON` to an array of server profiles. Use `base_url` for an API base. For a complete request URL, also set `"url_mode":"exact"`. Each profile can set `auth_header`, `auth_scheme` and `output_mode` (`schema`, `json` or `prompt`). Choose a model that supports the structured output format for its role and native tool calls for the coordinator. Set `stream` to `false` if the server requires a single JSON response. This example uses a placeholder host and illustrative rates.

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
