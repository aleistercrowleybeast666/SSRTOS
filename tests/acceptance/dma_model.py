"""Replay one serialized DMA channel in Lean and Rust using only public Rust APIs.

Run python tests/acceptance/dma_model.py --json with local Lean and rustc.
No controller, interrupt, cache or memory bus is exercised. See docs/DMA_MODEL.md.
"""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[2]
PROOF = ROOT / "proof/SSDma.lean"
RUNNER = ROOT / "tests/acceptance/dma_model.rs"
MASK = (1 << 32) - 1
LIMIT = MASK >> 1
RESET, SUBMIT, COMPLETE, CANCEL, TAKE, EXPIRED, PENDING, CONTROL, NOTICE, WAIT, APP_FAULT = range(11)
START, STOP, PAUSE, RESUME, RESTART = range(5)
INVALID, EMPTY, TIMEOUT, DENIED, BUSY, STALE, STATE, FAULT, IO = (1, 3, 4, 5, 6, 7, 8, 11, 20)
CRATES = {"core": (), "kernel": ("core",), "driver": ("core", "kernel"), "app": ("core",)}


class Command(NamedTuple):
    op: int
    owner: int = 0
    thread: int = 0
    device: int = 0
    generation: int = 0
    policy: int = 3
    arg: int = 0
    timeout: int = 5
    now: int = MASK - 2
    flags: int = 0


class Row(NamedTuple):
    seq: int
    code: int
    value: int
    calls: int
    released: int
    owner: int
    thread: int
    device: int
    generation: int
    busy: int
    pending_idle: int
    pending_busy: int
    note: int
    waiting: int
    dormant: int
    phase0: int
    epoch0: int
    phase1: int
    epoch1: int
    faults0: int
    faults1: int


def require(ok, why):
    if not ok:
        raise ValueError(why)


def send(thread=0, **values):
    return Command(SUBMIT, int(thread == 2), thread, arg=64)._replace(**values)


def complete(thread=0, generation=1, status=0, fail=0):
    return Command(COMPLETE, int(thread == 2), thread, generation=generation, arg=status, flags=fail)


def cancel(owner=0, thread=255, fail=0):
    return Command(CANCEL, owner, thread, flags=fail)


def control(action, flags=0, owner=0):
    return Command(CONTROL, owner, arg=action, flags=flags)


def authorization():
    # The same malformed timeout must not distinguish empty, live and receipt states.
    setups = [[], [send(2)], [send(), complete()]]
    for prefix, permission, timeout in product(setups, range(10), (0, 1, LIMIT, LIMIT+1, MASK)):
        yield [*prefix, send(policy=permission, timeout=timeout)]
    for prefix, size, thread in product(setups, (0, 1, 64, 65), (0, 3)):
        yield [*prefix, send(thread, arg=size)]
    for prefix in [[], [send()], [send(), complete(status=TIMEOUT)], [send(), complete(fail=1)]]:
        denied = [Command(TAKE, policy=p) for p in (0, 1, 2, 4, 5, 6, 7, 9)]
        yield [*prefix, *denied, Command(TAKE, owner=1), Command(TAKE, device=1, policy=5),
               Command(TAKE, thread=3, policy=0), Command(TAKE, thread=3), Command(TAKE), Command(TAKE)]
    yield [send(device=1, policy=5), send(), send(device=1, policy=5)]


def stages():
    for outcome in range(1, 7):
        yield [send(flags=outcome), Command(EXPIRED, generation=1),
               Command(PENDING, thread=255), Command(PENDING, thread=255, flags=1),
               cancel(), send(2), control(RESTART)]
    for current in (0, 1, MASK - 2, MASK):
        for timeout in (1, 2, 5, LIMIT):
            deadline = (current + timeout) & MASK
            yield [send(now=current, timeout=timeout),
                   *(Command(EXPIRED, generation=1, now=instant & MASK)
                     for instant in (current, deadline-1, deadline, deadline+1)),
                   Command(EXPIRED, generation=1, owner=1), Command(EXPIRED, device=1),
                   complete(status=TIMEOUT), Command(TAKE), Command(NOTICE)]


