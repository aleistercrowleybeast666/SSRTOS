"""Positive moves and invalid mutations for the offline path comparison."""
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))
import relocate as route
from baseline import DEFAULT, identity, replay


def reject(call, *args):
    try:
        call(*args)
    except (ValueError, KeyError):
        return
    raise AssertionError("invalid relocation accepted")


def vector(sdk, project):
    return [["rustc", sdk + r"\core\src\lib.rs", "--remap-path-prefix=" + sdk + "=/sdk",
             "--remap-path-prefix=" + project + "=/project", "-Copt-level=0", "-Clto=off"],
            ["arm-none-eabi-gcc", "-I" + sdk + r"\sdk\c\include", "-ffile-prefix-map=" + project + "=/project",
             project + r"\control.c", "-O0", "-c", "-o", "control.o"]]


def mapped(commands, sdk, project):
    return route.canonical((json.dumps(commands, indent=2, ensure_ascii=False) + "\n").encode(), project, sdk)


def main():
    if not __debug__:
        raise RuntimeError("enable assertions")
    orig = (r"D:\example sdk", r"D:\example sdk\target\小例子")
    fresh = (r"E:\another", r"D:\build elsewhere\new name")
    expected = mapped(vector(*orig), *orig)
    assert expected == mapped(vector(*fresh), *fresh)
    total = 0
    for line, pos, replacement in [
        (0, 0, "different"), (0, 4, "-Copt-level=2"), (0, 5, "-Clto=yes"),
        (1, 1, "-I" + fresh[0] + r"\sdk\c\new"), (1, 3, fresh[1] + r"\other.c"),
        (1, 3, fresh[1] + r"2\control.c"), (1, 3, fresh[0] + r"\control.c"), (1, 4, "-O1"),
        (1, 7, "output.o"),
    ]:
        value = vector(*fresh)
        value[line][pos] = replacement
        assert expected != mapped(value, *fresh)
        total += 1
    for change in (lambda v: v.reverse(), lambda v: v[1].reverse(), lambda v: v[0].append("-Clto=off")):
        value = vector(*fresh)
        change(value)
        assert expected != mapped(value, *fresh)
        total += 1
    for line, pos, replacement in [
        (1, 2, "-ffile-prefix-map=" + fresh[1] + "=/sdk"),
        (0, 3, "--remap-path-prefix=" + fresh[0] + "=/project"),
        (1, 3, fresh[1] + r"\..\a\control.c"), (1, 3, fresh[1] + r"\.\control.c")
    ]:
        value = vector(*fresh)
        value[line][pos] = replacement
        reject(mapped, value, *fresh)
        total += 1
    # A library name or its position can change symbol resolution.
    vec = vector(*orig) + [["arm-none-eabi-ld", "first.o", "libone.a", "libtwo.a"]]
    for n, names in [(2, ["libtwo.a", "libone.a"]), (3, ["libother.a"])]:
        modified = deepcopy(vec)
        modified[-1][n:] = names
        assert mapped(vec, *orig) != mapped(modified, *orig)
        total += 1
    data, index = replay.read(DEFAULT), replay.read(route.ROUTES)
    route.check_index(data, index)
    key = "f407ve-lifecycle"
    old, reference = data["runs"][key], index["runs"][key]
    assert route.compare(key, old, old, reference, reference) == "identical"
    for change in (
        lambda b, c: b.update(elf="a"*64), lambda b, c: b.update(config="b"*64),
        lambda b, c: b["source"].update(toolchain="c"*64), lambda b, c: b["source"].update(commands="d"*64),
        lambda b, c: b["source"].update(inputs="a"*64),
        lambda b, c: b["project"].update({"include/sensor.h": "b"*64}),
        lambda b, c: b["image"].update(ram=32), lambda b, c: b.update(mode="Standard"),
        lambda b, c: c.update(raw="1"*64), lambda b, c: c.update(canonical="2"*64),
        lambda b, c: c.update(rows=1), lambda b, c: c.update(substitutions=1),
    ):
        row, current = deepcopy(old), deepcopy(reference)
        change(row, current)
        current["row"] = identity(row)
        reject(route.compare, key, old, row, reference, current)
        total += 1
    print("PASS two valid root layouts and", total, "rejected differences")


if __name__ == "__main__":
    main()
