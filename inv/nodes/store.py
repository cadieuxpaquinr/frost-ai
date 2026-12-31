import sqlite3, json, time


def db(root):
    con = sqlite3.connect(root / "inventory.sqlite", timeout=30)
    con.executescript("""pragma journal_mode=WAL;
 create table if not exists sessions(id text primary key,final integer,stamp real,data text);
 create table if not exists manual_removals(id text primary key,session text,stamp real);
 create table if not exists identities(id text primary key, revision integer, sku text, meta text);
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
    if snapshot.get("needs_review"):
        return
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


def apply_identities(con, snapshot):
    for x in snapshot.get("inventory", []):
        override = con.execute(
            "select revision,sku,meta from identities where id=?", (x.get("id"),)
        ).fetchone()
        if not override:
            continue
        rev, sku, meta = override
        x.update(
            sku=sku,
            sku_meta=json.loads(meta),
            revision=rev,
            identity="catalog" if sku else "custom",
        )
        if x["state"] in ("present", "unknown_present", "pending_addition"):
            x["state"] = "present" if sku else "unknown_present"


def identify(con, session, unit, revision, sku=None, meta=None, name=None):
    with con:
        con.execute("begin immediate")
        data = latest(con)
        if (
            not session
            or session != data.get("session")
            or not any(
                x["id"] == unit
                and x["state"] in ("present", "unknown_present")
                and x.get("revision", 0) == revision
                for x in data["inventory"]
            )
        ):
            return False
        con.execute(
            "insert or replace into identities values(?,?,?,?)",
            (unit, revision + 1, sku, json.dumps(meta)),
        )
        if sku:
            con.execute("delete from names where id=?", (unit,))
            con.execute(
                "insert or replace into sku_history values(?,?)",
                (sku, json.dumps(meta)),
            )
        else:
            con.execute("insert or replace into names values(?,?)", (unit, name))
        return True


def latest(con, preview=False, root=None):
    row = con.execute(
        "select data,id,final from sessions "
        + ("" if preview else "where final=1 ")
        + "order by id desc limit 1"
    ).fetchone()
    if row and not row[2] and root and (root / "queue" / row[1] / "failed").exists():
        return latest(con)
    if not row:
        return dict(inventory=[], status="uninitialized")
    return corrected(con, json.loads(row[0]))


def corrected(con, snapshot):
    apply_identities(con, snapshot)
    # Preserve original observations. Apply corrections even to a concurrent
    # analysis that started before a user removed this physical unit.
    for item in snapshot.get("inventory", []):
        if con.execute(
            "select 1 from manual_removals where id=?", (item.get("id"),)
        ).fetchone():
            item.update(state="removed", visibility="unobserved", manually_removed=True)
    return snapshot


def explain(con, snapshot, unit):
    """Search archived units only for an explicit history request."""
    for item in snapshot["inventory"]:
        if item["id"] == unit:
            return item
    for (data,) in con.execute(
        "select data from sessions where final=1 order by id desc"
    ):
        for item in json.loads(data).get("inventory", []):
            if item.get("id") == unit:
                corrected(con, dict(inventory=[item]))
                return item
    return None


def remove_unit(con, session, unit, revision=None):
    """Reject stale screens, duplicate taps, and unconfirmed units."""
    with con:
        con.execute("begin immediate")
        snapshot = latest(con)
        if not session or snapshot.get("session") != session:
            return False
        if not any(
            x.get("id") == unit
            and (revision is None or x.get("revision", 0) == revision)
            and x["state"] in ("present", "unknown_present")
            for x in snapshot["inventory"]
        ):
            return False
        con.execute(
            "insert into manual_removals values(?,?,?)", (unit, session, time.time())
        )
        return True


def commit(con, key, final, data):
    with con:
        # A release session can end in motion or lose its publisher. Keep the
        # most recent applied changes rather than overwriting them with a no-op.
        # A clear identity dispute already contains the final inventory and
        # flags only the affected units. Never substitute an older preview.
        if data.get("needs_review") and data.get("review_reason") != "identity":
            row = con.execute(
                "select data from sessions where id=? and final=0", (key,)
            ).fetchone()
            if row and not data.get("changes"):
                previous = json.loads(row[0])
                if previous.get("changes"):
                    data.update(
                        inventory=previous["inventory"], changes=previous["changes"]
                    )
            changed = {x["id"] for x in data.get("changes", [])}
            for item in data.get("inventory", []):
                if item["id"] in changed:
                    item["needs_review"] = True
        if not con.in_transaction:
            con.execute("begin immediate")
        apply_identities(con, data)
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
