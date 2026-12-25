"""C09 diagnostic fixture. Ordinary ADC/timer checks plus a supervisor witness and a dark OLED."""
from copy import deepcopy
from pathlib import Path
import re
import shutil
import struct
import tempfile
import alpha_support as c
from alpha_support import require, swd
import adc_window as adc
import capture

BOARD = "f407ve"
REF = [0x74515960 + n for n in range(23)]


def make(folder):
    c.from_stand(folder, BOARD, "adc_window")
    shutil.copyfile(c.HERE / 'adc_witness.h', folder / 'adc_witness.h')
    hw = folder / 'hardware.toml'
    hw.write_text(hw.read_text('ascii') + """
[pins]
PB10 = "I2C2_SCL"
PB11 = "I2C2_SDA"

[[devices]]
name = "I2C2"
pins = ["PB10","PB11"]
settings = { init = 1, stepped = 1 }
""", encoding="ascii", newline="\n")
    sys = folder / "system.toml"
    source = sys.read_text("ascii").replace('name = "bench_adc_window"', 'name = "adc_oled_witness"')
    sys.write_text(source.replace('supervises = ["worker"]', '''supervises = ["worker"]
permissions = [
    { device = "I2C2", rights = ["write"], first = 60, last = 60, exclusive = true }
]'''), encoding="ascii", newline="\n")
    supervisor = folder / "supervisor.c"
    txt = supervisor.read_text('ascii')
    for mark, before, after in [
        ("static volatile AdcWindowReport s_bench_report;", "", '\n#include "adc_witness.h"'),
        ("s_bench_report.commit = 0u;", "Witness_Compare(round);\n        ", ""),
        ("s_bench_report.commit = round;", "", "\n        Witness_Update(round);"),
    ]:
        require(txt.count(mark) == 1, "supervisor source changed")
        txt = txt.replace(mark, before + mark + after)
    supervisor.write_text(txt, encoding="ascii", newline="\n")


def fnv(words):
    digest = 2166136261
    for octet in struct.pack('<23I', *words):
        digest = (digest ^ octet) * 16777619 & 0xffffffff
    return digest


def decode(raw, model):
    row = dict(zip(adc.FIELDS, raw, strict=True))
    adc.validate_snapshot(row, model)
    return row


def live_label(data, model):
    require(len(data) == 71 and all(type(n) == int and 0 <= n < 2**32 for n in data), "bad triplet")
    before, report, after = data[23], data[24:47], data[47]
    controls = data[:23] == data[-23:] == REF
    try:
        decode(report, model)
    except ValueError:
        state = "open" if 0 in (before, report[7], report[-1], after) else "invalid"
    else:
        state = "complete" if before == after == report[7] else "split"
    return state, controls


def summarize(obs):
    witness, model = obs["witness"], obs["model"]
    require(len(witness) == 33 and witness[0] == 0x51ad4001 and witness[9] == 0x51ad4002
            and obs["reference"] == REF and obs["matching_halted_copies"] == 2, "data guards")
    require(obs["cfsr"] == 0 and witness[2:4] == [0, 0], "sticky witness failure")
    last = decode(obs["words"], model)
    require(last["rounds"] > 550 and witness[1] == last["rounds"] - 1
            and witness[4] == fnv(obs["words"]), "open publication or failed self-check")
    require(witness[6:9] == [6, 0, 6], "OLED transfer failed")
    fixed = decode(witness[10:], model)
    require(witness[5] == fnv(witness[10:]) and fixed["rounds"] == 549, "frozen copy")
    from collections import Counter
    counts = Counter()
    require(len(obs["live"]) == 48, "burst count")
    for sample in obs["live"]:
        state, controls = live_label(sample, model)
        counts[state + ("_control_ok" if controls else "_control_bad")] += 1
    return dict(counts)


