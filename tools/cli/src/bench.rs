//! The same guarded bench entry point is used by all three user interfaces.
use crate::{args::Args, build::text, Fallible, Project};
use serde_json::{json, Value};
use std::{env, path::Path, process::Command};
pub(super) fn run(root: &Path, action: &str, list: &[String], structured: bool) -> Fallible<Value> {
    let monitor = action == "monitor";
    let options: &[&str] = if monitor {
        &[
            "--confirm",
            "--port",
            "--baud",
            "--seconds",
            "--expect",
            "--send",
        ]
    } else if action == "observe" {
        &["--confirm", "--probe", "--adapter", "--seconds", "--port"]
    } else {
        &["--confirm", "--probe", "--adapter"]
    };
    let mut flags = vec!["--execute", "--protected-dev"];
    if action == "observe" {
        flags.push("--halt-check");
    }
    let args = Args::parse(list, &flags, options, 0, 1)?;
    if args
        .value("--adapter")
        .is_some_and(|a| !matches!(a, "stlink" | "cmsis-dap"))
    {
        return Err("SS003 unsupported debug adapter".into());
    }
    if matches!(action, "identify" | "observe") && args.value("--adapter") != Some("cmsis-dap") {
        return Err("SS726 specify --adapter cmsis-dap for bench observations".into());
    }
    let dir = args.dir().canonicalize()?;
    let p = Project::read(&dir)?;
    if p.chip()?.bare() || p.chip()?.cpu_reference() {
        return Err("SS722 experimental architecture has no live bench entry".into());
    }
    let live = args.has("--execute");
    let dev = p.system.mode == ss_config::Mode::Protected;
    if live && dev && !args.has("--protected-dev") {
        return Err("SS403 official Protected hardware operation unavailable".into());
    }
    if args.has("--protected-dev") && !dev {
        return Err("SS406 --protected-dev requires mode Protected".into());
    }
    let mut process = Command::new("python");
    process
        .env("SSRTOS_CLI", env::current_exe()?)
        .env("SSRTOS_SDK", root)
        .args(["-X", "utf8", "-I"])
        .arg(root.join("tests/hardware/runner.py"))
        .arg(action)
        .arg(text(&dir))
        .args(args.forward());
    if live && !structured {
        let status = process.status()?;
        if !status.success() {
            return Err(format!("SS721 bench session failed: {status}").into());
        }
        return Ok(json!({"action":action,"board":p.hardware.board,"exit":0}));
    }
    let out = process.output()?;
    let stderr = String::from_utf8_lossy(&out.stderr);
    if !out.status.success() {
        if stderr.starts_with("SS7") {
            return Err(stderr.trim().to_string().into());
        }
        return Err(format!("SS721 bench failure: {stderr}").into());
    }
    if !live {
        return Ok(serde_json::from_slice(&out.stdout)?);
    }
    Ok(
        json!({"action":action,"dry_run":false,"status":out.status.code(),
        "output":String::from_utf8_lossy(&out.stdout),"log":stderr,"board":p.hardware.board}),
    )
}
