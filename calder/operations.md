# Operations console

The local suite and standalone workbench use the same access policy, worker queue and operations view. Both listen on loopback by default. Use synthetic records. The examples below cover [distributed workers](#distribute-investigations), [identity gateways](#connect-an-identity-gateway), [MCP tools](#try-read-only-mcp-tools) and [local containers](#start-an-optional-container-cluster). Production use would need a security review, hardened ingress, tested backups, service supervision and workload testing.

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

## Run a background investigation

First complete the [repository quick start](../README.md#quick-start). Create the local `.env` there, install [the Python dependencies](../requirements.txt) in your environment and start the services below from the repository root. The commands here use PowerShell and a local Python process for the app. If the Compose workspace is already serving on port 48850, skip the second app process.

```powershell
docker compose up -d --wait postgres redis
docker compose ps
```

PostgreSQL 17 with TimescaleDB, pgvector and pgvectorscale stores cases, jobs, traces, document vectors, checkpoints and account records in the `calder` database. The `calder_app` role applies [versioned SQL migrations](migrations/) in each workspace schema on first use. Connection checkout sets the workspace and request owner. PostgreSQL row policies restrict owner-scoped rows. Internal service connections can claim jobs across owners, so keep service credentials private. Redis stores short-lived cached results and coordinates team scheduler polls.

**Observability → Monitor** uses TimescaleDB hypertables for execution activity and model usage. Seven-day chunks store timestamps in UTC. Daily buckets group events for latency percentiles and usage totals. The chunk interval does not expire data. Retention remains an explicit operation. Full run snapshots, business transactions and approvals stay in ordinary PostgreSQL tables. The local benchmark measures shared buffer residency via a restricted `pg_buffercache` function defined in [the initialization SQL](../docker/init.sql).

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

Run the server and its matching worker in separate terminals with the same Python environment, workspace and connection settings.

| Application | Server | Worker |
| --- | --- | --- |
| Five applications or a single product | `python -B run.py` | `python -B -m calder.worker --suite` |
| Standalone Atlas | `python -B -m calder` | `python -B -m calder.worker` |

Choose **Settings → Operations**. Queue a question, inspect the worker status and select the finished job to see its revision, answer, references and steps. An Atlas example is “How many projectors are ready at Harbor Depot?” The console only shows jobs belonging to the active account and project.

Multiple workers can consume one PostgreSQL queue. Each claim uses `FOR UPDATE SKIP LOCKED` to pass over jobs another worker has locked. The worker commits its claim before reading sources or computing the answer. The worker shows a heartbeat while it polls. A worker claims one job per cycle. Add `--once` to claim at most one job and exit. Queue execution always uses the local offline agent workflow. Interactive model calls, approvals and business changes do not run in the background. The worker takes a fresh, permission-filtered snapshot when it starts. An interrupted attempt may therefore observe newer records when retried.

An operation key identifies one immutable request within an account and project. Reusing a key with another payload fails. The queue holds up to 25 outstanding jobs per account. A worker renews its 45-second lease every 15 seconds. A different worker may claim an expired lease, up to three attempts. A fresh lease identifier blocks late results. Cancellation prevents result publication, even if a running worker still completes its computation. Failed jobs retain a generic error message. Only abandoned leases are retried automatically.

The web server runs a separate scheduler for saved team workflows. A Redis lock named `calder:<schema>:scheduler` elects one poller at a time for a workspace. It expires after ten seconds if the poller crashes. The poller releases the lock before executing the step. PostgreSQL holds the actual checkpoint and lease. A stale worker cannot overwrite a cancelled or reassigned checkpoint. If a worker interrupted a running step, the next scheduler marks it failed to avoid repeating an external call.

## Distribute investigations

The broker handles PostgreSQL access on behalf of remote workers. It takes a fresh snapshot under the account’s document policy and sends only the redacted case materials, question, method and lease to a trusted worker over HTTP. The worker computes the offline answer without workspace storage or connector credentials. The broker checks identity, lease and result shape before accepting the report. **Settings → Operations → Worker health** distinguishes local and broker workers and shows their latest heartbeat. The list expires entries after 90 seconds, so a finished one-shot worker may remain visible briefly.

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

Without `CALDER_ACCOUNTS` the local demo grants administrator capabilities to the active browser session. Use a dedicated PostgreSQL schema for accounts. Keep it distinct from the workspace. Choose a name of up to 48 lowercase letters, digits and underscores beginning with a letter. The application checks for a provisioned account before serving protected requests. The administrator manages access from the command line. The command prompts for a 12–256 character passphrase twice. No default accounts or credentials are bundled.

```powershell
$env:CALDER_ACCOUNTS = 'calder_accounts'
python -B -m calder.operations create --accounts $env:CALDER_ACCOUNTS --org meridian --name alex --role admin
python -B -m calder.operations create --accounts $env:CALDER_ACCOUNTS --org meridian --name riley --role operator --daily 30 --calls 60 --allow 'atlas=DEPOT,PO-18' --allow 'revenueguard=W12,MSA'
```

Set **the same account schema** in the server, local worker and broker environments before starting them. Pass `$env:CALDER_ACCOUNTS` explicitly to the process. For containerized services, configure their `environment` entries as well. Reload the site, sign in using organization, username and passphrase, and select **Settings → Operations** to review role, activity, quotas or sign out. Names are case-insensitive. The account schema stores salted scrypt verifiers. Sessions expire after eight hours. Login attempts for an identity are limited to six in five minutes. Removing the environment variable restores unrestricted local demo mode for that process, so keep it set for all processes using protected data.

| Role | Permitted activities |
| --- | --- |
| Admin | Run, edit, approve and review the owner’s trace retention. |
| Operator | Run and edit records. |
| Reviewer | Run and approve proposals. |
| Viewer | Read available records and previews. |

Personal runs, source snapshots, jobs, memories, suites and individual product simulations use a private account scope. To complete an isolated simulation that requires both editing and approval, use an administrator. The connected rollout in the five-application suite uses a shared organizational timeline for separate operators and reviewers with access to all five products. It retains independent checks for each action.

Omitting `--allow` grants access to all project documents. Providing it makes a closed list. Add `--allow 'atlas=*'` to allow the entire project. Restricted accounts receive only matching document IDs and lose computed summaries, product controls and checks that may reveal other material. Changing a grant creates a new private scope. Old sessions, queued jobs, trace IDs and earlier snapshots become inaccessible to that account. Old rows remain in PostgreSQL.

The following command replaces the example operator’s grants and revokes old sessions. Supply every project restriction and limit that should remain in force.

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

The optional Model Context Protocol client uses the 2025-11-25 Streamable HTTP transport, JSON-RPC initialization and tool discovery. [Transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [Lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) · [Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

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

Only an operator can configure the exact endpoint, bearer credential and approved tool names. The application allows verified HTTPS or numeric loopback HTTP. Discovery is explicit. Requests send the organization, project and opaque account digest in `X-Calder-Organization`, `X-Calder-Project` and `X-Calder-Scope`. Calls send the selected arguments. Configure only a trusted read-only service that enforces these boundaries. Server annotations alone cannot guarantee safety. MCP requires full project access and an allowed `mcp` capability. A manual call spends one run attempt. Team actions can also use explicitly selected tools.

The client accepts only approved tools marked read-only without a destructive hint. It supports bounded discovery, flat JSON objects with primitive field types, JSON or SSE responses to POST and text or structured tool results. It checks request IDs, session IDs, message sizes and schemas, and closes negotiated sessions after use. It never starts server commands or follows redirects. There is no OAuth flow, persistent event subscription, resource fetching, sampling or nested argument schema support. Treat outputs as untrusted data.

## Read business data through a connector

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

Authenticated JSON responses, connector records and worker results mask selected sensitive fields, email addresses, credential patterns and long numeric identifiers. Pattern matching cannot find every secret, especially across streaming fragments. Source files, prompts, raw database content and saved traces can still contain private text. Control local access and use synthetic input.

**Trace retention** lists counts for a chosen cutoff at midnight UTC before making changes. It applies only to the current administrator’s own project. Check the counts and keep a backup before selecting **Apply retention**. A changed selection requires a fresh preview. The action removes eligible chain and agent traces, evidence graph runs and feedback, saved evaluation results, usage rows, telemetry, terminal team runs and terminal jobs. Deleting terminal jobs also releases their operation keys. Earlier automated memory episodes are retired through the append-only journal. Historical memory text, user-authored notes, evaluation suites, business events, account quotas and the operations audit journal remain in PostgreSQL. Retention changes the saved usage totals.

## Start an optional container cluster

Follow the [quick start](../README.md#quick-start) to create `.env` before starting Compose. The cluster profile runs a local synthetic workspace, PostgreSQL, Redis, one broker and the requested number of workers. The [workspace](http://127.0.0.1:48850/), PostgreSQL and Redis publish ports only on loopback. The broker and workers share the workspace network namespace. The broker has no published port. Stop a host Python server using the same port, or set `$env:CALDER_HTTP_PORT` to another free port before launching Compose.

PostgreSQL keeps durable state in the `calder_pg` volume. Redis persistence is disabled. The application containers run as a non-root account with a read-only filesystem. Compose checks service readiness before starting dependent services.

```powershell
$env:CALDER_BROKER_TOKEN = python -B -c "import secrets; print(secrets.token_urlsafe(32))"
docker compose --profile cluster config --quiet
docker compose --profile cluster up --build --scale worker=3
```

The profile assumes Docker Compose with a running Linux container engine. Run `docker compose --profile cluster down` to stop services while retaining the data volume. For the application alone, omit the profile and worker scale. Keep the token out of files, shell transcripts and shared Compose output.

## Verify locally

With PostgreSQL and Redis running, run `python -B -m unittest test_operations test_cluster test_teams test_team_calls test_pg_jobs` from the project root. The tests create isolated PostgreSQL schemas and loopback servers. They cover account and proxy mapping, revocation, filtered traces, isolation, quotas, connectors, MCP lifecycle and errors, job recovery, cancellation, retries and retention. Product-specific checks skip when that product is absent.

The server and broker expose `GET /healthz` with a readiness flag. Check a running suite with `python -B -m calder.cluster check --url http://127.0.0.1:48850`. Use port 48851 for the default standalone server. Readiness verifies the selected PostgreSQL schema, a pgvector operation, Redis `PING`, any configured account schema and identity proxy configuration. HTTP 200 means ready and HTTP 503 indicates a dependency or configuration problem. This check makes no calls to model providers, connectors or MCP tools.

In a fresh shell without account or proxy settings, run `python -B -m calder.cluster load --jobs 40 --workers 4`. This uses a temporary Atlas schema, an ephemeral loopback broker and parallel HTTP worker threads. It requires every job to finish in one attempt and reports throughput plus the p95 interval from claim to report. The measurement excludes enqueue time and time waiting in the queue.
