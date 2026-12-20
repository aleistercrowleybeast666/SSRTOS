"""Review ARMv7E-M lifecycle images at the object boundary, without a probe.

This fixture-specific recognizer checks bytes, section/symbol relationships
and selected disassembly sequences. It does not lift code or infer WCET.
"""
from copy import deepcopy
import argparse
import json
import re
import struct
from common import LOCAL, ROOT, RESULTS, fingerprints, require, run, save, sha

IRQ = {"f407ve": 82, "g474rc": 102, "h743zi": 150}
CALLS = [*range(1, 9), *range(40, 45), *range(48, 54), 60, 61, 64, 65]
HANDLERS = ("Reset_Handler", "NMI_Handler", "HardFault_Handler", "MemManage_Handler",
            "BusFault_Handler", "UsageFault_Handler", None, None, None, None,
            "SVC_Handler", "DebugMon_Handler", None, "PendSV_Handler", "SysTick_Handler")
MASKS = {"Reset_Handler", "SVC_Handler", "SysTick_Handler", "PendSV_Handler",
         "BusFault_Handler", "ss_arch_irq", "fatal"}
UNMASKS = {"Reset_Handler", "SVC_Handler", "SysTick_Handler", "restore", "ss_arch_irq"}


def elf_data(path, expected):
    blob = path.read_bytes()
    require(sha(blob) == expected and blob[:7] == b"\x7fELF\x01\x01\x01", "unbound ELF")
    kind, cpu, _, entry, ph, sh, _, _, phsize, nph, shsize, nsh, index = struct.unpack_from(
        "<HH5I6H", blob, 16)
    require(kind == 2 and cpu == 40 and phsize == 32 and shsize == 40 and index < nsh
            and ph + nph*phsize <= len(blob) and sh + nsh*shsize <= len(blob), "ARM executable")
    headers = [struct.unpack_from("<10I", blob, sh + i*40) for i in range(nsh)]
    start, size = headers[index][4:6]
    names = blob[start:start + size]
    sections, loaded = {}, []
    for off, typ, flags, addr, pos, length, *_ in headers:
        if not flags & 2 or length == 0:
            continue
        require(off < len(names) and b"\x00" in names[off:] and length <= 1024 * 1024, "section name/size")
        name = names[off:names.index(0, off)].decode("ascii")
        require(name not in sections and addr + length <= 2**32, "ambiguous section")
        data = blob[pos:pos + length] if typ != 8 else b""
        require(typ == 8 or len(data) == length, "truncated section")
        sections[name] = (addr, flags, data)
    for i in range(nph):
        typ, pos, vma, lma, files, mem, flags, _ = struct.unpack_from("<8I", blob, ph + 32*i)
        if typ == 1:
            require(mem >= files and pos + files <= len(blob), "truncated load")
            loaded.append((vma, lma, mem, flags, blob[pos:pos + files]))
    names = {}
    for addr, label in re.findall(r"^([0-9a-fA-F]+) \w (\S+)$", run("arm-none-eabi-nm", path), re.M):
        # The linker may repeat local Rust constants. Only selected unique
        # public symbols and the assembly labels below are consumed.
        if label in names:
            names[label] = None
        else:
            names[label] = int(addr, 16)
    return dict(symbols=names, sections=sections, loads=loaded, entry=entry)


def within(lo, length, start, stop):
    return start <= lo < lo + length <= stop


