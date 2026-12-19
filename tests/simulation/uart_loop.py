"""User-visible commands against the normal six-application image."""
import re

from uart_shell import ROOT, run

FIRMWARE = ROOT / "examples/comprehensive/.ss/build/firmware.elf"
NONZERO = re.compile(r"\bvalue=[1-9]\d*\b")
MEASUREMENT = re.compile(r"\bvalue=(?:4[89]\d|5[01]\d|520)\b")
DEMAND = re.compile(r"\bvalue=(?:7[2-9]\d|8[0-7]\d|880)\b")
CHECKS = [
    ("help", "control target <u32>"),
    ("sys info", "SSRTOS 0.1 comprehensive"),
    ("app list", "estimate Running"),
    ("thread list", "Monitor_Run"),
    ("bus list", "@samples <- sensor.reading"),
    ("bus list", "@commands <- control.command"),
    ("fs cat loop.txt", "No physical actuator"),
    ("sensor latest", MEASUREMENT),
    ("control setpoint", "value=700"),
    ("control output", DEMAND),
    ("control target 901", "command failed"),
    ("control setpoint", "value=700"),
    ("control target 400", "value=400"),
    ("control output", "value=0"),
    ("control target 700", "value=700"),
    ("control output", DEMAND),
    ("app stop control", "denied"),
    ("app restart estimate", "denied"),
    ("recorder count", NONZERO),
    ("telemetry count", NONZERO),
    ("app pause recorder", "accepted"),
    ("recorder count", "wrong state"),
    ("control output", DEMAND),
    ("app resume recorder", "accepted"),
    ("recorder count", NONZERO),
    ("app stop sensor", "accepted"),
    ("app list", "sensor Stopped"),
    ("sensor latest", "wrong state"),
    ("control output", "value=0"),
    ("app start sensor", "accepted"),
    ("app list", "sensor Running generation=2"),
    ("sensor latest", MEASUREMENT),
    ("control output", DEMAND),
    ("app restart recorder", "accepted"),
    ("app list", "recorder Running generation=2"),
    ("recorder count", NONZERO),
    ("log show recorder", "code=3"),
    ("log show console", "code=42"),
    ("watchdog status", "expired_mask=0"),
    ("fault list", "none"),
]


if __name__ == "__main__":
    run(FIRMWARE, CHECKS, "six-application control")
