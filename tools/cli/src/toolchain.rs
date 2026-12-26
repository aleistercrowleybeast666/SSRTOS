//! Process-local lookup shared by the embedded CLI, desktop app and VS Code.
mod install;
use crate::{args::Args, build::text, Fallible};
use serde_json::{json, Value};
use std::{
    env, fs,
    path::{Path, PathBuf},
    process::Command,
};

struct Tool {
    name: &'static str,
    executables: &'static [&'static str],
    purpose: &'static str,
    directory: &'static str,
    url: &'static str,
    digest: &'static str,
    origin: &'static str,
    legacy: &'static str,
}
const TOOLS: &[Tool] = &[
    Tool {
        name:"rust", executables:&["rustc","cargo"], purpose:"build", directory:"Rust-1.90.0",
        url:"https://static.rust-lang.org/rustup/archive/1.28.2/x86_64-pc-windows-gnu/rustup-init.exe",
        digest:"ccbfd951d8024856043b3a0c3903a59f39937bce8d3074768b0d3da55f21e817",
        origin:"rustup-init published SHA-256; rustup downloads pinned Rust and targets",legacy:"Rust/cargo/bin"
    },
    Tool {
        name:"arm", executables:&["arm-none-eabi-gcc","arm-none-eabi-ld","arm-none-eabi-as","arm-none-eabi-objcopy","arm-none-eabi-nm","arm-none-eabi-size","arm-none-eabi-objdump"],
        purpose:"build",directory:"ArmGNU-14.3.Rel1",
        url:"https://developer.arm.com/-/media/Files/downloads/gnu/14.3.rel1/binrel/arm-gnu-toolchain-14.3.rel1-mingw-w64-i686-arm-none-eabi.zip",
        digest:"836ebe51fd71b6542dd7884c8fb2011192464b16c28e4b38fddc9350daba5ee8",
        origin:"Arm .sha256asc",legacy:"ArmGNU/14.3-rel1/bin"
    },
    Tool {
        name:"lean", executables:&["lean","lake"], purpose:"Protected",directory:"Lean-4.19.0",
        url:"https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-windows.tar.zst",
        digest:"cf2eab6eb2a688d07bacdfa7fb60751d93f959aca04865ee5656523f6e885c8b",
        origin:"locally pinned archive, no upstream SHA-256 on file",legacy:"Lean/4.19.0/bin"
    },
    Tool {
        name:"python", executables:&["python"], purpose:"STM32 import",directory:"Python-3.13.12",
        url:"https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip",
        digest:"76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0",
        origin:"Python Software Foundation release SHA-256",legacy:"Python/cpython-3.12-windows-x86_64-none"
    },
    Tool {
        name:"qemu", executables:&["qemu-system-arm"],purpose:"simulation",directory:"Zephyr-1.0.1",
        url:"https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v1.0.1/hosttools_windows-x86_64.7z",
        digest:"b5aca806f7d3de696317db1c3902003421d366a083cb8d68f276c60f655ceaf0",
        origin:"Zephyr release asset SHA-256",legacy:"ZephyrSDK/zephyr-sdk-1.0.1/hosttools/qemu"
    },
    Tool {
        name:"openocd", executables:&["openocd"],purpose:"flash",directory:"OpenOCD-0.12.0-7",
        url:"https://github.com/xpack-dev-tools/openocd-xpack/releases/download/v0.12.0-7/xpack-openocd-0.12.0-7-win32-x64.zip",
        digest:"6bfd3c97135aafef8affc9af1acf34fd0e2b9ca26044506f6abd7f95b7630052",
        origin:"xPack release asset SHA-256",legacy:"OpenOCD/20250710-0.12.0/bin"
    },
];

fn absolute_env(key: &str) -> Option<PathBuf> {
    env::var_os(key)
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
}

fn root() -> Fallible<PathBuf> {
    if env::var_os("SS_TOOLS").is_some() {
        return absolute_env("SS_TOOLS")
            .ok_or_else(|| "SS650 SS_TOOLS must be an absolute path".into());
    }
    if let Some(path) = absolute_env("SSRTOS_HOME") {
        return Ok(path.join("Tools"));
    }
    let existing = Path::new(r"D:\Tools\Environment");
    if cfg!(windows) && existing.is_dir() {
        return Ok(existing.to_owned());
    }
    absolute_env("LOCALAPPDATA")
        .or_else(|| absolute_env("HOME"))
        .map(|p| p.join("SSRTOS/Tools"))
        .ok_or_else(|| "SS650 set SS_TOOLS to a toolchain directory".into())
}

fn executable(name: &str) -> String {
    format!("{name}{}", env::consts::EXE_SUFFIX)
}

