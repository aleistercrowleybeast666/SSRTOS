//! Only the compiled allowlist can be downloaded or unpacked. No workspace
//! scripts, shell strings, arbitrary URLs or unchecked local archives.
use super::{fs, json, root, text, Args, Command, Fallible, Path, PathBuf, Tool, Value, TOOLS};
use sha2::{Digest, Sha256};
use std::{io::Read, process::Stdio};

const TARGETS: &[&str] = &[
    "thumbv6m-none-eabi",
    "thumbv7m-none-eabi",
    "thumbv7em-none-eabi",
    "thumbv7em-none-eabihf",
    "thumbv8m.base-none-eabi",
    "thumbv8m.main-none-eabihf",
];

struct Staging(PathBuf);
impl Drop for Staging {
    fn drop(&mut self) {
        // Only the new private staging tree, never a prior tool installation.
        let _ = fs::remove_dir_all(&self.0);
    }
}
fn hash(path: &Path) -> Fallible<String> {
    let mut reader = fs::File::open(path)?;
    let mut h = Sha256::new();
    let mut buf = [0u8; 65536];
    loop {
        let n = reader.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(format!("{:x}", h.finalize()))
}

fn system(name: &str) -> Fallible<Command> {
    let exe = super::absolute_env("SystemRoot")
        .ok_or("SS651 expected SystemRoot")?
        .join("System32")
        .join(name);
    if !exe.is_file() {
        return Err(format!("SS651 requires a recent Windows {name}").into());
    }
    Ok(Command::new(exe))
}

fn checked(command: &mut Command, task: &str) -> Fallible<Vec<u8>> {
    let output = command.stdin(Stdio::null()).output()?;
    if !output.status.success() {
        let err = String::from_utf8_lossy(&output.stderr);
        return Err(format!(
            "SS651 {task}: {}",
            err.lines().rev().take(4).collect::<Vec<_>>().join(" ")
        )
        .into());
    }
    Ok(output.stdout)
}

fn check_paths(entries: &[u8]) -> Fallible<()> {
    let mut names = std::collections::BTreeSet::new();
    // Windows tar prints names in the current code page. Check structural
    // ASCII bytes without decoding Cyrillic target scripts or changing them.
    for row in entries.split(|b| *b == b'\n') {
        let name = row.strip_suffix(b"\r").unwrap_or(row);
        if matches!(name, b"" | b"." | b"./") {
            continue;
        }
        let trimmed = name.strip_suffix(b"/").unwrap_or(name);
        let n = trimmed.strip_prefix(b"./").unwrap_or(trimmed);
        if n.is_empty()
            || n.iter()
                .any(|b| b.is_ascii_control() || matches!(*b, b'\\' | b':'))
            || n.split(|b| *b == b'/')
                .any(|part| part.is_empty() || part.ends_with(b".") || part.ends_with(b" "))
            || !names.insert(n.to_ascii_lowercase())
        {
            return Err(format!(
                "SS651 unexpected archive entry {:?}",
                String::from_utf8_lossy(n)
            )
            .into());
        }
    }
    if names.is_empty() {
        return Err("SS651 empty tool package".into());
    }
    Ok(())
}

fn extract(file: &Path, stage: &Path) -> Fallible<()> {
    let entries = checked(
        system("tar.exe")?.arg("-tf").arg(file),
        "list pinned package (check Windows tar format support)",
    )?;
    check_paths(&entries)?;
    checked(
        system("tar.exe")?.arg("-xf").arg(file).arg("-C").arg(stage),
        "unpack pinned package",
    )?;
    Ok(())
}

fn rust(file: &Path, stage: &Path) -> Fallible<()> {
    let mut setup = Command::new(file);
    setup
        .current_dir(stage)
        .env("RUSTUP_HOME", stage.join("rustup"))
        .env("CARGO_HOME", stage.join("cargo"))
        .env_remove("RUSTUP_DIST_SERVER")
        .env_remove("RUSTUP_UPDATE_ROOT")
        .env_remove("RUSTUP_TOOLCHAIN")
        .env("RUSTUP_INIT_SKIP_PATH_CHECK", "yes")
        .args([
            "-y",
            "--no-modify-path",
            "--profile",
            "minimal",
            "--default-toolchain",
            "1.90.0-x86_64-pc-windows-gnu",
        ]);
    for target in TARGETS {
        setup.args(["--target", target]);
    }
    checked(&mut setup, "install local Rust and target libraries")?;
    Ok(())
}

fn install(tool: &Tool, destination: &Path, archive: Option<&Path>) -> Fallible<PathBuf> {
    let parent = destination.parent().ok_or("SS651 bad install folder")?;
    fs::create_dir_all(parent)?;
    let folder = parent.join(format!(".{}-{}-install", tool.name, std::process::id()));
    fs::create_dir(&folder)?;
    let work = Staging(folder);
    let file = work.0.join(if tool.name == "rust" {
        "rustup-init.exe"
    } else {
        "download.pkg"
    });
    if let Some(source) = archive {
        fs::copy(source, &file)?;
    } else {
        checked(
            system("curl.exe")?
                .args([
                    "--disable",
                    "--fail",
                    "--location",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "--silent",
                    "--show-error",
                    "--max-time",
                    "1200",
                    "--retry",
                    "1",
                    "--output",
                ])
                .arg(&file)
                .arg(tool.url),
            "download component",
        )?;
    }
    if hash(&file)? != tool.digest {
        return Err("SS651 package SHA-256 mismatch; nothing installed".into());
    }
    let dest = work.0.join("unpacked");
    fs::create_dir(&dest)?;
    if tool.name == "rust" {
        rust(&file, &dest)?
    } else {
        extract(&file, &dest)?
    }
    let bin = tool
        .bin(&dest)
        .ok_or("SS651 expected executables not present")?;
    let relative = bin.strip_prefix(&dest)?;
    let physical = bin.canonicalize()?;
    if !physical.starts_with(dest.canonicalize()?) {
        return Err("SS651 package escaped install directory".into());
    }
    if destination.try_exists()? {
        return Err("SS651 install destination already exists".into());
    }
    fs::rename(&dest, destination)?;
    Ok(destination.join(relative))
}

pub(super) fn run(args: &Args) -> Fallible<Value> {
    let tool = TOOLS
        .iter()
        .find(|t| t.name == args.words[0])
        .ok_or("SS650 unknown toolchain component")?;
    let destination = tool.managed(&root()?);
    let archive = args
        .value("--archive")
        .map(|s| Path::new(s).canonicalize())
        .transpose()?;
    if archive.as_deref().is_some_and(|p| !p.is_file()) {
        return Err("SS650 choose a local package file".into());
    }
    let mut plan = json!({"component":tool.name,"package":tool.directory,"source":tool.url,"sha256":tool.digest,
        "provenance":tool.origin,"destination":text(&destination),"occupied":destination.try_exists()?,
        "local_archive":archive.as_deref().map(text),"downloads":archive.is_none()||tool.name=="rust",
        "additional_targets":if tool.name=="rust"{TARGETS}else{&[]},
        "system_path_changed":false,"applied":false});
    let digest = ss_verify::hash(&serde_json::to_vec(&plan)?);
    plan["review"] = json!(digest);
    if args.has("--apply") {
        if args.value("--review") != Some(&digest) {
            return Err(
                "SS650 review the current toolchain installation plan before applying".into(),
            );
        }
        if !cfg!(windows) || plan["occupied"] != false {
            return Err("SS650 installation requires Windows and a new destination".into());
        }
        let bin = install(tool, &destination, archive.as_deref())?;
        plan["bin"] = json!(text(&bin));
        plan["applied"] = true.into();
    } else if args.has("--review") {
        return Err("SS003 --review requires --apply".into());
    }
    Ok(plan)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn archive_members_must_be_distinct_relative_paths() {
        check_paths(b"./\n./p/bin/a.exe\n./p/dir/\n./p/dir/\xa7\xdc1879.cfg\r\n").unwrap();
        for s in [
            "",
            "../a",
            "x/../a",
            "x/./z",
            "a//b",
            "b. /c",
            r"D:\tools",
            "/tmp",
            r"a\..\b",
            "a/b:a",
            "a\nA",
            "a\n./a",
        ] {
            assert!(check_paths(s.as_bytes()).is_err(), "{s}");
        }
    }
}
