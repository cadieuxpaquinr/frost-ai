"""Maximum total affinity with one private unmatched column per track."""


def assign(rows, columns, score):
    # Rectangular Hungarian algorithm, 1-based with column zero as the root.
    n, m = len(rows), len(columns)
    if not n or not m:
        return []
    cost = [[-score(x, y) for y in columns] + [0.0] * n for x in rows]
    u, v = [0.0] * (n + 1), [0.0] * (m + n + 1)
    owner, previous = [0] * len(v), [0] * len(v)
    for root in range(1, n + 1):
        owner[0] = root
        j = 0
        distance = [float("inf")] * len(v)
        seen = set()
        while owner[j]:
            seen.add(j)
            i = owner[j]
            delta = float("inf")
            for k in range(1, len(v)):
                if k in seen:
                    continue
                reduced = cost[i - 1][k - 1] - u[i] - v[k]
                if reduced < distance[k]:
                    distance[k], previous[k] = reduced, j
                if distance[k] < delta:
                    delta, nearest = distance[k], k
            for k in range(len(v)):
                if k in seen:
                    u[owner[k]] += delta
                    v[k] -= delta
                else:
                    distance[k] -= delta
            j = nearest
        while j:
            owner[j] = owner[previous[j]]
            j = previous[j]
    return [
        (i - 1, j - 1)
        for j, i in enumerate(owner[1 : m + 1], 1)
        if i and cost[i - 1][j - 1] < 0
    ]
