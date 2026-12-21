# Getting started with SSRTOS

[中文首页](../README.md) · [Example index](../examples/README.md) · [Target measurements](acceptance/MEASUREMENTS.md)

SSRTOS is a static-first real-time operating system for microcontrollers. It has an independent Rust `no_std` kernel, a C ABI and C and Rust application SDKs. It targets embedded robotics, industrial controllers and sensor acquisition.

A thread is a scheduling unit. An application groups threads, memory, resource limits and recovery policy. Ports describe the data an application expects. Static connections select how the data travels. A controller can read the latest estimate while a recorder buffers samples in a bounded queue. See the [six-application temperature controller](../examples/comprehensive/README.md).

For integration limits see the [Safety Manual](SAFETY_MANUAL.md) and the [current acceptance matrix](acceptance/MATRIX.md) and [reuse limits](acceptance/ENGINEERING.md). [Offline checks](../tests/acceptance/README.md) use saved observations and do not require a board. Use the recorded configuration and executable identity when interpreting a result. The project owner has yet to choose a repository license.

To create the [reference projects](WINDOWS.md#准备参考工程), run `python scripts/prepare-examples.py 'D:\Projects\ThreeBoards'` in the SDK root and open `START.html` in the new folder. The default run builds and compares five target configurations without accessing a board. Add `--only g474rc-multiboard` to select one, or `--sources-only` to skip compilation and leave the artifact checks UNKNOWN.

Use `python tests/acceptance/scope.py --assess Protected` for the shared reference scope. Add `--include` and the IDs of any additional capabilities or timing commitments. Strict physical timing proofs, complete microarchitecture models and model-to-binary refinement have a separate [research appendix](acceptance/MATRIX.md#research). Mandatory configuration checks still apply.

## Run the component example

Use PowerShell 7 in the checkout. The reference setup uses Rust 1.90, Arm GNU Toolchain 14.3.Rel1 with GDB, host GCC and Python 3.11 or newer. The simulation below uses QEMU with the netduinoplus2 machine. Provide the tools on PATH or set SS_TOOLS before sourcing the environment script.

```powershell
. .\scripts\env.ps1
rustup target add thumbv7em-none-eabihf
cargo build --locked -p ss-cli -p ss-verify
ss doctor
ss new .\target\my_control components --mcu STM32F407VET6
ss validate .\target\my_control
ss build .\target\my_control
ss verify .\target\my_control
ss test .\target\my_control
ss verify .\target\my_control --simulation
```

Use a new output folder. Open [hardware.toml](../examples/components/hardware.toml) to inspect the MCU, clock and memory. Use [system.toml](../examples/components/system.toml) to inspect applications, priorities and connections. The sensor is written in C and the consumer in Rust. The CLI writes the normal ELF, BIN, HEX and report to `.ss/build`. It writes a separate image to `.ss/simulation` for QEMU. Never flash the simulation image. No command above programs a board.

## Evidence and limits

* Standard supports static allocation, optional per-application dynamic quotas and selectable memory protection. Application isolation requires enabling the relevant enforcement and platform features.
* Select Protected in system.toml. Use the same build and verification commands as Standard. Protected requires the supported MPU and timing port, static resources, O0, Lean 4.19.0 and impact checks. Hardware observations and project deadlines have independent evidence.
* [Hardware records](acceptance/BOARD_CHANGES.md) cover selected STM32F407VE, G474RC and H743ZI fixtures. The [cycle report](acceptance/MEASUREMENTS.md) covers specific workloads and configurations. Establish worst-case bounds for the actual clock, memory configuration, interrupts and load before relying on a deadline.
* `ss realtime examples/incremental` generates a conditional timing proof directly from the project settings. Add `--check` to replay it. [The model](../proof/SSRealtime.lean) computes a lower bound valid at every discrete release phase and checks a witness attaining it. A job completion proof requires declared execution, interference and blocking bounds.
* Lean checks abstract mathematical properties and generated numeric obligations. Correctness of the compiler, exception entry, assembly and physical timing are outside the current proof.
* For the test suite, start with `cargo test --locked --workspace`. The full `python scripts/check.py` suite also needs the other cross targets, the Espressif tools and Lean. It does not require a probe.

See the [design](ARCHITECTURE.md), [public API](API.md), [porting contract](PORTING.md), [safety notes](SAFETY_MANUAL.md) and [current limitations](KNOWN_ISSUES.md). Most detailed engineering documents are in Chinese.
