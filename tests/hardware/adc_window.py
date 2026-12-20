"""Generate or replay the pin-free ADC and comparator bench. No automatic probe access."""
from pathlib import Path
import shutil
import tomllib

from stepped import BOARDS, NAMES, layout

SOURCE = Path(__file__).resolve().parent / "stand" / "adc_window"
CHANNELS = {  # Only the internal reference and a timer with output permanently gated.
    "f407ve": ("ADC1", 18, 17, "TIM2", 28),
    "g474rc": ("ADC1", 18, 18, "TIM1", 25),
    "h743zi": ("ADC3", 127, 19, "TIM1", 25),
}
FIELDS = ("magic", "version", "failure", "rounds", "ticks", "records", "scenario", "commit",
          "pulse", "timeouts", "timer_wraps", "denied_adc", "denied_timer", "channel",
          "raw", "minimum", "maximum", "polls", "max_polls", "stopped",
          "peak_svc_counts", "counts_per_tick", "end_commit")
WORDS = len(FIELDS)
HEADER = (0x53534157, 1, 0, 0, 11)
KEYS = ("rounds", "ticks", "pulse", "timeouts", "timer_wraps", "denied_adc", "denied_timer")


def system_source(board):
    adc, _, channel, timer, _ = CHANNELS[board]
    source = (SOURCE / "system.toml").read_text(encoding="ascii")
    return (source.replace('"ADC1"', f'"{adc}"').replace('"TIM2"', f'"{timer}"')
            .replace("first = 17, last = 17", f"first = {channel}, last = {channel}"))


def materialize(board, dest):
    hw = dest / "hardware.toml"
    if tomllib.loads(hw.read_text(encoding="ascii")) != layout(board):
        raise ValueError("expected the unmodified 128 KiB stand header")
    adc, irq, channel, timer, timer_irq = CHANNELS[board]
    with hw.open("a", encoding="ascii", newline="\n") as file:
        file.write(f"""
[[devices]]
name = "{adc}"
irq = {irq}
settings = {{ init = 1, vrefint = 1, stepped = 1 }}

[[devices]]
name = "{timer}"
irq = {timer_irq}
settings = {{ init = 1, period_us = 60000, internal_pwm = 1 }}
""")
    (dest / "system.toml").write_text(system_source(board), encoding="ascii", newline="\n")
    (dest / "stand_plan.h").write_text(f"""#ifndef __STAND_PLAN_H
#define __STAND_PLAN_H
#define STAND_ADC SS_DEVICE_{adc}
#define STAND_TIMER SS_DEVICE_{timer}
#define STAND_CHANNEL {channel}u
/* Negative tests by the peer deliberately use the raw, ungranted IDs. */
#define STAND_ADC_ID UINT16_C(0)
#define STAND_TIMER_ID UINT16_C(1)
#endif
""", encoding="ascii", newline="\n")
    for name in ("worker.c", "supervisor.c"):
        shutil.copyfile(SOURCE / name, dest / name)
    validate_plan(tomllib.loads(hw.read_text(encoding="ascii")),
                  tomllib.loads((dest / "system.toml").read_text(encoding="ascii")))
    return dest


def validate_plan(hw, system):
    board = NAMES.get(hw.get("mcu"))
    expected = layout(board)
    adc, irq, _, timer, timer_irq = CHANNELS[board]
    expected["devices"] = [
        dict(name=adc, irq=irq, settings=dict(init=1, vrefint=1, stepped=1)),
        dict(name=timer, irq=timer_irq, settings=dict(init=1, period_us=60000, internal_pwm=1)),
    ]
    if hw != expected or system != tomllib.loads(system_source(board)):
        raise ValueError("unexpected pins, memory, clocks, driver or application plan")


def scope(model):
    adc, _, channel, timer, _ = CHANNELS[NAMES[model]]
    return dict(adc=adc, channel=channel, timer=timer, external_pads=False,
                waveform_measured=False, voltage_calibrated=False)


