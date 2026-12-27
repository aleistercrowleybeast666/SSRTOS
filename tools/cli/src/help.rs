//! Side-effect free CLI reference. Help works without an SDK, a project,
//! input on stdin, toolchains or a connected probe.
use crate::Fallible;
use serde_json::{json, Value};

const INTRO: &str = "SSRTOS 0.1  |  Static & Stable Real-Time Operating System

Start with a new folder:
  ss new Demo minimal
  ss build Demo
  ss verify Demo
  ss test Demo
  ss verify Demo --simulation

Use ss help <command> or ss <command> --help for arguments and defaults.
Every command accepts --json. An omitted project means the current directory.";

const HARDWARE: &str = "[project] [--adapter stlink|cmsis-dap] [--probe <serial>]";
const LIVE: &str = "[project] --adapter cmsis-dap [--probe <serial>]";
const IMAGE: &str = "[project]";
const REPORT: &str = "[project] [--simulation]";
const CONFIRM: &str = "[--execute --confirm <MCU@board>]";
const BENCH_NOTE: &str = "Without --execute the command only prepares a plan. Actual hardware use requires the confirmed board. Select a single probe explicitly for CMSIS-DAP.";
const MODES: &str = "Set mode in system.toml. Both Standard and Protected use the same commands. Verification reports the scope of each check.";

