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
    for fixture in ("f407", "ipc", "dynamic", "components"):
        run(cli, "test", f"tests/simulation/{fixture}")
    image = ROOT / "examples/minimal/.ss/build/firmware.elf"
    symbols = run("arm-none-eabi-nm", image, capture_output=True, text=True).stdout
    for name in ("ss_comm_mutex_lock", "ss_comm_queue_send", "ss_comm_semaphore_take",
                 "ss_app_heap_allocate", "ss_comm_object_create", "ss_kernel_thread_create"):
        if name in symbols:
            raise RuntimeError(f"{name} unexpectedly present in Minimal")
    run("lake", "build", cwd=ROOT / "proof")

if __name__ == "__main__":
    main()
