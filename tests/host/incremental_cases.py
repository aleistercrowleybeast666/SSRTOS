"""Additional black-box checks for tests/host/incremental.py.

Every mutation is confined to the caller's private copy of the example.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import shutil


@contextmanager
def restore(*files):
    original = [p.read_bytes() for p in files]
    try:
        yield
    finally:
        for path, data in zip(files, original):
            path.write_bytes(data)


def no_reuse(result):
    assert not result["evidence_reused"] and not result["reuse"]["reused"]
    assert result["reuse"]["records"] == []
    assert "Lean model and configuration" in result["mandatory_checks"]
    assert "Protected toolchain and command policy" in result["mandatory_checks"]


def estimates(call, root, project):
    system, hardware = project / "system.toml", project / "hardware.toml"
    base = system.read_text(encoding="utf-8")
    hw = hardware.read_text(encoding="utf-8")

    def change(text, target=hw):
        system.write_text(text, encoding="utf-8")
        hardware.write_text(target, encoding="utf-8")
        result = call("impact", project)
        assert result["kind"] == "pre_build_estimate" and result["baseline_intact"]
        assert result["review"] == "full" and result["outside_detected_scope"] == []
        no_reuse(result)
        return result

    with restore(system, hardware):
        removed = base[:base.index('[[apps]]\nname = "clock"')]
        removed += base[base.index("[[connections]]"):base.index('[[windows]]\napp = "clock"')]
        deleted = change(removed)
        assert deleted["removed"] == ["clock"] and deleted["added"] == []
        assert deleted["affected"] == ["filter", "source"]
        block = base[base.index('[[apps]]\nname = "clock"'):base.index("[[connections]]")]
        new = block.replace('"clock"', '"observer"').replace("Clock_Run", "Observer_Run")
        new = new.replace('"clock.c"', '"observer.c"').replace("priority=4", "priority=5")
        extra = base.replace("[[connections]]", new + "[[connections]]")
        extra = extra.replace("start_ticks = 40\nlength_ticks = 20", "start_ticks = 40\nlength_ticks = 10")
        extra += '\n[[windows]]\napp = "observer"\nstart_ticks = 50\nlength_ticks = 10\n'
        observer = project / "observer.c"
        observer.write_text("void Observer_Run(void) { for (;;) {} }\n", encoding="utf-8")
        try:
            added = change(extra)
            assert added["added"] == ["observer"] and "observer" in added["direct"]
        finally:
            observer.unlink()

        wire = base.replace('data_type="u32"', 'data_type="Sample",message_bytes=16,schema_version=2')
        changed = change(wire)
        assert changed["direct"] == ["filter", "source"]
        assert changed["interface_affected"] == ["filter", "source"]
        queue = change(base.replace("max_age_ticks = 60", "max_age_ticks = 59"))
        assert queue["interface_affected"] == ["filter", "source"]
        budget = change(base.replace("budget_ticks = 10", "budget_ticks = 11", 1))
        assert budget["direct"] == ["source"]
        assert budget["resource_time_affected"] == ["clock", "filter", "source"]
        device = (root / "examples/protected_device/hardware.toml").read_text(encoding="utf-8")
        permission = 'permissions = [{device="TIM2",rights=["read"],first=0,last=0}]\n'
        shared = base
        for name in ("source", "clock"):
            line = f'name = "{name}"\n'
            shared = shared.replace(line, line + permission)
        timer = change(shared, device)
        assert ["source", "clock", "shared device TIM2"] in timer["graph"]
        assert {"source", "clock"} <= set(timer["resource_time_affected"])
        target = hw.replace("STM32F407VGT6", "STM32F407VET6").replace("1048576", "524288")
        platform = change(base, target)
        assert "hardware, device map or clock" in platform["global_reasons"]
    print("PASS added/removed apps, wire contract, connection, CPU, shared timer and target", flush=True)


def matching(call, project, result):
    assert result["direct"] == ["source"] and result["interface_affected"] == ["filter"]
    assert result["resource_time_affected"] == []
    assert result["evidence_reused"] and result["all_components_rebuilt"]
    reuse = result["reuse"]
    assert reuse["scope"] == "isolated_application_load_facts"
    assert reuse["candidates"] == reuse["reused"] == ["clock"]
    record, = reuse["records"]
    assert record["app"] == "clock"
    for folder in ("build", "build.previous"):
        out = project / ".ss" / folder
        row = json.loads((out / "image.json").read_bytes())["applications"][2]
        for ext in ("elf", "bin"):
            raw = (out / f"app_2/app.{ext}").read_bytes()
            assert record[f"{ext}_sha256"] == sha256(raw).hexdigest()
        assert record["facts"] == {k: row[k] for k in (
            "stack_reservation", "partition", "private_data_bss", "flash_image_bytes")}
    assert call("report", project)["impact"] == result
    print("PASS independent old/new decode and isolated clock load facts", flush=True)


def tamper(call, project):
    out = project / ".ss/build"
    summary, report = out / "impact.json", out / "report.json"
    manifest, seal = out / "evidence.json", out / ".complete"
    with restore(summary, report, manifest, seal):
        impact = json.loads(summary.read_bytes())
        impact["reuse"]["records"][0]["facts"]["stack_reservation"] += 32
        bundle = json.loads(report.read_bytes())
        bundle["impact"] = impact
        ledger = json.loads(manifest.read_bytes())
        for file, data in ((summary, impact), (report, bundle)):
            file.write_bytes(json.dumps(data).encode())
            ledger["files"][file.name] = sha256(file.read_bytes()).hexdigest()
        manifest.write_bytes(json.dumps(ledger).encode())
        seal.write_text(sha256(manifest.read_bytes()).hexdigest(), encoding="ascii")
        result = call("impact", project)
        assert result["review"] == "full"
        no_reuse(result)
        call("verify", project, fail="SS456")
    old = project / ".ss/build.previous/app_2/app.elf"
    with restore(old):
        old.write_bytes(old.read_bytes() + b"\x00")
        result = call("report", project)["impact"]
        assert result["review"] == "full" and not result["baseline_intact"]
        no_reuse(result)
    print("PASS resealed load claim rejected, corrupt predecessor excluded", flush=True)


def exported(call, project):
    # Export only the current project inputs and sealed output set. No
    # predecessor, compiler working directory or ambient path is required.
    portable = project.parent / "exported"
    out = project / ".ss/build"
    ledger = json.loads((out / "evidence.json").read_bytes())
    files = set(ledger["files"]) | {"evidence.json", ".generated", ".complete"}
    for name in [*ledger["inputs"]["project"], *(".ss/build/" + n for n in files)]:
        target = portable / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / name, target)
    for result in [call("impact", portable), call("report", portable)["impact"]]:
        assert result["review"] == "full" and not result["baseline_intact"]
        no_reuse(result)
    verified = call("verify", portable)
    assert verified["verification"]["status"] == "PASS" and verified["lean_theorems"] >= 38
    no_reuse(verified["impact"])
    print("PASS independently verified exported build without predecessor, no evidence reused", flush=True)
