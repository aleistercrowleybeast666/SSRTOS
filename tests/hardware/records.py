"""Check a coherent pair from the pin-free C/Rust protected_records fixture.

No hardware access. The caller verifies the target image, UDF opcode and
fault PC ownership separately against the actual ELF.
"""

WORDS = 23


def validate(snapshot):
    fields = {"rounds", "ticks", "acknowledged", "queue", "state", "after_stop"}
    if set(snapshot) != fields or any(type(v) is not int or not 0 <= v < 2**32 for v in snapshot.values()):
        raise ValueError("bad record counters")
    n = snapshot["rounds"]
    if (n < 25 or not 40 <= snapshot["ticks"] - 60 * (n - 1) < 60
            or snapshot["acknowledged"] != 4 or snapshot["queue"] != n
            or snapshot["state"] != n ^ 0xffffffff or snapshot["after_stop"] != n - 5):
        raise ValueError("record round, publication or echo mismatch")


def snapshots(groups):
    if len(groups) != 2:
        raise ValueError("need two sampling groups")
    history = None
    pair = []
    for group in groups:
        last = None
        for row in group:
            if len(row) != WORDS or any(type(w) is not int or not 0 <= w < 2**32 for w in row):
                raise ValueError("bad SWD record width or field")
            magic, version, failure, n, ticks, count, scenario, commit = row[:8]
            if (magic, version, failure, count, scenario) != (0x53534734, 4, 0, 1, 7):
                raise ValueError(f"unexpected record header {row[:8]}")
            if not n or commit != n or row[-1] != n:
                continue
            event = row[8:18]
            if (event[:4] != [6, 1, 1, 1] or not 260 <= event[4] < 280
                    or not event[5] or not event[6] or (event[7] & 0x10000) == 0
                    or event[9] not in (0xfffffffd, 0xffffffed)):
                raise ValueError("unexpected candidate fault")
            if history is not None and event != history:
                raise ValueError("record fault changed")
            history = event
            current = dict(rounds=n, ticks=ticks, acknowledged=row[18],
                           queue=row[19], state=row[20], after_stop=row[21])
            validate(current)
            if last is not None and n < last["rounds"]:
                raise ValueError("record sequence regressed")
            last = current
        if last is None:
            raise ValueError("no committed record snapshot")
        pair.append(last)
    if any(pair[1][k] <= pair[0][k] for k in ("rounds", "ticks", "queue", "after_stop")):
        raise ValueError("no post-fault progress")
    return pair, history
