# Meridian Hotels · Connected rollout

[Home](../README.md) · [Quick start](../README.md#quick-start) · [All guides](../README.md#guides)

**In Studio** · More → Rollout

**What has to happen before Calder can bill a hotel?** Follow one contract from the bid to a customer payment, then check the supplier’s invoice. The five apps share records in this simulation. Your separate practice cases in the individual apps stay unchanged.

## Follow a contract through collection

Start in the full suite with the sample values. Select a product in the diagram to see its records and available actions. Use the main action for each step. The supplier invoice becomes available after the award, so you can work on it in parallel or leave it until the end.

### Win the contract and deliver the machines

1. Select **BidForge → Attach signed agreement**. Northline covers the two hotels outside Calder’s service area.
2. Choose **Approve bid and record award**. This approves clause 4.2. Contract M-24 covers twelve sites at \$1,200 per accepted installation.
3. Select **SupplyPilot** and reserve the **Peninsula loop** for \$185.
4. Choose **Dispatch transfer SJ-247**. Two machines leave San Jose.
5. Confirm Hotel 11 delivery in San Francisco. Check for machine `CC-11-4715`.
6. Confirm Hotel 12 delivery in Oakland at 11:20 Pacific.

**Check your progress.** Delivery unlocks installation at Hotel 11. **Eligible to bill** should still be \$0. **Supplier hold** remains \$7,000 because both machines came from Calder’s own depot. Only a delivery from the supplier clears that hold.

### Install, bill and collect for Hotel 11

7. Select **FieldSense → Install and book test**. This reserves the matching kit and a qualified technician.
8. Leave the test at **49** and **51** mL and choose **Sign measured result**.
9. Choose **Record training attendance** to document the 60-minute workshop.
10. Choose **Verify signed acceptance**. The customer signature makes work order `WO-811` eligible for \$1,200.
11. Select **RevenueGuard → Prepare correction**. Verify the charge against the accepted installation.
12. Choose **Approve and post** for \$1,200. This creates the amount due.
13. Keep the full amount and choose **Record customer receipt**. Check that **Collected** now shows \$1,200. A partial payment leaves a balance and needs an extra step. Overpayments are rejected.

Hotel 12 shares the delivery route. This scenario only installs and bills Hotel 11. Visit days begin after delivery. All times and signatures are simulated.

### Check the supplier invoice

14. Select **InvoiceIQ**. Purchase order 507 covers twelve units, with ten received. Choose **Receive supplier unit** for GR-202. The hold falls to \$3,500.
15. Confirm GR-203 for the final unit. The hold drops to \$0.
16. Choose **Approve and post** for \$42,000. Journal entry JE-507 records a \$42,000 equipment debit and an equal credit to accounts payable.

**Check your result.** Look for **Simulation complete**, five completed workflows, \$185 in freight, no supplier hold and \$1,200 collected. The entries are local. The demo never contacts a carrier, customer, bank or accounting service.

![The shared contract leads to a \$1,200 hotel charge and a separate \$42,000 supplier invoice](architecture.svg)

## Ask the action agent

Use **Action agent** to preview a change before you authorize it. It follows fixed rules and rehearses the next eligible action on a copy of the records. It needs no model or internet connection. For a read-only question, use [Investigate rollout](#access-and-evidence).

1. If the action needs a measurement, supplier receipt or payment amount, enter it in the manual form first. Choose **Prepare proposal**. The agent reads your values but cannot verify a real measurement or signature.
2. Review the expected effect. Select a source ID to read the record. **Tool request** shows the operation, target records, arguments, role and source IDs for that specific revision.
3. To proceed, check the confirmation box and choose **Approve and run**. Calder checks eligibility and rehearses again. Changed inputs, records or terms block the old proposal. One approval allows one action.
4. To decline, choose **Reject proposal** and record a reason. The records stay unchanged. **Proposal history** keeps the inputs, evidence and feedback. A manual action cancels the pending proposal.

Try reporting a road incident. The agent compares waiting and late charges with a detour. It requests review for freight above \$300. A signed failed test moves a senior follow-up ahead of regular work.

## Investigate a failure

| Try this | What to check |
| --- | --- |
| Choose **Simulate US-101 closure** before booking. | The \$330 express quote needs approval. Request it, approve it, reserve the route and confirm Oakland first. Another change to traffic invalidates approval. |
| Report a road incident after dispatch. | Compare waiting with a detour. Confirmations pause until you choose. A detour over the limit needs approval. Completed stops keep their recorded time and charges. |
| Sign readings of 18 and 51 mL. | Billing stays blocked. Restock if needed, book the senior visit and try 49 and 51 mL. Each head must deliver 40–60 mL in ten seconds, within 8 mL of the other. A failed visit consumes the kit and slot. |
| Request another test or send back a proposal. | The next visit or draft needs fresh review. Earlier signed results remain in the timeline. |
| Enter SJ-247 as proof of a supplier delivery. | InvoiceIQ keeps the hold. The transfer is internal. |

## Access and evidence

**Investigate rollout** opens the connected records in **Builder → Workflows → Evidence graph**. Ask “Can Hotel 11 be billed for installation yet?” before the visit, after the signed test, after customer acceptance and after posting. Compare the revision number and evidence each time. This snapshot leaves out actor names. Use the diagram to change business records.

**Timeline** shows the time, actor, required role, inputs, request ID and effects of each decision. **Export timeline** downloads events, ledger summaries and proposal decisions as JSON, including actor names. Starting a new simulation archives a completed one. Selecting an older timeline changes what you see. Actions always affect the current simulation.

In local demo mode one person can complete the walkthrough. With accounts enabled, people in the same organization with access to all five products share the case. Refresh after someone else records a decision.

- **Operators** prepare evidence, run operational steps and request proposals.
- **Reviewers** approve or return work. Approving a proposal authorizes exactly what the operator requested.
- **Administrators** can take either role. Nobody can review their own proposal or approve work they prepared, including a correction awaiting posting.
- **Viewers** can inspect the case.

## Reconcile the four sandboxes

Choose **Sandboxes** to see how each simulated business system records the same events. Expand a row to see its revision, delivery attempts, status and fields. Monetary fields ending in `_cents` use whole cents.

| System | What to check |
| --- | --- |
| ERP, the purchasing system | Purchase order 507, supplier receipts, invoice 884 and remaining hold |
| CRM, the customer system | Hotel 11 service case, acceptance, billable work and remaining customer balance |
| Inventory | The available, reserved, in-transit and delivered counts for SJ-247 total two. Supplier deliveries are counted separately. |
| Accounting | Each correction, payment and supplier posting has equal debits and credits. |

The standard route creates 24 ledger entries. Debits and credits each total **\$44,400**. This combines the \$42,000 supplier posting, \$1,200 customer charge and \$1,200 receipt. Only the charge represents customer revenue.

### Practice recovering a missed event

In a new simulation, open **Sandboxes → CRM → Pause CRM** before attaching the signed agreement. Attach the agreement, then inspect the failed delivery. The other systems continue.

Choose **Resume and retry** to process the queue. **Reconcile all** compares each ledger with saved events and retries missing or inconsistent records. The workspace, simulation, receiving system and event revision identify each delivery so retries cannot create duplicate entries. Resolve pending deliveries before starting a new simulation.

### Optional separate loopback ledger

Developers can run the ledgers in another local process to test recovery. By default PostgreSQL stores the ledgers and queue in the Studio workspace. In another PowerShell window at the repository root, start the separate ledger.

```powershell
python -B rollout_sandboxes.py --port 48852
```

In a second terminal at the same location, tell a separate Studio instance which ledger port to use.

```powershell
$env:CALDER_SANDBOX_PORT = '48852'
python -B run.py --port 48853
```

Open the second Studio at `http://127.0.0.1:48853/lab/?view=rollout`. Business actions save locally and queue entries. Choose **Reconcile all** to send them to the ledger. It stores them in the `sandbox_books` schema and returns the saved records. Studio shows the last confirmed copies. Stop the service, reconcile to observe a failure, then restart it and reconcile again. The same event IDs protect retries after a lost confirmation.

Use only the supplied synthetic records. The service listens on `127.0.0.1`, accepts the demo ledger format and has no production authentication or vendor connection. The client accepts only a local port. Names, notes and model prompts remain in Studio. To return to the default mode, start Studio in a fresh PowerShell window without the variable.

## Execution guarantees

[The coordinator](../rollout.py) checks the role, current step, fields and revision before calling a product. PostgreSQL saves the case, decision and delivery queue together. [The action agent](../rollout_agent.py) rehearses proposals. [The adapters](../rollout_sandboxes.py) update the four ledgers.

Retrying the same command with its original request ID returns the current state and identifies the first decision. A different command with that ID fails. Refresh a stale revision before trying again. New simulations retain the decision history and continue numbering workspace revisions.

Database administrators can change stored records. Customer signatures, delivery proofs and receipts are fictional and have no external verification.

Run the [connected workflow tests](../test_rollout.py) from the repository root.

```powershell
python -B -m unittest test_rollout
```
