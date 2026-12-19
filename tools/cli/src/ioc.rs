use crate::{
    args::Args,
    editor::{self, Text},
    output, Fallible, Project,
};
use serde_json::{json, Value};
use std::{fs, io::Write, path::Path};
pub(super) fn import(root: &Path, list: &[String]) -> Fallible<Value> {
    let args = Args::parse(list, &["--apply"], &["--mcu", "--enable", "--out"], 1, 2)?;
    let apply = args.has("--apply");
    let src = Path::new(args.words[0]);
    if !src
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|s| s.eq_ignore_ascii_case("ioc"))
        || fs::metadata(src)?.len() > 4 * 1024 * 1024
    {
        return Err("SS610 expected a .ioc file of at most 4 MiB".into());
    }
    if apply && (args.has("--out") || args.words.len() != 2) {
        return Err("SS003 --apply requires a project and no --out".into());
    }
    let raw = fs::read_to_string(src)?;
    let enable = args
        .value("--enable")
        .map(|s| s.split(',').collect::<Vec<_>>())
        .unwrap_or_default();
    let mut report = ss_config::ioc::parse(&raw, args.value("--mcu"), &enable)?;
    let dir = if let Some(path) = args.words.get(1) {
        Some(Path::new(path).canonicalize()?)
    } else {
        None
    };
    let _lock = if apply {
        Some(output::lock(dir.as_ref().unwrap())?)
    } else {
        None
    };
    let original = Text::read(
        dir.as_deref()
            .unwrap_or(&root.join("examples/minimal").canonicalize()?),
    )?;
    if dir.is_some() {
        let old = original.project()?;
        if old.hardware.mcu != report.hardware.mcu {
            report
                .conflicts
                .push("current project has a different MCU".into());
        } else {
            report.hardware.board = old.hardware.board;
            report.hardware.ram_bytes = old.hardware.ram_bytes;
            report.hardware.ram_bank = old.hardware.ram_bank;
            report.hardware.icache = old.hardware.icache;
            report.hardware.dcache = old.hardware.dcache;
            report.hardware.sdram = old.hardware.sdram;
            report.hardware.flash_bytes = old.hardware.flash_bytes;
            for (k, v) in old.hardware.external {
                if !k.starts_with("ioc.") {
                    report.hardware.external.entry(k).or_insert(v);
                }
            }
            if !old.hardware.devices.is_empty() || !old.hardware.pins.is_empty() {
                report.warnings.push("Import replaces the pin and device tables. Review the complete proposed hardware.toml.".into());
            }
        }
    }
    let hw = toml::to_string_pretty(&report.hardware)?;
    let valid = Project::parse(&hw, &original.system);
    if let Err(e) = &valid {
        report.conflicts.push(e.to_string());
    }
    let mut result = json!(report);
    result["hardware_toml"] = hw.clone().into();
    result["can_apply"] = report.conflicts.is_empty().into();
    result["applied"] = false.into();
    result["source_sha256"] = ss_verify::hash(raw.as_bytes()).into();
    if apply || args.has("--out") {
        if !report.conflicts.is_empty() {
            return Err(format!("SS614 {}", report.conflicts.join(", ")).into());
        }
        if let Some(file) = args.value("--out") {
            if !file.to_ascii_lowercase().ends_with(".toml") {
                return Err("SS615 --out must name a new TOML file".into());
            }
            fs::OpenOptions::new()
                .create_new(true)
                .write(true)
                .open(file)?
                .write_all(hw.as_bytes())?;
            result["written"] = file.into();
        }
        if apply {
            let draft = Text {
                hardware: hw,
                system: original.system.clone(),
            };
            result["saved"] = editor::publish(dir.as_ref().unwrap(), &original, &draft)?;
            result["applied"] = true.into();
        }
    }
    Ok(result)
}
