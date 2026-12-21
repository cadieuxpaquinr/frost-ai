import sqlite3, json, time


def db(root):
    con = sqlite3.connect(root / "inventory.sqlite", timeout=30)
    con.executescript("""pragma journal_mode=WAL;
 create table if not exists sessions(id text primary key,final integer,stamp real,data text);
 create table if not exists names(id text primary key,name text);""")
    if not con.execute(
        "select 1 from sqlite_master where type='table' and name='sku_history'"
    ).fetchone():
        with con:
            con.execute("begin immediate")
            con.execute(
                "create table if not exists sku_history(sku text primary key, meta text)"
            )
            for (data,) in con.execute(
                "select data from sessions where final=1 order by id"
            ):
                remember(con, json.loads(data))
    return con


def remember(con, snapshot):
    for item in snapshot.get("inventory", []):
        sku, meta = item.get("sku"), item.get("sku_meta")
        if not sku or item.get("state") != "present":
            continue
        if not isinstance(meta, list) or len(meta) < 3:
            meta = None
        con.execute(
            """insert into sku_history values(?,?) on conflict(sku) do update
               set meta=excluded.meta where excluded.meta is not null and
               excluded.meta is not sku_history.meta""",
            (sku, json.dumps(meta[:3]) if meta else None),
        )


def history(con):
    return {
        sku: json.loads(meta) if meta else None
        for sku, meta in con.execute("select sku,meta from sku_history")
    }


def latest(con, preview=False, root=None):
    row = con.execute(
        "select data,id,final from sessions "
        + ("" if preview else "where final=1 ")
        + "order by id desc limit 1"
    ).fetchone()
    if row and not row[2] and root and (root / "queue" / row[1] / "failed").exists():
        return latest(con)
    return json.loads(row[0]) if row else dict(inventory=[], status="uninitialized")


def commit(con, key, final, data):
    with con:
        result = con.execute(
            """insert into sessions values(?,?,?,?) on conflict(id) do update set final=excluded.final,stamp=excluded.stamp,data=excluded.data where sessions.final=0""",
            (key, int(final), time.time(), json.dumps(data)),
        )
        if final and result.rowcount:
            remember(con, data)


def run(d, c):
    con = db(__import__("pathlib").Path(d["root"]))
    commit(con, d["session"], d["final"], d["snapshot"])
    con.close()
    return {"changes": d["snapshot"]["changes"]}
