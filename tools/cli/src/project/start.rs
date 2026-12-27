//! Dry-run and materialize the exact same starter. External IOC data is
//! parsed once and pinned. Never copy a Cube project or execute its scripts.
use super::{pin_free, starter_board};
use crate::{
    args::Args,
    editor::{self, Text},
    ioc, Fallible, Project,
};
use serde_json::{json, Value};
use ss_config::{chip, ioc::Import};
use std::{
    collections::BTreeMap,
    fs,
    path::{Component, Path},
    time::{SystemTime, UNIX_EPOCH},
};

fn endpoints(args: &Args) -> Fallible<BTreeMap<String, u32>> {
    let mut values = BTreeMap::new();
    if let Some(raw) = args.value("--endpoints") {
        for pair in raw.split(',') {
            let (k, v) = pair.split_once('=').ok_or("SS622 use device=address")?;
            let n = match v.strip_prefix("0x") {
                Some(hex) => u32::from_str_radix(hex, 16),
                None => v.parse(),
            }
            .map_err(|_| "SS622 use decimal or 0x-prefixed endpoint")?;
            if !ss_config::identifier(k) || values.insert(k.to_string(), n).is_some() {
                return Err("SS622 expected a single exact endpoint per bus".into());
            }
        }
    }
    Ok(values)
}

pub(crate) fn attach(p: &mut Project, report: &Import, args: &Args, template: &str) -> Fallible<()> {
    if !report.conflicts.is_empty() {
        return Err(format!("SS614 {}", report.conflicts.join(", ")).into());
    }
    let part = chip::profile(&report.hardware.mcu).ok_or("SS612 unsupported MCU")?;
    if let Some(reason) = super::starter_limit(part, template) {
        return Err(reason.into());
    }
    if template == "serial_nor" {
        if ioc::enabled(args)? != ["QUADSPI"] || args.has("--endpoints")
            || args.value("--owner").is_some_and(|name| name != "nor") {
            return Err("SS622 serial_nor requires --enable QUADSPI only, owner nor, fixed read-only sector 0 and no --endpoints".into());
        }
        if !matches!(part.driver,"g474"|"h743") || part.excludes("QUADSPI") {
            return Err("SS622 serial_nor requires a routed QUADSPI Bank 1".into());
        }
        p.hardware=report.hardware.clone();
        let dev=p.hardware.devices.iter_mut().find(|d|d.name=="QUADSPI" && d.settings.get("init")==Some(&1))
            .ok_or("SS622 select QUADSPI Bank 1 for serial_nor")?;
        dev.settings.insert("nor_blocks".into(),1);
        // Retain the stock, read-only grant. The two-app project must not
        // grant access to the client or copy an IOC-selected write mode.
        p.validate()?;
        return Ok(());
    }
    if template == "usb_cdc" {
        if !args.has("--enable") || !report.hardware.devices.iter().any(|d| {
            d.name=="USB" && d.settings.get("init")==Some(&1)
        }) {
            return Err("SS622 usb_cdc requires an explicitly enabled USB Device controller".into());
        }
        // Replace only the stock starter's fixed grant. Never discard user policies.
        match p.system.apps.as_mut_slice() {
            [app] if app.name=="client" && app.permissions.len()==1 && app.permissions[0].device=="USB" =>
                app.permissions.clear(),
            _ => return Err("SS622 expected the stock USB client policy".into())
        }
    } else if !pin_free(template,p) || ss_config::platform::selection(part).is_none() {
        return Err(format!(
            "SS015 {template} does not support {} as an IOC starter",
            part.mcu
        )
        .into());
    }
    p.hardware = report.hardware.clone();
    if args.has("--enable") {
        if args.has("--keep-clock")
            && p.hardware
                .devices
                .iter()
                .any(|d| d.settings.get("init") == Some(&1) && ss_config::routing::timer(&d.name))
        {
            return Err("SS614 review timer periods before retaining another clock".into());
        }
        let owner = match (args.value("--owner"), p.system.apps.as_slice()) {
            (Some(a), _) => a,
            (None, [a]) => &a.name,
            (None, _) => return Err("SS622 use --owner to select an application".into()),
        };
        *p = p.ioc_owner(owner, &endpoints(args)?)?;
    } else if args.has("--owner") || args.has("--endpoints") {
        return Err("SS622 --owner and --endpoints require --enable".into());
    }
    p.validate()?;
    Ok(())
}

