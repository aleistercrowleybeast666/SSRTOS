"""Compare rebuilt fixtures across paths. This does not modify build evidence or reuse policy."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

import baseline
from baseline import ROOT, identity, replay, require

ROUTES = baseline.DEFAULT.parent / "commands.json"
MAP_OPTIONS = ("--remap-path-prefix=", "-ffile-prefix-map=")
SCHEMA = "ssrtos-command-roots-v1"


def token(word, project, sdk):
    """Keep every token verbatim, or split out one explicitly identified root."""
    require(type(word) is str, "non-string compiler argument")
    roots = ((project, "project"), (sdk, "sdk"))
    for prefix in MAP_OPTIONS:
        if word.startswith(prefix):
            for path, label in roots:
                if word == prefix + path + "=/" + label:
                    return [label, prefix, "=/" + label]
            raise ValueError("undeclared compiler prefix mapping")
    lead = "-I" if word.startswith("-I") else ""
    raw = word[len(lead):]
    for path, label in roots:
        if raw.startswith(path + "\\") or raw.startswith(path + "/"):
            suffix = raw[len(path):]
            require(not any(part in ("", ".", "..") for part in re.split(r"[/\\]", suffix[1:])),
                    "ambiguous root-relative compiler argument")
            return [label, lead, suffix]
    return word


def canonical(raw, project, sdk):
    commands = json.loads(raw)
    require(project != sdk and project and sdk and isinstance(commands, list) and commands
            and all(isinstance(row, list) and row for row in commands)
            and raw == (json.dumps(commands, ensure_ascii=False, indent=2) + "\n").encode(),
            "ambiguous command representation")
    mapped = [[token(w, project, sdk) for w in row] for row in commands]
    substitutions = [item for row in mapped for item in row if isinstance(item, list)]
    require({item[0] for item in substitutions} == {"project", "sdk"}, "missing compiler root")
    return dict(rows=len(commands), substitutions=len(substitutions), canonical=identity(mapped))


def command_row(folder, sdk, expected):
    """Bind the normalized comparison to the unchanged, original command digest."""
    out = folder / ".ss/build"
    raw = (out / "commands.json").read_bytes()
    manifest = replay.read(out / "evidence.json")
    elf = sha256((out / "firmware.elf").read_bytes()).hexdigest()
    digest = sha256(raw).hexdigest()
    require(expected["elf"] == elf and expected["source"]["commands"] == digest
            and manifest["command_digest"] == manifest["files"]["commands.json"] == digest
            and identity(manifest["inputs"]) == expected["source"]["inputs"],
            "wrong input for command mapping " + folder.name)
    result = canonical(raw, str(folder.resolve()), str(sdk.resolve()))
    return dict(**result, raw=digest, row=identity(expected))


def route_index(data, original):
    result = dict(schema=SCHEMA, firmware=identity(data), runs={})
    for key, row in data["runs"].items():
        board_root, sdk = original[row["mode"]]
        result["runs"][key] = command_row(board_root / key, sdk, row)
    return result


def check_index(data, index):
    require(index["schema"] == SCHEMA and index["firmware"] == identity(data)
            and data["runs"].keys() == index["runs"].keys(), "different command baseline")
    for key, row in data["runs"].items():
        plan = index["runs"][key]
        require(plan["raw"] == row["source"]["commands"] and plan["row"] == identity(row)
                and replay.digest(plan["canonical"]) and plan["rows"] > 0 and plan["substitutions"] > 0,
                "different compiler manifest " + key)


def compare(key, old, new, ref, current):
    """Accept only a path change after independent verification of the new ELF."""
    require(ref["row"] == identity(old) and current["row"] == identity(new)
            and ref["raw"] == old["source"]["commands"] and current["raw"] == new["source"]["commands"],
            "unbound command record " + key)
    for field in ("rows", "canonical", "substitutions"):
        require(ref[field] == current[field], "different compiler arguments " + key)
    updated = {**old, "source": {**old["source"], "commands": current["raw"]}}
    require(updated == new, "changed field outside command list " + key)
    return "identical" if ref["raw"] == current["raw"] else "roots_changed"


def check_rebuild(data, index, report):
    check_index(data, index)
    require(report["index"] == identity(index) and report["runs"] and report["hardware"] == "N/A",
            "unbound or empty rebuild record")
    for key, record in report["runs"].items():
        require(record["verified"] is True and record["classification"] == compare(
            key, data["runs"][key], record["build"], index["runs"][key], record["commands"]),
            "inconsistent relocation " + key)


def reproduce(data, index, root, names, existing):
    builds = baseline.rebuild(root, names, data["revision"], existing)
    require(builds["sdk"] == data["sdk"], "SDK inputs changed")
    result = dict(index=identity(index), hardware="N/A", runs={})
    for key, row in builds["runs"].items():
        current = command_row(root / key, ROOT, row)
        outcome = compare(key, data["runs"][key], row, index["runs"][key], current)
        result["runs"][key] = dict(verified=True, classification=outcome, commands=current, build=row)
        print("PASS", key, outcome, row["elf"][:12])
    check_rebuild(data, index, result)
    return result


def pair(first, second):
    """Reverify both targets against the active SDK, then compare every effective field."""
    left, right = (p.resolve(strict=True) for p in (first, second))
    require(left != right, "use two distinct project roots")
    a, x = baseline.inspect(left)
    b, y = baseline.inspect(right)
    require(x == y, "SDK input change")
    ref = command_row(left, ROOT, a)
    candidate = command_row(right, ROOT, b)
    kind = compare("project", a, b, ref, candidate)
    for ext in ("elf", "hex", "bin"):
        name = ".ss/build/firmware." + ext
        require((left / name).read_bytes() == (right / name).read_bytes(), "different " + ext)
    return dict(classification=kind, mode=a["mode"], elf=a["elf"], config=a["config"],
                inputs=a["source"]["inputs"], toolchain=a["source"]["toolchain"],
                flags=ref["canonical"], rows=ref["rows"], hardware="N/A")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pair", type=Path, nargs=2, metavar=("FIRST", "SECOND"),
                       help="reverify two normal builds with the current SDK, ignoring declared roots only")
    group.add_argument("--index", action="store_true", help="index two verified build trees")
    group.add_argument("--build", type=Path)
    group.add_argument("--existing", type=Path, help="verify and compare existing relocated fixtures")
    group.add_argument("--replay", type=Path, help="offline archive consistency, no ELF execution")
    parser.add_argument("--standard", type=Path, nargs=2, metavar=("BUILDS", "SDK"))
    parser.add_argument("--protected", type=Path, nargs=2, metavar=("BUILDS", "SDK"))
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--output", type=Path)
    opts = parser.parse_args()
    if not __debug__ or (opts.output and opts.output.exists()):
        parser.error("enable assertions and use a new output file")
    if opts.pair:
        if opts.standard or opts.protected or opts.case or opts.output:
            parser.error("pair accepts only the two project roots")
        print(json.dumps(pair(*opts.pair), sort_keys=True))
        return
    data = replay.read(baseline.DEFAULT)
    baseline.check(data, baseline.reference())
    if opts.index:
        if not (opts.standard and opts.protected and opts.output) or opts.case:
            parser.error("index requires --standard, --protected and --output")
        result = route_index(data, {"Standard": opts.standard, "Protected": opts.protected})
        check_index(data, result)
    else:
        index = replay.read(ROUTES)
        check_index(data, index)
        if opts.replay:
            if opts.output or opts.case:
                parser.error("replay checks the complete file without changes")
            check_rebuild(data, index, replay.read(opts.replay))
            print("PASS rebuild record consistency, no new build or board access")
            return
        if not opts.case or not set(opts.case) <= data["runs"].keys() or len(set(opts.case)) != len(opts.case):
            parser.error("specify one or more distinct baseline cases")
        result = reproduce(data, index, (opts.existing or opts.build).resolve(), opts.case, bool(opts.existing))
    if opts.output:
        with opts.output.open("x", encoding="utf8", newline="\n") as output:
            json.dump(result, output, indent=2, sort_keys=True)
            output.write("\n")
        print("Recorded", len(result["runs"]))


if __name__ == "__main__":
    main()
