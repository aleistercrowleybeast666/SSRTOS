//! The installed bundle is a strict subset of one kit. The SHA-256 inventory
//! pins copies and detects drift. It is not an assertion of publisher identity.
use crate::{
    build::text,
    editor,
    inputs::{self, Digests},
    Fallible,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::BTreeSet,
    fs,
    path::{Component, Path, PathBuf},
};

pub(super) const META: &str = "project-sdk.json";
pub(super) const LOCK: &str = "ssrtos.lock";
const REQUIRED: &[&str] = &[
    "Cargo.toml",
    "Cargo.lock",
    "LICENSE",
    "THIRD_PARTY.md",
    "arch/arm/entry.S",
    "dist/ss.exe",
    "dist/ss-verify.exe",
    "tools/config/src/lib.rs",
    "tools/cli/src/main.rs",
    "tools/verify/src/main.rs",
    "tools/stm32/main.py",
    "proof/lean-toolchain",
    "tools/profiles/protected-v1.toml",
    "sdk/c/include/ss_driver.h",
    "sdk/rust/src/lib.rs",
    "platform/stm32/vendor.toml",
    "notices/rust/licenses/MIT.txt",
    "docs/dependencies.json",
    ".cargo/config.toml",
    "tests/hardware/runner.py",
    "examples/minimal/system.toml",
    "examples/protected_app/system.toml",
];
pub(super) const VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Debug)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Layout {
    Embedded,
    Shared,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct Pin {
    pub schema: u32,
    pub layout: Layout,
    pub release: String,
    pub version: String,
    pub origin: String,
    pub snapshot: String,
}

fn digest(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit())
}
fn token(part: &str) -> bool {
    (1..=96).contains(&part.len())
        && part
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'_' | b'+'))
}
pub(super) fn valid_path(name: &str) -> bool {
    let path = Path::new(name);
    !name.is_empty()
        && name.len() <= 420
        && !name.contains(['\\', ':', '*', '?', '"', '<', '>', '|'])
        && !name.chars().any(char::is_control)
        && name.split('/').all(|p| {
            ss_config::portable_component(p)
                && !matches!(p, "." | "..")
                && !p.eq_ignore_ascii_case(".git")
                && !p.eq_ignore_ascii_case(".ss")
        })
        && path.components().all(|c| matches!(c, Component::Normal(_)))
}

