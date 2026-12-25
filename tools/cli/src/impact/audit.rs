//! Cross-check the manifest against independent files, including compiler
//! depfiles. Paths in .d describe the producer machine. Compare labels
//! lexically and never open a dependency through a path from a depfile.
use super::{Manifest, Names};
use crate::{inputs, Fallible};
use serde_json::{json, Value};
use std::{fs, path::Path};

fn normalized(raw: &str) -> String {
    let path = raw.replace('\\', "/");
    let mut parts = Vec::new();
    for part in path.trim_start_matches("//?/").split('/') {
        match part {
            "." => (),
            ".." if parts.last().is_some_and(|s| *s != "..") => {
                parts.pop();
            }
            _ => parts.push(part),
        }
    }
    parts.join("/")
}

fn sdk_label<'a>(path: &str, names: impl Iterator<Item = &'a String>) -> Option<String> {
    names
        .filter_map(|name| Some((name, name.strip_prefix("sdk/")?)))
        .filter(|(_, rel)| {
            path.strip_suffix(*rel)
                .is_some_and(|base| base.ends_with('/'))
        })
        .max_by_key(|(_, rel)| rel.len())
        .map(|(name, _)| name.clone())
}

fn labels(record: &Manifest, name: &str, source: &str, raw: &str) -> Fallible<Names> {
    let paths = inputs::dependencies(raw)?;
    let entry = normalized(&paths[0]);
    let prefix = entry
        .strip_suffix(&normalized(source))
        .filter(|p| p.ends_with('/'))
        .ok_or("SS452 depfile source identity")?;
    let pending = if record.simulation {
        ".ss/simulation.pending/"
    } else {
        ".ss/build.pending/"
    };
    let mut result = Names::new();
    for raw_path in paths {
        let path = normalized(&raw_path);
        let label = if let Some(relative) = path.strip_prefix(prefix) {
            if let Some(file) = relative.strip_prefix(pending) {
                format!("generated/{file}")
            } else if let Some(file) = relative
                .strip_prefix("ssrtos/")
                .filter(|_| record.inputs.sdk.contains_key("project-sdk.json"))
            {
                format!("sdk/{file}")
            } else {
                format!("project/{relative}")
            }
        } else if !path.starts_with('/') && !path.contains(":/") {
            format!("generated/{path}")
        } else {
            sdk_label(&path, record.dependencies[name].keys())
                .ok_or("SS452 unexpected external dependency")?
        };
        result.insert(label);
    }
    Ok(result)
}

fn depfiles(out: &Path, record: &Manifest) -> Fallible<()> {
    for (i, app) in record.project.system.apps.iter().enumerate() {
        let mut found = Names::new();
        for (j, source) in record.project.build_sources(app).enumerate() {
            let key = format!("user_{i}_{j}.d");
            if !record.files.contains_key(&key) {
                return Err("SS452 missing compiler dependency file".into());
            }
            let raw = fs::read_to_string(inputs::local(out, &key)?)?;
            found.extend(labels(record, &app.name, source, &raw)?);
        }
        if let Some(v) = record.project.vendor(&app.name) {
            if !v.bridges(&record.project)?.is_empty() {
                let key = format!("user_{i}_bridge.d");
                if record.simulation
                    || !record.files.contains_key(&key)
                    || !record.dependencies[&app.name].contains_key("generated/ss_vendor_bridge.c")
                {
                    return Err("SS452 missing vendor bridge compiler inputs".into());
                }
                let raw = fs::read_to_string(inputs::local(out, &key)?)?;
                found.extend(labels(
                    record,
                    &app.name,
                    ".ss/build.pending/ss_vendor_bridge.c",
                    &raw,
                )?);
            }
        }
        if found.iter().ne(record.dependencies[&app.name].keys()) {
            return Err(
                format!("SS452 depfile disagrees with dependencies for {}", app.name).into(),
            );
        }
    }
    Ok(())
}

fn kernel_digest(out: &Path, image: &Value) -> Fallible<String> {
    let flash = &image["flash"];
    let limit = flash["kernel_limit"]
        .as_u64()
        .zip(flash["base"].as_u64())
        .and_then(|(end, base)| end.checked_sub(base))
        .and_then(|n| usize::try_from(n).ok())
        .ok_or("SS452 invalid kernel boundary")?;
    let bin = fs::read(out.join("firmware.bin"))?;
    Ok(ss_verify::hash(&bin[..bin.len().min(limit)]))
}