def orderings():
    # Each three-event prefix can leave a receipt, an active lease or quarantine.
    # A matching cancellation is then retried before the generation changes.
    events = [complete(), complete(status=TIMEOUT), cancel(), cancel(fail=1), complete(fail=1)]
    for order in product(events, repeat=3):
        yield [send(), Command(WAIT), *order, cancel(), control(RESTART), send(), Command(WAIT),
               complete(), complete(generation=2, status=IO), Command(TAKE), Command(NOTICE)]
    for wrong in [complete()._replace(owner=1), complete(1), complete()._replace(device=1),
                  complete(generation=0), complete(generation=MASK)]:
        yield [send(), Command(WAIT), wrong, complete(), Command(NOTICE), Command(TAKE)]


def interference():
    # Receiver 0 retains an unread completion. Thread 1 belongs to the same
    # owner, thread 2 to another owner. Exercise both owner and thread filters.
    for thread in (1, 2):
        for who, target in product((0, 1), (0, 1, 2, 255)):
            yield [send(), complete(status=TIMEOUT), send(thread), cancel(who, target),
                   Command(TAKE), complete(thread, 2), Command(TAKE, int(thread == 2), thread)]
    for phase in (STOP, RESTART):
        yield [send(), complete(), send(1), complete(1, 2, TIMEOUT), send(2), Command(WAIT, thread=2),
               control(phase, 6), complete(2, 3), Command(TAKE, 1, 2), Command(NOTICE, thread=2)]
    yield [send(), complete(), send(1), cancel(0, fail=1), Command(TAKE),
           Command(EXPIRED, thread=1, generation=2), cancel(1), cancel(0, 0),
           complete(1, 2), cancel(0, 1), cancel(), Command(TAKE, thread=1)]
    yield [send(), control(PAUSE), complete(), control(RESUME), Command(TAKE), Command(NOTICE)]
    yield [send(), control(PAUSE), control(RESTART), send(), Command(WAIT), complete(),
           complete(generation=2), control(RESUME), Command(TAKE)]


def recovery():
    # stop failure, first idle false, final idle false, commit, lock, transaction.
    for flags, action, prefix in product(range(64), (STOP, RESTART), ([], [send()], [send(), complete()])):
        yield [*prefix, control(action, flags)]
    for flags in (0, 4, 8, 16, 32):
        yield [send(), complete(), control(STOP), control(START, flags)]
    for thread in (0, 1, 2):
        who = int(thread == 2)
        for action in (STOP, RESTART):
            steps = [send(thread), Command(WAIT, thread=thread), control(action, owner=who)]
            if action == STOP:
                steps += [control(START, owner=who)]
            yield [*steps, send(thread), Command(WAIT, thread=thread), complete(thread),
                   complete(thread, generation=2), Command(TAKE, who, thread), Command(NOTICE, thread=thread)]


def fault_sequences():
    for thread in (0, 1, 2):
        owner = int(thread == 2)
        fault = Command(APP_FAULT, owner, arg=1)
        wait = Command(WAIT, thread=thread)
        # A second and third fault straddle two lease generations.
        yield [send(thread), wait, fault,
               send(thread), wait, complete(thread), fault,
               send(thread), wait, complete(thread, 2), fault]
        for flags in (0, 1, 2, 4, 8, 16, 32):
            for policy in (0, 1):
                yield [send(thread), wait, fault._replace(arg=policy, flags=flags)]
                yield [send(thread), complete(thread), fault._replace(arg=policy, flags=flags)]
    yield [send(2), Command(WAIT, thread=2), Command(APP_FAULT, 0, arg=1, flags=6),
           complete(2), Command(TAKE, 1, 2), Command(NOTICE, thread=2)]


def sequences():
    commands = []
    groups = Counter()
    for group in (authorization, stages, orderings, interference, recovery, fault_sequences):
        for case in group():
            commands.append(Command(RESET))
            commands.extend(case)
            groups[group.__name__] += 1
    return commands, dict(groups)


def run(*args, cwd):
    task = subprocess.run(args, cwd=cwd, capture_output=True, timeout=180,
                          env=dict(os.environ, RUSTUP_AUTO_INSTALL="0", LEAN_NUM_THREADS="1"))
    if task.returncode:
        detail = (task.stdout + task.stderr)[-3000:].decode("utf-8", "replace")
        raise RuntimeError(f"{Path(args[0]).name} exit {task.returncode}\n{detail}")
    return task.stdout.decode("utf-8")


