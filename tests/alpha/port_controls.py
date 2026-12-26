"""Offline checks for the installation gate and the dual-ended timer comparison."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from port_preflight import refuse
import night
import observe_ports as observe


def clock_checks():
    for board, num, denom in [("f407ve", 1, 100), ("h743zi", 3, 640)]:
        for sign in (-1, 1):
            limit = (denom + sign * num) * 100
            night.review_clock(board, limit, denom * 100)
            refuse(lambda: night.review_clock(board, limit + sign, denom * 100))
            refuse(lambda: night.review_clock(board, 0, denom * 100))
    for unknown in ("F4-C", "g474re"):
        refuse(lambda: night.review_clock(unknown, 500, 500))
    refuse(lambda: night.validate(dict(schema=night.port_inputs.SCHEMA, source=night.port_inputs.PIN,
                                       seconds=150, period=30), field_clock=True))
    refuse(lambda: night.validate(dict(schema="ssrtos-monitor-2", seconds=43200, period=300), field_clock=True))
    print("PASS clock boundaries and 12 negative comparisons")


def receipt_checks(path):
    with path.open(encoding="utf8") as stream:
        event = json.loads(next(stream))
    label = event["board"]
    observe.receipt(event, label)
    refuse(lambda: observe.receipt(event, "other"))
    refuse(lambda: observe.receipt(dict(event, phase="reset"), label))
    for key, value in [("instance", "other"), ("verified", False), ("artifact", "UNKNOWN"),
                       ("mode", "Standard"), ("elf", "")]:
        sample = dict(event["sample"], **{key: value})
        refuse(lambda: observe.receipt(dict(event, sample=sample), label))
    with TemporaryDirectory() as tmp, patch.object(night, "run_instance", side_effect=AssertionError):
        output = Path(tmp) / "unused"
        mapping = {label: dict(profile="f407ve", probe="fixture", uid=[1, 2, 3])}
        for options in [dict(reset=True, ports=True), dict(reset=False, ports=True, can_pair=True),
                        dict(reset=False, ports=False), dict(reset=False, ports=True, receipt=event["sample"])]:
            refuse(lambda: night.run(output, mapping, output, 120, 30, prior_sites={label: event["sample"]}, **options))
        for source in ({}, {label: None}, {label: dict(event["sample"], instance="other")}):
            refuse(lambda: night.run(output, mapping, output, 120, 30, False, prior_sites=source, ports=True))
        if output.exists():
            raise AssertionError("opened output for invalid installation")
    print("PASS 14 refusal controls for retained firmware. No probe access.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, help="ordered raw events of a completed F407 interval")
    args = parser.parse_args()
    clock_checks()
    if args.events:
        receipt_checks(args.events)
