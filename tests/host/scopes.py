"""Exercise the two modes and the three scopes without connecting a board."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import sys
from editor import ROOT, run

sys.path.insert(0, str(ROOT / "tests/hardware"))
import prepare


def checks(assessment):
    assert assessment["status"] == assessment["scopes"]["artifact"] == "PASS"
    assert assessment["scope"] == "artifact"
    items = assessment["checks"]
    assert all(i["status"] in ("PASS", "FAIL", "UNKNOWN", "N/A") for i in items)
    assert len({c["id"] for c in items}) == len(items)
    return {c["id"]: c["status"] for c in items}


def mismatch(p, folder):
    # Even if the previous success and the digest files have been edited
    # together, verify must derive the assessment from current inputs.
    report = folder / "report.json"
    manifest = folder / "evidence.json"
    seal = folder / ".complete"
    data = json.loads(report.read_bytes())
    data["verification"]["scopes"]["platform"] = "PASS"
    report.write_bytes(json.dumps(data).encode())
    inventory = json.loads(manifest.read_bytes())
    inventory["files"]["report.json"] = hashlib.sha256(report.read_bytes()).hexdigest()
    manifest.write_bytes(json.dumps(inventory).encode())
    seal.write_text(hashlib.sha256(manifest.read_bytes()).hexdigest(), encoding="ascii")
    assert run("verify", p, error="SS456")["verification"]["status"] == "FAIL"


def exercise(board, tmp):
    for case in ("core", "lifecycle"):
        p = prepare.prepare(board, case, tmp)
        mode = "Protected" if case == "lifecycle" else "Standard"
        assert run("verify", p, error="SS452")["verification"]["status"] == "UNKNOWN"
        made = run("build", p)
        replay = run("verify", p)
        report = run("report", p)
        folder = p / ".ss/build"
        assert made["mode"] == replay["mode"] == report["image"]["mode"] == mode
        assert made["verification"] == report["verification"] == replay["verification"]
        states = checks(made["verification"])
        assert states["image"] == states["configuration"] == states["impact"] == "PASS"
        assert states["simulation"] == "N/A" and states["hardware"] == "UNKNOWN"
        assert states["protected_policy"] == ("PASS" if case == "lifecycle" else "N/A")
        plan = run("flash", p, "--adapter", "cmsis-dap")
        assert plan["dry_run"] and Path(plan["cwd"]).resolve() == folder.resolve()
        assert run("flash", p, "--execute", error="SS712")["verification"]["status"] == "FAIL"
        if mode == "Protected":
            assert states["partitions"] == states["lean"] == "PASS"
            assert states["declared_supply"] == states["job_deadlines"] == "UNKNOWN"
            assert b"PROTECTED\0" in (folder / "firmware.bin").read_bytes()
            assert made["verification"]["scopes"]["platform"] == "UNKNOWN"
            mismatch(p, folder)
        print("PASS", board, case, mode, "scoped evidence, mode, build, verify, flash plan", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    with TemporaryDirectory(prefix="scope-") as base:
        exercise("f407ve", Path(base).resolve())
