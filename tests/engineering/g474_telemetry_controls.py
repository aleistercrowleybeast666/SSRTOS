"""Synthetic controls for the application telemetry reader. No devices involved."""
from copy import deepcopy
from g474_telemetry import PROFILES, analyze, decode


def series(profile):
    duration, period = PROFILES[profile]
    return [dict(slot=i, misses=0, samples=[
        dict(at_ms=t*1000+j, tag=0xDA000000+(1000*t+j)//80+100, same_session=True, fresh=True)
        for j in (100, 1700)]) for i, t in enumerate(range(0, duration+1, period))]


def main():
    if not __debug__:
        raise SystemExit("enable assertions")
    for p in PROFILES:
        rows = series(p)
        s = analyze(rows, p)
        assert s["status"] == "PASS" and s["from_validated_rounds"]["rounds"] == PROFILES[p][0]*1000//80+20
        assert s["from_validated_rounds"]["faults"] + s["from_validated_rounds"]["budget_stops"] == s["from_validated_rounds"]["restarts"]
        assert analyze(rows[:-1], p)["status"] == "UNKNOWN"
        assert analyze([], p)["status"] == "UNKNOWN"
        for key, value, outcome in [
            ("tag", 0xDA000008, "UNKNOWN"), ("tag", 0xDB000020, "FAIL"),
            ("tag", 0xDC000000, "UNKNOWN"), ("tag", 0xDD000000, "UNKNOWN"),
            ("tag", 0xDE000000, "UNKNOWN"), ("tag", 0xDF000007, "FAIL"),
            ("tag", 0xA0000800, "UNKNOWN"), ("tag", 0xDA000064, "UNKNOWN"),
            ("tag", 0xDAFF0000, "UNKNOWN"), ("same_session", False, "UNKNOWN"),
            ("fresh", False, "UNKNOWN"), ("at_ms", 0, "UNKNOWN"),
        ]:
            alt = deepcopy(rows)
            alt[1]["samples"][0][key] = value
            summary = analyze(alt, p)
            assert summary["status"] == outcome and "from_validated_rounds" not in summary
        alt = deepcopy(rows)
        alt[1]["samples"].pop()
        assert analyze(alt, p)["status"] == "UNKNOWN"
        for bad in [rows[1:], rows[::-1], rows + [rows[-1]]]:
            try:
                analyze(bad, p)
            except ValueError:
                continue
            raise AssertionError("slot corruption accepted")
    for word in [-1, False, 2**32, "da000020"]:
        try:
            decode(word)
        except ValueError:
            continue
        raise AssertionError("invalid word accepted")
    print("PASS 2 synthetic sessions, 36 incomplete or damaged series, 4 invalid words")


if __name__ == "__main__":
    main()
