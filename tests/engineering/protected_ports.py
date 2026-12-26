"""Offline Protected starter regression by STM32 reset port and linker geometry.

The members of a group share the attributes that select the driver and link
regions. Only "built" identifies an actual image. Nothing opens a probe.
"""
import argparse
import hashlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

from tier_b_lab import CLI, ROOT, run_ss, save, sha
sys.path.insert(0, str(ROOT/"tests/host"))
from image_check import alter

CONTROLS = ["STM32F407VET6", "STM32G474RCT6", "STM32G474RET6", "STM32G491RCT6", "STM32H743ZIT6",
            "STM32G071RBT6", "STM32G071C8T6", "STM32C071RBT6", "STM32C071C8T6"]
VERIFIER = CLI.with_name("ss-verify"+CLI.suffix)


def check_stacks(image, lean, cfg, guard):
    """Cross-check the generated certificate against independent ELF stack sizes."""
    context = 208 if image["fpu"] else 72
    facts = {(f["app"], f["thread"]): f for f in lean["mpu_stacks"]}
    count = sum(len(a["threads"]) for a in cfg["apps"])
    assert len(facts) == count == len(lean["mpu_stacks"]) and count
    assert image["ram"]["msp"] == 16384 and not image["ram"]["compact_stack_active"]
    assert lean["user_stack_usage_status"] == "UNKNOWN"
    headroom = []
    for i, (a, region) in enumerate(zip(cfg["apps"], image["applications"], strict=True)):
        for j, (t, slot) in enumerate(zip(a["threads"], region["threads"], strict=True)):
            f = facts[i, j]
            assert slot["name"] == t["entry"]
            assert slot["bytes"] == t["stack_bytes"] == f["high"] - f["low"]
            assert slot["mpu_guard_bytes"] == guard == f["guard_bytes"]
            assert f["low"] % guard == f["high"] % guard == 0
            assert slot["bytes_after_mpu_guard"] == t["stack_bytes"] - guard
            assert f["max_context_bytes"] == context
            assert f["max_user_bytes"] == t["stack_bytes"] - guard - context > 0
            headroom.append(f["max_user_bytes"])
    return headroom


def group_key(r):
    return (r["family"], r["cpu"], r["fpu"], r["rust_target"], r["clock_hz"], tuple(r["compare"]),
            min(r["code_bytes"], 128*1024), r["ram_bytes"], r["irq_count"],
            r["classification"]["protected_template"], r["part"][:9] if r["native"] else "reset",
            r["secondary_condition"])


def groups(scope):
    records = run_ss(["stm32", "modes"])
    assert records["count"] == len(records["matches"]) == 2442
    plan = defaultdict(list)
    for r in records["matches"]:
        c = r["classification"]
        if not c["protected_possible"]:
            continue
        if scope == "native" and not r["native"]:
            continue
        if scope == "reset" and r["native"]:
            continue
        assert c["current_board"] == "UNKNOWN" and c["standard_possible"]
        # Keep both the historical G474 link profile and the RE reference
        # as separately built controls, even at an identical starter limit.
        singleton = scope=="orders" or r["part"]=="STM32G474RET6"
        key = (r["part"],) if singleton else group_key(r)
        plan[key].append(r)
    # Start with one of each clock bank. First representative is always
    # deterministic. Keep original CubeMX order references including 'x'.
    for group in plan.values():
        group.sort(key=lambda r: (r["part"] not in CONTROLS, r["code_bytes"], r["part"]))
    todo = sorted(plan.values(), key=lambda items: items[0]["part"])
    first, rest, seen = [], [], set()
    for items in todo:
        bank = items[0]["compare"][0]
        (rest if bank in seen else first).append(items)
        seen.add(bank)
    return first + rest


def negative_image_checks(path, binding, irq, words):
    out = path/".ss/build"
    files = {name:(out/name).read_bytes() for name in ("firmware.elf","firmware.bin","firmware.hex")}
    # Rebuild BIN and HEX too, so the dedicated binding and vector checks are exercised.
    def reject(symbol, offset, text, swap=None):
        try:
            alter(out, files["firmware.elf"], symbol, offset, exchange=swap)
            p = subprocess.run([VERIFIER, path], capture_output=True, cwd=ROOT, timeout=30)
            assert p.returncode == 4 and text in p.stderr, (symbol, p.returncode, p.stderr[:240])
        finally:
            for name, data in files.items():
                (out/name).write_bytes(data)
    if binding:
        reject("ss_table_COMPARE", 3*4, b"compare bank, timer or IRQ differs")
    if words:
        symbol = f"ss_table_PMSA{words}"
        for i in range(words):
            reject(symbol, 4*i, f"PMSAv{words} thread map differs".encode())
    lo, hi = sorted([irq, 28 if irq!=28 else 27])
    reject("ss_arch_vectors", 4*(16+lo), b"unexpected interrupt vector", (4*(hi-lo),4))
    assert sha(out/"firmware.elf") == hashlib.sha256(files["firmware.elf"]).hexdigest()


