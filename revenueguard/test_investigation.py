"""Independent billing scenarios, decision boundaries and revision persistence."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
import os
import unittest
from unittest.mock import Mock, patch

from calder import operations, storage, providers
from calder.testing import workspace
from . import audits
from .investigation import investigate


def batch(*lines):
    csv = "\n".join(("kind,order,customer,amount,accepted,reference", *lines))
    return [dict(name="register.csv", content=b64encode(csv.encode()).decode("ascii"))]


class ReconciliationTests(unittest.TestCase):
    def test_unknown_customer_new_price_and_partial_billing(self):
        result = investigate(batch("contract,,Alpine Haus,495.02,,S1", "work,Q-109,Alpine Haus,,yes,",
                                   "invoice,q109,,95.50,,I-7", "credit,Q-109,,4.09,yes,C-65",
                                   "receipt,Q109,,80,,R7", "work,Q-202,Greenfield,125.40,no,"))
        self.assertEqual(result["total"], 39543)
        self.assertEqual(result["open_amount"], 1550)
        self.assertEqual(result["paid"], 8000)
        self.assertTrue(result["can_approve"])
        self.assertEqual([r["status"] for r in result["rows"]], ["Proposed", "Excluded"])
        evidence = result["rows"][0]["evidence"]
        self.assertEqual(len(evidence), 5)
        self.assertIn("row 2", evidence[-1]["source"])

    def test_holds_prevent_unfounded_recommendations(self):
        for extra in ["invoice,A,Other,12.00,,I", "contract,,West,42,,C",
                      "receipt,A,,15,,PAY", "work,A,West,45,yes,", "waiver,A,,,no,W",
                      "credit,A,,1,,C", "invoice,A,,55,,I", "invoice,A,,2,no,I",
                      "waiver,A,,12,yes,W", "credit,A,,50,yes,C"]:
            with self.subTest(row=extra):
                report = investigate(batch("work,A,West,45,yes,", extra))
                self.assertEqual(report["total"], 0)
                self.assertEqual(report["rows"][0]["status"], "Review")
                self.assertFalse(report["can_approve"])

    def test_orphans_duplicates_and_near_matches(self):
        report = investigate(batch("work,X4,Ott,99,yes,", "work,X5,Ott,90,yes,",
                                   "invoice,x4,,20,,R-6", "invoice,x5,,10,,r6",
                                   "work,Y8,East,90,yes,", "invoice,Y08,,18,,IN8",
                                   "invoice,G2,,90,,IN2", "work,X1,Ott,10,yes,"))
        self.assertEqual(report["total"], 1000)
        self.assertFalse(report["can_approve"])
        self.assertEqual(sum(r["status"] == "Review" for r in report["rows"]), 5)

    def test_model_can_withhold_but_cannot_raise_amounts(self):
        analyst = Mock()
        analyst.challenge.return_value = [dict(order="WT-3", reason="Missing a countersignature")]
        packet = batch("work,WT-3,Flora,130,yes,", "work,WT-4,Flora,200,yes,")
        report = investigate(packet, analyst)
        self.assertEqual(report["total"], 20000)
        self.assertIn("countersignature", report["rows"][0]["reason"])
        self.assertFalse(report["can_approve"])
        analyst.extract.assert_not_called()
        analyst.challenge.return_value = [dict(order="X", reason="No evidence")]
        with self.assertRaisesRegex(ValueError, "unknown order"):
            investigate(packet, analyst)

    def test_unread_documents_and_orphan_contract_block_approval(self):
        files = batch("work,WT-4,Flora,200,yes,", "contract,,Unrelated,5,,")
        files.append(dict(name="policy.txt", content=b64encode(b"Awaiting signature.").decode()))
        with self.assertRaisesRegex(ValueError, "Choose a model"):
            investigate(files)
        analyst = Mock()
        analyst.extract.return_value = []
        analyst.challenge.return_value = []
        report = investigate(files, analyst)
        self.assertEqual(len(report["warnings"]), 2)
        self.assertFalse(report["can_approve"])

    def test_second_opinion_cannot_release_an_existing_hold(self):
        analyst = Mock()
        analyst.challenge.return_value = []
        records = batch("work,G2,Flora,130,,", "work,G3,Flora,140,yes,")
        report = investigate(records, analyst)
        self.assertEqual([r["order"] for r in analyst.challenge.call_args.args[0]], ["G3"])
        self.assertEqual(report["total"], 14000)
        self.assertFalse(report["can_approve"])
        analyst.reset_mock()
        result = investigate(batch("work,G2,Flora,130,,"), analyst)
        analyst.challenge.assert_not_called()
        self.assertIn("skipped", result["trace"][4]["detail"])
        self.assertFalse(result["can_approve"])


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.database = cls.enterClassContext(workspace())

    def setUp(self):
        self.owner = operations.Owner(self._testMethodName, self.database)
        self.start = dict(action="investigate", model="", title="Test site", files=audits.sample())

    def change(self, **body):
        return audits.post(self.database, self.owner, body)

    def read(self, case, suffix=""):
        return audits.get(self.database, self.owner, "id=" + case["id"] + suffix)

    def test_revisions_reopen_approval_and_preserve_original_evidence(self):
        first = self.change(**self.start)
        self.assertEqual((first["total"], first["paid"], first["open_amount"]), (370125, 60000, 135050))
        self.assertEqual(first["usage"]["calls"], 0)
        self.assertEqual(len(first["trace"]), 6)
        key = first["id"]
        dismissed = self.change(action="dismiss", id=key, revision=1, order="NL-104", note="Check again")
        self.assertEqual(dismissed["total"], 240100)
        restored = self.change(action="restore", id=key, revision=2, order="NL-104")
        self.assertEqual(restored["total"], first["total"])
        with self.assertRaisesRegex(ValueError, "review note"):
            self.change(action="approve", id=key, revision=3, note=" ")
        approved = self.change(action="approve", id=key, revision=3, note="Evidence checked.")
        self.assertFalse(approved["can_approve"])
        with self.assertRaisesRegex(ValueError, "Already approved"):
            self.change(action="approve", id=key, revision=4, note="Repeat approval")
        revised = self.change(**dict(self.start, id=key, revision=4,
                                     files=batch("work,N1,Commerce,99,yes,")))
        self.assertEqual((revised["status"], revised["total"]), ("Draft", 9900))
        self.assertEqual(len(revised["history"]), 5)
        self.assertEqual(self.read(first, "&revision=4"), approved)
        self.assertEqual(self.read(first), revised)
        self.assertEqual(self.read(first, "&revision=1"), first)

    def test_review_and_permissions_are_enforced_server_side(self):
        files = batch("work,B1,Martins,35,yes,", "work,C9,Martins,75,,")
        first = self.change(**dict(self.start, files=files))
        request = dict(action="approve", revision=1, id=first["id"], note="Checked documents")
        with self.assertRaisesRegex(ValueError, "Resolve"):
            self.change(**request)
        with self.assertRaisesRegex(ValueError, "permission"):
            audits.post(self.database, operations.Owner(str(self.owner), self.database, role="operator"), request)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            audits.get(self.database, "separate", "id=" + first["id"])
        with storage.connect(self.database, owner="separate") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM revenue_investigations").fetchone()[0], 0)
        self.assertEqual(first, self.read(first))

    def test_only_one_decision_wins_on_two_tabs(self):
        first = self.change(**self.start)

        def submit(_):
            try:
                return self.change(action="approve", id=first["id"], revision=1, note="Approved after review")["status"]
            except ValueError as error:
                self.assertIn("Another tab", str(error))
                return "stale"
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(submit, range(2)), ["Approved", "stale"])
        self.assertEqual(self.read(first)["revision"], 2)

    def test_evidence_race_during_model_call_cannot_overwrite_decision(self):
        first = self.change(**self.start)

        def competing_update(files, analyst):
            self.change(action="dismiss", id=first["id"], revision=1, order="NL-104", note="Needs review")
            return investigate(files)

        with patch.object(audits, "investigate", side_effect=competing_update):
            with self.assertRaisesRegex(ValueError, "Another tab"):
                self.change(**self.start, id=first["id"], revision=1)
        self.assertEqual(self.read(first)["revision"], 2)
        self.assertEqual(self.read(first, "&revision=1"), first)

    def test_model_failure_is_metered_without_rule_fallback(self):
        with patch.dict(os.environ, CALDER_MODEL="demo-model", CALDER_PROVIDERS_JSON="[]"):
            def incomplete(*args, **kwargs):
                return dict(content='{"complete":false,"challenges":[]}', model="demo-model",
                            usage=dict(prompt_tokens=10, completion_tokens=5))

            with patch.object(providers, "chat", side_effect=incomplete):
                with self.assertRaisesRegex(ValueError, "Incomplete"):
                    self.change(**dict(self.start, model="lmstudio", profile_revision=providers.revision()))
            self.assertEqual(audits.get(self.database, self.owner, "")["cases"], [])
            with storage.connect(self.database, owner=self.owner) as db:
                self.assertEqual(db.execute("SELECT status,total FROM calder_usage WHERE owner=%s",
                                            (self.owner,)).fetchall(), [("error", 15)])

    def test_watching_never_sends_to_remote_profiles(self):
        remote = '[{"id":"hosted","provider":"API","label":"Host","model":"x","base_url":"https://test.invalid/v1"}]'
        with patch.dict(os.environ, CALDER_PROVIDERS_JSON=remote), patch.object(providers, "chat") as chat:
            with self.assertRaisesRegex(ValueError, "Folder monitoring"):
                self.change(**dict(self.start, model="hosted", profile_revision=providers.revision(),
                                   watching=True, confirm_remote=True))
            chat.assert_not_called()
