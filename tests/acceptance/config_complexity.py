"""Screen the 27 high-complexity firmware functions against the 104 P0 build configurations."""
import argparse
import csv
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from baseline import DEFAULT, ROOT, identity, replay, require

SAVED = DEFAULT.with_name("config_complexity.json")
INVENTORY = DEFAULT.with_name("functions.csv")
SOURCES = ("tests/acceptance/config_complexity.py", "tests/acceptance/source_inventory.py",
           "tests/assurance/review.py", "tests/acceptance/validation/functions.csv")
ARM = {
    "service_call": "ss_service", "snapshot": "ss_service ss_shell",
    "ipc_call": "ss_ipc", "transfer_bytes": "ss_ipc ss_stream|ss_message",
    "pool_call": "ss_ipc ss_pool", "syscall": "", "overrun": "ss_time",
    "driver_call": "ss_driver", "dynamic_call": "ss_dynamic",
    "fdcan_call": "ss_driver ss_fdcan", "port_call": "ss_apps ss_ports",
    "check_layout": "ss_mpu",
}
IP = {"bus": "stepped-bus", "timer": "timer-control", "sd": "sd-read", "usb": "usb-fs"}
TYPES = {"bus": "Controller<R>", "sd": "Reader", "sdram": "Geometry", "usb": "Function"}


def inventory():
    with INVENTORY.open(encoding="utf8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["layer"] in ("sdk", "arch/arm", "platform/stm32")
                and int(r["estimate"]) > 15]
    require(len(rows) == 27 and all(r["above15"] == "1" for r in rows), "revisit projection scope")
    return rows


def name(row):
    return Path(row["source"]).stem + "." + row["function"]


def symbol(row):
    module, fn = name(row).split(".")
    if row["layer"] == "arch/arm":
        if fn == "syscall":
            return "runtime::Runtime::syscall"
        if fn == "check_layout":
            return "runtime::mpu::check_layout"
        module = "ipc::blocks" if module == "blocks" else module
        return "runtime::" + module + "::<impl runtime::Runtime>::" + fn
    if row["layer"] == "sdk":
        return "Shell_Execute"
    if module == "timer":
        return "ss_stm32::timer::command"
    cls = TYPES.get(module, module.upper() + "<R>")
    prefix = f"ss_stm32::{module}::{cls}"
    if fn == "transfer":
        prefix = f"<{prefix} as ss_driver::Backend>"
    return prefix + "::" + fn


def eligible(row, cfg):
    """Conservative module/feature selectors, before optimizer or linker removal."""
    module, fn = name(row).split(".")
    rt = set(cfg["runtime"])
    if row["layer"] == "arch/arm":
        return all(rt.intersection(group.split("|")) for group in ARM[fn].split())
    if row["layer"] == "sdk":
        return cfg["shell"] is not None
    if module in ("f103", "f407", "g474", "h743"):
        return {"ss_driver", "ss_" + module} <= rt
    if module == "sdram":
        # Declaration is unconditional in the crate. No assertion of board usage.
        return bool(cfg["stm32"])
    return f'feature="{IP[module]}"' in cfg["stm32"]


def enabled(expression, flags):
    """Only the grammar encountered in these functions. Reject unknown syntax."""
    if re.fullmatch(r'(?:ss_[a-z0-9_]+|test|feature="[a-z0-9-]+")', expression):
        return expression in flags
    group = re.fullmatch(r"(all|any|not)\((.*)\)", expression)
    require(group, "unsupported cfg predicate " + expression)
    body = group[2]
    values, depth, start = [], 0, 0
    for i, char in enumerate(body + ","):
        depth += (char == "(") - (char == ")")
        require(depth >= 0, "unmatched cfg close")
        if depth == 0 and char == ",":
            values.append(enabled(body[start:i], flags))
            start = i + 1
    require(depth == 0 and values, "unmatched cfg open")
    if group[1] == "not":
        require(len(values) == 1, "bad negation")
        return not values[0]
    return all(values) if group[1] == "all" else any(values)


@lru_cache(maxsize=32)
def function(source, line, fn, score):
    from source_inventory import review
    nodes = (n for n in review.nodes(review.parse(source))
             if n.type in review.FUNCTIONS and n.start_point.row + 1 == line and review.function_name(n) == fn)
    node, = nodes
    require(review.complexity(node) == score, "changed full-source score")
    return node


