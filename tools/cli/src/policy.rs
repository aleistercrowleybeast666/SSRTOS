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
}
const POLICY: &str = include_str!("../../profiles/protected-v1.toml");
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
    let versions = json!({
        "rustc":command("rustc",&["-vV"])?,
        "gcc":command("arm-none-eabi-gcc",&["--version"])?.lines().next(),
        "ld":command("arm-none-eabi-ld",&["--version"])?.lines().next(),
        "objcopy":command("arm-none-eabi-objcopy",&["--version"])?.lines().next(),
        "assembler":command("arm-none-eabi-as",&["--version"])?.lines().next(),
        "lean":if protected||p.system.build.lean {Some(command("lean",&["--version"])?)}else{None},
        "qemu":if sim {command("qemu-system-arm",&["--version"]).ok().and_then(|v|v.lines().next().map(str::to_owned))}else{None},
    });
    if !protected {
        return Ok(json!({"policy":"standard","tools":versions,"environment_keys":overrides}));
    }
    let profile: Profile = toml::from_str(POLICY)?;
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
        &["--print", "target-libdir", "--target", &profile.target],
    )?);
    let mut libraries = BTreeMap::new();
    for (name, expected) in &profile.libraries {
        let file = if name == "libgcc" {
            PathBuf::from(command(
                "arm-none-eabi-gcc",
                &[
                    "-mcpu=cortex-m4",
                    "-mthumb",
                    "-mfpu=fpv4-sp-d16",
                    "-mfloat-abi=hard",
                    "-print-libgcc-file-name",
                ],
            )?)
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
            json!({"file":text(&file),"sha256":actual,"source_flags_attested":false}),
        );
    }
    Ok(
        json!({"policy":"protected-v1","tools":versions,"profile_sha256":ss_verify::hash(POLICY.as_bytes()),
        "direct_rustc":true,"project_cargo_configs":configs,"environment_keys":overrides,
        "runtime_libraries":libraries,"third_party_firmware_extensions":false,
        "link_policy":"explicit script, no relaxation, section GC and no build id",
        "production_blockers":["runtime library build flags not independently attested","unproved code generation, assembly and hardware assumptions","no certified WCET, IRQ or shared-resource limits"],
        "verified_protected":false}),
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

pub(super) fn check_command(tool: &str, args: &[String]) -> Fallible<()> {
    let contains = |s: &str| args.iter().any(|a| a == s);
    let response = args.iter().any(|a| a.starts_with('@'));
    let bad = match tool {
        "rustc" => {
            ![
                "-Copt-level=0",
                "-Cpanic=abort",
                "-Ccodegen-units=1",
                "-Clto=off",
                "--target=thumbv7em-none-eabihf",
            ]
            .iter()
            .all(|s| contains(s))
                || args.iter().any(|a| {
                    a == "-O"
                        || a.starts_with("-Z")
                        || a.starts_with("-C")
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
                || !contains("-mthumb")
                || !contains("-mcpu=cortex-m4")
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

pub(super) fn audit(dir: &Path, actual: &[Vec<String>]) -> Fallible<()> {
    let recorded: Vec<Vec<String>> = serde_json::from_slice(&fs::read(dir.join("commands.json"))?)?;
    if recorded != actual {
        return Err("SS445 process log changed during build".into());
    }
    let mut counts = [0; 4];
    for cmd in &recorded {
        let (tool, args) = cmd.split_first().ok_or("SS445 empty process")?;
        check_command(tool, args)?;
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
        check_command("rustc", &rust).unwrap();
        for flag in [
            "-O",
            "-Copt-level=1",
            "-Clto=fat",
            "-Cincremental=target",
            "@override.args",
            "-Zunstable-options",
        ] {
            let mut command = rust.to_vec();
            command.push(flag.into());
            assert!(check_command("rustc", &command).is_err());
        }
        let gcc = ["-O0", "-fno-lto", "-mthumb", "-mcpu=cortex-m4", "-c"].map(String::from);
        check_command("arm-none-eabi-gcc", &gcc).unwrap();
        for flag in ["-Os", "-flto", "-Wl,-O1", "-Xlinker", "-specs=nano.specs"] {
            let mut cmd = gcc.to_vec();
            cmd.push(flag.into());
            assert!(check_command("arm-none-eabi-gcc", &cmd).is_err());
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
