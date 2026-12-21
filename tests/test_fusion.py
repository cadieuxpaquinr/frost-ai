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

    def test_compact_quantity_breaks_name_tie(self):
        d = dict(
            tracks=[dict(label="jar")],
            codes=[[]],
            matches=[
                [
                    dict(code="1", score=0.79, meta=["Farm", "tomato sauce", ""]),
                    dict(code="2", score=0.78, meta=["Farm", "tomato sauce", "500 ml"]),
                ]
            ],
            texts=[["Farm tomato sauce 500ml"]],
        )
        self.assertEqual(run(d, {})["items"][0]["sku"], "2")
        for text in ("500ml", "Farm tomato sauce 500", "Farm tomato sauce 500g"):
            d["texts"] = [[text]]
            self.assertIsNone(run(d, {})["items"][0]["sku"])

    def test_history_needs_name_support_and_preserves_global_competitors(self):
        d = dict(
            tracks=[dict(label="jar")],
            codes=[[]],
            matches=[
                [
                    dict(code="new", score=0.74, meta=["Farm", "tomato soup", "500ml"]),
                    dict(code="old", score=0.70, meta=["Farm", "tomato soup", "500ml"]),
                ]
            ],
            texts=[["Farm tomato soup"]],
        )

        def item(**config):
            return run(d, config)["items"][0]

        self.assertIsNone(item()["sku"])
        self.assertEqual(item(prior_skus=["new"])["sku"], "new")
        self.assertIsNone(item(prior_skus=["new"], history_bonus=0)["sku"])
        self.assertIsNone(item(prior_skus=["old"])["sku"])
        for words in ["Farm", "", "Farm tomato soup 750ml"]:
            d["texts"] = [[words]]
            result = item(prior_skus=["new"])
            self.assertIsNone(result["sku"])
            self.assertEqual(result["evidence"]["candidates"][0]["history_bonus"], 0)