def projected(row, cfg):
    """Parse a copy with inactive arms/statements removed. Retain constant and macro branches."""
    from source_inventory import review
    node = function(row["source"], int(row["line"]), row["function"], int(row["estimate"]))
    if row["layer"] == "sdk":
        require(not re.search(rb"(?m)^\s*#", node.text), "review C preprocessor conditions")
        return int(row["estimate"])
    flags = set(cfg["runtime"] if row["layer"] == "arch/arm" else cfg["stm32"])
    omitted = []
    for attr in review.nodes(node):
        if attr.type != "attribute_item" or b"cfg" not in attr.text:
            continue
        match = re.fullmatch(r"#\[cfg\((.+)\)\]", re.sub(r"\s+", "", attr.text.decode("utf8")))
        require(match, "unhandled cfg attribute")
        if enabled(match[1], flags):
            continue
        if attr.parent.type == "match_arm":
            target = attr.parent
        else:
            target = attr.next_named_sibling
            require(attr.parent.type == "block" and target and target.type in
                    ("expression_statement", "let_declaration"), "unsupported attribute location")
        omitted.append((attr.start_byte - node.start_byte, target.end_byte - node.start_byte))
    body = bytearray(node.text)
    for begin, end in omitted:
        body[begin:end] = b" " * (end-begin)
    result = review.RUST.parse(bytes(body)).root_node
    require(not result.has_error, "projected syntax error " + name(row))
    filtered, = result.named_children
    score = review.complexity(filtered)
    require(1 <= score <= int(row["estimate"]), "unexpected metric after projection")
    return score


def configuration(commands, key, mode):
    def flags(row):
        return sorted(row[i+1] for i, item in enumerate(row) if item == "--cfg")

    runtime, = [row for row in commands if row[0] == "rustc" and row[1].endswith("runtime.rs")]
    platform = [row for row in commands if row[0] == "rustc" and "ss_stm32" in row]
    shells = [row[-1] for row in commands if row[0] == "arm-none-eabi-gcc"
              and "-c" in row and row[row.index("-c")+1].endswith("ss_shell.c")]
    require(len(platform) <= 1 and len(shells) <= 1, "ambiguous compiler flags")
    shell = None
    if shells:
        match = re.fullmatch(r"user_(\d+)_shell\.o", shells[0])
        require(match, "unknown shell application")
        shell = int(match[1])
    rt = flags(runtime)
    opt = "0" if mode == "Protected" else "s"
    require("-Copt-level=" + opt in runtime and "ss_" + key[:4] in rt, "unexpected target or optimization")
    return dict(runtime=rt, stm32=flags(platform[0]) if platform else [], shell=shell)


def nm(files, wanted):
    """Read named definitions, never infer execution or absence of inlined copies."""
    result = {p: {} for p in files}
    for i in range(0, len(files), 10):
        selection = files[i:i+10]
        args = ["arm-none-eabi-nm", "-A", "--defined-only", "-C", "-S", *selection]
        proc = subprocess.run(args, capture_output=True, timeout=120)
        require(proc.returncode == 0 and not proc.stderr.strip(), "nm error")
        seen = set()
        for line in proc.stdout.decode("utf8", "replace").splitlines():
            match = re.fullmatch(r"(.+?):([0-9a-f]+) ([0-9a-f]+) [tT] (.*)", line)
            if not match:
                continue
            path = Path(match[1])
            require(path in selection, "unknown object")
            seen.add(path)
            if match[4] in wanted:
                fn = wanted[match[4]]
                address, size = int(match[2], 16), int(match[3], 16)
                require(fn not in result[path] and size > 0, "ambiguous function " + fn)
                result[path][fn] = [address, size]
        require(seen == set(selection), "no text symbols in ELF")
    return result


def tool_versions():
    from importlib.metadata import version
    return {k: version(k) for k in ("tree-sitter", "tree-sitter-c", "tree-sitter-rust")}


def inputs():
    return {path: sha256((ROOT / path).read_bytes()).hexdigest() for path in SOURCES}


def extract(standard, protected, data):
    rows = inventory()
    wanted = {symbol(row): name(row) for row in rows}
    require(len(wanted) == len(rows), "non-unique symbol table")
    files, cfgs, targets = [], {}, {}
    for key, ref in sorted(data["runs"].items()):
        mode = ref["mode"]
        folder = (standard if mode == "Standard" else protected) / key / ".ss/build"
        path = folder / "firmware.elf"
        commands = (folder / "commands.json").read_bytes()
        require(sha256(path.read_bytes()).hexdigest() == ref["elf"]
                and sha256(commands).hexdigest() == ref["source"]["commands"], "different input " + key)
        cfg = configuration(json.loads(commands), key, mode)
        files.append(path)
        targets[key] = [path]
        if cfg["shell"] is not None:
            i = cfg["shell"]
            app = folder / f"app_{i}" / "app.elf"
            image = replay.read(folder / "image.json")
            binfile = (folder / f"app_{i}" / "app.bin").read_bytes()
            record = image["applications"][i]
            require(image["elf_sha256"] == ref["elf"] and image["configuration_sha256"] == ref["config"]
                    and sha256(app.read_bytes()).hexdigest() == record["elf_sha256"]
                    and sha256(binfile).hexdigest() == record["bin_sha256"] and binfile
                    and binfile in path.read_bytes(), "unbound shell application " + key)
            cfg["application"] = record["elf_sha256"]
            files.append(app)
            targets[key].append(app)
        cfgs[key] = cfg
    found = nm(files, wanted)
    profiles = {}
    for key, cfg in cfgs.items():
        present = {}
        for elf in targets[key]:
            for fn, pair in found[elf].items():
                require(fn not in present, "multiple definitions")
                present[fn] = pair
        scores = {name(r): projected(r, cfg) for r in rows if eligible(r, cfg)}
        profiles[key] = dict(flags=cfg, symbols=present, scores=scores)
    return dict(schema="ssrtos-config-screen-v1", source=inputs(), firmware=identity(data),
                nm=subprocess.check_output(["arm-none-eabi-nm", "--version"], text=True).splitlines()[0],
                tools=tool_versions(), rows=profiles)


