//! Carry forward only the previous isolated application's load facts after
//! checking both actual binaries against their containing images. Never reuse
//! execution, timing, proof, safety or whole-image verdicts.
use super::{audit::read, compare, Manifest, Names};
use crate::{inputs, policy, Fallible};
use serde_json::{json, Value};
use std::{fs, path::Path};

pub(super) fn identity(record: &Manifest) -> String {
    ss_verify::hash(&serde_json::to_vec(record).expect("serialized build record"))
}

pub(super) fn eligible(old: Option<&Manifest>, new: Option<&Manifest>, outside: &Names) -> Names {
    let Some((old, new)) = old.zip(new) else {
        return Names::new();
    };
    if outside.is_empty()
        || new.simulation
        || !new.project.system.kernel.mpu
        || json!(old.project) != json!(new.project)
    {
        return Names::new();
    }
    let mut result = Names::new();
    for (i, a) in new.project.system.apps.iter().enumerate() {
        let elf = format!("app_{i}/app.elf");
        if outside.contains(&a.name)
            && old.dependencies.get(&a.name) == new.dependencies.get(&a.name)
            && old
                .images
                .get(&a.name)
                .is_some_and(|id| Some(id) == new.images.get(&a.name))
            && old
                .files
                .get(&elf)
                .is_some_and(|id| Some(id) == new.files.get(&elf))
        {
            result.insert(a.name.clone());
        }
    }
    result
}

pub(super) fn plan(candidates: Names, linked: bool) -> Value {
    let reason = if !linked {
        "no new application image in a pre-build estimate"
    } else if candidates.is_empty() {
        "no independent unchanged application outside the review scope"
    } else {
        "candidate only until independent ELF and byte comparisons"
    };
    json!({
        "scope":"isolated_application_load_facts","candidates":candidates,
        "reused":[], "records":[], "reason":reason,
        "excludes":["application behavior","hardware","timing","global checks","proofs"]
    })
}

struct Artifact<'a> {
    folder: &'a Path,
    record: &'a Manifest,
}

impl Artifact<'_> {
    fn decode(&self, dir: &Path, tools: &Value) -> Fallible<Value> {
        let p = &self.record.project;
        if &read(self.folder, "toolchain.json")? != tools {
            return Err("SS455 toolchain identity changed".into());
        }
        if p.system.mode == ss_config::Mode::Protected {
            let commands: Vec<Vec<String>> =
                serde_json::from_value(read(self.folder, "commands.json")?)?;
            policy::audit(self.folder, &commands, &p.chip()?)?;
        }
        let image = ss_verify::inspect(dir, self.folder, self.record.simulation)?;
        if image != read(self.folder, "image.json")? {
            return Err("SS456 independent image decode differs".into());
        }
        Ok(image)
    }

    fn bytes(&self, i: usize, extension: &str) -> Fallible<Vec<u8>> {
        let label = format!("app_{i}/app.{extension}");
        let bytes = fs::read(inputs::local(self.folder, &label)?)?;
        if self.record.files.get(&label) != Some(&ss_verify::hash(&bytes)) {
            return Err("SS456 application file changed during comparison".into());
        }
        Ok(bytes)
    }
}

fn compare_component(
    prior: &Artifact<'_>,
    current: &Artifact<'_>,
    i: usize,
    before: &Value,
    after: &Value,
) -> Fallible<Value> {
    if before != after
        || !before["partition"].is_object()
        || prior.bytes(i, "elf")? != current.bytes(i, "elf")?
        || prior.bytes(i, "bin")? != current.bytes(i, "bin")?
    {
        return Err("SS456 changed application ELF, load bytes or allocation".into());
    }
    Ok(json!({
        "app":before["name"], "elf_sha256":before["elf_sha256"],"bin_sha256":before["bin_sha256"],
        "facts":{"partition":before["partition"],"stack_reservation":before["stack_reservation"],
            "private_data_bss":before["private_data_bss"],"flash_image_bytes":before["flash_image_bytes"]}
    }))
}

fn derive(root: &Path, dir: &Path, prior: Artifact<'_>, current: Artifact<'_>) -> Fallible<Value> {
    let old = prior.record;
    let new = current.record;
    let mut result = compare(&new.project, &new.inputs, Some(old), Some(new), None);
    let names: Names = serde_json::from_value(result["reuse"]["candidates"].clone())?;
    if names.is_empty() {
        return Ok(result);
    }
    let tools = policy::inspect(root, dir, &new.project, new.simulation)?;
    let before = prior.decode(dir, &tools)?;
    let after = current.decode(dir, &tools)?;
    let mut records = Vec::new();
    for (i, app) in new.project.system.apps.iter().enumerate() {
        if names.contains(&app.name) {
            records.push(compare_component(
                &prior,
                &current,
                i,
                &before["applications"][i],
                &after["applications"][i],
            )?);
        }
    }
    if records.len() != names.len() {
        return Err("SS456 missing application allocation".into());
    }
    result["evidence_reused"] = true.into();
    result["reuse"]["reused"] = json!(names);
    result["reuse"]["records"] = json!(records);
    result["reuse"]["reason"] =
        "prior load facts matched independent image decodes and exact ELF and BIN bytes".into();
    Ok(result)
}

pub(crate) fn standalone(current: &Manifest, why: &str) -> Value {
    compare(
        &current.project,
        &current.inputs,
        None,
        Some(current),
        Some(why),
    )
}

pub(crate) fn post_link(
    root: &Path,
    dir: &Path,
    out: &Path,
    old_folder: &Path,
    current: &Manifest,
    prior: Option<&Manifest>,
    why: Option<&str>,
) -> Value {
    let Some(old) = prior else {
        return standalone(current, why.unwrap_or("no intact baseline"));
    };
    let before = Artifact {
        folder: old_folder,
        record: old,
    };
    let after = Artifact {
        folder: out,
        record: current,
    };
    derive(root, dir, before, after).unwrap_or_else(|e| {
        standalone(
            current,
            &format!("independent baseline check unavailable ({e})"),
        )
    })
}

/// A current artifact can travel alone. An optional predecessor can narrow
/// review only if its identity and the complete comparison can be replayed.
pub(crate) fn replay(
    root: &Path,
    dir: &Path,
    out: &Path,
    current: &Manifest,
    prior: Option<&Manifest>,
) -> Fallible<Value> {
    let stored = read(out, "impact.json")?;
    let Some(old) = prior.filter(|m| stored["baseline_manifest"] == identity(m)) else {
        return Ok(standalone(
            current,
            "no matching independently checked predecessor",
        ));
    };
    let folder = out.with_extension("previous");
    let before = Artifact {
        folder: &folder,
        record: old,
    };
    let after = Artifact {
        folder: out,
        record: current,
    };
    let recomputed = match derive(root, dir, before, after) {
        Ok(report) => report,
        Err(e) => {
            return Ok(standalone(
                current,
                &format!("predecessor recheck unavailable ({e})"),
            ))
        }
    };
    if stored != recomputed {
        return Err("SS456 incremental assessment differs from independent replay".into());
    }
    Ok(recomputed)
}
