"""Explicit CMSIS-DAP selection for the SSRTOS bench. No option-byte writes."""
from dataclasses import dataclass
import re
import struct
import clock_bench
import time
import subprocess
import stm32_targets


@dataclass(frozen=True)
class Device:
    target: str
    part: int
    device: int
    kib: int
    size_register: int
    rcc_cfgr: int
    sws_mask: int
    hsi: int
    ram: int
    main_kib: int = 0

    @property
    def id_register(self):
        if self.part==0xc60:
            return 0x40015800
        return 0x5c001000 if self.device == 0x450 else 0xe0042000


DEVICES = stm32_targets.profiles(Device)


def interface(serial, speed=500):
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,64}", serial) or speed not in (500, 1000, 2000):
        raise ValueError("invalid CMSIS-DAP probe selection")
    return ["openocd", "-c", "bindto 127.0.0.1", "-c", "gdb port disabled",
            "-c", "tcl port disabled", "-c", "telnet port disabled",
            "-f", "interface/cmsis-dap.cfg", "-c", "cmsis-dap backend usb_bulk",
            "-c", f"adapter serial {serial}", "-c", "transport select swd",
            "-c", f"adapter speed {speed}", "-c", "reset_config none"]


def require(expression, what):
    return 'if {!(' + expression + ')} {error "SSRTOS ' + what + '"}'


def identity(mcu, writing=False, core_only=False):
    d = DEVICES[mcu]
    code = ["proc ss_read {addr bits} {return [lindex [read_memory $addr $bits 1] 0]}"]
    pair = ["set part [ss_read 0xe000ed00 32]",
            f"set device [ss_read {d.id_register:#x} 32]"]
    checks = [require(f"(($part >> 4) & 4095) == {d.part}", "CPU mismatch"),
              require(f"($device & 4095) == {d.device}", "device family mismatch")]
    if d.device == 0x450:
        # A sleeping H743 MEM-AP sometimes repeats the same word across
        # distinct registers. Discard only those impossible pairs. Reject
        # every distinct mismatch, including changes in the revision bits.
        body = [*pair, "if {$part == $device} {continue}", *checks,
                require("$hits == 0 || ($part == $cpu0 && $device == $dev0)", "identity changed"),
                "set cpu0 $part", "set dev0 $device", "incr hits"]
        code += ["set hits 0", "set cpu0 0", "set dev0 0",
                 "for {set n 0} {$n < 24 && $hits < 2} {incr n} {" + "; ".join(body) + "}",
                 require("$hits == 2", "incoherent core and family reads")]
    else:
        code.extend([pair[0], checks[0], pair[1], checks[1]])
    if core_only:
        return code + ['echo [format "SS_CORE %08x %08x" $part $device]']
    if writing:
        # G4 can read as zero during sleep. Validate the density while halted
        # before any erase, after checking the selected core and family twice.
        code.extend(["echo SS_BEFORE_RESET", "reset halt",
                     require("[ss_read 0xe000ed00 32] == $part", "halted CPU mismatch"),
                     require(f"[ss_read {d.id_register:#x} 32] == $device", "halted device mismatch")])
    code.append(f"set size [ss_read {d.size_register:#x} 16]")
    allowed = "$size == 256 || $size == 512" if mcu == "STM32G474RCT6" else f"$size == {d.kib}"
    code.append(require(allowed, "Flash density mismatch"))
    if not writing:
        # During WFI the F4 can return stale AHB values for peripheral reads.
        # Live observations only claim core ID, family and the factory density.
        code.append('echo [format "SS_LIVE %08x %08x %u" $part $device $size]')
        return code
    if d.target == "stm32f4x":
        sectors = 4 + 1 + (d.kib - 128) // 128
        mask = (1 << sectors) - 1
        code.extend(["set opt [ss_read 0x40023c14 32]", "set rdp [expr {($opt >> 8) & 255}]",
                     f"set wp [expr {{(($opt >> 16) & {mask}) != {mask}}}]"])
        if d.device in (0x423,0x433,0x431):
            code.append(require("($opt & 0x80000000) == 0", "unexpected F4 protection mode"))
    elif d.device == 0x410:
        # PM0075 read-only OBR and WRPR. Keep RDPRT as the actual bit, not a synthetic RDP byte.
        code.extend(["set opt [ss_read 0x4002201c 32]", "set rdp [expr {($opt >> 1) & 1}]",
                     require("($opt & 1) == 0", "invalid F1 option complement"),
                     "set wp [expr {([ss_read 0x40022020 32] & 0xffffffff) != 0xffffffff}]"])
    elif d.device == 0x450:
        wrp = "[ss_read 0x52002038 32]"
        if d.kib == 2048:
            wrp += " & [ss_read 0x52002138 32]"
        code.extend(["set opt [ss_read 0x5200201c 32]", "set rdp [expr {($opt >> 8) & 255}]",
                     f"set wp [expr {{({wrp} & 255) != 255}}]"])
        if writing:
            code.append(require("($opt & 0x80000000) == 0", "unexpected H7 bank swap"))
    elif d.device in (0x453,0x493,0x460,0x468,0x479):
        # One bank only. G4 categories 2 and 4 have 6- and 7-bit WRP fields.
        mask={0x453:15,0x479:127}.get(d.device,63)
        code.extend(["set opt [ss_read 0x40022020 32]", "set rdp [expr {$opt & 255}]",
                     "set wp 0",f"set endmask {mask}",
                     "foreach a {0x4002202c 0x40022030} {"
                     "set zone [ss_read $a 32]; if {($zone & $endmask) <= (($zone >> 16) & $endmask)} {set wp 1}}"])
    elif d.device == 0x469:
        code.extend(["set opt [ss_read 0x40022020 32]", "set rdp [expr {$opt & 255}]",
                     "set wp 0",
                     "foreach a {0x4002202c 0x40022030 0x4002204c 0x40022050} {"
                     "set zone [ss_read $a 32]; if {($zone & 127) <= (($zone >> 16) & 127)} {set wp 1}}"])
    else:
        raise ValueError("missing protection-status rule")
    code.append('echo [format "SS_ID %08x %08x %u %02x %u" $part $device $size $rdp $wp]')
    clear = 0 if d.device == 0x410 else 170
    code.append(require(f"$rdp == {clear} && $wp == 0", "Flash read or write protection active"))
    return code


