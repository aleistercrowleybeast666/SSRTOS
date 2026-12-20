"""Check both console readers with an injected byte/error stream. No serial I/O."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from editor import CLI, ROOT, run
from stepped_build import check_features


def check_reader(binary):
    # SsResult values, distinct from the raw bytes 0..255.
    would_block, io, overflow, state = -18, -20, -9, -8
    # Simulate delivery of all 64 queued bytes before a latched FIFO gap.
    prefix = b"sensor scale 1".rjust(64, b"\r")
    samples = [*b"\r\napp li", would_block, *b"st\r\nsys infx\bo\n", *b"sys info!\x7f\n",
               *prefix, overflow, *b"0\r\n", *b"app stop ", io, *b"sensor\n",
               *b"app re", state, *b"start sensor\n", overflow, *b"sensor scale 9\n",
               *(b"x" * 112), 8, *b"\r\nsys i\x00nfo\n", *(b"x" * 111), *b"\nhelp\n",
               *b"sensor status\rapp list\n", *b"app stop sensor"]
    expected = ["app list", "sys info", "sys info", "x" * 111, "help", "sensor status", "app list"]
    result = subprocess.run([binary], input=" ".join(map(str, samples)), capture_output=True,
                            text=True, check=True, timeout=5)
    assert result.stdout.splitlines() == expected, (binary, result.stdout)
    print(f"PASS {binary.stem} gaps, idle, editing, boundaries and resynchronization", flush=True)


def readers(tmp):
    def build(*cmd, **kwargs):
        subprocess.run(cmd, cwd=tmp, check=True, timeout=60, **kwargs)

    inc = ROOT / "sdk/c/include"
    (tmp / "ss_config.h").write_text("#define SS_DEVICE_USART2 0u\n", encoding="ascii")
    common = ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I.", "-I", inc,
              ROOT / "tests/host/console_rx.c"]
    build(*common, ROOT / "examples/shell/console.c", "-o", "console_c.exe")
    check_reader(tmp / "console_c.exe")
    build(*common, "-DSS_RUST_CONSOLE", "-c", "-o", "mock.o")
    build("gcc-ar", "rcs", "libmock.a", "mock.o")
    config = tmp / "config.rs"
    config.write_text("const HANDLE_USART2: ss::driver::Device = ss::driver::Device(0);\n",
                      encoding="ascii")
    (tmp / "main.rs").write_text("fn main() { console::Console_Run() }\n", encoding="ascii")
    rust = ["rustc", "--edition=2021", "-C", "opt-level=s", "-L", "dependency=."]
    for name, source, deps in [
            ("ss_core", "core/src/lib.rs", []),
            ("ss", "sdk/rust/src/lib.rs", ["--extern", "ss_core=libss_core.rlib"]),
            ("console", "examples/rust_console/console.rs", ["--extern", "ss=libss.rlib"])]:
        build(*rust, "--crate-type=rlib", "--crate-name", name, ROOT / source, *deps,
              env=dict(os.environ, SS_APP_CONFIG=str(config)))
    # Host harness only. Discard unreferenced SDK veneers without stubbing the whole kernel.
    build(*rust, "main.rs", "--extern", "console=libconsole.rlib", "-C", "lto=fat",
          "-L", "native=.", "-l", "static=mock", "-o", "console_rs.exe")
    check_reader(tmp / "console_rs.exe")


def configuration(tmp, name, build):
    base, irq = tmp / "original" / name, tmp / name
    base.parent.mkdir()
    run("new", base, name)
    expected = run("validate", base)
    settings = expected["hardware"]["devices"][0]["settings"]
    assert "rx_irq" not in settings
    settings["rx_irq"] = 1
    cmd = [sys.executable, ROOT / "scripts/console-rx.py", irq]
    if name == "rust_console":
        cmd.append("--rust")
    env = dict(os.environ, SSRTOS_CLI=str(CLI.resolve()))
    subprocess.run(cmd, check=True, env=env, timeout=45)
    assert run("validate", irq) == expected
    before = run("editor", irq)
    repeat = subprocess.run(cmd, env=env, capture_output=True, timeout=15)
    assert repeat.returncode != 0 and b"already exists" in repeat.stderr
    assert run("editor", irq) == before
    run("test", irq, error="SS512")
    print(f"PASS {name} IRQ-only change, existing directory refused, CPU proxy refused", flush=True)
    if build:
        result = run("build", irq)
        check_features(result, rx=True)
        assert run("verify", irq)["verification"]["status"] == "PASS"
        print(f"PASS {name} IRQ image, RX feature and artifact verification", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="also build and verify both IRQ images")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    with tempfile.TemporaryDirectory() as directory:
        readers(Path(directory))
    for template in ("shell", "rust_console"):
        with tempfile.TemporaryDirectory() as directory:
            configuration(Path(directory), template, args.build)
