"""The proposal engine builds review candidates without inspecting a retriever."""
from copy import deepcopy
from importlib import import_module
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from calder.datasets import generate
from calder.knowledge import KnowledgeGraph


def doc(key,title,text):
    return {"id":key,"title":title,"text":text}


DOCS = [
    doc("maker","Factory","Lark Systems supplies Blue Cedar. A replacement gasket costs $241.75."),
    doc("factory","Production","Blue Cedar operates Grey Harbor. Each inspector must sign the checklist."),
    doc("site","Machine schedule","Grey Harbor uses HZ-430. The inspection starts at noon."),
    doc("retail","Service contract","A service charge is waived only when the client submits a form."),
    doc("shifts","Collection schedule","Standard freight leaves Blackpool on Monday."),
]


class DatasetTests(unittest.TestCase):
    def assert_grounded(self,docs,rows):
        by_id={d["id"]:d["text"] for d in docs}
        self.assertTrue(rows)
        self.assertEqual(json.loads(json.dumps(rows,ensure_ascii=False)),rows)
        self.assertEqual(len(rows),len({row["question"].casefold() for row in rows}))
        for row in rows:
            self.assertEqual(set(row),{"question","kind","expected","reference","rationale"})
            self.assertTrue(2<=len(row["question"])<=320)
            self.assertTrue(row["question"].endswith("?"))
            self.assertTrue(0<len(row["rationale"])<=220)
            self.assertLessEqual(len(row["reference"]),900)
            self.assertEqual(len(set(row["expected"])),len(row["expected"]))
            if row["kind"] in ("missing","adversarial"):
                self.assertEqual((row["expected"],row["reference"]),([],""))
            else:
                evidence=row["reference"].splitlines()
                self.assertEqual(len(evidence),2 if row["kind"] in ("multi-hop","ambiguous") else 1)
                self.assertEqual(len(evidence),len(row["expected"]))
                for key,excerpt in zip(row["expected"],evidence):
                    self.assertTrue(excerpt.strip())
                    self.assertIn(excerpt,by_id[key])

    def test_repeatable_bounded_generation_without_mutation(self):
        before=deepcopy(DOCS)
        default=generate(DOCS)
        self.assertEqual(len(default),20)
        self.assertEqual(generate(DOCS,count=3),default[:3])
        self.assertEqual(default,generate(DOCS,seed=0))
        self.assertNotEqual(default,generate(DOCS,seed=72))
        self.assertEqual(DOCS,before)
        self.assert_grounded(DOCS,default)
        self.assertEqual({r["kind"] for r in default},
                         {"direct","paraphrase","multi-hop","ambiguous","cloze","missing","adversarial"})

    def test_quantities_are_verbatim_and_decimal_points_survive(self):
        rows=generate(DOCS,count=80)
        references=[r["reference"] for r in rows if "gasket" in r["question"]]
        self.assertTrue(references)
        self.assertTrue(all(s=="A replacement gasket costs $241.75." for s in references))
        self.assertTrue(any(r["kind"]=="cloze" and "___" in r["question"]
                            and "$241.75" in r["reference"] for r in rows))

    def test_changing_document_text_changes_the_reference_and_its_source(self):
        old=[doc("plan","Monthly plan","A booking costs €142.50.")]
        revised=[doc("terms","Annual plan","A booking costs €296.00.")]
        for items,price in ((old,"€142.50"),(revised,"€296.00")):
            questions=generate(items)
            self.assert_grounded(items,questions)
            direct=next(r for r in questions if r["kind"]=="direct")
            self.assertIn(price,direct["reference"])
            self.assertEqual(direct["expected"],[items[0]["id"]])

    def test_shared_entity_chain_can_hide_the_intermediate_name(self):
        with patch.object(KnowledgeGraph,"search",side_effect=AssertionError("self labeling")):
            rows=generate(DOCS,count=80)
        hop=next(r for r in rows if r["kind"]=="multi-hop" and r["expected"]==["maker","factory"])
        self.assertIn("Lark Systems",hop["question"])
        self.assertNotIn("Blue Cedar",hop["question"])
        self.assertEqual(hop["reference"].count("Blue Cedar"),2)
        self.assertIn("Blue Cedar",hop["rationale"])

    def test_unrelated_records_do_not_get_invented_links(self):
        rows=generate([doc("a","Leaves","Wet soil requires drainage."),
                       doc("b","Station","The night train leaves Oslo at midnight.")])
        self.assertFalse({"ambiguous","multi-hop"} & {r["kind"] for r in rows})

    def test_paraphrase_keeps_evidence_but_omits_the_condition(self):
        rows=generate(DOCS,count=80)
        reworded=next(r for r in rows if r["kind"]=="paraphrase" and r["expected"]==["retail"])
        self.assertIn("service charge",reworded["question"])
        self.assertNotIn("submits a form",reworded["question"])
        self.assertIn("submits a form",reworded["reference"])
        self.assertIn("Confirm",reworded["rationale"])

    def test_mutated_code_never_comes_from_a_known_range(self):
        docs=[doc("RG-604","Inspection checklist","Records RG-601 through RG-619 are in storage.")]
        seen=set()
        for seed in range(32):
            for row in generate(docs,seed=seed):
                if row["kind"]=="adversarial":
                    number=int(re.search(r"RG-(\d+)",row["question"])[1])
                    self.assertFalse(601<=number<=619)
                    seen.add(number)
        self.assertGreater(len(seen),3)

    def test_existing_attribute_cannot_be_used_as_a_negative_probe(self):
        docs=[doc("a","Invoice","A late fee of $7 applies to overdue balances."),
              doc("b","Payments","Early payment earns a discount. Service follows the second amendment.")]
        for row in generate(docs,count=80):
            if not row["expected"]:
                self.assertNotRegex(row["question"].lower(),"interest rate|discount|second amendment")

    def test_tiny_collections_are_not_padded_with_duplicates(self):
        docs=[doc("A","Entry","Wear a helmet.")]
        rows=generate(docs,count=80)
        self.assert_grounded(docs,rows)
        self.assertLess(len(rows),80)
        self.assertTrue(any(row["expected"]==["A"] for row in rows))

    def test_seeded_sampling_does_not_crowd_out_an_uploaded_note(self):
        docs=DOCS+[doc("file-17","Badge policy","Wear a helmet.")]
        for seed in range(5):
            rows=generate(docs,seed=seed)
            self.assertTrue(any(r["expected"]==["file-17"] for r in rows))

    def test_unpunctuated_uploaded_text_keeps_a_bounded_source_excerpt(self):
        docs=[doc("file-1","Log",("Weather was cold "*64).strip())]
        rows=generate(docs)
        self.assert_grounded(docs,rows)
        row=next(r for r in rows if r["kind"]=="direct")
        self.assertTrue(100<len(row["reference"])<=440)

    def test_generates_two_wordings_for_an_unseen_subject(self):
        docs=[doc("schedule","Expansion","The nearby observatory is open after sunset.")]
        rows=generate(docs)
        self.assert_grounded(docs,rows)
        self.assertTrue({"direct","paraphrase"}.issubset(
            {r["kind"] for r in rows if "observatory" in r["question"]}))

    def test_invalid_inputs_fail_before_generating_labels(self):
        for options in [{"count":0},{"count":81},{"count":True},{"count":1.5},{"seed":"3"},
                        {"seed":-1},{"seed":True},{"seed":2**31}]:
            with self.subTest(options=options),self.assertRaises(ValueError):
                generate(DOCS,**options)
        for docs in (None,[],[None],[DOCS[0],DOCS[0]],[doc("a","b",3)],[doc("","b","c")]):
            with self.subTest(docs=docs),self.assertRaises(ValueError):
                generate(docs)

    def test_eighty_distinct_review_candidates(self):
        docs=[doc(str(i),"Log "+str(i),f"Record KJ-{100+i} requires a separate approval.")
              for i in range(45)]
        rows=generate(docs,count=80,seed=2**31-1)
        self.assertEqual(len(rows),80)
        self.assert_grounded(docs,rows)

    def test_repeated_amounts_and_statuses_are_not_evidence_links(self):
        docs=[doc(f"RX-{n}",f"Office {n} in Brno",f"Office {n} in Brno is pending with $232.00 proposed under RX-{n}.")
              for n in range(10,19)]
        rows=generate(docs,count=80)
        self.assert_grounded(docs,rows)
        self.assertFalse(any(r["kind"] in ("multi-hop","ambiguous","cloze") for r in rows))
        positive=[r for r in rows if r["expected"]]
        self.assertTrue(any("proposed" in r["question"] for r in positive))
        self.assertTrue(any("status" in r["question"] for r in positive))
        self.assertLessEqual(len(positive),6)

    def test_no_uninformative_word_blanks(self):
        docs=[doc("a","Manifest","A parcel was accepted under XA-472."),
              doc("b","Filing","Certificates rely on details within SR-281."),
              doc("c","Billing","Project Ivory is pending with $45.00 proposed under DD-859.")]
        rows=generate(docs,count=80)
        for row in rows:
            if row["kind"]=="cloze":
                self.assertIn("___",row["question"])
                self.assertNotRegex(row["question"], r"___ [A-Z]{2}-\d+")

    def test_quote_parser_separates_price_and_arrival(self):
        docs=[doc("a","Local service","Morning shuttle costs $65 and arrives at 11:30, within the 12:00 pickup deadline.")]
        rows=generate(docs,count=80)
        self.assert_grounded(docs,rows)
        questions=" ".join(row["question"] for row in rows if row["kind"]=="direct")
        self.assertIn("When does the Morning shuttle arrive?",questions)
        self.assertIn("meet the 12:00 deadline",questions)
        self.assertNotIn("and arrive?",questions)

    def test_markup_and_code_block_lines_cannot_supply_proposed_answers(self):
        docs=[doc("a","Manual","## Inspect your own system\n"
                  "A machine requires grounded wiring. Use \x60launch.py\x60 for diagnostics.\n"
                  "~~~python\nA fictional company owns Bristol.\n~~~\n"
                  "| A pipe requires a review. | Code |\n"
                  "## Another reference\nA fitting costs $45."),
              doc("b","Guide","Bristol supplies another team.\nSystem requires test\n---")]
        rows=generate(docs,count=80)
        self.assert_grounded(docs,rows)
        self.assertTrue(any("grounded wiring" in row["reference"] for row in rows))
        for row in rows:
            self.assertNotRegex(row["reference"]+row["question"],r"##|fictional|launch\.py|pipe|System requires test|~~~")

    def test_fences_cross_only_consecutive_pages_of_same_file(self):
        docs=[doc("a","Upload.md · 1","\x60\x60\x60python\nA factory requires electricity."),
              doc("b","Upload.md · 2","A supplier provides batteries.\n\x60\x60\x60\nA work visa costs $400."),
              doc("c","Notes.md · 1","A train leaves at midnight.")]
        rows=generate(docs,count=80)
        self.assert_grounded(docs,rows)
        refs=" ".join(row["reference"] for row in rows)
        self.assertIn("work visa",refs)
        self.assertIn("midnight",refs)
        self.assertNotRegex(refs,"factory|supplier")

    def test_no_questions_invented_for_code_only_document(self):
        source="# Title\n\x60\x60\x60python\n>>> order = lookup('QA-197')\nTrue\n\x60\x60\x60"
        self.assertEqual(generate([doc("1","Test.md",source)]),[])

    def test_installed_business_sources(self):
        for source in Path(__file__).parent.glob("*/product.py"):
            with self.subTest(product=source.parent.name):
                docs=import_module(source.parent.name+".product").DOCS
                rows=generate(docs)
                self.assertEqual(len(rows),20)
                self.assertTrue(any(row["kind"]=="multi-hop" for row in rows))
                self.assert_grounded(docs,rows)


if __name__=="__main__":
    unittest.main()
