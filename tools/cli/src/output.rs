//! Serialize builds per project. Never mix an unsuccessful attempt with a
//! completed image. Only SDK-managed folders can be rotated or cleaned.
use crate::{build::text, Fallible};
use std::{
    fs,
    path::{Path, PathBuf},
};

const SIGNATURE: &str = "SSRTOS/1\n";
pub(super) const PROFILES: [&str; 7] = [
    "build",
    "protected-dev",
    "simulation",
    "generated",
    "port",
    "realtime",
    "realtime-matrix",
];

fn lockfile(dir: &Path) -> Fallible<fs::File> {
    let parent = dir.join(".ss");
    fs::create_dir_all(&parent)?;
    if parent.canonicalize()? != parent {
        return Err("SS501 redirected output root".into());
    }
    let path = parent.join("builder.lock");
    if path.symlink_metadata().is_ok() && path.canonicalize()? != path {
        return Err("SS501 redirected build lock".into());
    }
    let file = fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(path)?;
    Ok(file)
}

/// Read-only evidence consumers coexist, while rotation and edits stay exclusive.
pub(super) fn inspect(dir: &Path) -> Fallible<fs::File> {
    let file = lockfile(dir)?;
    file.try_lock_shared()
        .map_err(|_| "SS510 project is being modified")?;
    Ok(file)
}
pub(super) fn lock(dir: &Path) -> Fallible<fs::File> {
    let file = lockfile(dir)?;
    file.try_lock().map_err(|_| "SS510 project is busy")?;
    Ok(file)
}

pub(super) fn managed(path: &Path) -> Fallible<bool> {
    if let Err(e) = path.symlink_metadata() {
        if e.kind() == std::io::ErrorKind::NotFound {
            return Ok(false);
        }
        return Err(e.into());
    }
    let marker = path.join(".generated");
    if path.canonicalize()? != path
        || !path.is_dir()
        || marker.canonicalize().ok().as_deref() != Some(&marker)
        || fs::read_to_string(&marker).ok().as_deref() != Some(SIGNATURE)
    {
        return Err(format!(
            "SS501 refusing unmanaged or redirected directory {}",
            text(path)
        )
        .into());
    }
    Ok(true)
}
pub(super) fn prepare(dir: &Path, name: &str) -> Fallible<(PathBuf, PathBuf)> {
    let parent = dir.join(".ss");
    let destination = parent.join(name);
    let pending = parent.join(format!("{name}.pending"));
    let prior = parent.join(format!("{name}.previous"));
    let had = managed(&destination)?;
    if managed(&prior)? && !had {
        fs::rename(&prior, &destination)?;
    }
    if managed(&pending)? {
        fs::remove_dir_all(&pending)?;
    }
    fs::create_dir(&pending)?;
    fs::write(pending.join(".generated"), SIGNATURE)?;
    Ok((pending, destination))
}
pub(super) fn publish(pending: &Path, destination: &Path) -> Fallible<()> {
    let prior = destination.with_extension("previous");
    if !managed(pending)? {
        return Err("SS501 incomplete working directory".into());
    }
    let had = managed(destination)?;
    if managed(&prior)? {
        fs::remove_dir_all(&prior)?;
    }
    if had {
        fs::rename(destination, &prior)?;
    }
    if let Err(error) = fs::rename(pending, destination) {
        if had {
            fs::rename(&prior, destination)?;
        }
        return Err(error.into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn allow_concurrent_readers_but_exclude_publication() {
        let path = std::env::temp_dir().join(format!("ss-lock-test-{}", std::process::id()));
        fs::create_dir(&path).unwrap();
        let dir = path.canonicalize().unwrap();
        let first = inspect(&dir).unwrap();
        let second = inspect(&dir).unwrap();
        assert!(lock(&dir).is_err());
        drop(first);
        assert!(lock(&dir).is_err());
        drop(second);
        let writer = lock(&dir).unwrap();
        assert!(inspect(&dir).is_err());
        assert!(lock(&dir).is_err());
        drop(writer);
        fs::remove_file(dir.join(".ss/builder.lock")).unwrap();
        fs::remove_dir(dir.join(".ss")).unwrap();
        fs::remove_dir(dir).unwrap();
    }
}