pub(crate) fn candidate(root: &Path, report: &Import, args: &Args, template: &str) -> Value {
    let check = || -> Fallible<Value> {
        let mut p = Project::read(&root.join("examples").join(template))?;
        attach(&mut p, report, args, template)?;
        Ok(
            json!({"status":"PASS","template":template,"mode":p.system.mode,"scope":"starter configuration only",
           "backend_review":crate::vendor::setup::review(&p),
           "grants":p.system.apps.iter().map(|a|(&a.name,&a.permissions)).collect::<BTreeMap<_,_>>() }),
        )
    };
    check().unwrap_or_else(|e| json!({"status":"FAIL","template":template,"reason":e.to_string()}))
}

struct Proposal {
    pair: Text,
    inputs: BTreeMap<String, Vec<u8>>,
    raw: Option<String>,
    result: Value,
}

fn move_template_file(
    inputs: &mut BTreeMap<String, Vec<u8>>,
    source: &str,
    target: &str,
) -> Fallible<()> {
    if source.contains('/') || (target != ECHO_MANIFEST && !crate::source::allowed(target)) {
        return Err("SS015 unsupported template source layout".into());
    }
    let data = inputs.remove(source).ok_or("SS015 missing or shared template source")?;
    if inputs.insert(target.to_owned(), data).is_some() {
        return Err("SS015 duplicate template destination".into());
    }
    Ok(())
}

const ECHO_MANIFEST: &str = "drivers/echo/driver.toml";

/// Preserve the portable package intact, including its relative manifest.
/// The registered copy in system.toml always uses project-relative paths.
fn arrange_driver(p: &mut Project, inputs: &mut BTreeMap<String, Vec<u8>>) -> Fallible<()> {
    let [app] = p.system.apps.as_mut_slice() else {
        return Err("SS015 expected one driver host".into());
    };
    let [package] = app.drivers.as_mut_slice() else {
        return Err("SS015 expected one driver package".into());
    };
    let raw = inputs.get("driver.toml").ok_or("SS015 missing driver manifest")?;
    let portable: ss_config::DriverPackage = toml::from_str(std::str::from_utf8(raw)?)?;
    if package.name != "echo" || json!(portable) != json!(package) {
        return Err("SS015 driver template and manifest disagree".into());
    }
    move_template_file(inputs, "driver.toml", ECHO_MANIFEST)?;
    move_template_file(inputs, "echo.h", "drivers/echo/echo.h")?;
    for src in &mut package.sources {
        let name = format!("drivers/echo/{src}");
        let declared = app.sources.iter_mut().find(|s| *s == src)
            .ok_or("SS015 package source missing from host")?;
        move_template_file(inputs, src, &name)?;
        *declared = name.clone();
        *src = name;
    }
    Ok(())
}

fn arrange_sources(
    p: &mut Project,
    template: &str,
    inputs: &mut BTreeMap<String, Vec<u8>>,
) -> Fallible<()> {
    if template == "driver" {
        arrange_driver(p, inputs)?;
    }
    for app in &mut p.system.apps {
        for src in &mut app.sources {
            if template == "driver" && app.drivers.iter().any(|pkg| pkg.sources.contains(src)) {
                continue;
            }
            let name = format!("apps/{}/{src}", app.name);
            if !ss_config::portable_source(&name) {
                return Err("SS015 unsupported template source layout".into());
            }
            move_template_file(inputs, src, &name)?;
            *src = name;
        }
    }
    // Keep private headers alongside the one application. Shared contracts
    // live under include/ and package headers stay with the package.
    let headers: Vec<_> = inputs.keys()
        .filter(|n| !n.contains('/') && n.ends_with(".h")).cloned().collect();
    for header in headers {
        let name = match p.system.apps.as_slice() {
            [app] => format!("apps/{}/{header}", app.name),
            _ => format!("include/{header}"),
        };
        move_template_file(inputs, &header, &name)?;
    }
    Ok(())
}

