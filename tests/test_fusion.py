import unittest
from inv.nodes.fusion import run


class Fusion(unittest.TestCase):
    def test_variant(self):
        d = dict(
            tracks=[dict(label="jar")],
            codes=[[]],
            matches=[
                [
                    dict(code="1", score=0.61, meta=["Mikes", "tomato", None]),
                    dict(code="2", score=0.60, meta=["Mikes", "rosée sauce", None]),
                ]
            ],
            texts=[["MIKES"]],
        )
        self.assertIsNone(run(d, {})["items"][0]["sku"])
        d["texts"] = [["Mikes", "ROSEE SAUCE"]]
        self.assertEqual(run(d, {})["items"][0]["sku"], "2")
