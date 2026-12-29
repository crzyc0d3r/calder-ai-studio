"""Exercise the public Workbench evaluation API with a fresh journal per test."""
from copy import deepcopy
import json
import os
import unittest
from unittest.mock import patch

from calder.testing import workspace
from calder.lab import DEMO, Workbench, sample


ORDER = "Order NEO-440 ships to North River on Thursday."
SOURCE = {"include": False, "seed": 12, "count": 8,
          "files": [{"title": "Lakefront supplies", "text": ORDER}]}
DIRECT = {"question": "When does order NEO-440 ship to North River?",
          "expected": ["file-1-1"], "reference": ORDER, "kind": "direct"}
ABSENT = {"question": "When does order NEO-999 ship?", "expected": [], "kind": "missing"}


def method(run, name):
    return {"id": run["id"], "mode": name}


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"CALDER_MODEL": ""}))
        self.database = self.enterContext(workspace())
        self.bench = Workbench(self.database, {"atlas": DEMO, "other": DEMO})

    def call(self, action, *, owner="operator", project="atlas", **payload):
        reply = self.bench.open(owner, project, dict(action="eval_" + action, **payload))
        self.assertEqual(json.loads(json.dumps(reply, allow_nan=False)), reply)
        return reply

    def create(self, *cases, source=SOURCE):
        draft = self.call("prepare", source=source)
        return self.call("save", name="Shipping checks", source=source,
                         fingerprint=draft["fingerprint"], author="Mira",
                         cases=list(cases) or draft["cases"])

    def revise(self, suite, **changes):
        body = dict(base=suite["id"], cases=suite["cases"], fingerprint=suite["fingerprint"])
        return self.call("save", **(body | changes))

    def approve(self, suite, index=0, **changes):
        return self.revise(suite, **({"approve": suite["cases"][index]["id"],
                                      "reviewer": "Sasha"} | changes))

    def test_generated_cases_use_current_snapshot_and_preview_never_saves(self):
        draft = self.call("prepare", source=SOURCE)
        self.assertEqual(draft, self.call("prepare", source=SOURCE))
        self.assertIsNone(draft["id"])
        self.assertEqual(draft["reviewed"], 0)
        self.assertTrue(draft["cases"])
        self.assertTrue(all(c["author"] == "Calder" and "review" not in c for c in draft["cases"]))
        self.assertIn(["file-1-1"], [c["expected"] for c in draft["cases"]])
        project = self.call("prepare", source={"count": 4, "seed": 12})
        self.assertEqual(len(project["cases"]), 4)
        self.assertNotEqual(draft["fingerprint"], project["fingerprint"])
        self.assertNotEqual(draft["cases"], project["cases"])
        self.assertEqual(self.call("index"), {"suites": [], "runs": [], "targets": []})

    def test_upload_only_bypasses_project_capture_and_chunks_text_without_losing_words(self):
        def forbidden(*args):
            self.fail("A file-only experiment requested business data")
        self.bench = Workbench(self.database, capture=forbidden)
        long_text = ("Review loaded packages before sending them to the west terminal. " * 50) + ORDER
        source = dict(SOURCE, files=[{"title": "Dock report", "text": long_text}])
        suite = self.create(source=source)
        frozen = suite["snapshot"]
        self.assertEqual((frozen["facts"], frozen["checks"], frozen["version"]), ("", [], None))
        self.assertGreater(len(frozen["docs"]), 1)
        self.assertEqual(" ".join(d["text"] for d in frozen["docs"]), long_text)
        self.assertTrue(all(d["id"].startswith("file-1-") for d in frozen["docs"]))
        self.assertTrue(all(len(d["text"]) <= 2200 for d in frozen["docs"]))
        report = self.call("run", suite=suite["id"], modes=["hybrid"])
        self.assertEqual(report["questions"], len(suite["cases"]))
        self.assertTrue(all("case:live" not in r["citations"] for r in report["methods"][0]["rows"]))

    def test_report_claims_use_only_the_frozen_sources_in_offered_order(self):
        case = dict(question="How many Lumiere projectors are ready at Harbor Depot?",
                    expected=["DEPOT"], reference="Harbor Depot has eight Lumiere projectors ready.")
        suite = self.create(case, source={})
        report = self.call("run", suite=suite["id"], modes=["hybrid"], config={"limit": 1})
        row = report["methods"][0]["rows"][0]
        self.assertEqual(row["offered"], ["case:live", "DEPOT"])
        self.bench.capture = lambda *_: self.fail("Auditing a report must not recapture live data")
        request = dict(id=report["id"], mode="hybrid", case=row["case"],
                       claim="Eight projectors are ready. [1]\n" + case["reference"] + " [2]")
        result = self.call("audit", **request)
        self.assertTrue(result["passed"])
        self.assertEqual([c["refs"] for c in result["claims"]], [[1], [2]])
        for ref in (1, 3):
            changed = dict(request, claim=f"Harbor Depot has eight Lumiere projectors ready. [{ref}]")
            self.assertFalse(self.call("audit", **changed)["passed"])
        for wrong in (dict(owner="elsewhere"), dict(project="other"), dict(mode="dense"),
                      dict(case="unknown"), dict(id=suite["id"]), dict(claim=None)):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.call("audit", **(request | wrong))
        self.assertEqual(report, self.call("report", id=report["id"]))

    def test_captured_run_keeps_supplements_and_does_not_pollute_investigation_history(self):
        original = self.bench.open("operator", "atlas", {"action":"run","supplement":"Delivery memo\n"+ORDER})
        source = {"parent": original["id"]}
        draft = self.call("prepare", source=source)
        self.assertEqual(draft["snapshot"]["docs"], original["docs"])
        self.assertEqual(draft["snapshot"]["docs"][-1]["text"], ORDER)
        suite = self.create(dict(DIRECT,expected=["trial-1"]), source=source)
        self.call("run", suite=suite["id"], modes=["hybrid"])
        current = self.bench.open("operator", "atlas", {"action":"preview"})
        self.assertEqual(current["runs"], original["runs"])
        self.assertEqual(current["memory"], original["memory"])
        for scope in ({"owner":"outsider"}, {"project":"other"}):
            with self.assertRaises(ValueError):
                self.call("prepare", source=source, **scope)

    def test_generated_reviews_are_immutable_and_separate_from_draft_results(self):
        first = self.create()
        index = next(i for i,c in enumerate(first["cases"]) if c["expected"] and c["reference"])
        with self.assertRaises(ValueError):
            self.call("run", suite=first["id"], scope="reviewed")
        with self.assertRaises(ValueError):
            self.approve(first, index, reviewer=" CALDER ")
        second = self.approve(first, index)
        self.assertEqual((first["version"],second["version"]), (1,2))
        self.assertEqual(first["series"],second["series"])
        self.assertEqual(second["parent"],first["id"])
        self.assertEqual(second["reviewed"],1)
        row = second["cases"][index]
        self.assertEqual(row["review"]["reviewer"],"Sasha")
        self.assertEqual(row["author"],"Calder")
        self.assertNotIn("review",first["cases"][index])
        drafts = self.call("run", suite=second["id"], scope="draft", modes=["lexical"])
        reviewed = self.call("run", suite=second["id"], scope="reviewed", modes=["lexical"])
        self.assertEqual(drafts["questions"]+reviewed["questions"],second["total"])
        self.assertEqual([r["case"] for r in reviewed["methods"][0]["rows"]],[row["id"]])
        self.assertNotIn(row["id"],[r["case"] for r in drafts["methods"][0]["rows"]])
        with self.assertRaises(ValueError):
            self.call("compare",before=method(drafts,"lexical"),after=method(reviewed,"lexical"))
        self.bench = Workbench(self.database)
        self.assertEqual(self.call("open",suite=first["id"]),first)
        self.assertEqual(self.call("open",suite=second["id"]),second)
        self.assertEqual(self.call("report",id=reviewed["id"]),reviewed)
        self.assertEqual(len(self.call("index")["runs"]),2)

    def test_approval_requires_a_saved_label_a_reference_and_a_distinct_reviewer(self):
        draft = self.call("prepare",source=SOURCE)
        with self.assertRaises(ValueError):
            self.call("save",source=SOURCE,cases=draft["cases"],fingerprint=draft["fingerprint"],
                      approve=draft["cases"][0]["id"],reviewer="Rae")
        first = self.create(dict(DIRECT,reference="",review={"reviewer":"Fake"},author="Fake"),ABSENT)
        self.assertEqual(first["cases"][0]["author"],"Mira")
        self.assertEqual(first["reviewed"],0)
        with self.assertRaises(ValueError):
            self.approve(first)
        with self.assertRaises(ValueError):
            self.approve(first,1,reviewer="  miRA  ")
        with self.assertRaises(ValueError):
            self.approve(first,1,cases=[DIRECT,dict(ABSENT,question="What is NEO-222?")],author="Rae")
        second = self.approve(first,1)
        with self.assertRaises(ValueError):
            self.approve(second,1,reviewer="Pat")
        self.assertEqual(len(self.call("index")["suites"]),2)

    def test_review_checks_stay_out_of_labels_and_preview_scores_are_provisional(self):
        bad = dict(DIRECT, question="Who owns the depot?", reference="Marta owns the depot.")
        saved = self.create(DIRECT, ABSENT, bad)
        first, negative, wrong = saved["cases"]
        self.assertNotIn(first["id"], saved["review_notes"])
        self.assertIn(negative["id"], saved["review_notes"])
        self.assertIn("absent", saved["review_notes"][wrong["id"]][0])
        draft = self.call("run",suite=saved["id"],modes=["hybrid","lexical"])
        self.assertTrue(draft["provisional"])
        self.assertTrue(self.call("compare",before=method(draft,"lexical"),
                                 after=method(draft,"hybrid"))["provisional"])
        revised = self.approve(saved)
        run = self.call("run",suite=revised["id"],modes=["lexical"])
        self.assertFalse(run["provisional"])
        self.assertEqual((run["scope"],run["questions"]),("reviewed",1))
        self.assertEqual(run["methods"][0]["rows"][0]["case"],first["id"])
        self.assertTrue(self.call("report",id=draft["id"])["provisional"])
        # A client cannot suppress the source warnings or approve imported rows.
        copied = self.revise(revised,copy=True,imported=True,author="Al",review_notes={})
        self.assertEqual(copied["reviewed"],0)
        self.assertEqual(copied["review_notes"],saved["review_notes"])

    def test_reference_copied_verbatim_can_still_miss_the_requested_field(self):
        saved = self.create(dict(DIRECT,question="When is payment due for NEO-440?"))
        notes = saved["review_notes"][saved["cases"][0]["id"]]
        self.assertIn("payment due"," ".join(notes))
        self.assertEqual(saved["reviewed"],0)

    def test_edits_invalidate_only_the_affected_review(self):
        both = self.approve(self.approve(self.create(DIRECT,ABSENT)),1)
        self.assertEqual(both["reviewed"],2)
        for key,value in (("reference","Thursday"),("required_tools",["graph"]),("kind","multi-hop"),
                          ("question","When will order NEO-440 ship?"),("rationale","Revised source notes")):
            with self.subTest(key=key):
                cases = deepcopy(both["cases"])
                cases[0][key] = value
                copied = self.revise(both,cases=cases,author="Noel",copy=True)
                self.assertEqual(copied["version"],1)
                self.assertNotEqual(copied["series"],both["series"])
                self.assertEqual(copied["parent"],both["id"])
                self.assertEqual(copied["reviewed"],1)
                self.assertNotIn("review",copied["cases"][0])
                self.assertEqual(copied["cases"][0]["author"],"Noel")
                self.assertEqual(copied["cases"][1],both["cases"][1])
        self.assertEqual(self.call("open",suite=both["id"]),both)

    def test_source_relabeling_invalidates_review_and_never_steers_retrieval(self):
        files = SOURCE["files"]+[{"title":"Other","text":"All packages require inspection before pickup."}]
        original = self.approve(self.create(DIRECT,source=dict(SOURCE,files=files)))
        bad = self.revise(original,cases=[dict(DIRECT,expected=["file-2-1"])],author="Noel")
        self.assertEqual(bad["reviewed"],0)
        before = self.call("run",suite=original["id"],scope="reviewed",modes=["lexical"])
        after = self.call("run",suite=bad["id"],modes=["lexical"])
        correct = before["methods"][0]["rows"][0]
        wrong = after["methods"][0]["rows"][0]
        self.assertEqual(correct["actual"],["file-1-1"])
        self.assertEqual(correct["answer"],wrong["answer"])
        self.assertEqual(correct["actual"],wrong["actual"])
        self.assertEqual(correct["recall"],1)
        self.assertEqual(wrong["recall"],0)
        self.assertFalse(wrong["completed"])
        self.assertEqual(wrong["stage"],"Retrieval")

    def test_stale_saves_cannot_overwrite_or_advance_an_older_revision(self):
        first = self.create(DIRECT)
        second = self.revise(first,name="New title")
        with self.assertRaises(ValueError):
            self.revise(first,name="Concurrent title")
        with self.assertRaises(ValueError):
            self.revise(second,fingerprint="wrong")
        fork = self.revise(first,name="Separate copy",copy=True)
        self.assertNotEqual(fork["series"],second["series"])
        self.assertEqual(fork["version"],1)
        self.assertEqual(self.call("open",suite=second["id"]),second)
        self.assertEqual(len(self.call("index")["suites"]),3)

    def test_version_and_document_changes_block_stale_drafts_and_cross_snapshot_comparisons(self):
        live = sample("atlas","museum")
        self.bench = Workbench(self.database,capture=lambda *args:deepcopy(live))
        initial = self.call("prepare")
        case = dict(DIRECT,question="Who must sign the handover?",expected=["CHECK"],
                    reference=live["docs"][-1]["text"])
        first = self.create(case,source={})
        first_run = self.call("run",suite=first["id"],modes=["lexical"])
        for change in ("text","version"):
            with self.subTest(change=change):
                live = deepcopy(initial["snapshot"])
                if change=="text":
                    live["docs"][-1]["text"] = "The new manager signs the handover."
                else:
                    live["version"] += 1
                with self.assertRaises(ValueError):
                    self.call("save",cases=[case],author="Mira",fingerprint=initial["fingerprint"])
                changed = self.create(case,source={})
                other = self.call("run",suite=changed["id"],modes=["lexical"])
                with self.assertRaises(ValueError):
                    self.call("compare",before=method(first_run,"lexical"),after=method(other,"lexical"))
                frozen = self.call("run",suite=first["id"],modes=["lexical"])
                self.assertEqual(frozen["fingerprint"],initial["fingerprint"])
                self.assertEqual(frozen["methods"][0]["rows"][0]["answer"],
                                 first_run["methods"][0]["rows"][0]["answer"])

    def test_owner_and_project_isolation_in_history_review_run_and_comparison(self):
        suite = self.create(DIRECT)
        report = self.call("run",suite=suite["id"],modes=["lexical","graph"])
        for scope in ({"owner":"outsider"},{"project":"other"}):
            with self.subTest(scope=scope):
                self.assertEqual(self.call("index",**scope),{"suites":[],"runs":[],"targets":[]})
                for action,params in (
                    ("open",{"suite":suite["id"]}),("report",{"id":report["id"]}),
                    ("save",{"base":suite["id"],"cases":[DIRECT],"fingerprint":suite["fingerprint"]}),
                    ("run",{"suite":suite["id"]}),
                    ("compare",{"before":method(report,"graph"),"after":method(report,"lexical")})):
                    with self.assertRaises(ValueError):
                        self.call(action,**scope,**params)
        with self.assertRaises(ValueError):
            self.call("open",suite=report["id"])
        with self.assertRaises(ValueError):
            self.call("report",id=suite["id"])

    def test_real_tool_failure_and_paired_changes_are_directional_and_repeatable(self):
        suite = self.create(dict(DIRECT,required_tools=["graph"]),ABSENT)
        run = self.call("run",suite=suite["id"],modes=["lexical","graph"],config={"limit":1})
        lexical,graph = run["methods"]
        wrong = lexical["rows"][0]
        passed = graph["rows"][0]
        self.assertEqual(wrong["stage"],"Tool selection")
        self.assertEqual(wrong["recall"],1)
        self.assertEqual(wrong["tools"],0)
        self.assertTrue(passed["completed"])
        self.assertIn("graph",[step["key"] for step in passed["steps"]])
        self.assertIn("North River",passed["answer"])
        self.assertTrue(passed["claims"][0]["supported"])
        for one in (lexical,graph):
            summary=one["summary"]
            self.assertEqual(summary["total"],2)
            self.assertEqual(summary["samples"]["faithfulness"],1)
            self.assertEqual(summary["samples"]["abstention"],1)
            self.assertEqual(summary["abstention"],1)
            self.assertGreaterEqual(summary["p95"],summary["mean_ms"])
            lo,hi=summary["interval"]
            self.assertLessEqual(lo,summary["completed"])
            self.assertGreaterEqual(hi,summary["completed"])
        base = method(run,"lexical")
        candidate = method(run,"graph")
        up = self.call("compare",before=base,after=candidate)
        down = self.call("compare",before=candidate,after=base)
        self.assertEqual(up,self.call("compare",before=base,after=candidate))
        self.assertEqual((up["gains"],up["losses"],up["delta"]),(1,0,.5))
        self.assertEqual((down["gains"],down["losses"],down["delta"]),(0,1,-.5))
        self.assertEqual(up["changes"][0]["question"],DIRECT["question"])
        self.assertEqual(up["pairs"],2)
        self.assertEqual(up["p"],1)
        self.assertTrue(up["interval"][0] <= up["delta"] <= up["interval"][1])
        for selection in (base,method(run,"dense")):
            with self.assertRaises(ValueError):
                self.call("compare",before=base,after=selection)

    def test_pairing_uses_unchanged_labels_even_when_rows_move(self):
        original = self.create(DIRECT,ABSENT)
        revised = self.revise(original,cases=[ABSENT,dict(DIRECT,reference="Thursday")],author="Noel")
        last = self.revise(revised,cases=[dict(DIRECT,question="When are NEO-440 deliveries?")],author="Noel")
        before,after,outside = [method(self.call("run",suite=s["id"],modes=["hybrid"]),"hybrid")
                                for s in (original,revised,last)]
        comparison = self.call("compare",before=before,after=after)
        self.assertEqual(comparison["pairs"],1)
        self.assertEqual(comparison["excluded"],[1,1])
        self.assertEqual(comparison["before"]["samples"]["recall"],0)
        self.assertIsNone(comparison["before"]["recall"])
        self.assertEqual(comparison["delta"],0)
        self.assertEqual(comparison["changes"],[])
        self.assertIsNone(comparison["interval"])
        with self.assertRaises(ValueError):
            self.call("compare",before=before,after=outside)

    def test_invalid_source_fields_and_case_labels_are_rejected_without_recording(self):
        for source in ({"include":False},{"count":0},{"count":81},{"seed":-1},{"seed":True},
                       {"files":SOURCE["files"]*13},{"files":[{"title":"data","text":"x"*100001}]},
                       {"files":[{"title":"","text":"No title"}]},{"name":" "}):
            with self.assertRaises(ValueError):
                self.call("prepare",source=source)
        draft = self.call("prepare",source=SOURCE)
        for cases in ([],[DIRECT,dict(DIRECT,question=DIRECT["question"].upper())],
                      [dict(DIRECT,expected=["unavailable"])],[dict(DIRECT,required_tools=["invent"])],
                      [dict(DIRECT,expected=["file-1-1","file-1-1"])],[dict(DIRECT,expected=[])],
                      [dict(DIRECT,question=" ")],[dict(DIRECT,required_tools=["search","search"])]):
            with self.assertRaises(ValueError):
                self.call("save",source=SOURCE,fingerprint=draft["fingerprint"],cases=cases,author="Mira")
        self.assertEqual(self.call("index"),{"suites":[],"runs":[],"targets":[]})

    def test_invalid_experiment_input_never_creates_a_report(self):
        suite = self.create(DIRECT)
        for changes in ({"modes":[]},{"modes":["graph","graph"]},{"modes":["none"]},
                        {"config":{"limit":0}},{"config":{"mode":"dense"}},{"scope":"all"},
                        {"config":{"model":True}},{"config":{"order":["recall"]}}):
            with self.assertRaises(ValueError):
                self.call("run",suite=suite["id"],**changes)
        self.assertEqual(self.call("index")["runs"],[])


if __name__ == "__main__":
    unittest.main()
