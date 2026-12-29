"""Exercise local-only benchmark requests against an in-memory transport."""
from base64 import b64encode
import json
import os
import unittest
from unittest.mock import patch

from revenueguard.baselines import Baseline
from revenueguard.test_analyst import REMOTE, Response


def upload(name, text):
    return dict(name=name, content=b64encode(text.encode()).decode())


def evidence():
    rows = ["kind,order,customer,amount,accepted,reference"]
    for order, customer in [("A-10", "Amber"), ("B-20", "Blue"), ("C-30", "Cedar")]:
        rows.append(f"work,{order},{customer},174.25,yes,")
        rows.extend(f"invoice,{order},{customer},1,,{customer}-{i}" for i in range(5))
    return [upload("hidden-source-name.csv", "\n".join(rows))]


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="test-llm", CALDER_OLLAMA_MODEL="",
                                     CALDER_PROVIDERS_JSON=json.dumps([REMOTE])))
        self.client = self.enterContext(patch("calder.providers.HTTPConnection")).return_value
        self.remote = self.enterContext(patch("calder.providers.HTTPSConnection")).return_value

    def run_method(self, method):
        self.client.reset_mock()
        predictions = [dict(status="Proposed", amount=16925)]
        self.client.getresponse.side_effect = [Response(predictions=predictions) for _ in range(3)]
        baseline = Baseline("scope", "lmstudio")
        results = baseline.predict(evidence(), method)
        self.assertEqual(results, [dict(order=k, **predictions[0]) for k in ("A-10", "B-20", "C-30")])
        self.assertEqual((baseline.usage["calls"], baseline.usage["total"]), (3, 90))
        self.assertGreater(baseline.usage["ms"], 0)
        requests = [json.loads(call.args[2]) for call in self.client.request.call_args_list]
        for request in requests:
            self.assertEqual([m["role"] for m in request["messages"]], ["system", "user"])
            self.assertNotIn("hidden-source-name", json.dumps(request))
        return [json.loads(request["messages"][1]["content"]) for request in requests]

    def test_same_questions_and_no_cross_target_retrieval(self):
        direct, rag = self.run_method("llm"), self.run_method("rag")
        for full, retrieved in zip(direct, rag, strict=True):
            self.assertEqual(full["target"], retrieved["target"])
            self.assertEqual(full["question"], retrieved["question"])
            self.assertEqual(len(full["evidence"]), 18)
            self.assertEqual(len(retrieved["evidence"]), 5)
            for item in retrieved["evidence"]:
                self.assertIn(item, full["evidence"])
                self.assertEqual(item["order"], retrieved["target"])
                self.assertEqual(set(item), {"order", "customer", "kind", "accepted", "amount", "reference"})

    def test_local_profile_and_structured_sources_required(self):
        for model in ("", "cloud", "missing"):
            with self.assertRaisesRegex(ValueError, "local"):
                Baseline("scope", model)
        baseline = Baseline("scope", "lmstudio")
        with self.assertRaises(ValueError):
            baseline.predict(evidence(), "unknown")
        with self.assertRaisesRegex(ValueError, "structured"):
            baseline.predict([upload("contract.txt", "Unstructured evidence")], "rag")
        with self.assertRaises(ValueError):
            baseline.predict([upload("gold.csv", "order,status,amount\nA-10,Review,0")], "llm")
        os.environ["CALDER_MODEL"] = "other"
        with self.assertRaisesRegex(ValueError, "profiles changed"):
            baseline.predict(evidence(), "llm")
        self.client.request.assert_not_called()
        self.remote.request.assert_not_called()
        self.assertEqual(baseline.usage["calls"], 0)

    def test_malformed_prediction_counts_as_missing_without_losing_later_orders(self):
        valid = dict(status="Review", amount=0)
        for bad in ([], [valid, valid], [dict(status="Wrong", amount=0)],
                    [dict(status="Proposed", amount=True)], [dict(status="Review", amount=7)],
                    [dict(status="Proposed", amount=0)], [dict(status="Billed")]):
            with self.subTest(bad=bad):
                baseline = Baseline("scope", "lmstudio")
                self.client.getresponse.side_effect = [Response(predictions=x) for x in ([valid], bad, [valid])]
                rows = baseline.predict(evidence(), "rag")
                self.assertEqual([r["order"] for r in rows], ["A-10", "C-30"])
                self.assertEqual(list(baseline.invalid), ["B-20"])
                self.assertEqual((baseline.usage["calls"], baseline.usage["errors"]), (3, 1))
                self.assertEqual(baseline.usage["total"], 90)

    def test_order_aliases_are_one_question_and_provider_errors_are_visible(self):
        records = "kind,order,amount,accepted,reference\nwork,X-1,100,yes,\ninvoice,x_1,100,,B"
        self.client.getresponse.side_effect = [Response(predictions=[dict(status="Billed", amount=0)])]
        baseline = Baseline("scope", "lmstudio")
        result = baseline.predict([upload("sample.csv", records)], "llm")
        self.assertEqual(result, [dict(order="X-1", status="Billed", amount=0)])
        self.assertEqual(baseline.usage["calls"], 1)
        self.client.request.side_effect = OSError("no transport")
        with self.assertRaisesRegex(ValueError, "A-10.*Model request failed"):
            Baseline("scope", "lmstudio").predict(evidence(), "llm")
        self.remote.request.assert_not_called()
