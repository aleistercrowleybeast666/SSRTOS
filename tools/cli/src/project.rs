use super::{Fallible, Project};
use serde_json::{json, Value};
use std::{fs, io::Write, path::Path};

/// The smallest stock O0 Protected image exceeds 32 KiB on the G431 and G071.
/// Keep this scoped to starter selection. The linker checks custom images.
pub(super) fn starter_limit(part: &ss_config::chip::Chip<'_>, template: &str) -> Option<&'static str> {
    if (part.g4_category() == 2 || part.driver == "g071") && part.flash_bytes == 32 * 1024 && matches!(template, "protected_small" | "protected_app") {
        return Some("SS015 protected_small overflows 32 KiB Flash with Protected O0. Use a 64 KiB or larger device for this template");
    }
    if part.reset_protected() && part.protected && template == "protected_app" && protected_template(part) == "protected_small" {
        return Some("SS015 use protected_small on this part for the compact MPU partition and Protected O0 image");
    }
    None
}

pub(super) fn protected_template(part: &ss_config::chip::Chip<'_>) -> &'static str {
    if part.g4_category() == 2 || (part.reset_protected()
        && (part.flash_bytes < 128 * 1024 || part.ram_bytes < 48 * 1024)) {
        "protected_small"
    } else {
        "protected_app"
    }
}

/// Normalize command-line part names only. Never rewrite an existing project.
pub(crate) fn requested_part(name: &str) -> &str {
    if !name.to_ascii_uppercase().starts_with("STM32") {
        return name;
    }
    let mut matches = ss_config::chip::PROFILES.iter().filter(|c| {
        c.mcu.eq_ignore_ascii_case(name) || name.strip_suffix(['x','X']).is_some_and(|prefix| {
            c.mcu.len() == name.len() && c.mcu[..prefix.len()].eq_ignore_ascii_case(prefix)
        })
    });
    match (matches.next(), matches.next()) {
        (Some(c), None) => c.mcu,
        _ => name,
    }
}

pub(crate) fn native_inputs(args: &crate::args::Args<'_>) -> Fallible<()> {
    if args.has("--pack") || args.has("--header") {
        return Err("SS003 --pack and --header refine CubeMX targets only. Use ss vendor after creating a native project".into());
    }
    Ok(())
}

/// This path carries pin annotations only. Never accept an explicit request
/// to activate a peripheral or apply a custom clock and then discard it.
pub(crate) fn cubemx_ioc_options(args: &crate::args::Args<'_>) -> Fallible<()> {
    if ["--enable", "--endpoints", "--owner"].iter().any(|k| args.has(k)) {
        return Err("SS622 CubeMX reset-clock targets have no compiled native peripheral drivers. Create the Standard project first and attach local HAL/LL drivers via ss vendor".into());
    }
    if ["--ldo", "--hse-hz", "--lse-hz", "--hse-mode", "--lse-mode", "--pll-source", "--vdd-min-mv", "--usb-power"]
        .iter().any(|k| args.has(k))
    {
        return Err("SS614 CubeMX targets use the reset clock only. Remove explicit clock and power overrides".into());
    }
    Ok(())
}

pub(crate) fn cubemx_ioc_pins(ioc: &Value, raw: &str) -> Fallible<std::collections::BTreeMap<String, String>> {
    // The Python host reads the same file independently from the CLI.
    if ioc["sha256"] != ss_verify::hash(raw.as_bytes()) {
        return Err("SS611 IOC changed during target inspection. Review the file again".into());
    }
    Ok(serde_json::from_value(ioc["pins"].clone())?)
}

pub(crate) fn cubemx_hardware(
    info: &Value,
    board: &str,
    pins: std::collections::BTreeMap<String, String>,
) -> Fallible<ss_config::Hardware> {
    if info["supported_mcu"] != true {
        let reason = info["reason"]
            .as_str()
            .unwrap_or("unsupported STM32 target");
        return Err(format!("SS015 {reason}").into());
    }
    if let Some(reason) = info["reason"].as_str() {
        return Err(reason.to_string().into());
    }
    let target: ss_config::chip::TargetProfile = serde_json::from_value(info["target"].clone())?;
    let mcu = info["part"]
        .as_str()
        .ok_or("SS620 missing part in CubeMX target")?;
    let package = info["package"]
        .as_str()
        .ok_or("SS620 missing package in CubeMX target")?;
    Ok(ss_config::Hardware {
        version: 1,
        mcu: mcu.to_owned(),
        package: package.to_owned(),
        board: board.to_owned(),
        cpu_hz: target.reset_clock_hz,
        flash_bytes: target.flash_max_bytes.min(128 * 1024),
        ram_bytes: target.ram_window(mcu)?,
        target: Some(target),
        platform: None,
        clock: None,
        sleep_clocks: None,
        flash_offset_bytes: None,
        ram_bank: ss_config::RamBank::Main,
        icache: false,
        dcache: false,
        sdram: None,
        remap: vec![],
        pins,
        devices: vec![],
        bindings: Default::default(),
        vendor: None,
        external: Default::default(),
    })
}

/// A lower reset frequency needs a coarser starter tick. This is an initial
/// configuration, never applied to an existing user project or a native port.
pub(super) fn reset_starter_tick(hz: u32) -> u32 {
    match hz {
        0..=2_097_000 => 50,
        2_097_001..=4_000_000 => 100,
        4_000_001..=8_000_000 => 250,
        _ => 1000,
    }
}

pub(crate) fn cubemx_starter(
    template: &str,
    project: &mut Project,
    mut hw: ss_config::Hardware,
) -> Fallible<()> {
    if project.system.mode == ss_config::Mode::Protected {
        let part = hw.chip()?;
        if !part.protected || part.compare_bank().is_none() {
            return Err("SS407 no matching reviewed reset-clock Protected port for this part, database and CMSIS identity".into());
        }
        if let Some(why) = starter_limit(&part, template) {
            return Err(why.into());
        }
        if matches!(template, "protected_app" | "protected_small") {
            project.system.kernel.tick_hz = reset_starter_tick(hw.cpu_hz);
            // The 22 KiB G411 has no spare 4 KiB aligned block after the
            // 20 KiB kernel reservation. Size a new starter only. Never
            // rewrite a user project or attribute CCM SRAM to this bank.
            if template == "protected_small" && part.compact_protected_ram()
                && part.ram_bytes == 22 * 1024
            {
                let [app] = project.system.apps.as_mut_slice() else {
                    return Err("SS015 protected_small requires one application".into());
                };
                let [thread] = app.threads.as_mut_slice() else {
                    return Err("SS015 protected_small requires one thread".into());
                };
                app.ram_bytes = 2048;
                thread.stack_bytes = 1536;
            }
        }
        hw.board = hw.board.replace("Standard", "Protected");
    }
    if !pin_free(template, project) {
        return Err(format!(
            "SS015 {template} requires compiled native board peripherals. Select a pin-free template for this target"
        ).into());
    }
    project.hardware = hw;
    project.validate()?;
    Ok(())
}

pub(crate) fn cubemx_candidate(
    root: &Path,
    hw: &ss_config::Hardware,
    template: &str,
    args: &crate::args::Args<'_>,
) -> Value {
    let check = || -> Fallible<Value> {
        cubemx_ioc_options(args)?;
        let mut p = Project::read(&root.join("examples").join(template))?;
        cubemx_starter(template, &mut p, hw.clone())?;
        Ok(json!({
            "status": "PASS",
            "template": template,
            "mode": p.system.mode,
            "tick_hz":p.system.kernel.tick_hz,
            "scope": if p.system.mode == ss_config::Mode::Protected {
                "reviewed reset-clock CPU, MPU and exclusive budget timer only. No board device drivers or HAL/LL"
            } else { "CubeMX Standard starter configuration only. Attach local HAL/LL via ss vendor for peripherals" },
            "grants": p.system.apps.iter().map(|a| (&a.name, &a.permissions)).collect::<std::collections::BTreeMap<_, _>>()
        }))
    };
    check().unwrap_or_else(|e| json!({"status":"FAIL","template":template,"reason":e.to_string()}))
}

// Only fresh templates with a defined board conversion are portable.
// Device examples keep their own layouts unless explicitly handled here.
pub(super) fn starter_mcus(template: &str, project: &Project) -> Vec<&'static str> {
    if !pin_free(template, project) && !matches!(template,"usb_cdc"|"serial_nor") {
        return vec![];
    }
    ss_config::chip::PROFILES
        .iter()
        .filter(|part| starter_board(template, project, part).is_some())
        .map(|part| part.mcu)
        .collect()
}

fn pin_free(template: &str, project: &Project) -> bool {
    let hw = &project.hardware;
    if !hw.pins.is_empty()
        || !hw.devices.is_empty()
        || !hw.bindings.is_empty()
        || hw.clock.is_some()
        || hw.vendor.is_some()
        || !hw.external.is_empty()
        || hw.icache
        || hw.dcache
        || hw.sdram.is_some()
        || hw.ram_bank != ss_config::RamBank::Main
    {
        return false;
    }
    matches!(
        template,
        "minimal"
            | "protected_app"
            | "protected_small"
            | "components"
            | "rust_app"
            | "mixed"
            | "bus"
            | "services"
            | "control_loop"
            | "protected_records"
            | "multiboard_demo"
            | "dual_storage"
    )
}

pub(super) fn starter_board(
    template: &str,
    project: &Project,
    part: &ss_config::chip::Chip<'_>,
) -> Option<ss_config::Hardware> {
    use ss_config::clock::{Request, Source};
    ss_config::platform::selection(part)?;
    if starter_limit(part, template).is_some() {
        return None;
    }
    let mut hw = part.reference("SWD-HSI");
    hw.flash_bytes = hw.flash_bytes.min(128 * 1024);
    if template == "serial_nor" {
        // A starter suggests a complete route. The PCB must match before use.
        if !matches!(part.driver,"g474"|"h743") || part.excludes("QUADSPI"){
            return None;
        }
        let [source] = project.hardware.devices.as_slice() else { return None; };
        if source.name!="QUADSPI" || source.settings.get("nor_blocks")!=Some(&1)
            || source.settings.contains_key("write_blocks") { return None; }
        let spec=ss_config::hardware::database(part.mcu).remove("QUADSPI")?;
        let mut device=source.clone();
        device.irq=Some(spec.irq);
        let pads=match part.driver{
            "g474"=>["PB11","PB10","PB1","PB0","PA7","PA6"],
            _ if spec.pins.contains_key("PG6")=>["PG6","PF10","PF8","PF9","PF7","PF6"],
            _=>["PB6","PB2","PD11","PD12","PE2","PD13"],
        };
        device.pins.clear();
        for pad in pads{
            hw.pins.insert(pad.into(),spec.pins.get(pad)?.clone());
            device.pins.push(pad.into());
        }
        hw.devices.push(device);
        hw.board="QUADSPI-Bank1-example".into();
    } else if template == "usb_cdc" {
        // OTG targets require explicit clock and board power data from the IOC.
        if !matches!(part.driver, "g474" | "c071") || !project.usb_enabled() {
            return None;
        }
        hw.board = "USB-FS-HSI48".into();
        hw.pins = project.hardware.pins.clone();
        hw.devices = project.hardware.devices.clone();
        if part.driver == "c071" {
            let solved = Request {
                cpu_hz: 48_000_000,
                source: Source::Hsi,
                hse_hz: None,
                bypass: false,
                options: Default::default(),
                ahb_hz: None,
                apb1_hz: None,
                apb2_hz: None,
                peripheral_hz: [("USB".into(), 48_000_000)].into(),
            }
            .solve(part)
            .ok()?;
            hw.clock = Some(solved.clock);
            hw.cpu_hz = solved.cpu_hz;
        }
    } else if !pin_free(template, project) {
        return None;
    }
    let candidate = Project {
        system: project.system.clone(),
        hardware: hw,
    };
    candidate.validate().ok()?;
    Some(candidate.hardware)
}

mod entry;
mod fat;
mod start;
pub(crate) use entry::ensure as ensure_entry;
pub(crate) use start::{attach as activate, candidate};
pub(super) use start::run;

pub fn create(root: &Path, dest: &Path, template: &str, mcu: Option<&str>) -> Fallible<Value> {
    let mut list = vec![
        dest.to_str().ok_or("SS014 non Unicode path")?.to_string(),
        template.into(),
    ];
    if let Some(value) = mcu {
        list.extend(["--mcu".to_string(), value.to_string()])
    }
    start::run(root, &list)
}

pub fn clean(dir: &Path) -> Fallible<Value> {
    let root = dir.canonicalize()?;
    if !root.join("system.toml").is_file() || !root.join("hardware.toml").is_file() {
        return Err("SS013 not an SSRTOS project".into());
    }
    let _lock = super::output::lock(&root)?;
    let mut cleared = Vec::new();
    for profile in super::output::PROFILES {
        for suffix in ["", ".pending", ".previous"] {
            let name = format!("{profile}{suffix}");
            let path = root.join(".ss").join(&name);
            if super::output::managed(&path)? {
                fs::remove_dir_all(path)?;
                cleared.push(name);
            }
        }
    }
    Ok(json!({"cleared":cleared}))
}

/// Only regroup reviewed sources when creating a new project. Never move an
/// existing project, an installed package, an IOC tree or vendor sources.
pub(super) fn supports_app_folders(template: &str) -> bool {
    matches!(
        template,
        "minimal" | "components" | "mixed" | "rust_app" | "bus" | "driver"
            | "protected_app" | "protected_small" | "protected_records" | "protected_device"
    )
}

/// Create only new, unambiguous single-source applications. An existing
/// translation unit always belongs to the developer and is never replaced.
pub(super) fn scaffold(dir: &Path, apply: bool) -> Fallible<Value> {
    let dir = dir.canonicalize()?;
    let _guard = super::output::lock(&dir)?;
    let p = Project::read(&dir)?;
    let mut created = vec![];
    let mut manual = vec![];
    let mut preview = vec![];
    for app in &p.system.apps {
        if app.sources.iter().all(|name| dir.join(name).is_file()) {
            continue;
        }
        if app.sources.len() != 1
            || app.dynamic.is_some()
            || p.system.commands.iter().any(|c| c.app == app.name)
            || !app.drivers.is_empty()
            || !crate::source::allowed(&app.sources[0])
            || !ss_config::portable_source(&app.sources[0])
            || (app.sources[0].contains('/') && !app.sources[0].starts_with("apps/"))
        {
            manual.push(app.name.clone());
            continue;
        }
        let file = &app.sources[0];
        let rust = file.ends_with(".rs");
        let mut code = if rust {
            String::from("#![no_std]\ninclude!(env!(\"SS_APP_CONFIG\"));\n")
        } else {
            String::from("#include \"ss_kernel.h\"\n#include \"ss_config.h\"\n")
        };
        for thread in &app.threads {
            let name = &thread.entry;
            let job = thread.period_ticks != 0;
            if rust {
                let call = if job {
                    "ss::complete()"
                } else {
                    "ss::sleep(100)"
                };
                code+=&format!("\n#[no_mangle]\npub extern \"C\" fn {name}() {{\n    loop {{\n        core::hint::black_box(ss::now());\n        if {call}.is_err() {{ return; }}\n    }}\n}}\n");
            } else {
                let call = if job {
                    "ss_kernel_job_complete()"
                } else {
                    "ss_kernel_time_sleep(100u)"
                };
                code+=&format!("\nvoid {name}(void)\n{{\n    for (;;)\n    {{\n        (void)ss_kernel_time_now();\n        if ({call} != SS_OK)\n        {{\n            return;\n        }}\n    }}\n}}\n");
            }
        }
        if apply {
            let mut out = fs::OpenOptions::new()
                .create_new(true)
                .write(true)
                .open(crate::source::destination(&dir, file)?)?;
            out.write_all(code.as_bytes())?;
            out.sync_all()?;
            created.push(file);
        }
        preview.push(json!({"app":app.name,"file":file,"code":code}));
    }
    Ok(json!({"applied":apply,"created":created,"preview":preview,"manual":manual}))
}
