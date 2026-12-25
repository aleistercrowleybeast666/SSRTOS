//! Users register explicit, inspected SDK roots, never executable commands.
use super::{env, fs, json, text, Args, Fallible, Layout, Pack, Path, PathBuf, Pin, Value};
use crate::editor;
use std::collections::BTreeMap;

fn location() -> Fallible<PathBuf> {
    let base = env::var_os("SSRTOS_HOME")
        .map(PathBuf::from)
        .or_else(|| env::var_os("LOCALAPPDATA").map(|p| PathBuf::from(p).join("SSRTOS")))
        .or_else(|| env::var_os("HOME").map(|p| PathBuf::from(p).join(".ssrtos")))
        .ok_or("SS644 choose an SDK manager folder using SSRTOS_HOME")?;
    if !base.is_absolute() {
        return Err("SS644 SSRTOS_HOME must be absolute".into());
    }
    Ok(base.join("sdks"))
}

fn file(id: &str) -> Fallible<PathBuf> {
    if id.len() != 64 || !id.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("SS644 expected an SDK snapshot digest".into());
    }
    Ok(location()?.join(format!("{id}.json")))
}

fn read(path: &Path) -> Fallible<PathBuf> {
    let m = path.symlink_metadata()?;
    if !m.is_file() || m.len() > 16384 {
        return Err("SS644 invalid SDK reference".into());
    }
    let folder: PathBuf = serde_json::from_slice(&fs::read(path)?)?;
    if !folder.is_absolute() {
        return Err("SS644 registered SDK must be absolute".into());
    }
    Ok(folder)
}

pub(super) fn lookup(pin: &Pin) -> Fallible<Option<PathBuf>> {
    let path = file(&pin.snapshot)?;
    if !path.try_exists()? {
        return Ok(None);
    }
    let root = read(&path)?;
    let pack = Pack::read(&root, Layout::Shared)?;
    Ok((pack.pin == *pin).then_some(pack.root))
}

fn list(root: &Path) -> Fallible<Value> {
    let mut entries = BTreeMap::new();
    let mut unavailable = Vec::new();
    let current = super::installed(root)?;
    entries.insert(
        current.snapshot.clone(),
        json!({"identity":current,"sdk":text(root),"active":true}),
    );
    let directory = location()?;
    if directory.try_exists()? {
        for entry in fs::read_dir(&directory)? {
            let path = entry?.path();
            let Some(key) = path.file_stem().and_then(|n| n.to_str()) else {
                continue;
            };
            if !file(key).is_ok_and(|p| p == path) {
                continue;
            }
            match read(&path).and_then(|p| Pack::read(&p, Layout::Shared)) {
                Ok(sdk) if sdk.pin.snapshot == key => {
                    let info = entries
                        .entry(key.to_owned())
                        .or_insert_with(|| sdk.summary());
                    info["registered"] = json!(true);
                }
                _ => unavailable.push(key.to_owned()),
            }
        }
    }
    unavailable.sort();
    Ok(
        json!({"active":current.snapshot,"registered":entries.into_values().collect::<Vec<_>>(),"unavailable":unavailable}),
    )
}

pub(super) fn run(root: &Path, command: &str, list_args: &[String]) -> Fallible<Value> {
    let count = usize::from(command != "list");
    let args = Args::parse(list_args, &[], &[], count, count)?;
    match command {
        "register" => {
            let sdk = Pack::read(args.dir(), Layout::Shared)?;
            if !sdk.changes(false)?.is_empty() {
                return Err("SS644 cannot register a modified SDK".into());
            }
            let path = file(&sdk.pin.snapshot)?;
            fs::create_dir_all(location()?)?;
            if path.try_exists()? {
                if read(&path)? != sdk.root {
                    return Err("SS644 another folder is already registered for this snapshot. Remove that reference first".into());
                }
            } else {
                editor::synced(&path, &serde_json::to_vec(&sdk.root)?)?;
            }
            Ok(sdk.summary())
        }
        "remove" => {
            let path = file(args.words[0])?;
            read(&path)?;
            fs::remove_file(&path)?;
            Ok(json!({"removed_reference":args.words[0],"sdk_removed":false}))
        }
        _ => list(root),
    }
}
