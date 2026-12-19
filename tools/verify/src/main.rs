//! Standalone post-link inspection, with no invocation of the builder.
use std::{env, path::Path, process::ExitCode};
fn publication(
    dir: &Path,
    profile: &str,
    file: &str,
) -> Result<serde_json::Value, Box<dyn std::error::Error>> {
    let project = ss_config::Project::read(dir)?;
    if !project.system.services.debug_snapshot || profile == "protected-dev" {
        return Err("SS430 SSD1 disabled".into());
    }
    let path = Path::new(file);
    let meta = path.metadata()?;
    if !meta.is_file() || meta.len() != u64::from(ss_verify::inspection_bytes(&project)) {
        return Err("SS430 invalid SSD1 file length".into());
    }
    let inspection =
        ss_verify::decode_inspection(&project, &std::fs::read(path)?, profile == "simulation")?;
    Ok(serde_json::json!({"inspection":inspection,"offline":true,"hardware_verified":false}))
}
fn main() -> ExitCode {
    let mut args = env::args().skip(1);
    let dir = args.next().unwrap_or_else(|| ".".into());
    let profile = args.next().unwrap_or_else(|| "build".into());
    let extra: Vec<_> = args.collect();
    if !matches!(profile.as_str(), "build" | "protected-dev" | "simulation")
        || !(extra.is_empty() || (extra.len() == 2 && extra[0] == "--snapshot"))
    {
        eprintln!(
            "usage: ss-verify PROJECT [build|protected-dev|simulation] [--snapshot SSD1.bin]"
        );
        return ExitCode::from(2);
    }
    let path = Path::new(&dir);
    let result = if let Some(file) = extra.get(1) {
        publication(path, &profile, file)
    } else {
        ss_verify::inspect(
            path,
            &path.join(".ss").join(&profile),
            profile == "simulation",
        )
    };
    match result {
        Ok(value) => {
            println!("{value}");
            ExitCode::SUCCESS
        }
        Err(e) => {
            eprintln!("{e}");
            ExitCode::from(4)
        }
    }
}
