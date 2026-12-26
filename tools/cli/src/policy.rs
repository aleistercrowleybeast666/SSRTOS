//! Validation of the actual process inputs. The protected build uses rustc
//! directly for every project crate and a fixed ARM GCC link command.
use crate::{build::text, Fallible, Project};
use serde::Deserialize;
use serde_json::{json, Value};
use ss_config::Mode;
use std::{
    collections::BTreeMap,
    env, fs,
    path::{Path, PathBuf},
    process::Command,
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    schema: u8,
    target: String,
    rustc: String,
    rust_commit: String,
    gcc: String,
    binutils: String,
    lean: String,
    lean_commit: String,
    libraries: BTreeMap<String, String>,
    libgcc: BTreeMap<String, String>,
    alternate_targets: BTreeMap<String, BTreeMap<String, String>>,
}
const POLICY: &str = include_str!("../../profiles/protected-v1.toml");
/// This selection is independent of the command generator in build.rs.
/// Both queries and every GCC invocation must select this exact multilib.
struct Abi {
    key: &'static str,
    flags: &'static [&'static str],
}
fn protected_abi(chip: &ss_config::chip::Chip) -> Fallible<Abi> {
    if !chip.protected || !chip.supports_mpu() || chip.budget_timer().is_none() {
        return Err("SS442 unsupported Protected chip or Rust ABI".into());
    }
    let (key, flags): (_, &'static [&'static str]) = match (chip.cpu, chip.fpu, chip.target) {
        ("cortex-m0plus", None, "thumbv6m-none-eabi") => (
            "cortex-m0plus",
            &["-mthumb", "-mcpu=cortex-m0plus", "-mfloat-abi=soft"],
        ),
        ("cortex-m3", None, "thumbv7m-none-eabi") => (
            "cortex-m3",
            &["-mthumb", "-mcpu=cortex-m3", "-mfloat-abi=soft"],
        ),
        ("cortex-m4", None, "thumbv7em-none-eabi") => (
            "cortex-m4-soft",
            &["-mthumb", "-mcpu=cortex-m4", "-mfloat-abi=soft"],
        ),
        ("cortex-m4", Some("fpv4-sp-d16"), "thumbv7em-none-eabihf") => (
            "cortex-m4",
            &[
                "-mthumb",
                "-mcpu=cortex-m4",
                "-mfpu=fpv4-sp-d16",
                "-mfloat-abi=hard",
            ],
        ),
        ("cortex-m33", Some("fpv5-sp-d16"), "thumbv8m.main-none-eabihf") => (
            "cortex-m33",
            &[
                "-mthumb",
                "-mcpu=cortex-m33",
                "-mfpu=fpv5-sp-d16",
                "-mfloat-abi=hard",
            ],
        ),
        ("cortex-m7", Some("fpv5-sp-d16"), "thumbv7em-none-eabihf") => (
            "cortex-m7-sp",
            &[
                "-mthumb",
                "-mcpu=cortex-m7",
                "-mfpu=fpv5-sp-d16",
                "-mfloat-abi=hard",
            ],
        ),
        ("cortex-m7", Some("fpv5-d16"), "thumbv7em-none-eabihf") => (
            "cortex-m7",
            &[
                "-mthumb",
                "-mcpu=cortex-m7",
                "-mfpu=fpv5-d16",
                "-mfloat-abi=hard",
            ],
        ),
        _ => return Err("SS442 no fixed ARM ABI for target".into()),
    };
    Ok(Abi { key, flags })
}
fn command(tool: &str, flags: &[&str]) -> Fallible<String> {
    let r = Command::new(tool)
        .args(flags)
        .output()
        .map_err(|e| format!("SS440 unable to inspect {tool}: {e}"))?;
    if !r.status.success() {
        return Err(format!("SS440 version query failed for {tool}").into());
    }
    Ok(String::from_utf8(r.stdout)?.trim().to_string())
}
fn affects_compilation(key: &str) -> bool {
    matches!(
        key,
        "RUSTFLAGS"
            | "RUSTC"
            | "RUSTC_BOOTSTRAP"
            | "RUSTC_WRAPPER"
            | "RUSTC_WORKSPACE_WRAPPER"
            | "CARGO_ENCODED_RUSTFLAGS"
            | "CARGO_BUILD_RUSTFLAGS"
            | "CARGO_BUILD_RUSTC"
            | "CARGO_BUILD_TARGET"
            | "CARGO_INCREMENTAL"
            | "CARGO_BUILD_INCREMENTAL"
            | "CARGO_BUILD_RUSTC_WRAPPER"
            | "CARGO_BUILD_RUSTC_WORKSPACE_WRAPPER"
            | "CC"
            | "CXX"
            | "AR"
            | "CFLAGS"
            | "CXXFLAGS"
            | "ASFLAGS"
            | "LDFLAGS"
            | "CPPFLAGS"
            | "CPATH"
            | "C_INCLUDE_PATH"
            | "CPLUS_INCLUDE_PATH"
            | "COMPILER_PATH"
            | "GCC_EXEC_PREFIX"
            | "LIBRARY_PATH"
            | "LD_PRELOAD"
            | "LD_LIBRARY_PATH"
            | "RUST_TARGET_PATH"
            | "RUSTC_LOG"
            | "RUSTC_FORCE_UNSTABLE"
            | "LEAN_PATH"
            | "LEAN_SRC_PATH"
            | "LEAN_SYSROOT"
            | "LEAN_OPTS"
            | "GCC_SPECS"
            | "GNUTARGET"
            | "LDEMULATION"
    ) || key.starts_with("CARGO_PROFILE_")
        || key.starts_with("CARGO_TARGET_THUMB")
        || key.starts_with("CFLAGS_")
}
fn cargo_configs(root: &Path, dir: &Path) -> Fallible<BTreeMap<String, String>> {
    let mut files = BTreeMap::new();
    let mut candidates: Vec<PathBuf> = dir
        .ancestors()
        .chain(root.ancestors())
        .map(|d| d.join(".cargo"))
        .collect();
    if let Some(path) = env::var_os("CARGO_HOME") {
        candidates.push(path.into());
    }
    for root in candidates {
        for name in ["config", "config.toml"] {
            let file = root.join(name);
            if !file.is_file() {
                continue;
            }
            let body = fs::read_to_string(&file)?;
            let data: toml::Value = toml::from_str(&body)?;
            if [
                "build", "env", "target", "profile", "unstable", "patch", "include",
            ]
            .iter()
            .any(|key| data.get(key).is_some())
            {
                return Err(format!("SS441 Cargo overrides in {}", text(&file)).into());
            }
            files.insert(text(&file), ss_verify::hash(body.as_bytes()));
        }
    }
    Ok(files)
}
pub(super) fn inspect(root: &Path, dir: &Path, p: &Project, sim: bool) -> Fallible<Value> {
    let protected = p.system.mode == Mode::Protected;
    let overrides = env::vars_os()
        .filter_map(|(k, v)| {
            let name = k.to_string_lossy().to_ascii_uppercase();
            (affects_compilation(&name) && !v.is_empty()).then_some(name)
        })
        .collect::<Vec<_>>();
    if protected && !overrides.is_empty() {
        return Err(format!(
            "SS441 forbidden environment overrides: {}",
            overrides.join(", ")
        )
        .into());
    }
    if p.chip()?.bare() {
        let cc = p
            .system
            .apps
            .iter()
            .any(|a| a.sources.iter().any(|s| s.ends_with(".c")));
        let xt = p.chip()?.driver == "esp32s3";
        let (objcopy, rustc, gcc) = if xt {
            (
                crate::esp::xtcopy(),
                crate::esp::xtrust(),
                crate::esp::xtcc(),
            )
        } else {
            (
                text(&super::bare::objcopy()?),
                "rustc".into(),
                crate::esp::rvcc(),
            )
        };
        let libraries = if xt {
            let root = crate::esp::xtlibs();
            Some(
                json!({"core":super::inputs::sha(&root.join("libcore.rlib"))?,
                "builtins":super::inputs::sha(&root.join("libcompiler_builtins.rlib"))?}),
            )
        } else {
            None
        };
        return Ok(json!({"policy":"experimental-standard","tools":{
            "rustc":command(&rustc,&["-vV"])?,"objcopy":command(&objcopy,&["--version"])?,
            "libraries":libraries,"gcc":if cc || xt {Some(command(&gcc,&["--version"])?)} else {None},
            "packer":if p.chip()?.driver.starts_with("esp32"){Some(command(&crate::esp::packer(),&["version"])?)}else{None},
            "qemu":if sim{Some(command(&crate::esp::qemu(p.chip()?.driver),&["--version"])?)}else{None}},
            "environment_keys":overrides}));
    }
    let mut versions = json!({
        "rustc":command("rustc",&["-vV"])?,
        "gcc":command("arm-none-eabi-gcc",&["--version"])?.lines().next(),
        "ld":command("arm-none-eabi-ld",&["--version"])?.lines().next(),
        "objcopy":command("arm-none-eabi-objcopy",&["--version"])?.lines().next(),
        "assembler":command("arm-none-eabi-as",&["--version"])?.lines().next(),
        "lean":if protected||p.system.build.lean {Some(command("lean",&["--version"])?)}else{None},
        "qemu":if sim {command("qemu-system-arm",&["--version"]).ok().and_then(|v|v.lines().next().map(str::to_owned))}else{None},
    });
    if p.hardware.vendor.is_some() {
        versions["vendor_nm"] = json!(command("arm-none-eabi-gcc-nm", &["--version"])?
            .lines()
            .next());
    }
    if !protected {
        return Ok(json!({"policy":"standard","tools":versions,"environment_keys":overrides}));
    }
    let mut profile: Profile = toml::from_str(POLICY)?;
    let chip = p.chip()?;
    let abi = protected_abi(&chip)?;
    let gcc = profile
        .libgcc
        .get(abi.key)
        .ok_or("SS443 missing multilib identity")?
        .clone();
    if chip.target != profile.target {
        profile.libraries = profile
            .alternate_targets
            .remove(chip.target)
            .ok_or("SS443 missing Rust ABI library identities")?;
    }
    if profile.libraries.len() != 2
        || !["core", "compiler_builtins"]
            .iter()
            .all(|k| profile.libraries.contains_key(*k))
    {
        return Err("SS443 incomplete Rust runtime profile".into());
    }
    profile.libraries.insert("libgcc".to_string(), gcc);
    if fs::read_to_string(root.join("tools/profiles/protected-v1.toml"))?.replace("\r\n", "\n")
        != POLICY.replace("\r\n", "\n")
    {
        return Err("SS442 installed profile differs from builder profile".into());
    }
    let pin = |key: &str, s: &str| versions[key].as_str().is_some_and(|v| v.contains(s));
    if profile.schema != 1
        || profile.target != "thumbv7em-none-eabihf"
        || !pin("rustc", &profile.rust_commit)
        || !pin("rustc", &format!("release: {}", profile.rustc))
        || !pin("lean", &profile.lean)
        || command("lean", &["-g"])? != profile.lean_commit
        || command("arm-none-eabi-gcc", &["-dumpfullversion"])? != profile.gcc
        || ["ld", "assembler", "objcopy"]
            .iter()
            .any(|k| !pin(k, &profile.binutils))
    {
        return Err("SS442 toolchain version or commit does not match protected-v1".into());
    }
    let configs = cargo_configs(root, dir)?;
    let path = PathBuf::from(command(
        "rustc",
        &["--print", "target-libdir", "--target", chip.target],
    )?);
    let mut libraries = BTreeMap::new();
    for (name, expected) in &profile.libraries {
        let file = if name == "libgcc" {
            let mut query = abi.flags.to_vec();
            query.push("-print-libgcc-file-name");
            PathBuf::from(command("arm-none-eabi-gcc", &query)?)
        } else {
            let mut matches = vec![];
            for item in fs::read_dir(&path)? {
                let item = item?;
                let file = item.file_name();
                let label = file.to_string_lossy();
                if label.starts_with(&format!("lib{name}-")) && label.ends_with(".rlib") {
                    matches.push(item.path());
                }
            }
            if matches.len() != 1 {
                return Err(format!("SS443 ambiguous runtime library {name}").into());
            }
            matches.remove(0)
        }
        .canonicalize()?;
        let actual = ss_verify::hash(&fs::read(&file)?);
        if &actual != expected {
            return Err(format!("SS443 runtime identity changed: {name}").into());
        }
        libraries.insert(
            name,
            json!({"file":text(&file),"sha256":actual,"source_flags":"UNKNOWN"}),
        );
    }
    Ok(
        json!({"policy":"protected-v1","tools":versions,"profile_sha256":ss_verify::hash(POLICY.as_bytes()),
        "cpu":chip.cpu,"gcc_abi":abi.flags,"abi_key":abi.key,"rust_target":chip.target,"direct_rustc":true,"project_cargo_configs":configs,"environment_keys":overrides,
        "runtime_libraries":libraries,"third_party_firmware_extensions":false,
        "link_policy":"explicit script, no relaxation, section GC and no build id",
        "runtime_library_identity":"pinned digests"}),
    )
}

