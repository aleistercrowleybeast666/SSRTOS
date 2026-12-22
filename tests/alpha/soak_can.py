"""Two independent bxCAN telemetry streams. Not part of the CPU continuity predicate."""
import alpha_support as c
from alpha_support import require
from duplex_can import ROLES, parse

TOTALS = "attempted accepted busy errors received bad duplicate gaps backwards".split()


def check(frame):
    n = frame["attempted"]
    require(0 < n < 1 << 24 and frame["accepted"] + frame["busy"] <= n
            <= frame["accepted"] + frame["busy"] + frame["errors"]
            and frame["peak"] >= frame["silence"], "CAN enqueue or silence counters")
    if frame["received"]:
        require(1 <= frame["initial"] <= frame["recent"] <= n
                and 0 < frame["first"] < 1 << 24 and 0 < frame["last"] < 1 << 24
                and frame["silence"] == n - frame["recent"], "CAN receive counters")
    else:
        require(not any(frame[k] for k in "initial recent first last silence peak".split()), "empty RX")


def diff(x, y):
    return {k: y[k]-x[k] for k in TOTALS}


def step(a, b):
    check(b)
    require(all(v >= 0 for v in diff(a, b).values()) and a["peak"] <= b["peak"]
            and (a["attempted"] != b["attempted"] or a == b), "CAN counters regressed")
    if a["received"]:
        require(a["first"] == b["first"] and a["initial"] == b["initial"]
                and a["recent"] <= b["recent"], "different CAN history")
        if b["backwards"] == a["backwards"]:
            d = diff(a, b)
            require(b["last"]-a["last"] == d["received"]+d["gaps"]-d["duplicate"],
                    "sequence and receive counters disagree")


def decode(packet):
    return parse(dict(duplex=packet, job=[0, 0, 0, packet[1]]))


def stream(item, label):
    require(item["instance"] == item["duplex"] == label and item["profile"] == "f407ve", "wrong endpoint")
    start, end = (item[k]["f407ve"] for k in ("start", "finish"))
    require(start["can_btr"] == end["can_btr"] == 0x1c0002, "CAN nominal rate changed")
    a, b = parse(start), parse(end)
    check(a)
    current = a
    frames, missing = [], []
    for point in item["samples"]["f407ve"]:
        index = point["index"]
        if "can" not in point:
            missing.append(index)
            continue
        g = point["can"]
        require(type(g["valid"]) is int and 0 <= g["valid"] <= g["total"] == 64
                and c.replay.digest(g["digest"]), "incomplete CAN group")
        if g["valid"] < 2:
            missing.append(index)
            continue
        x, y = decode(g["first"]), decode(g["last"])
        step(current, x)
        step(x, y)
        current = y
        if x["attempted"] == y["attempted"]:
            missing.append(index)
            continue
        frames.append((c.replay.utc(point["utc"]), index, y))
    step(current, b)
    require(len(frames) >= 3, "not enough CAN groups")
    return dict(start=a, end=b, esr=[start["can_esr"], end["can_esr"]], gaps=missing, frames=frames)


def pair(items):
    """Exclude staggered starts and final stops only in the secondary comparison."""
    pair_data = {name: stream(items[name], name) for name in ROLES}
    streams = {name: row["frames"] for name, row in pair_data.items()}
    # Common wall range from the second live group to the earlier last live group.
    # Keep each endpoint's actual timestamps and rates. No interpolation.
    left = max(t[1][0] for t in streams.values())
    right = min(t[-1][0] for t in streams.values())
    require(left < right and len({items[k]["period"] for k in ROLES}) == 1, "no common interval")
    out = {}
    for name, row in pair_data.items():
        peer = next(v for n, v in pair_data.items() if n != name)
        sampled = [(s, i, r) for s, i, r in row["frames"] if left <= s <= right]
        require(len(sampled) >= 2, "short overlap")
        t0, k, a = sampled[0]
        t1, last, b = sampled[-1]
        counters = diff(a, b)
        central = dict(begin=t0.isoformat(), end=t1.isoformat(), groups=len(sampled), indices=[k, last],
                       increments=counters, sequence=[a["last"], b["last"]])
        covered = all(peer["start"]["attempted"] <= r["last"] <= peer["end"]["attempted"]
                      for _, _, r in sampled)
        require(counters["received"] > 0 and counters["accepted"] > 0 and covered, "no linked progress")
        # SS_OK means submitted. It is not a hardware acknowledgement.
        central["no_observed_loss"] = (last-k+1 == len(sampled) and
                                       all(not counters[q] for q in
                                           ("busy", "errors", "bad", "duplicate", "gaps", "backwards")))
        out[name] = dict(esr=row["esr"], missing=row["gaps"], full=diff(row["start"], row["end"]),
                         total={k: row["end"][k] for k in TOTALS+["peak", "silence"]}, interior=central)
    return out
