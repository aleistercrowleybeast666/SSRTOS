"""Re-read reference Protected ELF images. Check selected final instruction and data contracts."""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
import struct
import sys

import baseline
import relocate
from baseline import ROOT, identity, replay, require

sys.path.insert(0, str(ROOT / "tests/assurance"))
import binary
from common import fingerprints, run, sha

SAVED = baseline.DEFAULT.with_name("protected_elf.json")
SOURCES = ("tests/acceptance/protected_elf.py", "tests/assurance/binary.py", "tests/assurance/common.py",
           "arch/arm/entry.S", "arch/arm/syscalls.S", "arch/arm/mpu.rs", "arch/arm/quota.rs",
           "tests/acceptance/relocate.py", "tests/acceptance/baseline.py")
MASK = binary.MASKS | {"ss_budget_irq"}
UNMASK = binary.UNMASKS | {"ss_budget_irq"}
IRQ = binary.IRQ
TRACE = {"quota", "quota-pll", "lock_trace", "io_trace", "adc_trace"}
FAULT = "BusFault_Handler"  # All six fault labels resolve to one assembly entry.
TEXT = ".text"


def load_word(firmware, addr):
    base, _, data = firmware["sections"][TEXT]
    offset = addr - base
    require(addr % 4 == 0 and 0 <= offset <= len(data) - 4, "literal outside text")
    return struct.unpack_from("<I", data, offset)[0]


def check_vectors(board, fw, raw, irq=50):
    sections, names = fw["sections"], fw["symbols"]
    base, flags, vectors = sections[".vectors"]
    start, attrs, text = sections[TEXT]
    require(base == names["ss_arch_vectors"] == 0x08000000 and flags == 2 and attrs == 6,
            "unexpected vector or code placement")
    require(len(vectors) == (16 + IRQ[board]) * 4 and raw[:len(vectors)] == vectors
            and start > base and raw[start - base:start - base + len(text)] == text, "ELF and binary differ")
    entries = struct.unpack("<" + str(16 + IRQ[board]) + "I", vectors)
    require(entries[0] == names["__msp_top"] and entries[1] == fw["entry"], "initial stack or entry")
    expected = [*binary.HANDLERS, *(["ss_arch_irq"] * IRQ[board])]
    require(type(irq) is int and 0 <= irq < IRQ[board], "invalid budget IRQ")
    expected[15 + irq] = "ss_budget_irq"
    for i, (addr, name) in enumerate(zip(entries[1:], expected, strict=True), 1):
        if name is None:
            require(addr == 0, "reserved vector " + str(i))
        else:
            require(addr == names[name] + 1 and addr % 2 and start <= addr - 1 < start + len(text),
                    "unexpected vector target " + str(i))
    require(len({names[h] for h in (*binary.HANDLERS[1:6], "DebugMon_Handler")}) == 1,
            "inconsistent fault entry")
    require(entries.count(names["ss_budget_irq"] + 1) == 1, "budget vector is not unique")
    return sha(vectors)


def system_calls():
    source = (ROOT / "arch/arm/syscalls.S").read_text(encoding="ascii")
    calls = {}
    for symbol, value, exit_op in re.findall(r"^(ss_\w+):\s+ss_call (\d+)\s+(bx lr|udf #0)$", source, re.M):
        number = int(value)
        require(symbol not in calls.values() and number not in calls and 0 < number <= 255,
                "duplicate or invalid SVC assignment")
        require((exit_op == "udf #0") == (number in (7, 250)), "unexpected non-returning stub")
        calls[number] = symbol
    require(len(calls) == len(re.findall(r"^\s*ss_call \d+", source, re.M))
            and calls[7] == "ss_kernel_thread_exit" and calls.pop(250) == "ss_arch_simulation_end",
            "incomplete syscall declarations")
    return calls


def check_stubs(address, program, symbols, calls):
    require(address % 32 == 0 and program and len(program) % 8 == 0, "SVC stubs misaligned")
    used = []
    for offset in range(0, len(program), 8):
        code = program[offset + 2]
        require(code in calls and code not in used, "unknown or duplicate SVC")
        require(symbols[calls[code]] == address + offset, "wrong SVC entry")
        trailer = b"\x00\xde" if code == 7 else b"\x70\x47"
        expected = b"\x4f\xf0" + bytes([code]) + b"\x0c\x01\xdf" + trailer
        require(program[offset:offset + 8] == expected, "wrong SVC byte sequence")
        used.append(code)
    require(7 in used and "ss_arch_simulation_end" not in symbols, "missing exit or extra simulation code")
    return used


