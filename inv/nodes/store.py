import sqlite3, json, time


def db(root):
    con = sqlite3.connect(root / "inventory.sqlite", timeout=30)
    con.executescript("""pragma journal_mode=WAL;
 create table if not exists sessions(id text primary key,final integer,stamp real,data text);
 create table if not exists names(id text primary key,name text);""")
    return con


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
        con.execute(
            """insert into sessions values(?,?,?,?) on conflict(id) do update set final=excluded.final,stamp=excluded.stamp,data=excluded.data where sessions.final=0""",
            (key, int(final), time.time(), json.dumps(data)),
        )


def run(d, c):
    con = db(__import__("pathlib").Path(d["root"]))
    commit(con, d["session"], d["final"], d["snapshot"])
    con.close()
    return {"changes": d["snapshot"]["changes"]}
