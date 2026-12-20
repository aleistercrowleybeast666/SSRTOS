mod analysis;
mod apps;
mod args;
mod bare;
mod bench;
mod build;
mod clock;
mod editor;
mod esp;
mod evidence;
mod gen;
mod impact;
mod inputs;
mod ioc;
mod matrix;
mod metadata;
mod output;
mod packages;
mod partition;
mod policy;
mod port;
mod project;
mod proof;
mod realtime;
mod services;
mod smoke;
use serde_json::{json, Value};
use ss_config::Project;
use std::{
    env,
    path::{Path, PathBuf},
    process::{Command, ExitCode},
};

type Fallible<T> = Result<T, Box<dyn std::error::Error>>;

fn sdk() -> Fallible<PathBuf> {
    let root = env::var_os("SSRTOS_SDK")
        .map(PathBuf::from)
        .or_else(|| {
            env::current_exe()
                .ok()?
                .ancestors()
                .find(|p| p.join("arch/arm/entry.S").is_file())
                .map(Path::to_path_buf)
        })
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."));
    if !root.join("arch/arm/entry.S").is_file() {
        return Err("SS001 set SSRTOS_SDK to the SDK root".into());
    }
    Ok(root.canonicalize()?)
}
fn version(tool: &str) -> Option<String> {
    let o = Command::new(tool).arg("--version").output().ok()?;
    if !o.status.success() {
        return None;
    }
    let bytes = if o.stdout.is_empty() {
        o.stderr
    } else {
        o.stdout
    };
    Some(String::from_utf8_lossy(&bytes).lines().next()?.into())
}
fn doctor(root: &Path, strict: bool) -> Fallible<Value> {
    let mut data =
        json!({"sdk":build::text(root),"ss":env!("CARGO_PKG_VERSION"),"protected_release":false});
    let mut missing = Vec::new();
    for (key, tool, required) in [
        ("rustc", "rustc", true),
        ("cargo", "cargo", true),
        ("arm", "arm-none-eabi-gcc", true),
        ("ld", "arm-none-eabi-ld", true),
        ("objcopy", "arm-none-eabi-objcopy", true),
        ("nm", "arm-none-eabi-nm", true),
        ("size", "arm-none-eabi-size", true),
        ("gdb", "arm-none-eabi-gdb", false),
        ("qemu", "qemu-system-arm", false),
        ("qemu_rv32", "qemu-system-riscv32", false),
        ("riscv_gcc", &*esp::rvcc(), false),
        ("xtensa_gcc", &*esp::xtcc(), false),
        ("xtensa_rustc", &*esp::xtrust(), false),
        ("esptool", &*esp::packer(), false),
        ("qemu_c3", &*esp::qemu("esp32c3"), false),
        ("qemu_s3", &*esp::qemu("esp32s3"), false),
        ("python", "python", false),
        ("lean", "lean", false),
        ("openocd", "openocd", false),
    ] {
        let item = if key == "esptool" {
            Command::new(tool)
                .arg("version")
                .output()
                .ok()
                .filter(|o| o.status.success())
                .map(|o| {
                    String::from_utf8_lossy(&o.stdout)
                        .lines()
                        .next()
                        .unwrap_or("")
                        .trim()
                        .to_owned()
                })
        } else if matches!(key, "qemu_c3" | "qemu_s3") {
            version(tool).filter(|_| {
                esp::has_model(
                    tool,
                    if key == "qemu_c3" {
                        "esp32c3"
                    } else {
                        "esp32s3"
                    },
                )
            })
        } else {
            version(tool)
        };
        if required && item.is_none() {
            missing.push(tool.to_owned())
        }
        data[key] = json!(item);
    }
    let mut targets = std::collections::BTreeMap::new();
    for chip in ss_config::chip::PROFILES {
        targets.entry(chip.target).or_insert_with(|| {
            if chip.driver == "esp32s3" {
                return ["libcore.rlib", "libcompiler_builtins.rlib"]
                    .iter()
                    .all(|n| esp::xtlibs().join(n).is_file())
                    && Command::new(esp::xtrust())
                        .args(["--target", chip.target, "--print", "cfg"])
                        .output()
                        .is_ok_and(|o| o.status.success());
            }
            Command::new("rustc")
                .args(["--target", chip.target, "--print", "target-libdir"])
                .output()
                .ok()
                .filter(|o| o.status.success())
                .and_then(|o| std::fs::read_dir(String::from_utf8_lossy(&o.stdout).trim()).ok())
                .is_some_and(|entries| {
                    entries
                        .flatten()
                        .any(|e| e.file_name().to_string_lossy().starts_with("libcore-"))
                })
        });
    }
    if !targets["thumbv7em-none-eabihf"] {
        missing.push("thumbv7em-none-eabihf".to_owned())
    }
    data["targets"] = json!(targets);
    data["missing_required"] = json!(missing);
    data["standard_ready"] = missing.is_empty().into();
    if strict && !missing.is_empty() {
        return Err(format!("SS004 missing build tools: {}", missing.join(", ")).into());
    }
    Ok(data)
}

