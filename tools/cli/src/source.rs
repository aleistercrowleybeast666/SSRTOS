//! File operations shared by SSStudio and command-line clients. Writes use
//! the build lock, a configuration revision and a separate source digest.
use crate::{
    args::Args,
    build::text,
    editor::{self, Text},
    output, Fallible, Project,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{
    collections::BTreeSet,
    fs,
    io::{ErrorKind, Read},
    path::{Path, PathBuf},
};

pub(super) const DIRS: [&str; 5] = ["apps", "include", "drivers", "src", "tests"];
const MAX_BYTES: usize = 2 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    revision: String,
    path: String,
    edit: Edit,
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case", tag = "action", deny_unknown_fields)]
enum Edit {
    Create { text: String, app: Option<String> },
    Save { digest: String, text: String },
    Rename { digest: String, to: String },
}

pub(super) fn allowed(name: &str) -> bool {
    ss_config::driver_path(name)
        && !ss_config::vendor::reference_path(name)
        && (name.ends_with(".h") || ss_config::portable_source(name))
}

fn declared(p: &Project, name: &str) -> Vec<String> {
    p.system
        .apps
        .iter()
        .filter(|a| a.sources.iter().any(|s| s == name))
        .map(|a| a.name.clone())
        .collect()
}

fn editable(p: &Project, name: &str) -> bool {
    allowed(name)
        && (name.split_once('/').is_none_or(|(d, _)| DIRS.contains(&d))
            || !declared(p, name).is_empty())
}

fn collect(dir: &Path, rel: &str, files: &mut BTreeSet<String>) -> Fallible<()> {
    let folder = dir.join(rel);
    for entry in fs::read_dir(folder)? {
        let item = entry?;
        let Some(part) = item.file_name().to_str().map(str::to_owned) else {
            continue;
        };
        let path = if rel.is_empty() {
            part
        } else {
            format!("{rel}/{part}")
        };
        let kind = item.file_type()?;
        if kind.is_file() && allowed(&path) {
            files.insert(path);
            if files.len() > 4096 {
                return Err("SS033 source list exceeds 4096 files".into());
            }
        } else if kind.is_dir()
            && ss_config::driver_path(&path)
            && (!rel.is_empty() || DIRS.contains(&path.as_str()))
            && item.path().canonicalize()? == item.path()
        {
            collect(dir, &path, files)?;
        }
    }
    Ok(())
}

fn listing(dir: &Path, current: &Text, p: &Project) -> Fallible<Value> {
    let mut files = BTreeSet::new();
    collect(dir, "", &mut files)?;
    for app in &p.system.apps {
        files.extend(app.sources.iter().filter(|n| allowed(n)).cloned());
    }
    let rows = files
        .into_iter()
        .map(|n| {
            json!({"path":n,"apps":declared(p,&n),
        "present":crate::inputs::local(dir,&n).is_ok()})
        })
        .collect::<Vec<_>>();
    Ok(json!({"revision":current.revision(),"files":rows}))
}

fn source(dir: &Path, name: &str) -> Fallible<String> {
    let path =
        crate::inputs::local(dir, name).map_err(|_| "SS033 missing or redirected source file")?;
    let mut data = Vec::new();
    fs::File::open(path)?
        .take(MAX_BYTES as u64 + 1)
        .read_to_end(&mut data)?;
    let contents = String::from_utf8(data).map_err(|_| "SS033 UTF-8 source required")?;
    validate(&contents)?;
    Ok(contents)
}

fn validate(s: &str) -> Fallible<()> {
    if s.len() > MAX_BYTES || s.contains('\0') {
        return Err("SS033 source must be text up to 2 MiB".into());
    }
    Ok(())
}

fn unchanged(dir: &Path, name: &str, digest: &str) -> Fallible<String> {
    let old = source(dir, name)?;
    if ss_verify::hash(old.as_bytes()) != digest {
        return Err("SS023 source changed on disk, reload first".into());
    }
    Ok(old)
}

fn response(dir: &Path, name: &str, revision: &str) -> Fallible<Value> {
    let raw = source(dir, name)?;
    Ok(json!({"revision":revision,"path":name,"text":raw,"digest":ss_verify::hash(raw.as_bytes())}))
}

pub(super) fn destination(dir: &Path, name: &str) -> Fallible<PathBuf> {
    if !allowed(name) {
        return Err("SS033 unsafe source destination".into());
    }
    let mut parent = dir.to_owned();
    let mut parts = name.split('/').peekable();
    while let Some(part) = parts.next() {
        if parts.peek().is_none() {
            break;
        }
        parent.push(part);
        if let Err(e) = fs::create_dir(&parent) {
            if e.kind() != ErrorKind::AlreadyExists {
                return Err(e.into());
            }
        }
        if !parent.is_dir() || parent.canonicalize()? != parent {
            return Err("SS033 redirected source directory".into());
        }
    }
    let path = dir.join(name);
    if !matches!(path.symlink_metadata(),Err(e) if e.kind()==ErrorKind::NotFound) {
        return Err("SS034 source destination already exists".into());
    }
    Ok(path)
}

fn plan(current: &Text, mut p: Project, req: &Request) -> Fallible<Text> {
    if !editable(&p, &req.path) {
        return Err("SS033 expected a portable .c, .rs or .h source inside the project".into());
    }
    match &req.edit {
        Edit::Create { app, text } => {
            validate(text)?;
            if let Some(owner) = app {
                if !ss_config::portable_source(&req.path) {
                    return Err(
                        "SS033 only C and Rust translation units belong in apps.sources".into(),
                    );
                }
                let a = p
                    .system
                    .apps
                    .iter_mut()
                    .find(|a| &a.name == owner)
                    .ok_or("SS033 unknown application")?;
                if !a.sources.contains(&req.path) {
                    a.sources.push(req.path.clone());
                }
            }
        }
        Edit::Save { text, .. } => validate(text)?,
        Edit::Rename { to, .. } => {
            if !editable(&p, to)
                || Path::new(to).extension() != Path::new(&req.path).extension()
                || req.path.eq_ignore_ascii_case(to)
                || !declared(&p, to).is_empty()
            {
                return Err("SS033 use an unused project path with the same extension".into());
            }
            for app in &mut p.system.apps {
                if app.drivers.iter().any(|d| d.sources.contains(&req.path)) {
                    return Err(
                        "SS033 driver package sources must be renamed in the original package"
                            .into(),
                    );
                }
                for n in &mut app.sources {
                    if n == &req.path {
                        *n = to.clone()
                    }
                }
            }
        }
    }
    editor::from_model(current, p)
}

fn backup(dir: &Path, name: &str, old: &str, to: &str) -> Fallible<PathBuf> {
    let folder = editor::backup_dir(dir)?;
    editor::synced(&folder.join("source.original"), old.as_bytes())?;
    editor::synced(
        &folder.join("source.json"),
        &serde_json::to_vec(&json!({
            "path":name,"to":to,"digest":ss_verify::hash(old.as_bytes())
        }))?,
    )?;
    Ok(folder)
}

fn apply(dir: &Path, current: &Text, p: Project, req: Request) -> Fallible<Value> {
    if req.revision != current.revision() {
        return Err("SS023 configuration changed on disk".into());
    }
    let draft = plan(current, p, &req)?;
    let name = &req.path;
    let mut original = None;
    let mut created = None;
    let target = match &req.edit {
        Edit::Create { text, .. } => {
            let file = destination(dir, name)?;
            editor::synced(&file, text.as_bytes())?;
            created = Some(file);
            name
        }
        Edit::Save { digest, text } => {
            let old = unchanged(dir, name, digest)?;
            if old != *text {
                let folder = backup(dir, name, &old, name)?;
                let temp = folder.join("source.next");
                editor::synced(&temp, text.as_bytes())?;
                unchanged(dir, name, digest)?;
                if Text::read(dir)?.revision() != req.revision {
                    return Err("SS023 configuration changed during save".into());
                }
                fs::rename(temp, dir.join(name))?;
                original = Some(folder);
            }
            name
        }
        Edit::Rename { digest, to } => {
            let old = unchanged(dir, name, digest)?;
            let file = destination(dir, to)?;
            original = Some(backup(dir, name, &old, to)?);
            // The new file is installed without overwriting an existing one.
            // Keep both names until every reference has been published.
            editor::synced(&file, old.as_bytes())?;
            created = Some(file);
            to
        }
    };
    let published = match editor::publish(dir, current, &draft) {
        Ok(data) => data,
        Err(error) => {
            // A failed configuration update can have raced an external save.
            // Remove only the untouched file we created and only if the old
            // configuration is still current. Preserve ambiguous copies.
            if let Some(path) = created {
                let expected = match &req.edit {
                    Edit::Create { text, .. } => ss_verify::hash(text.as_bytes()),
                    Edit::Rename { digest, .. } => digest.clone(),
                    _ => unreachable!(),
                };
                if Text::read(dir).is_ok_and(|t| t.revision() == req.revision)
                    && unchanged(dir, target, &expected).is_ok()
                {
                    fs::remove_file(path)
                        .map_err(|_| format!("SS024 {error}, extra copy at {target}"))?;
                } else {
                    return Err(format!("SS024 {error}, inspect additional file {target}").into());
                }
            }
            return Err(error);
        }
    };
    if let Edit::Rename { digest, .. } = &req.edit {
        if unchanged(dir, target, digest).is_err()
            || unchanged(dir, name, digest).is_err()
            || Text::read(dir)?.revision() != draft.revision()
            || fs::remove_file(dir.join(name)).is_err()
        {
            return Err(format!(
                "SS024 configuration published, both {name} and {target} retained for review"
            )
            .into());
        }
    }
    let mut result = response(dir, target, &draft.revision())?;
    result["source_backup"] = json!(original.as_deref().map(text));
    result["config_backup"] = published["backup"].clone();
    result["config_changed"] = json!(draft.revision() != req.revision);
    Ok(result)
}

pub(super) fn run(list: &[String]) -> Fallible<Value> {
    let args = Args::parse(list, &["--edit"], &["--read"], 0, 1)?;
    let dir = args.dir().canonicalize()?;
    if args.has("--edit") {
        if args.has("--read") {
            return Err("SS003 choose --edit or --read".into());
        }
        let mut raw = Vec::new();
        std::io::stdin()
            .take(4 * MAX_BYTES as u64 + 1)
            .read_to_end(&mut raw)?;
        if raw.len() > 4 * MAX_BYTES {
            return Err("SS022 oversized source request".into());
        }
        let req: Request =
            serde_json::from_slice(&raw).map_err(|e| format!("SS022 invalid source edit: {e}"))?;
        let _guard = output::lock(&dir)?;
        let current = Text::read(&dir)?;
        return apply(&dir, &current, current.project()?, req);
    }
    let _guard = output::inspect(&dir)?;
    let current = Text::read(&dir)?;
    let p = current.project()?;
    if let Some(name) = args.value("--read") {
        if !editable(&p, name) {
            return Err("SS033 source outside project editor scope".into());
        }
        response(&dir, name, &current.revision())
    } else {
        listing(&dir, &current, &p)
    }
}

/// Keep complete compiler output for diagnosis. Provide a clickable target
/// only for a source in this project, never an arbitrary path from stderr.
#[derive(Debug)]
pub(super) struct CompilerFailure {
    pub(super) detail: String,
    pub(super) location: Option<Value>,
}

impl std::fmt::Display for CompilerFailure {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.detail)
    }
}
impl std::error::Error for CompilerFailure {}