def memory_command(serial, mcu, extra=(), core_only=False):
    # No target-specific examine event, no halt, reset, or target memory writes.
    code = ["swd newdap ss cpu", "dap create ss.dap -chain-position ss.cpu",
            "target create ss.mem mem_ap -dap ss.dap -ap-num 0", "init",
            *identity(mcu, core_only=core_only), *extra, "shutdown"]
    return interface(serial) + ["-c", "; ".join(code)]


def examination_alias(log):
    # Do not retry any protection error, unrecognised device, or partial
    # operation. Only the Cortex-M7 examination reading the *family* word
    # instead of CPUID is transient. No reset/halt or flash has begun.
    if any(tag in log for tag in ("SS_BEFORE_RESET", "SS_CORE", "SS_ID", "SS_VERIFIED", "SSRTOS")):
        return False
    errors = [line.strip() for line in log.splitlines() if "Error:" in line]
    return (len(errors) == 3 and
            re.fullmatch(r"Error: \[stm32h7x.cpu0\] Cortex-M CPUID: 0x[0-9a-fA-F]{5}450 is unrecognized", errors[0]) is not None and
            errors[1:] == ["Error: [stm32h7x.cpu0] Examination failed", "Error: Target not examined yet"] and
            log.rstrip().endswith("failed to read memory"))


def invoke(cmd, cwd=None, timeout=25, *, retry_examine=False):
    for attempt in range(5):
        result = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout)
        log = (result.stdout + result.stderr).decode("utf-8", "replace")
        if not result.returncode and "Error:" not in log:
            return ("SS_EXAMINE_ALIAS\n" * attempt) + log
        if attempt == 4 or not retry_examine or not examination_alias(log):
            raise RuntimeError(log[-3500:])
        time.sleep(0.11 + 0.053 * attempt)
    raise RuntimeError("unreachable SWD retry limit")


def summary(log):
    found = re.findall(r"(?m)^SS_ID ([0-9a-fA-F]+) ([0-9a-fA-F]+) (\d+) ([0-9a-fA-F]+) ([01])\s*$", log)
    if len(found) != 1:
        raise ValueError("missing or ambiguous SWD identity")
    cpu, device, size, rdp, wp = found[0]
    return {"cpuid": cpu, "idcode": device, "flash_kib_observed": int(size),
            "rdp": rdp, "write_protection": wp == "1"}


def confirm_core(serial, mcu):
    log = invoke(memory_command(serial, mcu, core_only=True))
    rows = re.findall(r"(?m)^SS_CORE ([0-9a-fA-F]+) ([0-9a-fA-F]+)\s*$", log)
    if len(rows) != 1:
        raise ValueError("missing or ambiguous SWD core identity")
    return {"cpuid": rows[0][0], "idcode": rows[0][1]}


