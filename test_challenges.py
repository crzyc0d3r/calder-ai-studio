"""Adversarial suites, attested labels and controlled comparisons on temporary stores."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import research
from calder import evidence, operations
from calder.lab import Workbench
from calder.runtime import Team


DOCS = [dict(id="M",title="Museum hours",text="The museum closes at 9 pm.")]
REVIEW = dict(reviewer="Reviewer",at="2024-03-01T12:00:00Z")
LABEL = dict(question="When does the museum close?",expected=["M"],reference=DOCS[0]["text"],
             rationale="PRIVATE ANSWER KEY",author="Author",review=REVIEW)
NEGATIVE = dict(question="What is the museum tracking ID?",expected=[],author="Author",review=REVIEW)
DATA = dict(name="External collection",docs=DOCS,cases=[LABEL,NEGATIVE])
CONFIG = dict(model=True,models=dict(coordinator="",writer="lmstudio",reviewer=""),order=["search"])


class ChallengeTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.lab = Workbench(directory/"test.db")
        self.enterContext(patch.dict(os.environ,CALDER_MODEL="local-a",CALDER_OLLAMA_MODEL="local-b",
                                     CALDER_PROVIDERS_JSON="[]"))
        self.chat = self.enterContext(patch("calder.providers.chat",side_effect=AssertionError("unexpected model")))

    def call(self,action,owner="reviewer",**fields):
        return self.lab.open(owner,"atlas",dict(action="eval_"+action,**fields))

    def test_stress_suite_is_draft_and_reports_per_category_false_answers(self):
        suite = self.call("fixture")
        self.assertEqual((suite["source_count"],suite["total"],suite["reviewed"]),(40,120,0))
        self.assertEqual(len(set(c["kind"] for c in suite["cases"])),6)
        self.assertTrue(all(c["reference"] for c in suite["cases"] if c["expected"]))
        with self.assertRaisesRegex(ValueError,"No questions"):
            self.call("run",suite=suite["id"],scope="reviewed")
        report = self.call("run",suite=suite["id"],modes=["hybrid"])
        team = report["methods"][0]
        self.assertEqual(team["summary"]["samples"]["false_answer"],40)
        self.assertEqual(team["summary"]["false_answer"],
                         sum(r["status"]=="answered" for r in team["rows"] if not r["expected"])/40)
        self.assertEqual(sum(s["total"] for s in team["summary"]["slices"]),120)
        self.assertEqual(self.call("report",id=report["id"]),report)
        self.chat.assert_not_called()

    def test_preserve_review_attestation_and_require_fresh_labels_for_derived_tests(self):
        initial = self.call("import_reviewed",dataset=DATA,attested=True)
        self.assertEqual(initial["reviewed"],2)
        self.assertTrue(initial["cases"][0]["review"]["external"])
        self.assertEqual(initial["snapshot"]["docs"],DOCS)
        changed = self.call("perturb",suite=initial["id"])
        self.assertEqual(changed["reviewed"],0)
        self.assertEqual(changed["parent"],initial["id"])
        self.assertEqual(initial["fingerprint"],changed["fingerprint"])
        self.assertEqual([c["expected"] for c in changed["cases"]],[["M"],[]])
        self.assertEqual(self.call("open",suite=initial["id"]),initial)
        partial = self.call("run",suite=initial["id"],scope="reviewed",offset=1,count=1,modes=["hybrid"])
        self.assertEqual((partial["questions"],partial["offset"],partial["available"]),(1,1,2))
        self.assertEqual(partial["methods"][0]["rows"][0]["question"],NEGATIVE["question"])

    def test_reject_invalid_or_unattested_reviews(self):
        invalid = [dict(reference=""),dict(review=None),dict(review=dict(REVIEW,reviewer=" AUTHOR ")),
                   dict(review=dict(REVIEW,at="2024-11-30")),dict(review=dict(REVIEW,at="not a date")),
                   dict(review=dict(REVIEW,at="2999-01-01T00:00:00Z")),dict(expected=["absent"])]
        for patch_row in invalid:
            with self.subTest(invalid=patch_row), self.assertRaises(ValueError):
                self.call("import_reviewed",dataset=dict(DATA,cases=[LABEL|patch_row]),attested=True)
        with self.assertRaisesRegex(ValueError,"Confirm"):
            self.call("import_reviewed",dataset=DATA,attested="yes")
        with self.assertRaisesRegex(ValueError,"unique"):
            self.call("import_reviewed",dataset=dict(DATA,docs=DOCS*2),attested=True)
        self.assertEqual(self.call("index"),dict(suites=[],runs=[],targets=[]))

    def test_import_and_archival_reads_respect_grants(self):
        admin = operations.Owner("reviewer",self.lab.database)
        restricted = operations.Owner("reviewer",self.lab.database,docs={"atlas":["A"]})
        operator = operations.Owner("reviewer",self.lab.database,role="operator")
        denied = operations.Owner("reviewer",self.lab.database,denied=["evaluation"])
        for owner in (restricted,operator,denied):
            with self.assertRaises(ValueError):
                self.call("import_reviewed",owner,dataset=DATA,attested=True)
        for owner in (restricted,denied):
            with self.assertRaises(ValueError):
                self.call("fixture",owner)
        saved = self.call("import_reviewed",admin,dataset=DATA,attested=True)
        with self.assertRaises(ValueError):
            self.call("open",restricted,suite=saved["id"])

    def test_compare_models_runs_two_actual_writers_without_sending_grades(self):
        def response(profile,messages,**kwargs):
            self.assertNotIn("PRIVATE ANSWER KEY",json.dumps(messages))
            answer = dict(claims=[dict(text=DOCS[0]["text"],citations=[1])])
            result = dict(content=json.dumps(answer),profile=profile,model=profile,cost_usd=.02,
                          usage=dict(prompt_tokens=9,completion_tokens=6),tool_calls=[])
            if kwargs.get("trace"):
                kwargs["trace"]["outputs"].update(result)
            return result
        self.chat.side_effect=response
        initial = self.call("import_reviewed",dataset=DATA,attested=True)
        report = self.call("run",suite=initial["id"],scope="reviewed",count=1,modes=["hybrid"],
                           config=CONFIG,compare_models=["ollama"])
        self.assertEqual([c.args[0] for c in self.chat.call_args_list],["lmstudio","ollama"])
        self.assertEqual(report["modes"],["hybrid","writer@ollama"])
        self.assertEqual(report["usage"]["total"],30)
        self.assertEqual(report["usage"]["cost_usd"],.04)
        first,second = report["methods"]
        cfg = deepcopy(first["config"])
        cfg["models"]["writer"]="ollama"
        self.assertEqual(second["config"],cfg)
        self.assertEqual(first["rows"][0]["case"],second["rows"][0]["case"])
        paired = self.call("compare",before=dict(id=report["id"],mode="hybrid"),
                           after=dict(id=report["id"],mode="writer@ollama"))
        self.assertEqual(paired["pairs"],1)

    def test_bound_models_and_windows_before_any_inference(self):
        suite = self.call("fixture")
        settings = dict(suite=suite["id"],config=CONFIG,modes=["hybrid"],count=2,compare_models=["ollama"])
        for changes in (dict(count=201),dict(count=5,chain="invalid"),dict(config={"model":False}),dict(offset=120),
                        dict(count=0),dict(count=True),dict(offset=-1),dict(compare_models="ollama"),
                        dict(compare_models=["lmstudio"]),dict(compare_models=["ollama","ollama"]),
                        dict(compare_models=["unknown"])):
            with self.subTest(body=changes), self.assertRaises(ValueError):
                self.call("run",**(settings|changes))
        self.chat.assert_not_called()

    def test_specific_field_guard_preserves_real_ids_and_count_questions(self):
        q = "What is the tracking number for the museum?"
        simple = dict(docs=DOCS,version=1,facts="",checks=[])
        self.assertEqual(evidence.missing(q,DOCS),["tracking number"])
        self.assertEqual(Team(DOCS).run(q)["status"],"abstained")
        self.assertEqual(research.investigate("atlas",q,simple)["status"],"abstained")
        tracking = dict(id="T",title="Museum parcels",text="The museum tracking number is SH-424.")
        docs = DOCS+[tracking]
        self.assertEqual(evidence.guard(q,docs),[tracking])
        self.assertEqual(Team(docs).run(q)["status"],"answered")
        self.assertEqual(research.investigate("atlas",q,dict(simple,docs=docs))["status"],"answered")
        self.assertEqual(evidence.missing("What is the number of exhibits in the museum?",DOCS),[])
        self.assertEqual(evidence.missing("What is the tracking ID?",[dict(text="Tracking ID unavailable.")]),
                         ["tracking ID"])
        self.assertEqual(evidence.missing("What is the purchase order number?",[dict(text="Approved PO-183.")]),[])


if __name__ == "__main__":
    unittest.main()