def check_apps(out, fw, image, raw, calls):
    sections, syms = fw["sections"], fw["symbols"]
    base, flags, abi = sections[".ss_abi"]
    flash, ram = image["flash"], image["ram"]
    fb = flash["base"]
    require(flags == 6 and raw[base - fb:base - fb + len(abi)] == abi, "shared ABI bytes")
    used = check_stubs(base, abi, syms, calls)
    top, floor = syms["__msp_top"], syms["__msp_floor"]
    require(top % 8 == 0 and top - floor == ram["msp"] and ram["base"] < floor < top <= ram["base"] + ram["capacity"],
            "MSP extent")
    app_ids = {f".app{i}" for i in range(len(image["applications"]))}
    require(app_ids == {name for name in sections if name.startswith(".app")}, "application set differs")
    partitions, identifiers = [], []
    threads = 0
    for idx, spec in enumerate(image["applications"]):
        folder = out / f"app_{idx}"
        unit = binary.elf_data(folder / "app.elf", spec["elf_sha256"])
        data = (folder / "app.bin").read_bytes()
        sub = spec["partition"]
        lo, start = sub["flash"], sub["ram"]
        hi, end = lo + sub["flash_bytes"], start + sub["ram_bytes"]
        require(flash["kernel_limit"] <= lo < hi <= fb + flash["capacity"]
                and top <= start < end <= ram["base"] + ram["capacity"], "partition reaches kernel")
        for a, b, c, d in partitions:
            require((b <= lo or hi <= a) and (d <= start or end <= c), "overlapping applications")
        partitions.append((lo, hi, start, end))
        require(sections[f".app{idx}"] == (lo, 6, data) and data.startswith(abi)
                and data == raw[lo - fb:lo - fb + len(data)] and sha(data) == spec["bin_sha256"]
                and lo + len(data) <= hi, "application placement or binary mismatch")
        require(unit["sections"][".ss_abi"] == (lo, 6, abi)
                and used == check_stubs(lo, abi, unit["symbols"], calls), "application SVC table differs")
        stack_spans = []
        for thread, stack in zip(spec["threads"], sub["stacks"], strict=True):
            entry = unit["symbols"][thread["name"]]
            upper = stack + thread["bytes"]
            require(lo + len(abi) <= entry < lo + len(data) and start <= stack < upper <= end and stack % 32 == 0
                    and thread["bytes"] >= 32 + 100 + 104 + 4, "thread entry or guard")
            require(all(upper <= old or high <= stack for old, high in stack_spans), "stack overlap")
            stack_spans.append((stack, upper))
            threads += 1
        identifiers.append(spec["elf_sha256"])
    require(threads > 0 and len(identifiers) >= 2, "incomplete applications")
    return used, identifiers, threads


def arguments(commands, board, trace, irq=None):
    cpu = "cortex-m7" if board == "h743zi" else "cortex-m4"
    fp = "fpv5-d16" if board == "h743zi" else "fpv4-sp-d16"
    count = Counter()
    for cmd in commands:
        tool, flags = cmd[0], cmd[1:]
        count[tool] += 1
        require(not any(s.startswith("@") for s in flags), "unreviewed response file")
        if tool == "arm-none-eabi-gcc":
            for key, valid in (("-O", "-O0"), ("-mcpu=", "-mcpu=" + cpu), ("-mfpu=", "-mfpu=" + fp),
                               ("-mfloat-abi=", "-mfloat-abi=hard")):
                require([s for s in flags if s.startswith(key)] == [valid], "different C target or optimization")
            require(flags.count("-mthumb") == 1 and flags.count("-fno-lto") == 1
                    and not any(s.startswith("-flto") for s in flags), "C LTO/Thumb mismatch")
            if "entry.o" in flags and "-c" in flags:
                require({"-DSS_MPU", "-DSS_TIME", "-DSS_CYCLE_BUDGET", "-DSS_IRQ_COUNT=" + str(IRQ[board])}
                        <= set(flags) and ("-DSS_BUDGET_TRACE" in flags) == trace, "assembly configuration mismatch")
                if irq is not None:
                    require([s for s in flags if s.startswith(("-DSS_BUDGET_IRQ", "-USS_BUDGET_IRQ"))]
                            == ["-DSS_BUDGET_IRQ=" + str(irq)], "different budget IRQ")
                count["entry"] += 1
        elif tool == "rustc":
            for prefix, wanted in (("-Copt-level", "0"), ("-Clto", "off"), ("-Cpanic", "abort")):
                require([s for s in flags if s.startswith(prefix)] == [prefix + "=" + wanted],
                        "Rust optimization, LTO or panic mismatch")
            require("-C" not in flags and "-O" not in flags
                    and [s for s in flags if s.startswith("--target")] == ["--target=thumbv7em-none-eabihf"],
                    "alternate Rust options or target")
        elif tool == "lean":
            require(flags == ["-t0", "-DwarningAsError=true", "-j2", "Evidence.lean"], "Lean invocation")
        else:
            require(tool in ("arm-none-eabi-nm", "arm-none-eabi-size", "arm-none-eabi-objcopy"), "additional tool")
    require(count["entry"] == count["lean"] == 1 and count["rustc"] and count["arm-none-eabi-gcc"],
            "missing tool invocation")
    return [count["rustc"], count["arm-none-eabi-gcc"]]


