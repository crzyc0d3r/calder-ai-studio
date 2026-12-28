import unittest
from calder.pairwise import rerank


class JointTests(unittest.TestCase):
    def test_learn_joint_match(self):
        docs = [dict(title=s,text=s) for s in ("train","truck","ship")]

        def fixture(texts):
            def encode(s):
                a,b=s.split("\nPassage: ")
                return [1.0, float(b in a)]
            return [encode(s) for s in texts]
        values = rerank("truck",docs,fixture)
        self.assertGreater(values[1],values[0])
        self.assertAlmostEqual(values[0],values[2])
        self.assertEqual(rerank("train",[],fixture),[])
