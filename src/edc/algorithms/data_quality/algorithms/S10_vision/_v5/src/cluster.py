def cliques(nodes, pairs):
    """Conservative complete-link clustering; never close a transitive SAME chain."""
    groups = [{n} for n in sorted(nodes)]
    for a, b in sorted(pairs):
        x = next(g for g in groups if a in g)
        y = next(g for g in groups if b in g)
        if x is y:
            continue
        if all(tuple(sorted((i, j))) in pairs for i in x for j in y):
            x.update(y)
            groups.remove(y)
    return groups