fn prepare(root: &Path, args: &Args) -> Fallible<Proposal> {
    let dest = args.dir();
    let template = args.words.get(1).copied().unwrap_or("minimal");
    if !ss_config::identifier(template) || !ss_config::portable_component(template) {
        return Err("SS011 invalid template".into());
    }
    if dest.components().any(|c|matches!(c,Component::Normal(s) if !s.to_str().is_some_and(ss_config::portable_component))){
        return Err("SS014 reserved or non-portable project folder name".into())
    }
    if !args.has("--mcu") && !args.has("--ioc") && ["--db", "--pack", "--header"].iter().any(|key| args.has(key)) {
        return Err("SS003 --db, --header and --pack require an MCU or IOC file".into());
    }
    let fat = super::fat::options(args, template)?;
    let source = root.join("examples").join(template).canonicalize()?;
    if source.parent() != Some(root.join("examples").canonicalize()?.as_path()) {
        return Err("SS011 redirected template".into());
    }
    let original = Text::read(&source)?;
    let mut p = original.project()?;
    let mut description = Value::Null;
    let mut raw = None;
    let mut doc = original.system.parse::<toml_edit::DocumentMut>()?;
    if let Some(name) = dest
        .file_name()
        .and_then(|n| n.to_str())
        .filter(|s| ss_config::identifier(s))
    {
        p.system.name = name.to_owned();
        doc["name"] = toml_edit::value(name);
    }
    let mut pair = Text {
        hardware: original.hardware.clone(),
        system: doc.to_string(),
    };
    if let Some(file) = args.value("--ioc") {
        let path = Path::new(file);
        if !path
            .extension()
            .is_some_and(|x| x.eq_ignore_ascii_case("ioc"))
            || fs::metadata(path)?.len() > 4 * 1024 * 1024
        {
            return Err("SS610 expected a .ioc file of at most 4 MiB".into());
        }
        let source = fs::read_to_string(path)?;
        match ss_config::ioc::parse_board(
            &source,
            args.value("--mcu").map(super::requested_part),
            &ioc::enabled(args)?,
            ioc::board(args)?,
        ) {
            Ok(mut report) => {
                super::native_inputs(args)?;
                ioc::clock_choice(&mut report, args);
                attach(&mut p, &report, args, template)?;
                ioc::seed(&mut p.hardware)?;
                description = json!({"sha256":ss_verify::hash(source.as_bytes()),"clock":report.clock_review,"warnings":report.warnings,
                  "annotations":report.unknown.len(),"active":ioc::enabled(args)?,"device_count":p.hardware.devices.len(),
                  "grants":p.system.apps.iter().map(|a|(&a.name,&a.permissions)).collect::<BTreeMap<_,_>>()});
                raw = Some(source);
                // Write fresh hardware in a stable order, preserve the application's comments.
                pair.hardware = toml::to_string_pretty(&p.hardware)?;
                pair.system = editor::from_model(&original, p)?.system;
            }
            Err(err) if err.starts_with("SS612") => {
                super::cubemx_ioc_options(args)?;
                let resolved = crate::stm32::resolve_target(
                    root,
                    args.value("--mcu").map(super::requested_part),
                    Some(file),
                    args.value("--db"),
                    args.value("--header"),
                    args.value("--pack"),
                )?;
                let pins = super::cubemx_ioc_pins(&resolved["ioc"], &source)?;
                let hw = super::cubemx_hardware(&resolved, "CubeMX-IOC-Standard", pins)?;
                super::cubemx_starter(template, &mut p, hw)?;
                ioc::seed(&mut p.hardware)?;
                description = json!({
                    "sha256": ss_verify::hash(source.as_bytes()),
                    "tier": "cubemx_standard",
                    "warnings": resolved["warnings"],
                    "reference_only": {"instances":resolved["ioc"]["instances"],"clocks":resolved["ioc"]["clocks"]},
                    "clock": {"status":"reset_only","hz":p.hardware.cpu_hz},
                    "active": [],
                    "device_count": 0,
                    "grants": p.system.apps.iter().map(|a| (&a.name, &a.permissions)).collect::<BTreeMap<_, _>>()
                });
                raw = Some(source);
                pair.hardware = toml::to_string_pretty(&p.hardware)?;
                pair.system = editor::from_model(&original, p)?.system;
            }
            Err(e) => return Err(e.into()),
        }
    } else {
        if args.forward().iter().any(|k| {
            k.starts_with("--")
                && !matches!(
                    *k,
                    "--preview"
                        | "--review"
                        | "--mcu"
                        | "--db"
                        | "--header"
                        | "--pack"
                        | "--shared-sdk"
                        | "--embed-sdk"
                        | "--app-folders"
                        | "--fatfs"
                        | "--card-first"
                        | "--card-count"
                        | "--card-write"
                        | "--card-idma"
                        | "--card-wide"
                        | "--card-sdmmc2"
                        | "--card-standard"
                )
        }) {
            return Err("SS003 board, device and clock options require --ioc".into());
        }
        if let Some(part) = args.value("--mcu").map(super::requested_part) {
            if let Some(c) = chip::profile(part) {
                super::native_inputs(args)?;
                if let Some(reason) = super::starter_limit(c, template) {
                    return Err(reason.into());
                }
                let board = starter_board(template, &p, c).ok_or_else(|| {
                    format!("SS015 {template} does not offer this MCU. See ss catalog or use ss port new.")
                })?;
                pair.hardware = toml::to_string_pretty(&board)?;
            } else if part.to_ascii_uppercase().starts_with("STM32") {
                let resolved = crate::stm32::resolve_target(
                    root,
                    Some(part),
                    None,
                    args.value("--db"),
                    args.value("--header"),
                    args.value("--pack"),
                )?;
                let hw = super::cubemx_hardware(&resolved, "CubeMX-Standard", Default::default())?;
                super::cubemx_starter(template, &mut p, hw)?;
                pair.hardware = toml::to_string_pretty(&p.hardware)?;
                if p.system.mode == ss_config::Mode::Protected {
                    pair.system = editor::from_model(&original, p)?.system;
                }
            } else {
                return Err(format!("SS015 {template} does not offer this MCU. See ss catalog or use ss port new.").into());
            }
        }
    }
    let mut p = pair.project()?;
    let mut inputs = BTreeMap::new();
    for entry in fs::read_dir(&source)? {
        let e = entry?;
        let path = e.path();
        if !e.file_type()?.is_file()
            || matches!(
                path.file_name().and_then(|s| s.to_str()),
                Some("system.toml" | "hardware.toml")
            )
        {
            continue;
        }
        if matches!(
            path.extension().and_then(|s| s.to_str()),
            Some("toml" | "c" | "h" | "rs" | "md")
        ) {
            let name = e
                .file_name()
                .into_string()
                .map_err(|_| "SS011 non Unicode template")?;
            inputs.insert(name, fs::read(path)?);
        }
    }
    let card = if fat {
        let details = super::fat::apply(root, args, &mut p, &mut inputs)?;
        pair.hardware = toml::to_string_pretty(&p.hardware)?;
        pair.system = toml::to_string_pretty(&p.system)?;
        pair.project()?.validate()?;
        Some(details)
    } else {
        None
    };
    if args.has("--app-folders") {
        if !super::supports_app_folders(template) || fat {
            return Err("SS015 template does not support --app-folders".into());
        }
        arrange_sources(&mut p, template, &mut inputs)?;
        pair.system = editor::from_model(&pair, p)?.system;
        p = pair.project()?;
    }
    let entry = super::entry::filename(dest);
    inputs.insert(entry.clone(), super::entry::MARKER.to_vec());
    let hashes = inputs
        .iter()
        .map(|(k, b)| (k, ss_verify::hash(b)))
        .collect::<BTreeMap<_, _>>();
    let review = ss_verify::hash(&serde_json::to_vec(&json!([
        template,
        dest,
        pair,
        hashes,
        description
    ]))?);
    let mut result = json!({"template":template,"mcu":p.hardware.mcu,"board":p.hardware.board,"mode":p.system.mode,
        "ioc":description,"review":review,"entry":entry,"created":false});
    if let Some(details) = card {
        result["fatfs"] = details;
    }
    Ok(Proposal {
        pair,
        inputs,
        raw,
        result,
    })
}
fn materialize(dir: &Path, proposal: &Proposal) -> Fallible<()> {
    editor::synced(
        &dir.join("hardware.toml"),
        proposal.pair.hardware.as_bytes(),
    )?;
    editor::synced(&dir.join("system.toml"), proposal.pair.system.as_bytes())?;
    for name in ["apps", "drivers", "include", "tests", "cubemx"] {
        fs::create_dir(dir.join(name))?
    }
    if proposal.inputs.contains_key(ECHO_MANIFEST) {
        fs::create_dir(dir.join("drivers/echo"))?;
    }
    for (name, body) in &proposal.inputs {
        let target = if name.starts_with("apps/") || name.starts_with("include/")
            || (name.starts_with("drivers/") && name != ECHO_MANIFEST)
        {
            crate::source::destination(dir, name)?
        } else {
            dir.join(name)
        };
        editor::synced(&target, body)?;
    }
    let mut p = Project::read(dir)?;
    if let Some(raw) = &proposal.raw {
        editor::synced(&dir.join("cubemx/board.ioc"), raw.as_bytes())?;
        let previous = p.hardware.external.get("ioc.baseline").cloned();
        ioc::initial(dir, &mut p.hardware)?;
        if previous.as_ref() != p.hardware.external.get("ioc.baseline") {
            return Err("SS616 changed IOC baseline".into());
        }
    }
    Ok(())
}

