//! Isolated host database conversion. No compiler invocation, board access or user scripts.
mod evidence;
pub(crate) mod modes;
use crate::{args::Args, Fallible};
use serde_json::{json, Value};
use std::{path::Path, process::Command};

pub(crate) fn target_class(info: &Value) -> Option<Value> {
    let part = info["part"].as_str()?;
    if let Some(c) = ss_config::chip::profile(crate::project::requested_part(part)) {
        return Some(modes::classification(c));
    }
    if info["reason"]
        .as_str()
        .is_some_and(|s| s.starts_with("SS203 recognized device below"))
    {
        return Some(modes::below_minimum());
    }
    let hw = crate::project::cubemx_hardware(info, "CubeMX-Standard", Default::default()).ok()?;
    let c = hw.chip().ok()?;
    Some(modes::classification(&c))
}

fn decorate(mut value: Value, action: &str) -> Value {
    if let Some(part) = value["part"].as_str() {
        let native = ss_config::chip::profile(crate::project::requested_part(part));
        let kind = if action == "target" {
            &value
        } else {
            &value["target"]
        };
        let status = native
            .map(modes::classification)
            .or_else(|| target_class(kind));
        value["adapter"] = json!({
            "installed":native.is_some(),
            "protected_port":status.as_ref().is_some_and(|s| s["protected_possible"]==true)
                || native.is_some_and(|c| c.protected),
            "requires_build":true
        });
        value["classification"] = json!(status);
    }
    value
}

pub(crate) fn assess_mcu(root: &Path, filters: &[&str]) -> Fallible<Value> {
    if let ["--mcu", part] = filters {
        if let Some(info) = modes::embedded(part) {
            return Ok(
                json!({"identity":{"part":info["part"],"package":info["package"],
                "origin":"embedded"},"target":info,"status":"EMBEDDED"}),
            );
        }
    }
    host(root, "inspect", filters)
}

pub(crate) fn host(root: &Path, action: &str, args: &[&str]) -> Fallible<Value> {
    if let ("target", ["--mcu", part]) = (action, args) {
        if let Some(info) = modes::embedded(part) {
            return Ok(decorate(info, action));
        }
    }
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
    let value: Value = serde_json::from_slice(&process.stdout)?;
    Ok(decorate(value, action))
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
        return Err(
            "SS003 expected stm32 modes, list, inspect, target, generate, select or headers".into(),
        );
    };
    let mut inputs = vec![
        "--db", "--header", "--mcu", "--hal", "--svd", "--ioc", "--patch", "--select", "--pack",
    ];
    let args = match kind.as_str() {
        "modes" => {
            let args = Args::parse(
                fields,
                &[],
                &["--filter", "--class", "--capability", "--evidence"],
                0,
                0,
            )?;
            return modes::filtered(
                args.value("--filter").unwrap_or(""),
                args.value("--class"),
                args.value("--capability"),
                args.value("--evidence"),
            );
        }
        "list" => Args::parse(fields, &[], &["--db", "--filter"], 0, 0)?,
        "headers" => Args::parse(fields, &[], &["--hal"], 0, 0)?,
        "select" => Args::parse(fields, &[], &["--out", "--generation"], 0, 0)?,
        "target" => Args::parse(
            fields,
            &[],
            &["--db", "--mcu", "--ioc", "--header", "--pack"],
            0,
            0,
        )?,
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
