"""Instrument only the failure branch in the 16 MHz M4 workload."""
from pathlib import Path
import alpha_support as c
from alpha_support import require
import capture
import mix

GAUGE = """
static volatile struct {
    uint32_t signature, start, elapsed, budget_ok, meter_ok;
    SsBudget budget;
    SsMeter meter;
} s_gauge;
_Static_assert(sizeof(s_gauge) == 104u, "settled budget report");

static void Worker_Observe(uint32_t start)
{
    SsBudget budget = {0};
    SsMeter meter = {0};
    s_gauge.start = start;
    s_gauge.elapsed = ss_kernel_time_now() - start;
    s_gauge.budget_ok = ss_kernel_thread_budget(&budget) == SS_OK;
    s_gauge.meter_ok = ss_kernel_thread_meter(&meter) == SS_OK;
    s_gauge.budget = budget;
    s_gauge.meter = meter;
    __asm__ volatile("dmb" ::: "memory");
    s_gauge.signature = 0x41434354u;
}

"""


def make(folder, board):
    require(board in ("g474rc", "f407ve"), "16 MHz fixture")
    mix.make(folder, board, True, False)
    w = folder / "worker.c"
    s = w.read_text("ascii")
    require(s.count("Mix_Fail(16u);") == 1 and s.count("void Worker_Run") == 1, "unexpected fixture")
    s = s.replace("void Worker_Run", GAUGE + "void Worker_Run")
    s = s.replace("Mix_Fail(16u);", "Worker_Observe(begin);\n            Mix_Fail(16u);")
    w.write_text(s, "ascii", newline="\n")


def collect(board, project, serial, program):
    obs, data, extra = capture.halted(project, c.describe(make, board), serial, program,
                                      "worker", "s_gauge", 104, extras=[
        ("supervisor", "s_mix_report", 144)])
    obs.update(gauge=capture.words(data), report=capture.words(extra[0]))
    return c.receipt(program, project, obs)

def slow_tick(folder, board):
    """Separate 4 ms tick control, preserving every tick-based workload target."""
    require(board in ("g474rc", "f407ve"), "16 MHz fixture")
    mix.make(folder, board, True, False)
    for name, old, new in (("system.toml", "tick_hz = 500", "tick_hz = 250"),
                           ("supervisor.c", "500u * meter", "250u * meter")):
        path = folder / name
        src = path.read_text("ascii")
        require(src.count(old) == 1, "tick input changed")
        path.write_text(src.replace(old, new), "ascii", newline="\n")


def capture_control(board, project, serial, program):
    obs, data, _ = capture.halted(project, c.describe(slow_tick, board), serial, program,
                                  "supervisor", "s_mix_report", 144)
    obs.update(report=capture.words(data))
    return c.receipt(program, project, obs)


def explain(data):
    gauge = data["gauge"]
    require(data["matching_halted_copies"] == 2 and data["report"][:8] ==
            [0x53534d58, 0, 41, 4, 140, 1, 1, 0] and len(gauge) == 26 and
            gauge[:5] == [0x41434354, 120, 18, 1, 1], "missing round-4 observation")
    left, app, thread_stops, app_stops, missed, phase, _, _ = gauge[5:13]
    unit, partial = gauge[13], gauge[18]
    require(0 < left <= 13 and app == left+3 and 18 <= phase <= 19 and
            thread_stops == app_stops == missed == 0 and unit == 32000
            and 0 <= partial == gauge[19] < unit and gauge[22:25] == [0, 0, 0],
            "insufficient evidence of incomplete debit")
    # Two system calls. Report separately, never treat them as an atomic sample.
    return dict(remaining_field=left, later_partial=partial, unit=unit)


def assess(data, slow):
    if slow:
        import night
        require(data["matching_halted_copies"] == 2, "single snapshot")
        r = night.parse(data["report"], 16000000)
        require(r["rounds"] >= 24 and r["budgets"] >= 6, "control did not run")
        return dict(scope="4 ms control", scenario="PASS", rounds=r["rounds"], budgets=r["budgets"])
    return dict(scope="reproduction of missing stimulus", scenario="FAIL", **explain(data))


def review(board, row, slow):
    o = row["observation"]
    description = assess(o, slow)
    # PASS is scoped to the diagnostic's measured predicate. The original
    # 500 Hz workload explicitly remains failed even for a successful reproduction.
    require(o["diagnostic"] == description and o["result"] == "PASS", "wrong classification")
    c.check_receipt(row, c.describe(slow_tick if slow else make, board))
    return description


def record(board, row, slow):
    o = row["observation"]
    o.update(diagnostic=assess(o, slow), result="PASS")
    review(board, row, slow)
    return row
