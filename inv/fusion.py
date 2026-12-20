import unicodedata, re, difflib


def tokens(text):
    return set(
        re.findall(
            "[a-z0-9]+",
            unicodedata.normalize("NFKD", str(text).lower())
            .encode("ascii", "ignore")
            .decode(),
        )
    ) - set("the and avec les des from pour food foods inc canada sans produit".split())


def evidence(m, text):
    brand, n, q = m["meta"]

    def match(w):
        return w in text or (
            len(w) >= 5
            and any(difflib.SequenceMatcher(None, w, v).ratio() >= 0.84 for v in text)
        )

    b = [w for w in tokens(brand or "") if len(w) >= 3]
    terms = [w for w in tokens(n or "") - set(b) if len(w) >= 4]
    words = [w for w in terms if match(w)]
    quantity = {w for w in tokens(q or "") if w.isdigit() and len(w) > 1}
    numbers = {w for w in text if w.isdigit() and len(w) > 1}
    conflict = bool(quantity and numbers and not quantity & numbers)
    bonus = (
        0.1 * any(map(match, b))
        + 0.05 * min(3, len(words))
        + 0.07 * bool(quantity & numbers)
        - 0.12 * conflict
    )
    return dict(m, bonus=bonus, words=words, conflict=conflict)


def run(d, c):
    items = []
    for tr, hits, m, txt in zip(
        d["tracks"], d["codes"], d["matches"], d["texts"], strict=True
    ):
        text = tokens(" ".join(set(txt)))
        known = len(hits) == 1 and len(m) == 1 and hits[0] == m[0]["code"]
        ranked = [evidence(r, text) for r in m]
        first = ranked[0]
        pick = first
        if not known and len(m) > 1:
            alt = max(ranked, key=lambda r: r["score"] + r["bonus"])
            if (
                alt != first
                and set(alt["words"]) - set(first["words"])
                and alt["bonus"] >= first["bonus"] + 0.05
            ):
                pick = alt
        score = pick["score"] or 0
        gap = (
            score
            + pick["bonus"]
            - max([r["score"] + r["bonus"] for r in ranked if r != pick] or [0])
        )
        accepted = known or (
            not hits
            and not pick["conflict"]
            and gap >= 0.045
            and score >= 0.48
            and (pick["bonus"] >= 0.10 or score >= 0.72)
        )
        label = tr["label"].lower()
        category = next(
            (
                k
                for k in (
                    "apple",
                    "orange",
                    "banana",
                    "lettuce",
                    "vegetable",
                    "fruit",
                    "container",
                    "bag",
                    "bunch",
                )
                if k in label
            ),
            "unknown",
        )
        confidence = (
            "high"
            if known or accepted and gap >= 0.12
            else "medium"
            if accepted
            else "low"
            if not hits
            else "unknown"
        )
        items.append(
            dict(
                tr,
                sku=pick["code"] if accepted else None,
                category=category,
                confidence=confidence,
                evidence=dict(candidates=ranked, barcode=hits, text=txt, gap=gap),
            )
        )
    return dict(items=items)