// Name, arguments, purpose. Keep the short index and per-command usage together.
const COMMANDS: &[(&str, &str, &str)] = &[
    ("new", "<folder> [template] [--mcu <part>] [--db <folder>] [--pack <folder> | --header <path>] [--shared-sdk | --embed-sdk] [--app-folders] [--ioc <board.ioc> [--enable A,B] [--owner app] [--endpoints I2C1=0x3c] [board options]] [--preview | --review <sha256>]", "The default template is minimal. Use protected_app for a single Protected client. See ss catalog for starter_mcus and ss help import-ioc for board options. Creation never enables IOC controllers implicitly. For a named card worker use dual_storage --mcu <part> --fatfs <FatFs/src> --card-first <lba> --card-count <sectors> [--card-sdmmc2] [--card-wide] [--card-idma] [--card-write] [--card-standard]. The default is Protected read-only."),
    ("sdk list", "", "List installed and explicitly registered SDK directories."),
    ("sdk register", "<folder>", "Check and remember a local installed SDK. No downloads."),
    ("sdk remove", "<snapshot>", "Forget an SDK registration. Does not remove SDK files."),
    ("sdk status", "[project]", "Report the SDK lock, local modifications, evidence reuse and rollback history."),
    ("sdk upgrade", "[project] [--from <sdk>] [--apply --review <sha256>]", "Preview changed files before switching. Refuses to overwrite local edits."),
    ("sdk rollback", "[project] [--entry <id>] [--apply --review <sha256>]", "Review or restore a previous pinned SDK from outside that project."),
    ("vendor", "[project | --mcu <part>] [--select A=HAL,B=LL --owner app [--transfer] [--pack <folder> | --hal <inc> --header <device> --core <inc>] | --remove] [--apply --review <sha256>]", "Review or pin local STM32Cube controllers in flat Standard. Unselected devices stay Native."),
    ("assess", "[project | file.ioc] [--mcu <part>] [--db <folder>] [--pack <folder> | --header <path>] [--enable A,B] [--endpoints I2C1=0x3c] [board options]", "Compare Standard and Protected eligibility, configuration and verified artifact evidence. Read-only."),
    ("stm32 modes", "[--filter <part>] [--capability <unavailable|standard_only|standard_protected>] [--evidence <starter|linked|grouped|board>] [--class <unavailable|standard_only|protected_capable|protected_board_verified>]", "Filter by starter capability and separate Protected records. --class preserves legacy keys. Board records apply only to the named run."),
    ("stm32 list", "[--db <folder>] [--filter <part>]", "Search local CubeMX package references without granting a build profile."),
    ("stm32 inspect", "[--mcu <part>] [--ioc <file>] [--db <folder> | --no-db] [--header <CMSIS>] [--svd <file>] [--hal <folder>] [--patch <file>] [--select <devices>]", "Merge local evidence, preserving unresolved register behavior."),
    ("stm32 generate", "--out <folder> [--mcu <part>] [--ioc <file>] [--db <folder> | --no-db] [--header <CMSIS>] [--svd <file>] [--hal <folder>] [--patch <file>] [--select <devices>]", "Generate and retain a versioned local chip description."),
    ("stm32 select", "--out <folder> --generation <sha256>", "Select a previous unmodified local generation."),
    ("stm32 headers", "--hal <folder>", "Summarize HAL and LL declarations. No build or hardware claim."),
    ("catalog", "[--compact-devices]", "List templates and target profiles. Optionally index repeated device descriptions."),
    ("clock solve", "--mcu <part> (--stdin | --cpu-hz <Hz> [--source <source>] [--hse-hz <Hz>] [--bypass] [--ahb-hz <Hz>] [--apb1-hz <Hz>] [--apb2-hz <Hz>] [--ldo] [--vdd-min-mv <mV>] [--tolerance-ppm <ppm>])", "Solve an exact static clock tree without writing files. --ldo explicitly confirms H743 LDO board wiring."),
    ("clock check", "--mcu <part> --stdin", "Check a manual JSON clock object using the installed MCU adapter."),
    ("platform", "[project | --mcu <part>]", "Inspect static platform plugins, MCU capabilities or a project clock plan."),
    ("studio", "<operation> [--project <folder>] [--ioc <file>] [--asset <folder>] [--parent <folder>] [--apply]", "Desktop and extension JSON transport. Receive typed fields on stdin. Use normal ss commands in scripts."),
    ("toolchain list", "[--mcu <part>]", "Inspect Windows host tools and target libraries for the requested Cortex-M build."),
    ("toolchain install", "rust|arm|lean|qemu|openocd|python [--archive <pinned file>] [--apply --review <sha256>]", "Review a pinned Windows component. Apply installs under SS_TOOLS without changing the system PATH. Rustup needs Internet access for the toolchain and targets."),
    ("doctor", "[--strict]", "Check local tools, versions and installed targets."),
    ("version", "", "Show CLI and schema versions."),
    ("help", "[command]", "Show all commands or a command reference."),
    ("configure", "[project]", "Read and validate hardware.toml and system.toml."),
    ("validate", "[project]", "Check both configuration files without building."),
    ("source", "[project] [--read <file> | --edit]", "List project sources or read a UTF-8 file. For --edit send {revision,path,edit} JSON on stdin. edit is {action:create,text,app?}, {action:save,text,digest} or {action:rename,to,digest}. Use the latest ss editor revision and the digest from --read."),
    ("entry", "[project]", "Create or locate the .ssrtos file for SSStudio. Never changes the two TOML files."),
    ("editor", "[project]", "Read the project, raw files and revision for an editor."),
    ("draft", "[project]", "Validate a JSON draft from stdin without saving."),
    ("save", "[project]", "Check and save a JSON editor request from stdin, including its revision."),
    ("scaffold", "[project] [--apply]", "Preview missing single-source app starters at the root or under apps/. Use --apply to write them."),
    ("migrate", "[project] [--apply]", "Preview a schema v0 to v1 migration. Use --apply to write changes."),
    ("generate", IMAGE, "Generate source and build inputs."),
    ("build", IMAGE, "Build and check a firmware image. Use verify to recheck it later."),
    ("test", IMAGE, "Build a separate simulation image and run its self-test. No board access."),
    ("analyze", REPORT, "Analyze linked resources and timing evidence."),
    ("verify", REPORT, "Check the existing build against the project. Select --simulation to check ss test output."),
    ("report", REPORT, "Read the build report."),
    ("impact", REPORT, "Review changes against the recorded build inputs."),
    ("realtime", "[project] [--matrix] [--check] [--strict] [--require-latency]",
     "Check declared task costs. --check replays evidence. --matrix uses separate architecture assumptions. Measured maxima are not WCET bounds."),
    ("clean", "[project]", "Remove generated project output with SSRTOS ownership checks."),
    ("import-ioc", "<file.ioc> [project] [--mcu <part>] [--enable A,B] [--keep-clock] [--pll-source HSI|CSI|HSE] [--hse-hz Hz] [--hse-mode crystal|bypass] [--lse-hz Hz] [--lse-mode crystal|bypass] [--vdd-min-mv mV] [--ldo] [--usb-power external|regulator] [--prefer local|ioc] [--out <new.toml> | --apply [--review <review>]]",
     "Preview supported STM32 settings. Select --out or --apply to write them."),
    ("driver list", "[project]", "Read the local driver inventory."),
    ("driver add", "<project> <relative-path/driver.toml> --app <owner> [--grant] [--apply] [--expect <plan>]",
     "Preview a local driver. Use --apply to save the plan."),
    ("port new", "<folder> [--mcu <part>] [--level pcb|part|family|arch]", "Create a port workspace."),
    ("port inspect", "[project] [--svd <file>]", "Inspect part and board information."),
    ("port generate", "[project] [--svd <file>]", "Generate port artifacts."),
    ("port check", "[project] [--svd <file>]", "Check a port descriptor."),
    ("port test", "[project] [--svd <file>]", "Run port checks and supported simulation tests."),
    ("port report", "[project] [--svd <file>]", "Read port evidence and limitations."),
    ("flash", HARDWARE, "Plan programming of the verified image. Execution overwrites internal flash sectors."),
    ("debug", HARDWARE, "Prepare a debug session for the selected adapter."),
    ("identify", LIVE, "Check target identification through the selected adapter."),
    ("observe", "[project] --adapter cmsis-dap [--probe <serial>] [--seconds <n>] [--halt-check] [--port <name>]",
     "Sample a supported bench fixture. --halt-check pauses for snapshots."),
    ("inspect", LIVE, "Read an SSD1 thread and fault snapshot without halting."),
    ("cycles", HARDWARE, "Capture cycle_trace, job_trace or schedule_trace data. Execution briefly halts the target."),
    ("monitor", "[project] [--port <name>] [--baud <rate>] [--seconds <n>] [--send <line>] [--expect <text>]",
     "Prepare a serial monitor. Sending requires an explicit --send value."),
];

