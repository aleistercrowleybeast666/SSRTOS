"""Controlled changes to a private copy, including a path with spaces."""
import hashlib
import json
import incremental_cases as cases
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "target/debug/ss"

def call(action, path, *, fail=None, env=None):
    args = [CLI, action, path, "--json"]
    result = subprocess.run(args, capture_output=True, env=env)
    data = json.loads(result.stdout.decode("utf-8"))
    if fail is not None:
        if result.returncode == 0 or data.get("code") != fail:
            raise AssertionError((action, data, result.stderr))
        return
    if result.returncode != 0 or not data["ok"]:
        raise AssertionError((action, data, result.stderr))
    return data["data"]

def check_review_inputs(path, out):
    config = path / "system.toml"
    original = config.read_bytes()
    try:
        config.write_bytes(original + b"\n[self_test]\nexpected_faults = 1\n")
        change = call("impact", path)
        assert change["review"] == "full" and "system.self_test" in change["global_reasons"], change
        assert not change["evidence_reused"] and change["mandatory_checks"]
    finally:
        config.write_bytes(original)
    # These are internally inconsistent, freshly hashed manifests in a private
    # copy. Hash consistency alone cannot establish completeness or authorship.
    manifest = out / "evidence.json"
    marker = out / ".complete"
    before, complete = manifest.read_bytes(), marker.read_bytes()
    mutations = [
        lambda r: r["images"].pop("filter"),
        lambda r: r["images"].update(clock="0" * 64),
        lambda r: r["files"].pop("app_1/app.elf"),
        lambda r: r["dependencies"].pop("clock"),
        lambda r: r["dependencies"]["source"].pop("project/source.c"),
        lambda r: r["dependencies"]["source"].update({"project/tuning.h": "0" * 64}),
        lambda r: r.update(command_digest="0" * 64),
        lambda r: r.update(toolchain="0" * 64),
        lambda r: r.update(kernel="0" * 64),
        lambda r: r["dependencies"]["source"].pop("project/tuning.h"),
        lambda r: r["dependencies"]["filter"].pop("generated/app_1/config.rs"),
        lambda r: r["files"].pop("user_1_0.d"),
        lambda r: r["project"]["hardware"].update(board="fabricated"),
        lambda r: r.update(simulation=True),
    ]
    try:
        for mutate in mutations:
            data = json.loads(before)
            mutate(data)
            payload = json.dumps(data).encode()
            manifest.write_bytes(payload)
            marker.write_bytes(hashlib.sha256(payload).hexdigest().encode() + b"\n")
            call("verify", path, fail="SS452")
            diff = call("impact", path)
            assert diff["review"] == "full" and not diff["baseline_intact"], diff
            assert not diff["evidence_reused"] and diff["mandatory_checks"]
    finally:
        manifest.write_bytes(before)
        marker.write_bytes(complete)
    print(f"PASS self-test policy and {len(mutations)} component provenance controls", flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="SSRTOS test ") as tmp:
        path=Path(tmp)/"example"
        shutil.copytree(ROOT/"examples/incremental",path,ignore=shutil.ignore_patterns(".ss"))
        out=path/".ss/build"
        call("verify",path,fail="SS452")
        first=call("build",path)
        assert first["impact"]=="full"
        assert first["status"]=="PROTECTED"
        report=call("report",path)
        assert all(row["status"]=="conditional" for row in report["timing"]["rows"])
        assert report["timing"]["schedulability_status"] == "UNKNOWN"
        before=[(out/f"app_{i}/app.bin").read_bytes() for i in range(3)]
        before_elf=[(out/f"app_{i}/app.elf").read_bytes() for i in range(3)]
        layout=(out/"partitions.json").read_bytes()
        assert first["verification"]["status"] == "PASS"
        assert first["verification"]["scopes"]["platform"] == "UNKNOWN"
        print("PASS Protected artifact and separate platform evidence",flush=True)
        check_review_inputs(path, out)
        cases.estimates(call, ROOT, path)
        header=path/"tuning.h"
        header.write_text(header.read_text().replace("STEP 3u","STEP 7u"),encoding="utf-8")
        estimate=call("impact",path)
        assert estimate["direct"]==["source"] and estimate["affected"]==["filter","source"],estimate
        changed_tools=call("impact",path,env=dict(os.environ,CFLAGS="-Os"))
        assert changed_tools["review"]=="full" and "toolchain" in changed_tools["global_reasons"][0]
        cases.no_reuse(changed_tools)
        call("verify",path,fail="SS454")
        second=call("build",path)
        diff=call("impact",path)
        assert second["impact"]=="dependency_closure",diff
        assert diff["changed_component_images"]==["source"],diff
        assert diff["unchanged_component_images"]==["clock","filter"],diff
        assert diff["outside_detected_scope"]==["clock"],diff
        cases.matching(call, path, diff)
        for i in range(3):
            assert ((out/f"app_{i}/app.bin").read_bytes()==before[i])==(i!=0)
            assert ((out/f"app_{i}/app.elf").read_bytes()==before_elf[i])==(i!=0)
        assert (out/"partitions.json").read_bytes()==layout
        checked=call("verify",path)
        assert checked["verification"]["status"] == "PASS" and checked["lean_theorems"]>=38
        print("PASS source header changed, consumer reviewed, unrelated ELF/BIN and partitions identical",flush=True)
        assert len(checked["elf_sha256"]) == 64 and (out/"user_0_0.i").is_file()
        assert checked["impact"] == diff
        cases.tamper(call, path)
        cases.exported(call, path)
        baseline=(out/".complete").read_bytes()
        original_header=header.read_bytes()
        header.write_bytes(b'#define LOCAL_OPT _Pragma("GCC optimize (\\"O3\\")")\nLOCAL_OPT\n'+original_header)
        call("build",path,fail="SS446")
        header.write_bytes(original_header)
        for key,value in [("RUSTFLAGS","-Copt-level=3"),("CFLAGS","-Os"),("CARGO_INCREMENTAL","1")]:
            call("build",path,env=dict(os.environ,**{key:value}),fail="SS441")
        override=path/".cargo/config.toml"
        override.parent.mkdir()
        override.write_text('[build]\nrustflags=["-O"]\n',encoding="utf-8")
        call("build",path,fail="SS441")
        override.unlink()
        assert (out/".complete").read_bytes()==baseline
        config=path/"system.toml"
        original=config.read_text(encoding="utf-8")
        config.write_text(original.replace("budget_ticks = 10","budget_ticks = 11",1),encoding="utf-8")
        assert call("impact",path)["review"]=="full"
        config.write_text(original.replace('opt = "0"','opt = "2"'),encoding="utf-8")
        call("build",path,fail="SS401")
        config.write_text(original,encoding="utf-8")
        print("PASS environment, Cargo and O0 gates; prior successful artifact preserved",flush=True)
        (out/"commands.json").write_text("[]",encoding="utf-8")
        call("verify",path,fail="SS452")
        assert call("impact",path)["review"]=="full"
        rebuilt=call("build",path)
        assert rebuilt["impact"]=="full"
        assert call("verify",path)["bin_sha256"]==checked["bin_sha256"]
        print("PASS damaged evidence forces full review and reproducible rebuild",flush=True)

if __name__=="__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    main()
