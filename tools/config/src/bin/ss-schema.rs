use std::{env, fs, path::Path};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = env::args().skip(1).collect();
    let check = args == ["--check"];
    if !check && !args.is_empty() {
        return Err("usage: ss-schema [--check]".into());
    }
    let dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../sdk/schema");
    if !check {
        fs::create_dir_all(&dir)?;
    }
    for (name, schema) in ss_config::schemas() {
        let path = dir.join(format!("{name}.schema.json"));
        let generated = format!("{}\n", serde_json::to_string_pretty(&schema)?);
        if check {
            if fs::read_to_string(&path)?.replace("\r\n", "\n") != generated {
                return Err(format!(
                    "Outdated {name} schema. Run cargo run -p ss-config --bin ss-schema"
                )
                .into());
            }
        } else {
            fs::write(path, generated)?;
        }
    }
    Ok(())
}
