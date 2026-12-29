# Operate a local Calder workspace

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · More → Settings → Operations

You can run the sample cases without a worker, broker or account. This guide is for the person who runs the server. The five-app suite and standalone Atlas share the same tools.

| Task | Go to |
| --- | --- |
| Check whether the app is working | [Check service health](#check-service-health) · [Troubleshooting](../docs/reference.md#troubleshooting) |
| Find records, inspect usage or change a port | [Where data lives](#where-data-lives) · [Connection settings](#connection-settings) · [Read execution metrics](#read-execution-metrics) |
| Continue work in the background | [Local worker](#run-a-background-investigation) · [Broker and workers](#distribute-investigations) · [Container cluster](#start-an-optional-container-cluster) |
| Restrict access | [Accounts and roles](#enable-accounts) · [Identity gateway](#connect-an-identity-gateway) |
| Add read-only data or tools | [File or HTTPS connector](#read-business-data-through-a-connector) · [MCP tools](#try-read-only-mcp-tools) |
| Manage existing records | [Retention](#trace-retention-and-sensitive-data) · [PostgreSQL upgrade](#upgrade-from-the-pgvector-image) · [SQLite import](#import-an-existing-installation) |

**Keep the demo local.** Use synthetic records. By default, each browser session has administrator capabilities. Before considering any shared deployment, review access controls, network protection, backups, service supervision and capacity.

## Check service health

1. From the project folder, run `docker compose ps`. Expect `postgres` and `redis` to show `healthy`. If you used the Docker quick start, `workspace` should also be healthy.
2. Open the suite health check at `http://127.0.0.1:48850/healthz`. HTTP 200 and `{"ready": true}` mean the server can reach its dependencies. For Atlas, use port `48851`.
3. If you see HTTP 503, check the database, cache and account configuration. If the page will not open at all, check the port and whether the server is running. For Docker, inspect `docker compose logs --tail 50 workspace postgres redis`. For Python, read the error in the server terminal.

The readiness check verifies the selected PostgreSQL schema, a vector query, Redis `PING` and any configured account schema and identity proxy. It makes no calls to model providers, connectors or external tools. To check a Python installation from the command line, run `python -B -m calder.cluster check --url http://127.0.0.1:48850`.

## Where data lives

| Data | Location and lifetime |
| --- | --- |
| Five-app suite | PostgreSQL schema `workspace` by default. Demo data is scoped by a browser session cookie. The cookie lasts 30 days. |
| Atlas standalone | PostgreSQL schema `calder` by default. The standalone server uses its own project and session. |
| Model assignments and selected saved version | Per project and account in the current browser tab. A saved definition keeps its own versioned configuration. |
| Chain presets | Browser local storage. A named preset can contain a trial note. Applied app settings exclude the note. |
| History | The list combines recent chain and decision runs, project-agent snapshots, saved agent and workflow runs, and evaluation reports. Older records can remain in PostgreSQL. |
| Exports | Trace JSON and reports can contain source text, prompts, model output and case details. Inspect them before sharing. |

PostgreSQL 17 stores cases, jobs, traces, vectors, checkpoints and accounts in the `calder` database. A **schema** is a named group of tables. A **volume** is the storage Docker keeps between restarts. The current PostgreSQL volume is `calder_timescale`, usually prefixed by the Compose project name. Keep the folder, Compose project name and credentials consistent between runs.

Redis holds temporary results and coordinates scheduling. A report can stay cached for two minutes. The cache key includes workspace, owner, product, revision and state. PostgreSQL holds the durable records and job queue.

### How Calder separates requests

- On the first connection, `calder_app` applies [numbered SQL migrations](migrations/) under a database lock. Calder checks the saved checksums. Add a new migration when changing a schema.
- Each request sets its workspace and owner. PostgreSQL policies restrict access to rows. The connection pool resets the session before reuse. Maintenance and job handling can cross owner boundaries, so protect service credentials.
- Two changes to one case run in order. An outdated submission receives HTTP 409. Reload the case before trying again. Changes to different cases can proceed independently.
- Graph searches follow links in a permitted set of records. A standalone search or a broker’s compute worker can use a supplied snapshot without database credentials.

## Connection settings

The defaults below match [compose.yaml](../compose.yaml). Keep passwords in the private `.env` file. Pass optional process settings to the terminal that starts each server or worker. Compose only forwards the variables listed in its service configuration.

| Setting | Default and purpose |
| --- | --- |
| `CALDER_PG_HOST`, `CALDER_PG_PORT` | Host Python connects to `127.0.0.1:55432`. App containers use `postgres:5432`. |
| `CALDER_REDIS_HOST`, `CALDER_REDIS_PORT` | Host Python connects to `127.0.0.1:56379`. App containers use `redis:6379`. |
| `CALDER_ADMIN_PASSWORD`, `CALDER_DB_PASSWORD`, `CALDER_REDIS_PASSWORD` | Compose needs three distinct secrets. The PostgreSQL administrator password is for database initialization. The app uses the other two. |
| `CALDER_DATABASE_URL`, `CALDER_REDIS_URL` | Optional full connection URLs for Python processes. Each takes precedence over the corresponding host settings. Protect URLs that contain credentials. |
| `CALDER_LIBRARY_SEARCH` | Server default for [library searches](library.md) and library-backed workflows. Choose `exact` (default), `hnsw`, `diskann` or `lsh`. |
| `CALDER_POOL_SIZE` | Maximum PostgreSQL connections per Python process, 16 by default. Budget for every process when sizing the server. |
| `CALDER_WORKSPACE` | Schema used by the server, local worker and broker. The suite defaults to `workspace` and Atlas defaults to `calder`. |
| `CALDER_ACCOUNTS` | Optional separate schema for accounts and permissions. Set this in each process environment as described [below](#enable-accounts). |

**If a connection times out**, check how many servers and workers are running. Each process has its own connection pool. You can try `$env:CALDER_POOL_SIZE = '5'` in a PowerShell test terminal before launching a process. Keep enough database connections available for other workers and maintenance.

## Read execution metrics

Open **Observability → Live monitor** in the project you just used. Choose **Today**, **Last 7 days** or **Last 30 days**.

- **Live execution** shows requests active on this server. Start an investigation in another tab to watch it.
- **p95 latency** is the time within which 95% of the measured work finished. It includes search and tools. Each Studio request and team step contributes a sample. The [vector benchmark](../docs/reference.md#vector-search-benchmark) measures database queries alone.
- **Recorded tokens** and **Known API spend** summarize what providers reported and Calder could price. Check the unmetered and unpriced counts before drawing conclusions from a zero.

TimescaleDB groups events by UTC day and stores activity and usage in seven-day chunks. Seven days is a storage interval. Records remain until [retention](#trace-retention-and-sensitive-data) removes them. Full snapshots, transactions and approvals live in ordinary PostgreSQL tables. The benchmark reads cache usage through a restricted `pg_buffercache` function in [the initialization SQL](../docker/init.sql).

## Run a background investigation

A **worker** is a separate process that picks up questions you queue. Use one when you want to submit a question now and inspect the result later. Queued questions always use the offline agents. They cannot call a language model, grant approvals or change business records.

1. Follow the [Python setup](../docs/reference.md#run-the-app-with-python) and leave the server running. A Docker workspace already running on the same port can serve the website instead. Use the same database, workspace, account and connector settings in each terminal.
2. Open another terminal in the project folder. Activate the same Python environment and run the matching worker command.

| Application | Server | Worker |
| --- | --- | --- |
| Five applications or a single product | `python -B run.py` | `python -B -m calder.worker --suite` |
| Standalone Atlas | `python -B -m calder` | `python -B -m calder.worker` |

3. Open **More → Settings → Operations**, check **Worker health** and queue a question. For SupplyPilot, try **Which freight route meets the deadline?** For Atlas, ask **How many projectors are ready at Harbor Depot?**
4. Open the completed job. Check its revision, answer, references and steps. You can see jobs for the current account and project. Press **Ctrl+C** in the worker terminal when you finish.

Use `--once` to check the queue once and exit. To select a different schema, pass `--db schema_name` and match the web server. The worker reads the records it can access when work begins. A retry can see newer records.

### How retries and cancellations work

- Each operation key identifies one request within an account and project. Reusing a key with different inputs fails. The queue allows 25 outstanding jobs per account.
- Each worker claims one job at a time with `FOR UPDATE SKIP LOCKED`. It commits that claim before reading sources. Other workers can take different jobs.
- A worker reports its status while polling. Its claim lasts 45 seconds and renews every 15 seconds. Only abandoned claims retry automatically, with up to three attempts. A new claim blocks late results from an earlier attempt.
- Cancellation prevents a result from being published even if the worker finishes. Failed jobs keep a generic error message.

### Saved teams have their own scheduler

The web server starts this scheduler automatically. A Redis lock named `calder:<schema>:scheduler` allows one process to check a workspace for work. The lock expires in ten seconds after a crash. The process releases the lock before executing a step. PostgreSQL stores the checkpoint and claim. A stale worker cannot overwrite a cancelled or reassigned step. If execution stops mid-step, the next scheduler marks the step failed to avoid repeating a call.

## Distribute investigations

Use a **broker** when workers should compute an answer without direct database access. The broker reads PostgreSQL for them. It takes a fresh snapshot under the account’s document policy and sends only the redacted case materials, question, method and lease to a trusted worker over HTTP. The worker computes the offline answer without workspace storage or connector credentials. The broker checks identity, lease and result shape before accepting the report. **Settings → Operations → Worker health** distinguishes local and broker workers and shows their latest heartbeat. The list expires entries after 90 seconds, so a finished one-shot worker may remain visible briefly.

For a local demonstration, start the suite normally. In another PowerShell window at the same project root, run the following commands. The temporary token passes to both child processes through the environment.

```powershell
$env:CALDER_BROKER_TOKEN = python -B -c "import secrets; print(secrets.token_urlsafe(32))"
$broker = Start-Process python -ArgumentList '-B','-m','calder.cluster','broker','--suite' -WindowStyle Hidden -PassThru
python -B -m calder.cluster check
python -B -m calder.cluster worker --url http://127.0.0.1:48921
```

For Atlas, omit `--suite`. To override the default schema explicitly on a broker or local worker, use `--db schema_name` and match the server’s workspace. Stop the foreground worker with Ctrl+C and close the example broker with `Stop-Process -InputObject $broker`. Use `--once` on a worker for a single poll. Keep the web server, local worker and broker on the same account schema and connector settings. With accounts enabled, set `CALDER_BROKER_ORG` on the broker to one provisioned organization before launch, for example `meridian`. Use a separate broker, port and token per organization. Keep remote workers in a clean environment with just the relevant token and optional CA.

Only loopback HTTP is allowed for a demo. A non-loopback broker requires accounts, an explicit organization, `--host`, `--cert` and `--key` for TLS. Workers use an HTTPS origin and verify the certificate against system roots or the CA bundle in `CALDER_CLUSTER_CA`. Limit ingress to the trusted worker network and give workers a separate, randomly generated token per broker through your secret manager. Anyone holding that token can request work and supply answers for the organization. Trust and supervise every worker. This is a single broker with a durable queue. It has no database replication or automatic broker failover.

## Enable accounts

The local demo grants administrator access to the active browser session until you configure `CALDER_ACCOUNTS`. Enable accounts to give people different permissions.

1. Choose an account schema separate from your workspace. Start the name with a letter. Use up to 48 lowercase letters, digits and underscores.
2. In PowerShell, create an administrator and an operator. Each command prompts twice for a passphrase of 12–256 characters. No default credentials are bundled.

```powershell
$env:CALDER_ACCOUNTS = 'calder_accounts'
python -B -m calder.operations create --accounts $env:CALDER_ACCOUNTS --org meridian --name alex --role admin
python -B -m calder.operations create --accounts $env:CALDER_ACCOUNTS --org meridian --name riley --role operator --daily 30 --calls 60 --allow 'atlas=DEPOT,PO-18' --allow 'revenueguard=W12,MSA'
```

3. Set **the same account schema** in the server, local worker and broker environments before starting them. Pass `$env:CALDER_ACCOUNTS` explicitly to the process. For containerized services, configure their `environment` entries as well.
4. Reload the site, sign in using organization, username and passphrase, and select **Settings → Operations** to review role, activity, quotas or sign out. Names are case-insensitive.

The account schema stores salted scrypt verifiers. Sessions expire after eight hours. Login attempts for an identity are limited to six in five minutes. Removing the environment variable restores unrestricted local demo mode for that process, so keep it set for all processes using protected data.

| Role | Permitted activities |
| --- | --- |
| Admin | Run, edit, approve and review the owner’s trace retention. |
| Operator | Run and edit records. |
| Reviewer | Run and approve proposals. |
| Viewer | Read available records and previews. |

### What people can see

Personal runs, source snapshots, jobs, memories, suites and individual product simulations use a private account scope. To complete an isolated simulation that requires both editing and approval, use an administrator. The connected rollout in the five-application suite uses a shared organizational timeline for separate operators and reviewers with access to all five products. It retains independent checks for each action.

Omitting `--allow` grants access to all project documents. Providing it makes a closed list. Add `--allow 'atlas=*'` to allow the entire project. Restricted accounts receive only matching document IDs and lose computed summaries, product controls and checks that may reveal other material. Changing a grant creates a new private scope. Old sessions, queued jobs, trace IDs and earlier snapshots become inaccessible to that account. Old rows remain in PostgreSQL.

### Change permissions

**This replaces existing permissions.** The following command replaces the example operator’s grants and revokes old sessions. Supply every project restriction and limit that should remain in force.

```powershell
python -B -m calder.operations grant --accounts $env:CALDER_ACCOUNTS --org meridian --name riley --role operator --daily 30 --calls 0 --allow 'atlas=DEPOT' --deny model --deny connector
```

The repeatable `--deny` option supports `model`, `jobs`, `connector`, `mcp`, `memory`, `evaluation` and `product`. These controls restrict tools and operations within the app. Access to local files and Python processes remains under operating-system control.

Authenticated accounts default to 100 run attempts and 200 model requests per UTC day. Set a limit to zero to block consumption. A run request, individual manual step, fork, experiment or queue submission reserves one run unit. Model requests are metered independently, including failed calls and enabled retrieval inference. The operations journal records request counts, reasons for access denials and job transitions. **Settings → Models** uses a separate ledger for saved token usage and configured API prices.

## Connect an identity gateway

An existing identity-aware reverse proxy can map a signed-in employee to a previously provisioned Calder account. Configure `CALDER_ACCOUNTS`, an exact HTTPS public origin such as `CALDER_PROXY_ORIGIN=https://studio.example` and a private `CALDER_PROXY_TOKEN` of at least 32 random URL-safe characters in the server environment. Setting either proxy variable disables local sign-in and anonymous sessions. Leave both unset for the local password flow.

1. Keep the application on loopback. The trusted proxy must run on that host, terminate TLS, authenticate every request with its identity provider and own session expiration, CSRF defenses and logout.
2. Strip all incoming `X-Calder-*` headers. Inject exactly one `X-Calder-Proxy-Token`, `X-Calder-Org` and `X-Calder-User` from trusted configuration and verified identity claims. Keep the secret out of access logs, client requests and responses.
3. Rewrite the upstream Host to the internal address, such as `127.0.0.1:48850`. Preserve the browser’s public Origin. Every POST requires the exact configured origin. Keep the site at the origin’s root.

The application verifies loopback peer, shared secret, origin and organization/user mapping. It obtains roles, limits and grants from the account directory on every request. Unknown identities cannot provision themselves or supply their own roles. The gateway handles provider protocols such as OIDC. Calder does not accept a raw browser identity token.

## Try read-only MCP tools

Use the sample Model Context Protocol (MCP) service to let a tool look up a shipment or calculate a quote. The optional client uses the 2025-11-25 Streamable HTTP transport, JSON-RPC initialization and tool discovery. [Transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [Lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) · [Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

From a clean PowerShell session start the included loopback service, then start the suite in the same shell. For Atlas, replace the final command with `python -B -m calder`.

```powershell
$env:CALDER_MCP_TOKEN = python -B -c "import secrets; print(secrets.token_urlsafe(32))"
$env:CALDER_MCP_URL = 'http://127.0.0.1:48920/mcp'
$env:CALDER_MCP_TOOLS = 'shipment_lookup,freight_quote'
$sample = Start-Process python -ArgumentList '-B','-m','calder.mcp','--port','48920' -WindowStyle Hidden -PassThru
python -B run.py
```

Open **Settings → Operations → Discover tools**. Review the schema and arguments, then choose **Run tool**. The demo answers from synthetic data and arithmetic alone. Close the web server with Ctrl+C, then use `Stop-Process -InputObject $sample` to stop the example service.

| Tool | Input | Expected example |
| --- | --- | --- |
| `shipment_lookup` | `{"order":"SO-318"}` | 8 of 12 units ready for Atlas Museum |
| `freight_quote` | `{"units":7,"express":true}` | USD 149 |

### Tool access and limits

Only an operator can configure the exact endpoint, bearer credential and approved tool names. The application allows verified HTTPS or numeric loopback HTTP. Discovery is explicit. Requests send the organization, project and opaque account digest in `X-Calder-Organization`, `X-Calder-Project` and `X-Calder-Scope`. Calls send the selected arguments. Configure only a trusted read-only service that enforces these boundaries. Server annotations alone cannot guarantee safety. MCP requires full project access and an allowed `mcp` capability. A manual call spends one run attempt. Team actions can also use explicitly selected tools.

The client accepts only approved tools marked read-only without a destructive hint. It supports bounded discovery, flat JSON objects with primitive field types, JSON or SSE responses to POST and text or structured tool results. It checks request IDs, session IDs, message sizes and schemas, and closes negotiated sessions after use. It never starts server commands or follows redirects. There is no OAuth flow, persistent event subscription, resource fetching, sampling or nested argument schema support. Treat outputs as untrusted data.

## Read business data through a connector

Use a connector to search records kept outside the demo. Choose either a local file or an HTTPS service.

### Local JSON file

An operator can point both the server and the worker to a local JSON exchange file. Keep it separate from the application directory. The browser cannot supply a path or edit the file. Enable the connector by setting `$env:CALDER_CONNECTOR_FILE = Join-Path $HOME 'calder-records.json'` in both processes before launch.

```json
[
  {"org":"meridian","project":"atlas","id":"DEPOT","title":"Depot count","text":"Harbor Depot has eight projectors ready."},
  {"org":"meridian","project":"revenueguard","id":"W12","title":"Hotel 12 waiver","text":"Installation is waived only after countersignature."}
]
```

The organization must match the lower-case account organization, or `Local` in the unsigned demo. Project IDs use lower case. Each source may contain up to 512 rows and 2,000,000 bytes. IDs must be unique per organization and project. Titles and body text allow up to 200 and 10,000 characters each. **Inspect available records** shows authorized IDs and titles. Select **File connector** to investigate those documents separately from the project case.

### Optional HTTPS records service

As an alternative to the file, configure a single read-only JSON service on both the web server and the worker. Leave `CALDER_CONNECTOR_FILE` unset. Set `CALDER_CONNECTOR_URL` to the exact HTTPS records path, without credentials, query or fragment. Provide `CALDER_CONNECTOR_TOKEN` through a server-side secret manager or private environment. The credential remains on the server and worker. Enable accounts and limit the service credential to approved records before using a non-demo source.

Listing options, previewing the project and loading Operations never contact that service. **Inspect available records**, a job with **HTTPS connector** selected or a new evidence graph investigation with the connector selected can perform a GET request. The service receives a bearer token and the organization and project as query parameters, for example `/records?org=meridian&project=atlas`. The connector sends no question, local source text or business action. Model calls are separate and use the selected inference profiles.

The service must return HTTP 200 with uncompressed `application/json` in the same array format as the local file. The standard HTTPS client validates certificates, follows no redirects and uses an eight-second socket timeout with a response deadline. The app checks the size, organization, project and document grants before exposing rows. Changing endpoints invalidates earlier selections and queued reads. Refresh Studio and choose the source again. Use `python -B -m unittest test_operations.RemoteConnectorTests` to exercise the transport with mocked responses. These checks make no external requests.

## Trace retention and sensitive data

**Before sharing an export**, check it for source text, prompts and personal information. Authenticated JSON responses, connector records and worker results mask selected sensitive fields, email addresses, credential patterns and long numeric identifiers. Pattern matching cannot find every secret, especially across streaming fragments. Source files, prompts, raw database content and saved traces can still contain private text. Control local access and use synthetic input.

**Before removing traces**, open **Trace retention** in the administrator’s own project. Choose a cutoff date and inspect the counts for midnight UTC. Keep a backup and confirm the scope before selecting **Apply retention**. If you change the selection, preview it again.

The action removes eligible chain and agent traces, evidence graph runs and feedback, saved evaluation results, usage rows, telemetry, terminal team runs and terminal jobs. Deleting terminal jobs also releases their operation keys. Earlier automated memory episodes are retired through the append-only journal. Historical memory text, user-authored notes, evaluation suites, business events, account quotas and the operations audit journal remain in PostgreSQL. Retention changes the saved usage totals.

## Start an optional container cluster

Follow the [quick start](../README.md#quick-start) to create `.env` before starting Compose. The cluster profile runs a local synthetic workspace, PostgreSQL, Redis, one broker and the requested number of workers. The **workspace**, PostgreSQL and Redis publish ports only on loopback. The broker and workers share the workspace network namespace. The broker has no published port. Stop a host Python server using the same port, or set `$env:CALDER_HTTP_PORT` to another free port before launching Compose.

PostgreSQL keeps durable state in the `calder_timescale` volume. Redis persistence is disabled. The application containers run as a non-root account with a read-only filesystem. Compose checks service readiness before starting dependent services.

```powershell
$env:CALDER_BROKER_TOKEN = python -B -c "import secrets; print(secrets.token_urlsafe(32))"
docker compose --profile cluster config --quiet
docker compose --profile cluster up --build --scale worker=3
```

The profile assumes Docker Compose with a running Linux container engine. Run `docker compose --profile cluster down` to stop services while retaining the data volume. For the application alone, omit the profile and worker scale. Keep the token out of files, shell transcripts and shared Compose output.

## Upgrade from the pgvector image

Skip this section for a fresh checkout. For an installation using the old `calder_pg` volume, take a logical backup **before** starting the new Compose stack. The new image has a different data directory. Keep the original volume, credentials, checkout and backup until the new installation is verified.

1. Stop all writers, including local servers, schedulers, brokers and workers. Keep the old PostgreSQL container running. From the old Compose project, confirm the container and inventory the schemas.

```powershell
docker compose ps
docker compose exec -T postgres psql -U postgres -d calder -c "\dn"
```

2. Include every application schema, including any custom workspace and accounts schema. The example below covers the suite, standalone Studio and sandbox books. Adjust the schema list to match the inventory. Use a private backup directory outside the repository. Transferring the dump as a file keeps binary data out of the PowerShell text pipeline.

```powershell
$backup = "calder-" + [guid]::NewGuid().ToString('N') + ".dump"
docker compose exec -T postgres pg_dump -U postgres -d calder -Fc --no-owner --no-acl --schema=workspace --schema=calder --schema=sandbox_books -f "/tmp/$backup"
if ($LASTEXITCODE) { throw "Database backup failed" }
docker compose exec -T postgres pg_restore --list "/tmp/$backup"
if ($LASTEXITCODE) { throw "Backup inventory failed" }
docker compose cp "postgres:/tmp/$backup" "../$backup"
if ($LASTEXITCODE) { throw "Backup copy failed" }
```

3. Verify the inventory, backup file and source counts. Stop the old containers with `docker compose stop`. In the same shell and project directory, switch to the new checkout with the original `.env`. Start just PostgreSQL and Redis. The pinned image initializes extensions and the application role on the fresh `calder_timescale` volume. Inspect the destination before restoring. If any application schema is present, stop and investigate.

```powershell
docker compose up -d --wait postgres redis
docker compose exec -T postgres psql -U postgres -d calder -c "\dn"
```

4. Restore into the empty destination before any application process connects.

```powershell
docker compose cp "../$backup" "postgres:/tmp/$backup"
if ($LASTEXITCODE) { throw "Backup transfer failed" }
docker compose exec -T postgres pg_restore -U postgres -d calder --single-transaction --exit-on-error --no-owner --no-acl --role=calder_app "/tmp/$backup"
if ($LASTEXITCODE) { throw "Restore failed" }
```

5. Start each restored workspace with the matching server. Allow time for the first connection to migrate telemetry and build indexes. Check `/healthz`, compare record counts and inspect a saved run, usage totals, document revisions and a known search before resuming writes. If verification fails, stop the new stack. The previous checkout can restart against its original volume. Writes made after cutover require reconciliation before a rollback.

## Import an existing installation

For an existing **PostgreSQL** workspace, follow the [database upgrade instructions](#upgrade-from-the-pgvector-image). The steps below apply only to legacy SQLite files.

Follow the [Python setup](../docs/reference.md#run-the-app-with-python) through starting PostgreSQL and Redis. Leave the new web server stopped until the import is complete. Stop previous servers, schedulers and workers that can write to the legacy files. Keep a backup. The [one-way importer](import_legacy.py) is the only application module that reads SQLite. It opens the original in read-only mode, checks its integrity, creates the PostgreSQL schema if necessary and rejects any destination that already contains application records. It compares every field after conversion, including compressed payloads and float32 vectors. Each file is a separate transaction.

Run the first command for a rehearsal. It leaves the schema ready and rolls back imported records. Run the second to persist the verified copy. For standalone Studio and the ledger replica, use the last two examples only if those files exist. Omit `--apply` to rehearse either one.

```sh
python -B -m calder.import_legacy workspace.sqlite3 --schema workspace
python -B -m calder.import_legacy workspace.sqlite3 --schema workspace --apply
python -B -m calder.import_legacy calder.sqlite3 --schema calder --apply
python -B -m calder.import_legacy sandbox-books.sqlite3 --schema sandbox_books --apply
```

For account-based installations, first import the account file into its own schema. On workspace import add `--account-source` with the original account file path and `--account-schema` with the destination account schema. Shared organization rollouts use a scope derived from this mapping. Start the app and workers with `CALDER_ACCOUNTS` set to that schema. Keep your previous browser profile and hostname to retain the original session.

## Verify locally

With PostgreSQL and Redis running, run `python -B -m unittest test_operations test_cluster test_teams test_team_calls test_pg_jobs` from the project root. The tests create isolated PostgreSQL schemas and loopback servers. They cover account and proxy mapping, revocation, filtered traces, isolation, quotas, connectors, MCP lifecycle and errors, job recovery, cancellation, retries and retention. Product-specific checks skip when that product is absent.

In a fresh shell without account or proxy settings, run `python -B -m calder.cluster load --jobs 40 --workers 4`. This uses a temporary Atlas schema, an ephemeral loopback broker and parallel HTTP worker threads. It requires every job to finish in one attempt and reports throughput plus the p95 interval from claim to report. The measurement excludes enqueue time and time waiting in the queue.
