//! Optional, declarative package import. Only the application can call its
//! generated initialization sequence. No code is run by the importer.
use crate::{
    args::Args,
    editor::{self, Text},
    inputs, output, Fallible, Project,
};
use serde_json::{json, Value};
use ss_config::{Application, DriverPackage};
use std::{collections::BTreeMap, fs, path::Path};

fn read_file(dir: &Path, name: &str, limit: u64) -> Fallible<Vec<u8>> {
    let file = inputs::local(dir, name)
        .map_err(|_| format!("SS030 missing or redirected package input {name}"))?;
    if file.metadata()?.len() > limit {
        return Err(format!("SS030 oversized package input {name}").into());
    }
    Ok(fs::read(file)?)
}

fn resolve(dir: &Path, path: &str) -> Fallible<(DriverPackage, BTreeMap<String, String>)> {
    if !ss_config::driver_path(path) || path.rsplit('/').next() != Some("driver.toml") {
        return Err("SS030 expected a project-relative driver.toml path".into());
    }
    let raw = read_file(dir, path, 128 * 1024)?;
    let mut hashes = BTreeMap::from([(path.to_string(), ss_verify::hash(&raw))]);
    let mut d: DriverPackage =
        toml::from_str(std::str::from_utf8(&raw).map_err(|_| "SS030 manifest must use UTF-8")?)
            .map_err(|e| format!("SS031 invalid driver.toml: {e}"))?;
    if d.sources.is_empty() || d.sources.len() > 64 {
        return Err("SS031 expected 1..64 package sources".into());
    }
    let prefix = path.strip_suffix("driver.toml").unwrap();
    for source in &mut d.sources {
        if !ss_config::driver_path(source) || !ss_config::portable_source(source) {
            return Err(format!("SS030 expected local C or Rust source, found {source}").into());
        }
        *source = format!("{prefix}{source}");
        if !ss_config::driver_path(source) {
            return Err("SS030 package source path too long".into());
        }
        let bytes = read_file(dir, source, 4 * 1024 * 1024)?;
        if bytes.is_empty() {
            return Err(format!("SS030 empty package source {source}").into());
        }
        hashes.insert(source.clone(), ss_verify::hash(&bytes));
    }
    Ok((d, hashes))
}

fn inventory(p: &Project) -> Fallible<Value> {
    let mut apps = Vec::new();
    for a in &p.system.apps {
        if a.drivers.is_empty() {
            continue;
        }
        let order = a.driver_order()?;
        let sequence = order
            .iter()
            .filter_map(|&i| a.drivers[i].init.as_ref())
            .collect::<Vec<_>>();
        apps.push(json!({"app":a.name,"packages":a.drivers,"initialization":sequence}));
    }
    Ok(json!({"project":p.system.name,"mcu":p.hardware.mcu,"applications":apps}))
}

fn propose(dir: &Path, manifest: &str, owner: &str, grant: bool) -> Fallible<(Text, Text, Value)> {
    let original = Text::read(dir)?;
    let (package, hashes) = resolve(dir, manifest)?;
    let mut project = original.project()?;
    let app = project
        .system
        .apps
        .iter_mut()
        .find(|a| a.name == owner)
        .ok_or("SS032 unknown driver owner")?;
    if app
        .drivers
        .iter()
        .any(|d| d.name.eq_ignore_ascii_case(&package.name))
    {
        return Err("SS032 package already registered for this application".into());
    }
    let mut added = Vec::new();
    for source in &package.sources {
        if !app.sources.contains(source) {
            app.sources.push(source.clone());
            added.push(source);
        }
    }
    let mut grants = Vec::new();
    if grant {
        // Add only explicitly requested endpoints. No modification of existing
        // grants, controller modes, exclusivity on other grants or board pins.
        for ask in package.permissions() {
            if !app.permissions.iter().any(|cap| cap.covers(&ask)) {
                app.permissions.push(ask.clone());
                grants.push(ask);
            }
        }
    }
    app.drivers.push(package.clone());
    let draft = editor::from_model(&original, project)?;
    if draft.system.len() > 4 * 1024 * 1024 {
        return Err("SS022 proposed system file too large".into());
    }
    let model = draft.project()?;
    let revision = original.revision();
    let pin = ss_verify::hash(&serde_json::to_vec(&(
        &revision,
        &hashes,
        draft.revision(),
    ))?);
    let result = json!({"applied":false,"revision":revision,"plan":pin,"app":owner,
      "manifest":manifest,"package":package,"inputs":hashes,"added_sources":added,
      "added_permissions":grants,"model":model,"inventory":inventory(&model)?});
    Ok((original, draft, result))
}