pub(crate) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let args = Args::parse(
        list,
        &[
            "--preview",
            "--ldo",
            "--keep-clock",
            "--shared-sdk",
            "--embed-sdk",
            "--app-folders",
            "--card-write",
            "--card-idma",
            "--card-wide",
            "--card-sdmmc2",
            "--card-standard",
        ],
        &[
            "--mcu",
            "--db",
            "--header",
            "--pack",
            "--fatfs",
            "--card-first",
            "--card-count",
            "--ioc",
            "--owner",
            "--endpoints",
            "--enable",
            "--review",
            "--hse-hz",
            "--hse-mode",
            "--lse-hz",
            "--lse-mode",
            "--pll-source",
            "--vdd-min-mv",
            "--usb-power",
        ],
        1,
        2,
    )?;
    let dest = args.dir();
    if args.has("--preview") && args.has("--review") {
        return Err("SS003 select --preview or --review".into());
    }
    let mut proposal = prepare(root, &args)?;
    let sdk = crate::sdk_link::Selection::new(root, &args)?;
    proposal.result["sdk"] = sdk.describe();
    proposal.result["review"] = json!(ss_verify::hash(&serde_json::to_vec(&proposal.result)?));
    if args.has("--preview") {
        proposal.result["hardware_toml"] = json!(proposal.pair.hardware);
        proposal.result["system_toml"] = json!(proposal.pair.system);
        return Ok(proposal.result);
    }
    if args
        .value("--review")
        .is_some_and(|v| proposal.result["review"] != v)
    {
        return Err("SS617 starter changed since preview".into());
    }
    let empty = || -> Fallible<bool> {
        if !dest.try_exists()? {
            return Ok(false);
        }
        let info = dest.symlink_metadata()?;
        if !info.is_dir() || info.is_symlink() || dest.read_dir()?.next().is_some() {
            return Err("SS012 destination must be empty".into());
        }
        Ok(true)
    };
    let existed = empty()?;
    let name = dest.file_name().ok_or("SS014 choose a project folder")?;
    let parent = dest
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    fs::create_dir_all(parent)?;
    let base = parent.canonicalize()?;
    let path = base.join(name);
    if existed && path.canonicalize()? != path {
        return Err("SS012 redirected project folder".into());
    }
    let staging = base.join(format!(
        ".ss-new-{}-{}",
        std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos()
    ));
    fs::create_dir(&staging)?;
    let mut install = || -> Fallible<()> {
        materialize(&staging, &proposal)?;
        let pin = sdk.materialize(root, &staging)?;
        proposal.result["sdk"]["pin"] = pin;
        if let Some(src) = &proposal.raw {
            if fs::read(args.value("--ioc").unwrap())? != src.as_bytes() {
                return Err("SS617 IOC changed during creation".into());
            }
        }
        if empty()? != existed {
            return Err("SS012 destination changed".into());
        }
        if existed {
            fs::remove_dir(&path)?;
        }
        if let Err(e) = fs::rename(&staging, &path) {
            if existed {
                let _ = fs::create_dir(&path);
            }
            return Err(e.into());
        }
        Ok(())
    };
    if let Err(e) = install() {
        if staging.canonicalize().as_ref().ok() == Some(&staging) {
            let _ = fs::remove_dir_all(&staging);
        }
        return Err(e);
    }
    proposal.result["project"] = json!(crate::build::text(&path));
    proposal.result["created"] = json!(true);
    Ok(proposal.result)
}
