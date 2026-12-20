"""Check that the ready-list certificate covers reserved worker slots as well as boot tasks."""
from pathlib import Path
import tempfile

from editor import run


def exercise(path):
    run("new", path, "dynamic")
    config = path / "system.toml"
    original = config.read_text(encoding="utf-8")
    assert original.count("[build]") == 1 and original.count("[apps.dynamic]") == 1
    # Use the same output directory in both passes to exercise stale-evidence removal.
    for enabled in (True, False):
        source = original.replace("[build]", f"[build]\nlean = {str(enabled).lower()}")
        config.write_text(source, encoding="utf-8", newline="\n")
        build = run("build", path)
        check = run("verify", path)
        report = run("report", path)
        assert build["lean_theorems"] == check["lean_theorems"]
        assert check["verification"]["status"] == "PASS" and check["verification"]["scope"] == "artifact"
        if enabled:
            model = report["lean"]
            assert check["lean_theorems"] == model["theorems"] > 0
            queue = model["ready_queue"]
            assert queue["thread_slots"] == queue["thread_tests_at_most"] == queue["priority_visits_at_most"] == 2
            assert queue["theorem"] == "SS.cfgReadyCost" and queue["theorem"] in model["transitive_axioms"]
            assert queue["requires"] and not queue["cycles_measured"] and model["hardware_time_status"] == "UNKNOWN"
        else:
            assert report.get("lean") is None and check["lean_theorems"] is None
    print("PASS ready-list bound includes dynamic quota and expires when proof generation is disabled")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp) / "dynamic")