def live(project, fixture, serial, program):
    model = program["model"]
    out, image, ranges = c.confirmed(project, fixture, program["elf"])
    require(model == fixture[1]["mcu"] and program["verified"]
            and image["configuration_sha256"] == program["config"], "target")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        addr, ref = [swd.application_symbol(out, folder, image, 'supervisor', var, 92)
                     for var in ('s_bench_report', 's_adc_reference')]
        core = swd.confirm_core(serial, model)
        require(all(core[k] == program[k] for k in ('cpuid', 'idcode')), "unexpected core")
        control = f"[read_memory {ref:#x} 32 23]"
        commit = f"[read_memory {addr + 28:#x} 32 1]"
        body = f"[read_memory {addr:#x} 32 23]"
        emit = f'echo "SS_TRIPLET {control} {commit} {body} {commit} {control}"'
        lines = ["init", *swd.identity(model, core_only=True),
                 "for {set j 0} {$j < 6} {incr j} {",
                 "for {set i 0} {$i < 8} {incr i} {" + emit + "}", "sleep 43", "}", "shutdown"]
        output = c.connection(serial, model, folder, lines)
        rows = [[int(n, 0) for n in line.split()] for line in
                re.findall(r"(?m)^SS_TRIPLET ([0-9a-fA-Fx ]+)\s*$", output)]
        require(len(rows) == 48 and all(len(s) == 71 for s in rows), "incomplete live reads")
        return dict(live=rows, live_address=hex(addr), reference_address=hex(ref))


def snapshot(project, fixture, serial, program):
    obs, raw, extra = capture.halted(project, fixture, serial, program, 'supervisor',
                                     's_bench_report', 92, extras=[
                                         ('supervisor', 's_adc_witness', 132),
                                         ('supervisor', 's_adc_reference', 92)])
    obs.update(words=capture.words(raw), witness=capture.words(extra[0]),
               reference=capture.words(extra[1]))
    return obs


def finalize(project, program, obs, triplets):
    require(obs["address"] == triplets["live_address"], "symbol inconsistent")
    obs = {**obs, **triplets}
    obs.update(halted_and_internal="PASS", live_classes=summarize(obs), result="PASS")
    row = c.receipt(program, project, obs)
    c.check_receipt(row, c.describe(make))
    return row


def check(row):
    obs = c.check_receipt(row, c.describe(make))
    stats = summarize(obs)
    require(obs['address'] == obs['live_address'] and obs['live_classes'] == stats
            and obs['halted_and_internal'] == 'PASS', 'control classification')
    prior = c.read(c.RECORDS / "adc-open.json")
    shared = {"address", "board", "model", "test", "cpuid", "idcode", "elf", "matched_elf",
              "matching_halted_copies", "systick_load", "cfsr", "vtor", "reference"}
    require(all(prior[k] == obs[k] for k in shared) and prior["words"][7] == prior["words"][-1] == 0
            and c.replay.utc(row["program"]["observed_utc"]) < c.replay.utc(prior["observed_utc"])
            < c.replay.utc(obs["observed_utc"]) and prior["words"][3] < obs["words"][3]
            and prior["witness"][5:] == obs["witness"][5:], "lost rejected publication or frozen report")
    errors = [word for sample in obs["live"] for group in (sample[:23], sample[-23:])
              for n, word in enumerate(group) if word != REF[n]]
    require(errors == [0x080001d1] * 1300 and stats == {
        "invalid_control_bad": 33, "split_control_bad": 2, "complete_control_bad": 5,
        "open_control_bad": 8}, "wrong live failure classification")
    print("F407", obs["words"][3], "checked", obs["witness"][1], "OLED", obs["witness"][6],
          "round 549 ADC", obs["witness"][24], "online observations", stats)


def negatives(row):
    cases = [("words", i) for i in range(23)] + [("witness", i) for i in range(33)]
    cases += [("reference", i) for i in range(23)]
    for field, i in cases:
        other = deepcopy(row)
        other["observation"][field][i] ^= 1
        try:
            check(other)
        except ValueError:
            continue
        raise ValueError(f"accepted {field} {i}")
    print("PASS", len(cases), "single word rejection controls")


if __name__ == '__main__':
    data = c.read(c.RECORDS / 'adc-witness.json')
    check(data)
    negatives(data)
