mod analysis;
mod apps;
mod build;
mod evidence;
mod gen;
mod impact;
mod inputs;
mod metadata;
mod output;
mod partition;
mod policy;
mod project;
mod proof;
mod services;
use serde_json::{json, Value};
use ss_config::Project;
use std::{
    env,
    path::{Path, PathBuf},
    process::{Command, ExitCode},
};

type Fallible<T> = Result<T, Box<dyn std::error::Error>>;

fn sdk() -> Fallible<PathBuf> {
    let root = env::var_os("SSRTOS_SDK")
        .map(PathBuf::from)
        .or_else(|| {
            env::current_exe()
                .ok()?
                .ancestors()
                .find(|p| p.join("arch/arm/entry.S").is_file())
                .map(Path::to_path_buf)
        })
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."));
    if !root.join("arch/arm/entry.S").is_file() {
        return Err("SS001 set SSRTOS_SDK to the SDK root".into());
    }
    Ok(root.canonicalize()?)
}
fn version(tool: &str) -> Option<String> {
    let o = Command::new(tool).arg("--version").output().ok()?;
    if !o.status.success() {
        return None;
    }
    Some(String::from_utf8_lossy(&o.stdout).lines().next()?.into())
}
fn execute(args: &[String]) -> Fallible<Value> {
    let command = args.first().map(String::as_str).unwrap_or("help");
    let dir = args
        .iter()
        .skip(1)
        .find(|a| !a.starts_with("--"))
        .map(Path::new)
        .unwrap_or(Path::new("."));
    match command {
        "new" => project::create(
            &sdk()?,
            dir,
            args.get(2).map(String::as_str).unwrap_or("minimal"),
        ),
        "clean" => project::clean(dir),
        "doctor" => Ok(
            json!({"sdk":sdk()?,"rustc":version("rustc"),"cargo":version("cargo"),
            "arm":version("arm-none-eabi-gcc"),"qemu":version("qemu-system-arm"),"lean":version("lean")}),
        ),
        "help" | "--help" | "-h" => Ok(
            json!({"usage":"ss new <folder> [template] | doctor | configure | validate | generate | build | test | clean [project] [--json]"}),
        ),
        "analyze" | "report" | "impact" | "verify" => evidence::query(
            &sdk()?,
            dir,
            command,
            args.iter().any(|v| v == "--simulation"),
            args.iter().any(|v| v == "--protected-dev"),
        ),
        "validate" | "configure" => {
            let p = Project::read(dir)?;
            Ok(serde_json::to_value(p)?)
        }
        "generate" | "build" | "test" => {
            let mut builder = build::Builder::new(
                &sdk()?,
                dir,
                command == "test",
                args.iter().any(|v| v == "--protected-dev"),
                command == "generate",
            )?;
            let inputs = inputs::capture(&builder.root, &builder.dir, builder.sim)?;
            builder.generate()?;
            if command == "generate" {
                output::publish(&builder.out, &builder.destination)?;
                return Ok(json!({"output":builder.destination}));
            }
            let mut report = builder.compile()?;
            let result = if command == "test" {
                Some(builder.simulate()?)
            } else {
                None
            };
            evidence::complete(&builder, inputs, &mut report, result.as_deref())?;
            if let Some(log) = result {
                report["simulation"] = log.into();
            }
            output::publish(&builder.out, &builder.destination)?;
            Ok(report)
        }
        _ => Err(format!("SS002 unknown command {command}").into()),
    }
}
fn main() -> ExitCode {
    let mut args: Vec<String> = env::args().skip(1).collect();
    let structured = args.iter().any(|a| a == "--json");
    args.retain(|a| a != "--json");
    match execute(&args) {
        Ok(value) => {
            if structured {
                println!("{}", json!({"ok":true,"data":value}));
            } else {
                println!("{}", serde_json::to_string_pretty(&value).unwrap());
            }
            ExitCode::SUCCESS
        }
        Err(e) => {
            let detail = e.to_string();
            let code = detail
                .split_whitespace()
                .next()
                .filter(|s| s.starts_with("SS"))
                .unwrap_or("SS900");
            if structured {
                let d = e.downcast_ref::<ss_config::Diagnostic>();
                println!(
                    "{}",
                    json!({"ok":false,"code":code,"message":detail,"diagnostic":d})
                );
            } else {
                eprintln!("{detail}");
            }
            ExitCode::from(if e.is::<ss_config::Diagnostic>() {
                2
            } else if code.starts_with("SS4") {
                4
            } else {
                1
            })
        }
    }
}
