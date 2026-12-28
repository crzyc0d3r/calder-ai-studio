"""Connected rollout contracts using only transient SQLite and the five product engines."""
from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from sqlite3 import connect
import unittest

import rollout


START = "attach award reserve dispatch"
DELIVER = START + " deliver11 deliver12"
HANDOVER = DELIVER + " install measure train"
BILLED = HANDOVER + " accept draft approve"
PAID = BILLED + " settle receipt receipt post"


class ConnectedTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CALDER_SANDBOX_PORT=""))
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.serial = 0
        self.owner = "team:meridian"

    def call(self, body, role="admin", actor=None, owner=None):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return rollout.handle(self.db, owner or self.owner, body, role, actor=actor)

    def read(self, **kwargs):
        return self.call({"action": "state"}, **kwargs)

    def command(self, name, **data):
        self.serial += 1
        return dict(action=name, data=data, revision=self.read()["revision"], request_id=f"cmd-{self.serial}")

    def steps(self, actions):
        state = self.read()
        for name in actions.split():
            ctl = next((c for c in state["actions"] if c["action"] == name), None)
            self.assertIsNotNone(ctl, (name, state["actions"]))
            state = self.call(self.command(name, **{f["key"]: f["value"] for f in ctl["fields"]}))
        return state

    def blocked(self, name, **data):
        before = self.read()
        with self.assertRaises(ValueError):
            self.call(self.command(name, **data))
        self.assertEqual(before, self.read())

    def test_contract_to_collection_and_independent_payables(self):
        s = self.steps(PAID)
        self.assertEqual(s["revision"], 16)
        self.assertEqual(s["status"], "complete")
        self.assertEqual(s["contract"]["rate"], 120000)
        self.assertEqual(s["proofs"]["H11"]["transfer"], "SJ-247")
        self.assertEqual(s["proofs"]["H12"]["eta"], "11:20")
        self.assertEqual([n["status"] for n in s["nodes"]], ["done"] * 5)
        self.assertEqual(s["metrics"]["posted"], 120000)
        self.assertEqual(s["metrics"]["paid"], 120000)
        self.assertEqual(s["metrics"]["hold"], 0)
        self.assertTrue(s["metrics"]["ap_posted"])
        for side in ("debit", "credit"):
            self.assertEqual(sum(line[side] for line in s["journal"]), 4200000)
        self.assertEqual([e["action"] for e in s["events"]], PAID.split())
        self.assertEqual([e["revision"] for e in s["events"]], list(range(1, 17)))
        self.assertEqual(s["events"][9]["changes"]["billable"], [0, 120000])
        self.assertEqual(s["events"][11]["changes"]["posted"], [0, 120000])
        self.assertEqual(s, self.read())
        for key in ("accept", "approve", "draft", "post", "settle", "receipt"):
            self.blocked(key)

    def test_role_and_maker_verification_use_trusted_identity(self):
        attach = self.command("attach")
        attach.update(actor="reviewer", role="admin")
        for role in ("viewer", "reviewer"):
            with self.assertRaises(ValueError):
                self.call(attach, role, "jo")
        self.call(attach, "operator", "jo")
        approval = self.command("award")
        for role, actor in (("viewer", "sam"), ("operator", "sam"), ("reviewer", "jo"), ("admin", "jo")):
            with self.assertRaises(ValueError):
                self.call(approval, role, actor)
        s = self.call(approval, "reviewer", "sam")
        self.assertEqual([e["actor"] for e in s["events"]], ["jo", "sam"])
        self.assertEqual(s["events"][1]["authority"], "reviewer")
        self.assertFalse(any(a["allowed"] for a in self.read(role="viewer")["actions"]))
        self.assertNotIn('"jo"', json.dumps(s["docs"]))

    def test_reviewers_cannot_approve_own_operational_work(self):
        for name in PAID.split():
            ctl = next(c for c in self.read()["actions"] if c["action"] == name)
            payload = self.command(name, **{f["key"]: f["value"] for f in ctl["fields"]})
            if ctl["role"] == "reviewer":
                with self.assertRaisesRegex(ValueError, "Another reviewer"):
                    self.call(payload, "admin", "sam")
                self.call(payload, "reviewer", "jo")
            else:
                self.call(payload, "operator", "sam")
        self.assertEqual(self.read()["status"], "complete")

    def test_workspace_isolation_including_idempotency_and_archives(self):
        payload = self.command("attach")
        self.call(payload)
        self.steps("award reserve")
        other = "team:another"
        self.assertEqual(self.read(owner=other)["events"], [])
        alt = self.call(payload, owner=other)
        self.assertEqual(alt["revision"], 1)
        self.assertIsNone(alt["contract"])
        self.assertEqual(len(self.call(dict(action="history", scenario=1), owner=other)["events"]), 1)
        self.assertEqual(self.read()["revision"], 3)

    def test_retries_after_another_step_do_not_repeat_side_effects(self):
        self.steps(HANDOVER)
        accept = self.command("accept")
        self.call(accept)
        self.steps("draft")
        replay = self.call(accept)
        self.assertEqual(replay["replayed"], 10)
        self.assertEqual(len(replay["proposal"]), 1)
        self.assertEqual(replay["revision"], 11)
        with self.assertRaisesRegex(ValueError, "different operation"):
            self.call(dict(accept, action="approve"))
        with self.assertRaisesRegex(ValueError, "different operation"):
            self.call(accept, actor="unrelated")
        self.blocked("accept")
        self.steps("approve")
        self.blocked("approve")
        self.assertEqual(self.read()["metrics"]["posted"], 120000)

    def test_invalid_and_stale_requests_leave_audit_intact(self):
        initial = self.read()
        attach = self.command("attach")
        for changes in (dict(request_id=""), dict(request_id={}), dict(revision=False), dict(data=[]),
                        dict(data={"rate": 12}), dict(action="approve"), dict(action=["accept"])):
            with self.assertRaises(ValueError):
                self.call(dict(attach, **changes))
        self.assertEqual(self.read(), initial)
        self.call(attach)
        with self.assertRaisesRegex(ValueError, "another tab"):
            self.call(dict(attach, request_id="other-tab"))
        self.assertEqual(len(self.read()["events"]), 1)

    def test_host_rollback_discards_case_and_event_together(self):
        attach = self.command("attach")
        self.db.execute("BEGIN IMMEDIATE")
        rollout.handle(self.db, self.owner, attach)
        self.db.rollback()
        self.assertEqual(self.read()["revision"], 0)
        self.assertEqual(self.read()["events"], [])
        self.assertIsNone(self.call(attach)["replayed"])

    def test_delivery_is_not_a_supplier_receipt(self):
        delivered = self.steps(DELIVER)
        self.assertEqual(delivered["metrics"]["hold"], 700000)
        self.assertEqual(delivered["metrics"]["received"], 10)
        self.blocked("receipt", source="SJ-247")
        self.blocked("post")
        self.assertEqual(self.steps("receipt")["metrics"]["hold"], 350000)
        self.blocked("receipt", source="GR-202")
        self.blocked("post")
        posted = self.steps("receipt post")
        self.assertEqual(posted["metrics"]["billable"], 0)
        self.assertFalse(posted["metrics"]["accepted"])

    def test_no_dispatch_or_fee_before_prerequisites(self):
        self.blocked("award")
        self.blocked("reserve")
        self.steps("attach return_bid")
        self.blocked("award")
        self.steps(START)
        self.blocked("deliver12")
        self.blocked("install")
        self.steps("deliver11 install")
        self.blocked("deliver11")
        self.blocked("accept")
        self.blocked("measure", left=True, right=48)
        self.blocked("measure", left=46, right=48, passed=True)
        s = self.steps("measure")
        self.assertEqual(s["metrics"]["phase"], "closed")
        self.assertEqual(s["metrics"]["billable"], 0)
        self.blocked("accept")
        self.steps("train")
        self.blocked("draft")

    def test_failed_tests_consume_kits_and_require_senior_followup(self):
        self.steps(DELIVER + " install")
        for trial in range(4):
            bad = self.call(self.command("measure", left=20, right=48))
            self.assertEqual(bad["metrics"]["phase"], "escalated")
            self.assertEqual(bad["metrics"]["billable"], 0)
            for key in ("measure", "train", "accept", "draft", "approve"):
                self.blocked(key)
            if trial == 3:
                self.blocked("followup")
                self.steps("restock")
            next_visit = self.steps("followup")
            self.assertEqual(next_visit["nodes"][2]["records"]["Technician"], "Noor Lee")
        self.assertEqual(self.steps("measure train accept")["metrics"]["billable"], 120000)

    def test_returned_handover_retains_signed_result_and_returns_draft(self):
        s = self.steps(HANDOVER + " reject")
        self.assertTrue(any("Flow test passed" in e["summary"] for e in s["events"]))
        self.blocked("accept")
        self.steps("followup measure train accept draft return_draft")
        self.blocked("approve")
        self.assertEqual(self.steps("draft approve")["metrics"]["posted"], 120000)

    def test_road_closure_clears_authority_when_route_changes(self):
        self.steps("attach award traffic")
        self.blocked("reserve")
        self.steps("review")
        self.blocked("reserve")
        self.steps("authorize traffic traffic")
        self.blocked("reserve")
        self.steps("review authorize reserve dispatch incident")
        self.blocked("deliver12")
        self.blocked("detour")
        s = self.steps("review authorize detour deliver12")
        self.assertEqual(s["metrics"]["freight"], 41000)
        self.blocked("install")
        self.steps("deliver11 install")

    def test_cancel_or_delay_never_duplicates_a_delivery(self):
        self.steps("attach award reserve cancel reserve dispatch deliver11 incident")
        self.blocked("deliver12")
        self.assertEqual(self.steps("wait")["metrics"]["delay"], 0)
        s = self.steps("deliver12")
        self.assertEqual(s["metrics"]["delay"], 20000)
        self.assertEqual(s["metrics"]["deliveries"], ["H11", "H12"])
        self.assertEqual(s["proofs"]["H11"]["eta"], "10:30")
        self.blocked("deliver12")

    def test_partial_settlements_replays_and_overpayments(self):
        self.steps(BILLED)
        payment = self.command("settle", amount="101.27")
        self.call(payment)
        self.assertEqual(self.call(payment)["metrics"]["paid"], 10127)
        self.blocked("settle", amount="1098.74")
        self.blocked("settle", amount="0")
        final = self.steps("settle")
        self.assertEqual(final["metrics"]["paid"], 120000)
        self.assertEqual([row["reference"] for row in final["receipts"]], ["RC-1", "RC-2"])

    def test_fresh_scenario_keeps_previous_history(self):
        self.blocked("new")
        finished = self.steps(PAID)
        after = self.steps("new")
        self.assertEqual(after["scenario"], 2)
        self.assertEqual(after["metrics"]["paid"], 0)
        self.assertEqual(after["revision"], 17)
        self.assertEqual(self.call(dict(action="history", scenario=1))["events"], finished["events"])
        with self.assertRaises(ValueError):
            self.call(dict(action="history", scenario=3))

    def test_designer_snapshot_reflects_real_gates_without_actors(self):
        s = self.steps(HANDOVER)
        self.assertIn("cannot be billed", s["facts"])
        self.assertIn("can be billed", self.steps("accept")["facts"])
        self.assertIn("was billed", self.steps("draft approve")["facts"])
        self.assertIn("supplier hold", s["facts"])
        self.assertEqual(len(s["checks"]), 5)
        self.assertEqual(len(s["docs"]), len({doc["id"] for doc in s["docs"]}))

    def proposal(self, inputs=None, actor="operator"):
        before = self.read()
        selected = before["agent"]["candidate"]
        values = {f["key"]: f["value"] for f in selected["fields"]} if inputs is None else inputs
        request = self.command("propose", inputs=values)
        result = self.call(request, "operator", actor)
        self.assertEqual(before["metrics"], result["metrics"])
        self.assertEqual(before["events"], result["events"])
        self.assertEqual(before["revision"], result["revision"])
        self.assertEqual(before["integrations"], result["integrations"])
        pending = result["agent"]["pending"]
        self.assertEqual(pending["id"], self.call(request, "operator", actor)["agent"]["pending"]["id"])
        self.assertEqual(pending["revision"], result["revision"])
        self.assertEqual(pending["command"]["source_ids"], [d["id"] for d in pending["command"]["sources"]])
        self.assertTrue(all(d["title"] and d["text"] for d in pending["command"]["sources"]))
        return pending

    def approve(self, proposal, actor="reviewer"):
        payload = self.command("approve_proposal", id=proposal["id"], confirmed=True)
        reply = self.call(payload, "reviewer", actor)
        self.assertEqual(proposal["revision"] + 1, reply["revision"])
        self.assertEqual(reply["events"][-1]["agent"]["id"], proposal["id"])
        self.assertEqual(reply["events"][-1]["summary"], proposal["command"]["preview"])
        self.assertEqual(reply["agent"]["recent"][0]["status"], "approved")
        self.assertIsNone(reply["agent"]["pending"])
        repeated = self.call(payload, "reviewer", actor)
        self.assertEqual(repeated["replayed"], reply["revision"])
        self.assertEqual(repeated["integrations"], reply["integrations"])
        return reply

    def systems(self, state):
        return {system["id"]: system for system in state["integrations"]["systems"]}

    def test_agent_rehearses_and_releases_every_milestone_including_payables(self):
        for action in PAID.split():
            proposal = self.proposal()
            self.assertEqual(action, proposal["command"]["action"])
            state = self.approve(proposal)
        self.assertEqual(state["status"], "complete")
        self.assertEqual(len(state["agent"]["recent"]), 16)
        self.assertEqual(state["integrations"]["issues"], 0)
        self.assertEqual(self.read(owner="foreign")["agent"]["recent"], [])
        self.assertTrue(all(not s["entries"] for s in self.systems(self.read(owner="foreign")).values()))
        self.steps("new")
        previous = self.call(dict(action="history", scenario=1))
        self.assertEqual(len(previous["decisions"]), 16)
        self.assertEqual(previous["integrations"], state["integrations"])

    def test_decision_requires_matching_identity_revision_confirmation_and_frozen_arguments(self):
        self.blocked("propose", action_override="approve")
        with self.assertRaises(ValueError):
            self.call(self.command("propose"), "reviewer", "zoe")
        p = self.proposal(actor="maya")
        self.assertIn("PARTNER", p["command"]["source_ids"])
        self.blocked("propose")
        self.blocked("approve_proposal", id=p["id"], confirmed=False)
        self.blocked("approve_proposal", id=p["id"], confirmed=1)
        self.blocked("approve_proposal", id="unknown", confirmed=True)
        self.blocked("approve_proposal", id=p["id"], confirmed=True, action_override="award")
        request = self.command("approve_proposal", id=p["id"], confirmed=True)
        for role, name in (("operator","joe"),("admin","maya"),("reviewer","maya"),("viewer","third")):
            with self.assertRaises(ValueError):
                self.call(request, role, name)
        with self.assertRaises(ValueError):
            self.call(request, "reviewer", "joe", owner="another")
        self.approve(p)
        award = self.proposal(actor="third")
        with self.assertRaisesRegex(ValueError, "Another reviewer"):
            self.call(self.command("approve_proposal", id=award["id"], confirmed=True), "admin", "maya")
        self.approve(award)

    def test_rejected_and_superseded_proposals_do_not_execute(self):
        p = self.proposal()
        self.blocked("reject_proposal", id=p["id"], reason="no")
        original = self.read()
        request = self.command("reject_proposal", id=p["id"], reason="Wrong copy attached")
        decision = self.call(request, "reviewer", "jo")
        self.assertEqual(self.call(request, "reviewer", "jo")["replayed"], 0)
        self.assertEqual(decision["events"], original["events"])
        record = decision["agent"]["recent"][0]
        self.assertEqual(record["status"], "rejected")
        self.assertEqual(record["decision"]["reason"], "Wrong copy attached")
        self.blocked("approve_proposal", id=p["id"], confirmed=True)
        self.steps("attach award")
        p = self.proposal()
        approval = self.command("approve_proposal", id=p["id"], confirmed=True)
        self.steps("traffic")
        self.assertEqual(self.read()["agent"]["recent"][0]["status"], "superseded")
        with self.assertRaisesRegex(ValueError, "another tab"):
            self.call(approval)
        self.blocked("approve_proposal", id=p["id"], confirmed=True)

    def test_agent_rechecks_policy_and_stops_on_changed_source(self):
        p = self.proposal()
        with patch.dict(rollout.bid.DOCS[0], {"text": "Revised terms under review."}):
            with self.assertRaisesRegex(ValueError, "evidence or command"):
                self.call(self.command("approve_proposal", id=p["id"], confirmed=True), "reviewer", "jo")
        self.assertEqual(self.read()["revision"], 0)
        self.assertEqual(self.read()["agent"]["pending"]["id"], p["id"])

    def test_agent_requires_typed_observations_and_routes_failed_measurement(self):
        self.steps(DELIVER + " install")
        for bad in ({}, {"left": True, "right": 49}, {"left": 300, "right": 49},
                    {"left": 49, "right": 49, "passed": True}):
            self.blocked("propose", inputs=bad)
        p = self.proposal({"left": 22, "right": 51})
        self.assertEqual(p["command"]["changes"]["phase"], ["booked", "escalated"])
        self.assertEqual([a["type"] for a in p["command"]["arguments"]], ["number", "number"])
        self.assertIn("FT-2", p["command"]["source_ids"])
        state = self.approve(p)
        self.assertEqual(state["metrics"]["billable"], 0)
        self.assertEqual(state["agent"]["candidate"]["action"], "followup")

    def test_agent_replans_a_road_incident_with_explicit_costs(self):
        self.steps(START + " incident")
        p = self.proposal()
        self.assertEqual(p["command"]["action"], "detour")
        self.assertIn("Waiting costs", p["command"]["rationale"])
        self.assertIn("ALT-9", p["command"]["source_ids"])
        self.assertEqual(self.approve(p)["metrics"]["freight"], 25500)

    def test_sandbox_positions_and_balanced_journal_follow_partial_payments(self):
        state = self.steps(DELIVER)
        books = self.systems(state)
        self.assertEqual(books["inventory"]["entries"][-1]["record"]["delivered"], ["H11","H12"])
        self.assertEqual(books["erp"]["entries"][-1]["record"]["hold_cents"], 700000)
        self.steps("install measure train accept draft approve")
        self.call(self.command("settle", amount="500.00"))
        books = self.systems(self.read())
        self.assertEqual(books["crm"]["entries"][-1]["record"]["receivable_cents"], 70000)
        books = self.systems(self.steps("settle receipt receipt post"))
        self.assertEqual(books["erp"]["entries"][-1]["record"]["status"], "Posted")
        self.assertEqual(books["inventory"]["entries"][-1]["record"]["supplier_received"], 12)
        lines = [e["record"] for e in books["accounting"]["entries"]]
        self.assertEqual([e["debit_cents"] for e in lines], [120000,50000,70000,4200000])
        self.assertEqual(sum(e["credit_cents"] for e in lines), 4440000)
        self.assertTrue(all(e["debit_cents"]==e["credit_cents"] for e in lines))

    def test_delayed_adapter_batch_retry_and_duplicate_protection(self):
        for role in ("operator","reviewer","viewer"):
            with self.assertRaises(ValueError):
                self.call(self.command("pause_sync", adapter="erp"), role, "someone")
        self.call(self.command("pause_sync", adapter="erp"))
        state = self.steps(PAID)
        self.assertEqual(state["integrations"]["issues"], 4)
        self.assertTrue(self.systems(state)["erp"]["paused"])
        self.blocked("new")
        self.assertEqual(self.call(self.command("sync"))["integrations"]["issues"], 4)
        request = self.command("resume_sync", adapter="erp")
        delivered = self.call(request)
        self.assertEqual(delivered["integrations"]["issues"], 0)
        self.assertEqual(self.call(request)["integrations"], delivered["integrations"])
        self.assertEqual(self.call(self.command("sync"))["integrations"], delivered["integrations"])
        self.assertEqual(self.read()["revision"], 16)

    def test_ledger_drift_is_detected_and_reconciled_without_business_side_effects(self):
        original = self.steps("attach award")
        with self.db:
            self.db.execute("UPDATE sandbox_books SET entry=? WHERE adapter='crm' AND revision=1",
                            (json.dumps({"record":{"site":22}}),))
        drift = self.read()
        self.assertEqual(drift["integrations"]["issues"], 1)
        self.assertEqual(self.systems(drift)["crm"]["entries"][0]["status"], "drift")
        fixed = self.call(self.command("sync"))
        self.assertEqual(fixed["integrations"]["issues"], 0)
        self.assertEqual(original["events"], fixed["events"])
        self.assertEqual(self.systems(original)["crm"]["entries"][0]["record"],
                         self.systems(fixed)["crm"]["entries"][0]["record"])

    def test_profile_switch_requires_a_fresh_confirmation_in_the_new_namespace(self):
        original = self.steps("attach award")
        self.assertEqual(original["integrations"]["issues"], 0)
        with patch.dict(os.environ, CALDER_SANDBOX_PORT="48852"), patch.object(rollout.books, "HTTPConnection") as wire:
            replica = self.read()
            self.assertEqual(replica["integrations"]["mode"], "Loopback replica")
            self.assertEqual(replica["integrations"]["issues"], 4)
            wire.assert_not_called()
        self.assertEqual(original["integrations"], self.read()["integrations"])

    def test_failed_case_transaction_keeps_proposal_pending_and_rolls_back_all_ledgers(self):
        proposal = self.proposal()
        request = self.command("approve_proposal", id=proposal["id"], confirmed=True)
        previous = self.read()
        self.db.execute("BEGIN IMMEDIATE")
        approved = rollout.handle(self.db, self.owner, request, "reviewer", actor="jo")
        self.assertEqual(approved["revision"], 1)
        self.assertEqual(self.systems(approved)["crm"]["entries"][0]["status"], "synced")
        self.db.rollback()
        self.assertEqual(previous, self.read())
        retried = self.call(request, "reviewer", "jo")
        self.assertIsNone(retried["replayed"])
        self.assertEqual(len(retried["events"]), 1)
        self.assertEqual(len(self.systems(retried)["crm"]["entries"]), 1)

    def test_loopback_replica_uses_only_committed_events_and_recovers_a_lost_confirmation(self):
        folder = self.enterContext(TemporaryDirectory())
        path = Path(folder) / "replica.db"
        service = self.enterContext(rollout.books.service(path))
        worker = Thread(target=service.serve_forever,args=(.03,),daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(service.shutdown)
        os.environ["CALDER_SANDBOX_PORT"] = str(service.server_port)
        state = self.steps(PAID)
        self.assertEqual(state["integrations"]["issues"], 24)
        self.assertFalse(path.exists())
        deliver = rollout.books._replicate

        def interrupted(*args):
            deliver(*args)
            raise OSError("Lost acknowledgement")

        with patch.object(rollout.books, "_replicate", side_effect=interrupted):
            failed = self.call(self.command("sync"))
        self.assertEqual(failed["integrations"]["issues"], 24)
        confirmed = self.call(self.command("sync"))
        self.assertEqual(confirmed["integrations"]["issues"], 0)
        self.assertEqual(confirmed["events"], state["events"])
        self.call(self.command("sync"))
        with closing(connect(path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sandbox_books").fetchone()[0], 24)
            self.assertEqual(db.execute("SELECT count(DISTINCT scope) FROM sandbox_books").fetchone()[0], 4)
            first = db.execute("SELECT entry FROM sandbox_books LIMIT 1").fetchone()[0]
            self.assertNotIn("Local operator", first)
            self.assertNotIn(self.owner, first)


if __name__ == "__main__":
    unittest.main()
