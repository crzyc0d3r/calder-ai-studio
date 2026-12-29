"""Regression tests for scoring and evidence separation. No network requests."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from revenueguard import benchmark


HEADER = "order,status,amount_cents\n"


class ScoringTests(unittest.TestCase):
    def test_dollars_do_not_cancel_and_false_amounts_do_not_hide_behind_detection(self):
        labels = {"A": ("Proposed", 1000), "B": ("Proposed", 50), "C": ("Review", 0)}
        results = {"A": ("Proposed", 900), "B": ("Excluded", 0), "C": ("Proposed", 150)}
        report = benchmark.score(labels, results)
        self.assertEqual((report["precision"], report["recall"]), (0.5, 0.5))
        self.assertEqual((report["missed_cents"], report["excess_cents"]), (150, 150))
        self.assertEqual(report["status_accuracy"], 1 / 3)
        self.assertEqual(report["amount_accuracy"], 0)
        self.assertEqual(report["exact_accuracy"], 0)
        self.assertEqual(len(report["differences"]), 3)

    def test_missing_and_extra_records_count_even_when_both_would_be_zero(self):
        report = benchmark.score({"A": ("Review", 0)}, {"B": ("Excluded", 0)})
        self.assertEqual(report["orders"], 2)
        self.assertIsNone(report["precision"])
        self.assertIsNone(report["recall"])
        self.assertEqual(report["amount_accuracy"], 0)
        self.assertIsNone(report["differences"][0]["actual_cents"])
        self.assertIsNone(report["differences"][1]["expected_cents"])

    def test_development_examples_are_scored_by_the_real_investigation(self):
        with patch.object(benchmark, "_local") as model:
            report = benchmark.evaluate()
        model.assert_not_called()
        self.assertTrue(report["development"])
        self.assertEqual((report["labels"], report["expected_cents"]), (27, 378004))
        self.assertNotIn("gold.csv", report["evidence"])
        rules, = report["results"]
        self.assertEqual(rules["usage"]["calls"], 0)
        self.assertEqual(rules["metrics"]["true_positives"], 6)
        self.assertEqual(rules["metrics"]["differences"], [])


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.evidence = self.folder / "orders.csv"
        self.evidence.write_text("order,rate_usd,accepted\nZ44,99.40,yes\n", encoding="utf-8")
        self.gold = self.folder / "gold.csv"
        self.gold.write_text(HEADER + "Z44,Proposed,9940\n", encoding="utf-8")

    def cli(self, *args, code=0):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(benchmark.main([str(self.folder), "--json", *args]), code)
        return json.loads(output.getvalue())

    def test_excludes_gold_and_predictions_and_scores_changing_inputs(self):
        prediction = self.folder / "external.csv"
        prediction.write_text(HEADER + "Z44,Proposed,9930\n", encoding="utf-8")
        arg = "outside=" + str(prediction)
        report = self.cli("--predictions", arg)
        self.assertEqual(report["evidence"], ["orders.csv"])
        self.assertFalse(report["development"])
        rules, outside = report["results"]
        self.assertEqual(rules["metrics"]["exact_accuracy"], 1)
        self.assertEqual(outside["metrics"]["missed_cents"], 10)
        self.assertIsNone(outside["usage"])
        self.gold.write_text(HEADER + "Z44,Review,0\n", encoding="utf-8")
        changed = self.cli("--predictions", arg)
        self.assertEqual(changed["evidence_sha256"], report["evidence_sha256"])
        self.assertEqual(changed["results"][0]["metrics"]["excess_cents"], 9940)
        self.evidence.write_text("order,rate_usd,accepted\nZ44,9.35,yes\n", encoding="utf-8")
        updated = self.cli("--predictions", arg)
        self.assertNotEqual(updated["evidence_sha256"], report["evidence_sha256"])
        self.assertEqual(updated["results"][0]["metrics"]["excess_cents"], 935)

    def test_invalid_labels_and_aliasing_gold_are_rejected(self):
        self.assertIn("error", self.cli("--predictions", "copy=" + str(self.gold), code=2))
        for text in ("", "bad\n", HEADER, HEADER + "a,Review,0\na,Billed,0\n",
                     HEADER + "a,Proposed,0", HEADER + "a,Review,1", HEADER + "a,Proposed,9.50"):
            self.gold.write_text(text, encoding="utf-8")
            self.assertIn("error", self.cli(code=2))

    def test_rules_do_not_drop_unstructured_evidence(self):
        (self.folder / "waiver.txt").write_text("Z44 is waived.", encoding="utf-8")
        rules, = self.cli(code=1)["results"]
        self.assertIn("skipped", rules)
        self.assertNotIn("metrics", rules)

    def test_remote_profile_never_dispatches_and_baselines_require_opt_in(self):
        self.assertIn("error", self.cli("--baselines", code=2))
        with patch("calder.providers.catalog", return_value=[dict(id="remote", local=False)]), \
                patch("calder.providers.chat") as dispatch:
            rules, rejected = self.cli("--model", "remote", code=1)["results"]
        dispatch.assert_not_called()
        self.assertEqual(rules["metrics"]["exact_accuracy"], 1)
        self.assertIn("Remote models are disabled", rejected["error"])
        self.assertEqual(rejected["usage"]["calls"], 0)

    def test_comparisons_use_identical_evidence_and_preserve_failure_costs(self):
        measured = dict(calls=1, errors=0, total=30, cost_usd=None)
        agent = Mock(usage=measured)
        agent.challenge.return_value = []
        direct = Mock(usage=dict(measured, errors=1, cost_usd=0.003))
        direct.predict.side_effect = ValueError("Incomplete response")
        rag = Mock(usage=measured, invalid={})
        rag.predict.return_value = [dict(order="Z44", status="Review", amount=0)]
        with patch.object(benchmark, "_local", side_effect=[agent, direct, rag]):
            results = self.cli("--model", "local", "--baselines", code=1)["results"]
        self.assertEqual([r["method"] for r in results], ["rules", "analyst", "llm", "rag"])
        self.assertEqual(direct.predict.call_args.args[0], rag.predict.call_args.args[0])
        self.assertEqual([f["name"] for f in rag.predict.call_args.args[0]], ["orders.csv"])
        self.assertIsNone(results[1]["usage"]["cost_usd"])
        self.assertEqual(results[2]["error"], "Incomplete response")
        self.assertEqual(results[2]["usage"]["cost_usd"], 0.003)
        self.assertNotIn("metrics", results[2])
        self.assertEqual(results[3]["metrics"]["missed_cents"], 9940)


if __name__ == "__main__":
    unittest.main()
