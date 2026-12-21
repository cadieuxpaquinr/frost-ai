import cv2, duckdb, json, hashlib, numpy as np, sqlite3
from pathlib import Path
from inv.nodes.visual import build, remote_encoder


def index(root, mode, folder, limit=None, device="cuda", triton=None):
    root.mkdir(exist_ok=True, parents=True)
    cache = sqlite3.connect(root / "features.db")
    cache.execute(
        "create table if not exists vectors(key text primary key,code text,meta text,vector blob)"
    )
    local = Path(folder) / "metadata.json"
    records = json.loads(local.read_text()) if local.is_file() else {}
    for code, fields in records.items():
        if (
            not isinstance(fields, list)
            or len(fields) != 3
            or not all(isinstance(x, str) for x in fields)
        ):
            raise ValueError(f"Expected [brand, name, quantity] for {code}")
    if Path("canada.parquet").is_file():
        for code, b, n, q in duckdb.sql(
            "select code,brands,product_name,quantity from 'canada.parquet'"
        ).fetchall():
            records.setdefault(
                code,
                [
                    b or "",
                    " ".join(
                        dict.fromkeys(i["text"] for i in n or [] if i.get("text"))
                    ),
                    q or "",
                ],
            )
    enc = None
    arr = []
    codes = []
    meta = {}
    for p in sorted(Path(folder).glob("*.jpg")):
        code = p.stem.split("-")[0]
        if code not in records:
            continue
        key = mode + ":" + code + ":" + hashlib.sha256(p.read_bytes()).hexdigest()
        row = cache.execute("select vector from vectors where key=?", (key,)).fetchone()
        if not row:
            x = cv2.imread(str(p))
            if x is None:
                continue
            if enc is None:
                enc = remote_encoder(triton) if triton else build(mode, device)
            vec = enc(x)
            cache.execute(
                "insert or replace into vectors values(?,?,?,?)",
                (key, code, json.dumps(records[code]), vec.tobytes()),
            )
            cache.commit()
        else:
            vec = np.frombuffer(row[0], np.float32)
        codes.append(code)
        arr.append(vec)
        meta[code] = records[code]
        if limit and len(arr) >= limit:
            break
    if not arr:
        raise ValueError("no matching local references")
    tmp = root / f".L-{mode}.npz"
    np.savez(
        tmp,
        codes=codes,
        gallery=np.stack(arr),
        metadata=json.dumps(meta, ensure_ascii=False),
    )
    tmp.replace(root / f"L-{mode}.npz")
    print(len(arr), "references", len(meta), "products")