def instruction(fw, address, body):
    # Validate literal *values* and branch destinations, including local targets.
    load = re.fullmatch(r"ldr (r[0-9]+), \[pc, #(\d+)\]", body)
    if load:
        return f"load {load[1]} {load_word(fw, ((address + 4) & ~3) + int(load[2]))}"
    branch = re.fullmatch(r"(.+?) ([0-9a-f]+) <(\w+)(?:\+0x([0-9a-f]+))?>", body)
    if branch:
        op, target, name, delta = branch.groups()
        require(int(target, 16) == fw["symbols"][name] + int(delta or "0", 16), "wrong branch destination")
        return f"{op} {name}" + ("+" + delta if delta else "")
    return body


def sequences(fw, trace):
    symbols = fw["symbols"]
    push, pop = "push {r2, lr}", "ldmia.w sp!, {r2, lr}"

    def probe(slot):
        return [push, f"movs r0, #{slot}", "bl ss_arch_mask_enter", pop] if trace else []

    def call(name):
        return [push, "bl " + name, pop]

    def literal(register, symbol):
        value = symbols[symbol] if isinstance(symbol, str) else symbol
        return f"load r{register} {value}"

    end = (call("ss_arch_mask_leave") if trace else []) + ["cpsie i", "bx lr"]
    return {
        "Reset_Handler": [
            "cpsid i", literal(0, "__data_load"), literal(1, "__data_start"), literal(2, "__data_end"),
            "cmp r1, r2", "bcs.n Reset_Handler+16", "ldr.w r3, [r0], #4", "str.w r3, [r1], #4",
            "b.n Reset_Handler+8", literal(1, "__bss_start"), literal(2, "__bss_end"), "movs r3, #0",
            "cmp r1, r2", "bcs.n Reset_Handler+26", "str.w r3, [r1], #4", "b.n Reset_Handler+1c",
            literal(0, 0xe000ed88), "ldr r1, [r0, #0]", "orr.w r1, r1, #15728640", "str r1, [r0, #0]",
            "dsb sy", "isb sy", literal(0, 0xe000ef34), "ldr r1, [r0, #0]", "orr.w r1, r1, #2147483648",
            "bic.w r1, r1, #1073741824", "str r1, [r0, #0]", literal(0, 0xe000ed08),
            literal(1, "ss_arch_vectors"), "str r1, [r0, #0]", "dsb sy", "isb sy", "bl ss_arch_init",
            "cpsie i", "svc 0", "udf #0"],
        "SVC_Handler": [
            "cpsid i", "tst.w lr, #4", "bne.n SVC_Handler+14", "bl ss_arch_first", literal(2, "__msp_top"),
            "msr MSP, r2", "b.n restore", *probe(0), "mrs r0, PSP", "mov r1, lr", push, "bl ss_arch_svc",
            "cmp r0, #0", pop, "bne.n restore", *end],
        "SysTick_Handler": ["cpsid i", *probe(1), *call("ss_arch_tick"), *end],
        "PendSV_Handler": [
            "cpsid i", *probe(2), "mrs r0, PSP", "mov r1, lr", "push {r0, lr}", "bl ss_arch_check_stack",
            "cmp r0, #0", "ldmia.w sp!, {r0, lr}", "beq.n bad_stack", "tst.w lr, #16", "it eq",
            "vstmdbeq r0!, {s16-s31}", "stmdb r0!, {r4, r5, r6, r7, r8, r9, sl, fp, lr}",
            "mov r1, lr", "bl ss_arch_switch"],
        "restore": [
            "mov lr, r1", "ldmia.w r0!, {r4, r5, r6, r7, r8, r9, sl, fp}", "adds r0, #4",
            "tst.w lr, #16", "it eq", "vldmiaeq r0!, {s16-s31}", "beq.n restore+20",
            literal(1, "fp_zero"), "vldmia r1, {s0-s31}", "movs r1, #0", "vmsr fpscr, r1",
            "msr PSP, r0", "isb sy", *end],
        "bad_stack": ["mov r1, lr", "movs r2, #0", "b.n fault_entry"],
        FAULT: ["cpsid i", *probe(4), "tst.w lr, #4", "ite eq", "mrseq r0, MSP",
                "mrsne r0, PSP", "mov r1, lr", "mrs r2, IPSR"],
        "fault_entry": ["bl ss_arch_fault", "b.n restore"],
        "ss_budget_irq": ["cpsid i", *probe(3), *call("ss_arch_budget"), *end],
        "ss_arch_irq": ["cpsid i", *probe(5), "mrs r0, IPSR", "subs r0, #16", *call("ss_platform_irq"), *end],
        "ss_arch_fill_blocks": [
            "cbz r1, ss_arch_fill_blocks+14", "push {r4, r5}", "mov r3, r2", "mov r4, r2", "mov r5, r2",
            "stmia r0!, {r2, r3, r4, r5}", "stmia r0!, {r2, r3, r4, r5}", "subs r1, #1",
            "bne.n ss_arch_fill_blocks+a", "pop {r4, r5}", "bx lr"],
        "ss_arch_idle": ["wfi", "b.w ss_arch_idle"],
    }


