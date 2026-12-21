def run(d, c):
    runs = []
    group = []
    events = d["activity"].copy()
    if c.get("partial_requires_motion", False):
        # Grounded arm boxes alone can be persistent false hits on packaging.
        # Corroborate a partial reach with motion across an adjacent frame pair.
        times = set()
        for frame in d["frames"]:
            if frame["delta"] > c.get("stable_delta", 0.025):
                times.add(frame["time"])
        events = [e for e in events if e["kind"] != "partial" or e["time"] in times]
    active = {e["time"] for e in events}
    for f in d["frames"]:
        if f.get("gap_before"):
            if len(group) >= 2:
                runs.append(group)
            group = []
            if f.get("missed_motion") is not None:
                events.append(dict(time=f["missed_motion"], kind="motion"))
        moved = f["delta"] > c.get("stable_delta", 0.025)
        if moved:
            events.append(dict(time=f["time"], kind="motion"))
        # A document blur model can reject crisp but closely framed labels.
        # Two consecutive qualifying views are still required for a stable run.
        edge_ok = (
            c.get("edge_check", True)
            and f.get("edge", 0) > 150
            and f.get("acutance", 0) > 0.035
            and f["blur"] < 0.99
        )
        if (
            moved
            or f["time"] in active
            or (f["blur"] > c.get("blur_limit", 0.6) and not edge_ok)
            or not 15 < f["light"] < 245
        ):
            if len(group) >= 2:
                runs.append(group)
            group = []
        else:
            group.append(f)
    if len(group) >= 2:
        runs.append(group)
    views = []
    for i, g in enumerate(runs):
        picks = [g[0], g[-1]]
        for f in sorted(
            g[1:-1], key=lambda f: f["sharp"] * (1 - f["blur"]), reverse=True
        ):
            if len(picks) >= c.get("max_views", 5):
                break
            if all(abs(f["time"] - v["time"]) >= 0.5 for v in picks):
                picks.append(f)
        for f in sorted(picks, key=lambda f: f["time"]):
            views.append(dict(f, group=i))
    return dict(
        views=views,
        candidate=dict(group[0], group=len(runs)) if len(group) == 1 else None,
        events=events,
        clear=len(group) >= 2 and not group[-1].get("unclear_end"),
    )