const USAGE: &str = r#"SSRTOS 0.1  –  Static & Stable Real-Time Operating System

ss new <folder> [template]                        ss catalog
ss doctor [--strict]                              ss version
ss configure | validate | clean [project]
ss driver list [project]
ss driver add <project> <relative-path/driver.toml> --app <owner> [--grant] [--apply] [--expect <plan>]
ss editor | draft | save [project]                draft/save read JSON from stdin
ss scaffold [project] [--apply]                   create missing single-source app starters
ss migrate [project] [--apply]                    v0 to v1, default preview
ss generate | build | test [project] [--protected-dev]
ss analyze | verify | report | impact [project] [--simulation] [--protected-dev]
ss realtime [project] [--matrix] [--check] [--strict] [--require-latency]  prove or replay timing contracts
ss import-ioc <file.ioc> [project] [--mcu <part>] [--enable A,B] [--out <new.toml> | --apply]
ss port new <folder> [--mcu <part>] [--level pcb|part|family|arch]
ss port inspect | generate | check | test | report [project] [--svd <file>]
ss flash | debug [project] [--adapter stlink|cmsis-dap] [--probe <serial>] [--execute --confirm <MCU@board>]
ss identify | observe | inspect [project] --adapter cmsis-dap [--probe <serial>] [--execute --confirm <MCU@board>]
    observe also accepts --seconds <n>, --halt-check and --port <name> for dedicated fixtures
ss cycles [project] [--adapter stlink|cmsis-dap] [--probe <serial>] [--execute --confirm <MCU@board>]
    captures the selected cycle_trace, job_trace or schedule_trace buffer and briefly halts the target on execution
ss monitor [project] [--port <name>] [--baud <rate>] [--seconds <n>] [--send <line>] [--expect <text>] [--execute --confirm <MCU@board>]

All commands accept --json. Omitted project means the current directory.
Hardware operations are dry runs until --execute and explicit identity confirmation.
Protected development builds and live sessions require --protected-dev. Official Protected is unavailable."#;

fn firmware(root: &Path, dir: &Path, command: &str, dev: bool) -> Fallible<Value> {
    let mut builder =
        build::Builder::new(root, dir, command == "test", dev, command == "generate")?;
    let inputs = inputs::capture(&builder.root, &builder.dir, builder.sim)?;
    builder.generate()?;
    if command == "generate" {
        output::publish(&builder.out, &builder.destination)?;
        return Ok(
            json!({"output":build::text(&builder.destination),"compiled":false,"verified_protected":false}),
        );
    }
    let mut report = builder.compile()?;
    let result = if command == "test" {
        Some(builder.simulate()?)
    } else {
        None
    };
    evidence::complete(&builder, inputs, &mut report, result.as_deref())?;
    if let Some(log) = result {
        report["simulation"] = log.into();
    }
    output::publish(&builder.out, &builder.destination)?;
    Ok(report)
}

