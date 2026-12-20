"""Offline checks for the fixed C/Rust record example and its SWD decoder.

Run ss test examples/protected_records before --elf. This script does not
start a probe, write firmware or change an existing image.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from editor import ROOT, run
from image_check import alter, execute

sys.path.insert(0, str(ROOT / "tests/hardware"))
import records


def decoder():
    # Synthetic input exercises the decoder only. No board result is written.
    def row(n):
        return [0x53534734, 4, 0, n, 60 * (n - 1) + 40, 1, 7, n,
                6, 1, 1, 1, 260, 0x801c000, 0x20010000, 0x10000, 0, 0xfffffffd,
                4, n, n ^ 0xffffffff, n - 5, n]

    def reject(groups):
        try:
            records.snapshots(groups)
        except ValueError:
            return
        raise AssertionError("bad record snapshot accepted")

    torn = row(26)
    torn[7] = 0
    result, fault = records.snapshots([[row(25)], [torn, row(27)]])
    assert [item["rounds"] for item in result] == [25, 27]
    assert fault == row(25)[8:18]
    reject([[row(25)]])
    reject([[row(25)], [torn]])
    reject([[row(25)], [row(25)]])
    reject([[row(25)], [row(26)[:-1]]])
    reject([[row(25)], [row(28), row(27)]])
    for index in range(records.WORDS):
        bad = row(27)
        bad[index] ^= 1 << 20
        reject([[row(25)], [bad]])
    print("PASS two coherent synthetic groups and 28 record decoder rejections")


def project():
    source = ROOT / "examples/protected_records"
    state = run("editor", source)
    model = state["model"]
    assert model == run("validate", source)
    output = model["system"]["apps"][0]["ports"][0]
    assert (output["message_bytes"], output["schema_version"]) == (64, 3)
    with tempfile.TemporaryDirectory(prefix="ss-record-draft-") as scratch:
        tmp = Path(scratch)
        for name in ("hardware.toml", "system.toml"):
            shutil.copyfile(source / name, tmp / name)
        state = run("editor", tmp)
        request = {"base": state["raw"], "model": model, "revision": state["revision"]}
        saved = run("draft", tmp, data=request)
        assert saved["model"] == model
        output["schema_version"] += 1
        run("draft", tmp, data=request, error="SS320")
    print("PASS custom record model and incompatible editor draft rejection")


def image():
    source = ROOT / "examples/protected_records"
    binary = source / ".ss/simulation"
    verifier = Path(os.environ.get("SSRTOS_VERIFIER", ROOT / "target/debug/ss-verify"))
    report = json.loads((binary / "report.json").read_bytes())
    facts = json.loads((binary / "proof.json").read_bytes())["facts"]
    assert report["simulation_log"].strip().endswith("RESULT 0 FAULTS 1")
    assert facts["RecordLane"] == 4 and facts["RecordArea"] == 1
    with tempfile.TemporaryDirectory(prefix="ss-record-image-") as scratch:
        tmp = Path(scratch)
        for name in ("hardware.toml", "system.toml"):
            shutil.copyfile(source / name, tmp / name)
        out = tmp / ".ss/simulation"
        shutil.copytree(binary, out)
        data = json.loads(execute(verifier, tmp, "simulation"))
        assert data["ram"]["compiler_layout"]["port_fabric"] >= 256
        original = (out / "firmware.elf").read_bytes()
        for index in range(4):
            for delta in (0, 4, 6):
                alter(out, original, "ss_table_RECORD_LAYOUT", 8 * index + delta)
                result = subprocess.run([verifier, tmp, "simulation"], capture_output=True)
                assert result.returncode == 4 and b"record offset, width or version mismatch" in result.stderr, result
    print("PASS fixed record Lean facts, simulation result and 12 independently rejected ELF alterations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", action="store_true")
    args = parser.parse_args()
    decoder()
    project()
    if args.elf:
        image()
