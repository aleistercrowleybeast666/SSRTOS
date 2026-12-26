"""Exercise a fresh Windows kit, compare stock starters and retain portable, pin-free projects.

Run only on private engineering packages. No probe access. Supply an empty destination
for the independent projects. They contain local build outputs in their ignored .ss.
"""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import tomllib

import independent_sdk as projects
import portable_modes as modes

LAB = Path(__file__).resolve().parent
EXAMPLES = {
    "STM32G474RET6": ("g474re", "native", 16_000_000),
    "STM32G474RCT6": ("g474rc", "native", 16_000_000),
    "STM32L476RGT6": ("l476-ioc", "reset_cpu_mpu_compare", 4_000_000),
}


def load(path):
    return json.loads(path.read_bytes())


def package(sdk):
    info = load(sdk / "manifest.json")
    for item in ("dist/ss.exe", "dist/ss-verify.exe", "dist/SSStudio.exe", "project-sdk.json"):
        assert modes.digest(sdk / item) == info["files"][item]["sha256"]
    return info


def parity(old, sdk, work):
    original = package(old)
    full = load(LAB / "portable-modes.json")
    assert original["git"] == full["git"] and modes.digest(old / "dist/ss.exe") == full["cli"]
    assert full["status"] == "PASS" and full["test"] == modes.digest(LAB / "portable_modes.py")
    before = modes.command(old, work)
    after = modes.command(sdk, work)
    catalog = after("stm32", "modes")
    assert catalog == before("stm32", "modes") and catalog["totals"] == full["totals"]
    rows = {r["part"]: r for r in catalog["matches"]}
    assert catalog["count"] == len(rows) and catalog["source"] == "embedded"
    keys = {}
    for part, row in rows.items():
        c = row["classification"]
        keys.setdefault(("family", row["family"]), part)
        if c["protected_possible"]:
            group = (row["cpu"], row["native"], c["protected_template"], row["secondary_condition"])
            keys.setdefault(("adapter", group), part)
        if c["blocker"]:
            keys.setdefault(("blocker", c["blocker"]), part)
        if c["historical_reference"] or part.startswith("STM32G474"):
            keys["prior_or_g474", part] = part
    subset = sorted(set(keys.values()))
    counts = Counter()
    state = sha256()
    for index, part in enumerate(subset, 1):
        row = rows[part]
        c = row["classification"]
        for call in (before, after):
            modes.check_report(call("assess", "--mcu", part), row)
        for mode, tpl in [("Standard", "minimal" if c["standard_possible"] else None),
                          ("Protected", c["protected_template"])]:
            if tpl:
                old_result = modes.start(before, work, row, mode, tpl)
                assert modes.start(after, work, row, mode, tpl) == old_result
                state.update((json.dumps(old_result, separators=(",", ":")) + "\n").encode())
                counts[mode] += 1
        if index % 20 == 0:
            print("Compared", index, "of", len(subset), flush=True)
    print("PASS identical catalog and starter pair checks", dict(counts), flush=True)
    return dict(original=full["git"], original_cli=full["cli"], unchanged_rows=len(rows),
                catalog=sha256(json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                sources=modes.digest(LAB / "portable-modes.json"), sample=subset,
                families=len({r["family"] for r in rows.values()}), pairs=counts, sample_digest=state.hexdigest())


def new_example(sdk, base, env, mcu, out):
    name, scope, hz = EXAMPLES[mcu]
    starter = sdk / "dist/ss.exe"
    source = base / "新建 工程" / name
    source.parent.mkdir(exist_ok=True)
    ioc = sdk / "tests/host/fixtures/l476-reference.ioc" if name == "l476-ioc" else None
    choose = ["--ioc", ioc] if ioc else ["--mcu", mcu]
    created = projects.call(starter, env, "new", source, "protected_app", *choose, "--embed-sdk", cwd=base)
    assert created["created"] and created["mcu"] == mcu and created["mode"] == "Protected"
    assert created["sdk"]["layout"] == "embedded"
    if ioc:
        imp = created["ioc"]
        assert imp["sha256"] == modes.digest(ioc)
        assert imp["reference_only"]["instances"] == ["USART2"] and not imp["active"]
        assert imp["device_count"] == 0 and imp["grants"] == {"client": []}
        assert imp["clock"] == {"hz": hz, "status": "reset_only"}
    project = out / name
    assert not project.exists()
    source.rename(project)
    assert not source.exists()
    local = project / "ssrtos"
    assert not (project / "LICENSE").exists() and (project / "ss.cmd").is_file()
    lock = load(project / "ssrtos.lock")
    assert lock["layout"] == "embedded" and lock["snapshot"] == modes.digest(local / "project-sdk.json")
    for key in ("LICENSE", "THIRD_PARTY.md", "Cargo.lock", "dist/ss.exe", "dist/ss-verify.exe",
                "project-sdk.json", "arch/arm/mpu.rs", "platform/stm32/src/budget.rs"):
        assert modes.digest(local / key) == modes.digest(sdk / key)
    hw = tomllib.loads((project / "hardware.toml").read_text("utf8"))
    syscfg = tomllib.loads((project / "system.toml").read_text("utf8"))
    assert hw["mcu"] == mcu and not hw["devices"] and hw["cpu_hz"] == hz
    assert hw["flash_bytes"] <= 131072 and syscfg["mode"] == "Protected"
    assert syscfg["build"]["opt"] == "0" and not syscfg["build"]["lto"]
    assert syscfg["build"]["lean"] and syscfg["build"]["impact"]
    return project


def evidence(project, env, mcu, simulate):
    name, scope, hz = EXAMPLES[mcu]
    def run(*args, **kwargs):
        return projects.call(project / "ss.cmd", env, *args, cwd=project, **kwargs)
    state = run("sdk", "status")
    assert state["status"] == "MATCH" and state["compatible_cli"]
    info = run("assess")
    assert info["part"] == mcu and info["mode"] == "Protected" and info["protected_scope"] == scope
    assert info["protected"]["configuration"] == "PASS" and not info["devices"]
    assert info["physical"]["status"] == info["artifact"]["status"] == "UNKNOWN"
    output = dict(mcu=mcu, scope=scope, hz=hz, external_devices=[], embedded=True, moved=True,
                  hardware=modes.digest(project / "hardware.toml"), system=modes.digest(project / "system.toml"))
    run("generate")
    for sim in ([False, True] if simulate else [False]):
        label = "simulation" if sim else "build"
        b = run("test" if sim else "build")
        v = run("verify", *(["--simulation"] if sim else []))
        folder = project / ".ss" / label
        cli = project / "ssrtos/dist/ss-verify.exe"
        report = json.loads(subprocess.check_output([cli, project, label], env=env, cwd=project, timeout=120))
        assert b["status"] == v["status"] == "PROTECTED"
        assert b["image"] == v["image"] == report["outcome"] == "IMAGE_CONSISTENT"
        assert v["lean_theorems"] == b["lean_theorems"] > 0 and v["impact"]["mandatory_checks"]
        assert v["verification"]["scope"] == "artifact" and v["verification"]["status"] == "PASS"
        assert v["simulation"] == report["simulation"] == sim
        assert report == load(folder / "image.json")
        for ext in ("elf", "bin"):
            assert v[ext + "_sha256"] == report[ext + "_sha256"] == modes.digest(folder / ("firmware." + ext))
        assert b["ram_reserved"] <= 98304 and b["flash_programmed"] <= 131072
        record = dict(elf=v["elf_sha256"], binary=v["bin_sha256"],
                      flash=b["flash_programmed"], ram=b["ram_reserved"], checks=v["lean_theorems"])
        if sim:
            last = b["simulation"].splitlines()[-1]
            assert last == "TICKS 3" and "THREAD 0 pc=" in b["simulation"], last
            assert "FIRST pc=" in b["simulation"] and "FAULT " not in b["simulation"]
            record["result"] = last
        else:
            enforcement = report["time_enforcement"]
            assert enforcement["hardware_status"] == "UNKNOWN" and enforcement["proven_stop_bound"] is None
            assert enforcement["source"] == ("TIM5_CH1" if scope == "native" else "TIM2_CH1")
            assert ("reset_port_binding" in enforcement) == (scope != "native")
            record["timer"] = enforcement["source"]
        output[label] = record
        print("PASS", name, label, record["flash"], record["ram"], record["checks"], flush=True)
    final = run("assess")
    assert final["artifact"]["status"] == final["protected_evidence"]["status"] == "PASS"
    assert final["protected_evidence"]["scope"] == "artifact" and final["physical"]["status"] == "UNKNOWN"
    return output


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--sdk", type=Path, required=True, help="current unpacked Windows kit")
    parser.add_argument("--prior", type=Path, required=True, help="unpacked kit named in portable-modes.json")
    parser.add_argument("--projects", type=Path, required=True, help="new folder for embedded examples")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not __debug__ or os.name != "nt":
        raise SystemExit("use Windows Python with assertions enabled")
    sdk = args.sdk.resolve(strict=True)
    old = args.prior.resolve(strict=True)
    info = package(sdk)
    dest = args.projects.absolute()
    assert dest.resolve() == dest and not dest.exists() and (not args.out or not args.out.exists())
    dest.mkdir()
    with TemporaryDirectory(dir=dest.parent, prefix="迁移 测试 ") as folder:
        work = Path(folder)
        env = projects.environment(work)
        env["STM32CUBEMX_DB"] = str(work / "missing-db")
        examples = []
        for mcu in EXAMPLES:
            example = new_example(sdk, work, env, mcu, dest)
            examples.append(evidence(example, env, mcu, simulate=mcu != "STM32G474RCT6"))
        delta = parity(old, sdk, work)
    result = dict(schema=1, test=modes.digest(Path(__file__)), git=info["git"],
                  helpers={name: modes.digest(LAB / name) for name in ("independent_sdk.py", "portable_modes.py")},
                  cli=modes.digest(sdk / "dist/ss.exe"), verifier=modes.digest(sdk / "dist/ss-verify.exe"),
                  metadata=modes.digest(sdk / "manifest.json"), starter_comparison=delta, projects=examples,
                  status="PASS", physical="NOT RUN",
                  scope="Private kit, portable project builds and QEMU CPU proxies. No target or radio access.")
    if args.out:
        with args.out.open("x", encoding="utf8", newline="\n") as stream:
            json.dump(result, stream, sort_keys=True, indent=2)
            stream.write("\n")
    print("PASS", info["git"], len(examples), "independent projects", flush=True)


if __name__ == "__main__":
    main()
