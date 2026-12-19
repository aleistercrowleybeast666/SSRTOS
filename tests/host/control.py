"""Exercise the real control path and its stale-data failure oracle."""
from pathlib import Path
import tempfile

from editor import run


def check(home):
    project = home / "loop"
    run("new", project, "comprehensive")
    config = project / "system.toml"
    text = config.read_text(encoding="utf-8")
    sample = 'to = "control.feedback"\nchannel = "State"\ncapacity = 1\nmax_age_ticks = 25'
    assert text.count(sample) == 1
    config.write_text(text.replace(sample, sample[:-2] + "0"), encoding="utf-8")
    error = run("test", project, error="SS508")
    assert "RESULT 7 FAULTS 1" in error["message"], error
    config.write_text(text, encoding="utf-8")
    assert "RESULT 0 FAULTS 1" in run("test", project)["simulation"]
    print("PASS detected stale filter output when expiration was disabled, then verified recovery")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss control system ") as temp:
        check(Path(temp))
