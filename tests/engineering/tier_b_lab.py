"""Shared offline CubeMX test runner. Result files contain no local vendor inputs or paths."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/"tools/stm32"))
import inventory

if not __debug__:
    raise RuntimeError("These checks require Python assertions")
CLI = Path(os.environ.get("SSRTOS_CLI", ROOT/("target/debug/ss.exe" if os.name=="nt" else "target/debug/ss")))
DB = inventory.db_path()


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def run_ss(args, expect_ok=True):
    env = dict(os.environ, SSRTOS_SDK=str(ROOT), STM32CUBEMX_DB=str(DB))
    p = subprocess.run([CLI, *args, "--json"], cwd=ROOT, env=env, capture_output=True, timeout=400)
    try:
        response = json.loads(p.stdout)
    except ValueError as error:
        raise AssertionError((args[0], p.returncode, p.stderr[-240:])) from error
    assert (p.returncode==0) == expect_ok and response.get("ok") is expect_ok, (args[0], response)
    return response["data"] if expect_ok else response


def evidence(project, built, verified):
    hw = tomllib.loads((project/"hardware.toml").read_text("utf8"))
    t = hw["target"]
    assert built["mode"] == "Standard" and verified["verification"]["status"]=="PASS"
    assert verified["image"] == built["image"] == "IMAGE_CONSISTENT"
    for ext in ("elf", "bin"):
        assert verified[ext+"_sha256"] == sha(project/".ss/build"/("firmware."+ext))
    row = dict(mcu=hw["mcu"], family=t["family"], cpu=t["cpu"], fpu=t.get("fpu"),
               mode=built["mode"], source=t["source"], profile=t["profile_sha256"],
               irq=t["irq_count"], reset_hz=t["reset_clock_hz"], ram_base=t["ram_base"],
               ram_limit=t["ram_max_bytes"], ram=built["ram_reserved"], flash=built["flash_programmed"],
               elf=verified["elf_sha256"], binary=verified["bin_sha256"], status="PASS")
    if "vendor" in hw:
        row["controllers"] = hw["vendor"]["backends"]
        row["header"] = t["header_sha256"]
        folder = project/Path(hw["vendor"]["includes"][0]).parent
        row["snapshot"] = sha(folder/"manifest.json")
        assert row["snapshot"].startswith(folder.name)
    return row


def save(file, script, data):
    if not file:
        return
    index = inventory.summary(DB, inventory.products(DB))
    verifier = CLI.with_name("ss-verify"+CLI.suffix)
    payload = dict(schema=1, scope="host metadata, ARM cross-build and ELF checks only",
                   physical="NOT RUN", cli=sha(CLI), verifier=sha(verifier), test=sha(Path(script)),
                   db={k:index[k] for k in ("version", "count", "sha256")}, **data)
    with file.open("x", encoding="utf8", newline="\n") as out:
        json.dump(payload, out, sort_keys=True, indent=2)
        out.write("\n")
