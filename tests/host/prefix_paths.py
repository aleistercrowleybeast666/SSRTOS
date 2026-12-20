"""Check all projected basic-block walks by enumeration, independently of the rank recursion."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import irq_prefix as analysis
from replay import read, require


def enumerate_costs(blocks):
    visits, upper = 0, [0, 0, 0]
    pending = [(len(blocks)-1, 0, 0, 0)]
    while pending:
        idx, slots, transfers, depth = pending.pop()
        block = blocks[idx]
        path = (slots + block[0], transfers + block[1], max(depth, block[2]))
        if len(block) > 3:
            for dst in block[3:]:
                require(0 <= dst < idx, "non-decreasing target")
                pending.append((dst, *path))
        else:
            require(idx == 0, "unrecognized sink")
            visits += 1
            upper = list(map(max, upper, path))
    return visits, upper


def reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("counterexample accepted")


def controls(record, refs):
    bad_graphs = [
        [], [[0, 0, 0]], [[1, 17, 0]], [[1, 0, 1]], [[True, 0, 0]], [[1, 0, 0, 0]],
        [[1, 0, 0], [1, 0, 0, 1]], [[1, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]],
        [[1, 0, 0], [1, 0, 0, 0, 0, 0]], [[1, 0, 0], [1, 0, 0, -1]],
    ]
    for item in bad_graphs:
        reject(lambda: analysis.rank(item))
    changes = [("objects", "0" * 64), ("lean_instance", "0" * 64), ("controls", {}), ("inputs", {})]
    for key, value in changes:
        reject(lambda: analysis.check(record | {key: value}, refs))
    cases = [
        ("compare", "entry", 0), ("tick", "stop", 0),
        ("fault", "upper", [1, 1, 1]), ("svc", "nodes", 0),
        ("reject", "calls", []), ("switch", "cuts", {"startup": 1}),
    ]
    for role, field, value in cases:
        copy = deepcopy(record)
        copy["runs"]["f407ve-quota"][role][field] = value
        reject(lambda: analysis.check(copy, refs))
    return len(bad_graphs) + len(changes) + len(cases)


def main():
    record = read(analysis.SAVED)
    refs = read(analysis.obj.SAVED)
    analysis.check(record, refs)
    costs = {name: enumerate_costs(blocks) for name, blocks in record["graphs"].items()}
    comparisons = 0
    for key, cases in record["runs"].items():
        for name, row in cases.items():
            require(costs[row["graph"]][1] == row["upper"], key + " " + name)
            comparisons += 1
    total = sum(n for n, _ in costs.values())
    negative = controls(record, refs)
    print(f"PASS {total} full walks in {len(costs)} projected graphs, {comparisons} comparisons, "
          f"{negative} rejection controls. No claim of machine path feasibility.")


if __name__ == "__main__":
    main()
