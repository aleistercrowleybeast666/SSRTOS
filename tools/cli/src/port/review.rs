//! Local port-planning hints only. A digest identifies drafts, it does
//! not authenticate a board or replace post-link ss impact and ss verify.
use crate::output;
use serde_json::{json, Value};
use ss_config::{chip, hardware, Hardware, System};
use std::{collections::BTreeSet, fs, path::Path};

const DOMAINS: [(&str, &[&str]); 7] = [
    (
        "target",
        &["startup", "context", "interrupts", "faults", "target_image"],
    ),
    (
        "board",
        &[
            "reset",
            "power",
            "pin_ownership",
            "peripheral_routes",
            "safe_outputs",
        ],
    ),
    (
        "clock",
        &[
            "clock_tree",
            "tick",
            "counter_wrap",
            "budget_stop",
            "response_time",
        ],
    ),
    (
        "memory",
        &["link_map", "mpu", "stack", "dma_reachability", "cache"],
    ),
    (
        "devices",
        &["irq", "dma", "peripheral_routes", "safe_outputs"],
    ),
    (
        "system",
        &["application_impact", "permissions", "budget_stop", "faults"],
    ),
    ("contract", &["template_tests", "adapter_review"]),
];

pub(super) fn digest(value: &Value) -> String {
    ss_verify::hash(&serde_json::to_vec(value).expect("JSON value"))
}

pub(super) fn inputs(
    hw: &Hardware,
    source: &str,
    system: Option<&System>,
    svd: Option<&Value>,
) -> Value {
    let part = hw.chip().ok();
    let timer = part.as_ref().and_then(chip::Chip::budget_timer);
    let tick = system.map(|s| (s.kernel.tick_hz, s.kernel.tickless, s.mode));
    let database = hardware::database(&hw.mcu);
    json!({
        "target":digest(&json!([hw.version,hw.mcu,hw.package,hw.target,part,part.as_ref().map(|c| c.banks())])),
        "board":digest(&json!([hw.board,hw.external,hw.pins])),
        "clock":if hw.sleep_clocks.is_some() {
            digest(&json!([hw.platform,hw.clock,hw.cpu_hz,tick,timer,hw.sleep_clocks]))
        }else{
            digest(&json!([hw.platform,hw.clock,hw.cpu_hz,tick,timer]))
        },
        "memory":digest(&json!([hw.flash_bytes,hw.ram_bytes,hw.ram_bank,
            hw.icache,hw.dcache,hw.sdram])),
        "devices":digest(&json!([hw.devices,hw.bindings,hw.vendor,database,svd.map(|s| &s["sha256"])])),
        "system":ss_verify::hash(source.as_bytes()),
        "contract":digest(&json!([super::CONTRACT,super::TEMPLATE,
            include_str!("capabilities.rs"), include_str!("../port.rs"), include_str!("review.rs")])),
    })
}

fn previous(dir: &Path) -> Result<Value, &'static str> {
    let folder = dir.join(".ss/port");
    let path = folder.join("capabilities.json");
    if !path.try_exists().map_err(|_| "unreadable")? {
        return Err("absent");
    }
    let meta = path.symlink_metadata().map_err(|_| "unreadable")?;
    if !output::managed(&folder).unwrap_or(false)
        || !meta.is_file()
        || meta.len() > 128 * 1024
        || path.canonicalize().ok().as_ref() != Some(&path)
    {
        return Err("invalid");
    }
    let bytes = fs::read(path).map_err(|_| "unreadable")?;
    let mut old: Value = serde_json::from_slice(&bytes).map_err(|_| "invalid")?;
    let seal = old
        .as_object_mut()
        .and_then(|m| m.remove("sha256"))
        .ok_or("invalid")?;
    if old["schema"] != 1 || seal != digest(&old) {
        return Err("invalid");
    }
    if old["status"] != "PASS" {
        return Err("prior_check_incomplete");
    }
    Ok(old)
}

pub(super) fn compare(dir: &Path, current: &Value) -> Value {
    let prior = previous(dir);
    let different = |name: &str| {
        prior
            .as_ref()
            .is_ok_and(|old| old["inputs"][name] != current["inputs"][name])
    };
    let changed: Vec<_> = DOMAINS
        .iter()
        .filter_map(|(k, _)| different(k).then_some(*k))
        .collect();
    let full = prior.is_err()
        || current["status"] != "PASS"
        || different("target")
        || different("contract");
    let repeat: BTreeSet<_> = DOMAINS
        .iter()
        .filter(|(key, _)| full || different(key))
        .flat_map(|(_, checks)| checks.iter().copied())
        .collect();
    json!({
        "scope":"declared_port_inputs", "baseline":prior.err().unwrap_or("available"),
        "review": if full {"full"} else if changed.is_empty() {"unchanged"} else {"incremental"},
        "changed":changed, "repeat":repeat,
        "excludes":["implementation sources", "build outputs", "physical observations"]
    })
}
