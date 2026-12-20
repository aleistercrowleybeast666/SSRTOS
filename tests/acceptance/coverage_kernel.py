"""Optional host branch coverage for the actual kernel sources, separate from MCU builds."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import calendar_model
import meter_model

ROOT = Path(__file__).resolve().parents[2]
STORE = Path(__file__).with_name("validation")
SAVED = STORE / "coverage_kernel.json"
PIN = "nightly-2025-11-18"
TARGET = "x86_64-pc-windows-gnu"
RUNTIME = "libclang_rt.profile-x86_64.a"
LIB_ID = "1e315fe0bef3a6527e8a12741e5b983747034a1dffe91c67dd97a7c7815cfffc"
FLAGS = ["--edition=2021", "-Copt-level=0", "-Ccodegen-units=1", "-Cinstrument-coverage",
         "-Zcoverage-options=condition", "-Zno-profiler-runtime"]
CALIBRATE = ("fn both(a: bool, b: bool) -> bool { if a && b { true } else { false } }\n"
             "fn main() { assert!(!both(false,false)); assert!(both(true,true)); }\n")
MODELS = {"meter_model": ("SS_METER_INPUT", meter_model.inputs, meter_model.parse),
          "calendar_model": ("SS_CALENDAR_INPUT", calendar_model.cases, calendar_model.trace)}
SOURCES = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "kernel/src").glob("*.rs"))]
TESTS = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / "kernel/tests").glob("*.rs"))]


EXTRA = ["tests/acceptance/kernel_limits.rs", "tests/acceptance/queue_audit.rs"]


def require(valid, why):
    if not valid:
        raise ValueError(why)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def files():
    extra = [str(p.relative_to(ROOT).as_posix()) for p in (ROOT / "core/src").rglob("*.rs")]
    modules = ["tests/acceptance/" + name for name in ("coverage_kernel.py", "calendar_model.py", "meter_model.py")]
    return {p: digest(ROOT / p) for p in sorted(SOURCES + TESTS + EXTRA + extra + modules)}


def run(*cmd, env=None):
    reply = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=180, env=env)
    if reply.returncode or (str(cmd[0]).endswith(("llvm-profdata.exe", "llvm-cov.exe")) and reply.stderr):
        raise ValueError(f"{Path(cmd[0]).name} {reply.returncode} " +
                         (reply.stdout[-240:] + reply.stderr[-800:]).decode("utf8", "replace"))
    return reply.stdout.decode("utf8").replace("\r", "")


def coverage(tools, work, key, samples):
    merged, raw, executables = work / (key + ".profdata"), [], []
    for exe in samples:
        profile = exe.with_suffix(".profraw")
        require(profile.stat().st_size > 0, "missing profile")
        raw.append(profile)
        if executables:
            executables.append("-object")
        executables.append(exe)
    run(tools / "llvm-profdata.exe", "merge", "-sparse", *raw, "-o", merged)
    flags = [*executables, "-instr-profile=" + str(merged)]
    raw_report = run(tools / "llvm-cov.exe", "export", *flags)
    contents = json.loads(raw_report)["data"][0]
    (work / (key + ".json")).write_text(raw_report, encoding="utf8")
    return contents


def observe(rust, tools, linker, work, title, source, deps, params):
    exe = work / (title + ".exe")
    run(*rust, source, *params, *deps, *linker, "-o", exe)
    env = dict(os.environ, LLVM_PROFILE_FILE=str(exe.with_suffix(".profraw")))
    for option in ("SS_CALENDAR_INPUT", "SS_METER_INPUT", "SS_READY_TRACE", "RUST_TEST_THREADS", "RUST_TEST_NOCAPTURE"):
        env.pop(option, None)
    if title == "probe":
        run(exe, env=env)
        sample = coverage(tools, work, "probe", [exe])
        summary = sample["totals"]["branches"]
        require(summary["count"] == 4 and summary["covered"] == 3, "branch counter calibration failed")
        return {}
    if title in MODELS:
        var, generate, parser = MODELS[title]
        fixture = json.loads((STORE / (title + ".json")).read_bytes())
        actions = list(generate())
        path = work / (title + ".txt")
        path.write_bytes("".join("%d %d %d\n" % action for action in actions).encode("ascii"))
        require(digest(path) == fixture["actions_sha256"], "model fixture differs")
        env[var] = str(path)
    text = run(exe, "--nocapture", "--test-threads=1", env=env)
    match = re.search(r"test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; 0 filtered out", text)
    require(match and int(match[1]) > 0, "incomplete host run " + title)
    stats = {"passed": int(match[1])}
    if title in MODELS:
        rows = parser(text, actions)
        material = "".join(" ".join(map(str, row)) + "\n" for row in rows).encode("ascii")
        require(sha256(material).hexdigest() == fixture["trace_sha256"], "model output differs " + title)
        stats.update(rows=len(rows), trace=fixture["trace_sha256"])
    print(title, stats, flush=True)
    return stats


def summarize(document):
    # LLVM on Windows can use both forward and mixed slashes for code compiled
    # inside the library and in downstream generic instantiations.
    coverage = {}
    for row in document["files"]:
        path = Path(row["filename"]).resolve()
        if not path.is_relative_to(ROOT):
            continue
        name = path.relative_to(ROOT).as_posix()
        if name not in SOURCES:
            continue
        lines = path.read_text(encoding="utf8").splitlines()
        stop = lines.index("#[cfg(test)]") + 1 if "#[cfg(test)]" in lines else len(lines) + 1
        aliases, sites, cutoff = coverage.setdefault(name, (set(), {}, stop))
        require(cutoff == stop and row["filename"] not in aliases, "ambiguous LLVM filename")
        aliases.add(row["filename"])
        for entry in row["branches"]:
            start, col, end, last, ok, no = entry[:6]
            if start >= stop:
                continue
            require(0 < start <= end < stop and col > 0 and last > 0 and ok >= 0 and no >= 0,
                    "branch outside production source")
            loc = (start, col, end, last)
            bucket = sites.setdefault(loc, [])
            bucket.append((ok > 0, no > 0))
    return coverage


def report(layers):
    # The denominator is the union of reported source ranges. Show the
    # progression separately and retain how many event directions were
    # missed in some instantiations even though another one hit them.
    results = {}
    names = sorted(set().union(*(layer.keys() for layer in layers)))
    for name in names:
        sites = {}
        aliases = set()
        cutoff = set()
        stages, raw = [], []
        for layer in layers:
            entries = layer.get(name)
            if entries:
                labels, buckets, end = entries
                aliases.update(labels)
                cutoff.add(end)
                for loc, observations in buckets.items():
                    sites.setdefault(loc, []).extend(observations)
                hit = sum(sum(pair) for groups in buckets.values() for pair in groups)
                total = 2 * sum(map(len, buckets.values()))
                raw.append([hit, total])
            else:
                raw.append([0, 0])
            stages.append(sum(sum(any(d) for d in zip(*v)) for v in sites.values()))
        require(len(cutoff) == 1, "ambiguous file scope")
        stop = cutoff.pop()
        missed = []
        partial = []
        for loc, observations in sorted(sites.items()):
            for side, value in enumerate(("true", "false")):
                count = sum(o[side] for o in observations)
                if count == 0:
                    missed.append([*loc[:2], value])
                elif count != len(observations):
                    partial.append([*loc[:2], value])
        directions = []
        for loc in sorted(sites):
            counts = []
            for layer in layers:
                subset = layer[name][1].get(loc, []) if name in layer else []
                counts.extend([len(subset), sum(x[0] for x in subset), sum(x[1] for x in subset)])
            directions.append([*loc, *counts])
        results[name] = dict(directions=directions, stop_before=stop, names=len(aliases), sites=len(sites), hit=stages[-1],
                             missed=missed, partial=partial, stages=stages, raw=raw)
        print(name, stages, "/", 2 * len(sites), "missed", missed, flush=True)
    return results


def libraries(rust, work):
    deps = ["-Ldependency=" + str(work)]
    for source, name in (("core", "ss_core"), ("kernel", "ss_kernel")):
        lib = work / ("lib" + name + ".rlib")
        run(*rust, "--crate-type=rlib", "--crate-name", name, source + "/src/lib.rs", *deps, "-o", lib)
        deps.extend(["--extern", name + "=" + str(lib)])
    return deps


def stable():
    command = ["rustc", "--edition=2021", "-Dwarnings"]
    with tempfile.TemporaryDirectory(prefix="ss-kernel-limits-") as tmp:
        work = Path(tmp)
        deps = libraries(command, work)
        results = {Path(src).stem: observe(command, None, [], work, Path(src).stem, src, deps, ["--test"])
                   for src in EXTRA}
    return {"compiler": run("rustc", "-vV").strip(), "flags": command[1:], "tests": results}


def collect(work, clang, runtime):
    require(digest(runtime / RUNTIME) == LIB_ID, "use pinned compiler-rt")
    command = ["rustc", "+" + PIN]
    version = run(*command, "-vV").strip()
    require(TARGET in version and "LLVM version: 21.1.5" in version, "wrong host toolchain")
    tools = Path(run(*command, "--print", "sysroot").strip()) / "lib/rustlib" / TARGET / "bin"
    gcc = Path(run("gcc", "-print-libgcc-file-name").strip()).resolve(strict=True)
    linker = ["-Lnative=" + str(gcc.parent), "-Clink-arg=-Wl,--no-gc-sections",
              "-Clinker=" + str(clang / "x86_64-w64-mingw32-clang.exe"), "-Lnative=" + str(runtime),
              "-lstatic=clang_rt.profile-x86_64"]
    rust = [*command, *FLAGS]
    control = work / "probe.rs"
    control.write_text(CALIBRATE, encoding="utf8", newline="\n")
    observe(rust, tools, linker, work, "probe", control, [], [])
    deps = libraries(rust, work)
    attempts = {}
    for source in ["kernel/src/lib.rs", *TESTS]:
        title = Path(source).stem
        attempts[title] = observe(rust, tools, linker, work, title, source,
                                  deps[:-2] if title == "lib" else deps, ["--test"])
    result = coverage(tools, work, "kernel", [work / (name + ".exe") for name in attempts])
    layers = [summarize(result)]
    for source in EXTRA:
        title = Path(source).stem
        attempts[title] = observe(rust, tools, linker, work, title, source, deps, ["--test"])
        layers.append(summarize(coverage(tools, work, title, [work / (title + ".exe")])))
    counts = report(layers)
    return dict(schema="ssrtos-rust-conditions-v1", inputs=files(), compiler=version,
                clang=run(clang / "clang.exe", "--version").splitlines()[0], gcc=run("gcc", "-dumpversion").strip(),
                libgcc=digest(gcc), profile=LIB_ID, flags=FLAGS, control=[3, 4], tests=attempts, files=counts, stable=stable())


def validate(data):
    require(data["schema"] == "ssrtos-rust-conditions-v1" and data["inputs"] == files()
            and data["profile"] == LIB_ID and data["flags"] == FLAGS and data["control"] == [3, 4],
            "host input or compiler settings differ")
    require(set(data["tests"]) == {"lib", *(Path(name).stem for name in TESTS + EXTRA)}
            and all(x["passed"] > 0 for x in data["tests"].values()), "incomplete kernel program list")
    require(data["stable"]["tests"] == {Path(s).stem: data["tests"][Path(s).stem] for s in EXTRA},
            "stable cross-check differs")
    for key in MODELS:
        require(data["tests"][key]["trace"] == json.loads((STORE / (key + ".json")).read_bytes())["trace_sha256"],
                "different differential output")
    require(set(data["files"]) == set(SOURCES) - {"kernel/src/lib.rs"}, "kernel file scope")
    for rel, row in data["files"].items():
        entries = row["directions"]
        require(len({tuple(a[:4]) for a in entries}) == len(entries) == row["sites"], "duplicate range")
        raw, cumulative, gaps, partial = [[0, 0] for _ in range(3)], [0, 0, 0], [], []
        lines = (ROOT / rel).read_text(encoding="utf8").splitlines()
        stop = lines.index("#[cfg(test)]") + 1 if "#[cfg(test)]" in lines else len(lines) + 1
        require(stop == row["stop_before"], "test section boundary changed")
        for start, col, end, last, *counts in entries:
            require(len(counts) == 9 and 0 < start <= end < stop
                    and 0 < col <= len(lines[start - 1].encode()) + 1
                    and 0 < last <= len(lines[end - 1].encode()) + 1, "invalid condition range")
            count, yes, no = 0, 0, 0
            for i in range(3):
                n, y, v = counts[3*i:3*i+3]
                require(all(type(x) is int for x in (n, y, v)) and 0 <= y <= n and 0 <= v <= n,
                        "invalid observations")
                raw[i][0] += y + v
                raw[i][1] += 2 * n
                count, yes, no = count + n, yes + y, no + v
                cumulative[i] += int(yes > 0) + int(no > 0)
            require(count > 0, "no observation")
            for hit, side in ((yes, "true"), (no, "false")):
                if not hit:
                    gaps.append([start, col, side])
                elif hit < count:
                    partial.append([start, col, side])
        require(raw == row["raw"] and cumulative == row["stages"] and gaps == row["missed"]
                and partial == row["partial"], "inconsistent results " + rel)
        require(row["sites"] > 0 and row["hit"] > 0 and row["hit"] + len(row["missed"]) == row["sites"] * 2,
                "missing directions " + rel)
        require(len(row["stages"]) == len(row["raw"]) == 3 and row["stages"] == sorted(row["stages"])
                and all(0 <= done <= n for done, n in row["raw"])
                and row["stages"][-1] == row["hit"], "invalid staged coverage")
        require(all(0 < line < row["stop_before"] and col > 0 and side in ("true", "false")
                    for line, col, side in row["missed"] + row["partial"]), "missing position " + rel)


def main():
    base = Path(os.environ.get("SS_TOOLS", r"D:\Tools\Environment"))
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--clang-bin", type=Path, default=base / "llvm-mingw-20261215-ucrt-x86_64/bin")
    ap.add_argument("--profile-dir", type=Path, default=base / "SSRTOS-Assurance/coverage-21")
    ap.add_argument("--work", type=Path)
    ap.add_argument("--save", type=Path)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--stable", action="store_true", help="only run the new tests, without instrumenting")
    opts = ap.parse_args()
    if not __debug__ or (opts.check and opts.stable) or ((opts.stable or opts.check) and (opts.work or opts.save)) or (opts.save and opts.save.exists()):
        ap.error("enable assertions and use new paths for outputs")
    if opts.stable:
        result = stable()
        require(result["tests"] == json.loads(SAVED.read_bytes())["stable"]["tests"], "incomplete run")
        print("PASS", result["compiler"].splitlines()[0], "without instrumentation")
        return
    if opts.check:
        validate(json.loads(SAVED.read_bytes()))
        print("PASS kernel host metadata, no compilation")
        return
    if opts.work:
        opts.work.mkdir(parents=True)
        data = collect(opts.work.resolve(), opts.clang_bin.resolve(), opts.profile_dir.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ss-kernel-host-") as tmp:
            data = collect(Path(tmp), opts.clang_bin.resolve(), opts.profile_dir.resolve())
    validate(data)
    if opts.save:
        with opts.save.open("x", encoding="utf8", newline="\n") as out:
            json.dump(data, out, indent=2, sort_keys=True)
            out.write("\n")
    else:
        require(data == json.loads(SAVED.read_bytes()), "kernel host result differs from archive")
    print("PASS", sum(s["passed"] for s in data["tests"].values()), "instrumented kernel tests")


if __name__ == "__main__":
    main()
