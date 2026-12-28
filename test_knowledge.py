"""Synthetic graph fixtures plus optional calibration against installed products."""
import importlib
import json
from pathlib import Path
import unittest

from calder.knowledge import KnowledgeGraph


def document(key, title, text):
    return dict(id=key, title=title, text=text)


def library():
    return [
        document("A", "Design", "Lark Systems supplies Blue Cedar."),
        document("B", "Production", "Blue Cedar operates Grey Harbor."),
        document("C", "Telemetry", "Grey Harbor uses HZ-430."),
        document("D", "Forecast", "Cobalt Ridge reports clear weather."),
    ]


class KnowledgeTests(unittest.TestCase):
    def assert_proof(self, proof, docs):
        source = next(d for d in docs if d["id"]==proof["document"])[proof["field"]]
        self.assertTrue(proof["quote"])
        self.assertEqual(source[proof["start"]:proof["end"]], proof["quote"])

    def test_graph_has_unique_nodes_valid_edges_and_exact_citations(self):
        docs = library()
        graph = KnowledgeGraph(docs)
        net = graph.network()
        self.assertEqual(net, json.loads(json.dumps(net, allow_nan=False)))
        ids = {n["id"] for n in net["nodes"]}
        self.assertEqual(len(ids), len(net["nodes"]))
        self.assertEqual(graph.stats()["nodes"], len(ids))
        self.assertEqual(graph.stats()["edges"], len(net["edges"]))
        self.assertEqual(graph.stats()["predicates"], 3)
        self.assertEqual(graph.stats()["shared_links"], 2)
        for edge in net["edges"]:
            self.assertIn(edge["source"], ids)
            self.assertIn(edge["target"], ids)
            for proof in edge["provenance"]:
                self.assert_proof(proof,docs)
        relation = next(e for e in net["edges"] if e["label"]=="operates")
        self.assertEqual((relation["source"],relation["target"]),("entity:blue cedar","entity:grey harbor"))
        self.assertTrue(relation["directed"])

    def test_multihop_paths_exclude_unconnected_records_and_stop_on_budget(self):
        docs = library()
        graph = KnowledgeGraph(docs)
        self.assertEqual([h["id"] for h in graph.search("Lark Systems",hops=0)],["A"])
        self.assertEqual([h["id"] for h in graph.search("Lark Systems",hops=1)],["A","B"])
        hits = graph.search("Lark Systems",hops=2)
        self.assertEqual([h["id"] for h in hits], ["A","B","C"])
        self.assertEqual(hits[-1]["path"],["A","B","C"])
        self.assertEqual(hits[-1]["expanded_terms"],["Blue Cedar","Grey Harbor"])
        self.assertEqual(hits[-1]["matched_terms"],[])
        for step in hits[-1]["steps"]:
            self.assertEqual({p["document"] for p in step["provenance"]}, {step["source"],step["target"]})
            self.assertTrue(step["relations"])
            for p in step["provenance"]:
                self.assert_proof(p,docs)
        for p in hits[0]["evidence"]:
            self.assert_proof(p,docs)
        self.assertTrue(100>=hits[0]["score"]>hits[1]["score"]>hits[2]["score"]>0)

    def test_seed_scope_and_query_reranking(self):
        graph = KnowledgeGraph(library())
        self.assertEqual(graph.search("qzxvjw"),[])
        self.assertEqual([h["id"] for h in graph.search("HZ-430",["A"],hops=0)],["A"])
        self.assertEqual(graph.search("HZ-430",["A","A","C"],hops=0,limit=1)[0]["id"],"C")
        self.assertEqual(graph.search("Lark",["C"],hops=2)[0]["path"],["C","B","A"])
        self.assertEqual(graph.search("",["A"],hops=0)[0]["path"],["A"])

    def test_declared_domains_and_aliases_handle_unicode_and_punctuation(self):
        docs = [
            document("one","Location","Équipe Nord manages delta project."),
            document("two","Direction","D+42 requires Frost Logistics."),
        ]
        graph=KnowledgeGraph(docs,aliases={"Delta Project":["D+42"]}, domains={"program":["Delta Project"]})
        entity=next(n for n in graph.network()["nodes"] if n["id"]=="entity:delta project")
        self.assertEqual(entity["domain"],"program")
        self.assertEqual(entity["documents"],["one","two"])
        self.assertEqual({h["id"] for h in graph.search("d+42",hops=0)},{"one","two"})
        for edge in graph.network()["edges"]:
            for p in edge["provenance"]:
                self.assert_proof(p,docs)

    def test_acronyms_and_domain_names_can_bridge_documents(self):
        docs = [
            document("main","Directory","Vale Operations Group (VOG) owns www.vale.example."),
            document("sat","Satellite","VOG operates Red Bluff."),
            document("host","Host record","vale.example uses ZX-70."),
        ]
        graph=KnowledgeGraph(docs)
        results=graph.search("Red Bluff",["sat"],hops=2)
        host=next(hit for hit in results if hit["id"]=="host")
        self.assertEqual(host["path"],["sat","main","host"])
        self.assertIn("Vale Operations Group",host["expanded_terms"])
        self.assertIn("www.vale.example",host["expanded_terms"])

    def test_negation_questions_and_conditionals_do_not_assert_a_fact(self):
        graph=KnowledgeGraph([document("a","Unconfirmed",
            "Storm Watch does not own Coral Rail. Does Moon Ridge own Pearl Town? "
            "If Storm Watch uses Night Transit, wait. Rain Transit might supply Moon Ridge.")])
        self.assertFalse(any(edge["kind"]=="relation" for edge in graph.network()["edges"]))

    def test_unrelated_templates_have_no_private_customer_vocabulary(self):
        blank=KnowledgeGraph([])
        self.assertEqual(blank.network(), {"nodes":[],"edges":[]})
        self.assertEqual(blank.search("Unknown"),[])
        graph=KnowledgeGraph([document("doc:α","Personal notes","τριαντάφυλλο, plum blossom.")])
        self.assertEqual(graph.search("τριαντάφυλλο")[0]["id"],"doc:α")
        self.assertEqual(graph.search("Calder Coffee"),[])

    def test_snapshot_is_deterministic_and_export_is_detached(self):
        docs=library()
        graph=KnowledgeGraph(docs)
        docs[0]["id"]="changed"
        graph.network()["edges"][0]["provenance"][0]["quote"]="changed"
        graph.search("Lark")[0]["text"]="changed"
        self.assertEqual(graph.network(),KnowledgeGraph(library()).network())
        self.assertEqual(graph.search("Lark"),KnowledgeGraph(library()).search("Lark"))

    def test_invalid_parameters(self):
        doc=library()[0]
        for docs in ([doc,doc], [{"id":"x"}], [document("","x","x")], [document("z","",42)]):
            with self.assertRaises(ValueError):
                KnowledgeGraph(docs)
        with self.assertRaisesRegex(ValueError,"Conflicting"):
            KnowledgeGraph([doc],aliases={"one":["Shared"],"two":["shared"]})
        graph=KnowledgeGraph(library())
        for kwargs in ({"hops":-1},{"hops":7},{"limit":True},{"limit":0},{"seeds":["missing"]},{"seeds":"A"}):
            with self.assertRaises(ValueError):
                graph.search("Lark",**kwargs)

    def test_display_budget_for_wide_collections(self):
        docs=[document(str(i),"Data "+str(i)," ".join("ZX-"+str(10*i+j) for j in range(10))) for i in range(500)]
        graph=KnowledgeGraph(docs)
        self.assertEqual(graph.stats()["documents"],500)
        self.assertLessEqual(graph.stats()["nodes"],1000)
        self.assertLessEqual(graph.stats()["edges"],4000)
        self.assertEqual(graph.search("ZX-4989",hops=0)[0]["id"],"498")
        with self.assertRaises(ValueError):
            KnowledgeGraph(docs+[document("overflow","Over limit","")])

    def test_installed_business_corpora(self):
        prompts = {
            "fieldsense": ("Which valve kit fits revision B?","SB-41B"),
            "invoiceiq": ("Which supplier receipts count?","REC"),
            "bidforge": ("Can we guarantee four-hour service at all hotels?","MAP"),
            "revenueguard": ("Does the waiver remove an installation fee?","W12"),
            "supplypilot": ("Which freight route meets the deadline?","RATE-7"),
        }
        for slug,(prompt,expected) in prompts.items():
            if not (Path(__file__).parent/slug/"product.py").is_file():
                continue
            with self.subTest(product=slug):
                docs=importlib.import_module(slug+".product").DOCS
                graph=KnowledgeGraph(docs)
                self.assertEqual(graph.search(prompt,limit=1)[0]["id"],expected)
                self.assertGreater(graph.stats()["relationships"],0)
                for edge in graph.network()["edges"]:
                    for proof in edge["provenance"]:
                        self.assert_proof(proof,docs)


if __name__=="__main__":
    unittest.main()