/// Reject GCC per-function optimisation tokens after macro and _Pragma
/// expansion. This conservative lexical gate does not audit arbitrary asm.
pub(super) fn check_c(expanded: &[u8]) -> Fallible<()> {
    let mut quoted = None;
    let mut skip = false;
    let mut token = Vec::new();
    for &byte in expanded.iter().chain(b"\n") {
        if let Some(delimiter) = quoted {
            if skip {
                skip = false;
            } else if byte == b'\\' {
                skip = true;
            } else if byte == delimiter {
                quoted = None;
            }
        } else if byte.is_ascii_alphanumeric() || byte == b'_' {
            token.push(byte);
        } else {
            if matches!(token.as_slice(), b"optimize" | b"__optimize__" | b"_Pragma") {
                return Err("SS446 protected translation unit contains an optimization override or residual pragma".into());
            }
            token.clear();
            if matches!(byte, b'"' | b'\'') {
                quoted = Some(byte);
            }
        }
    }
    Ok(())
}

pub(super) fn check_command(
    tool: &str,
    args: &[String],
    chip: &ss_config::chip::Chip,
) -> Fallible<()> {
    let abi = protected_abi(chip)?;
    let contains = |s: &str| args.iter().any(|a| a == s);
    let response = args.iter().any(|a| a.starts_with('@'));
    let bad = match tool {
        "rustc" => {
            let cpu = match chip.cpu {
                "cortex-m7" => Some("-Ctarget-cpu=cortex-m7"),
                "cortex-m33" => Some("-Ctarget-cpu=cortex-m33"),
                "cortex-m0plus" => Some("-Ctarget-cpu=cortex-m0plus"),
                _ => None,
            };
            let feature = (abi.key == "cortex-m7-sp").then_some("-Ctarget-feature=-fp64");
            ![
                "-Copt-level=0",
                "-Cpanic=abort",
                "-Ccodegen-units=1",
                "-Clto=off",
                &format!("--target={}", chip.target),
            ]
            .iter()
            .all(|s| contains(s))
                || args.iter().filter(|v| v.starts_with("--target")).count() != 1
                || !args
                    .iter()
                    .filter(|v| v.starts_with("-Ctarget-cpu"))
                    .map(String::as_str)
                    .eq(cpu)
                || !args
                    .iter()
                    .filter(|v| v.starts_with("-Ctarget-feature"))
                    .map(String::as_str)
                    .eq(feature)
                || args.iter().any(|a| {
                    a == "-O"
                        || a.starts_with("-Z")
                        || a.starts_with("-C")
                            && Some(a.as_str()) != cpu
                            && Some(a.as_str()) != feature
                            && !matches!(
                                a.as_str(),
                                "-Cpanic=abort"
                                    | "-Ccodegen-units=1"
                                    | "-Copt-level=0"
                                    | "-Clto=off"
                                    | "-Cembed-bitcode=no"
                            )
                })
        }
        "arm-none-eabi-gcc" => {
            let link = !contains("-c") && !contains("-E");
            !contains("-O0")
                || !contains("-fno-lto")
                || !args
                    .iter()
                    .filter(|s| s.starts_with("-m"))
                    .map(String::as_str)
                    .eq(abi.flags.iter().copied())
                || args.iter().any(|a| {
                    a.starts_with("-O") && a != "-O0"
                        || a.starts_with("-flto")
                        || a.starts_with("-fplugin")
                        || a.starts_with("-specs")
                        || a.starts_with("-B")
                        || a == "-Xlinker"
                        || a.starts_with("-Wl,")
                            && !a.starts_with(
                                "-Wl,--gc-sections,--build-id=none,--no-relax,-z,noexecstack,-Map=",
                            )
                            && !matches!(a.as_str(), "-Wl,--start-group" | "-Wl,--end-group")
                })
                || link
                    && (!contains("-nostdlib")
                        || !contains("-lgcc")
                        || !args.iter().any(|s| s.starts_with("-T"))
                        || !args.iter().any(|s| {
                            s.starts_with(
                                "-Wl,--gc-sections,--build-id=none,--no-relax,-z,noexecstack,-Map=",
                            )
                        }))
        }
        "lean" => {
            !contains("-t0") || !contains("-DwarningAsError=true") || !contains("Evidence.lean")
        }
        "arm-none-eabi-objcopy" | "arm-none-eabi-nm" | "arm-none-eabi-size" => false,
        _ => true,
    };
    if bad || response {
        return Err(format!("SS444 rejected protected {tool} invocation").into());
    }
    Ok(())
}

