"""Materialize a two-file test project. Never connects to a probe."""
import argparse
from pathlib import Path
import shutil
import tomllib

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).resolve().parent / "stand"
BOARDS = {
    "f407ve": ("STM32F407VET6", 100, 16, 512, 128),
    "f407ze": ("STM32F407ZET6", 144, 16, 512, 128),
    "f407vg": ("STM32F407VGT6", 100, 16, 1024, 128),
    "h743zi": ("STM32H743ZIT6", 144, 64, 2048, 512),
    "g474rc": ("STM32G474RCT6", 64, 16, 256, 96),
    "g474re": ("STM32G474RET6", 64, 16, 512, 96),
    "f103c8": ("STM32F103C8T6", 48, 8, 64, 20),
}


ANALOG = {  # ADC, IRQ, internal channel, counter, IRQ (no output pad)
    "f407ve": ("ADC1", 18, 17, "TIM2", 28),
    "g474rc": ("ADC1", 18, 18, "TIM1", 25),
    "h743zi": ("ADC3", 127, 19, "TIM1", 25),
}

GUARD = {"memory": (1, 4), "device": (2, 1), "recovery": (3, 3), "timing": (4, 5), "access": (5, 1), "lifecycle": (6, 1),
         "records": (7, 1), "quota": (8, 3), "dma_recovery": (9, 1), "stepped": (10, 0), "adc_window": (11, 0), "lock_recovery": (12, 1),
         "io_trace": (13, 0), "lock_trace": (14, 1), "adc_trace": (15, 0)}
TRACE = {"io_trace": "stepped", "lock_trace": "lock_recovery", "adc_trace": "adc_window"}
# The separate RE profile is intentionally limited to HSI, the first
# 128 KiB and pin-free tests. Do not alias the recorded RC projects.
RE_GUARD = ("memory", "timing", "quota", "access", "recovery", "lifecycle", "records")


