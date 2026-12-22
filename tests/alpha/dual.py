"""Generate ordinary projects or isolated fault fixtures. No probe access."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import alpha_support as c

CASES = ("normal", "exception", "budget", "removed", "rust")
TEMPLATE = c.ROOT / "examples/dual_storage"


def make(folder, board="f407ve", case="normal"):
    if case not in CASES or board not in c.BOARDS:
        raise ValueError("unsupported fixture")
    shutil.copytree(TEMPLATE, folder, ignore=shutil.ignore_patterns(".ss", "*.md"))
    part, pins, mhz, _, ram = c.prepare.BOARDS[board]
    hw = (folder / "hardware.toml").read_text("utf8")
    hw = hw.replace("STM32F407VET6", part).replace("LQFP100", f"LQFP{pins}")
    hw = hw.replace("16000000", str(mhz * 10**6)).replace("ram_bytes = 131072", f"ram_bytes = {ram*1024}")
    (folder / "hardware.toml").write_text(hw, "utf8", newline="\n")

    def change(name, before, after):
        path = folder / name
        value = path.read_text("utf8")
        c.require(value.count(before) == 1, "fixture drift: " + before)
        path.write_text(value.replace(before, after), "utf8", newline="\n")

    if case == "normal":
        return
    if case == "rust":
        change("system.toml", 'sources = ["card.c"]\nrt_class = "SoftRt"\nflash_bytes = 8192',
               'sources = ["card.rs"]\nrt_class = "SoftRt"\nflash_bytes = 16384')
        (folder / "card.c").unlink()
        shutil.copyfile(c.HERE / "store_card.rs", folder / "card.rs")
        return
    if case == "removed":
        change("card.c", "void Card_Run", """static SsStorageResult Card_Transfer(void *context,
    SsStoragePhase phase, const SsStorageOp *op, uint8_t *output)
{
    if (ss_kernel_time_now() >= 120u && ss_kernel_time_now() < 300u)
    {
        return SS_STORAGE_OFFLINE;
    }
    return ss_service_storage_memory_step(context, phase, op, output);
}

void Card_Run""")
        change("card.c", "ss_service_storage_memory_step, &volume", "Card_Transfer, &volume")
        goal = "success == 19u && errors == 3u && stored.value == 23u && faults.submitted == 0u"
    else:
        change("card.c", '#include "ss_kernel.h"', '#include "ss_kernel.h"\n#include "ss_protection.h"')
        if case == "exception":
            change("system.toml", "expected_faults = 0", "expected_faults = 1")
            inject = '__asm__ volatile("udf #0");'
        else:
            # Deliberately exceed one 11-tick thread budget, finite even if enforcement fails.
            inject = """const SsTick now = ss_kernel_time_now();
            while (ss_kernel_time_now() - now < 25u) { __asm__ volatile("nop"); }"""
        change("card.c", "        (void)ss_service_store_advance_try", f"""        SsFault prior;
        if (ss_kernel_time_now() >= 120u && ss_kernel_fault_read(0u, &prior) != SS_OK)
        {{
            {inject}
        }}
        (void)ss_service_store_advance_try""")
        change("control.c", "        Control_Sample(&client,", """        if (round == 7u)
        {
            SsAppStatus status;
            if (ss_app_status(SS_APP_CARD, &status) != SS_OK ||
                status.phase != SS_APP_STOPPED || status.faults != 1u ||
                ss_app_start(SS_APP_CARD) != SS_OK) { ++errors; }
        }
        Control_Sample(&client,""")
        goal = """success >= 13u && errors >= 1u && errors <= 6u &&
                stored.value == UINT32_C(0x01000017) && faults.submitted == 1u"""
    change("control.c", """success == 22u && errors == 0u &&
                stored.value == 23u && faults.submitted == 0u""", goal)


def simulate(project):
    for action, suffix in [("test", []), ("verify", ["--simulation"])]:
        proc = subprocess.run([os.environ.get("SSRTOS_CLI", "ss"), action, project, *suffix, "--json"],
                              capture_output=True, timeout=210)
        if proc.returncode:
            raise RuntimeError((proc.stdout + proc.stderr).decode("utf8", "replace")[-1500:])
        result = json.loads(proc.stdout)["data"]
    out = project / ".ss/simulation"
    c.require(result["verification"]["status"] == "PASS"
              and result["elf_sha256"] == c.digest(out / "firmware.elf"), "artifact mismatch")
    return record(project, c.now())


def record(project, verified):
    out = project / ".ss/simulation"
    e = c.read(out / "evidence.json")
    log = (out / "simulation.log").read_text("utf8").splitlines()
    c.require(log[0].startswith("PASS ") and log[-1].startswith("RESULT 0 FAULTS "), "bad exit")
    c.require(e["inputs"]["project"] == c.files(project), "source drift")
    return {"project": c.files(project), "elf": c.digest(out / "firmware.elf"), "test": "PASS",
            "services": c.digest(out / "services.json"), "verified": verified, "log": log,
            "inputs": c.identity(e["inputs"]), "tools": c.identity(e["toolchain"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--board", choices=c.BOARDS, default=c.BOARDS[0])
    parser.add_argument("--prepare", type=Path, help="create a new project and stop before build")
    parser.add_argument("--out", type=Path, help="new machine-readable QEMU results")
    args = parser.parse_args()
    if args.prepare:
        make(args.prepare, args.board, args.case or "normal")
        sys.exit(0)
    rows = {}
    with tempfile.TemporaryDirectory(prefix="dual-") as tmp:
        for case in ([args.case] if args.case else CASES):
            dest = Path(tmp) / ("dual_" + case)
            make(dest, args.board, case)
            rows[case] = simulate(dest)
            print("PASS QEMU", case, rows[case]["elf"], flush=True)
    if args.out:
        c.write_new(args.out, {"proxy": "netduinoplus2", "board_config": args.board, "runs": rows})
