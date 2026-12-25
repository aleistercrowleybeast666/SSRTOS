//! Isolated host database conversion. No compiler invocation, board access or user scripts.
use crate::{args::Args, Fallible};
use serde_json::{json, Value};
use std::{path::Path, process::Command};

pub(crate) fn host(root: &Path, action: &str, args: &[&str]) -> Fallible<Value> {
    let process = Command::new("python")
        .args(["-I", "-B", "-X", "utf8"])
        .arg(root.join("tools/stm32/main.py"))
        .arg(action)
        .args(args)
        .output()
        .map_err(|e| format!("SS620 Python 3.11+ required for STM32 import: {e}"))?;
    if !process.status.success() {
        return Err(format!("SS620 {}", String::from_utf8_lossy(&process.stderr).trim()).into());
    }
    let mut value: Value = serde_json::from_slice(&process.stdout)?;
    if let Some(part) = value["part"].as_str() {
        let chip = ss_config::chip::profile(part);
        value["adapter"] = json!({
            "installed":chip.is_some(),
            "protected_port":chip.is_some_and(|c| c.protected),
            "requires_build":true
        });
    }
    Ok(value)
}

pub(crate) fn resolve_target(
    root: &Path,
    mcu: Option<&str>,
    ioc: Option<&str>,
    db: Option<&str>,
    header: Option<&str>,
    pack: Option<&str>,
) -> Fallible<Value> {
    let mut args = Vec::new();
    if let Some(v) = mcu {
        args.extend(["--mcu", v]);
    }
    if let Some(v) = ioc {
        args.extend(["--ioc", v]);
    }
    if let Some(v) = db {
        args.extend(["--db", v]);
    }
    if let Some(v) = header {
        args.extend(["--header", v]);
    }
    if let Some(v) = pack {
        args.extend(["--pack", v]);
    }
    host(root, "target", &args)
}

pub(crate) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let Some((kind, fields)) = list.split_first() else {
        return Err("SS003 expected stm32 list, inspect, target, generate, select or headers".into());
    };
    let mut inputs = vec![
        "--db", "--header", "--mcu", "--hal", "--svd", "--ioc", "--patch", "--select", "--pack",
    ];
    let args = match kind.as_str() {
        "list" => Args::parse(fields, &[], &["--db", "--filter"], 0, 0)?,
        "headers" => Args::parse(fields, &[], &["--hal"], 0, 0)?,
        "select" => Args::parse(fields, &[], &["--out", "--generation"], 0, 0)?,
        "target" => Args::parse(fields, &[], &["--db", "--mcu", "--ioc", "--header", "--pack"], 0, 0)?,
        "generate" | "inspect" => {
            if kind == "generate" {
                inputs.push("--out");
            }
            Args::parse(fields, &["--no-db"], &inputs, 0, 0)?
        }
        _ => return Err("SS003 unknown stm32 action".into()),
    };
    if args.has("--db") && args.has("--no-db") {
        return Err("SS003 conflicting CubeMX options".into());
    }
    host(root, kind, &args.forward())
}