def authority(functions, threads):
    disabled, enabled, writes, supervisor = {}, {}, {}, []
    for name, lines in functions.items():
        for address, op in lines:
            if op.startswith("cps"):
                require(op in ("cpsid i", "cpsie i"), "unknown CPS instruction")
                sites = disabled if op == "cpsid i" else enabled
                require(name not in sites, "repeated mask instruction")
                sites[name] = address
            if op.startswith("msr"):
                require((name, op) not in writes, "duplicate system register write")
                writes[name, op] = address
            if op.startswith("svc"):
                supervisor.append((name, op))
    require(disabled.keys() == MASK and enabled.keys() == UNMASK, "different interrupt masking sites")
    require(supervisor == [("Reset_Handler", "svc 0")] and set(writes) == {
        ("activate", "msr CONTROL, r1"), ("restore", "msr PSP, r0"), ("SVC_Handler", "msr MSP, r2")},
        "unexpected privilege, mask register or stack writes")
    mpu = [op for _, op in functions["activate"]]
    idx = mpu.index("mrs r1, CONTROL")
    require(mpu[idx - 3:idx + 5] == [f"subs r0, #{threads}", "it ne", "movne r0, #1", "mrs r1, CONTROL",
            "bic.w r1, r1, #1", "orr.w r1, r1, r0", "msr CONTROL, r1", "isb sy"], "privilege selection")
    barriers = [lines for k, lines in functions.items() if k.startswith("_ZN7runtime8barriers17h")]
    require(len(barriers) == 1 and [op for _, op in barriers[0][2:4]] == ["dsb sy", "isb sy"],
            "barrier routine differs")
    for prefix, expected in (("8barriers", 2), ("5write", 2), ("3mpu6region", 3)):
        require(sum(op.startswith("bl ") and "<_ZN7runtime" + prefix + "17h" in op for op in mpu)
                == expected, "MPU call sites " + prefix)
    fatal = functions["fatal"]
    pos = [op for _, op in fatal].index("wfi")
    loop = re.fullmatch(r"b\.n ([0-9a-f]+) <[^>]+>", fatal[pos+1][1])
    require(loop and int(loop[1], 16) == fatal[pos-2][0] and disabled["fatal"] < fatal[pos][0],
            "fatal wait tail differs")
    return {"mask": disabled, "unmask": enabled, "registers": {op.split()[1][:-1]: addr
                                                             for (_, op), addr in writes.items()}}


