//! Offline reference-port wizard. Unknown parts can be inventoried and
//! scaffolded but cannot become buildable by passing an inspection.
use crate::{
    args::Args,
    build::{text, write_json},
    editor::Text,
    evidence, firmware, output, project, Fallible, Project,
};
use serde_json::{json, Value};
use ss_config::{chip, hardware, Hardware};
use std::{fs, path::Path, process::Command};

const CONTRACT: &str = include_str!("../../port/interfaces.rs.in");
fn read_svd(root: &Path, path: &str) -> Fallible<Value> {
    let source = Path::new(path).canonicalize()?;
    let result = Command::new("python")
        .args(["-I", "-X", "utf8"])
        .arg(root.join("tools/port/svd.py"))
        .arg(&source)
        .output()?;
    if !result.status.success() {
        return Err(format!(
            "SS631 SVD rejected: {}",
            String::from_utf8_lossy(&result.stderr)
        )
        .into());
    }
    let mut v: Value = serde_json::from_slice(&result.stdout)?;
    v["sha256"] = crate::inputs::sha(&source)?.into();
    Ok(v)
}
fn inspect(root: &Path, dir: &Path, svd: Option<&str>) -> Fallible<Value> {
    let raw = Text::read(dir)?;
    let hw: Hardware = toml::from_str(&raw.hardware)?;
    let level = hw
        .external
        .get("port.level")
        .map(String::as_str)
        .unwrap_or("pcb");
    let chip = chip::profile(&hw.mcu);
    let db = hardware::database(&hw.mcu);
    let parsed = raw.project();
    let mut missing = Vec::<String>::new();
    let mut candidates = vec!["core", "kernel", "comm", "app", "sdk/c", "sdk/rust"];
    if let Some(c) = chip {
        if c.driver.starts_with("esp32") {
            candidates.extend([
                "arch/common",
                if c.driver == "esp32s3" {
                    "arch/xtensa"
                } else {
                    "arch/riscv"
                },
                "platform/esp32",
            ]);
            missing.push("no wireless, board or production boot validation".into());
        } else if c.driver == "rvvirt" {
            candidates.extend(["arch/riscv", "platform/virt", "multicore"]);
            missing.push(
                "QEMU-only shared memory and CLINT, no physical board or wireless component".into(),
            );
        } else if c.cpu_reference() {
            candidates.push("arch/arm");
            missing.push(
                "CPU reference only. No board peripheral bindings or live programming.".into(),
            );
        } else {
            candidates.push("arch/arm");
            candidates.push("platform/stm32");
        }
        if !c.mpu {
            missing.push("MPU isolation unavailable".into())
        }
        if !c.protected_dev {
            missing.push("Protected development profile unavailable".into())
        }
        if c.simulation.is_none() {
            missing.push("no applicable CPU simulator".into())
        }
    } else {
        missing.extend(
            [
                "exact part and memory map",
                "clock and reset tree",
                "IRQ / DMA / pin database",
                "startup and target profile",
                "peripheral drivers",
            ]
            .map(String::from),
        );
        if level == "arch" {
            missing.extend(
                [
                    "exception and context ABI",
                    "memory barriers, atomic operations and protection",
                    "cross-core notification",
                ]
                .map(String::from),
            )
        }
    }
    for dev in &hw.devices {
        if !db.contains_key(&dev.name) && !dev.name.starts_with("GPIO") {
            missing.push(format!("no database entry for {}", dev.name))
        }
    }
    let sdram = hw.sdram_plan().ok().flatten();
    if hw.sdram.is_some() {
        missing.push("SDRAM requires a reviewed PCB pinout, FMC controller adapter, memory attributes and physical refresh test".into());
    }
    let mut differences = vec![];
    let description = svd.map(|s| read_svd(root, s)).transpose()?;
    if let Some(data) = &description {
        for device in &hw.devices {
            let reference = &data["peripherals"][&device.name];
            if reference.is_null() {
                differences.push(format!("{} missing from SVD (check aliases)", device.name));
            } else if let Some(irq) = device.irq {
                if !reference["interrupts"]
                    .as_object()
                    .is_some_and(|v| v.values().any(|v| v.as_u64() == Some(irq.into())))
                {
                    differences.push(format!("{} IRQ {irq} does not match SVD", device.name))
                }
            }
        }
    }
    Ok(
        json!({"part":hw.mcu,"level":level,"board":hw.board,"profile":chip,"database":db,"memory":chip.map(|c|c.banks()),
        "sdram":sdram,"candidates":candidates,"missing":missing,"hardware_verified":false,"verified_protected":false,
        "configuration_valid":parsed.is_ok(),"diagnostic":parsed.err(),"svd":description,"differences":differences,
        "requires_bench":["exact order code, package, flash and errata","power, SWD and reset clock","alternate functions and safe output state",
        "interrupt nesting and context register integrity","DMA domain and cache maintenance","fault recovery and deadline measurements"]}),
    )
}
fn generate(dir: &Path, report: &Value) -> Fallible<Value> {
    let _guard = output::lock(dir)?;
    let (pending, dest) = output::prepare(dir, "port")?;
    let mut md =
        String::from("# SSRTOS 移植核对单\n\n仅用于工程检查。实板及正式 Protected 未验证。\n");
    for (title, key) in [
        ("可复用模块", "candidates"),
        ("适配缺口", "missing"),
        ("SVD 复核", "differences"),
        ("硬件验证", "requires_bench"),
    ] {
        md += &format!("\n## {title}\n\n");
        for item in report[key].as_array().unwrap() {
            md += &format!(
                "- [ ] {}\n",
                item.as_str().unwrap().replace(['\n', '\r'], " ")
            );
        }
    }
    if !report["sdram"].is_null() {
        let ext = &report["sdram"];
        md += &format!("\n## SDRAM 规划\n\n{} B，SDCLK 下取整 {} Hz，刷新计数 {}。时序及掩码见 sdram.json。未校验板级引脚，未启动，计入链接 0 B。\n",
            ext["bytes"],ext["sdclk_floor_hz"],ext["sdrtr_count"]);
        write_json(&pending.join("sdram.json"), ext)?;
    }
    fs::write(pending.join("checklist.md"), md)?;
    fs::write(pending.join("required.rs"), CONTRACT)?;
    write_json(&pending.join("inspection.json"), report)?;
    output::publish(&pending, &dest)?;
    Ok(json!({"output":text(&dest),"inspection":report,"implements_drivers":false}))
}
fn new(root: &Path, args: Args<'_>) -> Fallible<Value> {
    let part = args.value("--mcu").unwrap_or("STM32F407VGT6");
    let level = args.value("--level").unwrap_or("pcb");
    if !ss_config::identifier(part) || !matches!(level, "pcb" | "part" | "family" | "arch") {
        return Err("SS630 invalid MCU or port level".into());
    }
    let mut hw = if let Some(chip) = chip::profile(part) {
        chip.reference(if chip.cpu_reference() {
            "CPU-Reference"
        } else if chip.bare() {
            "Experimental"
        } else {
            "Reference-HSI"
        })
    } else {
        Hardware {
            version: 1,
            mcu: part.into(),
            package: "UNSPECIFIED".into(),
            board: "Port-draft".into(),
            cpu_hz: 0,
            flash_bytes: 0,
            ram_bytes: 0,
            ram_bank: Default::default(),
            icache: false,
            dcache: false,
            sdram: None,
            pins: Default::default(),
            devices: vec![],
            external: Default::default(),
        }
    };
    hw.external.insert("port.level".into(), level.into());
    let dir = args.dir();
    project::create(
        root,
        dir,
        if part == "ESP32C3" {
            "esp32c3"
        } else if part == "ESP32S3" {
            "esp32s3"
        } else if part == "QEMU_RV32_VIRT" {
            "amp"
        } else {
            "minimal"
        },
    )?;
    let dir = dir.canonicalize()?;
    fs::write(dir.join("hardware.toml"), toml::to_string_pretty(&hw)?)?;
    let inspection = inspect(root, &dir, None)?;
    generate(&dir, &inspection)
}
pub(super) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let (action, list) = list.split_first().ok_or("SS003 missing port operation")?;
    let action = action.as_str();
    let args = match action {
        "new" => return new(root, Args::parse(list, &[], &["--mcu", "--level"], 1, 1)?),
        "inspect" | "generate" | "check" | "report" => Args::parse(list, &[], &["--svd"], 0, 1)?,
        "test" => Args::parse(list, &["--protected-dev"], &["--svd"], 0, 1)?,
        _ => return Err("SS003 unknown port operation".into()),
    };
    let dir = args.dir().canonicalize()?;
    let mut report = inspect(root, &dir, args.value("--svd"))?;
    match action {
        "generate" => return generate(&dir, &report),
        "check" | "test" => {
            Project::read(&dir)?;
            if report["differences"]
                .as_array()
                .is_some_and(|v| !v.is_empty())
            {
                return Err(format!("SS632 SVD review required: {}", report["differences"]).into());
            }
            if action == "test" {
                report["simulation"] = firmware(root, &dir, "test", args.has("--protected-dev"))?;
            }
        }
        "report" => {
            for (key, simulation) in [("firmware", false), ("simulation", true)] {
                report[key] = match evidence::query(root, &dir, "report", simulation, false) {
                    Ok(data) => data,
                    Err(e) => json!({"available":false,"reason":e.to_string()}),
                };
            }
        }
        _ => (),
    }
    Ok(report)
}
