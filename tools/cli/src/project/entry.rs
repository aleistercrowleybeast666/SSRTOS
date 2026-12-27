//! The Explorer marker carries no paths or settings. Moving or renaming a
//! project does not require editing it. The two TOMLs remain authoritative.
use crate::{editor, Fallible};
use serde_json::{json, Value};
use std::{fs, path::Path};

pub(super) const MARKER: &[u8] = b"SSRTOS project v1\n";

pub(super) fn filename(folder: &Path) -> String {
    let stem = folder
        .file_name()
        .and_then(|s| s.to_str())
        .filter(|s| {
            s.len() <= 180
                && ss_config::portable_component(s)
                && !s.contains(['<', '>', ':', '"', '/', '\\', '|', '?', '*'])
                && !s.chars().any(char::is_control)
        })
        .unwrap_or("Project");
    format!("{stem}.ssrtos")
}

pub(crate) fn ensure(folder: &Path) -> Fallible<Value> {
    let dir = folder.canonicalize()?;
    for file in ["hardware.toml", "system.toml"] {
        if !dir.join(file).is_file() {
            return Err(format!("SS013 missing project file {file}").into());
        }
    }
    let mut existing = None;
    for file in fs::read_dir(&dir)? {
        let file = file?;
        let path = file.path();
        if !path
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("ssrtos"))
        {
            continue;
        }
        if existing.is_some() {
            return Err("SS016 multiple .ssrtos files in this folder; no files changed".into());
        }
        if !file.file_type()?.is_file()
            || file.metadata()?.len() > 64
            || !matches!(
                fs::read(&path)?.as_slice(),
                MARKER | b"SSRTOS project v1\r\n" | b"SSRTOS project v1"
            )
        {
            return Err("SS016 unexpected .ssrtos entry; no files changed".into());
        }
        existing = Some(path);
    }
    let created = existing.is_none();
    let file = existing.unwrap_or_else(|| dir.join(filename(&dir)));
    if created {
        editor::synced(&file, MARKER)?;
    }
    Ok(json!({"entry":crate::build::text(&file),"created":created}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn marker_is_one_portable_leaf() {
        assert_eq!(filename(Path::new("实验 01")), "实验 01.ssrtos");
        for name in ["PRN.bak", "bad?", "bad:name", &"x".repeat(250)] {
            assert_eq!(filename(Path::new(name)), "Project.ssrtos");
        }
    }
}