def assembly(fw, functions, trace):
    expected = sequences(fw, trace)
    for label, wanted in expected.items():
        actual = functions[label]
        require(actual[0][0] == fw["symbols"][label] and len(actual) >= len(wanted), "assembly entry " + label)
        for (address, body), item in zip(actual, wanted):
            got = instruction(fw, address, body)
            require(got == item, f"unexpected {label} instruction {hex(address)} {got}, expected {item}")
        for _, extra in actual[len(wanted):]:
            require((label in ("ss_arch_irq", "Reset_Handler") and extra.startswith((".word ", ".short ")))
                    or (label == "ss_arch_idle" and extra in ("nop", "movs r0, r0")),
                    f"unreviewed trailing instruction {label}: {extra}")
    require(functions["PendSV_Handler"][-1][0] + 4 == fw["symbols"]["restore"]
            and functions[FAULT][-1][0] + 4 == fw["symbols"]["fault_entry"], "missing fall-through")
    loc = fw["symbols"]["fp_zero"]
    require(loc % 4 == 0 and all(load_word(fw, loc + 4*i) == 0 for i in range(32)), "FP reset literal")
    return {name: len(stmts) for name, stmts in expected.items()}


def rejects(check, *args):
    try:
        check(*args)
    except ValueError:
        return 1
    raise ValueError("negative control accepted by " + check.__name__)


def controls(board, fw, raw, funcs, trace, threads, commands, calls, irq=None):
    # Test the recognizers independently of the full-file digests. Only edit
    # disposable in-memory *representations*. No file or executable is patched.
    n = 0
    for name, old, new in (
        ("SVC_Handler", "mrs r0, PSP", "missing stack read"),
        ("PendSV_Handler", "beq.n ", "missing stack decision"),
        ("restore", "mov lr, r1", "missing protected return"),
        ("restore", "adds r0, #4", "frame mismatch"),
        ("restore", "vldmia r1,", "missing FP clear"),
        ("restore", "vmsr fpscr,", "missing status reset"),
        ("restore", "isb sy", "missing barrier"),
        ("ss_budget_irq", "bl ", "wrong budget call site"),
        ("ss_arch_fill_blocks", "subs r1,", "wrong loop stride"),
        (FAULT, "mrs r2, IPSR", "fault metadata missing"),
    ):
        copy = dict(funcs)
        changed = list(funcs[name])
        i = next(i for i, (_, body) in enumerate(changed) if body.startswith(old))
        changed[i] = (changed[i][0], new)
        copy[name] = changed
        n += rejects(assembly, fw, copy, trace)
    n += rejects(assembly, fw, funcs, not trace)
    n += rejects(authority, funcs, threads + 1)
    n += rejects(authority, {**funcs, "extra": [(0, "cpsid i")]}, threads)
    n += rejects(authority, {**funcs, "extra": [(0, "msr PRIMASK, r0")]}, threads)
    base, _, abi = fw["sections"][".ss_abi"]
    for offset in (0, 2, 4, abi.index(b"\x00\xde") + 1):
        wrong = bytearray(abi)
        wrong[offset] ^= 1
        n += rejects(check_stubs, base, wrong, fw["symbols"], calls)
    vector = 16 + (irq if irq is not None else 50)
    for index in (0, 1, 7, 11, 14, 15, vector, vector ^ 1):
        base, flags, content = fw["sections"][".vectors"]
        wrong = bytearray(content)
        wrong[index * 4] ^= 1
        copied = dict(fw, sections={**fw["sections"], ".vectors": (base, flags, bytes(wrong))})
        n += rejects(check_vectors, board, copied, bytes(wrong) + raw[len(content):], vector - 16)
    for tool, field, replacement in (("rustc", "-Copt-level=0", "-Copt-level=1"),
                                     ("rustc", "-Clto=off", "-Clto=fat"),
                                     ("arm-none-eabi-gcc", "-O0", "-O1"),
                                     ("arm-none-eabi-gcc", "-fno-lto", "-flto"),
                                     ("arm-none-eabi-gcc", "-DSS_CYCLE_BUDGET", "-DOTHER")):
        wrong = deepcopy(commands)
        cmd = next(c for c in wrong if c[0] == tool and field in c)
        cmd[cmd.index(field)] = replacement
        n += rejects(arguments, wrong, board, trace, irq)
    if irq is not None:
        n += rejects(check_vectors, board, fw, raw, irq ^ 1)
        for suffix in ([], ["-DSS_BUDGET_IRQ=" + str(irq ^ 1)], ["-DSS_BUDGET_IRQ=" + str(irq)] * 2):
            wrong = deepcopy(commands)
            cmd = next(c for c in wrong if "entry.o" in c and "-c" in c)
            cmd.remove("-DSS_BUDGET_IRQ=" + str(irq))
            cmd.extend(suffix)
            n += rejects(arguments, wrong, board, trace, irq)
    return n


