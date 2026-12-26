//! Preview then apply one immutable local Cube snapshot. Vendor packages
//! never become an implicit source root or part of the public SDK.
use crate::{
    args::Args,
    editor::{self, Text},
    output, stm32, Fallible, Project,
};
use serde_json::{json, Value};
use ss_config::{
    chip, hardware, routing,
    vendor::{Vendor, VendorApi},
};
use std::{collections::BTreeMap, path::Path};

pub(crate) fn describe(c: &chip::Chip<'_>, p: Option<&Project>) -> Value {
    let v = p.and_then(|p| p.hardware.vendor.as_ref());
    if c.cubemx_standard() {
        let mut controllers = BTreeMap::new();
        if let Some(vendor) = v {
            for (name, api) in &vendor.backends {
                controllers.insert(
                    name.clone(),
                    json!({
                        "backend": api,
                        "path": "direct_extension",
                        "declared": true,
                        "native": false,
                        "pin_free_timer": false,
                        "owner": &vendor.owner,
                        "HAL": {"bridge": false, "extension": true, "protected": false},
                        "LL": {"bridge": false, "extension": true, "protected": false},
                        "protected_requires": "reviewed native peripheral adapter",
                        "physical": "UNKNOWN"
                    }),
                );
            }
        }
        return json!({
            "mcu": c.mcu,
            "tier": "cubemx_standard",
            "protected_cpu_port": c.protected && c.budget_timer().is_some(),
            "target": p.and_then(|proj| proj.hardware.target.as_ref()),
            "controllers": controllers,
            "selection": v,
            "review": Value::Null,
            "default": "HAL/LL Direct Extension (flat Standard)",
            "automatic_fallback": false,
            "limitations": [
                "Reset-clock ports have no compiled native STM32 peripheral database. attach local Cube HAL/LL via ss vendor in flat Standard mode",
                "SSRTOS retains Reset_Handler, vector table, SysTick, PendSV, SVC, and read-only HAL timebase/clock queries",
                "System-owned HAL/LL sources (RCC, Cortex, NVIC, DMA, EXTI, FLASH, PWR) remain excluded",
                "Mixed Rust + C applications can keep app logic/IPC in Rust and call HAL/LL from a companion C unit",
                "Direct HAL/LL is Standard-only. A reviewed reset-clock Protected port covers CPU, MPU and budget compare only"
            ]
        });
    }
    let native = hardware::database(c.mcu);
    let mut devices = native
        .keys()
        .cloned()
        .collect::<std::collections::BTreeSet<_>>();
    for (index, &mask) in c.gpio.iter().enumerate() {
        if mask != 0 {
            devices.insert(format!("GPIO{}", (b'A' + index as u8) as char));
        }
    }
    let pin_free = ss_config::vendor::extensions_for(c);
    devices.extend(pin_free.keys().cloned());
    let controllers=devices.into_iter().map(|name|{
        let standalone=pin_free.contains_key(&name);
        let gpio=name.starts_with("GPIO");
        let spi=routing::spi(&name);
        let i2c=routing::i2c(&name);
        let uart=routing::uart(&name);
        let extension=gpio||uart||["SPI","I2C","ADC","DAC","TIM","CAN","FDCAN"].iter().any(|stem|name.starts_with(stem));
        let selected=v.filter(|v|v.devices.iter().any(|s|p.unwrap().hardware.controller(s)==name));
        let installed=p.and_then(|p|p.hardware.devices.iter().find(|d|d.name==name));
        let choice=if let Some(v)=selected{json!(v.backend(&name))}else if standalone&&installed.is_none(){Value::Null}else{json!("Native")};
        let plane=if selected.is_some(){
            if installed.is_some_and(|d|d.settings.get("init")==Some(&1)){"standard_polling"}else{"direct_extension"}
        }else if standalone&&installed.is_none(){"optional"}else{"native"};
        let has_native=gpio||native.contains_key(&name);
        (name,json!({"backend":choice,"path":plane,"declared":installed.is_some()||selected.is_some(),"native":has_native, "pin_free_timer":standalone,"owner":selected.map(|v|&v.owner),
            "HAL":{"bridge":gpio||uart||spi||i2c,"extension":extension,"protected":false},
            "LL":{"bridge":gpio||uart||spi||i2c && !matches!(c.driver,"f103"|"f407"),"extension":extension,"protected":false},
            "protected_requires":"Native with valid device configuration and permissions",
            "physical":"UNKNOWN"}))
    }).collect::<BTreeMap<_,_>>();
    json!({"mcu":c.mcu,"variant":chip::variant(c.mcu),"controllers":controllers,"selection":v,
      "review":p.map(review), "default":"Native","automatic_fallback":false,"limitations":[
        "HAL and LL require local Cube drivers, flat Standard and exclusive ownership",
        "A bridge uses SSRTOS initialization and a single owner thread for polling. No IRQ, DMA or automatic recovery",
        "SPI scalar bridge requires full duplex, 8-bit data and software NSS. I2C register bridge requires 7-bit targets",
        "An inactive extension uses vendor calls in trusted application code. Review every register access",
        "Preview may reject unsupported pins, modes, aliases or shared resources. No hardware evidence implied"]})
}

