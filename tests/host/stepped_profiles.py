"""Exercise both approved F407 stepped profiles. Never pass --execute or open a probe."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"tests/hardware"))
import prepare
import runner


def reject(call, *args):
    try:
        call(*args)
    except ValueError:
        return 1
    raise AssertionError("unexpected bench acceptance")


def check_cli(path, ok):
    result = subprocess.run([os.environ.get("SSRTOS_CLI", "ss"), "flash", path,
                             "--adapter", "cmsis-dap", "--json"],
                            env=dict(os.environ, SSRTOS_SDK=str(ROOT), SSRTOS_PROJECT_MODE="shared"),
                            cwd=ROOT, capture_output=True, timeout=45)
    record = json.loads(result.stdout)
    if ok:
        assert result.returncode == 0 and record["data"]["dry_run"] is True
    else:
        assert result.returncode != 0 and record["code"] == "SS730"


def main():
    if not __debug__:
        raise SystemExit("enable test assertions")
    rejected = 0
    with TemporaryDirectory() as tmp:
        for board in ("f407ve", "g474rc", "h743zi"):
            path = prepare.prepare(board, "stepped", Path(tmp).resolve())
            system_file = path / "system.toml"
            hw = tomllib.loads((path/"hardware.toml").read_text("utf8"))
            source = system_file.read_text("utf8")
            runner.validate_guard_plan(hw, tomllib.loads(source))
            check_cli(path, True)
            assert source.count("flash_bytes = 8192") == 2
            changed = source.replace("flash_bytes = 8192", "flash_bytes = 4096")
            system_file.write_text(changed, encoding="utf8")
            check_cli(path, board == "f407ve")
            plan = tomllib.loads(changed)
            if board != "f407ve":
                rejected += reject(runner.validate_guard_plan, hw, plan)
                continue
            runner.validate_guard_plan(hw, plan)
            for i in (0, 1):
                for size in (0, 2048, 4096.0, 8192, 16384):
                    other = deepcopy(plan)
                    other["apps"][i]["flash_bytes"] = size
                    rejected += reject(runner.validate_guard_plan, hw, other)
            for key in ("mpu", "recovery", "enforce_permissions"):
                other = deepcopy(plan)
                other["kernel"][key] = False
                rejected += reject(runner.validate_guard_plan, hw, other)
            for key, value in (("lean", False), ("impact", False), ("lto", True), ("opt", "2")):
                other = deepcopy(plan)
                other["build"][key] = value
                rejected += reject(runner.validate_guard_plan, hw, other)
            for key, value in (("flash_bytes", 262144), ("pins", ["PA2"]), ("devices", [])):
                rejected += reject(runner.validate_guard_plan, dict(hw, **{key: value}), plan)
            tampered = deepcopy(hw)
            tampered["devices"][0]["settings"]["internal_test"] = 0
            rejected += reject(runner.validate_guard_plan, tampered, plan)
            system_file.write_text(changed.replace("flash_bytes = 4096", "flash_bytes = 2048", 1), encoding="utf8")
            check_cli(path, False)
    print("PASS stepped profiles, 7 dry plans and", rejected, "negative controls")


if __name__ == "__main__":
    main()
