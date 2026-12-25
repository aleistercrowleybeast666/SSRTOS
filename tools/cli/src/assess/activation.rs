//! Probe activation on scratch imports. Never modify the selected set,
//! invent an I2C address, run a build, or load code from a Cube project.
use super::{Args, Fallible, Project, Value};
use crate::{ioc, project, vendor};
use serde_json::json;
use ss_config::ioc::Import;
use std::{collections::BTreeMap, path::Path};

struct Context<'a> {
    root: &'a Path,
    raw: &'a str,
    options: &'a Args<'a>,
    isolated: &'a str,
    // An unavailable CPU/MPU or a reserved budget source cannot be
    // resolved by changing only an endpoint.
    protected_block: Option<String>,
}
fn missing(reason: &str) -> Value {
    json!({"status":"UNKNOWN","reason":reason})
}
fn failure(reason: &str) -> Value {
    if reason.starts_with("SS622 specify an exact endpoint")
        || reason.starts_with("SS622 configure ")
    {
        return missing(reason);
    }
    json!({"status":"FAIL","reason":reason})
}
fn pair(v: Value) -> Value {
    json!({"standard":v,"protected":v})
}
impl Context<'_> {
    fn try_mode(&self, parsed: &Import, args: &Args, protected: bool, name: Option<&str>) -> Value {
        if protected {
            if let Some(reason) = &self.protected_block {
                return failure(reason);
            }
        }
        let template = if protected { self.isolated } else { "minimal" };
        let start = || -> Fallible<Value> {
            let mut p = Project::read(&self.root.join("examples").join(template))?;
            project::activate(&mut p, parsed, args, template)?;
            let app = p.system.apps.first().ok_or("SS622 no starter owner")?;
            let mut result = json!({"status":"PASS","template":template,"owner":app.name});
            if !protected {
                if let Some(device) = name {
                    for api in ["HAL", "LL"] {
                        result[api] = vendor::setup::trial(&p, &app.name, device, api);
                    }
                }
            }
            Ok(result)
        };
        start().unwrap_or_else(|e| failure(&e.to_string()))
    }

    fn probe(&self, enable: &[&str], single: bool) -> Fallible<Value> {
        if enable.is_empty() {
            return Ok(pair(missing("no mapped controllers")));
        }
        let mut check = ss_config::ioc::parse_board(
            self.raw,
            self.options.value("--mcu"),
            enable,
            ioc::board(self.options)?,
        )?;
        ioc::clock_choice(&mut check, self.options);
        // Attachment consumes only the explicit selection, endpoints and
        // clock retention flag. Board overrides were already parsed above.
        let mut list = vec!["--enable".to_owned(), enable.join(",")];
        if self.options.has("--keep-clock") {
            list.push("--keep-clock".to_owned())
        }
        if let Some(ep) = self.options.value("--endpoints") {
            let controls = ep
                .split(',')
                .filter(|x| !single || x.split_once('=').is_some_and(|(k, _)| enable.contains(&k)))
                .collect::<Vec<_>>()
                .join(",");
            if !controls.is_empty() {
                list.extend(["--endpoints".to_owned(), controls])
            }
        }
        let args = Args::parse(&list, &["--keep-clock"], &["--enable", "--endpoints"], 0, 0)?;
        // A disabled or missing controller must not be shown as active.
        if enable.iter().any(|&n| {
            !check
                .hardware
                .devices
                .iter()
                .any(|d| d.name == n && d.settings.get("init") == Some(&1))
        }) {
            return Ok(pair(failure("requested controller did not become active")));
        }
        let name = single.then_some(enable[0]);
        Ok(json!({"standard":self.try_mode(&check,&args,false,name),
                  "protected":self.try_mode(&check,&args,true,name)}))
    }
    fn simulate(&self, enable: &[&str], single: bool) -> Value {
        self.probe(enable, single)
            .unwrap_or_else(|e| pair(failure(&e.to_string())))
    }
}

pub(super) fn assess(
    root: &Path,
    raw: &str,
    parsed: &Import,
    options: &Args,
    info: &Value,
    isolated: &str,
) -> Value {
    let devices = &parsed.hardware.devices;
    let names = devices.iter().map(|d| d.name.as_str()).collect::<Vec<_>>();
    let selected = devices
        .iter()
        .filter(|d| d.settings.get("init") == Some(&1))
        .map(|d| &d.name)
        .collect::<Vec<_>>();
    let profile = ss_config::chip::profile(&parsed.hardware.mcu);
    let reserved = profile
        .and_then(|p| p.budget_timer())
        .filter(|(timer, irq)| {
            parsed.unmapped_devices().contains(*timer)
                || devices
                    .iter()
                    .any(|d| d.name == *timer || d.irq == Some(*irq))
        });
    let protected_block = if info["protected"]["adapter"] != true {
        Some("no qualified MPU, exception and budget combination in this port".to_string())
    } else {
        reserved.map(|(timer, irq)| format!("{timer} / IRQ {irq} reserved for the budget timer"))
    };
    let ctx = Context {
        root,
        raw,
        options,
        isolated,
        protected_block,
    };
    let mut combined = ctx.simulate(&names, false);
    let mut rows = BTreeMap::new();
    let mut properties = 0usize;
    let mut counts = [0, 0];
    // Bound cumulative input parsing in interactive use. The combined
    // configuration and the user's selection are always evaluated.
    let can_repeat = names.len() <= 96 && raw.len().saturating_mul(names.len()) <= 16 * 1024 * 1024;
    for &name in &names {
        let mut row = if can_repeat {
            ctx.simulate(&[name], true)
        } else {
            pair(missing(
                "select this controller explicitly to evaluate a large IOC",
            ))
        };
        row["selected"] = json!(selected.iter().any(|n| n.as_str() == name));
        let annotations = parsed.device_annotations(name);
        properties += annotations.len();
        row["annotations"] = json!(annotations.len());
        row["review_keys"] = json!(annotations.iter().take(12).collect::<Vec<_>>());
        for (idx, side) in ["standard", "protected"].into_iter().enumerate() {
            counts[idx] += usize::from(row[side]["status"] == "PASS");
        }
        rows.insert(name, row);
    }
    combined["scope"]=json!("All mapped controllers together on a fresh single-owner template. Unresolved IPs, middleware and user code are not included.");
    json!({"mapped":names.len(),"selected":selected,"properties_to_review":properties,"mapped_together":combined,"devices":rows,
        "individually_configurable":{"standard":counts[0],"protected":counts[1]},
        "source_sha256":ss_verify::hash(raw.as_bytes()),
        "scope":"Single active controller per row. Other IOC pin and platform constraints remain. PASS is a configuration check only. HAL and LL results are individual Standard polling candidates requiring a separate opt-in and local vendor pack.",
        "automatic_activation":false, "implementation_equivalence":"UNKNOWN"})
}