pub(super) fn audit(
    dir: &Path,
    actual: &[Vec<String>],
    chip: &ss_config::chip::Chip,
) -> Fallible<()> {
    let recorded: Vec<Vec<String>> = serde_json::from_slice(&fs::read(dir.join("commands.json"))?)?;
    if recorded != actual {
        return Err("SS445 process log changed during build".into());
    }
    let mut counts = [0; 4];
    for cmd in &recorded {
        let (tool, args) = cmd.split_first().ok_or("SS445 empty process")?;
        check_command(tool, args, chip)?;
        match tool.as_str() {
            "lean" => counts[0] += 1,
            "rustc" => counts[1] += 1,
            "arm-none-eabi-gcc" if args.iter().any(|v| v == "-nostdlib") => counts[2] += 1,
            "arm-none-eabi-objcopy" => counts[3] += 1,
            _ => {}
        }
    }
    if counts[0] != 1 || counts[1] < 3 || counts[2] < 2 || counts[3] < 3 {
        return Err("SS445 incomplete build evidence".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reset_ports_lock_float_abi_for_both_compilers() {
        use ss_config::chip::reset;
        for (part, expected_key, target) in [
            ("STM32G0B1RET6", "cortex-m0plus", "thumbv6m-none-eabi"),
            ("STM32F207ZGT6", "cortex-m3", "thumbv7m-none-eabi"),
            ("STM32WLE5CCU6", "cortex-m4-soft", "thumbv7em-none-eabi"),
            ("STM32L476RGT6", "cortex-m4", "thumbv7em-none-eabihf"),
            ("STM32F746ZGT6", "cortex-m7-sp", "thumbv7em-none-eabihf"),
            ("STM32H7S3Z8T6", "cortex-m7", "thumbv7em-none-eabihf"),
            ("STM32H563ZIT6", "cortex-m33", "thumbv8m.main-none-eabihf"),
        ] {
            let (package, descriptor) = reset::reference(part).unwrap();
            let chip = descriptor.resolve(part, package).unwrap();
            let abi = protected_abi(&chip).unwrap();
            assert_eq!(abi.key, expected_key);
            let mut gcc = vec!["-O0".into(), "-fno-lto".into(), "-c".into()];
            gcc.extend(abi.flags.iter().map(|s| s.to_string()));
            check_command("arm-none-eabi-gcc", &gcc, &chip).unwrap();
            *gcc.last_mut().unwrap() = if chip.fpu.is_some() {
                "-mfloat-abi=soft"
            } else {
                "-mfloat-abi=hard"
            }
            .into();
            assert!(check_command("arm-none-eabi-gcc", &gcc, &chip).is_err());
            let mut rust = vec![
                "-Copt-level=0".into(),
                "-Cpanic=abort".into(),
                "-Ccodegen-units=1".into(),
                "-Clto=off".into(),
                format!("--target={target}"),
            ];
            if matches!(chip.cpu, "cortex-m0plus" | "cortex-m7" | "cortex-m33") {
                rust.push(format!("-Ctarget-cpu={}", chip.cpu));
            }
            if expected_key == "cortex-m7-sp" {
                assert!(check_command("rustc", &rust, &chip).is_err());
                rust.push("-Ctarget-feature=-fp64".into());
            }
            check_command("rustc", &rust, &chip).unwrap();
            rust.push("-Ctarget-feature=+fp64".into());
            assert!(check_command("rustc", &rust, &chip).is_err());
        }
    }
    #[test]
    fn protected_c_rejects_local_overrides() {
        for text in [
            "#pragma GCC optimize (\"O3\")",
            "__attribute__((__optimize__\n(\"Os\")))",
        ] {
            assert!(check_c(text.as_bytes()).is_err());
        }
        check_c(br#"const char *s = "optimize \"yes\""; int optimized = 0;"#).unwrap();
    }
    #[test]
    fn hidden_or_competing_optimization_flags_are_rejected() {
        let rust = [
            "-Copt-level=0",
            "-Cpanic=abort",
            "-Ccodegen-units=1",
            "-Clto=off",
            "--target=thumbv7em-none-eabihf",
        ]
        .map(String::from);
        let chip = ss_config::chip::profile("STM32F407VET6").unwrap();
        check_command("rustc", &rust, chip).unwrap();
        for flag in [
            "-O",
            "-Copt-level=1",
            "-Clto=fat",
            "-Cincremental=target",
            "--target=thumbv7m-none-eabi",
            "@override.args",
            "-Zunstable-options",
        ] {
            let mut command = rust.to_vec();
            command.push(flag.into());
            assert!(check_command("rustc", &command, chip).is_err());
        }
        let gcc = [
            "-O0",
            "-fno-lto",
            "-mthumb",
            "-mcpu=cortex-m4",
            "-mfpu=fpv4-sp-d16",
            "-mfloat-abi=hard",
            "-c",
        ]
        .map(String::from);
        check_command("arm-none-eabi-gcc", &gcc, chip).unwrap();
        let m7 = ss_config::chip::profile("STM32H743ZIT6").unwrap();
        let g4 = ss_config::chip::profile("STM32G474RCT6").unwrap();
        let f1 = ss_config::chip::profile("STM32F103C8T6").unwrap();
        check_command("arm-none-eabi-gcc", &gcc, g4).unwrap();
        check_command("rustc", &rust, g4).unwrap();
        assert!(check_command("rustc", &rust, m7).is_err());
        let mut m7_rust = rust.to_vec();
        m7_rust.push("-Ctarget-cpu=cortex-m7".into());
        check_command("rustc", &m7_rust, m7).unwrap();
        assert!(check_command("rustc", &m7_rust, g4).is_err());
        m7_rust.push("-Ctarget-cpu=cortex-m7".into());
        assert!(check_command("rustc", &m7_rust, m7).is_err());
        *m7_rust.last_mut().unwrap() = "-Ctarget-cpu=cortex-m4".into();
        assert!(check_command("rustc", &m7_rust, m7).is_err());
        assert!(check_command("arm-none-eabi-gcc", &gcc, m7).is_err());
        assert!(check_command("arm-none-eabi-gcc", &gcc, f1).is_err());
        let mut hard = gcc.clone();
        hard[3] = "-mcpu=cortex-m7".into();
        assert!(check_command("arm-none-eabi-gcc", &hard, m7).is_err());
        hard[4] = "-mfpu=fpv5-d16".into();
        check_command("arm-none-eabi-gcc", &hard, m7).unwrap();
        assert!(check_command("arm-none-eabi-gcc", &hard, g4).is_err());
        for flag in [
            "-mcpu=cortex-m7",
            "-mfpu=fpv5-d16",
            "-mfloat-abi=soft",
            "-Os",
            "-flto",
            "-Wl,-O1",
            "-Xlinker",
            "-specs=nano.specs",
        ] {
            let mut cmd = gcc.to_vec();
            cmd.push(flag.into());
            assert!(check_command("arm-none-eabi-gcc", &cmd, chip).is_err());
        }
        for name in [
            "CFLAGS",
            "RUSTFLAGS",
            "RUSTC_WRAPPER",
            "CARGO_PROFILE_DEV_OPT_LEVEL",
            "LEAN_PATH",
            "GCC_EXEC_PREFIX",
        ] {
            assert!(affects_compilation(name));
        }
        assert!(!affects_compilation("CARGO_HOME"));
    }
}
