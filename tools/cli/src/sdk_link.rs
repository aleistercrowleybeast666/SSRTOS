//! Explicit local SDK selection. No downloads, background upgrades or silent
//! fallback from a damaged embedded project to the developer's checkout.
mod bundle;
mod history;
mod library;
use crate::{args::Args, build::text, editor, inputs, output, Fallible};
use bundle::{Layout, Pack, Pin, META};
use serde_json::{json, Value};
use std::{
    env, fs,
    path::{Path, PathBuf},
    process::Command,
};

fn path(dir: &Path) -> Fallible<PathBuf> {
    let source = dir.join("ssrtos");
    if source.canonicalize().ok().as_deref() != Some(source.as_path()) || !source.is_dir() {
        return Err("SS641 restore the project's pinned ssrtos/ directory".into());
    }
    Ok(source)
}

fn installed(root: &Path) -> Fallible<Pin> {
    if root.join(META).try_exists()? {
        Ok(Pack::read(root, Layout::Shared)?.pin)
    } else {
        Pin::workspace(root)
    }
}

fn choose(root: &Path, dir: &Path, pin: &Pin) -> Fallible<PathBuf> {
    if pin.layout == Layout::Embedded {
        return path(dir);
    }
    if dir.join("ssrtos").join(META).try_exists()? {
        return Err("SS641 shared project also contains an embedded SDK".into());
    }
    if installed(root).is_ok_and(|p| p == *pin) {
        return Ok(root.to_owned());
    }
    if let Some(candidate) = library::lookup(pin)? {
        return Ok(candidate);
    }
    Err(
        "SS642 matching shared SDK not found. Register the matching SDK or explicitly upgrade"
            .into(),
    )
}

pub(crate) fn resolve(root: &Path, dir: &Path) -> Fallible<PathBuf> {
    let Some(pin) = Pin::read(dir)? else {
        return Ok(root.to_owned());
    };
    let selected = choose(root, dir, &pin)?;
    if pin.origin != "workspace" || pin.layout == Layout::Embedded {
        let pack = Pack::read(&selected, pin.layout)?;
        if pack.pin != pin {
            return Err("SS642 SDK snapshot differs from ssrtos.lock".into());
        }
        pack.check_cli()?;
        for (name, expected) in &pack.files {
            // These files are compiled into the host tools. An edit to a
            // runtime driver is different: include it in the impact analysis.
            if (name.starts_with("platform/") && name.ends_with(".toml")
                || [
                    "tools/cli/src/",
                    "tools/verify/src/",
                    "tools/config/src/",
                    "tools/profiles/",
                ]
                .iter()
                .any(|prefix| name.starts_with(prefix)))
                && inputs::sha(&inputs::local(&selected, name)?)? != *expected
            {
                return Err(format!("SS646 changed generator input {name}. Rebuild the host tools and create a matching SDK before generating firmware").into());
            }
        }
        for name in [
            "dist/ss.exe",
            "dist/ss-verify.exe",
            "Cargo.lock",
            ".cargo/config.toml",
        ] {
            if inputs::sha(&inputs::local(&selected, name)?)? != pack.files[name] {
                return Err(
                    format!("SS643 pinned tool or dependency input changed: {name}").into(),
                );
            }
        }
    }
    Ok(selected)
}

pub(crate) fn status(root: &Path, dir: &Path) -> Fallible<Value> {
    let Some(pin) = Pin::read(dir)? else {
        return Ok(
            json!({"layout":"legacy","status":"UNPINNED","sdk":text(root),"evidence_reuse":"check artifact only"}),
        );
    };
    let selected = choose(root, dir, &pin)?;
    let mut result = json!({"layout":pin.layout,"sdk":text(&selected),"pin":pin,
        "status":"DEVELOPMENT","evidence_reuse":"development workspace, check artifact only"});
    if pin.origin != "workspace" || pin.layout == Layout::Embedded {
        let pack = Pack::read(&selected, pin.layout)?;
        if pack.pin != pin {
            return Err("SS642 SDK inventory and lock do not match".into());
        }
        let changes = pack.changes(pin.layout == Layout::Embedded)?;
        let compatible = pack.check_cli().is_ok();
        result["status"] = json!(if changes.is_empty() {
            "MATCH"
        } else {
            "MODIFIED"
        });
        result["compatible_cli"] = json!(compatible);
        result["evidence_reuse"] = json!(if changes.is_empty() && compatible {
            "check configuration, build and deployment evidence separately"
        } else {
            "upstream evidence invalidated, rerun impact and verification"
        });
        result["files"] = json!(pack.files.len());
        result["changes"] = json!(changes);
    }
    result["rollback"] = json!(history::previous(dir)?);
    Ok(result)
}