def rust(tmp, commands):
    rustc = ["rustc", "--edition=2021", "-Dwarnings", "-Copt-level=0", "-Clto=off",
             "-Ccodegen-units=1", "-Ldependency=."]

    def deps(names):
        return [arg for name in names for arg in ("--extern", f"ss_{name}=libss_{name}.rlib")]

    for name, dependencies in CRATES.items():
        run(*rustc, "--crate-name", "ss_" + name, "--crate-type=rlib", *deps(dependencies),
            ROOT / name / "src/lib.rs", cwd=tmp)
    binary = tmp / ("dma.exe" if os.name == "nt" else "dma")
    run(*rustc, *deps(CRATES), RUNNER, "-o", binary, cwd=tmp)
    return run(binary, commands, cwd=tmp)


def ledger(output):
    declarations = set(re.findall(r"(?m)^theorem (\w+)", PROOF.read_text(encoding="utf-8")))
    require({"badTimeoutUniform", "deniedSubmit", "deniedTake", "noLateCompletionOnReuse",
             "quarantineRetainsLease", "retryOwnerCancel", "cancelPreservesPeer",
             "noLeaseStillBlocked", "secondSampleBlocks", "restartStartsClean",
             "failedCancelNoReuse", "oneGrantMustSuffice", "releasedOwnerCannotWake", "unrelatedActiveMayContinue"} <= declarations, "missing DMA property")
    records = re.findall(r"'SS\.Dma\.(\w+)' (?:depends on axioms: \[([^\]]*)\]|"
                         r"does not depend on any axioms)", output)
    require(len(records) == len(declarations) and {name for name, _ in records} == declarations,
            "incomplete Lean axiom ledger")
    groups = {}
    for name, axioms in records:
        used = sorted(axiom.strip() for axiom in axioms.split(",") if axiom.strip())
        require(set(used) <= {"propext", "Quot.sound"}, f"unexpected axiom in {name}")
        groups[name] = used
    return groups


def rows(output, count):
    result = [Row(*map(int, line.split()[1:])) for line in output.splitlines() if line.startswith("DMA ")]
    require(len(result) == count, f"expected {count} observations, received {len(result)}")
    require(all(row.seq == n for n, row in enumerate(result, 1)), "missing or reordered row")
    return result


def compare(model, actual):
    for a, b in zip(model, actual, strict=True):
        if a != b:
            key = next(k for k in Row._fields if getattr(a, k) != getattr(b, k))
            raise ValueError(f"row {a.seq} {key} differs, Lean {getattr(a, key)}, Rust {getattr(b, key)}")


def rejection_checks(cmd, row, old, counts):
    """Independent checks of public effects in addition to Lean/Rust equality."""
    where = f"row {row.seq}"
    unchanged = row[5:] == old[5:] and row.calls == row.released == 0
    if cmd.op == SUBMIT and not (1 <= cmd.timeout <= LIMIT and 1 <= cmd.arg <= 64 and cmd.thread < 3):
        require(row.code == INVALID and unchanged, f"scalar precedence {where}")
        if not 1 <= cmd.timeout <= LIMIT:
            counts["invalid_timeout"] += 1
    if row.code in (DENIED, STALE):
        require(unchanged, f"rejection side effect {where}")
    if cmd.op == TAKE and row.code == DENIED:
        counts["denied_receipt_lookup"] += 1


def prior_ticket_checks(cmd, row, old, counts):
    if cmd.op == COMPLETE and row.code == STALE and old.waiting:
        counts["stale_callback_while_waiting"] += 1
        if cmd.generation < old.generation and cmd.owner == old.owner and cmd.thread == old.thread:
            if old[16+2*cmd.owner] > 1 and old.waiting & (1 << cmd.thread):
                counts["prior_ticket_after_restart"] += 1


def callback_checks(cmd, row, old, counts):
    where = f"row {row.seq}"
    if cmd.op == COMPLETE and row.code == 0:
        bit = 1 << cmd.thread
        require(row.calls == 345 and row.note & bit and not row.waiting & bit, f"IRQ publication {where}")
        counts["notification_after_release"] += 1
    if cmd.op == CANCEL:
        require(row.note == old.note and row.waiting == old.waiting, f"cancel posted {where}")
    if cmd.op == EXPIRED and not row.code:
        counts["deadline_reached" if row.value else "deadline_pending"] += 1


def quarantine_checks(cmd, row, old, counts):
    where = f"row {row.seq}"
    if row.calls == 3:
        require(row.code == BUSY and row.generation == old.generation and row.note == old.note,
                f"failed stop {where}")
        counts["unconfirmed_stop"] += 1
    if cmd.op == SUBMIT and row.code == BUSY and not row.generation and row.busy and not row.pending_idle:
        counts["quarantine_without_lease" if row.calls else "blocked_after_unconfirmed_start"] += 1