def analyze(folder, key, data, live, calls, test, *, project=None):
    board, case = key.split("-", 1)
    trace = case in TRACE
    row = data["runs"][key]
    out = (project or (folder / key)) / ".ss/build"
    image = replay.read(out / "image.json")
    manifest = replay.read(out / "evidence.json")
    profile = manifest["files"]
    require(row["mode"] == image["mode"] == "Protected" and image["simulation"] is False
            and row["elf"] == image["elf_sha256"] == profile["firmware.elf"]
            and row["config"] == image["configuration_sha256"] and image["interrupts"] == IRQ[board]
            and row["image"]["timer"] == image["time_enforcement"] and trace == (image["budget_trace"] is not None)
            and row["image"]["flash"] == image["flash"]["programmed_bytes"]
            and row["image"]["ram"] == image["ram"]["loaded_or_reserved"], "unbound firmware description")
    require(manifest["inputs"]["sdk"] == data["sdk"] and manifest["inputs"]["project"] == row["project"]
            and identity(manifest["inputs"]) == row["source"]["inputs"]
            and manifest["toolchain"] == row["source"]["toolchain"] and manifest["kernel"] == row["source"]["kernel"],
            "different project inputs or compiler")
    fp = out / "firmware.elf"
    raw = (out / "firmware.bin").read_bytes()
    cmdfile = (out / "commands.json").read_bytes()
    require(profile["image.json"] == sha((out / "image.json").read_bytes())
            and profile["commands.json"] == manifest["command_digest"] == sha(cmdfile) == live["source"]["commands"]
            and profile["firmware.bin"] == sha(raw) == image["bin_sha256"], "artifact digest mismatch")
    commands = json.loads(cmdfile)
    irq = image["time_enforcement"]["irq"] if project is not None else None
    if project is not None:
        require(type(irq) is int and 0 <= irq < IRQ[board], "missing budget interrupt")
    tool_counts = arguments(commands, board, trace, irq)
    firmware = binary.elf_data(fp, row["elf"])
    vectors = check_vectors(board, firmware, raw, irq if irq is not None else 50)
    used, apps, threads = check_apps(out, firmware, image, raw, calls)
    functions = binary.disassembly(fp)
    sites = authority(functions, threads)
    sizes = assembly(firmware, functions, trace)
    negative = controls(board, firmware, raw, functions, trace, threads, commands, calls, irq) if test else 0
    report = dict(elf=row["elf"], apps=apps, threads=threads, stubs=used, vectors=vectors,
                  abi=sha(firmware["sections"][".ss_abi"][2]), trace=trace, sites=sites,
                  compilers=tool_counts, instructions=sum(sizes.values()))
    if project is not None:
        report["irq"] = irq
    print("PASS", key, len(apps), "apps", threads, "threads", len(used), "stubs", report["instructions"],
          "selected instructions", negative, "negative controls", flush=True)
    return report, negative


