"""Host and cross-target checks. Never opens a probe or a serial port."""
from pathlib import Path
import subprocess
import os

ROOT = Path(__file__).resolve().parents[1]

def run(*args, cwd=ROOT, **options):
    print("+", *args, flush=True)
    return subprocess.run(args, cwd=cwd, check=True, **options)

def check_abi():
    common = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-fno-short-enums",
              "-Isdk/c/include", "-fsyntax-only", "tests/host/abi.c"]
    run("gcc", *common)
    run("arm-none-eabi-gcc", "-mthumb", "-mcpu=cortex-m4", *common)

def main():
    os.environ["SSRTOS_SDK"] = str(ROOT)
    check_abi()
    run("cargo", "test", "--locked", "--workspace")
    run("cargo", "check", "--locked", "-p", "ss-core", "--target", "thumbv7em-none-eabihf")
    run("cargo", "run", "--locked", "-p", "ss-config", "--bin", "ss-schema")
    run("cargo", "build", "--locked", "-p", "ss-cli")
    cli = ROOT / "target/debug/ss"
    run(cli, "build", "examples/minimal")
    run(cli, "test", "tests/simulation/f407")
    run("lake", "build", cwd=ROOT / "proof")

if __name__ == "__main__":
    main()
