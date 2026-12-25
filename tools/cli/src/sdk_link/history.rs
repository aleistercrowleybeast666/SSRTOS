//! Revisions live under an SDK-owned folder. Rollback is a new transaction,
//! not an in-place overwrite or a copy over the current SDK.
use super::{
    bundle::LOCK, choose, env, fs, json, output, Args, Fallible, Layout, Pack, Path, PathBuf, Pin,
    Value,
};
use crate::editor::Text;
use std::{
    collections::BTreeSet,
    time::{SystemTime, UNIX_EPOCH},
};
fn base(dir: &Path) -> Fallible<PathBuf> {
    let folder = dir.join(".ss/sdk-history");
    if folder.try_exists()? && folder.canonicalize()? != folder {
        return Err("SS645 redirected SDK history".into());
    }
    Ok(folder)
}
fn token(entry: &str) -> bool {
    entry.len() == 20 && entry.bytes().all(|b| b.is_ascii_digit())
}
pub(super) fn previous(dir: &Path) -> Fallible<Vec<Value>> {
    let folder = base(dir)?;
    let mut history = vec![];
    if folder.try_exists()? {
        for item in fs::read_dir(&folder)? {
            let item = item?;
            let Some(name) = item.file_name().to_str().map(str::to_owned) else {
                continue;
            };
            if !token(&name) || !item.file_type()?.is_dir() {
                continue;
            }
            let saved = folder.join(&name);
            if saved.canonicalize()? != saved {
                return Err("SS645 redirected SDK revision".into());
            }
            if let Some(pin) = Pin::read(&saved)? {
                history.push(json!({"entry":name,"pin":pin}));
            }
        }
    }
    history.sort_by(|a, b| b["entry"].as_str().cmp(&a["entry"].as_str()));
    Ok(history)
}
fn paths(pack: Option<&Pack>, next: &Pack) -> Value {
    let Some(old) = pack else {
        return json!({"scope":"development workspace","recheck":"all"});
    };
    let names: BTreeSet<_> = old.files.keys().chain(next.files.keys()).collect();
    let diff: Vec<_> = names
        .into_iter()
        .filter(|n| old.files.get(*n) != next.files.get(*n))
        .collect();
    json!({"changed_files":diff,"recheck":"impact, build and verification"})
}
fn exchange(dir: &Path, stage: &Path, history: &Path, layout: Layout) -> Fallible<()> {
    let mut steps = vec![];
    for (a, b) in [(dir, history), (stage, dir)] {
        if layout == Layout::Embedded {
            steps.push((a.join("ssrtos"), b.join("ssrtos")));
        }
        steps.push((a.join(LOCK), b.join(LOCK)));
    }
    for (i, (from, to)) in steps.iter().enumerate() {
        let result = if to.symlink_metadata().is_ok() {
            Err(std::io::Error::from(std::io::ErrorKind::AlreadyExists))
        } else {
            fs::rename(from, to)
        };
        if let Err(e) = result {
            for (before, after) in steps[..i].iter().rev() {
                if before.symlink_metadata().is_ok() || fs::rename(after, before).is_err() {
                    return Err("SS645 partial rotation. Preserve .ss/sdk-history and restore the saved pair".into());
                }
            }
            return Err(format!("SS645 SDK rotation cancelled: {e}. Close open files and retry from an installed CLI").into());
        }
    }
    Ok(())
}
pub(super) fn run(root: &Path, command: &str, list: &[String]) -> Fallible<Value> {
    let back = command == "rollback";
    let source = if back { "--entry" } else { "--from" };
    let args = Args::parse(list, &["--apply"], &[source, "--review"], 0, 1)?;
    let apply = args.has("--apply");
    if apply != args.has("--review") {
        return Err("SS003 preview then apply with --review <digest>".into());
    }
    let dir = args.dir().canonicalize()?;
    let _lock = if apply {
        Some(output::lock(&dir)?)
    } else {
        None
    };
    let pair = Text::read(&dir)?;
    let pin = Pin::read(&dir)?.ok_or("SS645 only version-locked projects support SDK rotation")?;
    let embedded = pin.layout == Layout::Embedded;
    let current = if pin.origin == "workspace" && !embedded {
        None
    } else {
        let folder = choose(root, &dir, &pin)?;
        let old = Pack::read(&folder, pin.layout)?;
        if old.pin != pin {
            return Err("SS642 old SDK index differs from project lock".into());
        }
        Some(old)
    };
    let candidate = if back {
        let id = match args.value(source) {
            Some(id) if token(id) => id.to_string(),
            None => previous(&dir)?
                .first()
                .and_then(|m| m["entry"].as_str())
                .ok_or("SS645 no SDK history")?
                .to_string(),
            _ => return Err("SS645 invalid history entry".into()),
        };
        let archived = base(&dir)?.join(id);
        if archived.canonicalize()? != archived {
            return Err("SS645 invalid history location".into());
        }
        let expected = Pin::read(&archived)?.ok_or("SS645 missing SDK revision")?;
        if expected.layout != pin.layout {
            return Err("SS645 incompatible layout".into());
        }
        let target = choose(root, &archived, &expected)?;
        if super::installed(&target)?.snapshot != expected.snapshot {
            return Err("SS645 archived SDK changed".into());
        }
        target
    } else {
        args.value(source)
            .map(PathBuf::from)
            .unwrap_or_else(|| root.to_owned())
            .canonicalize()?
    };
    let incoming = Pack::read(&candidate, pin.layout)?;
    if incoming.pin == pin {
        return Err("SS645 already using that SDK revision".into());
    }
    if !embedded {
        choose(root, &dir, &incoming.pin)?;
    }
    if !incoming.changes(back && embedded)?.is_empty() {
        return Err("SS643 proposed SDK differs from its inventory".into());
    }
    let modified = match &current {
        Some(v) => v.changes(embedded)?,
        None => vec![],
    };
    let delta = paths(current.as_ref(), &incoming);
    let review = ss_verify::hash(&serde_json::to_vec(&json!([
        command,
        dir,
        pair.revision(),
        pin,
        incoming.pin,
        delta,
        modified
    ]))?);
    let mut result = json!({"operation":command,"from":pin,"to":incoming.pin,"comparison":delta,
       "review":review,"modified":modified,"can_apply":modified.is_empty(),"applied":false,
       "after":"Use the new pinned CLI. Rebuild and verify before reusing any evidence."});
    if !apply {
        return Ok(result);
    }
    if args.value("--review") != Some(review.as_str()) {
        return Err("SS617 changed SDK proposal, review again".into());
    }
    if !modified.is_empty() {
        return Err(
            "SS643 local SDK edits preserved. Save or reconcile changes before switching revisions"
                .into(),
        );
    }
    if embedded
        && env::current_exe()?
            .canonicalize()?
            .starts_with(dir.join("ssrtos"))
    {
        return Err("SS645 use an installed CLI outside the SDK being upgraded".into());
    }
    let dir_history = base(&dir)?;
    fs::create_dir_all(&dir_history)?;
    let id = format!(
        "{:020}",
        SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos()
    );
    let stage = dir_history.join(format!(".incoming-{id}"));
    let archived = dir_history.join(&id);
    fs::create_dir(&stage)?;
    if embedded {
        incoming.copy(&stage.join("ssrtos"))?
    }
    incoming.pin.write(&stage)?;
    let unchanged = if let Some(old) = &current {
        old.changes(embedded)?.is_empty() && Pack::read(&old.root, pin.layout)?.pin == pin
    } else {
        true
    };
    if !unchanged
        || Pin::read(&dir)?.as_ref() != Some(&pin)
        || pair.revision() != Text::read(&dir)?.revision()
    {
        return Err(
            "SS643 SDK or configuration edited during rotation. Existing files kept".into(),
        );
    }
    fs::create_dir(&archived)?;
    exchange(&dir, &stage, &archived, pin.layout)?;
    let _ = fs::remove_dir(&stage);
    result["applied"] = json!(true);
    result["saved_entry"] = json!(id);
    Ok(result)
}
