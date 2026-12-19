//! Standalone post-link inspection, with no invocation of the builder.
use std::{env, path::Path, process::ExitCode};
fn main() -> ExitCode {
    let mut args = env::args().skip(1);
    let dir = args.next().unwrap_or_else(|| ".".into());
    let profile = args.next().unwrap_or_else(|| "build".into());
    if !matches!(profile.as_str(), "build" | "protected-dev" | "simulation")
        || args.next().is_some()
    {
        eprintln!("usage: ss-verify PROJECT [build|protected-dev|simulation]");
        return ExitCode::from(2);
    }
    let path = Path::new(&dir);
    match ss_verify::inspect(
        path,
        &path.join(".ss").join(&profile),
        profile == "simulation",
    ) {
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