def check_layout(board, image, firmware, apps, binary, pc):
    syms, sect = firmware["symbols"], firmware["sections"]
    flash, ram = image["flash"], image["ram"]
    fb, rb = flash["base"], ram["base"]
    kernel_stop = flash["kernel_limit"]
    top, floor = syms["__msp_top"], syms["__msp_floor"]
    require(top % 8 == 0 and rb < floor < top <= rb + ram["capacity"] and
            top - floor == ram["msp"] and fb == 0x08000000 and len(binary) <= flash["capacity"],
            "privileged RAM reservation")
    vectors = sect[".vectors"]
    require(vectors[:2] == (fb, 2) and vectors[2] == binary[:len(vectors[2])] and
            len(vectors[2]) == 4 * (16 + IRQ[board]), "vector data")
    v = list(struct.unpack(f"<{16+IRQ[board]}I", vectors[2]))
    text, attributes, content = sect[".text"]
    require(attributes == 6 and within(text, len(content), fb, kernel_stop) and
            content == binary[text-fb:text-fb+len(content)], "privileged text")
    require(v[0] == top and firmware["entry"] == v[1], "initial MSP and reset")
    for name, address in zip([*HANDLERS, *(["ss_arch_irq"]*IRQ[board])], v[1:], strict=True):
        if name is None:
            require(address == 0, "reserved vector")
        else:
            require(address == syms[name] + 1 and address & 1 and
                    within(address-1, 2, text, text+len(content)), "handler vector")
    require(len(firmware["loads"]) == 2 + len(apps), "unexpected system LOAD")
    parts = {}
    for ix, (ref, app) in enumerate(zip(image["applications"], apps, strict=True)):
        part = ref["partition"]
        name = ref["name"]
        code, data = part["flash"], part["ram"]
        ce, de = code + part["flash_bytes"], data + part["ram_bytes"]
        require(within(code, ce-code, kernel_stop, fb+flash["capacity"])
                and within(data, de-data, top, rb+ram["capacity"]), "partition reaches TCB")
        for lo, hi, low, high in parts.values():
            require((hi <= code or lo >= ce) and (high <= data or low >= de), "overlapping app")
        parts[name] = (code, ce, data, de)
        thread, = ref["threads"]
        stack, = part["stacks"]
        entry = app["symbols"][thread["name"]]
        require(within(stack, thread["bytes"], data, de) and stack % 32 == 0 and
                thread["bytes"] >= 32 + 100 + 104 + 4, "stack and guard")
        require(thread["name"] not in syms and within(entry, 2, code, ce)
                and entry + 1 == app["entry"] and entry % 2 == 0, "app entry")
        require(len(app["loads"]) == 2 and sorted(x[3] for x in app["loads"]) == [5, 6],
                "application RX/RW")
        for vma, lma, mem, flags, payload in app["loads"]:
            if flags == 5:
                require(vma == lma == code and mem == len(payload)
                        and within(entry, 2, code, code+mem), "code flags")
            else:
                require(within(vma, mem, data, stack), "RW load must not reach stack")
            if payload:
                require(within(lma, len(payload), code, ce) and
                        payload == binary[lma-fb:lma-fb+len(payload)], "independent app LOAD")
            else:
                require(flags == 6, "empty RX segment")
        item = sect[f".app{ix}"]
        require(item[:2] == (code, 6) and sha(item[2]) == ref["bin_sha256"] and
                (code, code, len(item[2]), 5, item[2]) in firmware["loads"], "embedded image")
        if name == "worker":
            base, mode, raw = app["sections"][".text"]
            require(mode == 6 and within(pc, 2, base, base+len(raw))
                    and raw[pc-base:pc-base+2] == binary[pc-fb:pc-fb+2] == b"\x00\xde",
                    "recorded PC must point to the intended UDF")
    require(set(parts) == {"worker","supervisor"}, "fixture changed")
    for vma, lma, mem, flags, payload in firmware["loads"]:
        require(payload == binary[lma-fb:lma-fb+len(payload)] and flags in (5, 6), "firmware LOAD")
        if lma < kernel_stop:
            require(within(lma, len(payload), fb, kernel_stop), "privileged load reaches app")
            if flags == 6:
                require(within(vma, mem, rb, floor), "kernel RAM reaches exception stack")
            else:
                require(vma == lma == fb and mem == len(payload), "unexpected kernel executable")
    abi = b"".join(struct.pack("<4H", 0xf04f, 0x0c00 | n, 0xdf01,
                              0xde00 if n == 7 else 0x4770) for n in CALLS)
    for art in [firmware, *apps]:
        addr, flags, payload = art["sections"][".ss_abi"]
        require(flags == 6 and payload == abi == binary[addr-fb:addr-fb+len(abi)]
                and art["symbols"]["ss_kernel_thread_exit"] == addr + 48, "SVC stubs or exit offset")
    zero = syms["fp_zero"] - fb
    require(0 <= zero and zero + 128 <= kernel_stop - fb and binary[zero:zero+128] == bytes(128),
            "FP clear data")
    return dict(vector_count=len(v), vectors=sha(vectors[2]), text=sha(content),
                msp=[floor, top], abi=sha(abi), recorded_udf_pc=pc, application_ranges=parts)


