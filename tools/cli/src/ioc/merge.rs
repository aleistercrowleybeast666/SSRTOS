//! Three-way merge of the IOC-owned fields. Device arrays are keyed by
//! physical name, never by array position. Existing ABI order is preserved.
use crate::Fallible;
use serde_json::{json, Value};
use ss_config::Hardware;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    io::Write,
    path::Path,
};

const KEY: &str = "ioc.baseline";

fn fields(hw: &Hardware) -> Value {
    let devices = hw
        .devices
        .iter()
        .map(|d| (d.name.as_str(), d))
        .collect::<BTreeMap<_, _>>();
    let external = hw
        .external
        .iter()
        .filter(|(k, _)| k.as_str() != KEY)
        .collect::<BTreeMap<_, _>>();
    let mut data = json!({"devices":devices, "pins":hw.pins, "external":external, "clock":hw.clock});
    if !hw.remap.is_empty() { data["remap"]=json!(hw.remap); }
    data
}

fn restore(hw: &mut Hardware, data: Value) -> Fallible<()> {
    let mut devices: BTreeMap<String, ss_config::Device> =
        serde_json::from_value(data["devices"].clone())?;
    let mut ordered = vec![];
    for dev in &hw.devices {
        if let Some(row) = devices.remove(&dev.name) {
            ordered.push(row);
        }
    }
    ordered.extend(devices.into_values());
    hw.devices = ordered;
    hw.remap = data.get("remap").cloned().map(serde_json::from_value).transpose()?.unwrap_or_default();
    hw.pins = serde_json::from_value(data["pins"].clone())?;
    hw.external = serde_json::from_value(data["external"].clone())?;
    hw.clock = serde_json::from_value(data["clock"].clone())?;
    Ok(())
}

fn folder(dir: &Path, create: bool) -> Fallible<Option<std::path::PathBuf>> {
    let cache = dir.join(".ss/ioc");
    if create && !cache.try_exists()? {
        fs::create_dir(&cache)?;
    }
    if !cache.try_exists()? {
        return Ok(None);
    }
    if cache.canonicalize()? != cache || !cache.is_dir() {
        return Err("SS616 redirected IOC snapshot".into());
    }
    Ok(Some(cache))
}

fn load(dir: &Path, key: &str, mcu: &str) -> Fallible<Option<Value>> {
    if key.len() != 64 || !key.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("SS616 invalid IOC baseline reference".into());
    }
    let Some(root) = folder(dir, false)? else {
        return Ok(None);
    };
    let path = root.join(format!("{key}.json"));
    if !path.try_exists()? {
        return Ok(None);
    }
    if path.canonicalize()? != path
        || !path.is_file()
        || fs::metadata(&path)?.len() > 8 * 1024 * 1024
    {
        return Err("SS616 invalid IOC baseline path".into());
    }
    let raw = fs::read(path)?;
    if ss_verify::hash(&raw) != key {
        return Err(
            "SS616 damaged IOC baseline, review hardware.toml and restore the snapshot".into(),
        );
    }
    let data: Value = serde_json::from_slice(&raw)?;
    if data["schema"] != 1 || data["mcu"] != mcu || !data["fields"].is_object() {
        return Err("SS616 wrong IOC snapshot type or model".into());
    }
    Ok(Some(data["fields"].clone()))
}

#[derive(Default)]
pub(super) struct Merge {
    pub changes: Vec<Value>,
    pub conflicts: Vec<String>,
    pub prior: bool,
    pub needs_review: bool,
    pub key: String,
    snapshot: Vec<u8>,
}

pub(super) fn initial(hw: &mut Hardware) -> Fallible<Merge> {
    let snapshot = serde_json::to_vec(&json!({"schema":1,"mcu":hw.mcu,"fields":fields(hw)}))?;
    let key = ss_verify::hash(&snapshot);
    hw.external.insert(KEY.to_string(), key.clone());
    Ok(Merge {
        snapshot,
        key,
        ..Default::default()
    })
}

impl Merge {
    pub fn persist(&self, dir: &Path, mcu: &str) -> Fallible<()> {
        if self.snapshot.len() > 8 * 1024 * 1024 {
            return Err("SS616 oversized IOC baseline".into());
        }
        let root = folder(dir, true)?.ok_or("SS616 cannot create IOC cache")?;
        if load(dir, &self.key, mcu)?.is_none() {
            let path = root.join(format!("{}.json", self.key));
            let mut f = fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(path)?;
            f.write_all(&self.snapshot)?;
            f.sync_all()?;
        }
        Ok(())
    }