def check(items, scratch):
    r = items[0]
    name = r["part"]
    template = r["classification"]["protected_template"]
    path = scratch/name
    run_ss(["new", path, template, "--mcu", name, "--shared-sdk"])
    cfg = tomllib.loads((path/"system.toml").read_text("utf8"))
    hw = tomllib.loads((path/"hardware.toml").read_text("utf8"))
    assert cfg["mode"]=="Protected" and cfg["kernel"]["enforce_permissions"]
    assert cfg["kernel"]["mpu"] and cfg["kernel"]["recovery"]
    assert cfg["build"]["opt"]=="0" and not cfg["build"]["lto"]
    assert cfg["build"]["lean"] and cfg["build"]["impact"]
    assert hw["mcu"]==name and (("target" in hw) != r["native"])
    assert not hw.get("vendor") and not hw.get("devices")
    t = cfg["kernel"]["tick_hz"]
    assert r["clock_hz"] % t == 0
    b = run_ss(["build", path])
    assert b["mode"]=="Protected" and b["image"]=="IMAGE_CONSISTENT", name
    out=path/".ss/build"
    image=json.loads((out/"image.json").read_bytes())
    report=json.loads((out/"report.json").read_bytes())
    tools=json.loads((out/"toolchain.json").read_bytes())
    assert image["cpu"]==r["cpu"] and image["fpu"]==r["fpu"] and tools["rust_target"]==r["rust_target"]
    lean=report["lean"]
    assert lean["status"]=="MODEL_AND_NUMERIC_CHECKS_PASSED"
    assert all(lean[k]=="UNKNOWN" for k in ("binary_semantics_status","hardware_time_status",
                                            "implementation_refinement_status"))
    meter=image["time_enforcement"]
    timer,irq = r["budget_timer"]
    assert meter["source"]==timer+"_CH1" and meter["irq"]==irq and meter["forced_compare_vector"]
    assert meter["hardware_status"]=="UNKNOWN" and meter["proven_stop_bound"] is None
    assert meter["unit_counts"]==hw["cpu_hz"]//t
    binding = None if r["native"] and r["cpu"]!="cortex-m0plus" else r["compare"]
    words = {"cortex-m0plus":6, "cortex-m33":8}.get(r["cpu"],0)
    guard = 256 if words==6 else 32
    assert all(t["stack_bytes"]>=512 and t["stack_bytes"] % guard==0
               for a in cfg["apps"] for t in a["threads"])
    headroom = check_stacks(image, lean, cfg, guard)
    assert meter.get("reset_port_binding")==binding
    calls=json.loads((out/"commands.json").read_bytes())
    [platform]=[c for c in calls if c[0]=="rustc" and "ss_stm32" in c]
    assert ('feature="budget-tim2"' in platform)==(timer=="TIM2")
    assert [f for f in platform if f.startswith("ss_budget_irq=")]==(
        [f'ss_budget_irq="{irq}"'] if irq not in (28,50) else [])
    assert any(f"-DSS_BUDGET_IRQ={irq}" in c for c in calls)
    negative_image_checks(path,binding,irq,words)
    v = run_ss(["verify", path])
    assert v["verification"]["status"]=="PASS" and v["image"]=="IMAGE_CONSISTENT"
    assert v["lean_theorems"]==lean["theorems"] and v["lean_theorems"]>0
    for ext in ("elf","bin"):
        assert v[ext+"_sha256"]==sha(out/("firmware."+ext))
    assert b["flash_programmed"]<=hw["flash_bytes"] and b["ram_reserved"]<=hw["ram_bytes"]
    return dict(built=name, members=[s["part"] for s in items], native=r["native"], family=r["family"],
                layout=list(group_key(r)), tick=t, unit_counts=meter["unit_counts"],
                template=template, abi=tools["abi_key"], vectors_rejected=True,
                guard=guard, stack_user_capacity=headroom, mpu_words_rejected=words,
                binding_rejected=True if binding else None, status="PASS",
                flash=b["flash_programmed"], ram=b["ram_reserved"], cpu_hz=hw["cpu_hz"],
                hardware=sha(path/"hardware.toml"), system=sha(path/"system.toml"),
                elf=v["elf_sha256"], binary=v["bin_sha256"], model_checks=v["lean_theorems"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope",choices=("layout","orders","native","reset"),default="layout")
    parser.add_argument("--jobs",type=int,default=2)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--part",action="append",help="run only selected representatives")
    args=parser.parse_args()
    assert 1<=args.jobs<=8 and (not args.out or not args.out.exists())
    plan=groups(args.scope)
    if args.part:
        plan=[items for items in plan if items[0]["part"] in args.part]
        assert len(plan)==len(set(args.part)), "select exact representatives"
    assert plan
    print("Selected",len(plan),"images for",sum(map(len,plan)),"order references",flush=True)
    results, errors = [], []
    with TemporaryDirectory(dir=ROOT/"target") as d, ThreadPoolExecutor(args.jobs) as pool:
        jobs={pool.submit(check,items,Path(d)):items[0]["part"] for items in plan}
        for f in as_completed(jobs):
            name=jobs[f]
            try:
                row=f.result()
            except Exception as e:
                import traceback
                print("FAIL",name,type(e).__name__,str(e)[:440],flush=True)
                traceback.print_tb(e.__traceback__,limit=5)
                errors.append(name)
                continue
            results.append(row)
            print("PASS",len(results),name,row["abi"],row["flash"],row["ram"],flush=True)
    if errors:
        print("Incomplete",errors)
    results.sort(key=lambda r:r["built"])
    save(args.out,__file__,dict(selection=args.scope,results=results,incomplete=sorted(errors),
        coverage="Only built has an ELF and configuration proof. Members share the listed comparison key.",
        evidence_boundary="Model and final artifact checks. No proof of CPU timing or hardware execution."))
    return int(bool(errors))


if __name__=="__main__":
    sys.exit(main())