def review(data):
    summary = replay.read(DEFAULT.with_name("source_review.json"))
    require(summary["reports"]["functions.csv"] == sha256(INVENTORY.read_bytes()).hexdigest(),
            "different source inventory")
    for path, value in summary["sources"].items():
        require(sha256((ROOT / path).read_bytes()).hexdigest() == value, "different reviewed source " + path)
    require(data["schema"] == "ssrtos-config-screen-v1" and data["source"] == inputs()
            and data["tools"] == summary["tools"] and data["nm"].startswith("GNU nm "), "different inputs")
    baseline = replay.read(DEFAULT)
    require(data["firmware"] == identity(baseline) and data["rows"].keys() == baseline["runs"].keys()
            and len(data["rows"]) == 104, "wrong firmware set")
    rows = inventory()
    for key, profile in data["rows"].items():
        flags, symbols, scores = profile["flags"], profile["symbols"], profile["scores"]
        require(set(flags) in ({"runtime", "stm32", "shell"}, {"runtime", "stm32", "shell", "application"})
                and all(flags[k] == sorted(set(flags[k])) for k in ("runtime", "stm32"))
                and all(re.fullmatch("ss_[a-z0-9_]+", item) for item in flags["runtime"])
                and all(re.fullmatch('feature="[a-z0-9-]+"', item) for item in flags["stm32"]),
                "unexpected flags " + key)
        runtime = set(flags["runtime"])
        require(runtime.intersection({"ss_g474", "ss_h743", "ss_f103", "ss_f407"}) == {"ss_" + key[:4]}
                and ("ss_cycle_budget" in runtime) == (baseline["runs"][key]["mode"] == "Protected")
                and (flags["shell"] is not None) == ("ss_shell" in runtime), "wrong profile " + key)
        if flags["shell"] is not None:
            require("application" in flags and type(flags["shell"]) is int and flags["shell"] >= 0
                    and replay.digest(flags["application"]), "missing shell image")
        else:
            require("application" not in flags, "unrelated shell digest")
        expected = {name(r): int(r["estimate"]) for r in rows if eligible(r, flags)}
        require(scores.keys() == expected.keys() and symbols.keys() <= expected.keys()
                and all(type(n) is int and 0 < n <= expected[k] for k, n in scores.items()),
                "different candidate set " + key)
        for address, size in symbols.values():
            require(type(address) is int and type(size) is int and address % 2 == 0
                    and 0x08000000 <= address < address + size <= 0x08020000, "wrong code location")
    return rows


def recalculate(data, rows):
    require(tool_versions() == data["tools"], "different source parser versions")
    for key, profile in data["rows"].items():
        cfg = profile["flags"]
        scores = {name(r): projected(r, cfg) for r in rows if eligible(r, cfg)}
        require(scores == profile["scores"], "different syntax projection " + key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="offline consistency, no parser or ELF")
    mode.add_argument("--projections", action="store_true", help="apply the saved flags to the current AST")
    mode.add_argument("--standard", type=Path, help="directory containing the original Standard projects")
    parser.add_argument("--protected", type=Path, help="directory containing the original Protected projects")
    parser.add_argument("--save", type=Path, help="write a new full result without overwriting")
    parser.add_argument("--function", help="list matching build profiles by file stem and function")
    args = parser.parse_args()
    if not __debug__ or bool(args.standard) != bool(args.protected) or (
            args.save and (not args.standard or args.save.exists())):
        parser.error("use assertions, specify both ELF roots together, and select a new output")
    if args.standard:
        data = extract(args.standard.resolve(strict=True), args.protected.resolve(strict=True), replay.read(DEFAULT))
    else:
        data = replay.read(SAVED)
    rows = review(data)
    if args.projections:
        recalculate(data, rows)
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as f:
            body = json.dumps(data, sort_keys=True, separators=(",", ":"))
            f.write(body.replace('},"', '},\n"') + "\n")
    elif args.standard:
        require(identity(data) == identity(replay.read(SAVED)), "different flags or symbols")
    if args.function:
        require(args.function in {name(r) for r in rows}, "unknown inventory name")
        for key, profile in sorted(data["rows"].items()):
            if args.function in profile["scores"]:
                address, size = profile["symbols"].get(args.function, (None, None))
                print(key, "score", profile["scores"][args.function],
                      "symbol " + hex(address) + " size " + str(size) if address else "no exact standalone symbol")
    print("PASS", len(rows), "functions,",
          sum(len(v["scores"]) for v in data["rows"].values()), "eligible pairs,",
          sum(len(v["symbols"]) for v in data["rows"].values()), "standalone matches,",
          "ELF and projection" if args.standard else "reparsed projection" if args.projections else "records only")


if __name__ == "__main__":
    main()
