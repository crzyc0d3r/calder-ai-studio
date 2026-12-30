"""Cross-check the offline judge independently of Calder's draft reviewer."""
import copy
import json
import unittest

from calder.judging import judge
from calder.runtime import Team


DEADLINE = {"id":"R", "title":"Returns", "text":"Orders can be returned within 30 days."}
DEPOT = {"id":"D", "title":"Delivery depot", "text":"Harbor Depot sends eight units to Oak Hill."}
RULE = {"question":"When can orders be returned?", "expected":["R"], "reference":DEADLINE["text"],
        "kind":"direct"}


def answer(text, sources=None, **extra):
    return dict(status="answered", answer=text, sources=sources or [DEADLINE], **extra)


class JudgingTests(unittest.TestCase):
    def test_price_in_question_cannot_displace_the_named_customer(self):
        first = dict(id="Q-381", title="Cobalt installation order",
                     text="Cobalt installation Q-381 costs $460 only after inspection.")
        second = dict(id="Q-102", title="Birch installation order",
                      text="Birch installation Q-102 costs $515 only after approval.")
        case = dict(question="I was told Cobalt installation costs $515. What fee and condition are on file?",
                    expected=[first["id"]], reference=first["text"])
        right, wrong = first["text"]+" [1]", second["text"]+" [2]"
        self.assertTrue(judge(case,answer(right,[first,second]))["completed"])
        for reply in (wrong, right+"\n"+wrong):
            with self.subTest(reply=reply):
                result = judge(case, answer(reply,[first,second]))
                self.assertEqual(result["faithfulness"],1)
                self.assertFalse(result["claims"][-1]["relevant"])
                self.assertTrue(result["claims"][-1]["reference_conflict"])
                self.assertFalse(result["completed"])
        comparison = dict(case, question="What are the fee and condition for both Cobalt and Birch installations?",
                          expected=[first["id"],second["id"]],reference=first["text"]+" "+second["text"])
        result = judge(comparison,answer(right+"\n"+wrong,[first,second]))
        self.assertTrue(result["completed"],result["issues"])

    def test_separate_sources_can_establish_a_price_and_its_condition(self):
        price = dict(id="W-88", title="Cobalt work", text="Cobalt installation costs $525.")
        policy = dict(id="T", title="Terms", text="Payment is due only after a signed completion report.")
        case = dict(question="I was told Cobalt installation costs $900. What fee and condition are on file?",
                    expected=["W-88","T"], reference=price["text"]+" "+policy["text"])
        reply = price["text"]+" [1]\n"+policy["text"]+" [2]"
        result = judge(case, answer(reply,[price,policy]))
        self.assertEqual(result["relevance"],1)
        self.assertTrue(result["completed"],result["issues"])
        self.assertFalse(judge(case, answer(price["text"]+" [1]",[price,policy]))["completed"])

    def test_shared_customer_name_does_not_excuse_unrelated_extra_claim(self):
        doc = dict(id="A",text="Cobalt shipments depart on Monday. Finance approves Cobalt refunds.")
        case = dict(question="When do Cobalt shipments depart?", expected=["A"],
                    reference="Cobalt shipments depart on Monday.")
        result = judge(case,answer(doc["text"]+" [1]",[doc]))
        self.assertEqual(result["faithfulness"],1)
        self.assertEqual(result["relevance"],.5)
        self.assertFalse(result["completed"])
        self.assertIn("Claim 2 does not address",str(result["issues"]))

    def test_relevance_recognizes_paraphrased_questions_without_a_reference(self):
        doc = dict(id="D", text="The shipment is late.")
        case = dict(question="Is freight delayed?", expected=["D"])
        result = judge(case, answer(doc["text"]+" [1]", [doc]))
        self.assertEqual(result["relevance"], 1)
        self.assertTrue(result["completed"], result["issues"])

    def test_bad_label_cannot_certify_a_nonanswer(self):
        source = dict(id="A", text="A payment was received on Wednesday.")
        case = dict(question="When is payment due?", expected=["A"], reference=source["text"])
        graded = judge(case,answer(source["text"]+" [1]",[source]))
        self.assertEqual(graded["faithfulness"],1)
        self.assertFalse(graded["completed"])
        self.assertIn("payment due",str(graded["issues"]))

    def test_shared_term_needs_the_exact_value_supported_by_both_sources(self):
        a = {"id":"A","text":"Orders WO-183 through WO-197 cover this contract."}
        b = {"id":"B","text":"The last delivery at the east site is WO-197."}
        case = dict(question='Which term links “Orders WO-183 through ___ cover this contract” '
                             'and “The last delivery at the east site is ___”?', expected=["A","B"],
                    reference=a["text"]+"\n"+b["text"])
        self.assertTrue(judge(case, answer("WO-197 [1] [2]", [a,b]))["completed"])
        for reply in ("WO-197 [1]", "WO-183 [1] [2]", "WO-1970 [1] [2]",
                      "Orders cover this contract. [1]\nThe last delivery at the east site is WO-197. [2]"):
            self.assertFalse(judge(case, answer(reply,[a,b]))["completed"], reply)
        different = dict(case, reference=case["reference"].replace("site is WO-197","site is WO-183"))
        self.assertFalse(judge(different, answer("WO-197 [1] [2]",[a,b]))["completed"])

    def test_single_blank_accepts_a_cited_value_but_not_the_rest_of_the_quote(self):
        case = dict(RULE,question='Which value completes “Orders can be returned within ___ days”?')
        self.assertTrue(judge(case,answer("30 [1]"))["completed"])
        self.assertFalse(judge(case,answer("Orders can be returned within days. [1]"))["completed"])

    def test_scores_a_real_run_without_mutation_or_unserializable_output(self):
        state = Team([DEADLINE]).run(RULE["question"])
        inputs = copy.deepcopy((RULE, state))
        result = judge(RULE, state)
        self.assertEqual(inputs, (RULE, state))
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertEqual(set(result), {"faithfulness","relevance","completeness","hallucination",
                                      "planning","tools","retries","completed","issues","claims"})
        for key in ("faithfulness","relevance","completeness","planning","tools"):
            self.assertEqual(result[key], 1)
        self.assertEqual(result["hallucination"], 0)
        self.assertTrue(result["completed"])
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["claims"][0]["documents"], ["R"])

    def test_current_record_separate_sentences_and_adjacent_citations(self):
        record = {"id":"case:live", "text":"The queue is empty. Five jobs were completed."}
        result = judge(RULE, answer(record["text"] + " [1]\n" + DEADLINE["text"] + " [2]",
                                    [record, DEADLINE]))
        self.assertEqual([c["refs"] for c in result["claims"]], [[1],[1],[2]])
        self.assertEqual(result["faithfulness"],1)
        self.assertAlmostEqual(result["relevance"],1/3,places=4)
        self.assertFalse(result["completed"])
        self.assertIsNone(result["tools"])
        self.assertIsNone(result["planning"])
        result = judge(RULE,answer("Five jobs were completed [1]. Orders can be returned within 30 days. [2]",
                                   [record, DEADLINE]))
        self.assertEqual([c["refs"] for c in result["claims"]], [[1],[2]])

    def test_missing_refs_do_not_create_fictitious_contradictions(self):
        for claim in ("Orders can be returned within 30 days.", "Orders can be returned [0].",
                      "Orders can be returned [123]."):
            with self.subTest(claim=claim):
                result = judge(RULE,answer(claim))
                self.assertFalse(result["completed"])
                self.assertEqual(result["faithfulness"],0)
                self.assertIsNone(result["hallucination"])
                self.assertEqual(result["completeness"],0)

    def test_wrong_numbers_with_same_words_and_quantities_elsewhere(self):
        case = dict(RULE, question="How many units leave Harbor Depot?", expected=["D"], reference="")
        for text in ("Harbor Depot sends eight units. Central Depot sends four units.",
                     "Harbor Depot sends eight units and Central Depot sends four units."):
            for number in ("4","four","42"):
                with self.subTest(text=text,number=number):
                    state=answer("Harbor Depot sends "+number+" units. [1]", [dict(DEPOT,text=text)])
                    self.assertEqual(judge(case,state)["hallucination"],1)

    def test_subject_swap_and_missing_condition(self):
        swapped = answer("Oak Hill sends eight units to Harbor Depot. [1]", [DEPOT])
        case = dict(RULE, question="How many units are sent?", expected=["D"], reference=DEPOT["text"])
        self.assertFalse(judge(case,swapped)["completed"])
        self.assertEqual(judge(case,swapped)["hallucination"],1)
        conditional = dict(DEADLINE,text="Orders can be returned only if sealed.")
        result = judge(RULE,answer("Orders can be returned. [1]",[conditional]))
        self.assertEqual(result["faithfulness"],0)
        self.assertIn("condition",str(result["issues"]))

    def test_record_lookup_keeps_the_named_entry_and_identifier_together(self):
        entry = "Hotel 04 in Sausalito is unbilled with $1,200.00 proposed under WO-804."
        case = dict(question="Which entry does WO-804 refer to?", expected=["D"], reference=entry)
        source = dict(DEPOT, text=entry)
        for lookup,valid in (("WO-804 refers to Hotel 04 in Sausalito.", True),
                             ("WO-803 refers to Hotel 04 in Sausalito.", False),
                             ("WO-804 refers to Hotel 07 in Sausalito.", False),
                             ("WO-804 refers to Hotel 04 in Oakland.", False),
                             ("WO-804 does not refer to Hotel 04 in Sausalito.", False)):
            with self.subTest(lookup=lookup):
                result = judge(case, answer(f"{lookup} [1]\n{entry} [1]", [source]))
                self.assertEqual(result["completed"], valid, result["issues"])
                self.assertEqual(result["claims"][0]["supported"], valid)

    def test_ids_do_not_excuse_swapped_participants_or_different_records(self):
        entry = "Alder pays Linden under PO-51."
        case = dict(question="Who pays Linden?", expected=["D"], reference=entry)
        wrong = answer("Linden pays Alder under PO-51. [1]", [dict(DEPOT,text=entry)])
        self.assertEqual(judge(case, wrong)["hallucination"], 1)
        records = "Warehouse North is assigned to PO-51. Warehouse South is assigned to PO-52."
        wrong = answer("PO-51 identifies Warehouse South. [1]", [dict(DEPOT,text=records)])
        self.assertFalse(judge(case, wrong)["claims"][0]["supported"])
        compound = "Warehouse North is unassigned, while Warehouse South is assigned to PO-51."
        wrong = answer("PO-51 identifies Warehouse North. [1]", [dict(DEPOT,text=compound)])
        self.assertFalse(judge(case, wrong)["claims"][0]["supported"])

    def test_inflections_do_not_double_count_reference_terms(self):
        policy = "A reviewer approves a billing correction only once and records the reference in the customer subledger."
        receipts = "Record receipts against the correction reference."
        case = dict(question="What does a reviewer approve, and what should we record against the correction reference?",
                    expected=["A","B"], reference=policy+"\n"+receipts)
        sources = [dict(id="A",text=policy),dict(id="B",text=receipts)]
        summary = "A reviewer approves a billing correction only once. [1]\n"+receipts+" [2]"
        partial = judge(case, answer(summary,sources))
        self.assertTrue(partial["completed"], partial["issues"])
        self.assertLess(partial["completeness"],1)
        full = judge(case, answer(summary+"\nThe reference is recorded in the customer subledger. [1]",sources))
        self.assertEqual(full["completeness"],1)
        self.assertTrue(full["completed"], full["issues"])
        for extra in ("The reference is recorded in the supplier ledger.",
                      "The reference is never recorded in the customer subledger.",
                      "The reference is recorded in the customer subledger after 15 days."):
            with self.subTest(extra=extra):
                self.assertFalse(judge(case, answer(summary+"\n"+extra+" [1]",sources))["completed"])

    def test_swapped_subject_day_and_order_cannot_hide_behind_high_overlap(self):
        fact="Alice sends eight units under PO-17 each Friday before noon."
        doc=dict(DEPOT,text=fact)
        case=dict(RULE, question="Who sends eight units?", expected=["D"], reference=fact)
        for old, new in (("Alice","Bob"), ("Friday","Thursday"), ("PO-17","PO-19")):
            with self.subTest(replacement=new):
                item=judge(case,answer(fact.replace(old,new)+" [1]",[doc]))
                self.assertEqual(item["faithfulness"],0)
                self.assertEqual(item["hallucination"],1)
                self.assertFalse(item["completed"])

    def test_negation_mismatch_and_conflicting_cited_versions(self):
        opposite = dict(DEADLINE,id="V2",text="Orders cannot be returned within 30 days.")
        for state in (answer(opposite["text"]+" [1]"),
                      answer(DEADLINE["text"]+" [1][2]", [DEADLINE,opposite])):
            with self.subTest(answer=state["answer"]):
                result=judge(RULE,state)
                self.assertEqual(result["hallucination"],1)
                self.assertEqual(result["faithfulness"],0)
                self.assertIn("negation",str(result["issues"]))
        current = dict(RULE, reference=opposite["text"])
        faithful_but_wrong = judge(current,answer(DEADLINE["text"]+" [1]"))
        self.assertTrue(faithful_but_wrong["claims"][0]["reference_conflict"])
        self.assertEqual(faithful_but_wrong["faithfulness"],1)
        self.assertFalse(faithful_but_wrong["completed"])

    def test_supported_irrelevant_text_and_absent_answer(self):
        unrelated = {"id":"R","text":"The store opens daily."}
        result = judge(RULE,answer(unrelated["text"]+" [1]",[unrelated]))
        self.assertEqual(result["faithfulness"],1)
        self.assertEqual(result["relevance"],0)
        self.assertFalse(result["completed"])
        empty=judge(RULE,answer(""))
        self.assertIsNone(empty["faithfulness"])
        self.assertIsNone(empty["relevance"])
        self.assertFalse(empty["completed"])

    def test_multi_hop_source_coverage_requires_each_source_to_support_a_claim(self):
        case=dict(RULE,kind="multi-hop",expected=["R","D"],
                  reference=DEADLINE["text"]+"\n"+DEPOT["text"])
        state=answer(DEADLINE["text"]+" [1][2]",[DEADLINE,DEPOT],hits=[DEADLINE,DEPOT])
        result=judge(case,state)
        self.assertLessEqual(result["completeness"],.5)
        self.assertIn("Generation",str(result["issues"]))
        self.assertFalse(result["completed"])
        state["hits"]=[DEADLINE]
        self.assertIn("Retrieval",str(judge(case,state)["issues"]))
        state=answer(DEADLINE["text"]+" [1]\n"+DEPOT["text"]+" [2]",[DEADLINE,DEPOT])
        full=judge(case,state)
        self.assertEqual(full["completeness"],1)
        self.assertTrue(full["completed"])

    def test_limited_reference_without_other_labels_is_scored_conservatively(self):
        reference=DEADLINE["text"]+" A supervisor must countersign the original receipt."
        row=judge(dict(RULE, reference=reference),answer(DEADLINE["text"]+" [1]"))
        self.assertGreater(row["completeness"],0)
        self.assertLess(row["completeness"],.8)
        self.assertFalse(row["completed"])
        self.assertEqual(judge(dict(RULE,reference=""),answer(DEADLINE["text"]+" [1]"))["completeness"],1)

    def test_negative_labels_and_failed_abstentions(self):
        negative=dict(RULE,question="zebraplex",expected=[],reference="",kind="missing")
        abstention=Team([DEADLINE]).run(negative["question"])
        result=judge(negative,abstention)
        self.assertEqual(result["retries"],1)
        self.assertTrue(result["completed"])
        for key in ("completeness","relevance","faithfulness","hallucination"):
            self.assertIsNone(result[key])
        wrong=judge(negative,answer(DEADLINE["text"]+" [1]"))
        self.assertFalse(wrong["completed"])
        self.assertIn("abstention",str(wrong["issues"]))
        missed=judge(RULE,abstention)
        self.assertFalse(missed["completed"])
        self.assertEqual(missed["completeness"],0)

    def test_required_tool_coverage_and_broken_trace(self):
        state=Team([DEADLINE]).run(RULE["question"],{"order":["search"]})
        needs_graph=judge(dict(RULE,required_tools=["search","graph"]),state)
        self.assertEqual(needs_graph["tools"],.5)
        self.assertFalse(needs_graph["completed"])
        self.assertIn("graph",str(needs_graph["issues"]))
        state["events"][0]["next"]="graph"
        broken=judge(RULE,state)
        self.assertLess(broken["planning"],1)
        self.assertFalse(broken["completed"])
        self.assertIn("transition",str(broken["issues"]))

    def test_actual_repair_and_excessive_attempts(self):
        def draft(task, payload):
            return "Orders can be returned within 987 days. [1]"
        team=Team([DEADLINE],inference=draft)
        state=team.run(RULE["question"],{"order":["search"],"model":True})
        result=judge(RULE,state)
        self.assertTrue(result["completed"])
        self.assertEqual(result["retries"],1)
        self.assertEqual(result["hallucination"],0)
        state["events"][2:2]=[{"key":"retry"},{"key":"retry"}]
        excessive=judge(RULE,state)
        self.assertEqual(excessive["retries"],3)
        self.assertLess(excessive["planning"],1)
        self.assertFalse(excessive["completed"])

    def test_planned_graph_allows_hybrid_seeds_and_memory_can_override_auto(self):
        team=Team([DEADLINE])
        state=team.run(RULE["question"],{"mode":"graph"})
        self.assertEqual(judge(RULE,state)["planning"],1)
        search=next(step for step in state["events"] if step["key"]=="search")
        search["output"]["method"]="dense"
        self.assertLess(judge(RULE,state)["planning"],1)
        notes=[{"kind":"procedural","text":"Orders use search=lexical"}]
        state=team.run(RULE["question"],memories=notes)
        self.assertEqual(state["method"],"lexical")
        self.assertEqual(judge(RULE,state)["planning"],1)

    def test_unfinished_run_has_no_answer_score(self):
        status=Team([DEADLINE]).start(RULE["question"])
        result=judge(RULE,status)
        self.assertFalse(result["completed"])
        self.assertIsNone(result["planning"])
        self.assertIsNone(result["faithfulness"])


if __name__ == "__main__":
    unittest.main()