pub(super) fn compiler_failure(dir: &Path, p: &Project, detail: String) -> CompilerFailure {
    let root = format!("{}/", text(dir).replace('\\', "/"));
    let mut description = "";
    let mut location = None;
    for line in detail.lines() {
        let line = line.trim();
        if line.starts_with("error:") || line.starts_with("error[") {
            description = line;
            continue;
        }
        let (place, message) = if let Some(path) = line.strip_prefix("-->") {
            (path.trim(), description)
        } else if let Some(item) = line
            .split_once(": error: ")
            .or_else(|| line.split_once(": fatal error: "))
        {
            item
        } else {
            continue;
        };
        let path = place.replace('\\', "/");
        let Some(rel) = path
            .strip_prefix(&root)
            .or_else(|| path.strip_prefix("/project/"))
        else {
            continue;
        };
        let mut parts = rel.split(':');
        let file = parts.next().unwrap_or_default();
        let number = |s: &str| s.parse::<usize>().ok().filter(|n| *n > 0);
        let Some(row) = parts.next().and_then(number) else {
            continue;
        };
        let col = parts.next().and_then(number).unwrap_or(1);
        if editable(p, file) && crate::inputs::local(dir, file).is_ok() {
            location = Some(json!({"code":"SS503","file":file,"line":row,"column":col,
                "field":"source","message":message}));
            break;
        }
    }
    CompilerFailure { detail, location }
}
