# Meridian Hotels · Connected rollout

Open [the Hotel 11 simulation](http://127.0.0.1:48850/lab/?view=rollout) in the full five-app suite. This scenario uses all five product engines with one set of synthetic records. Changes here never alter the individual app sandboxes. No carrier, customer, bank or accounting service receives a request.

## Follow a contract through collection

Select any workflow in the diagram to inspect its evidence. The main action advances that workflow. The supplier lane opens after the award and can run in parallel with installation and billing. The following route takes 16 decisions using the sample values.

| Product | Decisions | Evidence and effect |
| --- | --- | --- |
| BidForge | Attach the signed Northline agreement. Approve clause 4.2 and record the simulated award. | The coverage and commercial rules must pass. Contract M-24 covers 12 sites and authorizes a $1,200 installation fee per accepted site. |
| SupplyPilot | Reserve the Peninsula loop, dispatch SJ-247 and confirm delivery at Hotels 11 and 12 in route order. | Two machines leave San Jose stock for $185 freight. Hotel 11 receives asset CC-11-4715. The internal transfer leaves the supplier hold unchanged. |
| FieldSense | Book the installation, sign the measured result, record training and verify customer acceptance. | A matching kit, qualified technician, passing test and training record precede customer acceptance. Only the customer signature releases WO-811 for billing. |
| RevenueGuard | Prepare the correction, approve the posting and record the customer receipt. | One $1,200 correction becomes collectible. Partial payments leave a balance, and the ledger rejects overpayment. |
| InvoiceIQ | Record supplier deliveries GR-202 and GR-203 and approve the matched invoice. | PO 507 starts with 10 of 12 units received. Each genuine supplier receipt releases $3,500. JE-507 debits equipment and credits accounts payable for $42,000 each. |

Hotel 11 is the installation and billing case. Hotel 12 shares the transport route and delivery evidence. This simulation does not bill the other properties. Visit days start after delivery. The appointment calendar and freight times are simulated.

## Ask the action agent

The **Action agent** examines the live records, identifies the next eligible step and rehearses that tool against an isolated copy. It uses deterministic policies and the product engines. Running it requires no model or network access. The separate **Investigate rollout** workflow answers questions from a snapshot.

1. Choose **Prepare proposal**. For measured flows, supplier receipts or payment amounts, enter the observed values in the manual form first. The agent reads those inputs. It cannot verify a physical measurement or signature.
2. Review the expected change. Open a source ID to read the exact record used. **Tool request** shows the tool, target records, typed arguments, required role and source IDs. The request and evidence belong to one frozen case revision.
3. Check the confirmation box and choose **Approve and run**. The server repeats the eligibility check and rehearsal. If the terms, inputs or evidence have changed, it refuses the operation. One approval runs one command. The next step requires a new decision.
4. Alternatively, open **Reject proposal** and record a reason. This keeps the business records unchanged. **Proposal history** shows reviewed inputs, supporting sources and feedback. A manual action supersedes the pending proposal and prevents a stale approval.

In account mode an operator requests the proposal. A different reviewer must approve or reject it. Administrators may take either role but cannot review their own proposals. A reviewer releasing a proposed operational command authorizes the original operator's exact request. Approval checks on the preceding work still apply. For example, the operator who prepared a correction may never authorize its posting. Local demo mode allows one person to play both parts.

Try a road incident. The agent compares the cost of waiting, including late charges, with the cost of a detour. At a blocked approval gate it proposes the required review. It cannot bypass the $300 authority limit. A signed failed test puts a senior visit ahead of ordinary work.

## Reconcile the four sandboxes

Choose **Sandboxes**. Each adapter projects a different set of approved business events. Expand a row to see the event revision, delivery attempts, status and ledger fields. Monetary fields ending in `_cents` are integer cents.

| Sandbox | Inspect |
| --- | --- |
| ERP | PO 507, supplier receipts, vendor invoice 884 and its remaining hold. |
| CRM | Meridian's Hotel 11 service case, customer acceptance, billable work and receivable balance. |
| Inventory | Available, reserved, in-transit and delivered machines on SJ-247. These positions must total two. Supplier deliveries have their own count. |
| Accounting | A balanced debit and credit for the correction, each collection and the matched supplier invoice. |

The standard route creates 24 ledger entries. Total debits and total credits are each $44,400. These totals combine the $42,000 vendor posting, the $1,200 customer charge and the $1,200 receipt. They do not measure sales.

To simulate an integration failure, select CRM and choose **Pause CRM** before attaching the agreement. Submit the attachment, then inspect the failed delivery. Other adapters continue independently. **Resume and retry** drains the queue. **Reconcile all** checks the ledgers against committed events and retries missing or inconsistent records. Each delivery is keyed by workspace, simulation, adapter and event revision. A retry cannot duplicate a journal row. Resolve outstanding deliveries before starting a new simulation.

### Optional separate loopback ledger

By default the adapter ledgers and delivery queue use PostgreSQL in the Studio workspace. To test an independent process, run the following command from the suite root in another PowerShell window.

```powershell
python -B rollout_sandboxes.py --port 48852
```

Start a separate Studio instance with the same loopback port in its environment.

```powershell
$env:CALDER_SANDBOX_PORT = '48852'
python -B run.py --port 48853
```

Open [the second Studio](http://127.0.0.1:48853/lab/?view=rollout). Business actions queue entries and commit locally. Select **Reconcile all** to send committed projections to the service. It stores them in the `sandbox_books` schema and returns the written records. Studio reports the last confirmed copies. Stopping the service and reconciling produces a failed delivery. Restart the service and reconcile again. The same event keys allow safe retries after a lost confirmation.

The service binds only to `127.0.0.1`, uses a fixed synthetic ledger protocol and has no production authentication or vendor connection. The client accepts only a local port. User names, operator notes and model prompts stay in Studio. Use only the supplied synthetic records. To return to embedded mode, launch Studio from a fresh PowerShell window without that variable.

## Investigate a failure

- **Freight.** Simulate a US-101 closure before reserving. The new $330 express quote exceeds the $300 authority limit. Request approval, have it approved and reserve the route. Confirm Oakland first on that route. Changing traffic again invalidates the approval.
- **Replanning.** Report an incident after dispatch. Compare the detour with waiting. A diversion above the limit requires its own approval. Delivery stays blocked until a recovery is selected. A completed stop keeps its original arrival and fee.
- **Failed visit.** Enter 18 and 51 mL. No installation fee becomes eligible. Book the senior follow-up, then enter 49 and 51 mL. Both heads must deliver 40–60 mL in ten seconds with a difference of at most 8 mL. A failed visit consumes the kit and slot. Restock when required.
- **Return for review.** Send back a handover or draft. A new visit or draft must clear its gate again. The earlier signed result remains visible in the timeline.
- **Duplicate evidence.** Try entering SJ-247 as a supplier receipt. InvoiceIQ keeps the hold because an internal transfer cannot satisfy a vendor purchase order.

## Access and evidence

In the local demo one operator can complete both sides of a review. In account mode, users with access to all five products in the same organization share the connected case. Operators prepare evidence and run operational steps. Reviewers approve or return work. Administrators can take either role. An authenticated preparer cannot approve their own work. Viewers can inspect the case. Refresh after a colleague records a decision.

Select **Timeline** and expand a decision to inspect its time, actor, required role, inputs, request ID and changes to key amounts or statuses. **Export timeline** downloads its events, ledger summary and proposal decisions as JSON, including actor names. A completed simulation can be archived by starting another one. The archive selector changes the visible timeline. Action controls always apply to the current case.

Choose **Investigate rollout** to open the connected case in **Builder → Workflows → Evidence graph**. Try asking “Can Hotel 11 be billed for installation yet?” before the visit, after the signed visit, after customer acceptance and after posting. Compare the case revision and supporting records. The evidence snapshot excludes actor names. Explicit business actions still run through the diagram.

## Execution guarantees

[The coordinator](../rollout.py) checks the trusted role, current step, allowed fields and revision before invoking a product. A single PostgreSQL transaction stores the case, decision and delivery queue. [The action agent](../rollout_agent.py) rehearses proposals and [the adapters](../rollout_sandboxes.py) maintain the four sandbox ledgers. The workspace owns the sequence of revisions and request IDs. Retrying an identical command with its original ID returns the current state and identifies the original decision. Reusing an ID for different content fails. A stale revision requires refresh. A new simulation keeps prior decisions and continues the workspace revision sequence.

These records support local inspection. Database administrators can change the underlying PostgreSQL records. Customer signatures, delivery proofs and supplier receipts are simulated records without external verification.

Run the [connected workflow tests](../test_rollout.py) from the full suite directory.

```powershell
python -B -m unittest test_rollout
```