def identify(serial, mcu):
    log = invoke(memory_command(serial, mcu))
    found = re.findall(r"(?m)^SS_LIVE ([0-9a-fA-F]+) ([0-9a-fA-F]+) (\d+)\s*$", log)
    if len(found) != 1:
        raise ValueError("missing or ambiguous live SWD identity")
    cpu, device, size = found[0]
    return {"cpuid": cpu, "idcode": device, "flash_kib_observed": int(size)}


def main_sram_kib(part):
    return part.main_kib or {0x410:20,0x413:128,0x423:64,0x433:96,0x431:128,0x450:512,0x469:96,0x453:12,0x493:24,0x460:36}[part.device]


def flash_ranges(raw, mcu, declared):
    d = DEVICES[mcu]
    if raw[:6] != b"\x7fELF\x01\x01" or not 4096 <= declared <= d.kib * 1024:
        raise ValueError("unexpected image or declared capacity")
    table, = struct.unpack_from("<I", raw, 28)
    width, count = struct.unpack_from("<HH", raw, 42)
    if width != 32 or not 1 <= count <= 128:
        raise ValueError("unexpected program header table")
    ranges = []
    for i in range(count):
        kind, offset, _, base, length = struct.unpack_from("<5I", raw, table + i * width)
        if kind == 1 and length:
            if not (0x08000000 <= base < base + length <= 0x08000000 + declared
                    and offset + length <= len(raw)):
                raise ValueError("non-Flash segment or segment outside nominal MCU density")
            # RC dual-bank geometry varies. This profile only programs the
            # common, contiguous first 128 KiB, including the reset vector.
            if mcu == "STM32G474RCT6" and base + length > 0x08020000:
                raise ValueError("RC board bench is limited to first 128 KiB")
            ranges.append((base, raw[offset:offset + length]))
    if not ranges or min(a for a, _ in ranges) != 0x08000000:
        raise ValueError("missing reset image")
    return sorted(ranges)


def programming_script(mcu, extent=None):
    # Use the reset HSI. Do not request the default reset-init PLL change.
    d = DEVICES[mcu]
    code = ["init", *identity(mcu, True)]
    if d.device == 0x469 and d.kib < 512:
        # RM0440 category 3. Bank 2 starts at +256 KiB even on smaller
        # densities. An image crossing the first bank needs single-bank mode.
        if extent is None:
            extent = d.kib * 1024
        if not 0 < extent <= d.kib * 1024:
            raise ValueError("image outside nominal G4 Flash")
        if extent > d.kib * 512:
            code.append(require("($opt & 0x00400000) == 0", "G4 image crosses dual-bank Flash gap"))
    code += ["flash write_image erase firmware.elf", "verify_image firmware.elf",
             "echo SS_VERIFIED", "reset run", "shutdown"]
    return "; ".join(code)


def program_command(serial, mcu, extent=None):
    code = programming_script(mcu, extent)
    return interface(serial) + ["-f", "target/" + DEVICES[mcu].target + ".cfg",
                                "-c", "reset_config none", "-c", "adapter speed 500" if DEVICES[mcu].device == 0x450 else "adapter speed 1000",
                                "-c", code]

def address_of(elf, symbol, length, lo, hi):
    nm = subprocess.check_output(["arm-none-eabi-nm", "-S", elf], text=True, timeout=10)
    matches = [line.split() for line in nm.splitlines() if line.endswith(" " + symbol)]
    if len(matches) != 1 or len(matches[0]) != 4:
        raise ValueError("missing or ambiguous RAM report")
    addr, size = [int(x, 16) for x in matches[0][:2]]
    if size != length or addr % 4 or not lo <= addr < addr + size <= hi:
        raise ValueError("unexpected report allocation")
    return addr


def stable_publications(rows, words):
    """Accept complete reports only between two equal, nonzero commit reads.

    Partition, lock, stepped and ADC reports. Word 2 is a sticky
    error. Word 7 is cleared before publishing and written last. Its copy
    at the tail and the raw round counter are independent integrity checks.
    """
    stable = []
    if not rows or words < 9:
        raise ValueError("missing publication group")
    for packet in rows:
        if len(packet) != words + 2 or any(type(w) is not int or not 0 <= w <= 0xffffffff for w in packet):
            raise ValueError("malformed bracketed SWD publication")
        before, *report, after = packet
        if report[2]:
            # Do not turn a corrupt-looking header into a pass. Capture
            # enough of the bounded report to diagnose a repeated SWD word.
            repeated = report.count(report[2])
            error = ValueError(f"failure during SWD publication {report[2]:#x}")
            error.add_note(f"same_word={repeated}/{words}, before={before:#x}, after={after:#x}, "
                           f"magic={report[0]:#x}, version={report[1]:#x}, round={report[3]:#x}, "
                           f"head={report[7]:#x}, tail={report[-1]:#x}")
            raise error
        if not before or before != after:
            continue
        if not before == report[3] == report[7] == report[-1]:
            raise ValueError("inconsistent report between stable commit reads")
        stable.append(report)
    if not stable:
        # Keep enough evidence to distinguish a publisher in progress
        # (all-zero commits) from changing/invalid SWD reads. Still reject.
        markers = [(p[0], p[4], p[8], p[-2], p[-1]) for p in rows]
        error = ValueError("no complete publication between commit reads")
        error.add_note(f"before/round/head/tail/after {markers[:4]}")
        raise error
    return stable


