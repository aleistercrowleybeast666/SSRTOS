//! Static APB clock policy during ordinary WFI. No stop-mode entry,
//! run-time RCC API, voltage changes or modification of SCB sleep bits.
mod map;

use super::{Chip, Project, Result};
use crate::{hardware, validate::error};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Debug, Default, Serialize, Deserialize, JsonSchema)]
#[serde(default, deny_unknown_fields)]
pub struct SleepClocks {
    pub gate_unused: bool,
    pub keep: Vec<String>,
    pub gate: Vec<String>,
}

#[derive(Debug, Clone, Default, Serialize)]
pub struct SleepPlan {
    pub keep: Vec<&'static str>,
    pub gate: Vec<&'static str>,
    pub steps: Vec<[u32; 3]>,
}

fn available(chip: &Chip<'_>) -> BTreeMap<&'static str, (u32, u8)> {
    let key = chip.clock_key();
    let db = hardware::installed(chip.mcu);
    map::GATES
        .iter()
        .filter_map(|&(family, name, register, bit)| {
            (key == family && db.contains_key(name)).then_some((name, (register, bit)))
        })
        .collect()
}

pub fn sleep_controllers(chip: &Chip<'_>) -> Vec<&'static str> {
    available(chip).into_keys().collect()
}

impl Project {
    pub fn sleep_plan(&self) -> Result<SleepPlan> {
        let mut plan = SleepPlan::default();
        let hw = &self.hardware;
        let Some(options) = &hw.sleep_clocks else {
            return Ok(plan);
        };
        let chip = self.chip()?;
        let map = available(&chip);
        let bad = |why: &str| error("SS221", "sleep_clocks", why);
        if map.is_empty() {
            return Err(bad("no APB sleep clock adapter for this target"));
        }
        let mut requested = BTreeSet::new();
        for name in options.keep.iter().chain(&options.gate) {
            if !map.contains_key(name.as_str()) || !requested.insert(name.as_str()) {
                return Err(bad(&format!(
                    "unknown or duplicate sleep controller {name}"
                )));
            }
        }
        let mut words = BTreeMap::<u32, (u32, u32)>::new();
        for (name, (addr, bit)) in map {
            let reserved = chip.budget_timer().is_some_and(|(t, _)| t == name)
                || hw.devices.iter().any(|d| hw.controller(&d.name) == name)
                || hw.bindings.values().any(|n| n == name)
                || hw.vendor.as_ref().is_some_and(|v| {
                    v.backends
                        .keys()
                        .chain(&v.devices)
                        .any(|n| hw.controller(n) == name)
                });
            let force_off = options.gate.iter().any(|x| x == name);
            if reserved && force_off {
                return Err(bad(&format!(
                    "{name} is assigned or reserved and must run in sleep"
                )));
            }
            let on = reserved || options.keep.iter().any(|x| x == name);
            if !on && !force_off && !options.gate_unused {
                continue;
            }
            let (mask, value) = words.entry(addr).or_default();
            let flag = 1u32 << bit;
            if *mask & flag != 0 {
                return Err(bad("duplicate physical sleep clock gate"));
            }
            *mask |= flag;
            if on {
                *value |= flag;
                plan.keep.push(name);
            } else {
                plan.gate.push(name);
            }
        }
        if words.is_empty() {
            return Err(bad(
                "no selected APB sleep clocks. Remove sleep_clocks or choose controllers",
            ));
        }
        plan.steps = words
            .into_iter()
            .map(|(addr, (mask, value))| [addr, mask, value])
            .collect();
        Ok(plan)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn checked_header_maps_are_unambiguous_and_match_runtime_bits() {
        for c in crate::chip::PROFILES {
            let mut used = BTreeSet::new();
            for (name, (reg, bit)) in available(c) {
                let hw = crate::routing::instance(c.clock_key(), name).unwrap();
                let offset = match c.driver {
                    "h743" => 0x28,
                    "f407" | "g474" => 0x20,
                    "c031" | "c071" | "g071" => 0x10,
                    _ => panic!("{}", c.mcu),
                };
                assert_eq!(reg, hw.enable + offset, "{} {name}", c.mcu);
                assert_eq!(bit, hw.bit);
                assert!(used.insert((reg, bit)));
            }
        }
    }

    #[test]
    fn vendor_legacy_devices_and_backends_are_kept_in_sleep() {
        let mut p: Project = crate::Project::parse(
            r#"
version = 1
mcu = "STM32F407VGT6"
package = "LQFP100"
board = "test"
cpu_hz = 16000000
flash_bytes = 1048576
ram_bytes = 131072

[sleep_clocks]
gate_unused = true

[bindings]
aux_uart = "USART2"

[[devices]]
name = "USART2"
pins = ["PA2", "PA3"]
settings = { init = 0 }

[pins]
PA2 = "USART2_TX"
PA3 = "USART2_RX"

[vendor]
api = "HAL"
owner = "app"
devices = ["aux_uart"]
includes = ["drivers/stm32/inc"]
sources = []
"#,
            r#"
version = 1
name = "sleep_vendor"
mode = "Standard"

[kernel]
tick_hz = 1000

[build]
opt = "s"

[[apps]]
name = "app"
sources = ["app.c"]
threads = [{ entry = "App_Run", priority = 1, stack_bytes = 1024 }]
"#,
        )
        .unwrap();
        let plan = p.sleep_plan().unwrap();
        assert!(plan.keep.contains(&"USART2"));
        assert!(!plan.gate.contains(&"USART2"));
        p.hardware.sleep_clocks.as_mut().unwrap().gate = vec!["USART2".into()];
        assert!(p.sleep_plan().is_err());
    }
}
