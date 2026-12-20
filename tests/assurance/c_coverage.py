"""Instrument real C sources on the host. Do not combine configurations or infer Rust MC/DC."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from common import LOCAL, ROOT, fingerprints, require, run, save, sha

FLAGS = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-O0", "-g", "-fprofile-instr-generate",
         "-fcoverage-mapping", "-fcoverage-mcdc", "-Isdk/c/include"]
MEMORY = ["-ffreestanding", "-fno-builtin", "-Dmemset=Memory_Fill", "-Dmemcpy=Memory_Copy",
          "-Dmemmove=Memory_Move", "-Dmemcmp=Memory_Compare"]


def shell_fixture(work, routes):
    project = work / f"shell_{routes}"
    shutil.copytree(ROOT / "examples/shell", project, ignore=shutil.ignore_patterns(".ss"))
    config = project / "system.toml"
    if routes == 2:
        original = config.read_text(encoding="utf-8")
        port = '{name="latest",direction="Input",data_type="u32",accepts=["State"]}'
        require(original.count(port) == 1, "shell fixture changed")
        updated = original.replace(port, port + "," + port.replace("latest", "mirror"))
        config.write_text(updated + """
[[connections]]
from = "@sample"
to = "console.mirror"
channel = "State"
capacity = 1
shared = true
""", encoding="utf-8", newline="\n")
    cli = ROOT / "target/debug" / ("ss.exe" if os.name == "nt" else "ss")
    run(cli, "build", project, env=dict(os.environ, SSRTOS_SDK=str(ROOT)))
    folder = project / ".ss/build/app_0"
    header = (folder / "ss_shell_config.h").read_bytes()
    require(header.count(b"@sample -> console.") == routes, "unexpected route count")
    return folder, {"routes": routes, "system": sha(config.read_bytes()), "generated_header": sha(header)}


def instrument(name, source, test, flags, tools, env):
    folder = LOCAL / "c_coverage"
    folder.mkdir(parents=True, exist_ok=True)
    obj = folder / (name + ".o")
    binary = folder / (name + (".exe" if os.name == "nt" else ""))
    profile = folder / (name + ".profdata")
    raw = folder / (name + ".profraw")
    raw.unlink(missing_ok=True)
    run(tools["clang"], *FLAGS, *flags, "-c", source, "-o", obj, env=env)
    # Keep the test driver outside the measured source. Rename freestanding
    # intrinsics on the object only so the host C library remains independent.
    includes = [flag for flag in flags if flag.startswith("-I")]
    run(tools["clang"], *FLAGS[:6], "-Isdk/c/include", *includes, test, obj,
        "-fprofile-instr-generate", "-o", binary, env=env)
    run(binary, env=dict(env, LLVM_PROFILE_FILE=str(raw)))
    require(raw.stat().st_size > 0, "empty LLVM profile")
    run(tools["llvm-profdata"], "merge", "-sparse", raw, "-o", profile, env=env)
    args = [binary, "-instr-profile=" + str(profile), source]
    export = run(tools["llvm-cov"], "export", *args, "-summary-only", env=env)
    files = json.loads(export)["data"][0]["files"]
    selected = [item["summary"] for item in files if Path(item["filename"]).resolve() == (ROOT / source).resolve()]
    require(len(selected) == 1, f"no unique coverage file for {source}")
    summary = {key: {metric: selected[0][key][metric] for metric in ("count", "covered")}
               for key in ("mcdc", "lines", "functions", "branches", "regions")}
    pairs = run(tools["llvm-cov"], "show", *args, "--show-mcdc", "--show-branches=count", env=env)
    (folder / (name + ".txt")).write_text(pairs, encoding="utf-8", newline="\n")
    missing = []
    for entry in pairs.split("MC/DC Decision Region")[1:]:
        for condition in re.findall(r"C(\d+)-Pair: not covered", entry):
            site = re.search(rf"Condition C{condition} --> \((\d+):(\d+)\)", entry)
            require(site, "unrecognized LLVM MC/DC details")
            missing.append([int(site[1]), int(site[2])])
    m = summary["mcdc"]
    require(m["count"] - m["covered"] == len(missing), "inconsistent MC/DC summary")
    require(summary["functions"]["covered"] > 0, "no executed function")
    print(name, summary["branches"], "branches,", m, "MC/DC", missing)
    return {"source": source, "harness": test, "summary": summary, "missed_mcdc_line_column": missing}


def main(args):
    directory = args.llvm_bin
    env = dict(os.environ, PATH=str(directory) + os.pathsep + os.environ["PATH"])
    tools = {name: shutil.which(name, path=env["PATH"]) for name in ("clang", "llvm-profdata", "llvm-cov")}
    require(all(tools.values()), "missing LLVM tools")
    versions = {name: re.search(r"version (\d+(?:\.\d+)+)", run(path, "--version", env=env))[1]
                for name, path in tools.items()}
    require(len(set(versions.values())) == 1, "LLVM tool versions differ")
    results = {}
    LOCAL.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LOCAL, prefix="console-") as tmp:
        for routes in (1, 2):
            include, context = shell_fixture(Path(tmp), routes)
            key = f"shell_{routes}"
            result = instrument(key, "sdk/c/src/ss_shell.c", "tests/host/shell_bounds.c",
                                ["-I" + str(include)], tools, env)
            results[key] = {**result, "config": context}
    results["memory"] = instrument("memory", "sdk/c/src/ss_memory.c", "tests/host/memory.c",
                                    MEMORY, tools, env)
    results["community_example"] = instrument("max6675", "examples/driver/max6675.c",
                                              "tests/host/max6675.c", ["-Iexamples/driver"], tools, env)
    for key in ("shell_1", "shell_2", "community_example"):
        require(results[key]["summary"]["mcdc"]["count"] > 0, "no compound condition instrumentation")
    sources = [row[key] for row in results.values() for key in ("source", "harness")]
    sources += ["tests/assurance/c_coverage.py", "examples/shell/system.toml", "examples/shell/hardware.toml",
                "examples/driver/max6675.h", *sorted((ROOT / "sdk/c/include").glob("*.h"))]
    save("c_coverage.json", {
        "scope": "host LLVM source instrumentation only, mocked services and SPI, counts per build",
        "tools": versions, "flags": FLAGS, "memory_flags": MEMORY,
        "runs": results, "inputs": fingerprints(sources),
    }, args.check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path(os.environ.get("SS_TOOLS", r"D:\Tools\Environment")) / "llvm-mingw-20261215-ucrt-x86_64/bin"
    parser.add_argument("--llvm-bin", type=Path, default=default)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args())
