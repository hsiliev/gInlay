"""Entry tree operations, checked against a plain nested-list model for every small tree shape.
Run: PYTHONPATH=. python3 tests/test_model.py"""
from ginlay.model import Entry, Label


def shapes(n, previous=-1):
    """Every valid list of n depths: each entry is at most one level below the one before it."""
    if n == 0:
        yield []
        return
    for d in range(previous + 2):
        for rest in shapes(n - 1, d):
            yield [d] + rest


def tree(depths):
    """Nested [name, children] nodes. Names are the positions in the flat list."""
    root, path = [None, []], []
    for i, d in enumerate(depths):
        del path[d:]
        node = [str(i), []]
        (path[-1] if path else root)[1].append(node)
        path.append(node)
    return root


def flat(node, depth=0):
    for child in node[1]:
        yield child[0], depth
        yield from flat(child, depth + 1)


def find(node, name):
    """(parent node, position among its children) of the named entry."""
    for i, child in enumerate(node[1]):
        if child[0] == name:
            return node, i
        hit = find(child, name)
        if hit:
            return hit


def label(depths):
    return Label(entries=[Entry(str(i), depth=d, is_dir=True) for i, d in enumerate(depths)])


def listed(L):
    return [(e.name, e.depth) for e in L.entries]


def check(depths):
    n = len(depths)
    for i in range(n):
        root = tree(depths)
        parent, at = find(root, str(i))
        node = parent[1][at]
        inside = len(list(flat(node)))
        L = label(depths)
        assert L.block_end(i) == i + 1 + inside, (depths, i)
        assert L.parent_of(i) == (-1 if parent[0] is None else int(parent[0])), (depths, i)

        L.delete_entry(i)
        del parent[1][at]
        assert listed(L) == list(flat(root)), (depths, i, "delete")

        for delta in (-1, 1):
            root, L = tree(depths), label(depths)
            parent, at = find(root, str(i))
            siblings = parent[1]
            if 0 <= at + delta < len(siblings):
                siblings[at], siblings[at + delta] = siblings[at + delta], siblings[at]
            got = L.move_entry(i, delta)
            assert listed(L) == list(flat(root)), (depths, i, delta)
            assert L.entries[got].name == str(i), (depths, i, delta, got)

        for t in range(n):
            root = tree(depths)
            parent, at = find(root, str(i))
            siblings = [c[0] for c in parent[1]]
            allowed = t != i and str(t) in siblings
            assert label(depths).can_drop(i, t) == allowed, (depths, i, t)
            for after in (False, True):
                root, L = tree(depths), label(depths)
                if allowed:
                    parent, at = find(root, str(i))
                    node = parent[1].pop(at)
                    _p, to = find(root, str(t))
                    parent[1].insert(to + after, node)
                got = L.move_next_to(i, t, after)
                assert listed(L) == list(flat(root)), (depths, i, t, after)
                assert L.entries[got].name == str(i), (depths, i, t, after, got)


for size in range(1, 7):
    for depths in shapes(size):
        check(depths)

# a closed folder hides what is in it, and nothing after it
L = label([0, 1, 2, 1, 0, 1])
L.entries[1].open = False
assert [e.name for e in L.visible_entries()] == ["0", "1", "3", "4", "5"]
L.entries[0].open = False
assert [e.name for e in L.visible_entries()] == ["0", "4", "5"]

# saving and loading keeps everything; an unknown format falls back to the standard case
L = label([0, 1])
L.kind, L.spine_text = "slimline", "Диск"
again = Label.from_json(L.to_json())
assert again == L and "Диск" in L.to_json() and '\n  "kind"' in L.to_json()
assert Label.from_json('{"kind": "nonsense", "surprise": 1}').kind == "standard"
assert Entry("x").open and not Entry("x").is_dir
print("model: all checks passed")
