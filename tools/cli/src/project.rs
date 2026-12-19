use super::{Fallible, Project};
use serde_json::{json, Value};
use std::{fs, io::Write, path::Path};

pub fn create(root: &Path, dest: &Path, template: &str) -> Fallible<Value> {
    if !ss_config::identifier(template) || !ss_config::portable_component(template) {
        return Err("SS011 invalid template".into());
    }
    if dest.components().any(|c| {
        matches!(c,std::path::Component::Normal(s)
        if !s.to_str().is_some_and(ss_config::portable_component))
    }) {
        return Err("SS014 reserved or non-portable project folder name".into());
    }
    let source = root.join("examples").join(template);
    let mut project = Project::read(&source)?;
    if dest.exists() && dest.read_dir()?.next().is_some() {
        return Err("SS012 destination must be empty".into());
    }
    if let Some(name) = dest
        .file_name()
        .and_then(|n| n.to_str())
        .filter(|s| ss_config::identifier(s))
    {
        project.system.name = name.to_owned();
    }
    fs::create_dir_all(dest)?;
    let mut system = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(dest.join("system.toml"))?;
    let mut original =
        fs::read_to_string(source.join("system.toml"))?.parse::<toml_edit::DocumentMut>()?;
    original["name"] = toml_edit::value(&project.system.name);
    system.write_all(original.to_string().as_bytes())?;
    system.sync_all()?;
    drop(system);
    // Copy only ordinary project inputs. Never copy the source build directory.
    for file in fs::read_dir(&source)? {
        let item = file?;
        if !item.file_type()?.is_file() || item.file_name() == "system.toml" {
            continue;
        }
        let path = item.path();
        if matches!(
            path.extension().and_then(|s| s.to_str()),
            Some("toml" | "c" | "h" | "rs" | "md")
        ) {
            fs::copy(&path, dest.join(item.file_name()))?;
        }
    }
    Project::read(dest)?;
    Ok(json!({"project":super::build::text(&dest.canonicalize()?),"template":template}))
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