def lifecycle(cmd, row, old, counts):
    owner = cmd.owner
    phase, epoch = row[15+2*owner:17+2*owner]
    other = 1 - owner
    other_app = slice(15+2*other, 17+2*other)
    bits = 3 if owner == 0 else 4
    require(row[other_app] == old[other_app], f"foreign life change {row.seq}")
    require((row.note ^ old.note) & (7 ^ bits) == 0, f"foreign notification change {row.seq}")
    initialized = row.code == 0 and cmd.arg in (START, RESTART)
    require(epoch == old[16+2*owner] + int(initialized), f"wrong generation transition {row.seq}")
    if initialized:
        require(phase == 2 and not (row.note | row.dormant | row.waiting) & bits, f"dirty start {row.seq}")
        require(not (row.busy | row.pending_idle) & (1 << owner), f"outstanding owner {row.seq}")
        counts["initialized_new_generation"] += 1
    if cmd.arg in (STOP, RESTART) and cmd.flags == 4:
        require(row.code == BUSY and phase == 5 and str(row.calls).endswith("161"), f"fresh sample {row.seq}")
        counts["changed_after_cancellation"] += 1


def fault_checks(cmd, row, old, counts):
    owner = cmd.owner
    require(row[19+owner] == old[19+owner] + 1 and row[20-owner] == old[20-owner], f"fault count {row.seq}")
    retry = old[19+owner] < 2 and cmd.arg != 0
    lifecycle(control(RESTART if retry else STOP, cmd.flags, owner), row, old, counts)
    counts["fault_recovery_request"] += 1
    if old[19+owner] == 2:
        require(row[15+2*owner] == 0 and row.code == 0, f"storm not stopped at {row.seq}")
        counts["storm_stopped"] += 1


def audit(commands, actual):
    lease = issued = 0
    counts = Counter()
    for idx, (cmd, row) in enumerate(zip(commands, actual, strict=True)):
        if cmd.op == RESET:
            lease = issued = 0
            continue
        old = actual[idx-1]
        rejection_checks(cmd, row, old, counts)
        prior_ticket_checks(cmd, row, old, counts)
        callback_checks(cmd, row, old, counts)
        quarantine_checks(cmd, row, old, counts)
        if cmd.op == CONTROL:
            lifecycle(cmd, row, old, counts)
        if cmd.op == APP_FAULT:
            fault_checks(cmd, row, old, counts)
        if cmd.op == SUBMIT:
            if row.calls:
                issued += 1
            if row.code == 0:
                require(not lease and row.generation == issued and row.calls == 12, f"lease overlap {row.seq}")
                lease = row.seq
        if row.released:
            require(lease == row.released and str(row.calls).startswith("34"), f"invalid release {row.seq}")
            lease = 0
            counts["released_leases"] += 1
        require(bool(lease) == bool(row.generation), f"lease conservation {row.seq}")
    expected = {"invalid_timeout", "notification_after_release", "released_leases", "denied_receipt_lookup",
                "unconfirmed_stop", "quarantine_without_lease", "blocked_after_unconfirmed_start",
                "initialized_new_generation",
                "deadline_pending", "deadline_reached", "stale_callback_while_waiting",
                "changed_after_cancellation", "fault_recovery_request", "storm_stopped", "prior_ticket_after_restart"}
    require(set(counts) == expected and min(counts.values()) > 0, f"missing coverage {counts}")
    return dict(counts)


def reject(name, callback, *args):
    try:
        callback(*args)
    except ValueError:
        return name
    raise ValueError(f"failed negative control: {name}")


def controls(output, model, actual, commands):
    # Exercise the verifier independently, including damage common to both traces.
    controls_seen = [
        reject("foreign_axiom", ledger, output.replace("propext", "unreviewed", 1)),
        reject("missing_proof", ledger, output.replace("'SS.Dma.badTimeoutUniform'", "'removed'", 1)),
        reject("missing_row", rows, output, len(model) + 1),
        reject("altered_field", compare, model, [actual[0]._replace(value=9), *actual[1:]]),
    ]
    for label, condition, mutate in [
        ("stale_wake", lambda r: r.code == STALE and r.waiting, {"waiting": 0}),
        ("unknown_release", lambda r: r.released, {"released": MASK}),
        ("invalid_timeout", lambda r: r.code == INVALID and commands[r.seq-1].timeout == 0, {"code": BUSY}),
    ]:
        copy = actual.copy()
        idx = next(i for i, row in enumerate(actual) if condition(row))
        copy[idx] = copy[idx]._replace(**mutate)
        controls_seen.append(reject(label, audit, commands, copy))
    return controls_seen