def validate_snapshot(row, model):
    if (model not in NAMES or set(row) != set(FIELDS)
            or any(type(v) is not int or not 0 <= v <= 0xffffffff for v in row.values())):
        raise ValueError("malformed ADC window report")
    if tuple(row[k] for k in ("magic", "version", "failure", "records", "scenario")) != HEADER:
        raise ValueError(f"unexpected ADC window header or failure {row['failure']:#x}")
    r = row["rounds"]
    if (r < 2 or any(row[k] != r for k in ("pulse", "denied_adc", "denied_timer", "commit", "end_commit"))
            or row["timer_wraps"] != r - 1 or row["timeouts"] != r - 1
            or row["ticks"] // 40 + 1 != r or row["ticks"] % 40 < 20):
        raise ValueError("unexpected job, timeout, timer, permission or partition progress")
    if (row["channel"] != scope(model)["channel"] or not 900 <= row["minimum"] <= row["raw"]
            <= row["maximum"] <= 3200 or not 1 <= row["polls"] <= row["max_polls"] <= 64
            or row["stopped"] >= 1000 + 250 * ((r - 1) % 4)
            or bool(row["peak_svc_counts"]) != bool(row["counts_per_tick"])):
        raise ValueError("outside the internal ADC, comparator or meter contract")


def snapshots(groups, model):
    result = []
    for group in groups:
        accepted = []
        for raw in group:
            if len(raw) != WORDS:
                raise ValueError("truncated ADC window report")
            row = dict(zip(FIELDS, raw, strict=True))
            if row["failure"]:
                raise ValueError(f"ADC window worker or supervisor failed {row['failure']:#x}")
            if row["commit"] == 0 or row["commit"] != row["end_commit"]:
                continue
            validate_snapshot(row, model)
            accepted.append(row)
        if not accepted:
            raise ValueError("no coherent ADC window snapshot")
        result.append(accepted[-1])
    return result


def progress(rows, model):
    if len(rows) != 2:
        raise ValueError("two snapshots required")
    for row in rows:
        validate_snapshot(row, model)
    a, b = rows
    deltas = {key: b[key] - a[key] for key in KEYS}
    if (not all(0 < v < 2**31 for v in deltas.values())
            or a["counts_per_tick"] != b["counts_per_tick"] or b["minimum"] > a["minimum"]
            or any(b[k] < a[k] for k in ("maximum", "max_polls", "peak_svc_counts"))):
        raise ValueError("missing progress or non-monotonic sample history")
    return deltas


def replay(result, model):
    if (model not in NAMES or result["test"] != "bench_adc_window" or result["events"] != []
            or result["result"] != "PASS" or result["scope"] != scope(model)
            or result["vtor"] != "0x8000000" or result["cfsr"] != 0 or not result["matched_elf"]
            or result["systick_load"] != BOARDS[NAMES[model]][2] // 500 - 1
            or result["frequency_measured"] or result["delta"] != progress(result["snapshots"], model)):
        raise ValueError("inconsistent ADC window evidence")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check, *, frozen_trace=None):
    import swd
    if case != "bench_adc_window" or model not in NAMES:
        raise ValueError("wrong program or model for ADC window observation")
    address = swd.application_symbol(out, folder, image, "supervisor", "s_bench_report", WORDS * 4)
    info, groups = swd.read_status(serial, model, address, WORDS, seconds, ranges, folder,
                                   halt_check, phase_scan=True, frozen_trace=frozen_trace, bracket_commit=True)
    rows = snapshots(groups, model)
    result = dict(info, test=case, status_address=hex(address), interval_s=seconds, snapshots=rows,
                  delta=progress(rows, model), result="PASS", frequency_measured=False, events=[],
                  scope=scope(model), monitored="two applications, VREFINT single-shot, missed "
                  "collection and fresh retry, peer denial, internal timer CH1 compare and update")
    replay(result, model)
    return result
