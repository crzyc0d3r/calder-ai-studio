# Calder AI Studio

Build an agent, ask it a business question and check its answer against the original records. Calder includes five working examples, from reviewing a bid to finding work that never made it onto an invoice.

[Watch the demo](#watch-a-billing-investigation) · [Explore the five apps](#five-business-applications) · [Install Calder](#quick-start) · [Browse the guides](#guides)

## Watch a billing investigation

[![Play the 90-second RevenueGuard walkthrough. Three proposed charges total USD 3,701.25.](docs/demo/walkthrough.svg)](docs/demo/revenueguard-walkthrough.mp4?raw=true)

**[Watch or download the video (MP4, 1:30)](docs/demo/revenueguard-walkthrough.mp4?raw=true)** · [Chapter guide](revenueguard/product.md#watch-the-walkthrough) · [Sample files (ZIP)](docs/demo/revenueguard-sample-files.zip?raw=true) · [Exported audit (CSV)](docs/demo/revenueguard-sample-audit.csv)

A customer has six work orders, a signed waiver and a partial invoice. Watch RevenueGuard read the agreement, match the records and explain why only three orders need corrections. The recording has on-screen captions and no audio. If it downloads, open the MP4 in your video player.

- **See what the model did.** A local model extracted terms and checked the proposed charges. Inspect [both calls](docs/demo/revenueguard-execution.png) and [the signed waiver](docs/demo/revenueguard-waiver.png). The approval is simulated.
- **Compare four methods.** On a separate set of 27 structured orders, adding model review left the rules score unchanged. [See the results and limitations](revenueguard/product.md#compare-investigation-methods).
- **Try it yourself.** [Run the same case without a model](#find-a-missed-charge) or [test ten more customers](revenueguard/product.md#test-ten-investigations) with [100 sample documents and answer keys](revenueguard/test_cases/RevenueGuard-100.zip?raw=true).

**Downloaded the repository?** Open `docs/demo/index.html` in your browser for the video, chapter controls and a breakdown of each benchmark error. You can use it before installing Calder.

## Five business applications

Each app has its own sample records. **Activity** shows what changed. **Reset demo** restores that app’s sample case and keeps its history.

| App guide | Decision to make | Screenshot |
| --- | --- | --- |
| [BidForge](bidforge/product.md) | Can we promise four-hour service at every hotel? | [Review a bid](docs/screens/bidforge.png) |
| [SupplyPilot](supplypilot/product.md) | Which route can deliver two machines by noon? | [Handle a delay](docs/screens/supplypilot.png) |
| [FieldSense](fieldsense/product.md) | Which technician and part can fix this machine? | [Schedule a repair](docs/screens/fieldsense.png) |
| [InvoiceIQ](invoiceiq/product.md) | Does the supplier’s invoice match what arrived? | [Resolve an invoice hold](docs/screens/invoiceiq.png) |
| [RevenueGuard](revenueguard/product.md) | Which completed jobs still need billing? | [Check charges and payments](docs/screens/revenueguard.png) |

### Follow one contract across all five apps

In the [Meridian Hotels walkthrough](docs/rollout.md), a signed work order lets the team bill a hotel USD 1,200. The supplier’s USD 42,000 invoice still needs two receipts. Follow the two paths to see why one approval cannot release both payments.

![A hotel contract moves from bid to delivery and installation. Customer billing and supplier payment have separate approval steps.](docs/architecture.svg)

## Working in Studio

The five apps use the same [custom Python runtime](docs/reference.md#how-the-runtime-works). An agent can search records, pass relevant passages to a language model and cite them in its answer. This is **retrieval-augmented generation (RAG)**. You can inspect the search and test it on its own, even without a model.

| Goal | Where to look |
| --- | --- |
| Choose who answers and what they can do | [Build an agent or team](calder/teams.md) and [connect the steps](docs/chains.md) in **Builder**. |
| Ask one question and verify the source | [Try a delivery question](#ask-an-agent) in **Playground** and [open a citation](docs/screens/playground.png). |
| Understand a surprising answer | Follow [the execution trace](docs/screens/trace.png) in **Observability** to see which tools ran, which passages came back and whether a model answered. |
| Compare changes across many questions | In **Evaluate**, [review the expected answers and sources](calder/experiments.md) before relying on the scores. Generated labels start as drafts. |

**Try a search that looks successful but misses evidence.** In the [six-question evaluation exercise](calder/experiments.md#try-a-comparison-without-a-model), a question needs three records. The first result is relevant, yet two parts of the question go unanswered. Compare the top result with the top three.

## Quick start

All five apps include fictional records. You can try them without an API key or model download. The demos never send invoices or place orders.

**Upgrading?** Keep your original `.env` file and back up your data. Follow the [PostgreSQL upgrade](calder/operations.md#upgrade-from-the-pgvector-image) or [SQLite import](calder/operations.md#import-an-existing-installation) before starting the new app.

### 1. Get the files

You need **Python 3.11 or newer** to create the local passwords and **Docker** to run the app. Start Docker Desktop with Linux containers, or use Docker Engine with Compose.

On the [Calder GitHub page](https://github.com/crzyc0d3r/calder-ai-studio), choose **Code → Download ZIP** and extract the archive. Open the folder containing `compose.yaml` and `run.py`.

- **Windows** · In File Explorer, type `powershell` in the folder’s address bar and press **Enter**.
- **macOS or Linux** · Open Terminal, type `cd` followed by a space, drag the extracted folder into the window and press **Enter**.

If you prefer Git, run these commands instead of downloading the ZIP.

```sh
git clone https://github.com/crzyc0d3r/calder-ai-studio.git
cd calder-ai-studio
```

### 2. Create local passwords once

Check that `python --version` and `docker compose version` both print a version. If your computer uses `python3`, substitute it for `python`.

Copy the whole command below and press **Enter**. It creates three private passwords in `.env` and prints nothing on success. If that file already exists, skip this step. Keep it private.

```sh
python -c "from secrets import token_hex; f=open('.env','x'); f.writelines('CALDER_'+k+'_PASSWORD='+token_hex(32)+chr(10) for k in ('ADMIN','DB','REDIS')); f.close()"
```

### 3. Start the demo

```sh
docker compose up -d --build --wait workspace
```

Docker starts the database, cache and app together. The first run may take several minutes. When it finishes, [copy the launcher address into your browser](docs/reference.md#open-the-local-workspace). You should see five apps and **Calder AI Studio**. In Docker Desktop you can also open the published port for **workspace**.

Run `docker compose stop` to pause the demo and keep your data. To return, run `docker compose up -d --wait workspace` in the same folder. Docker Desktop can [discover chat and embedding models in LM Studio](docs/calder.md#connect-a-model). You can also [run the server in Python](docs/reference.md#run-the-app-with-python).

## Find a missed charge

A customer has six work orders. Some work was already billed and one fee was waived. How much should the customer be billed now?

1. From the app launcher, choose **RevenueGuard → Investigations**. Choose **Rules only** and select **Load sample**.
2. Select **Run investigation**. Look for **USD 3,701.25** in proposed corrections. The **USD 1,350.50** under **Open invoices** is already billed. Count it separately.
3. Open **NL-103** to see why the signed waiver brings its charge to zero. Then open **NL-104**. A credit of USD 150.25 reduces the fee from USD 1,450.50 to **USD 1,300.25**.

![RevenueGuard’s sample investigation with three proposed corrections and the credit on NL-104](docs/screens/revenueguard-investigations.png)

Try the [100 sample documents](revenueguard/test_cases/RevenueGuard-100.zip?raw=true) next. Extract the ZIP and open **Start here.html**. The [investigation guide](revenueguard/product.md#test-ten-investigations) explains which files to load and when to check the answer key.

## Ask an agent

1. From the launcher, choose **Calder AI Studio**. Switch to **SupplyPilot** and open **Playground**. Select **Project agents** and ask **Which freight route meets the deadline?**
2. Select **Run agents**. In the original case, **Peninsula loop** is the cheapest route that reaches both hotels by noon. It costs **USD 185** and arrives at the second hotel at **11:20**. The USD 95 route arrives at **13:05**.
3. Open a numbered citation to check the evidence. Choose **Inspect calls** to see the search, the records returned and any model requests.

### Using a language model

Open **More → Settings → Models → Add model** to [connect a Chat Completions endpoint](docs/calder.md#add-a-model-manually). Paste the exact request URL or an API base URL, enter the model ID and choose how to authenticate. Use **Test connection** to send a sample prompt. You can assign different models and generation settings to the coordinator, writer and reviewer. See the guides for [LM Studio on another computer](docs/calder.md#use-lm-studio-on-another-computer), [Cerebras](docs/calder.md#connect-cerebras) and [server-managed models](docs/calder.md#additional-providers).

For a first comparison, run the same question with **All offline** and then with a model assigned to **Writer**. Open **Inspect calls** to see the difference. To have several models work on one question, [choose a workflow strategy](docs/calder.md#choose-a-workflow-strategy). See [model setup](docs/calder.md#connect-a-model) for embeddings and Ollama.

## Guides

| I want to… | Start here |
| --- | --- |
| Understand the screens and terminology | [Studio walkthrough](docs/calder.md) · [Glossary](docs/calder.md#glossary) |
| Build an agent or connect specialists | [Agents and teams](calder/teams.md) · [Evidence graphs](calder/designer.md) |
| Choose passages for an answer and inspect tool calls | [Chains](docs/chains.md) · [Trace and graph viewer](docs/viewer.md) |
| Compare answers and check for mistakes | [Evaluation lab](calder/experiments.md) · [Evidence and citations](calder/evidence.md) |
| Search documents and explore relationships | [Search methods](calder/retrieval.md) · [Vector library](calder/library.md) · [Knowledge graph](calder/knowledge.md) |
| Save, find or revise a note | [Project memory](calder/memory.md) |
| Extend Calder in Python | [Architecture and tests](docs/reference.md) · [Write a workflow](docs/graph.md) · [Vector benchmarks](docs/reference.md#vector-search-benchmark) |
| Manage access, background jobs or data | [Operations](calder/operations.md) |

## Troubleshooting

- **The site won’t open.** Run `docker compose ps` from the project folder. Wait for `postgres`, `redis` and `workspace` to show `healthy`. If a service stops, see the [startup checks](docs/reference.md#troubleshooting).
- **My saved case looks empty.** Return in the same browser profile, using the same address, project and account. A private window starts a separate session.
- **My model is missing or the run says offline.** Check [which model ran](docs/calder.md#check-which-model-ran). A preview does not call the model.

Use synthetic records. Exports can include original text and prompts. Keep the demo on your computer and inspect files before sharing them.

[MIT license](LICENSE) · Copyright © 2026 crzyc0d3r.
