# Getting started with SSRTOS

[中文首页](../README.md) · [Example index](../examples/README.md) · [Performance and resources](PERFORMANCE.md) · [Alpha notes](ALPHA_RELEASE.md)

SSRTOS is a static-first real-time operating system for microcontrollers. It has an independent Rust `no_std` kernel, a C ABI and C and Rust application SDKs. It targets embedded robotics, industrial controllers and sensor acquisition.

**Protected board evidence covers three part numbers**. STM32F407VET6 and STM32H743ZIT6 have [wired runs](../tests/alpha/PORT_NIGHT.md) and [four internal device trials](../tests/alpha/PORT_DEVICES.md). STM32G474RET6 has an [application-level wireless observation](../tests/alpha/G474_APPLICATION.md). For an exact part, open the [offline selector](STM32_MODES.html?lang=en). Among F4, G4 and H7 devices, 579 Protected starter images were compared in 33 software groups. Eighty-one native entries also have four device images each. A match lets you reuse the corresponding software evidence. Check the board, configuration, and build separately.

A thread is a scheduling unit. An application groups threads, memory, resource limits and recovery policy. Ports describe the data an application expects. Static connections select how the data travels. A controller can read the latest estimate while a recorder buffers samples in a bounded queue. See the [six-application temperature controller](../examples/comprehensive/README.md).

For integration limits see the [Safety Manual](SAFETY_MANUAL.md) and the [current acceptance matrix](acceptance/MATRIX.md) and [reuse limits](acceptance/ENGINEERING.md). [Offline checks](../tests/acceptance/README.md) use saved observations and do not require a board. Use the recorded configuration and executable identity when interpreting a result. **v0.1.0-alpha.1 is a local evaluation candidate.** Original work is [MIT licensed](../LICENSE). Preserve the copyright and permission notice in copies or substantial portions. You choose the license for your own application. [Third-party terms](../THIRD_PARTY.md) and verification scope remain separate. Public release awaits maintainer approval.

