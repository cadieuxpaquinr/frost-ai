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

    def test_equivalent_metric_sizes_preserve_evidence(self):
        for first, second in (
            ("1,5 L", "1.5 L"),
            ("1.0 L", "1 L"),
            ("1 L", "1000 mL"),
            ("0.75 kg", "750 g"),
            ("0,00029kg", "0.29g"),
        ):
            for catalog, observed in ((first, second), (second, first)):
                with self.subTest(catalog=catalog, observed=observed):
                    text = ["Farm sauce", observed]
                    meta = ["Farm", "sauce", catalog]
                    data = dict(
                        tracks=[dict(label="jar")],
                        codes=[[]],
                        texts=[text],
                        matches=[
                            [
                                dict(
                                    code="other", score=0.79, meta=["Farm", "sauce", ""]
                                ),
                                dict(code="match", score=0.78, meta=meta),
                            ]
                        ],
                    )
                    item = run(data, {})["items"][0]
                    self.assertEqual(item["sku"], "match")
                    self.assertEqual(item["sku_meta"][2], catalog)
                    self.assertEqual(item["evidence"]["text"], ["Farm sauce", observed])

    def test_size_conflicts_and_support(self):
        from inv.nodes.fusion import evidence, sizes, tokens

        candidate = dict(code="1", score=0.9, meta=["Farm", "sauce", "1 L"])
        for text in (
            "Farm sauce 1000 g",
            "Farm sauce 1000",
            "1000 ml",
            "Farm 1000ml",
            "sauce 1000ml",
        ):
            result = evidence(candidate, tokens(text), sizes(text))
            self.assertFalse(result["size_match"])
            self.assertFalse(result["conflict"])
        for catalog, observed in (("1 L", "750 mL"), ("750 g", "0,8 kg")):
            data = dict(
                tracks=[dict(label="jar")],
                codes=[[]],
                texts=[["Farm sauce", observed]],
                matches=[[dict(candidate, meta=["Farm", "sauce", catalog])]],
            )
            item = run(data, {})["items"][0]
            self.assertTrue(item["evidence"]["candidates"][0]["conflict"])
            self.assertIsNone(item["sku"])
