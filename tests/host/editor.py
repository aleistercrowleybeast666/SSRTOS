"""Exercise the public JSON contract used by both editors. No hardware I/O."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CLI = Path(os.environ.get("SSRTOS_CLI", ROOT/"target/debug/ss"))
IOC = ROOT/"tests/host/fixtures/reference.ioc"
SVD = IOC.with_suffix(".svd")

def run(*args, data=None, error=None):
    # Tests intentionally share the checkout. Standalone installation and
    # relocation are tested by tests/engineering/independent_sdk.py.
    if args and args[0]=="new" and not {"--shared-sdk","--embed-sdk"}.intersection(args):
        args=(*args,"--shared-sdk")
    payload = None if data is None else json.dumps(data, ensure_ascii=False).encode()
    out = subprocess.run([CLI, *args, "--json"], input=payload, capture_output=True, timeout=90)
    try:
        reply = json.loads(out.stdout)
    except ValueError:
        raise AssertionError((args, out.returncode, out.stdout, out.stderr))
    if error is None:
        assert not out.returncode and reply["ok"], (args, reply, out.stderr)
        return reply["data"]
    assert out.returncode != 0 and reply.get("code") == error and not reply["ok"], (args, reply)
    return reply

def edit(project):
    run("new", project, "components")
    run("new", project, error="SS012")
    state = run("editor", project)
    assert state["model"] == run("validate", project)
    raw = copy.deepcopy(state["raw"])
    raw["system"] = "# 保留我的说明\n"+raw["system"]
    request = dict(raw=raw, revision=state["revision"])
    draft = run("draft", project, data=request)
    assert run("editor", project) == state
    change = dict(model=draft["model"], base=raw, revision=state["revision"])
    thread = change["model"]["system"]["apps"][0]["threads"][0]
    thread["priority"] = 33
    bad = run("save", project, data=change, error="SS312")["diagnostic"]
    assert bad["line"] and bad["column"] and bad["field"].endswith(".priority")
    assert run("editor", project) == state
    thread["priority"] = 7
    change["model"]["hardware"]["board"] = "测试板 01"
    change["model"]["system"]["connections"][0]["max_age_ticks"] = 90
    saved = run("save", project, data=change)
    assert saved["model"] == run("validate", project)
    assert "保留我的说明" in saved["raw"]["system"]
    assert set(saved["saved"]) == {"hardware.toml", "system.toml"}
    assert Path(saved["backup"],"system.toml").read_bytes().decode() == state["raw"]["system"]
    run("save", project, data=change, error="SS023")
    unchanged = run("save", project, data=dict(raw=saved["raw"], revision=saved["revision"]))
    assert unchanged["saved"] == []
    system = project/"system.toml"
    system.write_text("[bad",encoding="utf-8")
    broken = run("editor", project)
    assert "model" not in broken and broken["diagnostic"]["line"] == 1
    run("save", project, data=dict(raw=saved["raw"], revision=broken["revision"]))
    current = run("editor", project)
    apps = current["model"]["system"]["apps"]
    for name, ext, entry in [("third", "c", "Third_Run"), ("fourth", "rs", "fourth_main")]:
        new = copy.deepcopy(apps[0])
        new.update(name=name, sources=[name+"."+ext], ports=[])
        new["threads"][0].update(entry=entry, priority=11)
        apps.append(new)
    run("save", project, data=dict(model=current["model"], revision=current["revision"]))
    assert len(run("scaffold", project)["preview"]) == 2 and not (project/"third.c").exists()
    assert run("scaffold", project, "--apply")["created"] == ["third.c","fourth.rs"]
    assert not run("scaffold", project, "--apply")["created"]
    print("PASS editor, shared validation, comments, atomic replacement, backup, stale revisions and syntax recovery",flush=True)

def migration(project):
    run("new", project)
    hw = project/"hardware.toml"
    system = project/"system.toml"
    hw.write_text(hw.read_text().replace("version = 1","schema_version = 0").replace("ram_bytes = 131072","ram_kib = 128"),encoding="utf-8")
    system.write_text(system.read_text().replace("version = 1","version = 0").replace("stack_bytes = 768","stack_words = 192"),encoding="utf-8")
    before = system.read_bytes()
    assert run("migrate", project)["changed"] and before == system.read_bytes()
    run("migrate", project, "--apply")
    assert not run("migrate", project)["changed"]
    p = run("validate", project)
    assert p["hardware"]["ram_bytes"] == 131072 and p["system"]["apps"][0]["threads"][0]["stack_bytes"] == 768
    print("PASS migration preview, conversion, units, idempotence",flush=True)

def wizard(parent):
    project = parent/"port"
    p = run("port","new",project)
    assert Path(p["output"],"required.rs").is_file()
    hw = project/"hardware.toml"
    before = hw.read_bytes()
    candidate = run("import-ioc", IOC, project)
    assert candidate["can_apply"] and not candidate["applied"] and before == hw.read_bytes()
    assert any("SysTick" in w for w in candidate["warnings"])
    assert any(n["key"] == "Unsupported.Custom" for n in candidate["unknown"])
    assert candidate["hardware"]["cpu_hz"] == 16000000
    assert all(d["settings"]["init"] == 0 for d in candidate["hardware"]["devices"])
    assert candidate["hardware"]["external"]["ioc.dma.USART2"] == "DMA1_Stream6_Channel4"
    duplicate = parent/"conflict.ioc"
    duplicate.write_text(IOC.read_text()+"\nPA13.Signal=GPIO_Output\n",encoding="utf-8")
    run("import-ioc",duplicate,project,"--apply",error="SS611")
    assert before == hw.read_bytes()
    result = run("import-ioc", IOC, project, "--enable", "USART2", "--apply")
    assert result["applied"]
    devices = run("configure", project)["hardware"]["devices"]
    uart = next(d for d in devices if d["name"] == "USART2")
    assert uart["dma"] == "DMA1_Stream6_Channel4" and uart["irq"] == 38 and uart["settings"]["init"] == 1
    assert run("port","check",project,"--svd",SVD)["configuration_valid"]
    bad = parent/"wrong.svd"
    bad.write_text(SVD.read_text().replace("38</value>","39</value>"),encoding="utf-8")
    run("port","check",project,"--svd",bad,error="SS632")
    assert run("port","inspect",project,"--svd",bad)["differences"]
    run("port","generate",project)
    assert run("port","report",project)["hardware_status"] == "UNKNOWN"
    new = parent/"other"
    p = run("port","new",new,"--level","arch","--mcu","Future32")
    assert p["inspection"]["missing"] and not p["inspection"]["configuration_valid"]
    run("port","check",new,error="SS202")
    run("generate",new,error="SS202")
    for action in ("flash","monitor","debug"):
        assert run(action,project)["dry_run"]
    run("monitor",project,"--send","test\nsecond",error="SS724")
    run("flash",project,"--exec",error="SS003")
    print("PASS guarded IOC import, reserved IRQ, DMA, SVD mismatch, unimplemented architecture and dry-run bench",flush=True)

def main():
    assert run("doctor","--strict")["standard_ready"]
    assert run("catalog")["schema"]["system"]["properties"]["apps"]
    with tempfile.TemporaryDirectory(prefix="ss editor ") as tmp:
        parent=Path(tmp)
        for name in ['aux', 'CoM7.txt','lpt1.rs','PRN.control','channel.']:
            run('new',parent/name, 'minimal',error='SS014')
        assert list(parent.iterdir())==[]
        project=parent/"control path"
        edit(project)
        migration(parent/"v0")
        wizard(parent)
        run("generate",project)
        assert run("build",project)["status"] == "STANDARD"
        assert run("verify",project)["image"] == "IMAGE_CONSISTENT"
        run("build",project,"--skip-validation",error="SS003")
        test=run("port","test",project)
        guest = test["simulation"]["simulation"]
        assert "RESULT 0 FAULTS 0" in guest and all(f"THREAD {i} " in guest for i in range(4)), guest
        smoke = run("port", "test", parent/"v0")["simulation"]["simulation"]
        assert "TICKS 3" in smoke, smoke
        assert run("report",project,"--simulation")["simulation"]
        run("clean",project)
        assert (project/".ss/backups").is_dir()
        assert not (project/".ss/build").exists()
        suspect = project/".ss/build"
        suspect.mkdir()
        (suspect/"manual.txt").write_text("unmanaged")
        run("clean",project,error="SS501")
        assert (suspect/"manual.txt").read_text()=="unmanaged"
    print("PASS GUI-edited project compiled and verified, QEMU/GDB self-test and smoke, managed clean",flush=True)

if __name__=="__main__":
    main()