pub(crate) struct Selection {
    shared: bool,
    pack: Option<Pack>,
    pin: Pin,
}
impl Selection {
    pub fn new(root: &Path, args: &Args) -> Fallible<Self> {
        if args.has("--shared-sdk") && args.has("--embed-sdk") {
            return Err("SS003 choose one SDK layout".into());
        }
        let shared = if args.has("--embed-sdk") {
            false
        } else if args.has("--shared-sdk") {
            true
        } else {
            match env::var("SSRTOS_PROJECT_MODE").as_deref() {
                Ok("shared") => true,
                Ok("embedded") | Err(_) => false,
                _ => return Err("SS003 SSRTOS_PROJECT_MODE must be shared or embedded".into()),
            }
        };
        let layout = if shared {
            Layout::Shared
        } else {
            Layout::Embedded
        };
        let pack = if root.join(META).try_exists()? {
            let value = Pack::read(root, layout)?;
            value.check_cli()?;
            Some(value)
        } else {
            None
        };
        let pin = match &pack {
            Some(v) => v.pin.clone(),
            None => Pin::workspace(root)?,
        };
        Ok(Self { shared, pack, pin })
    }
    pub fn describe(&self) -> Value {
        json!({"layout":if self.shared{"shared"}else{"embedded"},"release":self.pin.release,
               "version":self.pin.version,"origin":self.pin.origin,"source":self.pin.snapshot,
               "files":self.pack.as_ref().map(|p|p.files.len())})
    }
    pub fn materialize(&self, root: &Path, dir: &Path) -> Fallible<Value> {
        let pin = if self.shared {
            self.pin.clone()
        } else {
            let dest = dir.join("ssrtos");
            match &self.pack {
                Some(sdk) => {
                    sdk.copy(&dest)?;
                    sdk.pin.clone()
                }
                None => {
                    let helper = root.join("scripts/sdk_bundle.py");
                    if !helper.is_file()
                        || !(root.join(".git").exists()
                            || root.join("_release/manifest.json").is_file())
                    {
                        return Err("SS640 no packaged SDK or development checkout. Install a Windows SDK, or choose --shared-sdk".into());
                    }
                    let result = Command::new("python")
                        .args(["-I", "-B", "-X", "utf8"])
                        .arg(helper)
                        .arg("--out")
                        .arg(&dest)
                        .arg("--cli")
                        .arg(env::current_exe()?)
                        .current_dir(root)
                        .output()?;
                    if !result.status.success() {
                        let stderr = String::from_utf8_lossy(&result.stderr);
                        return Err(format!("SS640 offline development SDK preparation failed: {}. Check cargo fetch --locked, matching ss-verify and rust-docs, or use --shared-sdk",
                           stderr.lines().last().unwrap_or("unknown error")).into());
                    }
                    Pack::read(&dest, Layout::Embedded)?.pin
                }
            }
        };
        pin.write(dir)?;
        if !self.shared {
            editor::synced(
                &dir.join("ss.cmd"),
                include_bytes!("sdk_link/launcher.cmd.in"),
            )?;
        }
        editor::synced(
            &dir.join(".gitignore"),
            include_bytes!("sdk_link/ignore.in"),
        )?;
        editor::synced(
            &dir.join(".gitattributes"),
            include_bytes!("sdk_link/attributes.in"),
        )?;
        Ok(json!(pin))
    }
}

pub(crate) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let (command, rest) = list.split_first().ok_or("SS003 choose an SDK operation")?;
    match command.as_str() {
        "list" | "register" | "remove" => library::run(root, command, rest),
        "status" => {
            let args = Args::parse(rest, &[], &[], 0, 1)?;
            let dir = args.dir().canonicalize()?;
            if !dir.join("system.toml").is_file() {
                return Err("SS013 expected a project".into());
            }
            status(root, &dir)
        }
        "upgrade" | "rollback" => history::run(root, command, rest),
        _ => Err("SS003 invalid SDK operation".into()),
    }
}