def sources(glue):
    files = [ROOT / path for path in ("proof/lean-toolchain", "proof/SSDma.lean", "tests/acceptance/dma_model.py",
                                      "tests/acceptance/dma_model.rs", "arch/arm/driver.rs", "arch/arm/apps.rs",
                                      "arch/arm/runtime.rs", "arch/arm/mpu.rs")]
    if glue:
        files += [ROOT / path for path in ("tests/acceptance/dma_glue.py", "scripts/port_static/__init__.py",
                                           "scripts/port_static/source.py", "scripts/port_static/abi.py")]
    for name in CRATES:
        files += sorted((ROOT / name / "src").rglob("*.rs"))
    return {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest() for p in files}


def table(data):
    return "".join(" ".join(map(str, row)) + "\n" for row in data).encode("ascii")


def check_glue(selected):
    if not selected:
        return {"status": "N/A", "reason": "not requested"}
    try:
        sys.path.insert(0, str(RUNNER.parent))
        import dma_glue
        return dma_glue.check()
    except ImportError as error:
        return {"status": "UNKNOWN", "reason": str(error)}
    except (ValueError, KeyError, IndexError, TypeError) as error:
        return {"status": "FAIL", "reason": str(error)}


def replay(glue=False):
    initial = sources(glue)
    commands, groups = sequences()
    data = table(commands)
    lean = run("lean", "--version", cwd=PROOF.parent).strip()
    pin = (PROOF.parent / "lean-toolchain").read_text(encoding="utf-8").strip().split(":v")[-1]
    require(f"version {pin}," in lean, "use the pinned Lean toolchain")
    with TemporaryDirectory(prefix="ss-dma-model-") as path:
        tmp = Path(path).resolve()
        compiler = run("rustc", "--version", cwd=tmp).strip()
        file = tmp / "commands.txt"
        file.write_bytes(data)
        output = run("lean", "-j1", "-DwarningAsError=true", "--run", PROOF, file, cwd=PROOF.parent)
        proof = ledger(output)
        model = rows(output, len(commands))
        actual = rows(rust(tmp, file), len(commands))
        bridge = check_glue(glue)
        require(file.read_bytes() == data and sources(glue) == initial, "inputs changed during replay")
    compare(model, actual)
    checks = audit(commands, actual)
    return {
        "status": bridge["status"] if glue else "PASS", "model_status": "PASS", "glue": bridge,
        "scope": "one serialized software DMA route, two owners, three threads, scripted controller samples",
        "hardware": "UNKNOWN", "runtime_glue": "host projection", "lean": lean, "rustc": compiler,
        "axioms": proof, "sequences": groups, "rows": len(commands), "fields": list(Row._fields),
        "identical": True, "checks": checks, "negative_controls": controls(output, model, actual, commands),
        "actions_sha256": sha256(data).hexdigest(),
        "trace_sha256": sha256(table(actual)).hexdigest(), "sources": initial,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit compact evidence")
    parser.add_argument("--glue", action="store_true", help="also review the ARM adapter syntax and call order")
    args = parser.parse_args()
    try:
        summary = replay(args.glue)
    except (FileNotFoundError, subprocess.TimeoutExpired) as error:
        summary = {"status": "UNKNOWN", "reason": str(error)}
    except (ValueError, TypeError, RuntimeError, OSError) as error:
        summary = {"status": "FAIL", "reason": str(error)}
    if args.json:
        print(json.dumps(summary, sort_keys=True, indent=2))
    elif "reason" in summary:
        print(summary["status"], summary["reason"])
    else:
        print(f"PASS {len(summary['axioms'])} theorems, {sum(summary['sequences'].values())} sequences, "
              f"{summary['rows']} identical Rust/Lean rows, sha256 {summary['trace_sha256']}")
        print(summary["checks"])
        print("ARM source", summary["glue"])
    return {"PASS": 0, "FAIL": 1, "UNKNOWN": 2}[summary["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