pub(super) fn run(list: &[String]) -> Fallible<Value> {
    let Some((action, rest)) = list.split_first() else {
        return Err("SS003 expected driver add or list".into());
    };
    if action == "list" {
        let args = Args::parse(rest, &[], &[], 0, 1)?;
        return inventory(&Project::read(args.dir())?);
    }
    if action != "add" {
        return Err("SS003 expected driver add or list".into());
    }
    let args = Args::parse(rest, &["--apply", "--grant"], &["--app", "--expect"], 2, 2)?;
    let app = args
        .value("--app")
        .ok_or("SS003 specify --app with a driver owner")?;
    let dir = args.dir().canonicalize()?;
    let _lock = if args.has("--apply") {
        Some(output::lock(&dir)?)
    } else {
        None
    };
    let path = args.words[1];
    let (original, draft, mut result) = propose(&dir, path, app, args.has("--grant"))?;
    if args
        .value("--expect")
        .is_some_and(|hash| result["plan"] != hash)
    {
        return Err("SS023 driver plan changed, reload before applying".into());
    }
    if args.has("--apply") {
        let (_, current) = resolve(&dir, path)?;
        if result["inputs"] != json!(current) {
            return Err("SS023 driver package changed during registration".into());
        }
        let response = editor::publish(&dir, &original, &draft)?;
        result["backup"] = response["backup"].clone();
        result["saved"] = response["saved"].clone();
        result["applied"] = true.into();
    }
    Ok(result)
}

// Keep declared hooks in the owner's link unit even if the application
// deliberately postpones initialization. The verifier checks each ELF.
pub(super) fn keep(app: &Application) -> String {
    app.drivers
        .iter()
        .filter_map(|p| p.init.as_deref())
        .map(|name| format!("EXTERN({name})\n"))
        .collect()
}
pub(super) fn headers(app: &Application, out: &Path, rust: &mut String) -> Fallible<()> {
    if app.drivers.is_empty() {
        return Ok(());
    }
    let mut prototypes = String::new();
    let mut body = String::new();
    rust.push_str("/// Run once in the owner, after its platform is ready.\npub fn drivers_initialize()->ss::Result<()> {\n");
    for i in app.driver_order()? {
        let Some(name) = app.drivers[i].init.as_deref() else {
            continue;
        };
        prototypes += &format!("SsResult {name}(void);\n");
        body+=&format!("    {{\n        const SsResult result = {name}();\n        if (result != SS_OK)\n        {{\n            return result;\n        }}\n    }}\n");
        rust.push_str(&format!("    {{\n        extern \"C\" {{ #[link_name=\"{name}\"] fn init()->i32; }}\n        // SAFETY: reviewed package hook has the no-argument SsResult ABI.\n        let status=unsafe {{init()}};\n        if status!=0 {{return Err(ss::Error(status));}}\n    }}\n"));
    }
    rust.push_str("    Ok(())\n}\n");
    fs::write(out.join("ss_drivers.h"),format!("#ifndef __SS_DRIVERS_H\n#define __SS_DRIVERS_H\n#include \"ss_core.h\"\n#ifdef __cplusplus\nextern \"C\" {{\n#endif\n{prototypes}#ifdef __cplusplus\n}}\n#endif\nstatic inline SsResult ss_driver_package_init(void)\n{{\n{body}    return SS_OK;\n}}\n#endif\n"))?;
    Ok(())
}