    fn choose(
        &mut self,
        path: &str,
        base: &Value,
        local: &Value,
        next: &Value,
        prefer: Option<&str>,
    ) -> Value {
        if local == next {
            return local.clone();
        }
        // A clock plan is one coupled decision. Do not mix PLL fields from different designs.
        if path != "clock"
            && local.is_object()
            && next.is_object()
            && (base.is_object() || base.is_null())
        {
            let keys: BTreeSet<_> = [base, local, next]
                .into_iter()
                .filter_map(Value::as_object)
                .flat_map(|m| m.keys())
                .collect();
            let mut result = json!({});
            for key in keys {
                let name = if path.is_empty() {
                    key.clone()
                } else {
                    format!("{path}.{key}")
                };
                let value = self.choose(&name, &base[key], &local[key], &next[key], prefer);
                if !value.is_null() {
                    result[key] = value;
                }
            }
            return result;
        }
        let (resolution, value) = if next == base {
            if base.is_null() {
                return local.clone();
            }
            ("keep-local", local)
        } else if local == base {
            if !local.is_null() || path == "clock" {
                self.needs_review = true;
            }
            (
                if next.is_null() {
                    "remove"
                } else if local.is_null() {
                    "add"
                } else {
                    "update"
                },
                next,
            )
        } else {
            self.needs_review = true;
            match prefer {
                Some("local") => ("prefer-local", local),
                Some("ioc") => ("prefer-ioc", next),
                _ => {
                    self.conflicts
                        .push(format!("{path} changed in both hardware.toml and IOC"));
                    ("conflict", local)
                }
            }
        };
        self.changes.push(json!({"field":path,"base":base,"current":local,"incoming":next,"resolution":resolution}));
        value.clone()
    }
}

/// Preserve user-only values even if the board has no previous IOC snapshot.
/// A missing snapshot never authorizes automatic deletion of local fields.
pub(super) fn propose(
    dir: &Path,
    local: &Hardware,
    incoming: &mut Hardware,
    prefer: Option<&str>,
    keep_clock: bool,
    enabled: &[&str],
    warnings: &mut Vec<String>,
) -> Fallible<Merge> {
    let previous = match local.external.get(KEY) {
        Some(key) => {
            let saved = load(dir, key, &local.mcu)?;
            if saved.is_none() {
                warnings.push("Original import snapshot unavailable. Treating existing settings as local edits.".into());
            }
            saved
        }
        None => None,
    };
    let mut decision = Merge {
        prior: previous.is_some(),
        ..Default::default()
    };
    let mut next = fields(incoming);
    let current = fields(local);
    let base = previous.unwrap_or_else(|| json!({"devices":{}, "pins":{}, "external":{}}));
    if keep_clock {
        next["clock"] = base["clock"].clone();
    }
    // init is an SSRTOS choice. Do not silently activate, deactivate, or
    // re-enable a locally disabled device when its IOC settings change.
    for dev in &incoming.devices {
        let key = dev.name.as_str();
        if enabled.contains(&key) {
            continue;
        }
        let old = &base["devices"][key]["settings"]["init"];
        let active = &current["devices"][key]["settings"]["init"];
        if !old.is_null() {
            next["devices"][key]["settings"]["init"] = old.clone();
        } else if !active.is_null() {
            next["devices"][key]["settings"]["init"] = active.clone();
        }
    }
    let merged = decision.choose("", &base, &current, &next, prefer);
    decision.snapshot = serde_json::to_vec(&json!({"schema":1, "mcu":local.mcu, "fields":next}))?;
    decision.key = ss_verify::hash(&decision.snapshot);
    let mut proposal = local.clone();
    restore(&mut proposal, merged)?;
    // Only derive the frequency from a proposed clock. Keep hardware settings
    // outside the imported projection exactly as the developer configured them.
    let chip = ss_config::chip::profile(&proposal.mcu).ok_or("SS612 unsupported MCU")?;
    match proposal.clock_rates(chip) {
        Ok(rates) => proposal.cpu_hz = rates.cpu_hz,
        Err(e) => decision.conflicts.push(e.to_string()),
    }
    proposal
        .external
        .insert(KEY.to_owned(), decision.key.clone());
    if local
        .external
        .get(KEY)
        .is_some_and(|id| id != &decision.key)
    {
        decision.needs_review = true;
    }
    *incoming = proposal;
    Ok(decision)
}
