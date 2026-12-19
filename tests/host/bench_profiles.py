"""Check the CLI's physical pin contracts without touching any boards."""
import sys
import tempfile
from pathlib import Path

from editor import run

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/hardware"))
import prepare


def check(project, mutations):
    hw = project / "hardware.toml"
    original = hw.read_text()
    run("validate", project)
    for old, new in mutations:
        assert old in original
        hw.write_text(original.replace(old, new))
        run("validate", project, error="SS208")
    hw.write_text(original)


def check_contracts(tmp):
    for board in ("f407ve", "g474rc", "h743zi"):
        project = prepare.prepare(board, "dma", tmp)
        for action in ("identify", "flash", "observe"):
            result = run(action, project, "--adapter", "cmsis-dap")
            assert result["dry_run"]
        run("flash", project, "--halt-check", error="SS003")
        run("observe", project, "--adapter", "wrong", error="SS003")
        run("identify", project, error="SS726")
        raw = (project / "hardware.toml").read_text()
        mapping = next(line for line in raw.splitlines() if line.startswith("dma ="))
        check(project, [(mapping, ""), ("internal_test = 1", "internal_test = 2"),
                        ("internal_test = 1", "internal_test = 0")])
    for board in ("f407ve", "h743zi"):
        check(prepare.prepare(board, "uart", tmp), [
            ('"PA9", "PA10"', '"PA9"'), ('baud =', 'internal_test = 1, baud ='),
            ('baud = 115200', 'baud = 4000000'), ('irq = 37', 'irq = 38')])
    check(prepare.prepare("f407ve", "bxcan", tmp), [
        ('external = 0', 'external = 1'), ('pins = ["PB8"]', 'pins = []'),
        ('PB8', 'PB9')])
    print("PASS 6 physical configuration profiles and 20 rejected variants, no probe access")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ss-physical-config-") as tmp:
        check_contracts(Path(tmp))
