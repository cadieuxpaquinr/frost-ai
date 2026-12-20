import cv2


def run(d, c):
    from reader import reader

    model = None
    out = []
    for tr, m in zip(d["tracks"], d["matches"], strict=True):
        texts = []
        if len(m) > 1 and (
            m[0]["score"] - m[1]["score"] < c.get("ocr_gap", 0.08)
            or m[0]["score"] < 0.72
            or c.get("always_ocr")
        ):
            if model is None:
                name = c.get("reader", "server")
                if name not in ("server", "mobile"):
                    raise ValueError("unsupported OCR")
                model = reader(name, str)
            for v in tr["views"]:
                texts.append(model(cv2.imread(v["crop"])))
        out.append(texts)
    return dict(texts=out)
