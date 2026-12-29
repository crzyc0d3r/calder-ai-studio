# Run and extend Calder

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

Use this guide to run Calder from source, understand the code or check a change. The [Docker demo](../README.md#quick-start) already includes the server and its Python dependencies.

[Python setup](#run-the-app-with-python) · [Architecture](#how-the-runtime-works) · [Search](#choose-a-vector-search-mode) · [Benchmark](#vector-search-benchmark) · [Tests](#running-the-tests) · [Troubleshooting](#troubleshooting)

## Open the local workspace

After the [Docker quick start](../README.md#quick-start) or the Python setup below, copy this address into a browser on the computer running Calder.

```text
http://127.0.0.1:48850/
```

The launcher shows five business apps and **Calder AI Studio**. Choose **RevenueGuard → Investigations** for the [billing example](../revenueguard/product.md#watch-the-walkthrough) or **Calder AI Studio** for the [delivery example](calder.md#check-a-delivery-quote).

If the page does not appear, open `http://127.0.0.1:48850/healthz`. Expect `{"ready": true}`. If you chose another port, replace `48850` in both addresses. See [startup checks](#troubleshooting) if the service is still unavailable.

## Run the app with Python

Choose this setup if you want to edit the code, use a model on your computer or run tests. Docker still runs PostgreSQL and Redis. Your Python process serves the website.

1. Complete steps 1 and 2 of the [quick start](../README.md#quick-start) to get the files and create `.env`. Keep the same folder and credentials when switching between the Docker and Python servers.
2. If you already started the Docker demo, run `docker compose stop workspace`. This frees port `48850` and leaves the database and cache running.
3. From the folder containing `run.py`, create a Python environment once. This keeps Calder’s packages separate from other projects. Use Python 3.11 or newer.

```sh
python -m venv ../calder-env
```

Activate it each time you open a new terminal. Choose the command for your shell.

| Shell | Command |
| --- | --- |
| Windows PowerShell | `..\calder-env\Scripts\Activate.ps1` |
| Windows Command Prompt | `..\calder-env\Scripts\activate.bat` |
| macOS or Linux, Bash or Zsh | `source ../calder-env/bin/activate` |

If PowerShell blocks activation, replace `python` with `..\calder-env\Scripts\python.exe` in the commands below. You can leave your shell policy unchanged.

### Start the services

```sh
python -m pip install -r requirements.txt
docker compose up -d --wait postgres redis
python -B run.py
```

Keep this terminal open. Visit the [app launcher](#open-the-local-workspace) and check that you can see five products. If you want a model, follow [Connect a model](calder.md#connect-a-model). Otherwise, start the [sample investigation](../README.md#find-a-missed-charge).

Press **Ctrl+C** to stop the Python server. You can now run `docker compose stop` to stop the database and cache. On your next visit, activate the environment and repeat the last two commands. Reinstall the packages only when the requirements change.

### Other ways to start

| Goal | What to do |
| --- | --- |
| Use a different web port | Run `python -B run.py --port 48860` and open `http://127.0.0.1:48860/`. Use the same port when checking readiness. |
| Explore Studio with one small case | Run `python -B -m calder` and try the [Atlas Museum walkthrough](calder.md#start-with-a-late-shipment) on port `48851`. |
| Inspect a saved trace without running a server | Open `viewer/trace.html` from the downloaded folder in a browser. See the [viewer guide](viewer.md). |
| Run a separate experiment | Use a new schema and port in another terminal as shown below. A schema groups tables inside PostgreSQL. |

```powershell
$env:CALDER_WORKSPACE = "demo_" + [guid]::NewGuid().ToString("N")
python -B run.py --port 48860
```

A separate experiment starts empty. Keep the generated name if you want to come back to it. The records remain in PostgreSQL after you close the terminal. See [operations](../calder/operations.md) for workers, accounts and access controls.

## How the runtime works

A question starts with a snapshot of the records this user can read. Calder chooses tools, searches the snapshot, drafts an answer, then checks the claims against the cited sources. When the evidence is insufficient it can withhold the answer. The custom Python engines and browser viewer run without LangChain or LangGraph.

![Project agents planning a search, gathering evidence and reviewing an answer](calder.svg)

| Layer | Implementation | Responsibility |
| --- | --- | --- |
| Storage | [storage.py](../calder/storage.py), [SQL migrations](../calder/migrations/), [Compose](../compose.yaml) | Pool PostgreSQL connections, apply row access policies and coordinate background work through Redis. |
| Vector library | [library.py](../calder/library.py), [index definitions](../calder/migrations/006_library_ann.sql) | Search authorized revisions with pgvector or pgvectorscale, then rerank passages and keep source offsets. |
| Execution metrics | [telemetry.py](../calder/telemetry.py), [TimescaleDB migration](../calder/migrations/005_telemetry.sql) | Track executions and model usage, group activity by UTC day and calculate latency percentiles. |
| Product server | [run.py](../run.py), [workflows.py](../workflows.py), [lab_bridge.py](../lab_bridge.py) | Load the five products, capture allowed records and check case revisions before a write. |
| Chain engine | [chain.py](../chain.py), [research.py](../research.py), [studio.py](../studio.py) | Compose tools, parallel branches, routes, templates and parsers. Record nested calls and timings. |
| Business workflow engine | [flow.py](../flow.py), [rollout.py](../rollout.py) | Advance named states, wait for decisions, resume checkpoints and validate the connected scenario. |
| Agents and teams | [runtime.py](../calder/runtime.py), [teams.py](../calder/teams.py), [supervisor.py](../calder/supervisor.py), [launch.py](../calder/launch.py) | Plan work, delegate to saved specialists, reconcile evidence, review answers and record progress. |
| Retrieval and memory | [retrieval.py](../calder/retrieval.py), [knowledge.py](../calder/knowledge.py), [memory.py](../calder/memory.py) | Index text and relationships, recall project notes and retain a revision history. |
| Evaluation | [suites.py](../calder/suites.py), [experiments.py](../calder/experiments.py), [target_eval.py](../calder/target_eval.py), [judging.py](../calder/judging.py) | Freeze suites, execute selected versions, score outputs and compare runs. |
| Model access and metering | [providers.py](../calder/providers.py), [usage.py](../calder/usage.py) | Resolve model profiles on the server, stream results and record measured usage. |
| Browser | [viewer/](../viewer/), [agent.js](../agent.js) | Share project and version selections, render the editors, inspect traces and display the product assistant. |

### Separate answers from business actions

![How an evidence question and a business decision follow separate paths](engine.svg)

Asking a question reads a snapshot. Changing a case sends a command with the version the user saw. A valid command saves the case, event and decision trace together in PostgreSQL. If another user has changed the case, the server returns HTTP 409. Reload and check the latest decision before trying again.

[Build a team](../calder/teams.md) · [Write an approval rule](graph.md) · [Add your own project](calder.md#use-the-runtime-in-python)

## Compose a small chain in Python

Open a Python shell in the repository root. This example runs without a web server. Paste the lines after the prompts (`>>>` or `...`). Lines without prompts are the expected output. The order lookup feeds two parallel steps. A route selects the response, and the returned trace records the steps that ran.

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

Read the [chain guide](chains.md) to add tools and inspect their calls. A [workflow](graph.md) can also pause and wait for a decision.

## Choose a vector search mode

There are two search choices in Studio. **Evaluate** compares ways to rank documents, such as BM25 and Hybrid. **Knowledge → Vector library** controls how the database finds passages with similar numeric representations, called vectors. Choosing an index here leaves the evaluation methods and language model unchanged.

1. Open **SupplyPilot → More → Knowledge → Vector library**. With edit access, Calder automatically prepares the current project documents.
2. Choose **Exact**, enter **Which freight route meets the deadline?** and select **Search**. Record the source IDs and passages.
3. Try **HNSW** and **StreamingDiskANN** with the same question. Check for missing results before comparing times. An approximate search can skip a useful passage.

| Mode | Setting | Use it when… |
| --- | --- | --- |
| Exact | `exact` | You need a baseline. It scores every current passage you can read. |
| HNSW | `hnsw` | You want to test a faster graph index on larger collections using pgvector. |
| StreamingDiskANN | `diskann` | You want to test a smaller, compressed index using pgvectorscale. |
| Multi-probe LSH | `lsh` | You want to group similar vectors into buckets and rescore likely matches. |

**Exact is the default at every size.** To change it, set `CALDER_LIBRARY_SEARCH=hnsw` in `.env` and restart the Python server or run `docker compose up -d --wait workspace`. Reopen the library. Workflows using the vector library inherit this setting.

The offline model uses 384 numbers per vector. HNSW and StreamingDiskANN support 384 or 768. For other sizes, use Exact or Multi-probe LSH. Maintaining both indexes and an extra vector copy costs disk space and adds work to each write. It lets you switch modes without rebuilding the library. The [library guide](../calder/library.md) covers automatic updates, neural search and document permissions.

## Vector search benchmark

For **20,000 synthetic vectors**, 95% of HNSW searches finished within **1.53 ms**. This time is called the 95th percentile, or p95. HNSW was fastest by this measure. StreamingDiskANN used **73% less index space** than HNSW. At 1,000 vectors, Exact had the lowest p95 with the same settings.

| Vectors | Search | Median | p95 | Queries/s | Recall@10 | Index | Shared buffers |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | Exact | 0.64 ms | 0.81 ms | 1,494 | 100% | 0 MiB | 1.75 MiB |
| 1,000 | HNSW | 0.72 ms | 0.92 ms | 1,350 | 100% | 1.96 MiB | 3.71 MiB |
| 1,000 | StreamingDiskANN | 1.47 ms | 1.82 ms | 660 | 100% | 0.54 MiB | 2.29 MiB |
| 20,000 | Exact | 8.07 ms | 9.33 ms | 122 | 100% | 0 MiB | 31.25 MiB |
| 20,000 | HNSW | 1.14 ms | 1.53 ms | 851 | 100% | 39.07 MiB | 70.32 MiB |
| 20,000 | StreamingDiskANN | 2.42 ms | 3.07 ms | 404 | 98.5% | 10.44 MiB | 41.69 MiB |

**How to read the results.** Recall@10 is the average fraction of the exact top ten IDs returned by a method. The benchmark measures one index at a time. Shared buffers count heap and index pages cached by PostgreSQL after each test. Peak process memory, OS cache and the full library’s storage footprint are outside this measurement.

Run the [benchmark](../calder/benchmark_vectors.py) on the host after [starting PostgreSQL and Redis](#start-the-services). Use a loopback database host and leave `CALDER_DATABASE_URL` unset. Change `--rows` to `1000` for the smaller set. Omit the last three flags to test the extension defaults.

```sh
python -B -m calder.benchmark_vectors --rows 20000 --dimensions 384 --queries 100 --warmup 20 --repeats 3 --k 10 --seed 42 --ef-search 100 --diskann-search 250 --diskann-rescore 250
```

The benchmark creates a disposable schema and verifies each query plan. One client fetches ten IDs per query against 384-dimensional vectors. Each method runs 20 warmups followed by the same 100 held-out queries three times. Timings exclude index construction, embeddings, permission filters, application reranking and model generation.

The [four recorded runs](vector-benchmark.json) include versions, settings, dataset hashes, build times and cache measurements. With 20,000 vectors, increasing the DiskANN search list and rescoring budget raised recall from 76.7% to 98.5% and increased p95 from 1.64 ms to 3.07 ms. Check the trade-off on your own documents before changing the default.

## Running the tests

Use the Python environment above with PostgreSQL and Redis running. From the project root, try `python -B -m unittest test_rollout -q` for a quick check. Look for `OK`. To check the full suite, run all three commands below. Python’s automatic discovery skips the product and investigation folders.

```sh
python -B -m unittest discover -s . -p "test_*.py" -q
python -B -m unittest bidforge.test_product supplypilot.test_product fieldsense.test_product invoiceiq.test_product revenueguard.test_product -q
python -B -m unittest revenueguard.test_analyst revenueguard.test_intake revenueguard.test_investigation revenueguard.test_benchmark revenueguard.test_baselines revenueguard.test_cases -q
```

Run the documentation examples and, with Node.js installed, the graph model and layout tests.

```sh
python -B -m doctest README.md docs/chains.md docs/graph.md docs/calder.md docs/rollout.md docs/reference.md docs/viewer.md
python -B -m doctest calder/designer.md calder/teams.md calder/library.md calder/knowledge.md calder/memory.md calder/experiments.md calder/retrieval.md calder/evidence.md calder/operations.md
node --test test_graph_layout.js test_graph_model.js
```

The test suite uses temporary PostgreSQL schemas and loopback ports. It covers session isolation, versioned runs, stale edits, blocked approvals, source restrictions, model usage, failed inference, workflow routing and paired comparisons. Passing these tests does not certify a particular external model or production environment.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The server reports storage unavailable | Check `docker compose ps` and `docker compose logs --tail 50 postgres redis`. Confirm the original `.env` credentials and [connection settings](../calder/operations.md). Check `http://127.0.0.1:48850/healthz` once the server starts. |
| Startup reports missing PostgreSQL extensions | Follow the [upgrade guide](../calder/operations.md#upgrade-from-the-pgvector-image). Preserve the old volume and restore its application schemas into the fresh TimescaleDB stack. |
| An indexed search rejects the embedding dimension | Select **Exact** or **Multi-probe LSH** for dimensions other than 384 or 768. When you change the embedding model, give it a distinct ID and restart the server. Your next neural search prepares the new vectors. |
| Port 48850 is occupied | Use `python -B run.py --port 48860` or set `CALDER_HTTP_PORT=48860` in `.env` and rerun Compose. Open the suite on the new port. |
| A previous case looks empty | Use the same workspace schema, browser profile, hostname and account. Switching from `127.0.0.1` to `localhost` changes the browser’s cookie scope. |
| The preview says Offline | Check **Settings → Models**, save the assignments, then submit a question. A preview does not start inference. |
| A saved agent still uses an older model | Open its version in Builder, select the intended writer, save a new version and select it. Update dependent team steps as needed. |
| Evaluate cannot run a team | Check for approval steps, timers, MCP access or live memory. Keep the live workflow intact and save a separate version suitable for frozen inputs. |
| A saved answer still shows the previous case | A fork uses its original records. Choose **Return to current case** before starting a new investigation. |
| The score is high but citations look incomplete | Inspect the expected IDs, negative test cases, support checks and reference answers. Compare retrieval recall with answer completeness. |
| A Docker container stopped | Run `docker compose logs --tail 50 workspace postgres redis`. If a host port is already in use, change only the conflicting port in `.env` and restart Compose. |
| The first run reports too many database connections | Close unused test servers and workers. See the [connection settings](../calder/operations.md#connection-settings) before running several processes at once. |
| An upgrade appears to have lost data | Stop new writes. Keep the original volume and credentials. Check the [migration steps](../calder/operations.md#upgrade-from-the-pgvector-image) and confirm the workspace name. |

When reporting an issue, include the app, command, steps, expected behavior and observed result. Remove credentials and customer records from examples, logs and exported traces.
