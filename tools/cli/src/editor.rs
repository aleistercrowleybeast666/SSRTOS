//! Shared editor protocol. Proposals never write files. Publishing a validated
//! revision is a separate operation, serialized with builds and cleans.
use crate::{build::text, output, Fallible, Project};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    fs,
    io::{Read, Write},
    path::{Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};
use toml_edit::{DocumentMut, Item};
const LIMIT: u64 = 4 * 1024 * 1024;
const FILES: [&str; 2] = ["hardware.toml", "system.toml"];

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Text {
    pub hardware: String,
    pub system: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Draft {
    revision: String,
    raw: Option<Text>,
    base: Option<Text>,
    model: Option<Project>,
}
impl Text {
    pub(super) fn read(dir: &Path) -> Fallible<Self> {
        let read = |name: &str| -> Fallible<String> {
            let path = dir.join(name);
            let meta = path
                .symlink_metadata()
                .map_err(|e| format!("SS100 {name}: {e}"))?;
            if !meta.is_file() || path.canonicalize()? != path || meta.len() > LIMIT {
                return Err(format!("SS021 redirected, oversized or invalid {name}").into());
            }
            Ok(fs::read_to_string(path)?)
        };
        Ok(Self {
            hardware: read(FILES[0])?,
            system: read(FILES[1])?,
        })
    }
    pub(super) fn project(&self) -> Result<Project, ss_config::Diagnostic> {
        Project::parse(&self.hardware, &self.system)
    }
    pub(super) fn revision(&self) -> String {
        ss_verify::hash(&serde_json::to_vec(self).expect("only string fields"))
    }
    fn response(&self, dir: &Path, revision: &str) -> Value {
        let mut value = json!({"path":text(dir),"raw":self,"revision":revision});
        match self.project() {
            Ok(project) => {
                if let Ok(c) = project.chip() {
                    value["classification"] = crate::stm32::modes::classification(&c);
                    if c.cubemx_standard() {
                        value["reset_adapter"] = json!({"mcu":c.mcu,"mpu":c.mpu,"protected":c.protected,
                            "timer":c.budget_timer(),"reset_source":c.reset_source(),"clock_hz":c.clock_hz,
                            "profile_sha256":project.hardware.target.as_ref().and_then(|t| t.profile_sha256.as_deref())});
                    }
                }
                // Use the same per-operation mapping and coverage relation as
                // SS339. A covered requirement does not narrow the authority
                // of a package linked into its host application.
                let mut requirements = Vec::new();
                for app in &project.system.apps {
                    for package in &app.drivers {
                        for usage in &package.requires {
                            let need = usage.permission();
                            let grants: Vec<_> = app.permissions.iter().enumerate()
                                .filter_map(|(i, p)| p.covers(&need).then_some(i))
                                .collect();
                            requirements.push(json!({
                                "app":app.name, "package":package.name, "interface":usage.interface,
                                "permission":need, "covering_grants":grants
                            }));
                        }
                    }
                }
                value["driver_requirements"] = json!(requirements);
                value["memory_limits"] = json!(crate::memory::limits(&project, false));
                value["partitions"] = json!(project.partitions().unwrap_or_default());
                value["timing"] = crate::analysis::timing(&project);
                value["rates"] = json!(project.rates().ok());
                value["timers"] = crate::clocks::timers(&project).unwrap_or(Value::Null);
                // Only publish resolved physical slots for a valid configuration.
                value["dma"] = json!(project.dma_plan().ok().map(|rows| rows.into_iter().map(|r| {
                    let request = |i:usize| (r[i] != 0).then(|| json!({"slot":r[i],"selector":r[i+1]}));
                    json!({"device":project.hardware.devices[usize::from(r[0])].name,
                        "owner":project.system.apps[usize::from(r[1])].name,"tx":request(2),"rx":request(4)})
                }).collect::<Vec<_>>()));
                value["internal_data"]=json!(project.flash_partition().ok().flatten());
                value["sdram"] = json!(project.hardware.sdram_plan().ok().flatten());
                value["model"] = json!(project);
            }
            Err(e) => value["diagnostic"] = json!(e),
        }
        value
    }
    fn values(&self) -> [&str; 2] {
        [&self.hardware, &self.system]
    }
}

// The same immutable controller description occurs in many packages. Only
// use indices when the editor requests them. Keep the public catalog intact.
fn add_devices(catalog: &mut Value, compact: bool) {
    let mut devices = serde_json::Map::new();
    let mut index = std::collections::HashMap::new();
    let mut descriptions = Vec::new();
    for part in ss_config::chip::PROFILES {
        let installed = ss_config::hardware::installed(part.mcu);
        let table = if compact {
            let mut ids = serde_json::Map::new();
            for (name, device) in installed {
                let id = *index.entry(json!(device)).or_insert_with_key(|entry| {
                    let next = descriptions.len();
                    descriptions.push(entry.clone());
                    next
                });
                ids.insert(name.clone(), Value::from(id));
            }
            Value::Object(ids)
        } else {
            json!(installed)
        };
        devices.insert(part.mcu.into(), table);
    }
    catalog["devices"] = Value::Object(devices);
    if compact {
        catalog["device_pool"] = Value::Array(descriptions);
    }
}

#[test]
fn compact_device_catalog_is_lossless_for_every_profile() {
    let mut plain = json!({});
    let mut packed = json!({});
    add_devices(&mut plain, false);
    add_devices(&mut packed, true);
    assert!(plain.get("device_pool").is_none());
    let pool = packed.as_object_mut().unwrap().remove("device_pool").unwrap();
    for devices in packed["devices"].as_object_mut().unwrap().values_mut() {
        for id in devices.as_object_mut().unwrap().values_mut() {
            *id = pool[id.as_u64().unwrap() as usize].clone();
        }
    }
    assert_eq!(packed, plain);
}

pub(super) fn catalog(root: &Path, compact: bool) -> Fallible<Value> {
    let mut templates = vec![];
    for entry in fs::read_dir(root.join("examples"))? {
        let entry = entry?;
        if !entry.file_type()?.is_dir() {
            continue;
        }
        let name = entry.file_name().to_string_lossy().to_string();
        if !ss_config::identifier(&name) {
            continue;
        }
        if let Ok(p) = Project::read(&entry.path()) {
            templates.push(json!({"id":name,"mode":p.system.mode,"mcu":p.hardware.mcu,
            "apps":p.system.apps.len(),"connections":p.system.connections.len(),
            "app_folders":super::project::supports_app_folders(&name),
            "starter_mcus":super::project::starter_mcus(&name, &p),
            "requires_board":super::gen::requires_board(&p)?}));
        }
    }
    templates.sort_by(|a, b| a["id"].as_str().cmp(&b["id"].as_str()));
    // Shared per IP family. Omit repeated copies in each package descriptor.
    let mut adapters = ss_config::platform::stm32()
        .family
        .keys()
        .map(|driver| {
            (
                driver.as_str(),
                json!({"clock":ss_config::clock::profile(driver),
                "selectors":ss_config::clock::selectors(driver),
                "dma":ss_config::flow::catalog(driver)}),
            )
        })
        .collect::<std::collections::BTreeMap<_, _>>();
    if let Some(profile) = adapters.get_mut("f103") {
        profile["afio"] = json!(ss_config::hardware::afio_groups());
    }
    let stock = crate::stm32::modes::summary()?;
    adapters.insert("g431", json!({"dma":ss_config::flow::catalog("g431")}));
    let mut catalog = json!({"stm32_modes":stock,"adapters":adapters,"sdk":text(root),"version":env!("CARGO_PKG_VERSION"),"platforms":[ss_config::platform::stm32()],"profiles":ss_config::chip::PROFILES.iter().map(|c| {let mut item=json!(c);item["clock_key"]=json!(c.clock_key());item["dma_key"]=json!(c.dma_key());item["i2c_filter"]=json!(c.i2c_filter_register());item["budget_timer"]=json!(c.budget_timer());item["protected_small_overflow"]=json!(super::project::starter_limit(c,"protected_small").is_some());item["sleep_controllers"]=json!(ss_config::clock::sleep_controllers(c));item["cores"]=json!(c.cores());item["experimental"]=json!(c.bare());item["cpu_reference"]=json!(c.cpu_reference());item["simulation_only"]=json!(c.driver=="rvvirt");item["proxy_excludes_devices"]=json!(c.proxy_excludes_devices());item}).collect::<Vec<_>>(),
        "memory":ss_config::chip::PROFILES.iter().map(|c| (c.mcu,c.banks())).collect::<std::collections::BTreeMap<_,_>>(),
        "templates":templates,
        "schema":ss_config::schemas()});
    add_devices(&mut catalog, compact);
    Ok(catalog)
}

fn inline(value: &Value) -> Option<toml_edit::Value> {
    Some(match value {
        Value::Null => return None,
        Value::Bool(v) => (*v).into(),
        Value::Number(v) => v.as_i64()?.into(),
        Value::String(v) => v.as_str().into(),
        Value::Object(obj) => {
            let mut table = toml_edit::InlineTable::new();
            for (name, v) in obj {
                if !v.is_null() {
                    table.insert(name, inline(v)?);
                }
            }
            table.into()
        }
        Value::Array(a) => {
            let mut array = toml_edit::Array::new();
            for v in a {
                array.push(inline(v)?);
            }
            array.into()
        }
    })
}

/// Preserve comments and spelling of unchanged keys, even when defaults
/// were omitted. A structural change can require reserializing one file.
fn patch(item: &mut Item, before: &Value, after: &Value) -> Option<()> {
    if before == after {
        return Some(());
    }
    if let (Some(map), Some(a), Some(b)) = (
        item.as_table_like_mut(),
        before.as_object(),
        after.as_object(),
    ) {
        for key in a.keys() {
            if !b.contains_key(key) || (b[key].is_null() && !a[key].is_null()) {
                map.remove(key);
            }
        }
        for (key, value) in b {
            if value.is_null() || a.get(key) == Some(value) {
                continue;
            }
            if let Some(sub) = map.get_mut(key) {
                patch(sub, a.get(key).unwrap_or(&Value::Null), value)?;
            } else {
                map.insert(key, Item::Value(inline(value)?));
            }
        }
        return Some(());
    }
    if let (Some(a), Some(b)) = (before.as_array(), after.as_array()) {
        if a.len() == b.len() {
            for (i, (old, new)) in a.iter().zip(b).enumerate() {
                if old != new {
                    patch(item.get_mut(i)?, old, new)?;
                }
            }
            return Some(());
        }
    }
    let mut value = inline(after)?;
    *value.decor_mut() = item.as_value()?.decor().clone();
    *item = Item::Value(value);
    Some(())
}
fn render<T: Serialize>(original: &str, before: &T, after: &T) -> Fallible<String> {
    let a = json!(before);
    let b = json!(after);
    if a == b {
        return Ok(original.to_owned());
    }
    if let Ok(mut doc) = original.parse::<DocumentMut>() {
        if patch(doc.as_item_mut(), &a, &b).is_some() {
            let changed = doc.to_string();
            if original.contains("\r\n") {
                return Ok(changed.replace("\r\n", "\n").replace('\n', "\r\n"));
            }
            return Ok(changed);
        }
    }
    Ok(toml::to_string_pretty(after)?)
}

pub(super) fn from_model(original: &Text, project: Project) -> Fallible<Text> {
    let before = original.project()?;
    let draft = Text {
        hardware: render(&original.hardware, &before.hardware, &project.hardware)?,
        system: render(&original.system, &before.system, &project.system)?,
    };
    // Reparse the exact text that will be written. Only allow an edit if
    // its normalized form matches canonical TOML, including default threads.
    let parsed = draft.project()?;
    let canonical = Project::parse(
        &toml::to_string_pretty(&project.hardware)?,
        &toml::to_string_pretty(&project.system)?,
    )?;
    if json!(parsed) != json!(canonical) {
        return Err("SS028 round-trip would change project semantics".into());
    }
    Ok(draft)
}

pub(super) fn synced(path: &Path, bytes: &[u8]) -> Fallible<()> {
    let mut f = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(path)?;
    f.write_all(bytes)?;
    f.sync_all()?;
    Ok(())
}
pub(super) fn backup_dir(dir: &Path) -> Fallible<PathBuf> {
    let parent = dir.join(".ss/backups");
    if !parent.exists() {
        fs::create_dir(&parent)?;
    }
    if parent.canonicalize()? != parent {
        return Err("SS021 redirected backup directory".into());
    }
    let backup = parent.join(format!(
        "{}-{}",
        SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos(),
        std::process::id()
    ));
    fs::create_dir(&backup)?;
    Ok(backup)
}
/// Caller holds the project lock. Both originals are backed up before
/// replacing either. Per-file renames are atomic, the pair is not.
pub(super) fn publish(dir: &Path, original: &Text, draft: &Text) -> Fallible<Value> {
    draft.project()?;
    let revision = original.revision();
    if Text::read(dir)?.revision() != revision {
        return Err("SS023 project changed on disk, reload first".into());
    }
    let changed: Vec<_> = FILES
        .iter()
        .enumerate()
        .filter(|(i, _)| original.values()[*i] != draft.values()[*i])
        .collect();
    let mut result = draft.response(dir, &draft.revision());
    result["saved"] = json!(changed.iter().map(|(_, name)| name).collect::<Vec<_>>());
    if changed.is_empty() {
        return Ok(result);
    }
    let backup = backup_dir(dir)?;
    result["backup"] = text(&backup).into();
    for (i, name) in FILES.iter().enumerate() {
        synced(&backup.join(name), original.values()[i].as_bytes())?;
    }
    for &(i, name) in &changed {
        synced(
            &backup.join(format!("{name}.new")),
            draft.values()[i].as_bytes(),
        )?;
    }
    if Text::read(dir)?.revision() != revision {
        return Err("SS023 external edit during save".into());
    }
    for (index, &(_, name)) in changed.iter().enumerate() {
        if let Err(e) = fs::rename(backup.join(format!("{name}.new")), dir.join(name)) {
            for &(i, previous) in changed[..index].iter().rev() {
                let temp = backup.join(format!("{previous}.restore"));
                synced(&temp, original.values()[i].as_bytes())?;
                fs::rename(temp, dir.join(previous))
                    .map_err(|_| format!("SS024 restore files from {}", text(&backup)))?;
            }
            return Err(format!("SS024 save aborted, backup in {}: {e}", text(&backup)).into());
        }
    }
    if Text::read(dir)?.revision() != draft.revision() {
        return Err(format!("SS024 save conflict, backup in {}", text(&backup)).into());
    }
    Ok(result)
}

pub(super) fn edit(dir: &Path, action: &str) -> Fallible<Value> {
    let dir = dir.canonicalize()?;
    if action == "editor" {
        let current = Text::read(&dir)?;
        return Ok(current.response(&dir, &current.revision()));
    }
    let mut bytes = Vec::new();
    std::io::stdin()
        .take(LIMIT * 4 + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() as u64 > LIMIT * 4 {
        return Err("SS022 proposal too large".into());
    }
    let request: Draft =
        serde_json::from_slice(&bytes).map_err(|e| format!("SS022 invalid editor request: {e}"))?;
    let _lock = output::lock(&dir)?;
    let current = Text::read(&dir)?;
    if request.revision != current.revision() {
        return Err("SS023 project changed on disk, reload first".into());
    }
    let draft = match (request.raw, request.model) {
        (Some(raw), None) => raw,
        (None, Some(p)) => from_model(request.base.as_ref().unwrap_or(&current), p)?,
        _ => return Err("SS022 supply raw or model exclusively".into()),
    };
    if draft.values().iter().any(|s| s.len() as u64 > LIMIT) {
        return Err("SS022 file too large".into());
    }
    draft.project()?;
    if action == "save" {
        publish(&dir, &current, &draft)
    } else {
        Ok(draft.response(&dir, &current.revision()))
    }
}

fn rename(table: &mut toml::Table, from: &str, to: &str, multiplier: i64) -> Fallible<()> {
    if let Some(mut value) = table.remove(from) {
        if table.contains_key(to) {
            return Err(format!("SS025 conflicting legacy {from} and {to}").into());
        }
        if multiplier > 1 {
            let new = value
                .as_integer()
                .and_then(|n| n.checked_mul(multiplier))
                .ok_or("SS025 legacy size overflow")?;
            value = toml::Value::Integer(new);
        }
        table.insert(to.to_string(), value);
    }
    Ok(())
}
fn legacy(source: &str, hardware: bool) -> Fallible<String> {
    let mut doc = source
        .parse::<toml::Table>()
        .map_err(|e| format!("SS025 invalid migration input: {e}"))?;
    let original_has_version = doc.contains_key("version");
    rename(&mut doc, "schema_version", "version", 1)?;
    match doc.get("version").and_then(toml::Value::as_integer) {
        Some(1) if original_has_version => return Ok(source.to_owned()),
        Some(1) => return Ok(toml::to_string_pretty(&doc)?),
        Some(0) => {}
        _ => return Err("SS025 only explicit v0 or v1 documents can be migrated".into()),
    }
    doc.insert("version".into(), 1.into());
    if hardware {
        rename(&mut doc, "clock_hz", "cpu_hz", 1)?;
        rename(&mut doc, "ram_kib", "ram_bytes", 1024)?;
        rename(&mut doc, "flash_kib", "flash_bytes", 1024)?;
    } else {
        if let Some(kernel) = doc.get_mut("kernel").and_then(toml::Value::as_table_mut) {
            rename(kernel, "tick_rate_hz", "tick_hz", 1)?;
        }
        if let Some(build) = doc.get_mut("build").and_then(toml::Value::as_table_mut) {
            rename(build, "opt_level", "opt", 1)?;
            if let Some(n) = build.get("opt").and_then(toml::Value::as_integer) {
                build.insert("opt".into(), n.to_string().into());
            }
        }
        if let Some(apps) = doc.get_mut("apps").and_then(toml::Value::as_array_mut) {
            for app in apps {
                if let Some(threads) = app.get_mut("threads").and_then(toml::Value::as_array_mut) {
                    for thread in threads {
                        rename(
                            thread.as_table_mut().ok_or("SS025 invalid thread in v0")?,
                            "stack_words",
                            "stack_bytes",
                            4,
                        )?;
                    }
                }
            }
        }
    }
    Ok(toml::to_string_pretty(&doc)?)
}
pub(super) fn migrate(dir: &Path, apply: bool) -> Fallible<Value> {
    let dir = dir.canonicalize()?;
    let _lock = if apply {
        Some(output::lock(&dir)?)
    } else {
        None
    };
    let original = Text::read(&dir)?;
    let converted = Text {
        hardware: legacy(&original.hardware, true)?,
        system: legacy(&original.system, false)?,
    };
    converted.project()?;
    let mut result = if apply {
        publish(&dir, &original, &converted)?
    } else {
        converted.response(&dir, &original.revision())
    };
    result["changed"] = json!(original.revision() != converted.revision());
    result["applied"] = json!(apply);
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn original() -> Text {
        Text {
            hardware: include_str!("../../../examples/minimal/hardware.toml").into(),
            system: include_str!("../../../examples/minimal/system.toml")
                .replace("priority = 8", "priority = 8 # priority test"),
        }
    }
    #[test]
    fn comments_omissions_and_nested_changes_round_trip() {
        let file = original();
        let mut p = file.project().unwrap();
        p.system.apps[0].threads[0].priority = 2;
        p.system.kernel.tickless = true;
        let edited = from_model(&file, p).unwrap();
        assert_eq!(edited.hardware, file.hardware);
        assert!(edited.system.contains("priority = 2 # priority test"));
        assert!(edited.system.contains("tickless = true"));
        assert!(!edited.system.contains("quantum_ticks"));
    }
    #[test]
    fn migration_requires_units_and_an_explicit_version() {
        assert!(legacy("ram_kib=128", true).is_err());
        assert!(legacy("version=0\nram_bytes=0\nram_kib=128", true).is_err());
        let hw = legacy("version=0\nram_kib=128", true).unwrap();
        assert!(hw.contains("ram_bytes = 131072"));
        let system = legacy(
            "version=0\n[[apps]]\n[[apps.threads]]\nstack_words=256",
            false,
        )
        .unwrap();
        assert!(system.contains("stack_bytes = 1024"));
    }
}
