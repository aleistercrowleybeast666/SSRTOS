use super::{Fallible, Project};
use serde_json::{json, Value};
use std::{fs, io::Write, path::Path};

// These starter projects use internal clocks and do not claim any pads.
// Port workspaces and examples that depend on a device keep their own layouts.
pub(super) fn starter_mcus(template: &str, project: &Project) -> Vec<&'static str> {
    if !pin_free(template, project) {
        return vec![];
    }
    ss_config::chip::PROFILES
        .iter()
        .filter(|part| eligible(template, project, part))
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

fn starter_board(part: &ss_config::chip::Chip) -> ss_config::Hardware {
    let mut hw = part.reference("SWD-HSI");
    hw.flash_bytes = hw.flash_bytes.min(128 * 1024);
    hw
}

fn eligible(template: &str, project: &Project, part: &ss_config::chip::Chip) -> bool {
    if ss_config::platform::selection(part).is_none() || !pin_free(template, project) {
        return false;
    }
    // Keep the small F1 SRAM profile for the minimal starter. The other
    // templates depend on the M4/M7 runtime or reserve larger partitions.
    if template != "minimal" && !matches!(part.driver, "f407" | "g474" | "h743") {
        return false;
    }
    Project {
        system: project.system.clone(),
        hardware: starter_board(part),
    }
    .validate()
    .is_ok()
}

mod fat;
mod start;
pub(crate) use start::candidate;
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
            || app.sources[0].contains('/')
            || app.sources[0].starts_with('.')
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
                .open(dir.join(file))?;
            out.write_all(code.as_bytes())?;
            out.sync_all()?;
            created.push(file);
        }
        preview.push(json!({"app":app.name,"file":file,"code":code}));
    }
    Ok(json!({"applied":apply,"created":created,"preview":preview,"manual":manual}))
}
