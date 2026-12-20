"""Rebuild the public two-snippet tutorial; no board is contacted."""
from pathlib import Path
import re
import tempfile

from editor import ROOT, run


def snippet(text, name, language):
    pattern = rf"<!-- tutorial:{re.escape(name)} -->\n```{language}\n(.+?)\n```"
    matches = re.findall(pattern, text, re.DOTALL)
    if len(matches) != 1:
        raise ValueError(f"expected exactly one tutorial block {name}")
    return matches[0] + "\n"


def main():
    text = (ROOT / "docs/APPLICATION_DEVELOPMENT.md").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="ss-tutorial-") as d:
        path = Path(d) / "MyController"
        run("new", path, "components", "--mcu", "STM32F407VET6")
        run("validate", path)
        with (path / "system.toml").open("a", encoding="utf-8") as f:
            f.write("\n" + snippet(text, "application", "toml"))
        (path / "heartbeat.c").write_text(snippet(text, "heartbeat.c", "c"), encoding="utf-8")
        run("validate", path)
        built = run("build", path)
        checked = run("verify", path)
        assert checked["verification"]["status"] == "PASS"
        run("report", path)
        run("test", path)
        assert run("verify", path, "--simulation")["verification"]["status"] == "PASS"
        print("PASS tutorial, target and QEMU", built["flash_programmed"], built["ram_reserved"],
              checked["elf_sha256"])


if __name__ == "__main__":
    main()