impl Pin {
    fn validate(&self) -> Fallible<()> {
        if self.schema != 1
            || !digest(&self.snapshot)
            || [&self.release, &self.version, &self.origin]
                .iter()
                .any(|s| !token(s))
        {
            return Err("SS641 malformed SDK identity".into());
        }
        Ok(())
    }
    pub fn read(dir: &Path) -> Fallible<Option<Self>> {
        let path = dir.join(LOCK);
        if !path.try_exists()? {
            if path.symlink_metadata().is_ok() || dir.join("ssrtos").join(META).try_exists()? {
                return Err("SS641 missing or redirected ssrtos.lock. Restore the matching lock before using the project".into());
            }
            return Ok(None);
        }
        if path.metadata()?.len() > 8192 {
            return Err("SS641 oversized SDK lock".into());
        }
        let pin: Self = serde_json::from_slice(&fs::read(inputs::local(dir, LOCK)?)?)
            .map_err(|_| "SS641 invalid ssrtos.lock")?;
        pin.validate()?;
        Ok(Some(pin))
    }
    pub fn write(&self, dir: &Path) -> Fallible<()> {
        self.validate()?;
        editor::synced(
            &dir.join(LOCK),
            format!("{}\n", serde_json::to_string_pretty(self)?).as_bytes(),
        )
    }
    pub fn workspace(root: &Path) -> Fallible<Self> {
        let mut fields = Digests::new();
        for key in [
            "Cargo.lock",
            "Cargo.toml",
            "tools/profiles/protected-v1.toml",
            "platform/stm32/vendor.toml",
        ] {
            fields.insert(key.to_string(), inputs::sha(&root.join(key))?);
        }
        Ok(Self {
            layout: Layout::Shared,
            schema: 1,
            release: "development".into(),
            version: VERSION.into(),
            origin: "workspace".into(),
            snapshot: ss_verify::hash(&serde_json::to_vec(&fields)?),
        })
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Map {
    schema: u32,
    release: String,
    version: String,
    origin: String,
    files: Digests,
}

pub(super) struct Pack {
    pub root: PathBuf,
    pub files: Digests,
    pub pin: Pin,
    raw: Vec<u8>,
}
impl Pack {
    pub fn read(root: &Path, layout: Layout) -> Fallible<Self> {
        let root = root.canonicalize().map_err(|_| "SS641 SDK root missing")?;
        let meta = inputs::local(&root, META)
            .map_err(|_| "SS641 missing or redirected project-sdk.json")?;
        if fs::metadata(&meta)?.len() > 4 * 1024 * 1024 {
            return Err("SS641 oversized SDK index".into());
        }
        let raw = fs::read(meta)?;
        let m: Map = serde_json::from_slice(&raw).map_err(|_| "SS641 invalid SDK index")?;
        let pin = Pin {
            schema: m.schema,
            layout,
            release: m.release,
            version: m.version,
            origin: m.origin,
            snapshot: ss_verify::hash(&raw),
        };
        pin.validate()?;
        let mut seen = BTreeSet::new();
        if m.files.len() > 16384
            || REQUIRED.iter().any(|&n| !m.files.contains_key(n))
            || m.files.iter().any(|(n, v)| {
                !valid_path(n)
                    || !digest(v)
                    || n.eq_ignore_ascii_case(META)
                    || !seen.insert(n.to_lowercase())
            })
        {
            return Err(
                "SS641 invalid SDK files, path collision, or required input missing".into(),
            );
        }
        Ok(Self {
            root,
            files: m.files,
            pin,
            raw,
        })
    }

    pub fn check_cli(&self) -> Fallible<()> {
        if self.pin.version != VERSION
            || inputs::sha(&std::env::current_exe()?)? != self.files["dist/ss.exe"]
        {
            return Err("SS642 CLI version differs from the selected SDK. Use its dist/ss.exe or the pinned project launcher".into());
        }
        Ok(())
    }
    pub fn summary(&self) -> Value {
        json!({"sdk":text(&self.root),"identity":self.pin,"files":self.files.len()})
    }
    fn read_file(&self, key: &str) -> Fallible<Vec<u8>> {
        let path = inputs::local(&self.root, key)?;
        if fs::metadata(&path)?.len() > 192 * 1024 * 1024 {
            return Err(format!("SS641 oversized SDK file {key}").into());
        }
        let data = fs::read(path)?;
        if ss_verify::hash(&data) != self.files[key] {
            return Err(format!("SS643 SDK input changed: {key}").into());
        }
        Ok(data)
    }
    pub fn copy(&self, dir: &Path) -> Fallible<()> {
        fs::create_dir(dir)?;
        for name in self.files.keys() {
            let data = self.read_file(name)?;
            let dest = dir.join(name);
            fs::create_dir_all(dest.parent().ok_or("SS641 SDK file has no directory")?)?;
            use std::io::Write;
            // Only the new staging directory is writable. Keep the durable
            // manifest last and never truncate an existing user file.
            fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&dest)?
                .write_all(&data)?;
        }
        editor::synced(&dir.join(META), &self.raw)?;
        Ok(())
    }
    pub fn changes(&self, extras: bool) -> Fallible<Vec<String>> {
        let mut changed = BTreeSet::new();
        for name in self.files.keys() {
            if self.read_file(name).is_err() {
                changed.insert(name.clone());
            }
        }
        if extras {
            self.unknown(&self.root, &mut changed)?;
        }
        Ok(changed.into_iter().collect())
    }
    fn unknown(&self, dir: &Path, changed: &mut BTreeSet<String>) -> Fallible<()> {
        for f in fs::read_dir(dir)? {
            let item = f?;
            let file = item.path();
            let name = inputs::relative(&self.root, &file)?;
            if !valid_path(&name)
                || file.symlink_metadata()?.is_symlink()
                || file.canonicalize()? != file
            {
                return Err("SS643 untracked or redirected SDK path".into());
            }
            if item.file_type()?.is_dir() {
                if !matches!(name.as_str(), "target" | "proof/.lake")
                    && item.file_name() != "__pycache__"
                {
                    self.unknown(&file, changed)?;
                }
            } else if name != META && !self.files.contains_key(&name) {
                changed.insert(name);
            }
        }
        Ok(())
    }
}
