"""Check that help is available before a project or any hardware exists."""
import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

EXPECTED = {
    "studio", "toolchain list", "toolchain install", "sdk register", "sdk list", "sdk remove", "sdk upgrade", "sdk status", "sdk rollback",
    "assess", "vendor", "clock solve", "clock check", "stm32 modes", "stm32 list", "stm32 inspect", "stm32 generate", "stm32 select", "stm32 headers",
    "new", "catalog", "platform", "doctor", "version", "help", "configure", "validate",
    "source", "entry", "editor", "draft", "save", "scaffold", "migrate", "generate", "build",
    "test", "analyze", "verify", "report", "impact", "realtime", "clean", "import-ioc",
    "driver list", "driver add", "port new", "port inspect", "port generate", "port check",
    "port test", "port report", "flash", "debug", "identify", "observe", "inspect", "cycles", "monitor",
}


def check(cli):
    with tempfile.TemporaryDirectory(prefix="ss-cli-help-") as work:
        folder = Path(work)
        env = {**os.environ, "SSRTOS_SDK": str(folder / "not installed")}
        def ask(*words, expected=None):
            run = subprocess.run([cli, *words, "--json"], cwd=folder, env=env, timeout=15,
                                 stdin=subprocess.DEVNULL, capture_output=True)
            reply = json.loads(run.stdout)
            assert not run.stderr, (words, run.stderr)
            if expected:
                assert run.returncode and not reply["ok"] and reply["code"] == expected, reply
                return
            assert not run.returncode and reply["ok"], (words, reply)
            return reply["data"]

        index = ask()
        assert ask("-h") == ask("--help") == ask("help") == index
        commands = index["commands"]
        assert len(commands) == len(set(commands)) and set(commands) == EXPECTED, set(commands) ^ EXPECTED
        for name in commands:
            words = name.split()
            detail = ask("help", *words)
            assert detail == ask(*words, "-h") == ask(*words, "--help")
            assert detail["command"] == name and name in index["usage"]
            assert detail["usage"].startswith("ss " + name + " ") and "--json" in detail["usage"]
            if name in ("identify", "flash", "monitor", "observe", "inspect", "debug", "cycles"):
                assert "--execute --confirm" in detail["usage"]
        for category in ("driver", "port", "stm32", "clock", "sdk", "toolchain"):
            assert ask(category, "--help") == ask("help", category)
            for name in commands:
                if name.startswith(category + " "):
                    assert "ss " + name in ask(category, "-h")["usage"]
        assert "--read" in ask("source", "--help")["usage"] and "--edit" in ask("source", "-h")["usage"]
        assert "--review" in ask("import-ioc", "--help")["usage"]
        assert "--mcu" in ask("platform", "--help")["usage"]
        target = ask("stm32", "modes", "--help")["usage"]
        for option in ("--filter", "--class", "unavailable", "standard_only",
                       "protected_capable", "protected_board_verified"):
            assert option in target, option
        assert "job_trace" in ask("help", "cycles")["usage"]
        assert "--require-latency" in ask("realtime", "--help")["usage"]
        ask("help", "unknown", expected="SS002")
        ask("port", "bad", "--help", expected="SS002")
        ask("new", "Demo", "--help", expected="SS003")
        assert not any(folder.iterdir())
        ask("catalog", expected="SS001")
        source = cli if cli.is_file() else cli.with_suffix(".exe")
        # Outside the distribution the executable cannot fall back to
        # the SDK on the machine where it was compiled.
        cli = folder / source.name
        shutil.copy2(source, cli)
        env.pop("SSRTOS_SDK")
        if not any((p / "arch/arm/entry.S").is_file() for p in folder.parents):
            ask("catalog", expected="SS001")
        env["SSRTOS_SDK"] = str(ROOT)
        assert ask("catalog")["templates"]
        print("PASS", len(commands), "CLI command references, aliases, no project or SDK access")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "target/debug/ss")
    check(parser.parse_args().cli.resolve())