fn application_images(record: &Manifest, image: &Value) -> Fallible<()> {
    if !record.project.system.kernel.mpu {
        return Ok(());
    }
    for (index, app) in record.project.system.apps.iter().enumerate() {
        let row = &image["applications"][index];
        if row["name"] != app.name
            || row["bin_sha256"] != record.images[&app.name]
            || row["elf_sha256"] != record.files[&format!("app_{index}/app.elf")]
        {
            return Err(format!("SS452 image identity differs for {}", app.name).into());
        }
    }
    Ok(())
}

pub(in crate::impact) fn read(path: &Path, file: &str) -> Fallible<Value> {
    Ok(serde_json::from_slice(&fs::read(inputs::local(
        path, file,
    )?)?)?)
}

fn configuration(out: &Path, record: &Manifest, image: &Value, report: &Value) -> Fallible<()> {
    let project = &record.project;
    if !project.chip()?.bare()
        && image["configuration_sha256"] != ss_verify::hash(&serde_json::to_vec(project)?)
    {
        return Err("SS452 configuration does not match the decoded target".into());
    }
    if (record.files.contains_key("services.json")
        || (!project.chip()?.bare() && crate::services::plan::enabled(project)))
        && (!record.files.contains_key("services.json")
            || read(out, "services.json")? != crate::services::plan::report(project))
    {
        return Err("SS452 service plan differs from the project".into());
    }
    if read(out, "resolved.json")? != json!(project)
        || image["simulation"] != record.simulation
        || report["simulation"] != record.simulation
        || report["mode"] != json!(project.system.mode)
    {
        return Err("SS452 inconsistent project or profile".into());
    }
    Ok(())
}

pub(crate) fn check_record(out: &Path, record: &Manifest) -> Fallible<()> {
    let image = read(out, "image.json")?;
    let report = read(out, "report.json")?;
    configuration(out, record, &image, &report)?;
    if image["elf_sha256"] != record.files["firmware.elf"]
        || image["bin_sha256"] != record.files["firmware.bin"]
        || image["hex_sha256"] != record.files["firmware.hex"]
        || record.kernel != kernel_digest(out, &image)?
    {
        return Err("SS452 inconsistent load identity".into());
    }
    linked_report(out, &report, &image)?;
    application_images(record, &image)?;
    depfiles(out, record)
}

fn linked_report(out: &Path, report: &Value, image: &Value) -> Fallible<()> {
    if &report["image"] != image
        || report["impact"] != read(out, "impact.json")?
        || report["toolchain"] != read(out, "toolchain.json")?
    {
        return Err("SS452 inconsistent component evidence".into());
    }
    Ok(())
}

/// New report files may appear during completion. Do not replace the identity
/// of an input to a completed comparison with a subsequently edited digest.
pub(crate) fn checked_files(
    start: &inputs::Digests,
    end: inputs::Digests,
) -> Fallible<inputs::Digests> {
    if start.iter().any(|(name, hash)| end.get(name) != Some(hash)) {
        return Err("SS453 output changed during incremental comparison".into());
    }
    Ok(end)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn published_hashes_preserve_every_comparison_input() {
        let start = inputs::Digests::from([("app_1/app.elf".into(), "old".into())]);
        let mut end = start.clone();
        end.insert("impact.json".into(), "report".into());
        assert_eq!(checked_files(&start, end.clone()).unwrap(), end);
        end.insert("app_1/app.elf".into(), "new".into());
        assert!(checked_files(&start, end.clone()).is_err());
        end.remove("app_1/app.elf");
        assert!(checked_files(&start, end).is_err());
    }

    #[test]
    fn normalized_labels_work_without_the_original_machine() {
        assert_eq!(normalized(r"\\?\D:\a\port\..\source.c"), "D:/a/source.c");
        assert_eq!(normalized("/tmp/a/./inc/../x.h"), "/tmp/a/x.h");
        let deps = ["sdk/ss.h".to_string(), "sdk/inc/ss.h".to_string()];
        assert_eq!(
            sdk_label("/sdk/inc/ss.h", deps.iter()).as_deref(),
            Some("sdk/inc/ss.h")
        );
        assert_eq!(sdk_label("/sdk/guess.h", deps.iter()), None);
    }
}
