//! Serialize builds per project. Never mix an unsuccessful attempt with a
//! completed image. Only SDK-managed folders can be rotated or cleaned.
use crate::{build::text, Fallible};
use std::{
    fs,
    path::{Path, PathBuf},
};

const SIGNATURE: &str = "SSRTOS/1\n";
pub(super) const PROFILES: [&str; 5] =
    ["build", "protected-dev", "simulation", "generated", "port"];

pub(super) fn lock(dir: &Path) -> Fallible<fs::File> {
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
    file.try_lock()
        .map_err(|_| "SS510 another build or clean is in progress")?;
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
