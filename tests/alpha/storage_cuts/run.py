"""Host-only fault injection. No changes to the SDK, application or target images."""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys
import tempfile

import audit
import oracle
from audit import require, sha

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCES = ("driver/src/media.rs", "platform/stm32/src/sd.rs", "platform/stm32/src/nor.rs")
LIBS = [("ss_core", "core/src/lib.rs"), ("ss_kernel", "kernel/src/lib.rs"),
        ("ss_arm", "arch/arm/lib.rs"), ("ss_driver", "driver/src/lib.rs"),
        ("ss_stm32", "platform/stm32/src/lib.rs")]
FEATURES = ["sd-read", "sd-media", "sd-write", "nor-media", "nor-write"]
STABLE = ["rustc", "--edition=2021", "-Copt-level=0", "-Clto=off", "-Dwarnings"]
RECORD = HERE / "summary.json"


def run(*cmd, env=None, strict=False):
    proc = subprocess.run(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=240)
    if proc.returncode or (strict and proc.stderr):
        raise RuntimeError(f"{Path(cmd[0]).name} exit {proc.returncode}\n" +
                           proc.stderr.decode("utf8", "replace")[-2400:])
    return proc.stdout.decode("utf8").replace("\r\n", "\n")


def build(work, rust, linker, read_only=False):
    work.mkdir(parents=True, exist_ok=True)
    features = [s for s in FEATURES if not (read_only and s.endswith("-write"))]
    deps = ["-Ldependency=" + str(work)]
    for name, src in LIBS:
        out = work / ("lib" + name + ".rlib")
        flags = []
        if name == "ss_stm32":
            for feature in features:
                flags += ["--cfg", 'feature="' + feature + '"']
        run(*rust, "--crate-type=rlib", "--crate-name", name, *flags, src, *deps,
            "--emit=link,dep-info=" + str(work / (name + ".d")), "-o", out)
        deps += ["--extern", name + "=" + str(out)]
    return link_probe(work, rust, deps, linker, read_only)


def link_probe(work, rust, deps, linker, read_only, stem="cuts"):
    exe = work / (stem + (".exe" if os.name == "nt" else ""))
    selected = ["--cfg", "storage_read_only"] if read_only else []
    run(*rust, HERE / "main.rs", *deps, *linker, *selected, "-o", exe)
    return exe


def mismatch(work, read_only):
    # Build only the consumer with the opposite expectations. The actual libraries stay put.
    deps = ["-Ldependency=" + str(work)]
    for name, _ in LIBS:
        deps += ["--extern", name + "=" + str(work / ("lib" + name + ".rlib"))]
    exe = link_probe(work, STABLE, deps, [], read_only, "contrast")
    p = subprocess.run([exe], cwd=ROOT, capture_output=True, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, RUST_BACKTRACE="0"), timeout=60)
    left, right = ("WouldBlock", "Unsupported") if read_only else ("Unsupported", "WouldBlock")
    error = p.stderr.decode("utf8", "replace")
    require(p.returncode == 101 and f"left: Err({left})" in error and f"right: Err({right})" in error,
            "wrong feature profile was accepted or did not fail as intended")


def sources(work):
    paths = set()
    for name, src in LIBS:
        dep = (work / (name + ".d")).read_text("utf8").splitlines()
        files = {Path(s[:-1].replace("\\", "/")) for s in dep if s.endswith(".rs:")}
        require(Path(src) in files, "missing compiler input " + src)
        paths.update(files)
    for p in paths:
        require(not p.is_absolute() and ".." not in p.parts and (ROOT / p).resolve().is_relative_to(ROOT),
                "unexpected compiler input")
    return {p.as_posix(): sha((ROOT / p).read_bytes()) for p in sorted(paths)}


def branches(data):
    # Collapse multiple monomorphizations only by the entire source range.
    results = {}
    for item in data["files"]:
        file = (ROOT / item["filename"]).resolve()
        if not file.is_relative_to(ROOT):
            continue
        path = file.relative_to(ROOT).as_posix()
        if path not in SOURCES:
            continue
        lines = file.read_text("utf8").splitlines()
        buckets = results.setdefault(path, {})
        for point in item["branches"]:
            lo, col, hi, last, yes, no = point[:6]
            require(0 < lo <= hi <= len(lines) and min(yes, no) >= 0 and min(col, last) > 0,
                    "invalid source range")
            bucket = buckets.setdefault((lo, col, hi, last), [0,0,0])
            bucket[0] += 1
            bucket[1] += int(yes > 0)
            bucket[2] += int(no > 0)
    require(set(results) == set(SOURCES) and all(results.values()), "missing branch coverage file")
    return {path: [[*site, *counts] for site, counts in sorted(buckets.items())]
            for path, buckets in sorted(results.items())}


