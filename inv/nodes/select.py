def run(d, c):
    runs = []
    group = []
    events = d["activity"].copy()
    if c.get("partial_requires_motion", False):
        # Grounded arm boxes alone can be persistent false hits on packaging.
        # Corroborate a partial reach with motion across an adjacent frame pair.
        times = set()
        previous = None
        for frame in d["frames"]:
            if frame["delta"] > c.get("stable_delta", 0.025):
                times.update((previous, frame["time"]))
            previous = frame["time"]
        events = [e for e in events if e["kind"] != "partial" or e["time"] in times]
    active = {e["time"] for e in events}
    for f in d["frames"]:
        moved = f["delta"] > c.get("stable_delta", 0.025)
        if moved:
            events.append(dict(time=f["time"], kind="motion"))
        if (
            moved
            or f["time"] in active
            or f["blur"] > c.get("blur_limit", 0.6)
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
    return dict(views=views, events=events, clear=len(group) >= 2)
