"""Offline Windows kit. Check every listed MCU and create its eligible shared-SDK starters.

All projects are disposable. This is a CLI/configuration check, not a compiler or board run.
Requires an unpacked and verified Windows engineering preview. No firmware tool on PATH.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import tomllib


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def command(sdk, work):
    cli = sdk / "dist/ss.exe"
    allowed = {"COMSPEC", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "PATHEXT"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(SSRTOS_SDK=str(sdk), STM32CUBEMX_DB=str(work / "absent"),
               PATH=str(Path(os.environ["SystemRoot"]) / "System32"),
               LOCALAPPDATA=str(work / "local"), APPDATA=str(work / "roaming"))

    def call(*args):
        p = subprocess.run([cli, *args, "--json"], cwd=work, capture_output=True, timeout=60, env=env)
        output = json.loads(p.stdout)
        assert p.returncode == 0 and output["ok"] is True, (args[0], p.returncode, output.get("code"))
        return output["data"]
    return call


def check_report(info, row):
    assert info["part"] == row["part"] and info["classification"] == row["classification"]
    assert info["automatic_fallback"] is False
    assert info["physical"]["status"] == info["artifact"]["status"] == "UNKNOWN"
    assert info["protected_evidence"]["status"] != "PASS"
    if row["classification"]["protected_possible"]:
        assert info["protected"]["adapter"] and info["budget_timer"] == row["budget_timer"]
        assert info["protected_starter"]["secondary_condition"] == row["secondary_condition"]
        assert info["protected_starter"]["restriction"] is None
        expected = "native" if row["native"] and row["cpu"] != "cortex-m0plus" else "reset_cpu_mpu_compare"
        assert info["protected_scope"] == expected


def start(call, folder, row, mode, tpl):
    name = row["part"]
    with TemporaryDirectory(dir=folder) as temp:
        p = Path(temp) / "Demo"
        new = call("new", p, tpl, "--mcu", name, "--shared-sdk")
        assert new["created"] and new["mcu"] == name and new["mode"] == mode and new["template"] == tpl
        info = call("assess", p)
        check_report(info, row)
        check = info[mode.lower()]
        assert info["mode"] == mode and check["configured"] and check["configuration"] == "PASS"
        hw = tomllib.loads((p / "hardware.toml").read_text("utf8"))
        sys = tomllib.loads((p / "system.toml").read_text("utf8"))
        assert sys["mode"] == mode and hw["mcu"] == name and hw["cpu_hz"] == row["clock_hz"]
        assert not hw.get("devices") and not hw.get("vendor") and not info.get("devices")
        assert hw["flash_bytes"] <= row["code_bytes"] and hw["ram_bytes"] <= row["ram_bytes"]
        if not row["native"]:
            assert hw["target"]["source"] == "cubemx"
        if mode == "Protected":
            assert sys["build"]["opt"] == "0" and not sys["build"]["lto"]
            assert sys["build"]["lean"] and sys["build"]["impact"]
            assert all(sys["kernel"][name] for name in ("mpu", "recovery", "enforce_permissions"))
        return [name, mode, tpl, digest(p / "hardware.toml"), digest(p / "system.toml")]


def sweep(sdk, work, dot):
    call = command(sdk, work)
    stock = call("stm32", "modes")
    rows = stock["matches"]
    assert stock["source"] == "embedded" and len({r["part"] for r in rows}) == stock["count"] == len(rows)
    classes, counts, templates = Counter(), Counter(), Counter()
    identities = hashlib.sha256()
    failures = []
    for index, row in enumerate(rows, 1):
        name = row["part"]
        c = row["classification"]
        try:
            check_report(call("assess", "--mcu", name), row)
            classes[c["key"]] += 1
            for mode, tpl in [("Standard", "minimal" if c["standard_possible"] else None),
                              ("Protected", c["protected_template"])]:
                if tpl:
                    summary = start(call, work, row, mode, tpl)
                    identities.update((json.dumps(summary, separators=(",", ":")) + "\n").encode())
                    counts[mode] += 1
                    templates[tpl] += 1
        except Exception as exc:
            print("FAIL", name, type(exc).__name__, str(exc)[:180], flush=True)
            failures.append(name)
            if len(failures) >= 10:
                break
        if index % dot == 0 or index == len(rows):
            print(index, name, dict(counts), flush=True)
    assert not failures, failures
    assert classes == stock["totals"]
    assert counts["Protected"] == classes["protected_board_verified"] + classes["protected_capable"]
    assert counts["Standard"] == len(rows) - classes["unavailable"]
    return dict(database=stock["database"], totals=classes, created=counts, templates=templates,
                source=stock["source"], ordered_project_digest=identities.hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not __debug__ or os.name != "nt":
        raise SystemExit("Use Windows Python with assertions enabled")
    sdk = args.sdk.resolve(strict=True)
    assert not args.out or not args.out.exists()
    manifest = json.loads((sdk / "manifest.json").read_bytes())
    exe = digest(sdk / "dist/ss.exe")
    assert manifest["files"]["dist/ss.exe"]["sha256"] == exe
    with TemporaryDirectory(prefix="离线 工程 ") as temp:
        receipt = sweep(sdk, Path(temp), 100)
    receipt.update(schema=1, git=manifest["git"], cli=exe, test=digest(Path(__file__)),
                   physical="NOT RUN", status="PASS",
                   scope="Unpacked CLI, no Python command or CubeMX database on lookup path. "
                         "Shared SDK creation and re-open only. No build or hardware verdict.")
    print("PASS", receipt["totals"], receipt["created"], receipt["templates"])
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(receipt, stream, sort_keys=True, indent=2)
            stream.write("\n")


if __name__ == "__main__":
    main()