def check(data, result, matches, current=False):
    names = {key for key, row in data["runs"].items() if row["mode"] == "Protected"}
    require(result["schema"] == "ssrtos-arm-objects-v1" and result["inputs"] == fingerprints(SOURCES)
            and result["firmware"] == identity(data) and result["revision"] == data["revision"]
            and result["runs"].keys() == names and len(names) == (55 if current else 45), "different protected inputs")
    calls = system_calls()
    cases = ("quota", "lifecycle", "quota-pll") if current else ("quota", "lifecycle")
    require(result["controls"] == {board + "-" + case: 35 if current else 31 for board in IRQ for case in cases},
            "control groups changed")
    for key, row in result["runs"].items():
        board, case = key.split("-", 1)
        if current:
            require(type(row["irq"]) is int and 0 <= row["irq"] < IRQ[board]
                    and row["irq"] == data["runs"][key]["image"]["timer"]["irq"], "changed timer vector")
        require(matches[key][0] == ("PASS" if current else "same_inputs") and row["elf"] == data["runs"][key]["elf"]
                and row["trace"] == (case in TRACE) and board in IRQ, "different hardware binding")
        syms = row["sites"]
        require(syms["mask"].keys() == MASK and syms["unmask"].keys() == UNMASK
                and syms["registers"].keys() == {"CONTROL", "MSP", "PSP"}
                and all(0x08000000 <= addr < 0x08000000 + 2**21 and addr % 2 == 0
                        for group in syms.values() for addr in group.values()), "changed privileged sites")
        require(row["instructions"] == (165 if case in TRACE else 126)
                and len(row["apps"]) >= 2 and row["threads"] >= len(row["apps"])
                and all(replay.digest(d) for d in [row["abi"], row["vectors"], *row["apps"]])
                and len(row["compilers"]) == 2 and all(n > 0 for n in row["compilers"]), "missing object checks")
        codes = row["stubs"]
        require(codes and len(set(codes)) == len(codes) and 7 in codes and all(c in calls for c in codes)
                and row["abi"] == sha(b"".join(b"\x4f\xf0" + bytes([i]) + b"\x0c\x01\xdf" +
                           (b"\x00\xde" if i == 7 else b"\x70\x47") for i in codes)), "ABI inventory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="offline metadata comparison only")
    mode.add_argument("--original", type=Path, help="root containing exact baseline build directories")
    mode.add_argument("--relocated", type=Path, help="re-verify relocated build directories before the ELF checks")
    mode.add_argument("--build", type=Path, help="compile into fresh subdirectories and verify before analysis")
    parser.add_argument("--current", action="store_true", help="use the current three-board set")
    parser.add_argument("--controllers", type=Path, help="separate BOARD-ctl directories for the three controller tests")
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--save", type=Path, help="new record for a full original set only")
    args = parser.parse_args()
    if not __debug__ or (args.save and (not args.original or args.save.exists() or args.case)) or (args.check and args.case):
        parser.error("enable assertions and choose appropriate inputs")
    if args.controllers and not (args.current and args.original):
        parser.error("--controllers requires --current --original")
    saved = SAVED
    if args.current:
        import board_delta
        if args.build or args.relocated:
            parser.error("use --original with the current reconciled projects, or --check")
        import revision
        data, matches = revision.full_set()
        saved = board_delta.PUBLIC / "objects-device.json"
    else:
        data = replay.read(baseline.DEFAULT)
        matches = baseline.check(data, baseline.reference())
    selected = {k for k, r in data["runs"].items() if r["mode"] == "Protected"}
    names = sorted(args.case or selected)
    require(set(names) <= selected and len(names) == len(set(names)), "invalid case selection")
    if not args.save:
        old = replay.read(saved)
        check(data, old, matches, args.current)
    if args.check:
        print("PASS", len(names), "records and input references, no disassembly or board access")
        return
    folder = (args.original or args.relocated or args.build).resolve()
    if not args.original:
        mapped = relocate.reproduce(data, replay.read(relocate.ROUTES), folder, names, bool(args.relocated))
    version = run("arm-none-eabi-objdump", "--version").splitlines()[0]
    result = dict(schema="ssrtos-arm-objects-v1", revision=data["revision"], inputs=fingerprints(SOURCES),
                  firmware=identity(data), disassembler=version, runs={}, controls={})
    calls = system_calls()
    for key in names:
        live = data["runs"][key] if args.original else mapped["runs"][key]["build"]
        project = folder / key if args.current else None
        if args.controllers and key.endswith("-controller"):
            project = args.controllers.resolve(strict=True) / (key.split("-")[0] + "-ctl")
        inspect_controls = key.split("-", 1)[1] in ("quota", "lifecycle", "quota-pll")
        inspected, n = analyze(folder, key, data, live, calls, inspect_controls, project=project)
        result["runs"][key] = inspected
        if n:
            result["controls"][key] = n
        if not args.save:
            require(inspected == old["runs"][key] and n == old["controls"].get(key, 0)
                    and version == old["disassembler"], "object comparison failed " + key)
    if args.save:
        check(data, result, matches, args.current)
        with args.save.open("x", encoding="utf8", newline="\n") as f:
            json.dump(result, f, indent=None if args.current else 2, sort_keys=True)
            f.write("\n")
    print("PASS", len(names), "Protected images,",
          sum(len(v["apps"]) for v in result["runs"].values()), "independently linked apps,",
          sum(result["controls"].values()), "negative controls, no hardware access")


if __name__ == "__main__":
    main()