To create the [reference projects](WINDOWS.md#准备参考工程), run `python scripts/prepare-examples.py 'D:\Projects\ThreeBoards'` in the SDK root and open `START.html` in the new folder. The default run builds and compares five target configurations without accessing a board. Add `--only g474rc-multiboard` to select one, or `--sources-only` to skip compilation and leave the artifact checks UNKNOWN.

Use `python tests/acceptance/scope.py --assess Protected` for the shared reference scope. Add `--include` and the IDs of any additional capabilities or timing commitments. Strict physical timing proofs, complete microarchitecture models and model-to-binary refinement have a separate [research appendix](acceptance/MATRIX.md#research). Mandatory configuration checks still apply.

## Choose an STM32 starter

Download and open the [offline STM32 selector](STM32_MODES.html) to filter parts and check the evidence for a given template. Use **Installed platforms** in SSStudio or run `ss stm32 modes --filter G474 --json`. The SDK recognizes 2,442 Cortex-M order references from DB.6.0.150. The four choices mean below the minimum, Standard only, Protected capable, and Protected with a historical board record. The last two also support Standard. Use `ss assess --mcu STM32G474RET6 --json` for the recommended template and its limits. For an IOC or an existing project, run `ss assess board.ioc --json` or `ss assess . --json`. Always check the actual image with `ss build .` and `ss verify .`.

For F4, G4 and H7, **Matched starters** in the selector compares each compiled starter with a reference of the same group. It checks the entire BIN except the separately verified 32-byte configuration digest, plus the load and protection layout. The [scope table](STM32_REFERENCE.md) separates the comparison from [board observations](../tests/alpha/PORT_NIGHT.md). Check the actual package, peripheral instance, DMA route and clock. A matching starter carries no peripheral grants.

The reset-clock Protected port provides a single active CPU, an MPU and a dedicated budget timer. It grants no peripheral access. Use Standard for generic HAL/LL calls. M33 needs a matching single-domain boot. For supported dual-core parts the other core must have stayed stopped since cold reset. Historical G474RE data used an RC-sized link profile. A new board needs a fresh check. See the [port conditions](PROTECTED_PORTS.md) and [support table](STM32_SUPPORT.md).

## Which package do I need?

* **SSStudio Portable** is the easiest desktop option in current engineering previews. Extract the entire folder and open `SSStudio.exe`. Drop a folder, either project TOML or a `.ssrtos` file on the launcher. To double-click projects in Explorer, run `Associate.cmd` once per user. Repeat after moving the portable folder. Run `.\SSStudio.exe --unassociate` before removing it. New projects include a marker. Use **Create .ssrtos** in the TOML editor or `ss entry <folder>` for older projects. Use the `sdk` subdirectory for the SDK commands below.
* **Windows x64** includes the source SDK, command line tools, SSStudio and a local VSIX. Keep the entire directory together. From the folder containing `manifest.json` run `python scripts/release.py --check-installed`. The base version of the tools is 0.1.0. Check the preview ID, full Git revision and SHA-256 list separately. SSStudio needs .NET Framework 4.8 and the WebView2 Runtime.
* **SDK** is the source tree with dependency notices. The **examples** and **verification** archives are optional reading material for the same revision. Use a matching full kit to build, simulate or replay evidence. `python scripts/check-alpha.py` rechecks records without accessing any board.
* Install the toolchain separately. For a prebuilt Windows kit, omit the `build-cli.py` step below. Install the target once if needed. From source, build the CLI and the independent verifier first.

## Run the component example

Use PowerShell 7 in the checkout. The reference setup uses Rust 1.90, Arm GNU Toolchain 14.3.Rel1 with GDB, host GCC and Python 3.11 or newer. The simulation below uses QEMU with the netduinoplus2 machine. Provide the tools on PATH or set SS_TOOLS before sourcing the environment script.

```powershell
. .\scripts\env.ps1
rustup target add thumbv7em-none-eabihf
python scripts/build-cli.py
ss doctor
ss new .\target\my_control components --mcu STM32F407VET6
ss validate .\target\my_control
ss build .\target\my_control
ss verify .\target\my_control
ss test .\target\my_control
ss verify .\target\my_control --simulation
```

The script builds both tools using `cargo build --locked`. On Windows, non-ASCII source paths use temporary host build outputs to support the GNU linker. If your temporary directory also contains non-ASCII characters, pass `--work-root D:/Build` with an existing writable ASCII directory. Set up Rust, Cargo and the host C compiler in paths the linker can read.

Use a new output folder. Open [hardware.toml](../examples/components/hardware.toml) to inspect the MCU, clock and memory. Use [system.toml](../examples/components/system.toml) to inspect applications, priorities and connections. The sensor is written in C and the consumer in Rust. The CLI writes the normal ELF, BIN, HEX and report to `.ss/build`. It writes a separate image to `.ss/simulation` for QEMU. Never flash the simulation image. No command above programs a board.

## Try two isolated storage workers

Install Lean 4.19.0, then choose `dual_storage` in SSStudio or run the commands below. The default project uses memory devices and does not write to a card or external Flash.

```powershell
$pair = Join-Path $HOME 'SSRTOS-Storage'
ss new $pair dual_storage
ss validate $pair
ss build $pair
ss verify $pair
ss test $pair
ss verify $pair --simulation
```

A worker has a dedicated application, MPU regions, budget, bounded buffers and device grant. The critical application submits a short asynchronous request. Faults are captured first in a preallocated kernel buffer. Native card and NOR operations remain experimental. A timeout cannot prove that a write was cancelled. An uncertain device stays isolated. See the [example](../examples/dual_storage/README.md), [storage contract](STORAGE.md) and [known limitations](KNOWN_ISSUES.md).

## Evidence and limits

* Standard supports static allocation, optional per-application dynamic quotas and selectable memory protection. Application isolation requires enabling the relevant enforcement and platform features.
* Select Protected in system.toml. Use the same build and verification commands as Standard. Protected requires the supported MPU and timing port, static resources, O0, Lean 4.19.0 and impact checks. Hardware observations and project deadlines have independent evidence.
* [Hardware records](acceptance/BOARD_CHANGES.md) cover selected STM32F407VE, G474RC and H743ZI build profiles. The G474 reference board was identified as an STM32G474RET6 on 2026-12-22. Records labelled `g474rc` on that board do not establish results on RCT6 silicon. The [cycle report](PERFORMANCE.md) and [eight timing observations](acceptance/ALPHA_TIMING.md) cover specific workloads and configurations. Establish worst-case bounds for the actual clock, memory configuration, interrupts and load before relying on a deadline.
* [Four-board trials](../tests/alpha/FIELD30.md) used three separate F407 boards and one H743. Standard UART transfers checked 8,192 bytes in each direction in separate trials. A CAN pair completed 4,096 request/reply rounds. Keep the congestion phase separate. A successful send submits a frame to the mailbox. Delivery needs its own confirmation.
* H743 ran two Protected owners for the SD card and the external NOR. The NOR owner completed four reads during the card owner's five stopped rounds. The result is specific to single-line PIO, read-only media and that schedule. Do not assume write atomicity or general deadline guarantees. Review [conditional supply](acceptance/ALPHA_SUPPLY.md) before choosing a budget.
* The default STM32 image starts at `0x08000000` and can overwrite a resident bootloader. A smaller `flash_bytes` value does not reserve space at the start of Flash. Check the load addresses, erase pages and board-specific update protocol before programming.
* `ss realtime examples/incremental` generates a conditional timing proof directly from the project settings. Add `--check` to replay it. [The model](../proof/SSRealtime.lean) computes a lower bound valid at every discrete release phase and checks a witness attaining it. A job completion proof requires declared execution, interference and blocking bounds.
* Lean checks abstract mathematical properties and generated numeric obligations. Correctness of the compiler, exception entry, assembly and physical timing are outside the current proof.
* Run `python scripts/check-alpha.py` from a complete checkout to check the recorded evidence without touching a probe. `python tests/acceptance/scope.py --assess Protected --include A30` also checks physical storage ownership and recovery. UNKNOWN means that the evidence for the selected scope is incomplete.
* For the test suite, start with `cargo test --locked --workspace`. The full `python scripts/check.py` suite also needs the other cross targets, the Espressif tools and Lean. It does not require a probe.

See the [design](ARCHITECTURE.md), [public API](API.md), [porting contract](PORTING.md), [safety notes](SAFETY_MANUAL.md) and [current limitations](KNOWN_ISSUES.md). Most detailed engineering documents are in Chinese.
