"""RevenueGuard model contract tests. Replace only the transport, never call an external model."""
from io import BytesIO
import json
import os
import unittest
from unittest.mock import patch

from calder import operations, supervisor
from revenueguard.analyst import Analyst, catalog


RATE = "Northline Foods agrees to pay $1,450.50 per accepted installation."
WAIVER = "Signed amendment AM-10 waives the installation fee for work order NL-103 only."
DOCS = [dict(source="Contract.txt", text=RATE + "\n" + WAIVER)]
ORDERS = [dict(order="NL-103", customer="Northline Foods")]
TERMS = dict(document=1, kind="contract", customer="Northline Foods", order="", reference="",
             amount_usd="1450.50", accepted=None, quote=RATE)
EXEMPT = dict(document=1, kind="waiver", customer="Northline Foods", order="NL-103",
              reference="AM-10", amount_usd="", accepted=True, quote=WAIVER)
ROWS = [dict(order="NL-103", rate=145050, amount=145050, status="Proposed",
             evidence=[dict(source="file.csv · row 3", text="Work · NL-103 · Confirmed")])]
CONCERN = dict(order="NL-103", reason="A signed amendment waives this fee.", quote=WAIVER)
REMOTE = dict(id="cloud", provider="Private", model="reader", label="Remote reader",
              base_url="https://provider.invalid/v1", input_per_million=1, output_per_million=3)


class Response(BytesIO):
    status = 200

    def __init__(self, finish="stop", counts=True, complete=True, **items):
        message = dict(content=json.dumps(dict(complete=complete, **items)))
        data = dict(choices=[dict(message=message, finish_reason=finish)])
        if counts:
            data["usage"] = dict(prompt_tokens=20, completion_tokens=10)
        super().__init__(json.dumps(data).encode())

    def getheader(self, key, default):
        return "application/json"


class AnalystTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="test-writer",
                                     CALDER_OLLAMA_MODEL="reader", CALDER_PROVIDERS_JSON=json.dumps([REMOTE])))
        self.local = self.enterContext(patch("calder.providers.HTTPConnection")).return_value
        self.remote = self.enterContext(patch("calder.providers.HTTPSConnection")).return_value
        self.agent = Analyst("scope", "lmstudio")

    def test_profile_guard_binds_server_destination_and_confirmation(self):
        profiles = catalog("scope")
        self.assertEqual([p["id"] for p in profiles if p["selected"]], ["lmstudio"])
        self.assertNotIn("provider.invalid", json.dumps(profiles))
        for key, consent in (("", True), ("server", True), ("cloud", False), ("cloud", 1)):
            with self.assertRaises(ValueError):
                Analyst("scope", key, consent)
        cloud = Analyst("scope", "cloud", True)
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([dict(REMOTE, model="other")])
        with self.assertRaisesRegex(ValueError, "profiles changed"):
            cloud.challenge(ROWS, [])
        self.remote.request.assert_not_called()
        self.local.request.assert_not_called()

    def test_remote_metering_and_rates(self):
        self.remote.getresponse.return_value = Response(challenges=[])
        cloud = Analyst("scope", "cloud", True)
        self.assertEqual(cloud.challenge(ROWS, []), [])
        self.assertEqual(cloud.usage["cost_usd"], 0.00005)
        self.assertEqual(cloud.calls[0]["profile"], "cloud")
        os.environ["CALDER_PROVIDERS_JSON"] = json.dumps([dict(REMOTE, input_per_million=None)])
        with self.assertRaisesRegex(ValueError, "rates"):
            Analyst("scope", "cloud", True).challenge(ROWS, [])
        self.assertEqual(self.remote.request.call_count, 1)

    def test_scoped_access_and_quota_denial_happen_before_transport(self):
        for owner in (operations.Owner("a", None, denied=["model"]),
                      operations.Owner("b", None, docs={"revenueguard": ["limited"]})):
            self.assertEqual(catalog(owner), [])
            with self.assertRaises(ValueError):
                Analyst(owner, "lmstudio")
        owner = operations.Owner("operator", None, accounts="test-account")
        agent = Analyst(owner, "lmstudio")
        with patch("calder.operations._reserve", side_effect=ValueError("Quota")) as reserve:
            with self.assertRaisesRegex(ValueError, "Quota"):
                agent.challenge(ROWS, [])
            reserve.assert_called_once_with(owner, "calls", "lmstudio")
        self.assertEqual(agent.usage["calls"], 0)
        self.local.request.assert_not_called()

    def test_extract_and_challenge_cite_only_evidence_and_meter_both_calls(self):
        self.local.getresponse.side_effect = [Response(facts=[TERMS, EXEMPT]), Response(challenges=[CONCERN])]
        facts = self.agent.extract(DOCS, ORDERS)
        self.assertEqual(facts[0]["amount"], 145050)
        self.assertEqual((facts[1]["source"], facts[1]["quote"]), ("Contract.txt", WAIVER))
        self.assertEqual(facts[1]["customer"], "")
        concern, = self.agent.challenge(ROWS, DOCS)
        self.assertEqual(concern["order"], "NL-103")
        self.assertIn(WAIVER, concern["reason"])
        self.assertEqual(self.agent.usage["total"], 60)
        self.assertEqual(self.agent.usage["calls"], 2)
        self.assertEqual([c["role"] for c in self.agent.calls], ["contract_analyst", "billing_reviewer"])
        request = json.loads(self.local.request.call_args.args[2])
        self.assertEqual(request["model"], "test-writer")
        self.assertTrue(request["response_format"]["json_schema"]["strict"])
        self.assertEqual(json.loads(request["messages"][1]["content"])["rows"][0]["rate"], "$1,450.50")
        self.assertEqual(ROWS[0]["rate"], 145050)
        with self.assertRaisesRegex(ValueError, "call limit"):
            self.agent.challenge(ROWS, [])
        self.assertEqual(self.agent.usage["calls"], 2)
        self.assertIsNone(supervisor.current_budget.get())

    def test_refuses_invented_evidence_or_invalid_fields(self):
        for item in (dict(TERMS, document=True), dict(TERMS, document=2), dict(TERMS, amount_usd="450.50"),
                     dict(TERMS, amount_usd="1450.505"), dict(TERMS, quote="Unseen words"),
                     dict(TERMS, order="NL-103"), dict(EXEMPT, order="NL-10"), dict(EXEMPT, customer="Fake"),
                     dict(EXEMPT, accepted=1), dict(EXEMPT, reference="AM-1"), dict(TERMS, extra=True)):
            with self.subTest(item=item):
                self.local.getresponse.return_value = Response(facts=[item])
                agent = Analyst("scope", "lmstudio")
                with self.assertRaises(ValueError):
                    agent.extract(DOCS, ORDERS)
                self.assertEqual((agent.usage["errors"], agent.usage["total"]), (1, 30))

    def test_structured_only_executes_reviewer_and_preserves_unknown_usage(self):
        self.local.getresponse.return_value = Response(challenges=[], counts=False)
        self.assertEqual(self.agent.extract([], ORDERS), [])
        self.assertEqual(self.agent.challenge(ROWS, []), [])
        self.assertEqual(self.agent.usage["calls"], 1)
        self.assertIsNone(self.agent.usage["total"])
        self.assertIsNone(self.agent.usage["cost_usd"])

    def test_unconfirmed_or_conditional_terms_do_not_authorize_a_waiver(self):
        for phrase in ("Draft", "Unsigned", "Not signed", "If signed"):
            with self.subTest(phrase=phrase):
                quote = WAIVER.replace("Signed", phrase)
                docs = [dict(source="amendment.txt", text=quote)]
                self.local.getresponse.return_value = Response(facts=[dict(EXEMPT, quote=quote)])
                fact, = Analyst("scope", "lmstudio").extract(docs, ORDERS)
                self.assertIsNone(fact["accepted"])

    def test_approval_words_inside_ids_do_not_determine_consent(self):
        for phrase, expected in (("Signed waiver", True), ("Signed only if approved", None),
                                 ("Waiver", None), ("Not signed", None)):
            with self.subTest(phrase=phrase):
                quote = f"{phrase} SIGNED-14 waives the fee for IF-376."
                item = dict(EXEMPT, customer="", order="IF-376", reference="SIGNED-14", quote=quote)
                self.local.getresponse.return_value = Response(facts=[item])
                fact, = Analyst("scope", "lmstudio").extract([dict(source="w.txt", text=quote)], [])
                self.assertIs(fact["accepted"], expected)
                self.assertEqual(fact["quote"], quote)

    def test_rejects_false_citations_unknown_orders_and_partial_reviews(self):
        for data in (dict(challenges=[dict(CONCERN, quote="Not in the file")]),
                     dict(challenges=[dict(CONCERN, order="NL-999")]),
                     dict(challenges=[CONCERN, CONCERN]), dict(challenges=[], finish="length"),
                     dict(challenges=[], complete=False)):
            with self.subTest(data=data):
                self.local.getresponse.return_value = Response(**data)
                with self.assertRaises(ValueError):
                    Analyst("scope", "lmstudio").challenge(ROWS, DOCS)

    def test_no_implicit_truncation_or_fallback_when_provider_fails(self):
        with self.assertRaisesRegex(ValueError, "Split"):
            self.agent.extract([dict(text="x" * 33000)], [])
        self.local.request.assert_not_called()
        self.local.request.side_effect = OSError("unavailable")
        with self.assertRaisesRegex(ValueError, "Model request failed"):
            self.agent.challenge(ROWS, [])
        self.assertEqual(self.agent.usage["errors"], 1)
        self.assertEqual(self.agent.usage["calls"], 1)
        self.remote.request.assert_not_called()