def read_status(serial, model, address, words, seconds, ranges, folder, halt_check=False, *,
                phase_scan=False, frozen_trace=None, bracket_commit=False, pll=None):
    if not 0.1 <= seconds <= 3600 or not 1 <= words <= 64:
        raise ValueError("invalid board observation interval or report width")
    part = DEVICES[model]
    sample = 'echo "SS_DATA [read_memory ' + hex(address) + ' 32 ' + str(words) + ']"'
    if bracket_commit:
        if words < 9 or not phase_scan:
            raise ValueError("expected publication layout and phase sampling")
        # Three separate SWD transactions. A burst alone can combine an
        # old rounds word with two later commit words from the next frame.
        commit = f"[read_memory {address + 7 * 4:#x} 32 1]"
        sample = (f"set ss_before {commit}; set ss_body [read_memory {address:#x} 32 {words}]; "
                  f'set ss_after {commit}; echo "SS_DATA $ss_before $ss_body $ss_after"')
    # Compare every byte with the clean ordinary ELF before accepting RAM data.
    commands = [f"dump_image part{i}.bin {a:#x} {len(b)}" for i, (a, b) in enumerate(ranges)]
    commands += ['echo [format "SS_CPU %08x %08x %08x %08x %08x" [ss_read 0xe000ed08 32] '
                 '[ss_read 0xe000e014 32] [ss_read 0xe000ed28 32] '
                 f'[ss_read {part.rcc_cfgr:#x} 32] [ss_read 0xe000ed14 32]]']
    pll_reads = []
    if pll is not None:
        if pll != clock_bench.PLANS[model] or not halt_check:
            raise ValueError("PLL register verification requires the reviewed model and --halt-check")
        pll_reads = [f'echo [format "SS_RCC {a:x} %08x" [ss_read {a:#x} 32]]' for a, _, _ in pll.registers]
        commands.extend(pll_reads)
    if frozen_trace is not None:
        # Dedicated SSBT1 kernel allocation. Under --halt-check the stopped
        # target cannot finish gathering data: the decoder still requires
        # both copies to be identical, complete and sealed before use.
        lo, size = frozen_trace
        if size != 16480 or lo % 4 or not (0x20000000 <= lo < lo + size <= 0x20020000
                                          or 0x24000000 <= lo < lo + size <= 0x24080000):
            raise ValueError("bad SSBT1 allocation")
        commands += [f"dump_image sample{i}.bin {lo:#x} {size}" for i in (0, 1)]
    initial = list(commands)
    batch = "for {set i 0} {$i < 8} {incr i} {" + sample + "}"
    if phase_scan:
        # A USB read and a periodic producer can become phase locked.
        # Try four distinct sampling phases. Still reject every split
        # publication, fault marker and pair without confirmed progress.
        batch = "; sleep 1; ".join([batch] * 4)
    commands += [batch, f"sleep {int(1000 * seconds)}", 'echo "SS_LATER"', batch]
    if halt_check:
        # During WFI even RAM reads can be stale. Pause for the snapshots,
        # always resume on errors and run without probe polls between them.
        def snapshot(body):
            return ["halt 3000", "set err [catch {" + "; ".join(body) + "} why]",
                    "resume", "if {$err} {error $why}"]
        during = [*identity(model), *initial, sample, sample]
        code = ["init", *identity(model, core_only=True), *snapshot(during),
                f"sleep {int(1000 * seconds)}", 'echo "SS_LATER"',
                *snapshot([*pll_reads, sample, sample]), "shutdown"]
        cmd = interface(serial) + ["-f", "target/" + part.target + ".cfg",
                                   "-c", "reset_config none", "-c", "adapter speed 500", "-c", "; ".join(code)]
    else:
        cmd = memory_command(serial, model, commands)
    log = invoke(cmd, cwd=folder, timeout=int(seconds) + 65,
                 retry_examine=halt_check and part.device == 0x450)
    for i, (_, segment) in enumerate(ranges):
        if (folder / f"part{i}.bin").read_bytes() != segment:
            raise ValueError("target differs from the verified ELF")
    match = re.search(r"(?m)^SS_CPU ([0-9a-fA-F ]+)", log)
    if not match:
        raise ValueError("missing CPU status")
    vtor, reload, cfsr, cfgr, ccr = [int(v, 16) for v in match.group(1).split()]
    if vtor != 0x08000000 or cfsr != 0:
        raise ValueError(f"unexpected VTOR {vtor:#x} or CFSR {cfsr:#x}")
    info = {"vtor": hex(vtor), "ccr": hex(ccr), "systick_load": reload, "cfsr": cfsr, "rcc_cfgr_raw": hex(cfgr),
            "hsi_field": None if not halt_check and part.target in ("stm32f4x","stm32g4x") else cfgr & part.sws_mask == part.hsi,
            "matched_elf": True}
    if log.count("SS_EXAMINE_ALIAS"):
        info["examine_retries"] = log.count("SS_EXAMINE_ALIAS")
    if halt_check:
        sizes = re.findall(r"(?m)^SS_LIVE [0-9a-fA-F]+ [0-9a-fA-F]+ (\d+)\s*$", log)
        if len(sizes) != 1 or info["hsi_field"] != (pll is None):
            raise ValueError("unconfirmed density or unexpected SYSCLK")
        info.update(flash_kib_observed=int(sizes[0]), halted_before_sampling=True, halted_for_snapshots=True)
    else:
        info.update(halted_before_sampling=False, halted_for_snapshots=False)
    if pll is not None:
        for block in log.split("SS_LATER"):
            regs = re.findall(r"(?m)^SS_RCC ([0-9a-fA-F]+) ([0-9a-fA-F]+)", block)
            if len(regs) != len(pll.registers):
                raise ValueError("missing PLL clock observation")
            values = {hex(int(a, 16)): hex(int(v, 16)) for a, v in regs}
            pll.check(values)
            if "pll_registers" not in info:
                info["pll_registers"] = values
            else:
                info["pll_registers_later"] = values
    groups = []
    for block in log.split("SS_LATER"):
        rows = [[int(w, 0) for w in line.split()] for line in re.findall(r"(?m)^SS_DATA ([0-9a-fA-Fx ]+)", block)]
        if bracket_commit:
            count = len(rows)
            if count != (2 if halt_check else 32):
                raise ValueError("incomplete publication polling history")
            rows = stable_publications(rows, words)
            info.setdefault("publication_checks", []).append(dict(attempts=count, stable=len(rows)))
        if not rows or any(len(row) != words for row in rows):
            raise ValueError("missing board status")
        groups.append(rows)
    if len(groups) != 2:
        raise ValueError("missing second observation")
    return info, groups