/// Transfer only exclusive grants already owned by the selected application.
/// Resolve logical names before comparing, including for a read-only preview.
fn transfer(p: &mut Project, v: &Vendor) -> Vec<String> {
    let mut notice = Vec::new();
    for app in p.system.apps.iter_mut().filter(|a| a.name == v.owner) {
        app.permissions.retain(|g| {
            if g.exclusive && v.backends.contains_key(p.hardware.controller(&g.device)) {
                notice.push(format!("{}: remove exclusive native grant. Vendor owner has direct access to its configured controller",g.device));
                false
            } else {
                true
            }
        });
    }
    notice
}

/// An isolated, static check using the same mapping, transfer and validation
/// path as a preview. Whole-plan and local Cube snapshot checks remain required.
pub(crate) fn trial(p: &Project, owner: &str, name: &str, api: &str) -> Value {
    let attempt = || -> Fallible<Value> {
        let v = mapping(p, &format!("{name}={api}"), owner)?;
        let mut draft = p.clone();
        let grants = transfer(&mut draft, &v).len();
        draft.hardware.vendor = Some(v);
        draft.validate()?;
        let managed = draft
            .hardware
            .devices
            .iter()
            .any(|d| d.name == name && d.settings.get("init") == Some(&1));
        Ok(json!({"status":"CANDIDATE","transfer_grants":grants,
            "path":if managed {"standard_polling"} else {"direct_extension"}}))
    };
    attempt().unwrap_or_else(|e| json!({"status":"BLOCKED","reason":e.to_string()}))
}

pub(crate) fn review(p: &Project) -> Value {
    let mut names = p
        .hardware
        .devices
        .iter()
        .map(|d| d.name.clone())
        .collect::<std::collections::BTreeSet<_>>();
    if let Ok(c) = p.chip() {
        names.extend(ss_config::vendor::extensions_for(&c).into_keys());
    }
    let mut owners = serde_json::Map::new();
    for app in &p.system.apps {
        let mut results = serde_json::Map::new();
        for name in &names {
            let hal = trial(p, &app.name, name, "HAL");
            let ll = trial(p, &app.name, name, "LL");
            results.insert(name.clone(), json!({"HAL":hal,"LL":ll}));
        }
        owners.insert(app.name.clone(), Value::Object(results));
    }
    json!({"scope":"One controller and one owner at a time. Verify the full selection and local Cube sources before switching.",
        "owners":owners, "local_pack":"UNKNOWN", "physical":"UNKNOWN"})
}

fn mapping(p: &Project, raw: &str, owner: &str) -> Fallible<Vendor> {
    let mut names = vec![];
    let mut backends = BTreeMap::new();
    let mut hal = false;
    let mut ll = false;
    for pair in raw.split(',') {
        let (device, kind) = pair
            .split_once('=')
            .ok_or("SS003 use physical=HAL or physical=LL")?;
        let api = match kind {
            "HAL" => {
                hal = true;
                VendorApi::Hal
            }
            "LL" => {
                ll = true;
                VendorApi::Ll
            }
            _ => return Err("SS003 choose exactly HAL or LL for each controller".into()),
        };
        let key = p.hardware.controller(device);
        let chip = p.chip()?;
        let allowed = if chip.cubemx_standard() {
            ss_config::vendor::extension_stem(key).is_some()
        } else {
            p.hardware.devices.iter().any(|d| d.name == key)
                || ss_config::vendor::extensions_for(&chip).contains_key(key)
        };
        if !allowed || backends.insert(key.to_owned(), api).is_some() {
            return Err(format!("SS223 unknown or duplicate hardware controller {device}").into());
        }
        names.push(device.to_owned());
    }
    let api = match (hal, ll) {
        (true, true) => VendorApi::HalLl,
        (true, false) => VendorApi::Hal,
        (false, true) => VendorApi::Ll,
        _ => return Err("SS223 select at least one controller".into()),
    };
    Ok(Vendor {
        api,
        owner: owner.to_string(),
        devices: names,
        backends,
        includes: vec!["drivers/stm32/pending".into()],
        sources: vec![],
    })
}

