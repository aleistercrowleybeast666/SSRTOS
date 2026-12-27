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

def check_memory_helpers():
    out = ROOT / "target/acceptance"
    out.mkdir(exist_ok=True, parents=True)
    obj = out / "freestanding.o"
    binary = out / ("memory.exe" if os.name == "nt" else "memory")
    flags = ["-std=c11", "-O2", "-Wall", "-Wextra", "-Werror"]
    run("gcc", *flags, "-ffreestanding", "-fno-tree-loop-distribute-patterns",
        "-Dmemset=Memory_Fill", "-Dmemcpy=Memory_Copy", "-Dmemmove=Memory_Move",
        "-Dmemcmp=Memory_Compare", "-c", "sdk/c/src/ss_memory.c", "-o", obj)
    run("gcc", *flags, "tests/host/memory.c", obj, "-o", binary)
    run(binary)


def main():
    os.environ["SSRTOS_SDK"] = str(ROOT)
    check_abi()
    run("python", "tools/vscode/sdk_docs.py", "--check")
    run("python", "scripts/dependencies.py", "--check")
    run("python", "tests/host/kit.py")
    check_memory_helpers()
    run("python", "tests/host/rust_sdk.py")
    run("python", "tests/host/bench.py")
    run("python", "tests/acceptance/replay.py")
    run("python", "tests/host/checkpoint_replay.py")
    run("python", "tests/host/lock_recovery.py")
    run("python", "tests/host/compact_profiles.py")
    run("python", "tests/performance/footprint_report.py", "--check")
    run("python", "tests/performance/hardware_report.py", "--check")
    run("python", "tests/performance/soak_report.py", "--check")
    run("python", "tests/performance/endurance.py", "--check")
    run("python", "tests/performance/jobs_hardware.py", "--check")
    run("python", "tests/performance/latency_report.py", "--check")
    run("python", "tests/performance/service_load_report.py", "--check")
    run("python", "tests/performance/control_loop_report.py", "--check")
    run("python", "tests/performance/review.py", "--check")
    run("python", "tests/performance/example_report.py", "--check")
    run("python", "tests/performance/board_report.py", "--check")
    run("cargo", "test", "--locked", "--workspace", "--all-features")
    run("cargo", "check", "--locked", "-p", "ss-core", "--target", "thumbv7em-none-eabihf")
    run("cargo", "build", "--locked", "--release", "-p", "ss-extensions",
        "--all-features", "--target", "thumbv7em-none-eabihf")
    run("cargo", "run", "--locked", "-p", "ss-config", "--bin", "ss-schema", "--", "--check")
    run("cargo", "build", "--locked", "-p", "ss-cli", "-p", "ss-verify")
    cli = ROOT / "target/debug/ss"
    run("python", "tests/host/cli_help.py")
    run("python", "tests/host/project_entry.py")
    run("python", "tests/host/bench_profiles.py")
    run("python", "tests/host/loaded_control.py")
    run("python", "tests/host/port_schedule.py")
    run("python", "tests/host/job_sampling.py", "--matrix")
    run("python", "tests/host/adc.py", "--matrix")
    run("python", "tests/host/packages.py", "--matrix")
    run("python", "tests/host/device_grants.py", "--matrix")
    run("python", "tests/host/timer_control.py", "--matrix")
    run("python", "tests/host/sd_read.py")
    run(cli, "build", "examples/sd_fat")
    run(cli, "verify", "examples/sd_fat")
    run("python", "tests/host/realtime.py")
    run("python", "tests/host/latency.py")
    run("python", "tests/performance/realtime_report.py", "--check")
    run("python", "tests/performance/architecture_report.py", "--check")
    run("python", "tests/host/target_timing.py")
    run("python", "tests/host/thumb.py")
    run("python", "tests/host/cortex_models.py")
    run("python", "tests/architecture/run.py")
    run("python", "tests/performance/trace_report.py", "--check")
    run("python", "tests/performance/ready_report.py", "--check")
    run("python", "tests/performance/job_report.py", "--check", "--records")
    run("python", "tests/host/ready_dynamic.py")
    run("python", "tests/host/editor.py")
    run("python", "tests/host/platforms.py")
    run("python", "tests/host/guard_profiles.py", "--smoke")
    run("python", "tests/host/scopes.py")
    run("python", "tests/host/budget_timer.py", "--elf")
    run("python", "tests/acceptance/meter_model.py")
    run("python", "tests/host/stepped_stand.py")
    run("python", "tests/host/stepped_io.py")
    run("python", "tests/host/adc_window.py")
    run("python", "tests/host/quota_trace.py")
    run("python", "tests/host/port_contract.py", "--cross", "--qemu")
    run(cli, "test", "examples/protected_records")
    run("python", "tests/host/record_ports.py", "--elf")
    run("python", "tests/host/observer.py")
    run("python", "tests/host/partition_trace.py", "--check")
    run("python", "tests/host/partition_trace.py")
    run("python", "tests/host/amp.py")
    run("python", "tests/host/esp.py")
    run("python", "tests/host/self_test.py")
    run("python", "tests/host/examples.py")
    run(cli, "build", "examples/minimal")
    decoder = ROOT / "target" / ("pattern.exe" if os.name == "nt" else "pattern")
    run("gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Iexamples/driver",
        "-Isdk/c/include", "tests/host/pattern.c", "examples/driver/pattern.c", "-o", decoder)
    run(decoder)
    for project in ("examples/minimal_led", "examples/driver", "tests/hardware/f407"):
        run(cli, "build", project)
    for action in ("flash", "monitor", "debug"):
        run("python", "tests/hardware/runner.py", action, "tests/hardware/f407")
    run("python", "tests/host/service_policy.py")
    run("python", "tests/host/console_rx.py")
    run(cli, "build", "examples/shell")
    parser = ROOT / "target" / ("shell-bounds.exe" if os.name == "nt" else "shell-bounds")
    run("gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-Isdk/c/include",
        "-Iexamples/shell/.ss/build/app_0", "tests/host/shell_bounds.c",
        "sdk/c/src/ss_shell.c", "-o", parser)
    run(parser)
    run("python", "tests/simulation/uart_shell.py")
    run(cli, "build", "examples/rust_console")
    run("python", "tests/simulation/uart_shell.py", "--rust")
    run(cli, "build", "examples/comprehensive")
    run("python", "tests/simulation/uart_loop.py")
    run("python", "tests/host/control.py")
    run("python", "tests/host/frames.py")
    run(cli, "build", "examples/benchmark")
    run(cli, "test", "examples/benchmark")
    run("python", "tests/performance/qemu_bench.py")
    run("python", "tests/host/qemu_intervals.py", "target/acceptance/benchmark.json",
        "tests/performance/results/qemu/benchmark.json")
    run("python", "tests/host/cycles.py")
    run("python", "tests/host/service_matrix.py")
    run("python", "tests/host/ipc_matrix.py")
    run("python", "tests/performance/ipc_report.py", "--check")
    run("python", "tests/host/byte_ipc.py")
    run("python", "tests/host/event_ipc.py")
    run("python", "tests/host/communication_targets.py", "--example", "events")
    run("python", "tests/host/block_ipc.py")
    run("python", "tests/host/communication_targets.py")
    run("python", "tests/host/communication_targets.py", "--example", "blocks")
    run("python", "tests/performance/size_matrix.py")
    run("python", "tests/host/image_check.py")
    run("python", "tests/host/scopes.py")
    run("python", "tests/host/incremental.py")
    for fixture in ("f407", "ipc", "dynamic", "components", "memory", "tickless", "driver", "rust_driver", "udp"):
        run(cli, "test", f"tests/simulation/{fixture}")
    dev = ROOT / "tests/simulation/protected"
    rejected = subprocess.run([cli, "build", dev, "--json"], capture_output=True, text=True)
    if rejected.returncode == 0 or "SS509" not in rejected.stdout:
        raise RuntimeError("Simulation fixture must not be deployed")
    run(cli, "test", dev)
    run(cli, "test", "tests/simulation/timing")
    run(cli, "test", "tests/simulation/shell")
    if b"PROTECTED\0" not in (dev / ".ss/simulation/firmware.bin").read_bytes():
        raise RuntimeError("missing protected MPU marker")
    image = ROOT / "examples/minimal/.ss/build/firmware.elf"
    symbols = run("arm-none-eabi-nm", image, capture_output=True, text=True).stdout
    for name in ("ss_driver_sd_read_try", "ss_table_EVENT_LINKS", "ss_table_POOL_BASE", "ss_comm_pool_acquire_try", "ss_comm_pool_send_try",
                 "ss_comm_stream_read_try", "ss_comm_message_send_try", "ss_comm_waitset_wait",
                 "ss_table_IPC_MEMBERS", "ss_comm_mutex_lock", "ss_comm_queue_send", "ss_comm_semaphore_take",
                 "ss_app_heap_allocate", "ss_comm_object_create", "ss_kernel_thread_create",
                 "ss_service_shell_query", "ss_service_log_write","ss_service_work_submit"):
        if name in symbols:
            raise RuntimeError(f"{name} unexpectedly present in Minimal")
    run("lake", "build", cwd=ROOT / "proof")

if __name__ == "__main__":
    main()
