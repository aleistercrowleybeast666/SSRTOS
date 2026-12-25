"""Separate interpreters and sanitizers from all firmware toolchain selection."""
from pathlib import Path
import argparse
import json
import os
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(os.environ.get("SS_TOOLS", r"D:\Tools\Environment"))
CACHE = TOOLS / "SSRTOS-Cache"
NIGHT = "nightly-2025-11-18"
LLVM = TOOLS / "llvm-mingw-20261215-ucrt-x86_64/bin"
OUT = ROOT / "target/acceptance"
PACKAGES = ("arm", "core", "kernel", "app", "comm", "dynamic", "driver", "service", "stm32", "amp")


def run(*cmd, env=None, log=None):
    print("+", *cmd, flush=True)
    result = subprocess.run(cmd, cwd=ROOT, env=env, encoding="utf-8", errors="replace",
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if log:
        (OUT / log).write_text(result.stdout, encoding="utf-8")
    if result.returncode != 0:
        print(result.stdout, flush=True)
        raise SystemExit(f"{cmd[0]} exited with {result.returncode}")
    return result.stdout


# These stress tests have a native reference at their full iteration counts.
# Review mode requires the named tests to pass before filtering them from Miri.
STRESS = {
    ("ss-comm", "events"): ("compare_sequential_to_all_edges_at_once",),
    ("ss-kernel", "ready_word"): ("live_state_transitions_match_sorted_reference", "paired_lean_grid"),
}


def native_stress():
    passed = []
    for (package, test), names in STRESS.items():
        result = run("cargo", "test", "--locked", "-p", package, "--test", test, "--", "--exact", *names,
                     log=f"native-{package}-{test}.log")
        for name in names:
            if not re.search(rf"^test {re.escape(name)} \.\.\. ok\s*$", result, flags=re.M):
                raise SystemExit(f"Missing successful native stress test {name}")
            passed.append(name)
    return passed


def rust_checks(quick):
    native = native_stress() if quick else []
    filters = ["--", "--exact", *(s for name in native for s in ("--skip", name))] if native else []
    cache = CACHE / "miri"
    env = dict(os.environ, RUSTUP_TOOLCHAIN=NIGHT, CARGO_TARGET_DIR=str(cache / ("target-review" if quick else "target")),
               MIRI_SYSROOT=str(cache / "sysroot"))
    packages = [flag for name in PACKAGES for flag in ("-p", "ss-" + name)]
    report = {"rustc": run("rustc", "--version", env=env).strip(), "packages": PACKAGES}
    report["native_only"] = native
    if "0df64c578" not in report["rustc"]:
        raise SystemExit("Unexpected nightly compiler. Run scripts/setup-memory.ps1")
    for target, seed in (("x86_64-unknown-linux-gnu", 7), ("i686-unknown-linux-gnu", 19)):
        env["MIRIFLAGS"] = f"-Zmiri-strict-provenance -Zmiri-seed={seed}"
        run("cargo", "miri", "setup", "--target", target, "--print-sysroot", env=env)
        output = run("cargo", "miri", "test", "--locked", "--target", target, *packages,
                     "--lib", "--tests", *filters, env=env,
                     log=f"miri-{'quick-' if quick else ''}{target}.log")
        count = sum(int(n) for n in re.findall(r"test result: ok\. (\d+) passed", output))
        filtered = sum(int(n) for n in re.findall(r"(\d+) filtered out", output))
        if filtered != len(native):
            raise SystemExit(f"Unexpected filtered test count: {filtered} (expected {len(native)})")
        if not count or "test result: FAILED" in output:
            raise SystemExit("Miri did not complete its test suite")
        report[target] = {"tests": count, "options": env["MIRIFLAGS"], "filtered": filtered}
        print(f"Miri {target} passed {count} tests", flush=True)
    return report


def c_checks():
    run("cargo", "build", "--locked", "-p", "ss-cli")
    run(ROOT / "target/debug/ss.exe", "build", "examples/shell")
    env = dict(os.environ, PATH=str(LLVM) + os.pathsep + os.environ["PATH"],
               ASAN_OPTIONS="halt_on_error=1:abort_on_error=1", UBSAN_OPTIONS="halt_on_error=1")
    compiler = LLVM / "clang.exe"
    report = {"clang": run(compiler, "--version", env=env).splitlines()[0]}
    flags = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-O1", "-g", "-fno-omit-frame-pointer",
             "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-Isdk/c/include"]
    obj = OUT / "freestanding-san.o"
    run(compiler, *flags, "-ffreestanding", "-Dmemset=Memory_Fill", "-Dmemcpy=Memory_Copy",
        "-Dmemmove=Memory_Move", "-Dmemcmp=Memory_Compare", "-c", "sdk/c/src/ss_memory.c",
        "-o", obj, env=env)
    for name, inputs in {
        "memory": [obj],
        "abi": [],
        "pattern": ["-Iexamples/driver", "examples/driver/pattern.c"],
        "shell_bounds": ["-Iexamples/shell/.ss/build/app_0", "sdk/c/src/ss_shell.c"],
    }.items():
        binary = OUT / f"{name}-san.exe"
        run(compiler, *flags, f"tests/host/{name}.c", *inputs, "-o", binary, env=env)
        if name != "abi":
            imports = run(LLVM / "llvm-objdump.exe", "-p", binary, env=env)
            if any(marker not in imports for marker in ("__asan_report_store", "__ubsan_handle_")):
                raise SystemExit(f"Missing sanitizer instrumentation in {binary}")
        run(binary, env=env, log=f"{name}-san.log")
        report[name] = "passed"
    report["flags"] = flags
    return report


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--c-only", action="store_true")
    group.add_argument("--rust-only", action="store_true")
    parser.add_argument("--quick", action="store_true",
                        help="run three heavy reference tests natively, interpret the rest on both layouts")
    args = parser.parse_args()
    if args.quick and args.c_only:
        parser.error("--quick only applies to Rust checks")
    OUT.mkdir(exist_ok=True, parents=True)
    os.environ["SSRTOS_SDK"] = str(ROOT)
    dest = OUT / ("memory-c.json" if args.c_only else "memory-rust.json" if args.rust_only else "memory.json")
    if args.quick:
        dest = dest.with_stem(dest.stem + "-quick")
    dest.unlink(missing_ok=True)
    report = {"scope": "Host checks only. No MCU MMIO, exception handlers or DMA.",
              "quick": args.quick}
    if not args.rust_only:
        report["sanitizers"] = c_checks()
    if not args.c_only:
        report["miri"] = rust_checks(args.quick)
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(dest)


if __name__ == "__main__":
    main()
