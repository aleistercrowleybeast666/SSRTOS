"""Link the repository's Thumb assembly with trapping hooks. No runnable firmware."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory

from . import FLASH, REFERENCES, Reference, require
from .abi import FEATURES, calls


# Reference for the G4 layout using TIM2. Keep derived profiles distinct
# from the four original board templates in source.profiles.
DERIVED={"STM32G491RCT6":Reference("g474","cortex-m4",16_000_000,262144,0x20000000,98304,102,"fpv4-sp-d16")}

TOOLS = ("gcc", "objdump", "objcopy", "nm")
HOOKS = ("ss_arch_init", "ss_arch_first", "ss_arch_check_stack", "ss_arch_switch",
         "ss_arch_svc", "ss_arch_tick", "ss_arch_fault", "ss_platform_irq")
MSP = 4096


def available():
    return all(shutil.which("arm-none-eabi-" + tool) for tool in TOOLS)


def run(work, name, *args, negative=False):
    proc = subprocess.run(["arm-none-eabi-" + name, *args], cwd=work, capture_output=True,
                          timeout=60, text=True, encoding="utf-8", errors="replace")
    if negative:
        require(proc.returncode != 0 and "kernel RAM or interrupt stack overflow" in proc.stderr,
                "link template missed the MSP/stack overlap or failed for another reason")
    else:
        require(proc.returncode == 0, f"{name}: {proc.stderr.strip()[-600:]}")
    return proc.stdout


def prepare(root, work, ref, protected, trace):
    for name in ("entry.S", "syscalls.S"):
        shutil.copyfile(root / "arch/arm" / name, work / name)
    template = (root / "arch/arm/link.ld.in").read_text(encoding="utf-8")
    for key, value in (("FLASH_BASE", FLASH), ("FLASH_BYTES", ref.flash_bytes),
                       ("RAM_BASE", ref.ram), ("RAM_BYTES", ref.ram_bytes), ("MSP_BYTES", MSP)):
        require(template.count(f"@{key}@") == 1, f"missing or duplicate {key} placeholder")
        template = template.replace(f"@{key}@", str(value))
    (work / "fixture.ld").write_text(template, encoding="utf-8", newline="\n")
    hooks = list(HOOKS)
    if protected:
        hooks.append("ss_arch_budget")
    if trace:
        hooks.extend(["ss_arch_mask_enter", "ss_arch_mask_leave"])
    trap = [".syntax unified", ".thumb", ".text"]
    for hook in hooks:
        trap += [f".global {hook}", ".thumb_func", hook + ":", "udf #0"]
    trap += [".data", ".word 0x5a55a55a", ".bss", ".space 20",
             '.section .stacks,"aw",%nobits', ".space PROBE_STACK"]
    (work / "hooks.S").write_text("\n".join(trap) + "\n", encoding="ascii", newline="\n")


def link(work, ref, features, irq, negative=False):
    flags = ["-mcpu=" + ref.cpu, "-mthumb", "-O0", "-fno-lto", "-nostdlib", "-save-temps=obj",
             "-Wl,--fatal-warnings,--build-id=none,-T,fixture.ld", f"-DSS_IRQ_COUNT={ref.irq_count}"]
    if ref.fpu:
        flags += ["-mfpu=" + ref.fpu, "-mfloat-abi=hard"]
    if "SS_CYCLE_BUDGET" in features:
        flags.append(f"-DSS_BUDGET_IRQ={irq}")
    flags.extend("-D" + gate for gate in sorted(features))
    stack = ref.ram_bytes - MSP if negative else 64
    run(work, "gcc", *flags, f"-DPROBE_STACK={stack}", "entry.S", "syscalls.S", "hooks.S",
        "-o", "probe.elf", negative=negative)


def section(work, section, image="probe.elf"):
    run(work, "objcopy", "-O", "binary", "--only-section=" + section, image, "section.bin")
    return (work / "section.bin").read_bytes()


def symbols(work, image="probe.elf"):
    text = run(work, "nm", "-n", image)
    return {name: int(value, 16) for value, name in re.findall(r"(?m)^(\w+) \w (\w+)$", text)}


def listing(work):
    return run(work, "objdump", "-d", "--no-show-raw-insn", "-M", "reg-names-std", "probe.elf")


def check_vectors(work, ref, syms, protected, irq):
    raw = section(work, ".vectors")
    require(len(raw) == 4 * (16 + ref.irq_count), "invalid vector length")
    vectors = [value for value, in struct.iter_unpack("<I", raw)]
    core = ["Reset", "NMI", "HardFault", "MemManage", "BusFault", "UsageFault",
            None, None, None, None, "SVC", "DebugMon", None, "PendSV", "SysTick"]
    want = [ref.ram + ref.ram_bytes] + [syms[name + "_Handler"] | 1 if name else 0 for name in core]
    expect = [syms["ss_arch_irq"] | 1] * ref.irq_count
    if protected:
        expect[irq] = syms["ss_budget_irq"] | 1
    require(("ss_budget_irq" in syms) == protected, "unwanted or missing compare ISR")
    require(syms["ss_arch_vectors"] == FLASH and vectors == want + expect, "unexpected vector target")
    require(syms["__msp_top"] == want[0] and syms["__msp_floor"] == want[0] - MSP,
            "MSP location or size")
    layout = [syms["__" + item] for item in ("data_start", "data_end", "bss_start", "bss_end",
                                             "stacks_start", "stacks_end", "msp_floor")]
    require(layout == sorted(layout) and layout[0] == ref.ram and
            [layout[i+1] - layout[i] for i in (0, 2, 4)] == [4, 24, 64], "RAM section sizes or order")
    require(FLASH <= syms["__data_load"] <= FLASH + ref.flash_bytes - 4, "wrong data load region")


def check_abi(work, syms, features, base, image="probe.elf"):
    raw = section(work, ".ss_abi", image)
    table = calls(features)
    require(len(raw) == 8 * len(table), "Thumb veneer size")
    for i, (op, name) in enumerate(table):
        tail = b"\0\xde" if op in (7, 250) else b"\x70\x47"
        want = bytes([0x4f, 0xf0, op, 0x0c, 1, 0xdf]) + tail
        require(syms[name] == base + 8 * i and raw[8*i:8*i+8] == want, f"Thumb veneer {name}")


def instructions(work, syms):
    # GNU objdump with architectural register names. Resolve branch targets and
    # PC-relative literals by address rather than by a substring in a comment.
    rows = {}
    words = {}
    names = {value: name for name, value in syms.items()}
    for line in listing(work).splitlines():
        entry = re.match(r"\s*([0-9a-f]+):\s+(\S+)\s*(.*)", line)
        if not entry:
            continue
        addr, op, args = entry.groups()
        addr = int(addr, 16)
        args = "".join(args.split("@")[0].split())
        if op == ".word":
            words[addr] = int(args, 0)
        elif not op.startswith("."):
            rows[addr] = (op.split(".")[0], args)
    result = {}
    for addr, (op, args) in rows.items():
        if branch := re.fullmatch(r"([0-9a-f]+)<[^<>]+>", args):
            target = int(branch[1], 16)
            args = names.get(target, f"@{target:x}")
        if op in ("cbz", "cbnz") and (jump := re.fullmatch(r"(r[0-9]+),([0-9a-f]+)<[^<>]+>", args)):
            args = f"{jump[1]},@{int(jump[2], 16):x}"
        if pc := re.fullmatch(r"(r[0-9]+),\[pc,#(\d+)\]", args):
            literal = ((addr + 4) & ~3) + int(pc[2])
            args = f"{pc[1]},={words[literal]:x}"
        result[addr] = (op + " " + args).rstrip()
    return result


def expect(rows, syms, first, last, expected):
    group = [word for addr, word in rows.items() if syms[first] <= addr < syms[last]]
    for n, (actual, want) in enumerate(zip(group, expected)):
        require(actual == want, f"{first}[{n}]: expected {want}, found {actual}")
    require(len(group) == len(expected), f"{first}: unexpected instruction count")


def context(rows, syms, ref, protected, trace):
    def enter(slot):
        return ["push {r2,lr}", f"movs r0,#{slot}", "bl ss_arch_mask_enter",
                "ldmia sp!,{r2,lr}"] if trace else []

    def wrapped(target):
        return ["push {r2,lr}", "bl " + target, "ldmia sp!,{r2,lr}"]

    exit_irq = (wrapped("ss_arch_mask_leave") if trace else []) + ["cpsie i", "bx lr"]
    psp = ["mrs r0,PSP", "mov r1,lr"]
    save = ["cpsid i", *enter(2), *psp, "push {r0,lr}", "bl ss_arch_check_stack",
            "cmp r0,#0", "ldmia sp!,{r0,lr}", "beq bad_stack"]
    if ref.fpu:
        save.extend(["tst lr,#16", "it eq", "vstmdbeq r0!,{s16-s31}"])
    saved = "r4,r5,r6,r7,r8,r9,r10,r11"
    save.append("stmdb r0!,{" + saved + ",lr}")
    if protected:
        save.append("mov r1,lr")
    expect(rows, syms, "PendSV_Handler", "restore", save + ["bl ss_arch_switch"])
    restore = (["mov lr,r1", "ldmia r0!,{" + saved + "}", "adds r0,#4"] if protected else
               ["ldmia r0!,{" + saved + ",lr}"])
    if ref.fpu:
        restore += ["tst lr,#16", "it eq", "vldmiaeq r0!,{s16-s31}"]
        if protected:
            skip = single_address(rows, syms, "restore", "bad_stack", "msr PSP,r0")
            restore += [f"beq @{skip:x}", f"ldr r1,={syms['fp_zero']:x}", "vldmia r1,{s0-s31}",
                        "movs r1,#0", "vmsr fpscr,r1"]
    expect(rows, syms, "restore", "bad_stack", restore + ["msr PSP,r0", "isb sy", *exit_irq])
    expect(rows, syms, "bad_stack", "BusFault_Handler", ["mov r1,lr", "movs r2,#0", "b fault_entry"])
    expect(rows, syms, "BusFault_Handler", "fault_entry", [
        "cpsid i", *enter(4), "tst lr,#4", "ite eq", "mrseq r0,MSP", "mrsne r0,PSP", "mov r1,lr", "mrs r2,IPSR"])
    expect(rows, syms, "fault_entry", "ss_budget_irq" if protected else "ss_arch_irq",
           ["bl ss_arch_fault", "b restore"])
    if protected:
        expect(rows, syms, "ss_budget_irq", "ss_arch_irq",
               ["cpsid i", *enter(3), *wrapped("ss_arch_budget"), *exit_irq])
    # The MPU-only fill helper is a separate function after the external IRQ.
    # Do not consume any part of it as IRQ epilogue, or leave it unchecked.
    fill = "ss_arch_fill_blocks"
    require((fill in syms) == protected, "ss_arch_fill_blocks presence")
    expect(rows, syms, "ss_arch_irq", fill if protected else "ss_arch_idle", [
        "cpsid i", *enter(5), "mrs r0,IPSR", "subs r0,#16", *wrapped("ss_platform_irq"), *exit_irq])
    if protected:
        base = syms[fill]
        require(syms["ss_arch_idle"] == base + 22, "ss_arch_fill_blocks extent")
        store = "stmia r0!,{r2,r3,r4,r5}"
        expect(rows, syms, fill, "ss_arch_idle", [
            f"cbz r1,@{base + 20:x}", "push {r4,r5}", "mov r3,r2", "mov r4,r2", "mov r5,r2",
            store, store, "subs r1,#1", f"bne @{base + 10:x}", "pop {r4,r5}", "bx lr"])
    expect(rows, syms, "SysTick_Handler", "PendSV_Handler",
           ["cpsid i", *enter(1), *([] if protected else psp), *wrapped("ss_arch_tick"), *exit_irq])
    start = single_address(rows, syms, "SVC_Handler", "SysTick_Handler", "b restore") + 2
    expect(rows, syms, "SVC_Handler", "SysTick_Handler", [
        "cpsid i", "tst lr,#4", f"bne @{start:x}", "bl ss_arch_first", f"ldr r2,={syms['__msp_top']:x}",
        "msr MSP,r2", "b restore", *enter(0), *psp, "push {r2,lr}", "bl ss_arch_svc", "cmp r0,#0",
        "ldmia sp!,{r2,lr}", "bne restore", *exit_irq])


def single_address(rows, syms, first, last, word):
    hits = [addr for addr, ins in rows.items() if syms[first] <= addr < syms[last] and ins == word]
    require(len(hits) == 1, f"{first}: expected one {word}")
    return hits[0]


def reset(rows, syms, ref):
    body = [addr for addr in rows if syms["Reset_Handler"] <= addr < syms["SVC_Handler"]]
    require(len(body) >= 18, "truncated reset handler")
    expected = ["cpsid i", f"ldr r0,={syms['__data_load']:x}", f"ldr r1,={syms['__data_start']:x}",
                f"ldr r2,={syms['__data_end']:x}", "cmp r1,r2", f"bcs @{body[9]:x}",
                "ldr r3,[r0],#4", "str r3,[r1],#4", f"b @{body[4]:x}",
                f"ldr r1,={syms['__bss_start']:x}", f"ldr r2,={syms['__bss_end']:x}",
                "movs r3,#0", "cmp r1,r2", f"bcs @{body[16]:x}", "str r3,[r1],#4", f"b @{body[12]:x}"]
    if ref.fpu:
        expected += ["ldr r0,=e000ed88", "ldr r1,[r0,#0]", "orr r1,r1,#15728640", "str r1,[r0,#0]",
                     "dsb sy", "isb sy", "ldr r0,=e000ef34", "ldr r1,[r0,#0]",
                     "orr r1,r1,#2147483648", "bic r1,r1,#1073741824", "str r1,[r0,#0]"]
    expected += ["ldr r0,=e000ed08", f"ldr r1,={FLASH:x}", "str r1,[r0,#0]", "dsb sy", "isb sy",
                 "bl ss_arch_init", "cpsie i", "svc 0", "udf #0"]
    expect(rows, syms, "Reset_Handler", "SVC_Handler", expected)


def fixture(root, mcu, protected=False, trace=False):
    ref = DERIVED.get(mcu) or REFERENCES[mcu]
    irq = 28 if mcu in DERIVED else 50
    require(not protected or ref.protected, f"{mcu} has no Protected adapter")
    require(not trace or protected, "trace requires physical compare assembly")
    features = {"SS_MPU", "SS_TIME", "SS_LIFECYCLE", "SS_CYCLE_BUDGET"} if protected else {"SS_DIRECT_TICK"}
    if trace:
        features.add("SS_BUDGET_TRACE")
    with TemporaryDirectory(prefix="port-link-") as tmp:
        work = Path(tmp)
        prepare(root, work, ref, protected, trace)
        link(work, ref, features, irq)
        syms = symbols(work)
        check_vectors(work, ref, syms, protected, irq)
        check_abi(work, syms, features, FLASH + ((ref.irq_count + 16 + 7) // 8) * 32)
        rows = instructions(work, syms)
        reset(rows, syms, ref)
        context(rows, syms, ref, protected, trace)
        if protected and ref.fpu:
            offset = syms["fp_zero"] - syms["Reset_Handler"]
            require(offset >= 0 and section(work, ".text")[offset:offset + 128] == bytes(128),
                    "FP register reset data must be zero")
        artifact = sha256((work / "probe.elf").read_bytes()).hexdigest()
        link(work, ref, features, irq, negative=True)
    return {"mcu": mcu, "defines": sorted(features), "compare_irq":irq if protected else None, "vector_words": ref.irq_count + 16,
            "stack_overlap_rejected": True, "fixture_elf_sha256": artifact}


def veneers(root):
    # Object-only exercise of the complete ABI inventory, not a board profile.
    with TemporaryDirectory(prefix="port-svc-") as tmp:
        work = Path(tmp)
        shutil.copyfile(root / "arch/arm/syscalls.S", work / "syscalls.S")
        run(work, "gcc", "-mcpu=cortex-m3", "-mthumb", "-c", *["-D" + g for g in sorted(FEATURES)],
            "syscalls.S", "-o", "syscalls.o")
        check_abi(work, symbols(work, "syscalls.o"), FEATURES, 0, "syscalls.o")
        shutil.copyfile(root / "arch/arm/media.S", work / "media.S")
        for cpu in ("cortex-m4", "cortex-m7"):
            run(work, "gcc", "-mcpu=" + cpu, "-mthumb", "-c", "media.S", "-o", "media.o")
            require(symbols(work, "media.o").get("ss_driver_media_try") == 0
                    and section(work, ".ss_abi", "media.o") == bytes.fromhex("4ff09b0c01df7047"),
                    "optional media veneer bytes")
    return {"calls": len(calls(FEATURES)) + 1, "object_only": True, "optional_media": ["M4", "M7"]}