def disassembly(path):
    text = run("arm-none-eabi-objdump", "-d", "-j", ".text", "--no-show-raw-insn", path)
    functions, owner = {}, None
    for line in text.splitlines():
        header = re.match(r"^[0-9a-f]+ <([^>]+)>:$", line)
        if header:
            owner = header[1]
            if owner.startswith("_ZN7runtime5fatal17h"):
                owner = "fatal"
            elif owner.startswith("_ZN7runtime3mpu8activate17h"):
                owner = "activate"
            functions.setdefault(owner, [])
            continue
        insn = re.match(r"^\s*([0-9a-f]+):\s+(.+)$", line)
        if insn and owner:
            body = " ".join(insn[2].split("@")[0].split())
            functions[owner].append((int(insn[1], 16), body))
    return functions


def inspect(functions, raw, fw):
    disabled, enabled, control = {}, {}, []
    for name, lines in functions.items():
        for address, body in lines:
            if body.startswith(("cpsid", "cpsie")):
                sites = disabled if body.startswith("cpsid") else enabled
                require(body.endswith(" i") and name not in sites, "unexpected interrupt mask site")
                sites[name] = address
            if re.match(r"msr (PRIMASK|BASEPRI|FAULTMASK)", body, re.I):
                raise ValueError("unexpected mask register write")
            if body.startswith("msr CONTROL"):
                control.append(name)
    require(disabled.keys() == MASKS and enabled.keys() == UNMASKS and control == ["activate"],
            "masking or privilege change inventory")
    bodies = {k:[op for _, op in lines] for k, lines in functions.items()}
    expected = ["mrs r1, CONTROL", "bic.w r1, r1, #1", "orr.w r1, r1, r0", "msr CONTROL, r1", "isb sy"]
    i = bodies["activate"].index("mrs r1, CONTROL")
    require(bodies["activate"][i:i+5] == expected, "CONTROL synchronization")
    checks = {
        "SVC_Handler": ["ss_arch_first","ss_arch_svc"], "SysTick_Handler": ["ss_arch_tick"],
        "PendSV_Handler": ["ss_arch_check_stack","ss_arch_switch"], "ss_arch_irq": ["ss_platform_irq"],
        "fault_entry": ["ss_arch_fault"],
    }
    for name, calls in checks.items():
        edges = [op.split("<")[-1].rstrip(">") for op in bodies[name] if op.startswith(("bl ", "blx "))]
        require(edges == calls, "exception call targets")
    pend, restore = bodies["PendSV_Handler"], bodies["restore"]
    require(pend[:4] == ["cpsid i","mrs r0, PSP","mov r1, lr","push {r0, lr}"]
            and pend[7].endswith("<bad_stack>") and pend[7].startswith("beq.")
            and pend[8:-1] == ["tst.w lr, #16","it eq","vstmdbeq r0!, {s16-s31}",
                               "stmdb r0!, {r4, r5, r6, r7, r8, r9, sl, fp, lr}", "mov r1, lr"]
            and pend[-1].endswith("<ss_arch_switch>"), "context save")
    require(restore[:6] == ["mov lr, r1", "ldmia.w r0!, {r4, r5, r6, r7, r8, r9, sl, fp}",
                            "adds r0, #4", "tst.w lr, #16", "it eq", "vldmiaeq r0!, {s16-s31}"]
            and restore[6].startswith("beq.") and restore[6].endswith("<restore+0x20>")
            and restore[7].startswith("ldr r1, [pc,")
            and restore[8:] == ["vldmia r1, {s0-s31}", "movs r1, #0", "vmsr fpscr, r1",
                                "msr PSP, r0", "isb sy", "cpsie i", "bx lr"], "context restore")
    pos = bodies["fatal"].index("wfi")
    # M7 has alignment padding after the branch. Check the immediate
    # successor and its actual backward target instead of the last word.
    loop = re.fullmatch(r"b[.]n ([0-9a-f]+) <[^>]+>", bodies["fatal"][pos+1])
    require(loop and int(loop[1], 16) == functions["fatal"][pos-2][0]
            and bodies["fatal"][pos-2:pos] == ["ldr r1, [sp, #4]", "ldr r0, [sp, #0]"],
            "fatal wait loop")
    literal, body = functions["restore"][7]
    field = re.fullmatch(r"ldr r1, \[pc, #(\d+)\]", body)
    require(field, "FP literal addressing mode")
    delta = int(field[1])
    offset = ((literal + 4) & ~3) + delta - fw["symbols"]["ss_arch_vectors"]
    require(0 <= offset <= len(raw)-4 and struct.unpack_from("<I", raw, offset)[0]
            == fw["symbols"]["fp_zero"], "FP clear source literal")
    return {"mask_sites":disabled, "unmask_sites":enabled, "control_write":functions["activate"][i+3][0],
            "selected_calls":checks}


