use super::{Fallible, Project};
use serde_json::{json, Value};
use std::{fs, io::Write, path::Path};

pub fn create(root: &Path, dest: &Path, template: &str) -> Fallible<Value> {
    if !ss_config::identifier(template) {
        return Err("SS011 invalid template".into());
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
    system.write_all(toml::to_string_pretty(&project.system)?.as_bytes())?;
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
    Ok(json!({"project":dest,"template":template}))
}

pub fn clean(dir: &Path) -> Fallible<Value> {
    let root = dir.canonicalize()?;
    if !root.join("system.toml").is_file() || !root.join("hardware.toml").is_file() {
        return Err("SS013 not an SSRTOS project".into());
    }
    let mut cleared = Vec::new();
    for name in ["build", "simulation", "protected-dev"] {
        let p = root.join(".ss").join(name);
        if !p.exists() {
            continue;
        }
        if p.canonicalize()? != p
            || fs::read_to_string(p.join(".generated")).as_deref().ok() != Some("SSRTOS/1\n")
        {
            return Err(format!("SS014 refusing unmanaged output {}", p.display()).into());
        }
        fs::remove_dir_all(&p)?;
        cleared.push(name);
    }
    Ok(json!({"cleared":cleared}))
}