def prepare(board, case, base):
    mcu, pins, mhz, flash, ram = BOARDS[board]
    if case in ("adc", "timer"):
        if board not in ANALOG:
            raise ValueError("internal peripheral test requires a selected M4/M7 device")
        flash = 128
    if case == "bxcan" and not board.startswith("f407"):
        raise ValueError("bxCAN silent loopback requires F407")
    if case == "uart" and board not in ("f407ve", "h743zi"):
        raise ValueError("UART stand requires PA9/PA10 confirmation")
    if case == "dma":
        if board not in ("f407ve", "g474rc", "h743zi"):
            raise ValueError("DMA stand requires a selected M4/M7 device")
        flash = 128
    if case == "fdcan" and board not in ("g474rc", "g474re", "h743zi"):
        raise ValueError("FDCAN loopback requires G474 or H743")
    if case == "qspi" and board != "h743zi":
        raise ValueError("QUADSPI stand requires the LXB743ZI-P1 pad plan")
    if case == "oled" and not board.startswith("f407"):
        raise ValueError("OLED stand requires the F407 PB10/PB11 profile")
    if case in ("soak", "endurance", "realtime", "jobs", "partition", "observer", "frames", "blocks", "events", "latency", "compact", "services", "telemetry", "firmware_check", "control_loop", "service_load") and board not in ("f407ve", "g474rc", "h743zi"):
        raise ValueError("time bench requires a selected M4/M7 device")
    fixture = "core" if case in ("soak", "endurance") else "latency" if case == "compact" else case
    files = [f"{fixture}.c"]
    if case == "timer":
        files.append("timer_peer.rs")
    if case in ("latency", "compact", "service_load"):
        flash = 128
    if case == "service_load":
        files += ["updater.rs", "fixture.rs"]
    if case in ("realtime", "jobs"):
        flash = 128
        files = ["control.c"]
    if case in ("frames", "blocks", "events", "partition", "observer", "services", "telemetry", "firmware_check", "control_loop"):
        flash = 128
        files = {
            "frames": ["frames.c", "responder.rs"],
            "blocks": ["source.c", "transform.rs"],
            "events": ["source.c", "consumers.rs"],
            "partition": ["first.c", "second.c"],
            "observer": ["observer.c", "load.rs", "peer.c"],
            "services": ["console.c", "sensor.c"],
            "telemetry": ["recorder.rs"],
            "firmware_check": ["updater.rs", "fixture.rs"],
            "control_loop": ["plant.c", "control.c"],
        }[case]
    if case in GUARD:
        if board == "g474re":
            if case not in RE_GUARD:
                raise ValueError("G474RE guard tests require a pin-free HSI workload")
        elif board not in ("f407ve", "g474rc", "h743zi"):
            raise ValueError("unknown guard bench layout")
        template = "lifecycle" if case == "dma_recovery" else TRACE.get(case, case)
        source = SOURCE / template if template in ("lock_recovery", "lifecycle", "quota", "stepped", "adc_window") else ROOT / "examples" / f"protected_{case}"
        system = (source / "system.toml").read_text(encoding="utf-8")
        if case == "dma_recovery":
            system = (system.replace("protected_lifecycle", "protected_dma_recovery")
                      .replace('"worker.c"', '"dma_worker.c"')
                      .replace('entry = "Worker_Run"', 'entry = "Worker_Run", notify = true')
                      .replace('ports = [{ name = "pulse"', 'permissions = [{ device = "USART2", rights = ["write", "dma"], first = 0, last = 0, exclusive = true }]\nports = [{ name = "pulse"'))
        desc = tomllib.loads(system)
        files = [item for app in desc["apps"] for item in app["sources"]]
        if case == "timing":
            files.append("job.h")
        if case == "records":
            files.append("records.h")
        if case == "dma_recovery":
            files.append("dma_evidence.h")
        fixture = source if template in ("lock_recovery", "access", "lifecycle", "records", "quota", "stepped", "adc_window") else SOURCE / "guard"
        if any(Path(p).name != p or not (fixture / p).is_file() for p in files):
            raise ValueError("unexpected guard source")
        flash = 128
    if case == "benchmark":
        if board == "f103c8":
            raise ValueError("cycle tracing requires an M4 or M7 profile")
        # Use one common flash layout, including the first bank on G474RC.
        flash = 128
        files = ["exercise.c", "responder.c", "observer.c", "limiter.c"]
    dest = base / f"{board}-{case}"
    marker = dest / ".bench-generated"
    if dest.exists() and (not marker.is_file() or marker.read_text() != "SSRTOS stand v1"):
        raise SystemExit(f"Unmanaged output directory {dest}")
    if dest.resolve() != dest.absolute():
        raise SystemExit("Redirected stand output directory")
    dest.mkdir(parents=True, exist_ok=True)
    for name in [".bench-generated", "hardware.toml", "system.toml", "stand_plan.h", *files]:
        if (dest / name).resolve() != (dest / name).absolute():
            raise SystemExit("Redirected stand output file")
    marker.write_text("SSRTOS stand v1", encoding="ascii")
    (dest / "hardware.toml").write_text(f"""version = 1
mcu = "{mcu}"
package = "LQFP{pins}"
board = "SWD-HSI"
cpu_hz = {mhz * 1000000}
flash_bytes = {flash * 1024}
ram_bytes = {ram * 1024}
""", encoding="ascii", newline="\n")
    if case in TRACE:
        import interval_trace
        return interval_trace.materialize(board, case, dest)
    if case == "lock_recovery":
        import lock_recovery
        return lock_recovery.materialize(board, dest)
    if case == "adc_window":
        import adc_window
        return adc_window.materialize(board, dest)
    if case == "stepped":
        import stepped
        return stepped.materialize(board, dest)
    if case == "service_load":
        source = ROOT / "examples/firmware_check"
        shutil.copyfile(SOURCE / "service_load.toml", dest / "system.toml")
        for name in files:
            shutil.copyfile((source if name.endswith(".rs") else SOURCE) / name, dest / name)
        return dest
    if case == "timer":
        timer, irq = ANALOG[board][-2:]
        with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as hw:
            hw.write(f'\n[[devices]]\nname = "{timer}"\nirq = {irq}\nsettings = {{init=1, internal_pwm=1, period_us=60000}}\n')
        system = (SOURCE / "timer.toml").read_text(encoding="utf-8").replace('"TIM2"', f'"{timer}"')
        (dest / "system.toml").write_text(system, encoding="utf-8", newline="\n")
        (dest / "stand_plan.h").write_text(f"""#ifndef __STAND_PLAN_H
#define __STAND_PLAN_H
#define STAND_TIMER SS_DEVICE_{timer}
#endif
""", encoding="ascii", newline="\n")
        for src in files:
            shutil.copyfile(SOURCE / src, dest / src)
        return dest
    if case == "adc":
        adc, irq, channel, timer, timer_irq = ANALOG[board]
        with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as hw:
            hw.write(f'\n[[devices]]\nname = "{adc}"\nirq = {irq}\nsettings = {{init=1, vrefint=1}}\n')
            hw.write(f'\n[[devices]]\nname = "{timer}"\nirq = {timer_irq}\nsettings = {{init=1, period_us=60000}}\n')
        system = (SOURCE / "adc.toml").read_text(encoding="utf-8")
        system = system.replace('"ADC1"', f'"{adc}"').replace('"TIM2"', f'"{timer}"')
        system = system.replace("first = 17, last = 17", f"first = {channel}, last = {channel}")
        (dest / "system.toml").write_text(system, encoding="utf-8", newline="\n")
        (dest / "stand_plan.h").write_text(f"""#ifndef __STAND_PLAN_H
#define __STAND_PLAN_H
#define STAND_ADC SS_DEVICE_{adc}
#define STAND_TIMER SS_DEVICE_{timer}
#define STAND_CHANNEL {channel}u
#endif
""", encoding="ascii", newline="\n")
        shutil.copyfile(SOURCE / "adc.c", dest / "adc.c")
        return dest
    if case in ("frames", "blocks", "events", "partition", "observer", "services", "telemetry", "firmware_check", "control_loop"):
        src = ROOT / "examples" / case
        system = (src / "system.toml").read_text(encoding="utf-8")
        system = system.replace(f'name = "{case}"', f'name = "bench_{case}"')
        if case == "control_loop":
            system = system.replace("[kernel]", "[kernel]\njob_trace = true")
        (dest / "system.toml").write_text(system, encoding="utf-8", newline="\n")
        for name in files:
            shutil.copyfile(src / name, dest / name)
        return dest
    if case in ("realtime", "jobs"):
        src = ROOT / "examples/realtime"
        base_system = (src / "system.toml").read_text(encoding="utf-8")
        system = base_system.replace('name = "realtime"', f'name = "bench_{case}"')
        if case == "jobs":
            system = system.replace("[kernel]\n", "[kernel]\njob_trace = true\n")
        if board == "h743zi":
            # Keep the sample assumptions in roughly the same wall time at
            # four times the nominal frequency. These are not measurements.
            limits = tomllib.loads(base_system)["kernel"]["latency"]
            for key, value in limits.items():
                if key.endswith("_cycles") or key == "min_cpu_hz":
                    system = system.replace(f"\n{key} = {value}\n", f"\n{key} = {value*4}\n")
            with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as hw:
                hw.write("icache = true\n")
        (dest / "system.toml").write_text(system, encoding="utf-8", newline="\n")
        shutil.copyfile(src / "control.c", dest / "control.c")
        return dest
    if case in GUARD:
        scenario, records = GUARD[case]
        system = system.replace(f'name = "protected_{case}"', f'name = "bench_{case}"')
        system = system.replace("flash_bytes = 65536", "flash_bytes = 8192")
        system = system.replace("flash_bytes = 32768", "flash_bytes = 8192")
        if case == "records":
            system = system.replace("flash_bytes = 4096", "flash_bytes = 8192")
        if board in ("g474rc", "g474re") and case in ("memory", "timing"):
            # The G474 has 96 KiB of contiguous main SRAM. Leave kernel
            # space and one private 4 KiB user stack per single-thread app.
            system = system.replace("ram_bytes = 16384", "ram_bytes = 8192")
            system = system.replace("stack_bytes = 8192", "stack_bytes = 4096")
            if case == "timing":
                # The first partition contains two 4 KiB stacks.
                system = system.replace("ram_bytes = 8192", "ram_bytes = 16384", 1)
        slot = 8192 if board in ("g474rc", "g474re") and case == "memory" else 16384
        timer, irq, counter = {
            "f407ve": ("TIM2", 28, 0x40000024),
            "g474rc": ("TIM1", 25, 0x40012C24),
            "g474re": ("TIM1", 25, 0x40012C24),
            "h743zi": ("TIM1", 25, 0x40010024),
        }[board]
        if case == "device":
            system = system.replace('device = "TIM2"', f'device = "{timer}"')
        (dest / "system.toml").write_text(system, encoding="utf-8", newline="\n")
        (dest / "stand_plan.h").write_text(f"""#ifndef __STAND_PLAN_H
#define __STAND_PLAN_H
#define STAND_SCENARIO {scenario}u
#define STAND_RECORDS {records}u
#if SS_SIMULATION
#define STAND_KERNEL_BASE 0x20000000u
#else
#define STAND_KERNEL_BASE {("0x24000000u" if board == "h743zi" else "0x20000000u")}
#endif
#define STAND_PEER_BASE (STAND_KERNEL_BASE + {ram*1024-slot}u)
#define STAND_STACK_BOTTOM (STAND_KERNEL_BASE + {ram*1024-3*slot-4096}u)
#define STAND_TIMER SS_DEVICE_{timer}
#define STAND_TIMER_COUNTER 0x{counter:08x}u
#endif
""", encoding="ascii", newline="\n")
        for name in files:
            shutil.copyfile(fixture / name, dest / name)
        if case == "dma_recovery":
            import stepped
            with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as hw:
                hw.write(f'\n[[devices]]\nname = "USART2"\nirq = 38\ndma = "{stepped.BOARDS[board][-1]}"\n')
                hw.write('settings = { init = 1, internal_test = 1, baud = 4800 }\n')
        if case == "device":
            with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as hw:
                hw.write(f'\n[[devices]]\nname = "{timer}"\nirq = {irq}\n')
                hw.write('settings = { init = 1, period_us = 1000 }\n')
        return dest
    if case == "benchmark":
        source = ROOT / "examples" / case
        system = (source / "system.toml").read_text(encoding="utf-8")
        (dest / "system.toml").write_text(system.replace("flash_bytes = 32768", "flash_bytes = 8192"),
                                           encoding="utf-8", newline="\n")
        for name in files:
            shutil.copyfile(source / name, dest / name)
        return dest
    if case == "dma":
        route = {"g474rc": "DMA1_Channel1_DMAMUX1_Request27",
                 "h743zi": "DMA1_Stream0_DMAMUX1_Request44",
                 "f407ve": "DMA1_Stream6_Channel4"}[board]
        with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as hw:
            if board == "h743zi":
                hw.write("icache = true\ndcache = true\n")
            hw.write(f'\n[[devices]]\nname = "USART2"\nirq = 38\ndma = "{route}"\n')
            hw.write("settings = { init = 1, internal_test = 1, baud = 115200 }\n")
    extra = SOURCE / f"{case}.hw.toml"
    if extra.is_file():
        with (dest / "hardware.toml").open("a", encoding="ascii", newline="\n") as output:
            output.write(extra.read_text(encoding="ascii"))
    if case == "compact":
        template = (SOURCE / "latency.toml").read_text(encoding="utf-8").replace("bench_latency", "bench_compact")
        (dest / "system.toml").write_text(template.replace("[kernel]", "[kernel]\ncompact_stack = true"),
                                         encoding="utf-8", newline="\n")
    else:
        shutil.copyfile(SOURCE / f"{fixture}.toml", dest / "system.toml")
    shutil.copyfile(SOURCE / f"{fixture}.c", dest / f"{fixture}.c")
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", choices=BOARDS)
    parser.add_argument("case", choices=["boot", "core", "adc", "timer", "oled", "qspi", "benchmark", "fdcan", "dma", "uart", "bxcan", "soak", "endurance", "realtime", "jobs", "partition", "observer", "frames", "blocks", "events", "latency", "compact", "services", "telemetry", "firmware_check", "control_loop", "service_load", *GUARD])
    args = parser.parse_args()
    print(prepare(args.board, args.case, ROOT / "target/boards"))