def denied(function, *args):
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError("missed invalid image or disassembly control")


def audit(board, ref):
    folder = LOCAL / f"targets/{board}-lifecycle/.ss/protected-dev"
    record = json.loads((ROOT / ref["hardware_record"]).read_bytes())
    obs = record["observation"]
    require(record["hardware"] and obs["matched_elf"] and obs["elf"] == ref["elf"]
            and obs["status"] == ref["status"] == "PROTECTED_DEV_UNVERIFIED", "wrong specimen")
    image = json.loads((folder/"image.json").read_bytes())
    raw = (folder/"firmware.bin").read_bytes()
    require(sha(raw) == ref["bin"], "BIN identity")
    evidence = json.loads((RESULTS/"admission.json").read_bytes())["fixtures"][board]
    path = folder/"firmware.elf"
    fw = elf_data(path, ref["elf"])
    apps = [elf_data(folder/f"app_{i}/app.elf", evidence["apps"][app]["elf"])
            for i, app in enumerate(("worker", "supervisor"))]
    pc = obs["events"][0]["pc"]
    values = check_layout(board, image, fw, apps, raw, pc)
    asm = disassembly(path)
    review = inspect(asm, raw, fw)
    for owner, pos in [("PendSV_Handler", 9), ("restore", 0), ("restore", 12),
                       ("SysTick_Handler", 2), ("ss_arch_irq", 0),
                       ("activate", next(i for i, (_, v) in enumerate(asm["activate"]) if v == "isb sy"
                                         and asm["activate"][i-1][1].startswith("msr CONTROL")))]:
        altered = list(asm[owner])
        altered[pos] = (altered[pos][0], "nop")
        denied(inspect, asm | {owner:altered}, raw, fw)
    for edit in ("ram", "stack", "vector", "wx", "abi", "entry", "metadata"):
        bad = deepcopy(image)
        kernel, users = deepcopy(fw), deepcopy(apps)
        blob = bytearray(raw)
        if edit == "ram":
            bad["applications"][0]["partition"]["ram"] = fw["symbols"]["__msp_floor"]
        elif edit == "stack":
            bad["applications"][0]["partition"]["stacks"][0] += 32
        elif edit == "vector":
            # Mutate both views to exercise the vector policy, not just equality.
            start, attr, content = kernel["sections"][".vectors"]
            blob[4*11] ^= 1
            kernel["sections"][".vectors"] = (start, attr, bytes(blob[:len(content)]))
        elif edit == "wx":
            a,b,c,_,e = users[0]["loads"][0]
            users[0]["loads"][0] = (a,b,c,7,e)
        elif edit == "abi":
            addr, flags, b = users[1]["sections"][".ss_abi"]
            users[1]["sections"][".ss_abi"] = (addr, flags, b[:-1])
        elif edit == "entry":
            users[0]["entry"] = fw["entry"]
        else:
            kernel["symbols"]["Worker_Run"] = fw["entry"]
        denied(check_layout, board, bad, kernel, users, bytes(blob), pc)
    denied(check_layout, board, image, fw, apps, raw, pc+2)
    print(f"PASS {board}: {values['vector_count']} vectors, 3 ABI copies, 14 negative controls")
    return dict(elf=ref["elf"], **values, **review)


def main(check):
    targets = json.loads((RESULTS/"targets.json").read_bytes())["fixtures"]
    files = [__file__, "arch/arm/entry.S", "arch/arm/syscalls.S", "arch/arm/frame.rs",
             "arch/arm/mpu.rs", "arch/arm/runtime.rs", RESULTS/"targets.json", RESULTS/"admission.json"]
    files += [targets[board][0]["hardware_record"] for board in IRQ]
    save("binary.json", {"scope": "three lifecycle firmware images only, static inspection",
                         "objdump": run("arm-none-eabi-objdump", "--version").splitlines()[0],
                         "inputs": fingerprints(files), "operations":CALLS,
                         "fixtures": {b:audit(b, targets[b][0]) for b in IRQ},
                         "exhaustive_reachability":False, "machine_code_proof":False,
                         "maximum_nonpreemptible":None}, check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(parser.parse_args().check)
