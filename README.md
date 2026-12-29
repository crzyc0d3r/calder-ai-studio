# Calder AI Studio · Enterprise AI in Action

**Five business applications, one hotel contract and a way to inspect every step behind an AI answer.**

Calder Coffee has promised to install espresso machines at twelve Meridian hotels. Two sites are outside the service area. One delivery is running late. A supplier has billed for machines that have yet to arrive. A signed waiver changes what Calder can charge.

Work the cases in five browser applications, build a specialist to investigate them, then follow the records, tool calls and citations behind each answer. Start offline with the built-in agent or connect a language model and compare the two runs.

**Try an audit with your own records.** [RevenueGuard Investigations](revenueguard/product.md#investigate-a-batch-of-files) matches work orders with contracts, waivers, invoices, credits and receipts. Inspect the sources behind each proposed charge, challenge a finding and export the reviewed recommendation. A separate [benchmark](revenueguard/product.md#compare-investigation-methods) compares the results against per-order labels.

Calder implements its own agents, retrieval, chains and workflow graphs. PostgreSQL stores business records and supports two specialized workloads. TimescaleDB tracks execution and model usage, while pgvector and pgvectorscale search document passages. Redis caches reports and coordinates scheduled work.

[Quick start](#quick-start) · [Five apps](#five-business-applications) · [Connected rollout](#the-connected-rollout) · [Studio](#working-in-studio) · [Models](#using-a-language-model) · [Evaluations](#evaluating-a-change) · [Architecture](#how-the-runtime-works) · [Vector search](#choose-a-vector-search-mode) · [Benchmarks](#vector-search-benchmark) · [Operations](#local-data-and-operations) · [Tests](#running-the-tests)

![SupplyPilot comparing freight options from San Jose to two hotels in San Francisco and Oakland](docs/screens/supplypilot.png)

## Quick start

Start in the folder containing [run.py](run.py). Use **Python 3.11+** and **Docker Compose** with Linux containers. Compose provides PostgreSQL 17 with TimescaleDB, pgvector and pgvectorscale, plus Redis 7. The first investigation needs no model download, API key or frontend build.

**Upgrading an existing installation?** Keep your original credentials and a backup.

- **PostgreSQL** — Follow the [database upgrade guide](calder/operations.md#upgrade-from-the-pgvector-image) before starting Compose. The new `calder_timescale` volume starts empty.
- **SQLite** — Complete steps 1 and 2, then [import the previous records](#import-an-existing-installation) before starting the application.

**1. Prepare a fresh checkout.** Generate three private passwords once. The command refuses to overwrite an existing `.env`. Keep this file out of source control.

```sh
python -c "import secrets; f=open('.env','x'); [print('CALDER_'+k+'_PASSWORD='+secrets.token_hex(32),file=f) for k in ('ADMIN','DB','REDIS')]; f.close()"
```

**2. Start PostgreSQL and Redis.** Run these commands from the same folder.

```sh
python -m pip install -r requirements.txt
docker compose up -d --wait postgres redis
```

**3. Start Calder.** Choose one command and keep the server running.

| Server | Command |
| --- | --- |
| Local Python | `python -B run.py` |
| Docker | `docker compose up -d --build --wait workspace` |

Open [Calder AI Studio](http://127.0.0.1:48850/lab/?view=overview) or [the five applications](http://127.0.0.1:48850/). The [readiness endpoint](http://127.0.0.1:48850/healthz) should return HTTP 200 with `{"ready": true}`. Links in this guide assume the default ports. Use synthetic records and keep the services on loopback.

Press **Ctrl+C** to stop a local Python server. Run `docker compose stop` to stop the containers and retain the database volume.

### Find a missed charge

1. Open [RevenueGuard Investigations](http://127.0.0.1:48850/revenueguard/investigate.html). Choose **Rules only** or a [configured local model](#using-a-language-model) and select **Load sample**. Rules use a structured agreement. A model reads the original text and checks the decisions.
2. Select **Run investigation**. Northline Foods has six orders. In the supplied records, three eligible corrections total **USD 3,701.25**. Another **USD 1,350.50** has already been invoiced and remains unpaid.
3. Select **NL-103** and open the waiver. Then inspect **NL-104**, where a USD 150.25 credit reduces the charge. **Execution** shows the model calls and tool timings. **Review log** keeps earlier evidence and decisions.
4. Try **Replace evidence** with a revised batch. Each investigation is separate from the hotel demo and its ledger. Approval records a recommendation in this workspace. It never sends an invoice.

For a larger test, [download the 100-document investigation pack](revenueguard/test_cases/RevenueGuard-100.zip?raw=true). Unzip it and open **Start here.html**. Each of the ten customers has a separate evidence folder and answer key. [Check your first draft](revenueguard/product.md#test-ten-investigations) before reviewing individual orders.

<details>
<summary>Inspect the Northline findings and the credit behind NL-104</summary>

![RevenueGuard showing a USD 3,701.25 proposal and the credit on order NL-104](docs/screens/revenueguard-investigations.png)

</details>

### Try a question with a checkable answer

1. Open [SupplyPilot](http://127.0.0.1:48850/supplypilot/) in a fresh session. The order needs two machines delivered by noon. Compare the arrival times and freight charges on the dispatch desk.
2. Open [Playground for SupplyPilot](http://127.0.0.1:48850/lab/?project=supplypilot&view=playground). Keep **Project agents** and ask **Which freight route meets the deadline?**
3. Choose **Run agents**. On the initial case, the least expensive eligible route is **Peninsula loop, USD 185, final arrival 11:20**. The USD 95 consolidated run arrives at 14:10. Open a numbered citation to see why the lower fare loses.
4. Select **Inspect calls**. In **Observability → Traces**, inspect the request, results and source IDs. The offline run should show **0 model calls**.
5. Change the road conditions in SupplyPilot. Return to the current case and ask again. Compare the new decision with the saved run. A fork of the old snapshot will still see its original records.

![SupplyPilot in Playground with a six-step execution path and cited delivery options](docs/screens/playground.png)

### Other ways to start

| Goal | Command from the repository root | What opens |
| --- | --- | --- |
| Use another port | `python -B run.py --port 48860` | [Suite on port 48860](http://127.0.0.1:48860/) |
| Learn Studio without the five products | `python -B -m calder` | [Atlas Museum](http://127.0.0.1:48851/lab/?project=atlas&view=playground), a separate projector inventory case |
| Inspect an exported trace locally | Open [viewer/trace.html](viewer/trace.html) in your browser | [Standalone trace viewer guide](docs/viewer.md) |

Use one server per port. Building the container requires the Python base image. The Compose configuration does not pass host model variables into the container. Loopback inside a container refers to that container.

## Five business applications

Each app has its own starting data, approvals and event history. Use **Activity** to review changes and **Ask agent** to question the current case. **Reset demo** restores that app's sample case and keeps its history.

| Workspace | Decision | A useful experiment | Guide |
| --- | --- | --- | --- |
| [BidForge](http://127.0.0.1:48850/bidforge/) | Can the proposal promise four-hour service? | Change staffing costs or adopt a bulletin. Check the margin and which approvals need renewal. | [Bid review](bidforge/product.md) |
| [SupplyPilot](http://127.0.0.1:48850/supplypilot/) | Which route can deliver both machines by noon? | Introduce a road closure or competing order. Compare freight, penalties and the supervisor threshold. | [Dispatch](supplypilot/product.md) |
| [FieldSense](http://127.0.0.1:48850/fieldsense/) | Which technician and part fit the machine? | Book against a shared calendar and depot. Fail a test on both heads and inspect the escalation. | [Field service](fieldsense/product.md) |
| [InvoiceIQ](http://127.0.0.1:48850/invoiceiq/) | Does the invoice match the order and receipts? | Split a receipt, apply a supplier credit and inspect the remaining hold before posting. | [Accounts payable](invoiceiq/product.md) |
| [RevenueGuard](http://127.0.0.1:48850/revenueguard/) | Which accepted installations are billable? | [Investigate files](http://127.0.0.1:48850/revenueguard/investigate.html) or reconcile the Hotel 12 waiver and a partial payment in the demo. | [Revenue audit](revenueguard/product.md) |

<details>
<summary><strong>See the proposal, service, invoice and revenue screens</strong></summary>

| BidForge · Service coverage | FieldSense · Technician dispatch |
| --- | --- |
| [![BidForge service clause with a two-site coverage gap](docs/screens/bidforge.png)](docs/screens/bidforge.png) | [![FieldSense equipment drawing, part selection and visit slots](docs/screens/fieldsense.png)](docs/screens/fieldsense.png) |
| **InvoiceIQ · Three-way match** | **RevenueGuard · Installation audit** |
| [![InvoiceIQ supplier invoice with two outstanding units](docs/screens/invoiceiq.png)](docs/screens/invoiceiq.png) | [![RevenueGuard work orders with the signed waiver alongside the ledger](docs/screens/revenueguard.png)](docs/screens/revenueguard.png) |

</details>

## The connected rollout

The [Meridian Hotels rollout](http://127.0.0.1:48850/lab/?project=revenueguard&view=rollout) gives the five product engines **one shared simulation**. The individual apps above remain independent. Work in the rollout when you want a delivery to unlock an installation or customer acceptance to release billing.

![Contract M-24 splits into a customer installation worth USD 1,200 and an independent supplier match worth USD 42,000](docs/architecture.svg)

The [16-decision walkthrough](docs/rollout.md) begins with **Attach signed agreement**. Follow the Peninsula loop to Hotels 11 and 12. Install the machine at Hotel 11, record the measured result and training, then capture customer acceptance. Only Hotel 11 is billed in this scenario.

| Checkpoint | What to verify |
| --- | --- |
| Dispatch | Both hotels receive machines under transfer `SJ-247`. The supplier invoice still has a USD 7,000 hold. |
| Installation | An unsuccessful test blocks customer acceptance. A successful test and training still need a customer signature. |
| Customer collection | Work order `WO-811` releases a USD 1,200 correction. A partial receipt leaves a balance. Overpayment is rejected. |
| Supplier posting | Receipts `GR-202` and `GR-203` release USD 3,500 each. Journal `JE-507` records USD 42,000 on each side. |

**Action agent → Prepare proposal** rehearses one deterministic command against the current revision. Review its tool arguments and evidence before approving or rejecting it. Approval authorizes one command. The server rechecks the revision and eligibility before applying it. **Investigate rollout** opens a read-only evidence investigation. The [rollout tests](test_rollout.py) exercise both successful and blocked paths.

## Working in Studio

Use **Builder** to define what runs, **Playground** for one question, **Evaluate** for a collection of labeled cases and **Observability** to see what happened. The project selector scopes the records, saved definitions and run history.

| Workspace | What you can do |
| --- | --- |
| [Overview](http://127.0.0.1:48850/lab/?project=supplypilot&view=overview) | Review the case preview, recent runs, recorded model calls, tokens, API costs and mean call time. |
| [Builder](http://127.0.0.1:48850/lab/?project=supplypilot&view=builder) | Create agents, define tool permissions and prompts, wire workflows, configure chains and reopen saved versions. |
| [Playground](http://127.0.0.1:48850/lab/?project=supplypilot&view=playground) | Select a saved version, project agents or the product Ask chain. Submit a question and inspect the answer. |
| [Evaluate](http://127.0.0.1:48850/lab/?project=supplypilot&view=evaluate) | Freeze evidence, review labels, compare methods and inspect individual failures. |
| [Observability](http://127.0.0.1:48850/lab/?project=supplypilot&view=observability) | Search by question, run ID or workflow. Filter by type. Open a trace or evaluation report, or watch the [live monitor](http://127.0.0.1:48850/lab/?project=supplypilot&view=observability&panel=monitor). |
| [Knowledge](http://127.0.0.1:48850/lab/?project=supplypilot&view=knowledge) | Explore entities and relationships. Open the [vector library](http://127.0.0.1:48850/lab/?project=supplypilot&view=knowledge&panel=library) to search and inspect project documents. |
| [Memory](http://127.0.0.1:48850/lab/?project=supplypilot&view=memory) | Search notes, revise or retire a memory and inspect its history in Explorer. |
| [Settings](http://127.0.0.1:48850/lab/?project=supplypilot&view=settings) | Assign models and view usage. The [Operations panel](http://127.0.0.1:48850/lab/?project=supplypilot&view=settings&panel=operations) manages access, jobs and audit history. |

### Build a specialist

1. In **Builder → Agents**, create an agent named `Delivery terms analyst`. Choose its writer. New agents inherit the project writer.
2. In **Tools**, enable **Document search**. Start with a single tool so you can check exactly what it returned. The order shown is the order the agent uses.
3. Open **Prompts** and give the agent a concrete instruction. For example, *Compare the quoted arrival times with the contract deadline. Cite the supporting rate sheet. If no quote meets the deadline, say so.* Review the prompt preview and save the agent.
4. In **Versions**, choose **Open in Playground**. Ask about the East Bay express rate. Check the answer, citations and recorded model usage. Open the app in the same tab to try that saved version in **Ask agent**.
5. Return to **Versions** and choose **Evaluate**. Check the selected version under **Agent or team**. Start with one question under **Configure**. Compare the recorded calls with the settings you selected.
6. To revise the agent, open it in Builder and save a new version. An existing team keeps the exact specialist version assigned to its step. Update the team explicitly when you want it to use the new version.

### Pick a workflow

| Editor | Best fit | What controls execution |
| --- | --- | --- |
| [Team workflows](http://127.0.0.1:48850/lab/?project=supplypilot&view=builder&panel=workflows) | Multiple specialists, routing and human decisions | Agent versions, delegation rules, branches, bounded loops, subteams, waits and reviews |
| [Project agents](http://127.0.0.1:48850/lab/?project=supplypilot&view=builder&panel=project) | Adjust the built-in investigation | Specialist order, retrieval mode, cutoff, score floor, graph depth and model assignments |
| [Evidence graph](http://127.0.0.1:48850/lab/?project=supplypilot&view=builder&panel=graph) | Parallel investigations with evidence review | Supervisor, specialists, mediator, writer and reviewer. Use **Run settings** to change prompts or models and compare snapshots. |
| [Chains](http://127.0.0.1:48850/lab/?project=supplypilot&view=builder&panel=chains) | A repeatable sequence for one question | Retrieval strategy, rank filters, passage count, response template and chain writer |

![The chain editor showing separate branches for searching documents and reading case records](docs/screens/chains.png)

**Create starter team** saves two specialists and opens a workflow that can pause for review. Try it in Playground. For a frozen evaluation, use a version with no waits, human approval, live memory or MCP calls. The evaluator explains why an incompatible workflow is unavailable.

[Team guide](calder/teams.md) · [Evidence graph guide](calder/designer.md) · [Memory rules](calder/memory.md) · [Knowledge graph](calder/knowledge.md) · [Vector library](calder/library.md)

### Read a trace

A **preview** uses local evidence without starting a model call. A **run** executes the selected configuration. **Replay** walks recorded events. **Fork** starts another execution on an earlier snapshot. Rerunning a step can trigger new inference and cost.

![Observability showing the coordinator, evidence and review steps of a saved SupplyPilot run](docs/screens/trace.png)

1. Open [BidForge in Playground](http://127.0.0.1:48850/lab/?project=bidforge&view=playground&panel=chain), choose **Run chain**, then **Inspect trace**. In **Messages**, select **Apply ranking rules**. Expand a returned candidate to see its score and the reason it was selected or dropped.
2. Choose **Sequence** to see when the record and search branches ran. A solid arrow represents a request. A dashed arrow carries the result. Choose an arrow to see its payload. **Trace** shows the nested calls and their relative time spans.
3. Choose **Run project agents** in the inspector to give the team the same question, eligible documents, trial passages, facts and checks. Select `documents.search` to inspect the returned documents. **Rerun from step** reuses earlier results and saves a new agent run. **Replay** simply walks through recorded events.
4. Switch to **Graph**, choose **Tool calls**, and open **Inspect exchange** from a selected node. **Export** saves the current trace as JSON. A trace can contain all the source text, prompt messages and returned data. Use synthetic records.

In **Observability → Traces → Graph**, start with **Evidence network** and select a source to see where it was ranked and whether the answer cited it. Switch to **Workflow** to see the approval loop or **Execution steps** to trace the paths that ran. Force, Layered, Radial and Circle show the same relationships from different perspectives. Drag nodes to rearrange the graph and export an SVG for review.

The [graph viewer guide](docs/viewer.md) explains keyboard controls, saved traces and the JSON format for your own networks.

### Try two runs against the same records

1. Open [RevenueGuard in Builder → Chains](http://127.0.0.1:48850/lab/?project=revenueguard&view=builder&panel=chains).
2. In **Processing order**, add **Best match only**, then **Official records only**. Under **Additional source**, enter the trial note `Signed waiver for unbilled work. How does the signed waiver affect unbilled work?`
3. Select **Open in Playground**. Keep the example question about unbilled work and choose **Run chain**. Inspect the trace. On the original records the trial note wins, the second filter drops it and the evidence gate withholds the answer.
4. In **Builder → Chains**, move **Official records only** to the top. Run the same question in Playground and choose **Inspect trace → Compare** to see why the official waiver now survives.
5. **Timeline** shows tool durations and **Decision log** shows the business checks. **Replay** steps through the recorded trace without changing the case.

The builder allows up to four ordered filters, related-term expansion, reranking, a source limit, a score threshold, a trial document, the number of cited passages and a response template. Save settings as a browser preset. When you apply the chain in Builder, the product’s **Ask agent** panel uses its settings in the same tab and project. Trial notes stay out of the product and frozen evaluations. The programming interface also supports new tools, custom branches and nested pipelines.

## Using a language model

No LLM is bundled. Without a profile, Calder schedules tools with local rules and builds answers from case facts and source excerpts. Retrieval scores, citations, workflow transitions and evaluation results remain available.

### Connect a local writer

Start the model server and load a model. Use its exact identifier in the same terminal that will start Calder. These PowerShell examples are alternatives. Restart the Python server after changing the environment.

**LM Studio** uses `http://127.0.0.1:1234/v1`.

```powershell
$env:CALDER_MODEL = 'your-loaded-model-id'
python -B run.py
```

**Ollama** uses `http://127.0.0.1:11434/v1`.

```powershell
$env:CALDER_OLLAMA_MODEL = 'your-installed-model-tag'
python -B run.py
```

Open [Settings → Models](http://127.0.0.1:48850/lab/?project=supplypilot&view=settings) and choose **Save choices**. The first configured local model is the initial choice for a new project in a fresh tab. To isolate generation, select **All offline**, assign just the writer and save.

| Role | What the model does | What to inspect |
| --- | --- | --- |
| Coordinator | Proposes a permitted next action | Tool name, validated arguments and returned tool result |
| Writer | Drafts claims with numbered citations | Offered passages, output and citation checks |
| Reviewer | Evaluates claims against evidence | Unsupported claims and any repair. A model cannot override a failed citation check. |
| Chain writer | Writes from passages selected by the product Ask chain | The separate chain assignment, ranked sources and resulting claims |

The coordinator needs tool-calling support. Writers need compatible structured responses. A model that works in free-form chat may fail one of these steps. Use **Observability → Traces** to find the failed exchange.

**How to verify inference.** Run one question that has supporting evidence. Inspect the recorded model calls, roles and tokens. The current selector describes the next run. A saved report reflects the version and calls that produced it. A missing record can stop an execution before it reaches the writer. A passing score alone says nothing about model usage.

### Optional services

| Variable | Purpose |
| --- | --- |
| `CALDER_PROVIDERS_JSON` | Server-owned profiles for compatible endpoints. Each profile specifies an ID, label, provider, model and base URL. A `key_env` entry names a separate credential variable. |
| `CALDER_EMBED_MODEL` | Loaded local embedding model for optional neural retrieval. Enable it under **Evidence selection**. |
| `CALDER_RERANK_MODEL` | Optional reranker. The `nomic-pairs` option fits a local ranking head on title and passage pairs. |
| `CALDER_LIBRARY_SEARCH` | [Default search mode](#choose-a-vector-search-mode) for the vector library and workflows that use it. Choose `exact` (default), `hnsw`, `diskann` or `lsh`. |
| `CALDER_WORKSPACE` | PostgreSQL schema for the project. Point each local worker to the same schema as its server. |
| `CALDER_ACCOUNTS` | Optional separate PostgreSQL account schema for roles, project permissions and quotas. |

The [model guide](docs/calder.md) includes endpoint and pricing examples. Remote inference can transmit selected records and incur charges. Review the confirmation before running. Costs use configured rates per million tokens. Missing usage or rates may leave a total unknown. Local profiles use zero API rates and exclude hardware costs.

## Evaluating a change

Start with [Evaluate for RevenueGuard](http://127.0.0.1:48850/lab/?project=revenueguard&view=evaluate). Choose **Create suite** and use the project records, a saved investigation or uploaded files. A whole-project snapshot can include more sources than a single question.

### Reproduce a retrieval regression

1. Generate a project draft. Under **Test cases → Import labels**, load [the RevenueGuard questions](docs/diagnostics/revenueguard.json). Check the expected IDs against the frozen records. Draft labels require review before they serve as a benchmark.
2. Select **Project agents**, choose **Offline** for a repeatable baseline and keep Hybrid as the only retrieval method. Set **Top 3** and run.
3. Run the same suite with **Top 1**. In **Experiments**, compare the two Hybrid runs. Open the question about installation fees, the Hotel 12 waiver and partial receipts.
4. That question expects `MSA`, `W12` and `CASH`. With one result, the best possible recall is one out of three. A perfect precision score at that cutoff can still miss two required records.
5. Open **Claim checker** on a selected result. Change a number in the working text and recheck it. The original report and its frozen sources remain intact.

Additional import files cover [BidForge](docs/diagnostics/bidforge.json), [SupplyPilot](docs/diagnostics/supplypilot.json), [FieldSense](docs/diagnostics/fieldsense.json) and [InvoiceIQ](docs/diagnostics/invoiceiq.json). An empty `expected` list represents a question that should return no passages.

### Know what will run

- **Project agents** run once per question per selected method. BM25, Dense, Hybrid and GraphRAG are retrieval methods. The **Inference** control sets the agent models.
- A **saved agent, team or evidence graph** runs once per question with its own saved configuration. The evaluator scores the answer after execution and keeps the answer key out of the model prompt.
- **Builder → Chains → Use in Evaluate** compares the configured chain with the selected project methods. The chain retains its own retrieval settings, ordered filters, passage count and template. The chain writer has a separate assignment. Trial notes stay outside the frozen corpus.
- **Stress tests** include synthetic conflicts, false premises, multi-hop questions and missing evidence. A 120-question suite with four methods gives **480 executions**. Each execution can make zero, one or several model calls. Start with a small range to estimate cost. **Stop** retains completed checks.

| Measure | Interpretation |
| --- | --- |
| Recall at K | Fraction of expected sources in the retrieved results. Each additional required document matters. |
| Precision at K | Relevant hits divided by the requested cutoff. Empty slots still count toward K. |
| Mean reciprocal rank | Average of the reciprocal rank of the first relevant hit. A miss scores zero. |
| Abstention | Fraction of negative cases returning zero passages. A writer declining to answer after retrieval is a separate outcome. |
| Task completion | Fraction passing the applicable execution, evidence and answer checks. A failed provider request is an execution error. |
| Claim and contradiction checks | Rules inspect citations, wording, numbers and negation. They can miss subtle conflicts or reject a valid paraphrase. |

The [evaluation guide](calder/experiments.md) explains label review, confidence intervals, paired comparisons, regression testing and report exports. The [evidence guide](calder/evidence.md) explains how retrieved passages reach the writer.

## How the runtime works

Calder implements the orchestration, search and graph viewer directly in Python and browser JavaScript. It uses no LangChain or LangGraph dependency.

![Project agents planning a search, gathering evidence and reviewing an answer](docs/calder.svg)

| Layer | Implementation | Responsibility |
| --- | --- | --- |
| Storage | [storage.py](calder/storage.py), [SQL migrations](calder/migrations/), [Compose](compose.yaml) | Pool PostgreSQL connections, apply row access policies and coordinate background work through Redis. |
| Vector library | [library.py](calder/library.py), [index definitions](calder/migrations/006_library_ann.sql) | Search authorized revisions with pgvector or pgvectorscale, then rerank passages and keep source offsets. |
| Execution metrics | [telemetry.py](calder/telemetry.py), [TimescaleDB migration](calder/migrations/005_telemetry.sql) | Track executions and model usage, group activity by UTC day and calculate latency percentiles. |
| Product server | [run.py](run.py), [workflows.py](workflows.py), [lab_bridge.py](lab_bridge.py) | Load the five products, capture allowed records and check case revisions before a write. |
| Chain engine | [chain.py](chain.py), [research.py](research.py), [studio.py](studio.py) | Compose tools, parallel branches, routes, templates and parsers. Record nested calls and timings. |
| Business workflow engine | [flow.py](flow.py), [rollout.py](rollout.py) | Advance named states, wait for decisions, resume checkpoints and validate the connected scenario. |
| Agents and teams | [runtime.py](calder/runtime.py), [teams.py](calder/teams.py), [supervisor.py](calder/supervisor.py), [launch.py](calder/launch.py) | Plan work, delegate to saved specialists, reconcile evidence, review answers and record progress. |
| Retrieval and memory | [retrieval.py](calder/retrieval.py), [knowledge.py](calder/knowledge.py), [memory.py](calder/memory.py) | Index text and relationships, recall project notes and retain a revision history. |
| Evaluation | [suites.py](calder/suites.py), [experiments.py](calder/experiments.py), [target_eval.py](calder/target_eval.py), [judging.py](calder/judging.py) | Freeze suites, execute selected versions, score outputs and compare runs. |
| Model access and metering | [providers.py](calder/providers.py), [usage.py](calder/usage.py) | Resolve model profiles on the server, stream results and record measured usage. |
| Browser | [viewer/](viewer/), [agent.js](agent.js) | Share project and version selections, render the editors, inspect traces and display the product assistant. |

### Search and memory

**BM25** rewards matching terms, subject to rarity and document length. **Dense** uses a concept space fitted to the local corpus and cosine neighbors. **Hybrid** fuses rankings and reranks candidates. **GraphRAG** uses relationships between entities and records to expand the evidence search. Scores rank candidates within a method. Tune score floors on examples separate from the final evaluation set.

Optional neural embeddings, reranking and HyDE query expansion are separate from the default local retrieval path. A HyDE generation supplies a search hint. Only retrieved records serve as citation evidence.

Episodic notes capture previous events. Semantic notes record facts or references. Procedural notes can influence routing. A memory can help rank a document but cannot stand in as a citation. See the [retrieval examples](calder/retrieval.md) and [memory journal](calder/memory.md).

### Choose a vector search mode

1. Open [Knowledge → Vector library](http://127.0.0.1:48850/lab/?project=supplypilot&view=knowledge&panel=library) for SupplyPilot. The library automatically loads the current project documents you can access.
2. Set **Search mode** to **Exact**, enter **Which freight route meets the deadline?** and choose **Search**. Check the document IDs, excerpts and number of passages scored.
3. Repeat the question with **HNSW** and **StreamingDiskANN**. Compare the returned sources with Exact. Approximate search can miss relevant passages, especially when few documents are visible to the user.

| Search mode | Setting | When to use it |
| --- | --- | --- |
| Exact | `exact` | Score every authorized current passage. Use this as the reference for other modes. |
| HNSW | `hnsw` | Use pgvector’s graph index to reduce lookup time on larger libraries. |
| StreamingDiskANN | `diskann` | Use pgvectorscale’s compressed index and rescore nearby vectors. |
| Multi-probe LSH | `lsh` | Find candidates in nearby hash buckets and rescore them with the original vectors. |

For users with edit access, the library refreshes when it opens, before each search and when a workflow reads from it. A changed project document gets a new revision. A document that leaves the project drops out of active search. Manual additions and edits stay in the library.

With a local embedding model configured, select **Use local neural embeddings** and search. Calder prepares missing passage vectors on that first search and reuses them on subsequent searches. Opening the library uses no model calls.

**Exact is the default at every size.** The dropdown controls the current library search. To change the server default, set `CALDER_LIBRARY_SEARCH=hnsw` in `.env` and restart the Python server or run `docker compose up -d --wait workspace` for the containerized server. Reopen the library to see the selection. Designer and team workflows inherit this setting when their source is the vector library. Model assignments and evaluation retrieval methods are separate controls.

HNSW and StreamingDiskANN support 384- and 768-dimensional embeddings. The offline model uses 384 dimensions. For other dimensions, choose Exact or Multi-probe LSH. Calder maintains both indexes and a second copy of each supported vector. This lets you switch modes without rebuilding the library, at the cost of extra disk space and slower writes. See the [library guide](calder/library.md) for permissions, revision handling and ranking.

### Vector search benchmark

On a local test with **20,000 synthetic vectors**, HNSW had the lowest p95 latency. StreamingDiskANN used **73% less index space** than HNSW. On the smaller 1,000-vector set, Exact had the lowest p95 with the same tuning.

| Vectors | Search | Median | p95 | Queries/s | Recall@10 | Index | Shared buffers |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | Exact | 0.64 ms | 0.81 ms | 1,494 | 100% | 0 MiB | 1.75 MiB |
| 1,000 | HNSW | 0.72 ms | 0.92 ms | 1,350 | 100% | 1.96 MiB | 3.71 MiB |
| 1,000 | StreamingDiskANN | 1.47 ms | 1.82 ms | 660 | 100% | 0.54 MiB | 2.29 MiB |
| 20,000 | Exact | 8.07 ms | 9.33 ms | 122 | 100% | 0 MiB | 31.25 MiB |
| 20,000 | HNSW | 1.14 ms | 1.53 ms | 851 | 100% | 39.07 MiB | 70.32 MiB |
| 20,000 | StreamingDiskANN | 2.42 ms | 3.07 ms | 404 | 98.5% | 10.44 MiB | 41.69 MiB |

**How to read the results.** Recall@10 is the average fraction of the exact top ten IDs returned by a method. The benchmark measures one index at a time. Shared buffers count heap and index pages cached by PostgreSQL after each test. Peak process memory, OS cache and the full library’s storage footprint are outside this measurement.

Run the [benchmark](calder/benchmark_vectors.py) on the host after step 2 of the [quick start](#quick-start). Use a loopback database host and leave `CALDER_DATABASE_URL` unset. Change `--rows` to `1000` for the smaller set. Omit the last three flags to test the extension defaults.

```sh
python -B -m calder.benchmark_vectors --rows 20000 --dimensions 384 --queries 100 --warmup 20 --repeats 3 --k 10 --seed 42 --ef-search 100 --diskann-search 250 --diskann-rescore 250
```

The benchmark creates a disposable schema and verifies each query plan. One client fetches ten IDs per query against 384-dimensional vectors. Each method runs 20 warmups followed by the same 100 held-out queries three times. Timings exclude index construction, embeddings, permission filters, application reranking and model generation.

The [four recorded runs](docs/vector-benchmark.json) include versions, settings, dataset hashes, build times and cache measurements. With 20,000 vectors, increasing the DiskANN search list and rescoring budget raised recall from 76.7% to 98.5% and increased p95 from 1.64 ms to 3.07 ms. Check the trade-off on your own documents before changing the default.

### Compose a small chain in Python

This example runs without a web server. The order lookup feeds two parallel steps. A route selects the response, and the returned trace records the steps that ran.

```pycon
>>> from chain import Tool, Parallel, Route
>>> stock = {"Alto": 4, "Vela": 0}
>>> orders = {"PO-507": "Alto", "PO-510": "Vela"}
>>> lookup = Tool("Read order", orders.__getitem__)
>>> check = Parallel(item=Tool("Identify item", str), units=Tool("Read stock", stock.__getitem__))
>>> decide = Route("Allocate", lambda row: "pick" if row["units"] else "hold",
...                pick=Tool("Pick", lambda row: "Pick " + row["item"]),
...                hold=Tool("Hold", lambda row: "Restock " + row["item"]))
>>> pipeline = lookup | check | decide
>>> run = pipeline.invoke("PO-507")
>>> run["result"]
'Pick Alto'
>>> pipeline.invoke("PO-510")["result"]
'Restock Vela'
>>> [step["name"] for step in run["spans"]]
['Read order', 'Identify item', 'Read stock', 'Allocate', 'Pick']

```

[Build a chain](docs/chains.md) · [Add a workflow and approval checkpoint](docs/graph.md) · [Integrate your own project with Studio](docs/calder.md)

### Separate answers from business actions

![Read-only evidence queries and resumable business decisions follow different execution paths](docs/engine.svg)

A question reads a snapshot. A product command submits the expected case revision. For a valid command the server saves the revised case, event and decision trace in one PostgreSQL transaction. A stale change receives HTTP 409. Reload and inspect the current records before submitting again.

## Local data and operations

| Data | Location and lifetime |
| --- | --- |
| Five-app suite | PostgreSQL schema `workspace` by default. Demo data is scoped by a browser session cookie. The cookie lasts 30 days. |
| Atlas standalone | PostgreSQL schema `calder` by default. The standalone server uses its own project and session. |
| Model assignments and selected saved version | Per project and account in the current browser tab. A saved definition keeps its own versioned configuration. |
| Chain presets | Browser local storage. A named preset can contain a trial note. Applied app settings exclude the note. |
| History | The list combines recent chain and decision runs, project-agent snapshots, saved agent and workflow runs, and evaluation reports. Older records can remain in PostgreSQL. |
| Exports | Trace JSON and reports can contain source text, prompts, model output and case details. Inspect them before sharing. |

### Read execution metrics

After a Playground run, open [Observability → Live monitor](http://127.0.0.1:48850/lab/?project=supplypilot&view=observability&panel=monitor) for the same project. Choose **Today**, **Last 7 days** or **Last 30 days** and switch between runs, p95 latency, tokens, known cost and failures.

- **Live execution** shows requests active in the current server process. Start an investigation in another tab to watch it.
- **p95 latency** includes retrieval and tools. Each Studio request and team step contributes a separate sample. The [vector benchmark](#vector-search-benchmark) times database queries alone.
- **Recorded tokens** and **Known API spend** show what the model provider reported and what Calder could price. Check the unmetered and unpriced counts before interpreting a zero.

TimescaleDB stores activity and model usage in seven-day chunks and groups history by UTC day. Records remain until an explicit [retention operation](calder/operations.md). PostgreSQL stores complete run snapshots separately.

### How writes and background work stay isolated

[Numbered migrations](calder/migrations/) run under a PostgreSQL advisory lock on first connection. The server checks the applied SQL checksums. Add a new numbered file to evolve an existing installation. Each schema contains a migration ledger. The pool resets the session before another request can use it. Row policies enforce the request owner and the document library’s access scope. Maintenance connections, worker leases and account lookup need wider access. Protect database credentials and restrict service access.

The five apps serialize concurrent changes to the same case and reject stale revisions. Independent cases can proceed concurrently. Job consumers use `FOR UPDATE SKIP LOCKED`, expiring leases and per-attempt tokens. Redis coordinates scheduler polls across processes and caches derived reports for two minutes. Each cache key includes the workspace, owner, product, revision and state. PostgreSQL retains the job queue and authoritative records.

GraphRAG follows edges from an authorized document snapshot with a recursive SQL query. Standalone in-process search and the broker’s compute-only workers can operate on supplied snapshots without database credentials. See the [retrieval guide](calder/retrieval.md) and [memory guide](calder/memory.md) for details.

To start a separate experiment, use a fresh workspace name and a different port in a new terminal.

```powershell
$env:CALDER_WORKSPACE = "demo_" + [guid]::NewGuid().ToString("N")
python -B run.py --port 48860
```

For queued investigations, start a second terminal in the default suite directory and run `python -B -m calder.worker --suite --db workspace`. If you changed the workspace name, pass that name to the worker. Match its model and account configuration to the server. The regular server starts the team scheduler itself.

The [operations guide](calder/operations.md) covers local accounts, quotas, background workers, broker setup, read-only MCP tools, optional file and HTTPS connectors, and Docker Compose. These integrations need separate configuration. The sample payments, freight, signatures and journal entries are simulations. Use synthetic data and keep the local server on loopback.

### Import an existing installation

For an existing **PostgreSQL** workspace, follow the [database upgrade instructions](calder/operations.md#upgrade-from-the-pgvector-image). The steps below apply only to legacy SQLite files.

Stop previous servers, schedulers and workers that can write to the legacy files. Keep a backup. The [one-way importer](calder/import_legacy.py) is the only application module that reads SQLite. It opens the original in read-only mode, checks its integrity, creates the PostgreSQL schema if necessary and rejects any destination that already contains application records. It compares every field after conversion, including compressed payloads and float32 vectors. Each file is a separate transaction.

Run the first command for a rehearsal. It leaves the schema ready and rolls back imported records. Run the second to persist the verified copy. For standalone Studio and the ledger replica, use the last two examples only if those files exist. Omit `--apply` to rehearse either one.

```sh
python -B -m calder.import_legacy workspace.sqlite3 --schema workspace
python -B -m calder.import_legacy workspace.sqlite3 --schema workspace --apply
python -B -m calder.import_legacy calder.sqlite3 --schema calder --apply
python -B -m calder.import_legacy sandbox-books.sqlite3 --schema sandbox_books --apply
```

For account-based installations, first import the account file into its own schema. On workspace import add `--account-source` with the original account file path and `--account-schema` with the destination account schema. Shared organization rollouts use a scope derived from this mapping. Start the app and workers with `CALDER_ACCOUNTS` set to that schema. Keep your previous browser profile and hostname to retain the original session.

## Running the tests

Start PostgreSQL and Redis as above, then run all three Python commands. The first discovers the root tests. The others name the product and investigation tests explicitly because the product folders are not regular Python packages.

```sh
python -B -m unittest discover -s . -p "test_*.py" -q
python -B -m unittest bidforge.test_product supplypilot.test_product fieldsense.test_product invoiceiq.test_product revenueguard.test_product -q
python -B -m unittest revenueguard.test_analyst revenueguard.test_intake revenueguard.test_investigation revenueguard.test_benchmark revenueguard.test_baselines revenueguard.test_cases -q
```

Run the documentation examples and, with Node.js installed, the graph model and layout tests.

```sh
python -B -m doctest README.md docs/chains.md docs/graph.md docs/calder.md docs/rollout.md
python -B -m doctest calder/designer.md calder/teams.md calder/library.md calder/knowledge.md calder/memory.md calder/experiments.md calder/retrieval.md calder/evidence.md calder/operations.md
node --test test_graph_layout.js test_graph_model.js
```

For a fast business check, run `python -B -m unittest test_rollout -q`. The test suite uses temporary PostgreSQL schemas and loopback ports. It covers session isolation, versioned runs, stale edits, blocked approvals, source restrictions, model usage, failed inference, workflow routing and paired comparisons. Passing these tests does not certify a particular external model or production environment.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The server reports storage unavailable | Check `docker compose ps` and `docker compose logs --tail 50 postgres redis`. Confirm the original `.env` credentials and [connection settings](calder/operations.md). Check `/healthz` once the server starts. |
| Startup reports missing PostgreSQL extensions | Follow the [upgrade guide](calder/operations.md#upgrade-from-the-pgvector-image). Preserve the old volume and restore its application schemas into the fresh TimescaleDB stack. |
| An indexed search rejects the embedding dimension | Select **Exact** or **Multi-probe LSH** for dimensions other than 384 or 768. When you change the embedding model, give it a distinct ID and restart the server. Your next neural search prepares the new vectors. |
| Port 48850 is occupied | Use `python -B run.py --port 48860` or set `CALDER_HTTP_PORT=48860` in `.env` and rerun Compose. Open the suite on the new port. |
| A previous case looks empty | Use the same workspace schema, browser profile, hostname and account. Switching from `127.0.0.1` to `localhost` changes the browser’s cookie scope. |
| The preview says Offline | Check **Settings → Models**, save the assignments, then submit a question. A preview does not start inference. |
| A saved agent still uses an older model | Open its version in Builder, select the intended writer, save a new version and select it. Update dependent team steps as needed. |
| Evaluate cannot run a team | Check for approval steps, timers, MCP access or live memory. Keep the live workflow intact and save a separate version suitable for frozen inputs. |
| A saved answer still shows the previous case | A fork uses its original records. Choose **Return to current case** before starting a new investigation. |
| The score is high but citations look incomplete | Inspect the expected IDs, negative test cases, support checks and reference answers. Compare retrieval recall with answer completeness. |

## License

[MIT](LICENSE) · Copyright © 2026 crzyc0d3r.