fn find(name: &str) -> Option<PathBuf> {
    let exe = executable(name);
    env::split_paths(&env::var_os("PATH")?)
        .filter(|d| d.is_absolute() && !is_alias(d))
        .map(|d| d.join(&exe))
        .find(|p| p.is_file())
}

fn is_alias(dir: &Path) -> bool {
    cfg!(windows)
        && dir
            .file_name()
            .is_some_and(|n| n.eq_ignore_ascii_case("WindowsApps"))
}

impl Tool {
    fn managed(&self, base: &Path) -> PathBuf {
        base.join("SSRTOS-Tools").join(self.directory)
    }
    fn present(&self, bin: &Path) -> bool {
        self.executables
            .iter()
            .all(|e| bin.join(executable(e)).is_file())
    }
    fn bin(&self, dir: &Path) -> Option<PathBuf> {
        if self.name == "rust" {
            let bin = dir.join("cargo/bin");
            return self.present(&bin).then_some(bin);
        }
        for suffix in ["bin", "hosttools/qemu", "qemu", ""] {
            let bin = dir.join(suffix);
            if self.present(&bin) {
                return Some(bin);
            }
        }
        // Original Windows packages have at most one version prefix.
        for child in fs::read_dir(dir).ok()?.flatten() {
            if child.file_type().is_ok_and(|t| t.is_dir()) {
                for suffix in ["bin", "hosttools/qemu", "qemu"] {
                    let bin = child.path().join(suffix);
                    if self.present(&bin) {
                        return Some(bin);
                    }
                }
            }
        }
        None
    }
}

fn rust_env(bin: &Path, managed: bool) {
    if let Some(cargo) = bin.parent() {
        if let Some(base) = cargo.parent() {
            let rustup = base.join("rustup");
            if rustup.is_dir() {
                for (key, dir) in [("RUSTUP_HOME", rustup.as_path()), ("CARGO_HOME", cargo)] {
                    if managed || env::var_os(key).is_none() {
                        env::set_var(key, dir);
                    }
                }
            }
        }
    }
}

// Only called in main, before creating any threads. Never mutate the user's PATH.
pub(super) fn discover() {
    if !cfg!(windows) || env::var_os("SSRTOS_PATH_ONLY").is_some() {
        return;
    }
    let Ok(base) = root() else { return };
    let original = env::var_os("PATH").unwrap_or_default();
    let mut bins = Vec::new();
    for tool in TOOLS {
        let managed = tool.bin(&tool.managed(&base));
        let old = base.join(tool.legacy);
        let selected = if let Some(bin) = managed {
            Some((bin, true))
        } else if env::var_os("SS_TOOLS").is_some() && tool.present(&old) {
            Some((old, false))
        } else if find(tool.executables[0]).is_none() {
            let mut fallback = vec![old];
            if tool.name == "rust" {
                if let Some(cargo) = absolute_env("CARGO_HOME") {
                    fallback.push(cargo.join("bin"))
                }
                if let Some(home) = absolute_env("USERPROFILE") {
                    fallback.push(home.join(".cargo/bin"))
                }
            }
            if tool.name == "arm" {
                for key in ["ProgramFiles", "ProgramFiles(x86)"] {
                    if let Some(p) = absolute_env(key) {
                        for sub in [
                            "Arm GNU Toolchain arm-none-eabi",
                            "GNU Arm Embedded Toolchain",
                        ] {
                            if let Some(b) = tool.bin(&p.join(sub)) {
                                fallback.push(b)
                            }
                        }
                    }
                }
            }
            fallback
                .into_iter()
                .find(|p| tool.present(p))
                .map(|p| (p, false))
        } else {
            None
        };
        if let Some((bin, managed)) = selected {
            if tool.name == "rust" {
                rust_env(&bin, managed)
            }
            bins.push(bin);
        }
    }
    for path in env::split_paths(&original) {
        if !bins.contains(&path) {
            bins.push(path)
        }
    }
    // Zephyr's Windows QEMU loads libpixman/libjpeg, which need the GCC
    // runtime. Rust GNU already ships it. Do not pull in another compiler
    // or change the precedence of user-selected tools.
    if bins.iter().any(|b| b.join("qemu-system-arm.exe").is_file()) {
        let rust = absolute_env("RUSTUP_HOME")
            .or_else(|| absolute_env("USERPROFILE").map(|p| p.join(".rustup")));
        if let Some(home) = rust {
            let bin = home.join("toolchains/1.90.0-x86_64-pc-windows-gnu/bin");
            if bin.join("libgcc_s_seh-1.dll").is_file() && !bins.contains(&bin) {
                bins.push(bin)
            }
        }
    }
    if let Ok(path) = env::join_paths(bins) {
        env::set_var("PATH", path)
    }
    if env::var_os("RUSTUP_AUTO_INSTALL").is_none() {
        env::set_var("RUSTUP_AUTO_INSTALL", "0")
    }
}

