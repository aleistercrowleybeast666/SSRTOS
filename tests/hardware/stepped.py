"""Pin-free Protected UART DMA, empty RX and F407 SPI register checks.

Importing, generating or replaying never contacts a probe. Only observe() calls
the existing SWD reader, exclusively from the dedicated bench runner.
"""
from pathlib import Path
import shutil
import tomllib

SOURCE = Path(__file__).resolve().parent / "stand" / "stepped"
BOARDS = {
    "f407ve": ("STM32F407VET6", "LQFP100", 16_000_000, 131072, "DMA1_Stream6_Channel4"),
    "g474rc": ("STM32G474RCT6", "LQFP64", 16_000_000, 98304, "DMA1_Channel1_DMAMUX1_Request27"),
    "h743zi": ("STM32H743ZIT6", "LQFP144", 64_000_000, 524288, "DMA1_Stream0_DMAMUX1_Request44"),
}
NAMES = {cfg[0]: board for board, cfg in BOARDS.items()}
FIELDS = ("magic", "version", "failure", "rounds", "ticks", "records", "scenario", "commit",
          "pulse", "completed_tx", "empty_rx", "denied_rx", "spi_generation", "denied_spi",
          "peak_svc_counts", "counts_per_tick", "end_commit")
WORDS = len(FIELDS)
HEADER = (0x53534931, 1, 0, 0, 10)
SPI_GRANT = '{ device = "SPI1", rights = ["read", "write"], first = 0, last = 0, exclusive = true },'


def layout(board):
    if board not in BOARDS:
        raise ValueError("unsupported internal I/O fixture")
    model, package, hz, ram, _ = BOARDS[board]
    return dict(version=1, mcu=model, package=package, board="SWD-HSI",
                cpu_hz=hz, flash_bytes=131072, ram_bytes=ram)


def system_source(board):
    base = (SOURCE / "system.toml").read_text(encoding="ascii")
    return base.replace("# SPI_PERMISSION", SPI_GRANT if board == "f407ve" else "")


def materialize(board, dest):
    """Append to the runner's checked, empty SWD-HSI pin/device plan."""
    hw = dest / "hardware.toml"
    if tomllib.loads(hw.read_text(encoding="ascii")) != layout(board):
        raise ValueError("expected the unmodified 128 KiB stand header")
    route = BOARDS[board][-1]
    with hw.open("a", encoding="ascii", newline="\n") as file:
        file.write(f"""
[[devices]]
name = "USART2"
irq = 38
dma = "{route}"
settings = {{ init = 1, internal_test = 1, rx_irq = 1, baud = 115200 }}
""")
        if board == "f407ve":
            file.write("""
[[devices]]
name = "SPI1"
settings = { init = 1, internal_test = 1, stepped = 1 }
""")
    (dest / "system.toml").write_text(system_source(board), encoding="ascii", newline="\n")
    # Unauthorized clients do not get SS_DEVICE_* constants. The independent
    # device order in validate_plan is the expected numeric test input.
    spi = "#define STAND_SPI_ID UINT16_C(1)\n" if board == "f407ve" else ""
    (dest / "stand_plan.h").write_text(f"""#ifndef __STAND_PLAN_H
#define __STAND_PLAN_H
#define STAND_UART_ID UINT16_C(0)
{spi}#endif
""", encoding="ascii", newline="\n")
    for name in ("worker.c", "supervisor.c"):
        shutil.copyfile(SOURCE / name, dest / name)
    validate_plan(tomllib.loads(hw.read_text(encoding="ascii")),
                  tomllib.loads((dest / "system.toml").read_text(encoding="ascii")))
    return dest


def validate_plan(hw, system):
    board = NAMES.get(hw.get("mcu"))
    expected = layout(board)
    expected["devices"] = [dict(name="USART2", irq=38, dma=BOARDS[board][-1],
                                settings=dict(init=1, internal_test=1, rx_irq=1, baud=115200))]
    if board == "f407ve":
        expected["devices"].append(dict(name="SPI1", settings=dict(init=1, internal_test=1, stepped=1)))
    if hw != expected or system != tomllib.loads(system_source(board)):
        raise ValueError("unexpected pin, peripheral, route, memory or partition in internal I/O bench")