pub(super) fn show(words: &[String]) -> Fallible<Value> {
    let key = words.join(" ");
    if words.is_empty() {
        let mut text = String::from(INTRO);
        for &(name, _, _) in COMMANDS {
            let section = match name {
                "new" => Some("Project"),
                "generate" => Some("Build"),
                "import-ioc" => Some("Integration"),
                "flash" => Some("Hardware"),
                _ => None,
            };
            if let Some(label) = section {
                text.push_str(&format!("\n\n{label}\n"));
            }
            text.push_str("  ");
            text.push_str(name);
        }
        let usage = format!("{text}\n\n{BENCH_NOTE}\n{MODES}");
        return Ok(
            json!({"usage":usage,"commands":COMMANDS.iter().map(|r|r.0).collect::<Vec<_>>() }),
        );
    }
    let mut lines = Vec::new();
    let mut live = false;
    for &(name, args, description) in COMMANDS {
        if name != key && !matches!(key.as_str(), "port" | "driver" | "stm32" | "clock" | "sdk" | "toolchain") {
            continue;
        }
        if name != key && name.split_whitespace().next() != Some(&key) {
            continue;
        }
        live = matches!(
            name,
            "flash" | "debug" | "identify" | "observe" | "inspect" | "cycles" | "monitor"
        );
        let args = if args.is_empty() {
            String::new()
        } else {
            format!(" {args}")
        };
        let suffix = if live {
            format!(" {CONFIRM}")
        } else {
            String::new()
        };
        lines.push(format!("ss {name}{args}{suffix} [--json]\n  {description}"));
    }
    if lines.is_empty() {
        return Err(format!("SS002 unknown command {key}").into());
    }
    if live {
        lines.push(BENCH_NOTE.to_string());
    }
    if matches!(
        key.as_str(),
        "build" | "verify" | "test" | "flash" | "report"
    ) {
        lines.push(MODES.to_string());
    }
    Ok(json!({"usage":lines.join("\n"),"command":key}))
}
