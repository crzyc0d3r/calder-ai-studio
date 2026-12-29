"""Replay the published test pack through the real importer, analyst and controller offline."""
from base64 import b64encode
import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from revenueguard.analyst import Analyst
from revenueguard.benchmark import outcomes
from revenueguard.investigation import investigate
from revenueguard.test_analyst import Response


PACK = Path(__file__).with_name("test_cases")


class InvestigationPackTests(unittest.TestCase):
    def test_all_ten_batches_match_their_separate_answer_keys(self):
        terms = json.loads((PACK / "terms.json").read_text(encoding="utf-8"))
        archive = self.enterContext(ZipFile(PACK / "RevenueGuard-100.zip"))
        self.assertIsNone(archive.testzip())
        self.assertIn("Start here.html", archive.namelist())
        evidence = [name for name in archive.namelist() if name.startswith("Evidence/")]
        batches = sorted({name.split("/")[1] for name in evidence})
        self.assertEqual(len(batches), 10)
        self.assertEqual(set(terms), set(batches[3:]))
        self.assertEqual(len({sha256(archive.read(n)).digest() for n in evidence}), 100)
        self.enterContext(patch.dict(os.environ, CALDER_MODEL="test-reader"))
        transport = self.enterContext(patch("calder.providers.HTTPConnection")).return_value
        seen = set()
        total = 0
        for batch in batches:
            with self.subTest(batch=batch):
                files = [dict(name=Path(n).name, content=b64encode(archive.read(n)).decode("ascii"))
                         for n in sorted(evidence) if n.startswith(f"Evidence/{batch}/")]
                self.assertEqual(len(files), 10)
                # Only the text extraction and reviewer replies are simulated.
                # The analyst must verify every quotation against the uploaded documents.
                agent = None
                if batch in terms:
                    agent = Analyst("test-pack", "lmstudio")
                    transport.getresponse.side_effect = [
                        Response(facts=terms[batch]), Response(challenges=[])]
                result = investigate(files, agent)
                self.assertFalse(result["warnings"])
                if agent:
                    self.assertEqual(agent.usage["calls"], 2)
                key = archive.read(f"Answer keys/{batch}/gold.csv").decode("utf-8-sig")
                labels = outcomes(dict(order=r["order"], status=r["status"], amount=int(r["amount_cents"]))
                                  for r in csv.DictReader(StringIO(key)))
                self.assertEqual(len(labels), 10)
                self.assertTrue(seen.isdisjoint(labels))
                seen.update(labels)
                self.assertEqual(outcomes(result["rows"]), labels)
                total += result["total"]
        self.assertEqual(len(seen), 100)
        self.assertEqual(total, 3_919_979)