pub(crate) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let args = Args::parse(
        list,
        &["--apply", "--transfer", "--remove"],
        &[
            "--mcu", "--pack", "--header", "--hal", "--core", "--select", "--owner", "--review",
        ],
        0,
        1,
    )?;
    if let Some(mcu) = args.value("--mcu") {
        if !args.words.is_empty() || list.len() != 2 {
            return Err("SS003 --mcu is for catalog queries only".into());
        }
        return Ok(describe(
            chip::profile(mcu).ok_or("SS612 unknown profile")?,
            None,
        ));
    }
    let dir = args.dir().canonicalize()?;
    let apply = args.has("--apply");
    if apply != args.has("--review") {
        return Err("SS003 preview first, then use --apply --review <digest>".into());
    }
    let _lock = if apply {
        Some(output::lock(&dir)?)
    } else {
        None
    };
    let original = Text::read(&dir)?;
    let mut p = original.project()?;
    let mcu = p.hardware.mcu.clone();
    let _ = p.chip()?;
    if !args.has("--select") && !args.has("--remove") {
        if list.len() != args.words.len() {
            return Err("SS003 expected --select device=HAL,device=LL".into());
        }
        let c = p.chip()?;
        return Ok(describe(&c, Some(&p)));
    }
    let mut notice = vec![];
    let mut snapshot = Value::Null;
    let mut spec = String::new();
    let input = |spec: &str, out: Option<&str>, generation: Option<&str>| -> Fallible<Value> {
        let mut f = vec!["--mcu", mcu.as_str(), "--select", spec];
        for key in ["--pack", "--header", "--hal", "--core"] {
            if let Some(s) = args.value(key) {
                f.extend([key, s])
            }
        }
        if let (Some(dest), Some(token)) = (out, generation) {
            f.extend(["--out", dest, "--generation", token])
        }
        stm32::host(root, "vendor", &f)
    };
    if args.has("--remove") {
        if [
            "--pack",
            "--select",
            "--owner",
            "--transfer",
            "--header",
            "--hal",
            "--core",
        ]
        .iter()
        .any(|k| args.has(k))
        {
            return Err("SS003 --remove cannot be combined with a vendor selection".into());
        }
        if p.hardware.vendor.take().is_none() {
            return Err("SS223 no vendor selection".into());
        }
        notice.push(
            "Existing snapshots stay on disk. Restore any required native grants explicitly."
                .to_string(),
        );
    } else {
        let owner = args.value("--owner").ok_or("SS003 select --owner app")?;
        let mut v = mapping(&p, args.value("--select").unwrap(), owner)?;
        if args.has("--transfer") {
            notice.extend(transfer(&mut p, &v));
        }
        v.validate(&p)?;
        let managed = v
            .bridges(&p)?
            .into_iter()
            .map(|r| r.controller)
            .collect::<Vec<_>>();
        {
            let c = p.chip()?;
            spec = serde_json::to_string(&json!({
                "define": v.cpu_define_for(&p.hardware),
                "family": v.family_name_for(&p.hardware),
                "cpu": c.cpu,
                "cubemx_standard": c.cubemx_standard(),
                "header_sha256": p.hardware.target.as_ref().and_then(|t| t.header_sha256.as_deref()),
                "selection": v.backends,
                "managed": managed
            }))?;
        }
        snapshot = input(&spec, None, None)?;
        v.includes = serde_json::from_value(snapshot["includes"].clone())?;
        v.sources = serde_json::from_value(snapshot["sources"].clone())?;
        p.hardware.vendor = Some(v);
    }
    p.validate()?;
    let after = {
        let c = p.chip()?;
        describe(&c, Some(&p))
    };
    let draft = editor::from_model(&original, p)?;
    let review = ss_verify::hash(&serde_json::to_vec(&json!([
        original.revision(),
        draft,
        &snapshot,
        &notice
    ]))?);
    let mut result = json!({"review":review,"proposed":after,"changes":notice,"snapshot":snapshot,
        "hardware_toml":draft.hardware,"system_toml":draft.system,"applied":false});
    if apply {
        if Some(review.as_str()) != args.value("--review") {
            return Err("SS617 local vendor proposal changed, review it again".into());
        }
        if !args.has("--remove") {
            result["snapshot"] = input(
                &spec,
                Some(dir.to_str().ok_or("SS003 invalid project path")?),
                snapshot["sha256"].as_str(),
            )?;
        }
        result["saved"] = editor::publish(&dir, &original, &draft)?;
        result["applied"] = json!(true)
    }
    Ok(result)
}
