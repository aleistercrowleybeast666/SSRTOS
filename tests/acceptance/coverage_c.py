"""Current SDK host coverage. Use a fresh work area and leave A26 reports intact."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

import baseline

ROOT = baseline.ROOT
SAVED = ROOT / "tests/alpha/results/coverage.json"
sys.path[:0] = [str(ROOT / "tests/assurance"), str(ROOT / "tests/host")]
import c_coverage
from common import fingerprints, require, run, sha
from console_rx import check_reader

TMP102 = "community/tmp102/drivers/tmp102"
BUILDS = {
    "storage": ("sdk/c/src/ss_storage.c", "tests/host/service_io.c", []),
    "diagnostics": ("sdk/c/src/ss_diagnostics.c", "tests/host/service_io.c", []),
    "shell_1": ("sdk/c/src/ss_shell.c", "tests/host/shell_bounds.c", []),
    "shell_2": ("sdk/c/src/ss_shell.c", "tests/host/shell_bounds.c", []),
    "console": ("examples/shell/console.c", "tests/host/console_rx.c", []),
    "console_tx": ("examples/shell/console.c", "tests/host/console_scenarios.c", []),
    "memory": ("sdk/c/src/ss_memory.c", "tests/host/memory.c", c_coverage.MEMORY),
    "max6675": ("examples/driver/max6675.c", "tests/host/max6675.c", ["-Iexamples/driver"]),
    "tmp102": (TMP102 + "/tmp102.c", "tests/host/tmp102.c", ["-I" + TMP102]),
}
SERVICES = ["sdk/c/src/ss_storage.c", "sdk/c/src/ss_store.c", "sdk/c/src/ss_diagnostics.c"]
MULTI = {"multi_worker": SERVICES[0], "multi_routes": SERVICES[1]}
MEDIA = {f"media_{bus}_{write}": (bus, write) for bus in ("SDIO", "SDMMC1", "QUADSPI") for write in (0, 1)}
for name, source in MULTI.items():
    BUILDS[name] = (source, "tests/alpha/storage.c", [])
for name in MEDIA:
    BUILDS[name] = ("sdk/c/src/ss_media.c", "tests/alpha/media_adapter.c", [])
# Only the measured service gets mapping instrumentation. Link its peer
# normally so the identical harness exercises both module contracts.
COMPANION = {"storage": "sdk/c/src/ss_diagnostics.c", "diagnostics": "sdk/c/src/ss_storage.c"}
SCHEMA = "ssrtos-llvm-host-v2"
TOOLS = ("clang", "llvm-profdata", "llvm-cov")


def companions(name):
    if name in MULTI:
        return [path for path in SERVICES if path != MULTI[name]]
    return [COMPANION[name]] if name in COMPANION else []


def bindings(name):
    if name in MULTI:
        import ast
        text = (ROOT / "tests/alpha/storage.py").read_text("utf8")
        literal, = [n.value for n in ast.parse(text).body if isinstance(n, ast.Assign)
                    and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "HOST_BINDINGS"]
        return ast.literal_eval(literal).encode("ascii")
    bus, enabled = MEDIA[name]
    return ('#include "ss_media.h"\n#include "ss_store.h"\n#define SS_STORAGE_DEVICE 9u\n'
            f'#define SS_STORAGE_CONTROLLER_{bus} 1\n#define SS_STORAGE_WRITABLE {enabled}u\n').encode("ascii")


def inputs():
    paths = ["tests/alpha/storage.py", "tests/acceptance/coverage_c.py", "tests/assurance/c_coverage.py", "tests/assurance/common.py",
             "tests/host/console_rx.py", "tests/host/editor.py", "tests/host/stepped_build.py",
             "examples/driver/max6675.h", TMP102 + "/tmp102.h", "examples/shell/hardware.toml",
             "examples/shell/system.toml", *sorted((ROOT / "sdk/c/include").glob("*.h"))]
    for source, harness, _ in BUILDS.values():
        paths.extend([source, harness])
    return fingerprints(paths)


def fixture(work, name):
    folder = work / name
    if name in MULTI or name in MEDIA:
        folder.mkdir()
        raw = bindings(name)
        (folder / "ss_services.h").write_bytes(raw)
        return folder, {"header": sha(raw)}
    if name.startswith("console"):
        folder.mkdir()
        header = b"#define SS_DEVICE_USART2 0u\n"
        (folder / "ss_config.h").write_bytes(header)
        return folder, {"header": sha(header)}
    routes = int(name[-1])
    shutil.copytree(ROOT / "examples/shell", folder, ignore=shutil.ignore_patterns(".ss"))
    config = folder / "system.toml"
    if routes == 2:
        source = config.read_text(encoding="utf8")
        port = '{name="latest",direction="Input",data_type="u32",accepts=["State"]}'
        require(source.count(port) == 1, "shell fixture changed")
        extra = '\n[[connections]]\nfrom = "@sample"\nto = "console.mirror"\nchannel = "State"\ncapacity = 1\nshared = true\n'
        config.write_text(source.replace(port, port + "," + port.replace("latest", "mirror")) + extra,
                          encoding="utf8", newline="\n")
    for action in ("build", "verify"):
        baseline.command(folder, action)
    output = folder / ".ss/build/app_0"
    header = (output / "ss_shell_config.h").read_bytes()
    require(header.count(b"@sample -> console.") == routes, "unexpected route count")
    return output, {"routes": routes, "system": sha(config.read_bytes()), "header": sha(header)}


@contextmanager
def profile_env(settings):
    previous = {key: os.environ.get(key) for key in settings}
    os.environ.update(settings)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def instrument(work, name, tools, env):
    src, test, flags = BUILDS[name]
    obj, exe, raw, merged = [work / (name + ext) for ext in (".o", ".exe", ".profraw", ".profdata")]
    params = {}
    includes = [flag for flag in flags if flag.startswith("-I")]
    if name.startswith(("shell_", "console")) or name in MULTI or name in MEDIA:
        inc, params = fixture(work, name)
        includes.append("-I" + str(inc))
    cc = tools["clang"]
    base = c_coverage.FLAGS
    run(cc, *base, *[f for f in flags if f not in includes], *includes, "-c", src, "-o", obj, env=env)
    other = companions(name)
    run(cc, *base[:6], "-Isdk/c/include", *includes, test, *other, obj, "-fprofile-instr-generate", "-o", exe,
        env=env)
    if name == "console":
        with profile_env({"PATH": env["PATH"], "LLVM_PROFILE_FILE": str(raw)}):
            check_reader(exe)
    else:
        run(exe, env=dict(env, LLVM_PROFILE_FILE=str(raw)))
    require(raw.stat().st_size > 0, name + " profile missing")
    profiles = [raw]
    if name in MULTI:
        for case in ("clients", "counters"):
            extra = work / (name + "-" + case + ".profraw")
            run(exe, case, env=dict(env, LLVM_PROFILE_FILE=str(extra)))
            require(extra.stat().st_size > 0, "missing storage scenario")
            profiles.append(extra)
    if name == "multi_worker":
        # Both harnesses link this exact object, with no mapping in either harness.
        # Do not merge any profiles from other media or compiler configurations.
        second = work / "worker-v1.exe"
        profile = work / "worker-v1.profraw"
        run(cc, *base[:6], "-Isdk/c/include", *includes, BUILDS["storage"][1],
            COMPANION["storage"], obj, "-fprofile-instr-generate", "-o", second, env=env)
        run(second, env=dict(env, LLVM_PROFILE_FILE=str(profile)))
        require(profile.stat().st_size > 0, "missing second worker profile")
        profiles.append(profile)
        params.update(second_harness=BUILDS["storage"][1], second_peer=COMPANION["storage"])
    run(tools["llvm-profdata"], "merge", "-sparse", *profiles, "-o", merged, env=env)
    args = [exe, "-instr-profile=" + str(merged), src]
    export = json.loads(run(tools["llvm-cov"], "export", *args, env=env))
    match = [row for row in export["data"][0]["files"] if Path(row["filename"]).resolve() == ROOT / src]
    require(len(match) == 1, "expected a unique instrumented source " + src)
    row = match[0]
    summary = {k: [row["summary"][k][j] for j in ("covered", "count")]
               for k in ("branches", "mcdc", "lines", "regions", "functions")}
    missed = []
    for item in row["branches"]:
        for side in range(2):
            if item[4 + side] == 0:
                missed.append([*item[:2], "true" if not side else "false"])
    report = run(tools["llvm-cov"], "show", *args, "--show-mcdc", "--show-branches=count", env=env)
    (work / (name + ".txt")).write_text(report, encoding="utf8", newline="\n")
    folded = []
    for line, col, positive, negative in re.findall(r"Branch \((\d+):(\d+)\): \[([^,]+), ([^\]]+)\]", report):
        for side, field in (("true", positive), ("false", negative)):
            if field == "Folded":
                site = [int(line), int(col), side]
                require(site in missed and site not in folded, "unexpected folded branch")
                missed.remove(site)
                folded.append(site)
    require(len(row["branches"]) * 2 == summary["branches"][1] + len(folded), "unexpected branch count")
    conditions = []
    for block in report.split("MC/DC Decision Region")[1:]:
        for no in re.findall(r"C(\d+)-Pair: not covered", block):
            site = re.search(rf"Condition C{no} --> \((\d+):(\d+)\)", block)
            require(site, "unrecognized LLVM MC/DC location")
            conditions.append([int(site[1]), int(site[2])])
    print(name, summary, "missing pairs", conditions, flush=True)
    return dict(source=src, harness=test, linked=other, extra=flags, config=params, counts=summary,
                missed_pairs=conditions, missed_branches=missed, folded=folded)


def validate(data):
    require(data["schema"] == SCHEMA and data["inputs"] == inputs() and data["flags"] == c_coverage.FLAGS,
            "source or argument change")
    require(set(data["tools"]) == set(TOOLS) and len(set(data["tools"].values())) == 1, "tool version mismatch")
    require(set(data["runs"]) == set(BUILDS), "missing test group")
    for name, r in data["runs"].items():
        require((r["source"], r["harness"], r["extra"]) == BUILDS[name], "wrong fixture")
        require(r["linked"] == companions(name), "wrong service peer")
        values = r["counts"]
        for topic in ("lines", "regions", "branches", "functions", "mcdc"):
            done, total = values[topic]
            require(type(done) is int and type(total) is int and 0 <= done <= total, "invalid coverage")
            if topic != "mcdc" or name != "memory":
                require(done > 0, "no observations for " + name + "/" + topic)
        for k, detailed in (("mcdc", "missed_pairs"), ("branches", "missed_branches")):
            done, total = values[k]
            require(total - done == len(r[detailed]), f"{name} {k} totals do not match missing locations")
        if name in MULTI or name in MEDIA:
            expected = {"header": sha(bindings(name))}
            if name == "multi_worker":
                expected.update(second_harness=BUILDS["storage"][1], second_peer=COMPANION["storage"])
            require(r["config"] == expected, "unexpected storage bindings")
        if name.startswith("shell_"):
            cfg = r["config"]
            require(cfg["routes"] == int(name[-1]) and all(re.fullmatch("[0-9a-f]{64}", cfg[k])
                    for k in ("system", "header")), "wrong generated configuration")
    require(data["runs"]["shell_1"]["config"]["header"] != data["runs"]["shell_2"]["config"]["header"],
            "shell fixtures were not distinct")


def generate(work, directory):
    env = dict(os.environ, PATH=str(directory) + os.pathsep + os.environ["PATH"])
    tools = {name: shutil.which(name, path=env["PATH"]) for name in TOOLS}
    require(all(tools.values()), "missing LLVM tool")
    versions = {name: re.search(r"version (\d+(?:\.\d+)+)", run(path, "--version", env=env))[1]
                for name, path in tools.items()}
    result = dict(schema=SCHEMA, inputs=inputs(), flags=c_coverage.FLAGS, tools=versions,
                  runs={name: instrument(work, name, tools, env) for name in BUILDS})
    validate(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path(os.environ.get("SS_TOOLS", "tools")) / "llvm-mingw-20261215-ucrt-x86_64/bin"
    parser.add_argument("--llvm-bin", type=Path, default=default)
    parser.add_argument("--check", action="store_true", help="check metadata, without compiling or running")
    parser.add_argument("--save", type=Path, help="save a new result, do not replace existing evidence")
    parser.add_argument("--work", type=Path, help="keep annotated source listings in a fresh directory")
    args = parser.parse_args()
    if not __debug__ or (args.check and (args.save or args.work)) or (args.save and args.save.exists()):
        parser.error("enable assertions and supply new output paths only when running")
    if args.check:
        validate(json.loads(SAVED.read_bytes()))
        print("PASS C host coverage metadata, not re-executed")
        return
    with profile_env({"SSRTOS_SDK": str(ROOT)}):
        if args.work:
            args.work.mkdir(parents=True)
            data = generate(args.work.resolve(), args.llvm_bin)
        else:
            with tempfile.TemporaryDirectory(prefix="ss-mcdc-") as tmp:
                data = generate(Path(tmp), args.llvm_bin)
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write("\n")
    else:
        require(data == json.loads(SAVED.read_bytes()), "current LLVM coverage differs from archive")
    print("PASS", len(data["runs"]), "separate instrumented host builds (no probes)")


if __name__ == "__main__":
    main()
