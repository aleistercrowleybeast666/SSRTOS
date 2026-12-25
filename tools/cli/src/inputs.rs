//! Record source and header dependencies before/after a build. The language
//! compilers supply the per-application include graph, including Rust include!.
use crate::{
    build::{text, Builder},
    Fallible,
};
use serde::{Deserialize, Serialize};
use std::{
    collections::BTreeMap,
    fs,
    path::{Component, Path, PathBuf},
};
pub type Digests = BTreeMap<String, String>;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Inputs {
    pub sdk: Digests,
    pub project: Digests,
}

pub(super) fn sha(path: &Path) -> Fallible<String> {
    Ok(ss_verify::hash(&fs::read(path)?))
}
pub(super) fn relative(base: &Path, file: &Path) -> Fallible<String> {
    let rel = file
        .strip_prefix(base)?
        .to_str()
        .ok_or("SS450 non-UTF-8 dependency")?;
    Ok(rel.replace('\\', "/"))
}
pub(super) fn local(base: &Path, rel: &str) -> Fallible<PathBuf> {
    let path = Path::new(rel);
    if rel.is_empty() || !path.components().all(|c| matches!(c, Component::Normal(_))) {
        return Err("SS450 invalid evidence path".into());
    }
    let path = base.join(path);
    if path.canonicalize()? != path || !path.is_file() {
        return Err("SS450 redirected evidence file".into());
    }
    Ok(path)
}
fn walk(base: &Path, dir: &Path, files: &mut Digests) -> Fallible<()> {
    for entry in fs::read_dir(dir)? {
        let e = entry?;
        let path = e.path();
        let ty = e.file_type()?;
        if ty.is_symlink() {
            continue;
        }
        if ty.is_dir() {
            // Immutable snapshots outside the selected revision are
            // deliberately excluded. Active roots and sources are hashed below.
            if base == dir
                && (e.file_name().eq_ignore_ascii_case("cubemx")
                    || e.file_name().eq_ignore_ascii_case("ssrtos")
                        && path.join("project-sdk.json").is_file())
                || dir.parent() == Some(base)
                    && dir
                        .file_name()
                        .is_some_and(|n| n.eq_ignore_ascii_case("drivers"))
                    && e.file_name().eq_ignore_ascii_case("stm32")
            {
                continue;
            }
            if matches!(
                e.file_name().to_str(),
                Some(
                    ".git"
                        | ".ss"
                        | ".lake"
                        | ".idea"
                        | "node_modules"
                        | "target"
                        | "dist"
                        | ".vscode"
                        | "__pycache__"
                )
            ) {
                continue;
            }
            if path.canonicalize()? != path {
                return Err("SS450 redirected source tree".into());
            }
            walk(base, &path, files)?;
        } else if ty.is_file()
            && (path.extension().is_some_and(|ext| ext == "py")
                && path.starts_with(base.join("tools/stm32"))
                || matches!(
                    path.extension().and_then(|v| v.to_str()),
                    Some(
                        "rs" | "c"
                            | "h"
                            | "S"
                            | "s"
                            | "ld"
                            | "in"
                            | "inc"
                            | "toml"
                            | "lean"
                            | "lock"
                            | "cxx"
                            | "cpp"
                            | "hpp"
                    )
                ))
        {
            files.insert(relative(base, &path)?, sha(&path)?);
        }
    }
    Ok(())
}
pub(super) fn capture(
    root: &Path,
    dir: &Path,
    sim: bool,
    p: &ss_config::Project,
) -> Fallible<Inputs> {
    let mut sdk = Digests::new();
    for path in [
        "core",
        "kernel",
        "multicore",
        "app",
        "comm",
        "driver",
        "dynamic",
        "service",
        "platform",
        "arch",
        "sdk/c",
        "sdk/rust",
        "tools/cli",
        "tools/verify",
        "tools/config",
        "tools/profiles",
        "tools/port",
        "tools/stm32",
        "proof",
    ] {
        walk(root, &root.join(path), &mut sdk)?;
    }
    if sim {
        walk(root, &root.join("tests/simulation/include"), &mut sdk)?;
    }
    for name in [
        "Cargo.toml",
        "Cargo.lock",
        "proof/lean-toolchain",
        "proof/lake-manifest.json",
    ] {
        sdk.insert(name.into(), sha(&root.join(name))?);
    }
    if root.join("project-sdk.json").is_file() {
        for name in ["project-sdk.json", ".cargo/config.toml"] {
            sdk.insert(name.into(), sha(&local(root, name)?)?);
        }
        if p.system.apps.iter().any(|a| !a.libraries.is_empty()) {
            let info: serde_json::Value =
                serde_json::from_slice(&fs::read(root.join("project-sdk.json"))?)?;
            for (name, expected) in info["files"].as_object().ok_or("SS641 SDK registry")? {
                if name.starts_with("registry/") {
                    let actual = sha(&local(root, name)?)?;
                    if expected != &actual {
                        return Err(format!("SS643 locked package changed: {name}").into());
                    }
                    sdk.insert(name.clone(), actual);
                }
            }
        }
    }
    let mut project = Digests::new();
    walk(dir, dir, &mut project)?;
    // Only explicitly selected reference components participate. Track the
    // ordered include roots as well, including a newly added shadowing header.
    if let Some(v) = &p.hardware.vendor {
        for file in &v.sources {
            project.insert(file.clone(), sha(&local(dir, file)?)?);
        }
        for include in &v.includes {
            let root = dir.join(include);
            if root.canonicalize()? != root || !root.is_dir() {
                return Err("SS450 invalid vendor directory".into());
            }
            walk(dir, &root, &mut project)?;
        }
    }
    Ok(Inputs { sdk, project })
}
pub(super) fn dependencies(text: &str) -> Fallible<Vec<String>> {
    let flat = text.replace("\r\n", "\n").replace("\\\n", " ");
    let (_, paths) = flat
        .lines()
        .next()
        .and_then(|s| s.split_once(": "))
        .ok_or("SS451 malformed compiler dependencies")?;
    let mut out = Vec::new();
    let mut item = String::new();
    let mut chars = paths.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '\\' && chars.peek().is_some_and(|x| matches!(x, ' ' | '#' | '\t')) {
            item.push(chars.next().unwrap());
        } else if c.is_whitespace() {
            if !item.is_empty() {
                out.push(std::mem::take(&mut item));
            }
        } else if c == '$' && chars.peek() == Some(&'$') {
            chars.next();
            item.push('$');
        } else {
            item.push(c);
        }
    }
    if !item.is_empty() {
        out.push(item);
    }
    if out.is_empty() {
        return Err("SS451 no compiler dependencies".into());
    }
    Ok(out)
}
pub(super) fn includes(
    builder: &Builder,
    inputs: &mut Inputs,
) -> Fallible<BTreeMap<String, Digests>> {
    let mut deps = BTreeMap::new();
    for (ai, app) in builder.p.system.apps.iter().enumerate() {
        let mut items = Digests::new();
        let mut source_units = builder
            .p
            .build_sources(app)
            .enumerate()
            .map(|(i, src)| (format!("user_{ai}_{i}.d"), src.as_str()))
            .collect::<Vec<_>>();
        if let Some(v) = builder.p.vendor(&app.name) {
            if !v.bridges(&builder.p)?.is_empty() {
                source_units.push((format!("user_{ai}_bridge.d"), "ss_vendor_bridge.c"));
            }
        }
        for (file, src) in source_units {
            let dep = fs::read_to_string(builder.out.join(file))?;
            if builder.p.system.mode == ss_config::Mode::Protected
                && dep.lines().any(|line| {
                    line.starts_with("# env-dep:") && !line.starts_with("# env-dep:SS_APP_CONFIG=")
                })
            {
                return Err(
                    "SS451 untracked environment input to a protected Rust application".into(),
                );
            }
            for raw in dependencies(&dep)? {
                let path = builder
                    .out
                    .join(&raw)
                    .canonicalize()
                    .map_err(|e| format!("SS451 dependency {raw}: {e}"))?;
                let label = if path.starts_with(&builder.out) {
                    format!("generated/{}", relative(&builder.out, &path)?)
                } else if path.starts_with(&builder.dir)
                    && !(builder.root.starts_with(&builder.dir) && path.starts_with(&builder.root))
                {
                    let name = relative(&builder.dir, &path)?;
                    if name.starts_with(".ss/") {
                        return Err("SS451 project depends on another build output".into());
                    }
                    if ss_config::vendor::reference_path(&name) {
                        super::vendor::check_input(&builder.p, &app.name, src, &name)?;
                    }
                    if !inputs.project.contains_key(&name) {
                        inputs.project.insert(name.clone(), sha(&path)?);
                    }
                    format!("project/{name}")
                } else if path.starts_with(&builder.root) {
                    let name = relative(&builder.root, &path)?;
                    if !inputs.sdk.contains_key(&name) {
                        return Err(format!("SS451 external SDK dependency {name}").into());
                    }
                    format!("sdk/{name}")
                } else {
                    return Err(format!(
                        "SS451 dependency outside project or SDK: {}",
                        text(&path)
                    )
                    .into());
                };
                items.insert(label, sha(&path)?);
            }
        }
        deps.insert(app.name.clone(), items);
    }
    Ok(deps)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn depfile_preserves_windows_paths_and_escaped_spaces() {
        assert_eq!(
            dependencies("obj.o: D:\\a\\first\\ file.c \\\r\n app_0/ss_config.h x\\#y.h\n")
                .unwrap(),
            ["D:\\a\\first file.c", "app_0/ss_config.h", "x#y.h"]
        );
        assert!(dependencies("broken").is_err());
    }
}
