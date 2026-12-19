use schemars::schema_for;
use std::{fs, path::Path};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../sdk/schema");
    fs::create_dir_all(&dir)?;
    for (name, schema) in [
        ("hardware", schema_for!(ss_config::Hardware)),
        ("system", schema_for!(ss_config::System)),
    ] {
        fs::write(
            dir.join(format!("{name}.schema.json")),
            format!("{}\n", serde_json::to_string_pretty(&schema)?),
        )?;
    }
    Ok(())
}