def instrument(work, stable, inputs):
    sys.path.insert(0, str(ROOT / "tests/acceptance"))
    import coverage_kernel as cov
    base = Path(os.environ["SS_TOOLS"])
    clang = Path(os.environ.get("LLVM_BIN", base / "llvm-mingw-20261215-ucrt-x86_64/bin"))
    runtime = base/"SSRTOS-Assurance/coverage-21"
    require(cov.digest(runtime / cov.RUNTIME) == cov.LIB_ID, "unexpected compiler-rt archive")
    command = ["rustc", "+" + cov.PIN]
    version = run(*command, "-vV").strip()
    require(cov.TARGET in version and "LLVM version: 21.1.5" in version, "wrong coverage compiler")
    tools = Path(run(*command, "--print", "sysroot").strip()) / "lib/rustlib" / cov.TARGET / "bin"
    gcc = Path(run("gcc", "-print-libgcc-file-name").strip()).resolve(strict=True)
    cc = clang / "x86_64-w64-mingw32-clang.exe"
    linker = ["-Lnative=" + str(gcc.parent), "-Clink-arg=-Wl,--no-gc-sections",
              "-Clinker=" + str(cc), "-Lnative=" + str(runtime), "-lstatic=clang_rt.profile-x86_64"]
    rust = [*command, *cov.FLAGS, "-Clto=off"]
    control = work / "probe.rs"
    control.write_text(cov.CALIBRATE, encoding="utf8", newline="\n")
    cov.observe(rust, tools, linker, work, "probe", control, [], [])
    exe = build(work, rust, linker)
    require(inputs == sources(work), "different instrumented sources")
    result = run(exe, strict=True, env=dict(os.environ, LLVM_PROFILE_FILE=str(exe.with_suffix(".profraw"))))
    require(result == stable, "instrumentation changed observations")
    observation = branches(cov.coverage(tools, work, "data", [exe]))
    paths = [tools / "llvm-cov.exe", tools / "llvm-profdata.exe", cc, runtime / cov.RUNTIME, gcc]
    return dict(compiler=compiler(command), flags=rust[2:], probe=[3,4], tools={f.name:sha(f.read_bytes()) for f in paths},
                ranges=observation)


def compiler(rust):
    root = Path(run(*rust, "--print", "sysroot").strip())
    binary = root / "bin" / ("rustc.exe" if os.name == "nt" else "rustc")
    return {"rustc": run(*rust, "-vV").strip(), "rustc_sha256": sha(binary.read_bytes())}


def execute(options, work):
    stable = work / "rw"
    trimmed = work / "ro"
    identity = compiler(["rustc"])
    rw_exe = build(stable, STABLE, [])
    ro_exe = build(trimmed, STABLE, [], True)
    inputs = sources(stable)
    require(inputs == sources(trimmed), "source set changed between feature profiles")
    pins = audit.binding(inputs)
    if options.sdk:
        audit.bind_zip(options.sdk, pins)
    if not options.save:
        expected = json.loads(RECORD.read_bytes())["identity"]
        audit.identical(pins, expected)
    trace = run(rw_exe, strict=True)
    ro = run(ro_exe, strict=True)
    result = dict(schema="ssrtos-storage-cuts-host-v1", identity=pins,
                  stable=identity, flags=STABLE[1:], features=FEATURES,
                  trimmed_features=[s for s in FEATURES if not s.endswith("-write")],
                  transcript={"write": trace.splitlines(), "read_only": ro.splitlines()},
                  calculated=oracle.verify(trace, ro), reference_c=audit.c_record())
    if options.coverage:
        dest = work / "instrumented"
        dest.mkdir()
        result["coverage"] = instrument(dest, trace, inputs)
        result["coverage"]["summary"] = audit.totals(result["coverage"]["ranges"])
    require(pins == audit.binding(sources(stable)), "inputs changed during experiment")
    if options.negative:
        mismatch(stable, True)
        mismatch(trimmed, False)
        print("Rejected two mismatched builds and", audit.negative(trace, ro, result), "altered records")
    return result


def check(report, coverage):
    reference = json.loads(RECORD.read_bytes())
    if not coverage:
        # The portable run checks the traces and inputs, not archived coverage.
        reference.pop("coverage")
        if reference["stable"] != report["stable"]:
            print("Local compiler differs from archive. Comparing behavior and sources only.")
            reference.pop("stable")
            report = {k: v for k, v in report.items() if k != "stable"}
    audit.identical(report, reference)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, help="verify the original SDK ZIP against the actual compiler inputs")
    parser.add_argument("--coverage", action="store_true", help="reproduce the Windows GNU branch experiment")
    parser.add_argument("--negative", action="store_true", help="challenge the checker with altered results")
    parser.add_argument("--save", type=Path, help="write a new report instead of comparing to summary.json")
    options = parser.parse_args()
    if options.save and not (options.sdk and options.coverage and options.negative):
        parser.error("--save requires --coverage --sdk ZIP --negative")
    if options.save and options.save.exists():
        parser.error("refusing to replace an existing file")
    with tempfile.TemporaryDirectory(prefix="ss-cuts-") as tmp:
        report = execute(options, Path(tmp))
    if options.save:
        with options.save.open("x", encoding="utf8", newline="\n") as dest:
            json.dump(report, dest, sort_keys=True, indent=2)
            dest.write("\n")
    else:
        check(report, options.coverage)
    result = report["calculated"]
    print("PASS host only", {k: result[k] for k in ("polls", "reusable", "isolated", "edges", "removed")})
    if options.sdk:
        print("SDK ZIP matches", len(report["identity"]["rust_inputs"]), "Rust inputs and",
              len(report["identity"]["helpers"]), "support files")
    if options.coverage:
        for name, item in report["coverage"]["summary"].items():
            print(name, item["source_directions"], "missed", item["missing"])


if __name__ == "__main__":
    main()