def scope(model):
    return {"external_pads": False, "external_rx_data": False, "uart_tx_dma": True,
            "uart_rx_empty": True, "spi_internal": model == "STM32F407VET6",
            "chip_select": False, "i2c": False}


def validate_snapshot(row, model):
    if (model not in NAMES or set(row) != set(FIELDS)
            or any(type(v) is not int or not 0 <= v <= 0xffffffff for v in row.values())):
        raise ValueError("malformed internal I/O snapshot")
    if tuple(row[k] for k in ("magic", "version", "failure", "records", "scenario")) != HEADER:
        raise ValueError(f"internal I/O fixture error {row['failure']:#x}")
    r = row["rounds"]
    if (r < 2 or any(row[k] != r for k in ("commit", "end_commit", "pulse", "empty_rx", "denied_rx"))
            or row["completed_tx"] != r - 1 or row["ticks"] // 40 + 1 != r or row["ticks"] % 40 < 20):
        raise ValueError("missing job, stale DMA acknowledgment, RX or window failure")
    expected = r if scope(model)["spi_internal"] else 0
    if (row["spi_generation"] != 3 * expected or row["denied_spi"] != expected
            or bool(row["peak_svc_counts"]) != bool(row["counts_per_tick"])):
        raise ValueError("SPI ticket sequence, authority or meter failure")


def snapshots(groups, model):
    result = []
    for group in groups:
        accepted = []
        for raw in group:
            if len(raw) != WORDS:
                raise ValueError("truncated internal I/O report")
            row = dict(zip(FIELDS, raw, strict=True))
            if row["failure"]:
                raise ValueError(f"worker or supervisor failed {row['failure']:#x}")
            if row["commit"] == 0 or row["commit"] != row["end_commit"]:
                continue
            validate_snapshot(row, model)
            accepted.append(row)
        if not accepted:
            raise ValueError("no coherent internal I/O report, allow two completed frames before capture")
        result.append(accepted[-1])
    return result


def progress(rows, model):
    if len(rows) != 2:
        raise ValueError("two snapshots required")
    for row in rows:
        validate_snapshot(row, model)
    a, b = rows
    keys = ["rounds", "ticks", "pulse", "completed_tx", "empty_rx", "denied_rx"]
    if scope(model)["spi_internal"]:
        keys.extend(["spi_generation", "denied_spi"])
    delta = {key: b[key] - a[key] for key in keys}
    if (not all(0 < v < 2**31 for v in delta.values())
            or a["counts_per_tick"] != b["counts_per_tick"]
            or b["peak_svc_counts"] < a["peak_svc_counts"]):
        raise ValueError("I/O or partition progress missing, or meter reset")
    return delta


def replay(result, model):
    """Re-evaluate copied public evidence independently of the running board."""
    if (model not in NAMES or result["test"] != "bench_stepped" or result["events"] != []
            or result["result"] != "PASS" or result["scope"] != scope(model)
            or result["vtor"] != "0x8000000" or result["cfsr"] != 0 or not result["matched_elf"]
            or result["systick_load"] != BOARDS[NAMES[model]][2] // 500 - 1
            or result["frequency_measured"] or result["delta"] != progress(result["snapshots"], model)):
        raise ValueError("inconsistent internal I/O evidence")


def observe(serial, model, out, folder, image, ranges, case, seconds, halt_check, *, frozen_trace=None):
    import swd
    if case != "bench_stepped" or model not in NAMES:
        raise ValueError("wrong program or model for pin-free I/O observation")
    address = swd.application_symbol(out, folder, image, "supervisor", "s_bench_report", WORDS * 4)
    info, groups = swd.read_status(serial, model, address, WORDS, seconds, ranges, folder,
                                   halt_check, phase_scan=True, frozen_trace=frozen_trace, bracket_commit=True)
    rows = snapshots(groups, model)
    result = dict(info, test=case, status_address=hex(address), interval_s=seconds, snapshots=rows,
                  delta=progress(rows, model), result="PASS", frequency_measured=False, events=[],
                  scope=scope(model), monitored="two applications, pin-free USART2 DMA, RX empty, "
                  "cross-app denials and F407-only internal SPI shift, cancel and timeout")
    replay(result, model)
    return result
