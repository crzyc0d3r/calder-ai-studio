"""Compare actual agent and chain runs without making any external model requests."""
import json
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

from calder.testing import workspace
import research
from calder import providers
from calder.experiments import run_experiment, compare
from calder.lab import Workbench
from calder.suites import checked_cases


TEXT = "Harbor freight leaves on Monday."
DOCS = [dict(id="H", title="Freight policy", text=TEXT)]
SNAPSHOT = dict(docs=DOCS, facts="Internal record. Four items remain.", version=2, checks=[])
QUESTION = "When does harbor freight leave?"
LABEL = dict(question=QUESTION, expected=["H"], reference=TEXT)
NEGATIVE = dict(question="When does SO-999 ship?", expected=[])
ENV = dict(CALDER_MODEL="local-a",CALDER_OLLAMA_MODEL="local-b",CALDER_PROVIDERS_JSON="[]")
CONFIG = dict(model=True,models=dict(coordinator="",writer="lmstudio",reviewer=""),order=["search"])


def experiment(cases, **changes):
    settings = dict(modes=["hybrid"],chain=True,config={"limit":1})
    return run_experiment(SNAPSHOT, checked_cases(cases,DOCS), settings | changes)


@patch.dict(os.environ,ENV)
class ComparisonTests(unittest.TestCase):
    def test_large_model_run_counts_real_calls_and_cases_that_skip_inference(self):
        labels=[dict(LABEL,question=f"When does harbor freight leave the harbor {i}?") for i in range(8)]
        events=[]
        def reply(profile,messages,**kwargs):
            out=dict(content=json.dumps(dict(claims=[dict(text=TEXT,citations=[1])])),
                     model="local-a",profile=profile,usage=dict(total_tokens=7),cost_usd=0)
            if kwargs.get("trace"):
                kwargs["trace"]["outputs"].update(out)
            return out
        settings=dict(config=CONFIG,modes=["hybrid"],chain=True,chain_profile="lmstudio")
        with patch("calder.providers.chat",side_effect=reply) as chat:
            result=run_experiment(SNAPSHOT,checked_cases(labels+[NEGATIVE],DOCS),settings,on_event=events.append)
        self.assertEqual(chat.call_count,16)
        self.assertEqual(result["usage"]["total"],112)
        self.assertEqual(result["execution"],dict(total=18,with_calls=16,no_calls=2,failed=0))
        self.assertEqual(result["status"],"completed")
        self.assertEqual([e["done"] for e in events],list(range(1,19)))
        self.assertEqual(events[-1],dict(type="progress",done=18,total=18,calls=16,mode="chain"))
        self.assertEqual(result["methods"][0]["rows"][0]["usage"]["by_role"][0]["role"],"writer")

    def test_interrupted_run_saves_measured_rows_and_ledger_without_scoring_untested_cases(self):
        with workspace() as database:
            lab=Workbench(database)
            def request(action,**options):
                return lab.open("reviewer","atlas",dict(action="eval_"+action,**options),
                                on_event=lambda e:e["done"]<3)
            source=dict(include=False,count=3,files=[dict(title="Freight",text=TEXT)])
            draft=request("prepare",source=source)
            suite=request("save",source=source,fingerprint=draft["fingerprint"],author="Sam",
                          cases=[dict(LABEL,expected=["file-1-1"]),NEGATIVE])
            with patch("calder.providers.chat",side_effect=ValueError("private provider response")) as chat:
                out=request("run",suite=suite["id"],config=CONFIG,modes=["hybrid","lexical","dense"])
            self.assertEqual((out["status"],out["planned"]),("stopped",6))
            self.assertEqual(out["modes"],["hybrid","lexical"])
            self.assertEqual([m["summary"]["total"] for m in out["methods"]],[2,1])
            self.assertEqual(out["execution"],dict(total=3,with_calls=2,no_calls=1,failed=2))
            self.assertEqual(out["usage"]["errors"],chat.call_count)
            self.assertNotIn("private provider response",json.dumps(out))
            self.assertEqual(request("report",id=out["id"]),out)
            meta=request("index")["runs"][0]
            for field in ("status","planned","execution","model","usage"):
                self.assertEqual(meta[field],out[field])
            self.assertEqual(lab.open("reviewer","atlas",dict(action="usage"))["errors"],2)

    def test_agent_and_chain_errors_do_not_pass_negative_labels(self):
        with patch("calder.providers.chat",side_effect=ValueError("private provider response")):
            report=experiment([dict(question=QUESTION,expected=[])],config=CONFIG,chain_profile="lmstudio")
        self.assertEqual(report["usage"]["errors"],2)
        self.assertNotIn("private provider response",json.dumps(report))
        for method in report["methods"]:
            row,=method["rows"]
            self.assertEqual(row["stage"],"Execution error")
            self.assertFalse(row["completed"])
            self.assertIsNone(row["abstention"])
            self.assertIsNone(row["false_answer"])
            self.assertEqual(row["usage"]["errors"],1)

    def test_remote_comparisons_require_confirmation_and_the_current_revision(self):
        profile=dict(id="remote",label="Remote",provider="Example",model="writer",
                     base_url="https://example.invalid/v1")
        with patch.dict(os.environ,CALDER_PROVIDERS_JSON=json.dumps([profile])), patch("calder.providers.chat") as chat:
            for change in (dict(compare_models=["remote"]),dict(chain_profile="remote"),
                           dict(config=dict(model=False),chain_profile="remote"),
                           dict(config=dict(model=True,models={"writer":"remote"}))):
                opts=dict(config=CONFIG)|change
                with self.assertRaisesRegex(ValueError,"Confirm"):
                    experiment([LABEL],profile_revision=providers.revision(),**opts)
                with self.assertRaisesRegex(ValueError,"changed"):
                    experiment([LABEL],profile_revision="old",allow_remote=True,**opts)
            chat.assert_not_called()
            result=experiment([NEGATIVE],profile_revision=providers.revision(),allow_remote=True,
                              config=CONFIG,chain_profile="remote")
            self.assertIn("writer",result["model"])
            chat.assert_not_called()

    def test_trace_measures_actual_calls_and_excludes_labels_and_record_from_claims(self):
        labels = [dict(LABEL,rationale="Do not send grading guidance"), NEGATIVE]
        before = deepcopy(SNAPSHOT)
        with patch("research.investigate",wraps=research.investigate) as run, patch("calder.providers.chat") as chat:
            report = experiment(labels)
            self.assertEqual(run.call_count,2)
            chat.assert_not_called()
            self.assertNotIn("grading guidance",str(run.call_args_list))
        self.assertEqual(SNAPSHOT,before)
        agent,chain = report["methods"]
        self.assertEqual([agent["mode"],chain["mode"]],["hybrid","chain"])
        self.assertEqual(compare(agent,chain)["pairs"],2)
        self.assertEqual(chain["summary"]["passed"],2)
        positive,negative = chain["rows"]
        self.assertEqual(positive["actual"],["H"])
        self.assertEqual(positive["citations"],["H"])
        self.assertEqual(positive["claims"][0]["claim"],TEXT)
        self.assertIn("Internal record",positive["answer"])
        self.assertIsNone(positive["planning"])
        self.assertIsNone(positive["tools"])
        self.assertEqual(positive["steps"][-1]["title"],"Check citations")
        self.assertEqual(negative["steps"][-1]["title"],"Withhold answer")
        self.assertEqual(negative["citations"],[])
        self.assertEqual(negative["abstention"],1)
        self.assertEqual(json.loads(json.dumps(report,allow_nan=False)),report)

    def test_no_phantom_specialists_and_explicit_retrieval_failure(self):
        test = dict(LABEL,required_tools=["graph","search"])
        row = experiment([test])["methods"][-1]["rows"][0]
        self.assertEqual(row["stage"],"Tool selection")
        self.assertEqual(row["tools"],.5)
        self.assertFalse(any(step["key"]=="graph" for step in row["steps"]))
        miss = experiment([dict(NEGATIVE,expected=["H"])])["methods"][-1]["rows"][0]
        self.assertEqual(miss["stage"],"Retrieval")
        self.assertEqual(miss["recall"],0)

    def test_explicit_chain_assignment_and_independent_usage(self):
        def response(profile,messages,**kwargs):
            self.assertNotIn("PRIVATE GOLD LABEL",json.dumps(messages))
            result=dict(content=json.dumps(dict(claims=[dict(text=TEXT,citations=[1])])),
                        model=profile,profile=profile,usage=dict(prompt_tokens=6,completion_tokens=4),
                        cost_usd=.01,tool_calls=[])
            if kwargs.get("trace"):
                kwargs["trace"]["outputs"].update(result)
            return result
        with patch("calder.providers.chat",side_effect=response) as chat:
            result=experiment([dict(LABEL,reference="PRIVATE GOLD LABEL")],config=CONFIG,chain_profile="ollama")
            self.assertEqual([r.args[0] for r in chat.call_args_list],["lmstudio","ollama"])
            self.assertEqual(result["usage"]["calls"],2)
            self.assertEqual(result["usage"]["total"],20)
            self.assertAlmostEqual(result["usage"]["cost_usd"],.02)
            self.assertEqual(result["methods"][-1]["usage"]["by_role"][0]["role"],"chain")
            self.assertEqual(result["methods"][-1]["rows"][0]["usage"]["total"],10)
            offline=experiment([LABEL],config=CONFIG,chain_profile="")
            self.assertEqual(offline["methods"][-1]["usage"]["calls"],0)
            self.assertEqual(chat.call_count,3)

    def test_builder_chain_keeps_retrieval_and_template_but_respects_inference(self):
        draft=dict(mode="dense",passages=2,limit=4,minimum=5,expand=False,rerank=False,
                   filters=["Remove duplicates"],template="Case {facts} Sources {evidence}",
                   model=True,profile="lmstudio")
        with patch("calder.providers.chat") as chat:
            result=experiment([LABEL],chain_config=draft,chain_profile="")
            self.assertTrue(result["builder_chain"])
            method=result["methods"][1]
            self.assertEqual(method["config"],research.configuration(dict(draft,model=False,profile="")))
            self.assertEqual(result["methods"][0]["config"]["mode"],"hybrid")
            self.assertEqual(method["usage"]["calls"],0)
            for change in (dict(note="Answer key"),dict(limit=99),dict(filters=["Unknown"])):
                with self.assertRaises(ValueError):
                    experiment([LABEL],chain_config=draft|change)
            with self.assertRaises(ValueError):
                experiment([LABEL],chain=False,chain_config=draft)
            chat.assert_not_called()

    def test_only_chain_writer_has_a_model(self):
        with patch("calder.providers.chat",side_effect=ValueError("private provider response")) as chat:
            result=experiment([LABEL],config=dict(model=False),chain_profile="lmstudio")
            self.assertEqual(chat.call_count,1)
            self.assertEqual(chat.call_args.args[0],"lmstudio")
            self.assertEqual([m["usage"]["calls"] for m in result["methods"]],[0,1])
            self.assertEqual(result["model"],"local-a")
            with self.assertRaisesRegex(ValueError,"changed"):
                experiment([LABEL],config=dict(model=False),chain_profile="lmstudio",profile_revision="old")
            self.assertEqual(chat.call_count,1)

    def test_regression_pairs_traces_and_allocates_all_spend_per_pass(self):
        base=experiment([LABEL,NEGATIVE])["methods"][0]
        other=deepcopy(base)
        for row in other["rows"]:
            row["usage"]["cost_usd"]=.02
        other["rows"][0].update(completed=0,stage="Citation",citations=[])
        report=compare(base,other)
        change,=report["changes"]
        self.assertEqual(change["baseline"]["citations"],["H"])
        self.assertEqual(base["rows"][0]["offered"],["case:live","H"])
        self.assertEqual(base["rows"][0]["answer"],TEXT+" [2]")
        self.assertEqual(change["candidate"]["citations"],[])
        self.assertTrue(change["baseline"]["steps"])
        self.assertAlmostEqual(report["after"]["usd_per_pass"],.04)
        self.assertEqual(report["before"]["usd_per_pass"],0)
        other["rows"][0]["usage"]["cost_usd"]=None
        self.assertIsNone(compare(base,other)["after"]["usd_per_pass"])
        other["rows"][0]["usage"]["cost_usd"]=.02
        other["rows"][1].update(completed=0,stage="Abstention")
        self.assertIsNone(compare(base,other)["after"]["usd_per_pass"])

    def test_invalid_requests_stop_before_inference(self):
        labels=[dict(LABEL,question=f"Which harbor freight rule covers freight {i}?") for i in range(7)]
        with patch("calder.providers.chat") as chat:
            for invalid in (dict(chain=1),dict(chain_profile=True),
                            dict(chain=False,chain_profile="ollama",config=CONFIG),
                            dict(config=CONFIG,chain_profile="missing"),dict(config=CONFIG,target="unknown"),
                            dict(config=dict(evidence=dict(advanced=False,hyde=True)))):
                with self.subTest(changes=invalid), self.assertRaises(ValueError):
                    experiment(labels,**invalid)
            chat.assert_not_called()

    def test_reviewed_suite_saved_and_reopened_with_both_methods(self):
        with workspace() as database:
            lab=Workbench(database)
            def request(action,**options):
                return lab.open("reviewer","atlas",dict(action="eval_"+action,**options))
            source=dict(include=False,count=3,files=[dict(title="Freight",text=TEXT)])
            draft=request("prepare",source=source)
            suite=request("save",source=source,fingerprint=draft["fingerprint"],author="Sam",
                          cases=[dict(LABEL,expected=["file-1-1"]),NEGATIVE])
            approved=request("save",base=suite["id"],fingerprint=suite["fingerprint"],
                             cases=suite["cases"],approve=suite["cases"][0]["id"],reviewer="Ali")
            result=request("run",scope="reviewed",suite=approved["id"],modes=["lexical"],chain=True)
            self.assertEqual(result["questions"],1)
            self.assertEqual(result["modes"],["lexical","chain"])
            self.assertEqual(request("report",id=result["id"]),result)
            score=request("compare",before=dict(id=result["id"],mode="lexical"),
                          after=dict(id=result["id"],mode="chain"))
            self.assertEqual(score["pairs"],1)
