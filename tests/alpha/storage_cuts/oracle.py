"""Expected outcomes, defined without reading the Rust trace or implementation."""
import hashlib

# Name, number of polls and [first, end) where completion is unconfirmed.
PATHS = [
    ("F407 Read", 41, 0, 0), ("H743 Read", 41, 0, 0), ("Nor Read", 9, 0, 0),
    ("F407 Program", 45, 23, 45), ("H743 Program", 45, 23, 45),
    ("Nor Program", 30, 13, 27), ("Nor Erase", 408, 10, 24),
    ("F407 WarmRead", 21, 0, 0), ("H743 WarmRead", 21, 0, 0),
    ("F407 WarmProgram", 25, 3, 25), ("H743 WarmProgram", 25, 3, 25),
]
CAUSES = ("Cancel", "Thread", "Owner", "Deadline", "Silent", "Io", "Stuck")
SD = """crc Io, cmd Io, echo Unsupported, app Io, voltage Unsupported, capacity Unsupported,
switch Unsupported, rca_error Io, no_rca Io, csd_version Unsupported, csd_length Unsupported,
csd_size Unsupported, locked Io, bad_state Io, data_crc Io, short Io, long Overflow,
remaining Io, program_nack Fault, early_end Fault, status_error Fault, host_end Io"""
NOR = """wel Fault, identity Unsupported, block_protect Denied, complement Denied, not_blank Full,
missing_wel Fault, wel_after Fault, verify Io, erase_first Io, erase_last Io, short_id Io,
ctrl Fault, geometry Fault, not_ready Busy"""
REMOVED = [
    "removed F407 Program Unsupported", "grants F407 ok",
    "removed H743 Program Unsupported", "grants H743 ok",
    "removed Nor Program Denied", "removed Nor Erase Denied", "grants Nor ok",
]


def events():
    for chip in ("F407", "H743", "Nor"):
        yield f"grants {chip} ok"
        if chip != "Nor":
            yield f"expired {chip} 2"
        for case in (NOR if chip == "Nor" else SD).split(","):
            yield f"edge {chip} {case.strip()}"
    for chip in ("F407", "H743"):
        for last in (134217727, 4294967295):
            yield f"last {chip} {last}"
        yield f"delayed {chip} ok"
        for held in ("false", "true"):
            yield f"latch {chip} {held} Fault"
    yield "delayed Nor ok"


def applies(path, cause, index):
    # Issue, reply, drain per NOR transaction. Only a missing reply emulates silence.
    if cause not in ("Silent", "Io"):
        return True
    if path.startswith("Nor "):
        return index % 3 == 1 if cause == "Silent" else index % 3 != 0
    # A retained card selection omits 10 issue/reply pairs.
    step = index + (20 if "Warm" in path else 0)
    reply = (step < 24 and step % 2 == 1) or step in (42, 44)
    return reply or (cause == "Io" and 24 <= step <= 40)


def outcome(path, cause, index, first, end):
    if not applies(path, cause, index):
        return "-"
    if cause == "Stuck" or first <= index < end:
        return "I"
    return "R"


def verify(actual, removed):
    expected = list(events())
    summary = {}
    for path, length, first, end in PATHS:
        expected.append(f"normal {path} {length} {first} {end}")
        rows = {}
        for cause in CAUSES:
            cells = "".join(outcome(path, cause, i, first, end) for i in range(length))
            expected.append(f"cuts {path} {cause} {cells}")
            rows[cause] = [cells.count("R"), cells.count("I")]
        summary[path] = dict(polls=length, unconfirmed=[first, end], by_cause=rows)
    for label, raw, want in [("write", actual, expected), ("read_only", removed, REMOVED)]:
        if raw != "\n".join(want) + "\n":
            for i, (a, b) in enumerate(zip(raw.splitlines(), want), 1):
                if a != b:
                    raise ValueError(f"{label} mismatch line {i}, expected {b[:64]}")
            raise ValueError(f"incomplete or extra {label} output")
    pairs = [pair for p in summary.values() for pair in p["by_cause"].values()]
    return dict(
        paths=summary, polls=sum(p["polls"] for p in summary.values()),
        reusable=sum(r for r, _ in pairs), isolated=sum(i for _, i in pairs),
        edges=sum(row.startswith("edge ") for row in expected),
        removed=sum(row.startswith("removed ") for row in REMOVED),
        write_sha256=hashlib.sha256(actual.encode("ascii")).hexdigest(),
        read_only_sha256=hashlib.sha256(removed.encode("ascii")).hexdigest(),
    )
