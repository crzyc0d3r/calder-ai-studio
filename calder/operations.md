# Operations console

The local suite and standalone workbench use the same access policy, worker queue and operations view. Both listen on loopback by default. Use synthetic records. The examples below cover [distributed workers](#distribute-investigations), [identity gateways](#connect-an-identity-gateway), [MCP tools](#try-read-only-mcp-tools) and [local containers](#start-an-optional-container-cluster). Production use would need a security review, hardened ingress, tested backups, service supervision and workload testing.

## Run a background investigation

From a project root, start the matching worker in another PowerShell session. Python 3.11 or newer is sufficient.

| Application | Server | Worker |
| --- | --- | --- |
| Five applications or a single product | `python -B -S run.py` | `python -B -S -m calder.worker --suite --db workspace.sqlite3` |
| Standalone Atlas | `python -B -S -m calder` | `python -B -S -m calder.worker --db calder.sqlite3` |

Choose **Settings → Operations**. Queue a question, inspect the worker status and select the finished job to see its revision, answer, references and steps. An Atlas example is “How many projectors are ready at Harbor Depot?” The console only shows jobs belonging to the active account and project.

Multiple processes on one machine can consume the same database. The worker shows a heartbeat while it polls. A worker claims one job per cycle. Add `--once` to claim at most one job and exit. Queue execution always uses the local offline agent workflow. Interactive model calls, approvals and business changes do not run in the background. The worker takes a fresh, permission-filtered snapshot when it starts. An interrupted attempt may therefore observe newer records when retried.

An operation key identifies one immutable request within an account and project. Reusing a key with another payload fails. The queue holds up to 25 outstanding jobs per account. A worker renews its 45-second lease every 15 seconds. A different worker may claim an expired lease, up to three attempts. A fresh lease identifier blocks late results. Cancellation prevents result publication, even if a running worker still completes its computation. Failed jobs retain a generic error message. Only abandoned leases are retried automatically.

## Distribute investigations

The broker keeps SQLite on the application host. It takes a fresh snapshot under the account’s document policy and sends only the redacted case materials, question, method and lease to a trusted worker over HTTP. The worker computes the offline answer without workspace storage or connector credentials. The broker checks identity, lease and result shape before accepting the report. **Settings → Operations → Worker health** distinguishes local and broker workers and shows their latest heartbeat. The list expires entries after 90 seconds, so a finished one-shot worker may remain visible briefly.

For a local demonstration, start the suite normally. In another PowerShell window at the same project root, run the following commands. The temporary token passes to both child processes through the environment.

```powershell
$env:CALDER_BROKER_TOKEN = python -B -S -c "import secrets; print(secrets.token_urlsafe(32))"
$broker = Start-Process python -ArgumentList '-B','-S','-m','calder.cluster','broker','--suite','--db','workspace.sqlite3' -WindowStyle Hidden -PassThru
python -B -S -m calder.cluster check
python -B -S -m calder.cluster worker --url http://127.0.0.1:48921
```

For Atlas, omit `--suite` and use `calder.sqlite3`. Stop the foreground worker with Ctrl+C and close the example broker with `Stop-Process -InputObject $broker`. Use `--once` on a worker for a single poll. Keep the web server, local worker and broker on the same account directory and connector settings. With accounts enabled, set `CALDER_BROKER_ORG` on the broker to one provisioned organization before launch, for example `meridian`. Use a separate broker, port and token per organization. Keep remote workers in a clean environment with just the relevant token and optional CA.

Only loopback HTTP is allowed for a demo. A non-loopback broker requires accounts, an explicit organization, `--host`, `--cert` and `--key` for TLS. Workers use an HTTPS origin and verify the certificate against system roots or the CA bundle in `CALDER_CLUSTER_CA`. Limit ingress to the trusted worker network and give workers a separate, randomly generated token per broker through your secret manager. Anyone holding that token can request work and supply answers for the organization. Trust and supervise every worker. This is a single broker with a durable queue. It has no database replication or automatic broker failover.

## Enable accounts

Without `CALDER_ACCOUNTS` the local demo grants administrator capabilities to the active browser session. Use a separate, private SQLite file for the account directory. Keep it outside the source tree. The directory owner manages account grants through the command line. The command prompts for a 12–256 character passphrase twice. No default accounts or credentials are bundled.

```powershell
$env:CALDER_ACCOUNTS = Join-Path $HOME 'calder-accounts.sqlite3'
python -B -S -m calder.operations create --accounts $env:CALDER_ACCOUNTS --org meridian --name alex --role admin
python -B -S -m calder.operations create --accounts $env:CALDER_ACCOUNTS --org meridian --name riley --role operator --daily 30 --calls 60 --allow 'atlas=DEPOT,PO-18' --allow 'revenueguard=W12,MSA'
```

Set **the same account file** in the server and worker sessions before starting them. Reload the site, sign in using organization, username and passphrase, and select **Settings → Operations** to review role, activity, quotas or sign out. Names are case-insensitive. The account file stores salted scrypt verifiers. Sessions expire after eight hours. Login attempts for an identity are limited to six in five minutes. Removing the environment variable restores unrestricted local demo mode for that process, so keep it set for all processes using protected data.

| Role | Permitted activities |
| --- | --- |
| Admin | Run, edit, approve and review the owner’s trace retention. |
| Operator | Run and edit records. |
| Reviewer | Run and approve proposals. |
| Viewer | Read available records and previews. |

Personal runs, source snapshots, jobs, memories, suites and individual product simulations use a private account scope. To complete an isolated simulation that requires both editing and approval, use an administrator. The connected rollout in the five-application suite uses a shared organizational timeline for separate operators and reviewers with access to all five products. It retains independent checks for each action.

Omitting `--allow` grants access to all project documents. Providing it makes a closed list. Add `--allow 'atlas=*'` to allow the entire project. Restricted accounts receive only matching document IDs and lose computed summaries, product controls and checks that may reveal other material. Changing a grant creates a new private scope. Old sessions, queued jobs, trace IDs and earlier snapshots become inaccessible to that account. Old rows remain on disk.

The following command replaces the example operator’s grants and revokes old sessions. Supply every project restriction and limit that should remain in force.

```powershell
python -B -S -m calder.operations grant --accounts $env:CALDER_ACCOUNTS --org meridian --name riley --role operator --daily 30 --calls 0 --allow 'atlas=DEPOT' --deny model --deny connector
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

From a clean PowerShell session start the included loopback service, then start the suite in the same shell. For Atlas, replace the final command with `python -B -S -m calder`.

```powershell
$env:CALDER_MCP_TOKEN = python -B -S -c "import secrets; print(secrets.token_urlsafe(32))"
$env:CALDER_MCP_URL = 'http://127.0.0.1:48920/mcp'
$env:CALDER_MCP_TOOLS = 'shipment_lookup,freight_quote'
$sample = Start-Process python -ArgumentList '-B','-S','-m','calder.mcp','--port','48920' -WindowStyle Hidden -PassThru
python -B -S run.py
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

The service must return HTTP 200 with uncompressed `application/json` in the same array format as the local file. The standard HTTPS client validates certificates, follows no redirects and uses an eight-second socket timeout with a response deadline. The app checks the size, organization, project and document grants before exposing rows. Changing endpoints invalidates earlier selections and queued reads. Refresh Studio and choose the source again. Use `python -B -S -m unittest test_operations.RemoteConnectorTests` to exercise the transport with mocked responses. These checks make no external requests.

## Trace retention and sensitive data

Authenticated JSON responses, connector records and worker results mask selected sensitive fields, email addresses, credential patterns and long numeric identifiers. Pattern matching cannot find every secret, especially across streaming fragments. Source files, prompts, raw database content and saved traces can still contain private text. Control local access and use synthetic input.

**Trace retention** lists counts for a chosen cutoff at midnight UTC before making changes. It applies only to the current administrator’s own project. Check the counts and keep a backup before selecting **Apply retention**. A changed selection requires a fresh preview. The action removes eligible chain and agent traces, evidence graph runs and feedback, saved evaluation results, usage rows, telemetry, terminal team runs and terminal jobs. Deleting terminal jobs also releases their operation keys. Earlier automated memory episodes are retired through the append-only journal. Historical memory text, user-authored notes, evaluation suites, business events, account quotas and the operations audit journal remain on disk. Retention changes the saved usage totals.

## Start an optional container cluster

The suite’s Compose profile runs a local synthetic workspace, one broker and any requested number of workers. It publishes only the workspace on [loopback](http://127.0.0.1:48850/). The containers share a network namespace and the broker has no published port. Only the app and broker mount the workspace data volume. Compose uses a non-root account, a read-only image filesystem and health checks for the broker and workspace.

```powershell
$env:CALDER_BROKER_TOKEN = python -B -S -c "import secrets; print(secrets.token_urlsafe(32))"
docker compose --profile cluster config --quiet
docker compose --profile cluster up --build --scale worker=3
```

The profile assumes Docker Compose with a running Linux container engine. Run `docker compose --profile cluster down` to stop services while retaining the data volume. For the application alone, omit the profile and worker scale. Keep the token out of files, shell transcripts and shared Compose output.

## Verify locally

Run `python -B -S -m unittest test_operations test_cluster` from the project root. The tests create isolated databases and loopback servers. They cover account and proxy mapping, revocation, filtered traces, isolation, quotas, connectors, MCP lifecycle and errors, job recovery, cancellation, retries and retention. Product-specific checks skip when that product is absent.

The server and broker expose `GET /healthz` with a readiness flag. Check a running suite with `python -B -S -m calder.cluster check --url http://127.0.0.1:48850`. Use port 48851 for the default standalone server. Readiness checks SQLite and the configured account directory. They do not call external endpoints.

In a fresh shell without account or proxy settings, run `python -B -S -m calder.cluster load --jobs 40 --workers 4`. This uses a temporary Atlas database, an ephemeral loopback broker and parallel HTTP worker threads. It requires every job to finish in one attempt and reports throughput plus the p95 interval from claim to report. The measurement excludes enqueue time and time waiting in the queue.