def observe(serial, model, elf, ranges, test, seconds, halt_check=False, image=None, out=None):
    part = DEVICES[model]
    words = 12 if test == "bench_qspi" else 8
    if test == "bench_timer":
        words = 14
    if test == "bench_adc":
        words = 43
    if test == "bench_dma":
        words = 16
        if halt_check or not image or not image["dma_staging"]:
            raise ValueError("DMA requires an aligned allocation and non-halting observation")
    symbol = "ss_dma_staging" if test == "bench_dma" else "s_bench_report"
    if test == "bench_events":
        symbol = "s_events_report"
    if test == "bench_frames":
        symbol = "s_frames_report"
    if test == "bench_blocks":
        if image is None or out is None:
            raise ValueError("missing block pool identity")
        address = application_symbol(out, elf.parent, image, "exchange", "s_blocks_report", words * 4)
        app, = image["applications"]
        if app.get("ipc_pool_payload") != 208 or address < app["ipc_pool_base"] + 208:
            raise ValueError("unexpected private block pool layout")
    elif test == "bench_timer":
        if image is None or out is None:
            raise ValueError("missing timer application identity")
        address = application_symbol(out, elf.parent, image, "clocked", symbol, words * 4)
    elif test == "bench_adc":
        if image is None or out is None:
            raise ValueError("missing reference application identity")
        address = application_symbol(out, elf.parent, image, "reference", symbol, words * 4)
    elif test == "bench_realtime":
        if image is None or out is None:
            raise ValueError("missing real-time application identity")
        address = application_symbol(out, elf.parent, image, "control", symbol, words * 4)
    else:
        address = address_of(elf, symbol, words * 4, part.ram,
                             part.ram + main_sram_kib(part) * 1024)
    pll = clock_bench.profile(model, image)
    info, groups = read_status(serial, model, address, words, seconds, ranges, elf.parent, halt_check, pll=pll,
                               phase_scan=not halt_check and test in (
                                   "bench_core", "bench_blocks", "bench_frames", "bench_events",
                                   "bench_timer", "bench_adc"))
    if test == "bench_dma" and (address != image["dma_staging"]["address"] or address % 32
            or (model == "STM32H743ZIT6" and int(info["ccr"], 16) & 0x30000 != 0x30000)):
        raise ValueError("DMA region or H743 cache configuration mismatch")
    expected = {"bench_timer": (0x53535431, 127), "bench_adc": (0x53534131, 31), "bench_events": (0x53534556, 255), "bench_blocks": (0x5353424c, 255), "bench_frames": (0x53534259, 255), "bench_realtime": (0x53535231, 31), "bench_bxcan": (0x53534243, 15), "bench_uart": (0x53535531, 115200), "bench_dma": (0x53534431, 0x3f), "bench_boot": (0x53534231, 1), "bench_core": (0x53534331, 255),
                "bench_oled": (0x53534f31, 0xae), "bench_qspi": (0x53535131, 0x50444653),
                "bench_fdcan": (0x53534631, 0x7ffff)}[test]
    per_ms = pll.cpu // 1000 if pll else 64000 if part.part == 0xc27 else 16000
    expected_load = per_ms * (2 if test == "bench_realtime" else 1) - 1
    if info["systick_load"] != expected_load:
        raise ValueError(f"unexpected SysTick reload {info['systick_load']:#x}, expected {expected_load:#x}")
    snapshots = []
    for rows in groups:
        complete = []
        last_batch = None
        for magic, version, failure, count, tick, work, checks, commit, *extra in rows:
            if (magic, checks) != expected or version != 1 or failure:
                raise ValueError(f"board status failure={failure}, magic={magic:#x}, data={work:#x}, checks={checks:#x}, extra={extra}")
            if count == commit and count:
                sample = dict(rounds=count, ticks=tick)
                if test == "bench_timer":
                    if len(extra) != 6:
                        raise ValueError("missing internal compare state")
                    period, pulse, stopped, compared, updated, generation = extra
                    if generation != count:
                        continue
                    if (period != 1000 + 250 * (count % 4) or pulse != period * (1 + count % 7) // 8
                            or not 0 <= stopped < period or compared != 1 or updated != 1 or not work):
                        raise ValueError("unexpected timer period, duty, paused counter, flags or peer sequence")
                    sample.update(peer_sequence=work)
                    last_batch = dict(rounds=count, period_us=period, pulse_us=pulse,
                                      stopped=stopped, compared=compared, updated=updated)
                    timer = {"STM32F407VET6":"TIM2", "STM32G474RCT6":"TIM1", "STM32H743ZIT6":"TIM1"}[model]
                    info.update(timer=timer, channel=1, routed_pads=[], external_waveform_measured=False,
                                peer_checks_per_publication=6, internal_compare=True)
                elif test == "bench_adc":
                    if len(extra) != 35:
                        raise ValueError("missing ADC samples or trailing generation")
                    if extra[-1] != count:
                        continue
                    endpoint, elapsed, *raw = extra[:-1]
                    channel = {"STM32F407VET6":17, "STM32G474RCT6":18, "STM32H743ZIT6":19}[model]
                    if endpoint != channel or work != (32 * count) & 0xffffffff:
                        raise ValueError("inconsistent ADC channel or conversion count")
                    if not 0 < elapsed < 60000 or (count - 1) * 20 > tick:
                        raise ValueError("inconsistent ADC time or sample period")
                    if any(not 900 <= v <= 3200 for v in raw):
                        raise ValueError("internal reference sample outside sanity band")
                    sample.update(conversions=work)
                    info.update(adc="ADC3" if channel == 19 else "ADC1", source="VREFINT",
                                endpoint=channel, timer="TIM2" if channel == 17 else "TIM1",
                                pins=[], bits=12, denied_neighbor=True, calibrated_voltage=False)
                    last_batch = dict(rounds=count, elapsed_us=elapsed, samples=raw,
                                      mean=sum(raw) / len(raw), minimum=min(raw), maximum=max(raw))
                elif test == "bench_realtime":
                    phase = (tick - (count - 1) * 40) & 0xffffffff
                    if count != work or phase >= 32:
                        raise ValueError("unmatched frame publication or late sample")
                    info.update(period_ticks=40, tick_hz=500, jobs_per_frame=2, sampled_deadline_misses=0,
                                sampled_exhaustions=0, physical_wcet_proven=False)
                    sample.update(sequence=work)
                elif test == "bench_events":
                    if work != (2 * count) & 0xffffffff or tick < count - 1:
                        raise ValueError("unexpected completed event count")
                    sample.update(deliveries=work)
                    info.update(languages=["C","Rust"], links=7, consumers=2,
                                consume_before_waitset=True, aggregate=True)
                elif test == "bench_blocks":
                    if work != (3 * count) & 0xffffffff or tick < count - 1:
                        raise ValueError("unexpected completed block count")
                    sample.update(returned_blocks=work)
                    info.update(languages=["C","Rust"], bytes_per_block=64, private_pool_bytes=208,
                                checked_addresses=True, generation_checks=True, mpu=True)
                elif test == "bench_frames":
                    if work != 31 or count < 5 or tick < count:
                        raise ValueError("mixed IPC report missing completed sources or ticks")
                    info.update(languages=["C", "Rust"], transfer_bytes=5, sources=work,
                                checks=checks, short_read_retry=True, timeout_checked=True,
                                non_consuming_wait=True, partial_stream=True, tick_hz=1000)
                elif test == "bench_uart":
                    if work != count * len(b"SSRTOS UART1 HSI\r\n"):
                        raise ValueError("inconsistent UART submission count")
                    sample.update(bytes_submitted=work)
                    info.update(bus="USART1", pads=["PA9","PA10"], baud_configured=115200)
                elif test == "bench_dma":
                    # The live SWD read can take most of a 10 ms round.
                    # Reject a split sample when the tail is from the next
                    # transfer, but never accept an unrelated payload.
                    sequence = [count, work, commit] + [
                        x ^ 0x55aaf000 ^ (i << 8) for i, x in enumerate(extra, start=8)]
                    if any(n != count for n in sequence):
                        if sorted(sequence) == sequence and sequence[-1] == count + 1:
                            continue
                        raise ValueError("inconsistent DMA staging packet")
                    info.update(bus="USART2 TX, DMA1", pads=False, copied_bytes=64,
                                timeout_then_completion=True, checked_cache_lines=2 if part.device == 0x450 else 0)
                elif test == "bench_bxcan":
                    if work != count:
                        raise ValueError("inconsistent bxCAN loopback count")
                    sample.update(frames=work)
                    info.update(bus="CAN1 silent loopback", pads=["PB8 RX"], external_tx=False,
                                timer="TIM2", classical_bytes=4, id_scope_checked=True)
                elif test == "bench_fdcan":
                    if work != (count * 17) & 0xffffffff:
                        raise ValueError("inconsistent FD and classical frame counts")
                    sample.update(frames=work)
                    info.update(bus="FDCAN1 internal loopback", external_transceiver=False,
                                timer="TIM1", fd_payload_sizes=[0,1,2,3,4,5,6,7,8,12,16,20,24,32,48,64],
                                classical_bytes=4, invalid_length_rejected=True, id_scope_checked=True)
                elif test == "bench_qspi":
                    header, param, pointer, density = extra
                    if (model != "STM32H743ZIT6" or work in (0, 0xffffff) or param & 255
                            or pointer & 3 or not 16 <= pointer <= 248 or density >= 0x80000000
                            or not 16 <= (work & 255) <= 28 or density + 1 != (8 << (work & 255))):
                        raise ValueError(f"unexpected SFDP data {rows[0]}")
                    previous = info.get("jedec")
                    if previous and previous != f"{work:06x}":
                        raise ValueError("inconsistent JEDEC ID")
                    info.update(bus="QUADSPI", mode="indirect single SDR", jedec=f"{work:06x}",
                                sfdp_signature=hex(checks), sfdp_header=hex(header),
                                basic_header=hex(param), basic_offset=pointer,
                                density_raw=hex(density), capacity_bytes=(density + 1) // 8)
                elif test == "bench_oled":
                    if work != 0x3c or model[:9] != "STM32F407":
                        raise ValueError("unexpected OLED address or board")
                    info.update(bus="I2C2", pins=["PB10", "PB11"], address_7bit=hex(work),
                                control=0, command=hex(checks), transfer="ACK and bus idle",
                                visual_confirmation=False)
                else:
                    sample.update(work=work)
                complete.append(sample)
        if not complete or (not halt_check and test in ("bench_timer", "bench_adc", "bench_dma", "bench_core", "bench_frames", "bench_blocks", "bench_events") and len(complete) < 2):
            raise ValueError(f"insufficient coherent status samples {rows}")
        if not halt_check:
            info.setdefault("coherent_samples", []).append(len(complete))
        snapshots.append(complete[-1])
        if last_batch is not None:
            info.setdefault("batches", []).append(last_batch)
    delta = {key: (snapshots[1][key] - snapshots[0][key]) & 0xffffffff for key in snapshots[0]}
    if any(delta[key] == 0 for key in delta):
        raise ValueError(f"no progress in one or more counters {snapshots}")
    return dict(info, test=test, status_address=hex(address), interval_s=seconds, snapshots=snapshots,
                delta=delta, result="PASS", frequency_measured=False)


def application_symbol(out, folder, image, application, name, length):
    """Resolve a local symbol using the exact app ELF checked by ss verify."""
    import hashlib
    rows = [(i, a) for i, a in enumerate(image["applications"]) if a["name"] == application]
    if len(rows) != 1:
        raise ValueError("missing or ambiguous partition")
    index, app = rows[0]
    binary = (out / f"app_{index}/app.elf").read_bytes()
    if hashlib.sha256(binary).hexdigest() != app["elf_sha256"]:
        raise ValueError("application changed after verification")
    local = folder / f"app-{index}.elf"
    local.write_bytes(binary)
    part = app["partition"]
    limit = min(part["stacks"])
    if not part["ram"] < limit <= part["ram"] + part["ram_bytes"]:
        raise ValueError("missing private data allocation")
    return address_of(local, name, length, part["ram"], limit)


def cycle_plan(model, address, length, segments, finish, stack=None, witnesses=None, loop=None):
    device = DEVICES[model]
    # Capture an already-booted application. This briefly halts the target,
    # so only the complete, pre-halt prefix contributes timing samples.
    held = [*identity(model), f"dump_image capture.bin {address:#x} {length}",
            'echo [format "SS_CLOCK %08x %08x %08x %08x" [ss_read 0xe000ed08 32] '
            '[ss_read 0xe000e014 32] [ss_read 0xe000ed28 32] '
            f'[ss_read {device.rcc_cfgr:#x} 32]]']
    if loop is not None:
        plant_fault, control_fault, report = loop
        held.extend([f"dump_image plant-fault.bin {plant_fault:#x} 4",
                     f"dump_image control-fault.bin {control_fault:#x} 4",
                     f"dump_image loop.bin {report:#x} 64"])
    if witnesses is not None:
        updater, control = witnesses
        held.extend([f"dump_image updater.bin {updater:#x} 32", f"dump_image control.bin {control:#x} 32"])
    if stack is not None:
        held.append(f"dump_image msp.bin {stack:#x} 1536")
    if finish is not None:
        held.append('echo [format "SS_FINISH %08x" [ss_read ' + hex(finish) + ' 32]]')
    held.extend(f"dump_image part{i}.bin {a:#x} {len(b)}" for i, (a, b) in enumerate(segments))
    return ["init", *identity(model, core_only=True), "poll", "set cpu [target current]",
            'if {[$cpu curstate] ne "running"} {shutdown error}', "halt 3000",
            "set failed [catch {" + "\n".join(held) + "} details]", "resume",
            'if {$failed} {echo $details; shutdown error}', "shutdown"]


def cycle_status(log, model, reload, finish, core):
    device = DEVICES[model]
    ids = re.findall(r"(?m)^SS_LIVE ([0-9a-fA-F]+) ([0-9a-fA-F]+) (\d+)\s*$", log)
    times = re.findall(r"(?m)^SS_CLOCK ([0-9a-fA-F ]+)", log)
    if len(times) != 1 or len(ids) != 1 or ids[0][:2] != (core["cpuid"], core["idcode"]):
        raise ValueError("missing or inconsistent board/clock status")
    vtor, timer, cfsr, cfgr = (int(x, 16) for x in times[0].split())
    if vtor != 0x08000000 or timer != reload or cfsr or (cfgr & device.sws_mask) != device.hsi:
        raise ValueError(f"unexpected clock or fault status {times}")
    info = dict(core, flash_kib_observed=int(ids[0][2]), cfsr=cfsr, systick_load=timer,
                hsi_field=True, rcc_cfgr_raw=hex(cfgr), vtor=hex(vtor), halted_for_sampling=True)
    if finish is not None:
        values = re.findall(r"(?m)^SS_FINISH ([0-9a-fA-F]+)\s*$", log)
        if values != ["53530000"]:
            raise ValueError(f"benchmark not completed successfully: {values}")
        info.update(finish_address=hex(finish), benchmark_completed=True)
    return info
