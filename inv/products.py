"""Local product search. Load only metadata, never the feature matrix."""

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from inv.nodes.store import history


def fold(text):
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(c)
    )


def code(text):
    return text.zfill(13) if len(text) in (8, 12) and text.isdecimal() else text


@lru_cache(maxsize=2)
def records(path, stamp):
    if path.suffix == ".npz":
        import numpy as np

        with np.load(path) as data:
            products = json.loads(str(data["metadata"]))
    else:
        import duckdb

        with duckdb.connect() as conn:
            products = {
                k: [
                    b or "",
                    " ".join(
                        dict.fromkeys(n["text"] for n in names or [] if n.get("text"))
                    ),
                    q or "",
                ]
                for k, b, names, q in conn.execute(
                    "select code,brands,product_name,quantity from read_parquet(?)",
                    [str(path)],
                ).fetchall()
                if k
            }
    return {code(k): (v, fold(" ".join(v))) for k, v in products.items()}


def search(con, gallery, mode, query):
    if not isinstance(query, str) or not 0 < len(query.strip()) <= 120:
        raise ValueError
    query = query.strip()
    if mode == "code":
        if not re.fullmatch("[0-9]{1,33}", query):
            raise ValueError
    elif mode != "name" or len(query) < 2:
        raise ValueError

    def sources():
        yield {code(k): (v, fold(" ".join(v))) for k, v in history(con).items() if v}
        for path in (gallery, Path("canada.parquet")):
            if path.is_file():
                yield records(path, path.stat().st_mtime_ns)

    found = {}
    words = fold(query).split()
    for source in sources():
        if mode == "code":
            key = code(query)
            if key in source:
                found[key] = source[key][0]
                break
        else:
            for k, (meta, text) in source.items():
                if k not in found and all(w in text for w in words):
                    found[k] = meta
                    if len(found) >= 25:
                        break
            if len(found) >= 25:
                break
    return [dict(sku=k, meta=v) for k, v in found.items()]