fn execute(argv: &[String], structured: bool) -> Fallible<Value> {
    use args::Args;
    let command = argv.first().map(String::as_str).unwrap_or("help");
    let list = argv.get(1..).unwrap_or_default();
    let args = match command {
        "help" | "--help" | "-h" => return Ok(json!({"usage":USAGE})),
        "version" | "--version" | "-V" => {
            return Ok(json!({"version":env!("CARGO_PKG_VERSION"),"schema":1}))
        }
        "import-ioc" => return ioc::import(&sdk()?, list),
        "flash" | "monitor" | "debug" | "identify" | "observe" | "cycles" | "inspect" => {
            return bench::run(&sdk()?, command, list, structured)
        }
        "driver" => return packages::run(list),
        "port" => return port::run(&sdk()?, list),
        "realtime" => return realtime::run(&sdk()?, list),
        "doctor" => Args::parse(list, &["--strict"], &[], 0, 0)?,
        "new" => Args::parse(list, &[], &[], 1, 2)?,
        "catalog" => Args::parse(list, &[], &[], 0, 0)?,
        "generate" | "build" | "test" => Args::parse(list, &["--protected-dev"], &[], 0, 1)?,
        "analyze" | "report" | "impact" | "verify" => {
            Args::parse(list, &["--protected-dev", "--simulation"], &[], 0, 1)?
        }
        "migrate" | "scaffold" => Args::parse(list, &["--apply"], &[], 0, 1)?,
        "editor" | "draft" | "save" | "validate" | "configure" | "clean" => {
            Args::parse(list, &[], &[], 0, 1)?
        }
        _ => return Err(format!("SS002 unknown command {command}").into()),
    };
    let dir = args.dir();
    let dev = args.has("--protected-dev");
    match command {
        "new" => project::create(
            &sdk()?,
            dir,
            args.words.get(1).copied().unwrap_or("minimal"),
        ),
        "clean" => project::clean(dir),
        "catalog" => editor::catalog(&sdk()?),
        "editor" | "draft" | "save" => editor::edit(dir, command),
        "scaffold" => project::scaffold(dir, args.has("--apply")),
        "migrate" => editor::migrate(dir, args.has("--apply")),
        "doctor" => doctor(&sdk()?, args.has("--strict")),
        "analyze" | "report" | "impact" | "verify" => {
            evidence::query(&sdk()?, dir, command, args.has("--simulation"), dev)
        }
        "validate" | "configure" => Ok(serde_json::to_value(Project::read(dir)?)?),
        "generate" | "build" | "test" => firmware(&sdk()?, dir, command, dev),
        _ => unreachable!(),
    }
}

fn human(command: &str, data: &Value) {
    if let Some(usage) = data["usage"].as_str() {
        println!("{usage}")
    } else if matches!(command, "build" | "test") {
        println!(
            "{}   {}   {}",
            data["status"].as_str().unwrap_or_default(),
            data["image"].as_str().unwrap_or_default(),
            data["elf"].as_str().unwrap_or_default()
        );
        println!(
            "Flash {} B   RAM {} B   Impact {}",
            data["flash_programmed"],
            data["ram_reserved"],
            data["impact"].as_str().unwrap_or_default()
        );
        if let Some(n) = data["lean_theorems"].as_u64() {
            println!("Lean checked {n} theorems")
        }
        if let Some(log) = data["simulation"].as_str() {
            println!("{}", log.trim())
        }
        println!("{}", data["report"].as_str().unwrap_or_default());
    } else if command == "validate" {
        println!(
            "OK  {}  {}  {}  {} apps",
            data["system"]["name"].as_str().unwrap(),
            data["hardware"]["mcu"].as_str().unwrap(),
            data["system"]["mode"].as_str().unwrap(),
            data["system"]["apps"].as_array().unwrap().len()
        );
    } else {
        println!("{}", serde_json::to_string_pretty(data).unwrap());
    }
}
fn main() -> ExitCode {
    let mut args: Vec<String> = env::args().skip(1).collect();
    let structured = args.iter().any(|a| a == "--json");
    args.retain(|a| a != "--json");
    match execute(&args, structured) {
        Ok(value) => {
            if structured {
                println!("{}", json!({"ok":true,"data":value}));
            } else {
                human(args.first().map(String::as_str).unwrap_or_default(), &value);
            }
            ExitCode::SUCCESS
        }
        Err(e) => {
            let detail = e.to_string();
            let code = detail
                .split_whitespace()
                .next()
                .filter(|s| s.starts_with("SS"))
                .unwrap_or("SS900");
            if structured {
                let d = e.downcast_ref::<ss_config::Diagnostic>();
                println!(
                    "{}",
                    json!({"ok":false,"code":code,"message":detail,"diagnostic":d})
                );
            } else {
                eprintln!("{detail}");
            }
            ExitCode::from(if e.is::<ss_config::Diagnostic>() {
                2
            } else if code.starts_with("SS4") {
                4
            } else {
                1
            })
        }
    }
}
