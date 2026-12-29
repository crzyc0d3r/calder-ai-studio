"""Exercise both entry points without downloading models or contacting network services."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from calder import evidence, neural, usage
from calder.evaluation import audit
from calder.experiments import evaluate_one, run_experiment
from calder.runtime import Team, configuration, excerpts
from research import investigate, scope

DOCS = [
    dict(id="ORDER-71", title="Order 71", text="Item Q went to the harbor on Friday."),
    dict(id="SHIP", title="Shipment", text="The harbor freight departs on Monday."),
    dict(id="TEAMS", title="Counting", text="The harbor team has five clerks."),
]
SNAPSHOT = dict(docs=DOCS, facts="", version=3, checks=[])
ADVANCED = dict(advanced=True)
NEURAL = dict(advanced=True, neural=True)
ENV = dict(CALDER_MODEL="local-test", CALDER_EMBED_MODEL="fixture", CALDER_PROVIDERS_JSON="[]",
           CALDER_RERANK_URL="", CALDER_RERANK_MODEL="")
QUESTION = "When does the harbor freight depart?"


def both(question, case=SNAPSHOT, **settings):
    agent = Team(case["docs"], facts=case["facts"]).run(question, settings)
    chain = investigate("atlas", question, case, settings)
    return agent, chain


class RecordSelectionTests(unittest.TestCase):
    def setUp(self):
        self.right = dict(id="JOB-85", title="Sumac repair estimate",
                          text="Sumac repairs under JOB-85 cost £140 only after inspection.")
        self.other = dict(id="JOB-62", title="Maple repair estimate",
                          text="Maple repairs under JOB-62 cost £220 only after delivery.")
        self.policy = dict(id="REF-2", title="Sumac refund policy",
                           text="Accounting approves Sumac refunds under REF-2.")
        self.sources = [self.other, self.right, self.policy]
        self.question = "I heard Sumac repairs cost £220. What fee and condition are on file?"

    def test_price_correction_follows_customer_even_if_the_distractor_ranks_first(self):
        for q in (self.question, self.question.lower(), self.question.replace("£220", "£199")):
            with self.subTest(q=q):
                self.assertEqual(evidence.guard(q, self.sources, 1), [self.right])
                selected = evidence.select(q, self.sources, facts="Maple total £220.")
                self.assertEqual([doc["id"] for doc in selected], ["JOB-85"])
                repaired = excerpts(q, self.sources)
                self.assertEqual(repaired, self.right["text"]+" [2]")
                self.assertTrue(audit(repaired, self.sources)["passed"])
                self.assertFalse(evidence.answer_gaps(q, repaired, self.sources, {2}))
                self.assertTrue(evidence.answer_gaps(q, self.other["text"]+" [1]", self.sources, {1}))
                self.assertTrue(evidence.answer_gaps(q, repaired+"\n"+self.policy["text"]+" [3]",
                                                    self.sources, {2,3}))

    def test_contract_stress_questions_use_only_the_requested_records(self):
        from calder.challenges import fixture
        from calder.suites import checked_cases
        data = fixture()
        cases = checked_cases(data["cases"],data["docs"])
        # Exercise all reported prices, including the one with no competing
        # quote. Keep a two-document question and an absent order as controls.
        sample = [c for c in cases if c["kind"]=="false premise"]
        sample.extend(next(c for c in cases if c["kind"]==kind) for kind in ("multi-hop","missing"))
        snapshot = dict(SNAPSHOT, docs=list(reversed(data["docs"])))
        report = run_experiment(snapshot,sample,dict(modes=["hybrid","lexical","dense","graph"],
                                                     config=dict(evidence=ADVANCED),chain=True))
        self.assertEqual(len(report["methods"]),5)
        for method in report["methods"]:
            for row in method["rows"]:
                with self.subTest(method=method["mode"], question=row["question"]):
                    self.assertTrue(row["completed"],row["issues"])
                    self.assertCountEqual(row["citations"],row["expected"])

    def test_unsupported_record_and_incomplete_answer(self):
        self.assertEqual(evidence.select(self.question, [self.other]), [])
        self.assertEqual(excerpts(self.question, [self.other]), "")
        direct = "What fee applies to Sumac repairs?"
        self.assertEqual(evidence.select(direct, [self.other]), [])
        self.assertTrue(evidence.subject_mismatch(direct, self.other["text"], [self.other]))
        for answer in ("Sumac JOB-62 costs £220 only after delivery.", "Sumac costs £140.",
                       "Sumac repairs require inspection.", "£220 only after delivery."):
            with self.subTest(answer=answer):
                self.assertTrue(evidence.answer_gaps(self.question, answer+" [2]", self.sources, {2}))
        for answer in ("Sumac JOB-62 costs £140 after inspection.", "£140 after inspection."):
            self.assertEqual(evidence.subject_mismatch(self.question, answer, self.sources), "JOB-62" in answer)

    def test_one_document_can_contain_two_customers_even_at_the_same_price(self):
        same_price = self.other["text"].replace("220", "140")
        correct = self.right["text"]
        for text in (correct+" "+same_price, same_price+" "+correct):
            doc = dict(id="LEDGER", title="Repairs", text=text)
            for advanced in (False,True):
                selected, = evidence.select(self.question, [doc], options=dict(advanced=advanced))
                self.assertEqual(selected["text"], correct)
                self.assertEqual(text[selected["start"]:selected["end"]], correct)
            self.assertEqual(excerpts(self.question,[doc]), correct+" [1]")
            for wrong in (same_price, correct.replace("Sumac", "Maple")):
                self.assertTrue(evidence.answer_gaps(self.question,wrong+" [1]",[doc],{1}))
            self.assertFalse(evidence.answer_gaps(self.question,correct+" [1]",[doc],{1}))

    def test_amount_lookups_and_comparisons_keep_their_meaning(self):
        for q in ("I heard the repair costs £220. Is that correct?",
                  "I was quoted fees under £220. Which jobs qualify?"):
            self.assertEqual(evidence.verification_question(q), q)
        for q in ("Which repairs cost £220?", "Which jobs have fees under £220?",
                  "What are the fees for Maple and Sumac repairs?"):
            self.assertEqual(evidence.verification_question(q), q)
            self.assertEqual(len(evidence.select(q, self.sources[:2])), 2)
        separate = dict(id="TERMS",title="Sumac payment terms",text="Sumac must pay after inspection.")
        self.assertEqual(evidence.relevant_sources(self.question, [self.right, separate]),[self.right, separate])

    @patch.dict(os.environ, ENV | {"CALDER_MODEL":"any-model"})
    @patch("calder.providers.policy", lambda key: {"writer_mode":"quote"})
    def test_chain_single_sentence_decision_preserves_citations_and_can_abstain(self):
        snapshot = dict(SNAPSHOT,docs=self.sources)
        for choice in (True, False):
            with self.subTest(choice=choice), patch("calder.providers.chat",
                    return_value=dict(content=json.dumps(dict(quote=choice)))) as chat:
                result = investigate("atlas",self.question,snapshot,dict(model=True,profile="lmstudio"))
                self.assertEqual(result["status"], "answered" if choice else "abstained")
                self.assertEqual(result["evidence"]["cited"], ["JOB-85"] if choice else [])
                self.assertEqual(result["evidence"]["offered"], ["JOB-85"])
                self.assertNotIn("220",chat.call_args.args[1][-1]["content"])
                if choice:
                    self.assertEqual(result["claims"], [dict(text=self.right["text"], citations=[1])])

    @patch.dict(os.environ, ENV)
    def test_agent_reviews_a_correction_and_preserves_the_original_question(self):
        from calder.local import complete
        prompts = []
        def infer(profile, messages, **kwargs):
            payload = json.loads(messages[-1]["content"])
            prompts.append(payload)
            if "claims" not in payload:
                return dict(content=json.dumps(dict(claims=[dict(text=self.other["text"],citations=[1])])))
            return dict(content=json.dumps(dict(supported=True,unsupported=[])))

        with patch("calder.providers.chat",side_effect=infer):
            state = Team(self.sources,inference=complete).run(self.question,dict(
                order=["search"],model=True,models=dict(coordinator="",writer="lmstudio",reviewer="lmstudio")))
        self.assertEqual(state["question"], self.question)
        self.assertEqual(["claims" in p for p in prompts], [False, True])
        for payload in prompts:
            self.assertNotIn("220", payload["question"])
            self.assertEqual(payload["evidence"],[dict(ref=1,text=self.right["text"])])
        self.assertEqual(state["answer"], self.right["text"]+" [1]")
        self.assertIn("repair", [step["key"] for step in state["events"]])


class SharedEvidenceTests(unittest.TestCase):
    def test_related_records_do_not_answer_missing_attributes(self):
        rows = [dict(id="INV-64", title="Billing", text="INV-64 was issued on Monday for $212.00."),
                dict(id="M", title="Billing terms", text="Receipts are recorded in the ledger.")]
        snapshot = dict(SNAPSHOT, docs=rows, facts="The accounting office handles all inquiries.")
        for q in ("When is payment due for INV-64?", "What interest rate applies to this invoice?",
                  "How long is the warranty?", "What is the deadline for disputing an invoice?",
                  "What phone number should I call about billing?", "Which early payment discount applies?",
                  "How long must we retain the ledger?", "What cancellation fee applies?"):
            with self.subTest(question=q):
                for result in both(q,snapshot):
                    self.assertEqual(result["status"],"abstained")
                    self.assertFalse(result["evidence"]["cited"])
                    self.assertTrue(result["evidence"]["trace"]["missing"])

    def test_valid_requested_fields_and_exceptions_still_reach_the_writer(self):
        for q,statement in (
                ("When is payment due?", "Payment is due within 30 days of acceptance."),
                ("What interest rate applies?", "Overdue payments incur 2% interest."),
                ("What is the deadline for disputing an invoice?", "Disputes must arrive within ten days."),
                ("How long is the warranty?", "The warranty lasts two years."),
                ("What phone number should I call?", "Call 415-555-0164 for assistance."),
                ("How long must we keep receipts?", "Receipts are kept for seven years."),
                ("Which early payment discount applies?", "No early payment discount applies.")):
            with self.subTest(question=q):
                source = dict(id="policy",title="Terms",text=statement)
                self.assertEqual(evidence.missing(q,[source]),[])
                self.assertEqual(evidence.answer_gaps(q,statement+" [1]",[source],{1}),[])

    def test_verbatim_but_incomplete_repair_is_withheld(self):
        unrelated = "Invoice INV-64 records a payment of $212.00."
        policy = unrelated+" Payment is due within 14 days."
        question = "When is payment due for INV-64?"
        sources = [dict(id="INV-64",title="Billing",text=policy)]
        self.assertTrue(audit(unrelated+" [1]",sources)["passed"])
        self.assertIn("payment due",evidence.answer_gaps(question,unrelated+" [1]",sources,{1}))
        with patch("calder.runtime.excerpts",return_value=unrelated+" [1]"):
            state = Team(sources,inference=lambda *_: unrelated+" [1]").run(
                question,dict(order=["search"],model=True))
        self.assertEqual(state["status"],"abstained")
        self.assertFalse(state["evidence"]["cited"])
        self.assertEqual([step["key"] for step in state["events"]][-4:],["audit","repair","audit","stop"])
        self.assertIn("payment due",state["audit"]["uncovered"])

    def test_concise_value_must_match_the_requested_field(self):
        doc = dict(id="P", text="Payment is due in 30 days. Delivery takes 15 days.")
        self.assertFalse(evidence.answer_gaps("When is payment due?", "30 days [1]", [doc], {1}))
        for value in ("15 days","0 days"):
            self.assertTrue(evidence.answer_gaps("When is payment due?", value+" [1]", [doc], {1}))
        order = dict(id="SO-567",text="The price for SO-567 varies.")
        self.assertTrue(evidence.answer_gaps("What does SO-567 cost?", order["text"]+" [1]", [order], {1}))

    def test_frequency_is_distinct_from_an_amount_or_condition(self):
        question = "How many times may we authorize a charge?"
        for text, valid in (("Authorize a charge only once.", True), ("Authorize a charge two times.", True),
                            ("Authorize a $30 charge once delivery is confirmed.", False)):
            gaps = evidence.answer_gaps(question, text+" [1]", [dict(id="A", text=text)], {1})
            self.assertEqual(not gaps, valid, text)

    def test_citations_do_not_substitute_for_an_answer(self):
        source = dict(id="M",title="Warehouse",text="The truck leaves on Tuesday. The dock has a green door.")
        self.assertTrue(evidence.answer_gaps("When does the truck leave?","The dock has a green door. [1]",[source],{1}))
        self.assertFalse(evidence.answer_gaps("When does the truck leave?","Tuesday [1]",[source],{1}))
        self.assertTrue(evidence.answer_gaps("When does the truck leave?","The truck is green. [1]",[source],{1}))
        self.assertTrue(evidence.missing("When is payment due?",[dict(text="Payment was received on Monday.")]))
        self.assertTrue(evidence.answer_gaps("How many boxes are on truck TR-102?",
            "Truck TR-102 carries boxes. [1]",[dict(id="TR-102",text="Truck TR-102 carries boxes.")],{1}))

    def test_requested_value_type_must_be_present_in_the_passage(self):
        for question,value in [
                ("What is the turnaround time for a repair?", "Repairs take four business days."),
                ("What is the service date for the repair?", "The repair is scheduled for 2026-07-14."),
                ("What is the deadline for repairs?", "Complete repairs before 16:30 UTC."),
                ("What is the return address for repairs?", "Send repairs to 31 Acorn Road."),
                ("What is the support email for repairs?", "Contact shop@example.test for repairs.")]:
            with self.subTest(question=question):
                irrelevant=dict(id="A",title="Repair policy",text="Repairs are approved by the service desk.")
                supported=dict(id="B",title="Repair times and contacts",text=value)
                self.assertTrue(evidence.missing(question,[irrelevant]))
                self.assertFalse(evidence.missing(question,[supported]))
                self.assertEqual(evidence.guard(question,[irrelevant,supported]),[supported])

    def test_recognize_codes_and_named_entities_in_both_paths(self):
        with patch("calder.providers.chat") as chat, patch("calder.neural._post") as post:
            for query in ("ORDER-710", "How do ORDER-71 and ORDER-7 relate?", "Hotel #22", "Ticket 354"):
                for result in both(query, evidence=dict(NEURAL, hyde=True)):
                    self.assertEqual(result["status"], "abstained")
                    self.assertTrue(result["evidence"]["trace"]["missing"])
                    self.assertEqual(result["evidence"]["cited"], [])
            chat.assert_not_called()
            post.assert_not_called()
        for result in both("Where did ORDER-71 go?"):
            self.assertEqual(result["evidence"]["cited"], ["ORDER-71"])
        self.assertFalse(evidence.missing("site 7", [dict(text="site 07")]))
        self.assertEqual(evidence.missing("Hotel 99", [dict(text="Hotel 990")]), ["Hotel 99"])

    def test_omitted_conditions_and_reversed_time_are_rejected(self):
        original = "The callout is free only when the signed service addendum is on file."
        self.assertTrue(audit(original+" [1]", [dict(text=original)])["passed"])
        for claim in ("The callout is free.", "The callout is free unless the signed service addendum is on file.",
                      "The callout is free only when signed."):
            verdict = audit(claim+" [1]", [dict(text=original)])
            self.assertFalse(verdict["passed"])
            self.assertIn("condition", str(verdict["claims"][0]["issues"]))
        self.assertFalse(audit("The team pays before approval. [1]",
                               [dict(text="The team pays after approval.")])["passed"])

    def test_retrieved_offered_and_cited_are_distinct(self):
        answer = "The harbor freight departs on Monday."
        config = configuration(dict(order=["search"], model=True))
        team = Team(DOCS, inference=lambda *_: answer+" [1]")
        row = evaluate_one(team, dict(id="a", question=QUESTION, expected=["SHIP", "TEAMS"], kind="manual"), config)
        self.assertIn("TEAMS", row["offered"])
        self.assertEqual(row["citations"], ["SHIP"])
        self.assertEqual(row["stage"], "Citation")
        result = investigate("atlas", QUESTION, SNAPSHOT, dict(passages=1))
        self.assertGreater(len(result["evidence"]["retrieved"]), 1)
        self.assertEqual(result["evidence"]["offered"], ["SHIP"])
        self.assertEqual(result["evidence"]["cited"], ["SHIP"])

    def test_budget_never_truncates_a_condition_or_reuses_its_citation_index(self):
        long = "The harbor freight is free " + "throughout the region " * 16 + "only when approved."
        first = dict(id="LONG", title="Harbor freight", text=long)
        docs = [first, DOCS[1]]
        bounded = dict(advanced=True, budget=256)
        shown = evidence.select(QUESTION, docs, options=bounded)
        self.assertEqual([s["id"] for s in shown], ["SHIP"])
        self.assertLessEqual(sum(len(s["text"]) for s in shown), 256)
        for result in both(QUESTION, dict(SNAPSHOT, docs=[first]), evidence=bounded):
            self.assertEqual(result["status"], "abstained")
            self.assertEqual(result["evidence"]["used"], 0)
            self.assertEqual(result["evidence"]["offered"], [])
        for bad in (dict(budget=0), dict(advanced=1), dict(hyde=True), dict(neural=True),
                    dict(server="http://example.invalid"), dict(budget=8001)):
            with self.assertRaises(ValueError):
                configuration(dict(evidence=bad))
            with self.assertRaises(ValueError):
                investigate("atlas", QUESTION, SNAPSHOT, dict(evidence=bad))

    def test_children_retain_original_parent_offsets_and_compress_irrelevant_text(self):
        text = "New menu. " * 50 + "The harbor freight departs on Monday. " + "Repairs in progress. " * 10
        docs = [dict(id="A", title="Site notices", text=text)]
        output = evidence.retrieve(QUESTION, docs, options=ADVANCED)
        hit, = output["hits"]
        child = hit["child"]
        self.assertEqual(text[child["start"]:child["end"]], DOCS[1]["text"])
        portion, = evidence.select(QUESTION, [hit], options=ADVANCED)
        self.assertEqual(portion["text"], text[portion["start"]:portion["end"]])
        self.assertEqual(portion["id"], "A")
        self.assertNotIn("New menu", portion["text"])
        self.assertNotIn("Repairs", portion["text"])

    def test_checkpoint_and_receipt_stay_aligned(self):
        team = Team(DOCS)
        first = team.run(QUESTION, dict(evidence=ADVANCED))
        step = next(i for i, event in enumerate(first["events"], 1) if event["key"] == "write")
        again = team.resume(json.loads(json.dumps(first)), step)
        while again["status"] == "running":
            again = team.advance(again)
        self.assertEqual(first["evidence"], again["evidence"])
        self.assertEqual(team.trace(again)["evidence"], again["evidence"])


@unittest.skipUnless(Path(__file__).with_name("revenueguard").is_dir(), "RevenueGuard absent")
class RevenueRegressionTests(unittest.TestCase):
    def setUp(self):
        from revenueguard import product as p
        self.state = p.initial()
        self.case = dict(version=0, docs=p.DOCS, state=self.state, report=p.report(self.state))
        self.question = ("What is the installation fee after site acceptance, when is it waived at Hotel 12, "
                         "and how are partial receipts against the correction reference handled?")

    def snapshot(self, question, full):
        docs = scope(dict(case=self.case, slug="revenueguard", full=full, question=question))
        return dict(SNAPSHOT, docs=docs, facts="No waiver is on file.")

    def test_scoped_and_full_revenue_records_do_not_cross_match(self):
        for question, expected in (
                ("What is the installation fee for WO-899?", "abstained"),
                ("Which signed work order authorizes the installation fee for Hotel 99?", "abstained"),
                ("What is the installation fee for WO-811?", "answered")):
            for full in (True, False):
                case = self.snapshot(question, full)
                for config in ({}, dict(evidence=ADVANCED), dict(evidence=ADVANCED, mode="graph")):
                    pair = both(question, case, **config)
                    for result in (*pair, investigate("revenueguard", question, self.case, config)):
                        self.assertEqual(result["status"], expected)
                        if expected == "answered":
                            self.assertIn("WO-811", result["evidence"]["cited"])
                            self.assertIn("$1,200", result["answer"])
                            self.assertNotIn("W12", result["evidence"]["cited"])
                        else:
                            self.assertEqual(result["evidence"]["cited"], [])
                            self.assertIn("No matching record", result["answer"])

    def test_three_document_billing_answer_and_omission_check(self):
        ids = {"MSA", "W12", "CASH"}
        label = dict(question=self.question, expected=sorted(ids), id="three", kind="compound")
        for full in (True, False):
            case = self.snapshot(self.question, full)
            waiver = next(d for d in case["docs"] if d["id"] == "W12")
            self.assertFalse(audit("The installation fee at Hotel 12 is waived. [1]", [waiver])["passed"])
            for config in ({}, dict(evidence=ADVANCED)):
                for result in both(self.question, case, **config):
                    self.assertTrue(ids <= set(result["evidence"]["cited"]))
                    self.assertIn("countersigned", result["answer"])
                    self.assertIn("Partial settlement", result["answer"])
                report = run_experiment(case, [label], dict(config=config))
                for method in report["methods"]:
                    row, = method["rows"]
                    self.assertTrue(row["completed"], (method["mode"], row["issues"]))
                    self.assertTrue(ids <= set(row["citations"]))


@patch.dict(os.environ, ENV)
class ModelRetrievalTests(unittest.TestCase):
    def test_embedding_timeout_identifies_the_call_in_both_reports(self):
        with patch("calder.neural.HTTPConnection") as client:
            client.return_value.getresponse.side_effect = TimeoutError("private-server-name")
            report = run_experiment(SNAPSHOT,[dict(id="one",question=QUESTION,expected=["SHIP"],kind="direct")],
                                    dict(modes=["hybrid"],chain=True,config=dict(evidence=NEURAL)))
        self.assertEqual(report["execution"]["failed"],2)
        for method in report["methods"]:
            row, = method["rows"]
            self.assertIn("embedding request timed out",row["issues"][0])
            self.assertNotIn("private-server-name",str(row))

    def test_an_unconditional_draft_cannot_be_returned_from_either_path(self):
        clause = "The callout is free only when the signed service addendum is on file."
        docs = [dict(id="CALL",title="Callout cost",text=clause)]
        question = "When is a callout free?"
        draft = "The callout is free."
        content = json.dumps(dict(claims=[dict(text=draft,citations=[1])]))
        with patch("calder.providers.chat",return_value=dict(content=content)):
            chain = investigate("atlas",question,dict(SNAPSHOT,docs=docs),dict(model=True))
        self.assertEqual(chain["status"],"abstained")
        self.assertNotIn(draft,chain["answer"])
        self.assertEqual(chain["evidence"]["offered"],["CALL"])
        self.assertFalse(chain["evidence"]["cited"])
        team = Team(docs,inference=lambda *_:draft+" [1]")
        result = team.run(question,dict(order=["search"],model=True))
        self.assertTrue(any(e["key"]=="repair" for e in result["events"]))
        self.assertEqual(result["answer"],clause+" [1]")

    def test_opt_in_hyde_is_metered_and_never_supplies_an_answer(self):
        hypothetical = "The harbor freight departs on an invented day called Greenday."
        reply = dict(model="local-test", content=hypothetical, profile="lmstudio", tool_calls=[],
                     usage=dict(prompt_tokens=15, completion_tokens=10, total_tokens=25), cost_usd=0)
        with patch("calder.providers.chat", return_value=reply) as chat:
            both(QUESTION)
            chat.assert_not_called()
            team, chain = both(QUESTION, evidence=dict(advanced=True, hyde=True))
            self.assertEqual(chat.call_count, 2)
            self.assertEqual(chat.call_args.args[0], "lmstudio")
        for result, spans in ((team, team["events"]), (chain, chain["spans"])):
            self.assertNotIn("Greenday", result["answer"])
            self.assertEqual(result["evidence"]["trace"]["hypothetical"], hypothetical)
            self.assertEqual(usage.report(usage.measured(spans))["total"], 25)
            rows = [c for s in spans for c in s["calls"]]
            model = next(c for c in rows if c["name"]=="model.hyde")
            search = next(c for c in rows if c["name"] in ("documents.search","Retrieve source passages"))
            self.assertLessEqual(model["start_ms"]+model["ms"],search["start_ms"]+.0002)
        with patch.dict(os.environ, CALDER_MODEL=""), patch("calder.providers.chat") as chat:
            with self.assertRaises(ValueError):
                evidence.retrieve(QUESTION, DOCS, options=dict(advanced=True, hyde=True))
            chat.assert_not_called()

    def test_embedding_shape_normalization_and_response_order(self):
        items = [dict(index=1, embedding=[0, 4]), dict(index=0, embedding=[3, 4])]
        with patch("calder.neural._post", return_value=dict(data=items)) as post:
            self.assertEqual(evidence.embed(["a", "b"]), [[.6, .8], [0., 1.]])
            self.assertEqual(post.call_args.args[0].hostname, "127.0.0.1")
            self.assertEqual(post.call_args.args[1]["model"], "fixture")
        for rows in (items[:1], [items[0], items[0]], [items[0], dict(index=0, embedding=[1])],
                     [items[0], dict(index=0, embedding=[0, 0])]):
            with patch("calder.neural._post", return_value=dict(data=rows)), self.assertRaises(ValueError):
                evidence.embed(["a", "b"])

    def test_neural_recall_changes_retrieval_on_a_no_overlap_query(self):
        question = "Nautical logistics"
        with patch("calder.evidence.embed", return_value=[[1, 0], [0, 1], [1, 0], [0, 1]]) as encode:
            result = evidence.retrieve(question, DOCS, options=NEURAL)
            self.assertEqual(result["hits"][0]["id"], "SHIP")
            self.assertTrue(encode.call_args.args[0][0].startswith("search_query: "))
            self.assertTrue(encode.call_args.args[0][1].startswith("search_document: "))

    def test_remote_reranker_is_rejected_and_local_results_are_applied(self):
        options = dict(advanced=True, cross_encoder=True)
        with patch.dict(os.environ, CALDER_RERANK_MODEL="example", CALDER_RERANK_URL="https://host.invalid/v1/rerank"):
            with patch("calder.neural._post") as post, self.assertRaises(ValueError):
                evidence.retrieve(QUESTION, DOCS, options=options)
            post.assert_not_called()

        def response(url, body, task):
            self.assertEqual(url.hostname, "127.0.0.1")
            self.assertEqual(body["model"], "local-pair")
            return dict(results=[dict(index=i, relevance_score=float("clerks" in text))
                                 for i, text in enumerate(body["documents"])])

        with patch.dict(os.environ, CALDER_RERANK_MODEL="local-pair", CALDER_RERANK_URL="http://127.0.0.1:8989/v1/rerank"):
            with patch.object(neural, "_post", side_effect=response):
                answer = evidence.retrieve("Which harbor?", DOCS, options=options)
                self.assertEqual(answer["hits"][0]["id"], "TEAMS")
                self.assertEqual(answer["hits"][0]["rerank_score"], 1)


if __name__ == "__main__":
    unittest.main()
