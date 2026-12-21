"""Build private copies for normal UART QEMU and image checks, without a probe or console cable."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from baseline import DEFAULT, ROOT, accept, replay, require

PROFILES = (("shell", "build"), ("rust_console", "build"), ("comprehensive", "build"),
            ("protected_records", "simulation"))
TESTS = (("tests/simulation/uart_shell.py",), ("tests/simulation/uart_shell.py", "--rust"),
         ("tests/simulation/uart_loop.py",), ("tests/host/image_check.py",),
         ("tests/host/record_ports.py", "--elf"))


def run(output):
    rows = []
    artifacts = []
    tools = {name: Path(accept.tool(name)).resolve(strict=True) for name in ("ss", "ss-verify")}
    env = dict(os.environ, SSRTOS_SDK=str(ROOT), SSRTOS_CLI=str(tools["ss"]),
               SSRTOS_VERIFIER=str(tools["ss-verify"]))
    with tempfile.TemporaryDirectory(prefix="ss-apps-") as folder:
        work = Path(folder)
        source = {}

        def scratch(path):
            parent = work / path
            parent.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, parent)
            source[path.as_posix()] = sha256(parent.read_bytes()).hexdigest()

        def check(name, *args):
            result = subprocess.run(args, env=env, cwd=work, capture_output=True, timeout=450)
            if result.returncode:
                sys.stderr.buffer.write((result.stdout + result.stderr)[-1500:])
                raise ValueError("failed " + name)
            texts = [s for s in result.stdout.decode("utf8").splitlines() if s.startswith("PASS")]
            require(all(":\\" not in s and str(work) not in s for s in texts), "local output path")
            rows.append(dict(test=name, exit_code=result.returncode, status="PASS", assertions=texts,
                             stdout=sha256(result.stdout).hexdigest(), stderr=sha256(result.stderr).hexdigest()))
            print("PASS", name, *texts, flush=True)
            return result.stdout

        for path in [Path(cmd[0]) for cmd in TESTS] + [Path("tests/host/editor.py"), Path("tests/host/shell_bounds.c")]:
            scratch(path)
        for path in (ROOT / "tests/hardware").glob("*.py"):
            scratch(path.relative_to(ROOT))
        # image_check.py locates the verifier relative to its private project root.
        verifier = tools["ss-verify"]
        (work / "target/debug").mkdir(parents=True)
        shutil.copyfile(verifier, work / "target/debug" / verifier.name)
        for name, mode in PROFILES:
            project = work / "examples" / name
            shutil.copytree(ROOT / "examples" / name, project, ignore=shutil.ignore_patterns(".ss"))
            action = "build" if mode == "build" else "test"
            check(action + " " + name, tools["ss"], action, project, "--json")
            flags = ["--simulation"] if mode == "simulation" else []
            report = json.loads(check("verify " + name, tools["ss"], "verify", project, *flags, "--json"))
            info = report["data"]
            digest = sha256((project / ".ss" / mode / "firmware.elf").read_bytes()).hexdigest()
            require(report["ok"] and info["verification"]["status"] == "PASS"
                    and info["elf_sha256"] == digest, "inconsistent " + name)
            artifacts.append(dict(example=name, output=mode, elf_sha256=digest))
        check("compile shell parser", "gcc", "-std=c11", "-Wall", "-Wextra", "-Werror",
              "-I" + str(ROOT / "sdk/c/include"), "-Iexamples/shell/.ss/build/app_0",
              "tests/host/shell_bounds.c", ROOT / "sdk/c/src/ss_shell.c", "-o", "shell-bounds.exe")
        check("shell parser bounds", work / "shell-bounds.exe")
        for argv in TESTS:
            check(" ".join(argv), sys.executable, *argv)
        source["tests/acceptance/application_suite.py"] = sha256(Path(__file__).read_bytes()).hexdigest()
        record = dict(schema="ssrtos-applications-v1", tests=rows, images=artifacts, inputs=source, hardware="N/A")
        if output:
            with output.open("x", encoding="utf8", newline="\n") as f:
                json.dump(record, f, sort_keys=True, indent=2)
                f.write("\n")


def verify(record, templates):
    require(record["schema"] == "ssrtos-applications-v1" and record["hardware"] == "N/A", "bad suite")
    require([(r["example"], r["output"]) for r in record["images"]] == list(PROFILES),
            "incomplete application list")
    names = [step + " " + name for name, mode in PROFILES
             for step in (("test" if mode == "simulation" else "build"), "verify")]
    names += ["compile shell parser", "shell parser bounds", *(" ".join(argv) for argv in TESTS)]
    require([r["test"] for r in record["tests"]] == names, "incomplete application suite")
    for row in record["tests"]:
        require(row["status"] == "PASS" and row["exit_code"] == 0
                and replay.digest(row["stdout"]) and replay.digest(row["stderr"]), "unverified application step")
    for row in record["images"]:
        require(any(all(item[k] == v for k, v in row.items()) for item in templates), "different ELF " + row["example"])
    import baseline
    baseline.file_map(ROOT, record["inputs"], "application checks")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--current", action="store_true", help="check against current template builds")
    ap.add_argument("--check", action="store_true", help="compare saved metadata to the STM32 example table")
    args = ap.parse_args()
    if not __debug__ or (args.output and (args.output.exists() or args.check)):
        ap.error("enable assertions and choose a new output file")
    if args.current and not args.check:
        ap.error("--current requires --check")
    if args.check:
        if args.current:
            verify(replay.read(DEFAULT.parent / "applications-current.json"),
                   replay.read(DEFAULT.parent / "engineering-host.json")["STM32"])
        else:
            verify(replay.read(DEFAULT.parent / "applications.json"), replay.read(DEFAULT.parent / "STM32.json"))
        print("PASS application records, no new QEMU run")
    else:
        run(args.output)
