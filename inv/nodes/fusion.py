from decimal import Decimal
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


def sizes(text):
    # Require a unit. UPCs, nutrition percentages and dates are not pack sizes.
    matches = re.findall(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(ml|kg|g|l)\b", text.lower())
    # Parse the scale as part of the decimal to avoid rounding during conversion.
    return {
        (
            Decimal(number.replace(",", ".") + ("e3" if unit in ("kg", "l") else "")),
            "g" if unit in ("kg", "g") else "ml",
        )
        for number, unit in matches
    }


def evidence(m, text, observed_sizes):
    brand, n, q = m["meta"]

    def match(w):
        return w in text or (
            len(w) >= 5
            and any(difflib.SequenceMatcher(None, w, v).ratio() >= 0.84 for v in text)
        )

    b = [w for w in tokens(brand or "") if len(w) >= 3]
    terms = [w for w in tokens(n or "") - set(b) if len(w) >= 4]
    words = [w for w in terms if match(w)]
    quantity = sizes(q or "")
    exact = bool(quantity & observed_sizes)
    conflict = bool(
        quantity
        and observed_sizes
        and not exact
        and any(u == v for _, u in quantity for _, v in observed_sizes)
    )
    variant = exact and bool(words) and any(map(match, b))
    bonus = (
        0.1 * any(map(match, b))
        + 0.05 * min(3, len(words))
        + 0.08 * variant
        - 0.12 * conflict
    )
    return dict(m, bonus=bonus, words=words, conflict=conflict, size_match=variant)


def run(d, c):
    items = []
    prior = set(c.get("prior_skus", []))

    def total(candidate):
        return (
            (candidate["score"] or 0) + candidate["bonus"] + candidate["history_bonus"]
        )

    for tr, hits, m, txt in zip(
        d["tracks"], d["codes"], d["matches"], d["texts"], strict=True
    ):
        text = tokens(" ".join(set(txt)))
        known = len(hits) == 1 and len(m) == 1 and hits[0] == m[0]["code"]
        observed_sizes = sizes(" ".join(txt))
        ranked = [evidence(r, text, observed_sizes) for r in m]
        for candidate in ranked:
            supported = (
                not hits
                and candidate["code"] in prior
                and candidate["words"]
                and not candidate["conflict"]
            )
            candidate["history_bonus"] = (
                c.get("history_bonus", 0.01) if supported else 0
            )
        first = ranked[0]
        if "appearance" in first:
            tr = dict(tr, appearance=first.pop("appearance"))
        pick = first
        if not known and len(m) > 1:
            alt = max(ranked, key=total)
            if (
                alt != first
                and (
                    set(alt["words"]) - set(first["words"])
                    or (alt["size_match"] and not first["size_match"])
                )
                and alt["bonus"] >= first["bonus"] + 0.05
            ):
                pick = alt
        score = pick["score"] or 0
        gap = total(pick) - max((total(r) for r in ranked if r != pick), default=0)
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
            if known or accepted and gap - pick["history_bonus"] >= 0.12
            else "medium"
            if accepted
            else "low"
            if not hits
            else "unknown"
        )
        if accepted:
            tr = dict(tr, sku_meta=pick["meta"])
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