fn check(tool: &Tool, base: &Path) -> Value {
    let primary = tool.executables[0];
    let path = find(primary);
    let actual = path.as_ref().and_then(|p| crate::version(p.to_str()?));
    let missing: Vec<_> = tool
        .executables
        .iter()
        .filter(|name| find(name).is_none())
        .collect();
    let compatible = actual.as_ref().is_some_and(|version| match tool.name {
        "rust" => version.starts_with("rustc 1.90.0 "),
        "arm" => version.contains(" 14.3.1 "),
        "lean" => version.contains("version 4.19.0,"),
        "python" => version
            .strip_prefix("Python 3.")
            .and_then(|s| s.split('.').next()?.parse::<u32>().ok())
            .is_some_and(|v| v >= 11),
        _ => true,
    });
    let state = if !missing.is_empty() || actual.is_none() {
        "MISSING"
    } else if !compatible {
        "VERSION"
    } else {
        "FOUND"
    };
    let dir = tool.managed(base);
    json!({"name":tool.name,"purpose":tool.purpose,"path":path.as_deref().map(text),"version":actual,
        "missing":missing,"state":state,"package":tool.directory,"source":tool.url,"sha256":tool.digest,"note":if tool.name=="qemu"&&actual.is_none(){"Zephyr Windows QEMU requires the GCC runtime. Install Rust GNU or supply libgcc_s_seh-1.dll on PATH."}else{""},
        "provenance":tool.origin,"destination":text(&dir),"exists":dir.exists(),"install":cfg!(windows)&&!dir.exists()})
}

fn list(args: &Args) -> Fallible<Value> {
    let base = root()?;
    let (target, protected_port) = match args.value("--mcu") {
        None => ("thumbv7em-none-eabihf", true),
        Some(name) => {
            let mcu = crate::project::requested_part(name).to_ascii_uppercase();
            let identity = |c: &ss_config::chip::Chip| {
                (c.target, c.protected && c.budget_timer().is_some())
            };
            if let Some(c) = ss_config::chip::profile(&mcu).filter(|c| c.target.starts_with("thumb")) {
                identity(c)
            } else {
                let (package, descriptor) = ss_config::chip::reset::reference(&mcu)
                    .ok_or("SS650 no installed Cortex-M target for this part")?;
                identity(&descriptor.resolve(&mcu, package)?)
            }
        }
    };
    let components = TOOLS.iter().map(|t| check(t, &base)).collect::<Vec<_>>();
    let ready = find("rustc")
        .and_then(|p| {
            Command::new(p)
                .args(["--target", target, "--print", "target-libdir"])
                .output()
                .ok()
        })
        .filter(|o| o.status.success())
        .and_then(|o| fs::read_dir(String::from_utf8_lossy(&o.stdout).trim()).ok())
        .is_some_and(|v| {
            v.flatten()
                .any(|e| e.file_name().to_string_lossy().starts_with("libcore-"))
        });
    let standard = ready
        && components
            .iter()
            .filter(|c| c["purpose"] == "build")
            .all(|c| c["state"] != "MISSING");
    let protected = ready
        && protected_port
        && components
            .iter()
            .filter(|c| c["purpose"] == "build" || c["purpose"] == "Protected")
            .all(|c| c["state"] == "FOUND");
    Ok(
        json!({"directory":text(&base),"components":components,"rust_target":target,"target_installed":ready,
        "standard_tools_present":standard,"protected_versions_match":protected,
        "debugger":find("arm-none-eabi-gdb").as_deref().map(text),"scope":"host prerequisites only; actual build and verification required"}),
    )
}

pub(super) fn run(list_args: &[String]) -> Fallible<Value> {
    match list_args
        .split_first()
        .map(|(name, rest)| (name.as_str(), rest))
    {
        Some(("list", rest)) => list(&Args::parse(rest, &[], &["--mcu"], 0, 0)?),
        Some(("install", rest)) => install::run(&Args::parse(
            rest,
            &["--apply"],
            &["--archive", "--review"],
            1,
            1,
        )?),
        _ => Err("SS003 see ss help toolchain".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn components_have_unique_pinned_identities() {
        let mut all = std::collections::BTreeSet::new();
        for t in TOOLS {
            assert!(t.url.starts_with("https://"));
            assert!(t.digest.len() == 64 && t.digest.bytes().all(|b| b.is_ascii_hexdigit()));
            assert!(all.insert(t.name) && all.insert(t.directory) && all.insert(t.digest));
            assert_eq!(Path::new(t.directory).components().count(), 1);
        }
    }
}
