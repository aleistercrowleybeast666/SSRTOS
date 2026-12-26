//! Derive the active design from the same project and target tables as
//! ss validate. Neither user annotations nor a generated snapshot can grant
//! an implementation. A static match says nothing about a board observation.
use serde::Serialize;
use serde_json::{json, Value};
use ss_config::{chip, hardware, Hardware, Mode, Project, System};
use std::collections::BTreeMap;

#[derive(Serialize)]
struct Check {
    supported: Option<bool>,
    required: bool,
    active: Option<bool>,
    status: &'static str,
    source: &'static str,
}

impl Check {
    fn new(
        supported: Option<bool>,
        required: bool,
        selected: bool,
        valid: bool,
        source: &'static str,
    ) -> Self {
        let active = supported
            .filter(|_| valid)
            .map(|present| present && selected);
        let status = match (required, supported, selected, active) {
            (false, ..) => "N/A",
            (_, Some(false), ..) | (_, _, false, _) => "FAIL",
            (_, _, _, Some(true)) => "PASS",
            _ => "UNKNOWN",
        };
        Self {
            supported,
            required,
            active,
            status,
            source: if supported.is_none() {
                "tools/port/interfaces.rs.in"
            } else {
                source
            },
        }
    }
}

fn arm(c: &chip::Chip<'_>) -> bool {
    matches!(
        c.driver,
        "c031"
            | "c071"
            | "g071"
            | "f103"
            | "f407"
            | "g474"
            | "h743"
            | "v6m"
            | "v7m"
            | "v7em"
            | "v8base"
            | "v8m"
            | "v81m"
    )
}

fn scope(c: Option<&chip::Chip<'_>>) -> &'static str {
    match c {
        None => "draft",
        Some(c) if c.bare() => "experimental",
        Some(c) if c.cpu_reference() => "cpu_reference",
        Some(c) if c.cubemx_standard() => "cubemx_standard",
        Some(c) if arm(c) => "board_plan",
        _ => "unmapped",
    }
}

fn timer_free(hw: &Hardware, timer: Option<(&str, u16)>) -> bool {
    timer.is_some_and(|(name, irq)| {
        !hw.devices
            .iter()
            .any(|d| d.name == name || d.irq == Some(irq))
    })
}

struct Selection<'a> {
    hw: &'a Hardware,
    system: Option<&'a System>,
    project: Option<&'a Project>,
}

impl Selection<'_> {
    fn protected(&self) -> bool {
        self.system.is_some_and(|s| s.mode == Mode::Protected)
    }

    fn checks(&self) -> BTreeMap<&'static str, Check> {
        let hw = self.hw;
        let chip = self.project.map_or_else(|| hw.chip(), Project::chip).ok();
        let target = chip.as_ref().filter(|c| !c.bare());
        let cortex = target.map(arm);
        let core = !chip.is_some_and(|c| c.bare());
        let kernel = self.system.map(|s| &s.kernel);
        let isolated = kernel.is_some_and(|k| k.mpu);
        let protected = self.protected();
        let mpu = target.map(|c| arm(c) && c.supports_mpu());
        let timer = target.and_then(chip::Chip::budget_timer);
        let precise = target.map(|c| arm(c) && c.protected && timer.is_some());
        let cache = target.map(|c| c.driver == "h743");
        let dma = target.map(|c| hardware::database(c.mcu).values().any(|d| d.dma.is_some()));
        let uses_dma = hw.devices.iter().any(|d| d.dma.is_some());
        let uses_cache = hw.icache || hw.dcache;
        let recovery = isolated && kernel.is_some_and(|k| k.recovery);
        let compare = protected && timer_free(hw, timer) && kernel.is_some_and(|k| !k.tickless);
        let valid = self.project.is_some();
        let mut table = BTreeMap::new();
        let mut add = |id, support, need, selected, source| {
            table.insert(id, Check::new(support, need, selected, valid, source));
        };
        let entry = if target.is_some_and(chip::Chip::thumb1) {
            "arch/arm/entry_v6m.S"
        } else {
            "arch/arm/entry.S"
        };
        for id in ["context_switch", "irq_mask", "fault_entry"] {
            add(id, cortex, core, core, entry);
        }
        // Single-core serialization makes no claim about lock-free atomics.
        for id in ["atomic_kernel_updates", "memory_barriers", "tick_source"] {
            add(id, cortex, core, core, "arch/arm/runtime.rs");
        }
        for id in ["mpu", "unprivileged_return"] {
            add(id, mpu, protected || isolated, isolated, "arch/arm/mpu.rs");
        }
        add(
            "fault_recovery",
            mpu,
            protected || recovery,
            recovery,
            "arch/arm/mpu.rs",
        );
        add(
            "counter",
            precise,
            protected,
            compare,
            "platform/stm32/src/budget.rs",
        );
        add(
            "budget_compare",
            precise,
            protected,
            compare,
            "arch/arm/quota.rs",
        );
        add("cache", cache, uses_cache, uses_cache, "arch/arm/cache.rs");
        add(
            "dma_mapping",
            dma,
            uses_dma,
            uses_dma,
            "tools/config/src/hardware.rs",
        );
        let needs_sync = uses_dma && hw.dcache;
        add(
            "dma_cache_sync",
            cache,
            needs_sync,
            needs_sync,
            "arch/arm/cache.rs",
        );
        table
    }
}

fn summary(checks: &BTreeMap<&str, Check>, valid: bool, applies: bool) -> &'static str {
    if !valid || checks.values().any(|c| c.status == "FAIL") {
        "FAIL"
    } else if !applies {
        "N/A"
    } else if checks.values().any(|c| c.status == "UNKNOWN") {
        "UNKNOWN"
    } else {
        "PASS"
    }
}

pub(super) fn describe(
    hw: &Hardware,
    source: &str,
    project: Option<&Project>,
    svd: Option<&Value>,
    differences: &[String],
) -> Value {
    let chip = project.map_or_else(|| hw.chip(), Project::chip).ok();
    let chip_ref = chip.as_ref();
    // Allow inspect to explain a rejected Protected request. Do not treat
    // successfully parsed TOML as a validated project.
    let draft = project
        .is_none()
        .then(|| toml::from_str::<System>(source).ok())
        .flatten();
    let system = project.map(|p| &p.system).or(draft.as_ref());
    let selected = Selection {
        hw,
        system,
        project,
    };
    let checks = selected.checks();
    let timer = chip_ref.and_then(chip::Chip::budget_timer);
    let standard = chip_ref.map(|c| arm(c) || c.bare());
    let protected = chip_ref.map(|c| arm(c) && c.protected && c.supports_mpu() && timer.is_some());
    let valid = project.is_some() && differences.is_empty();
    let status = summary(&checks, valid, !chip_ref.is_some_and(|c| c.bare()));
    let active = project
        .and_then(|p| p.resolve_devices().ok())
        .map(|devices| {
            hw.devices
                .iter()
                .zip(devices)
                .filter(|(_, d)| d.enabled)
                .map(|(d, _)| d.name.as_str())
                .collect::<Vec<_>>()
        });
    let physical = chip_ref.is_some_and(|c| arm(c) && !c.cpu_reference());
    let timer_info = timer.map(|(name, irq)| {
        json!({
            "name": name, "irq": irq, "bits": 32, "channel": 1,
            "clock_hz":chip_ref.and_then(|c| hw.clock_rates(c).ok()).and_then(|r| r.budget_hz), "exclusive":true,
            "active":checks["budget_compare"].active
        })
    });
    let mut result = json!({
        "schema":1, "scope":scope(chip_ref), "mcu":hw.mcu, "board":hw.board,
        "mode":system.map(|s| s.mode), "status":status,
        "supports":{"standard":standard, "protected":protected},
        "checks":checks, "active_devices":active, "budget_timer":timer_info,
        "svd_status":if svd.is_none() {"N/A"} else if differences.is_empty() {"PASS"} else {"FAIL"},
        "hardware_status":if physical || chip_ref.is_none() {"UNKNOWN"} else {"N/A"},
        "simulation":{"machine":chip_ref.and_then(|c| c.simulation),
            "scope":chip_ref.map(|c| c.simulation_scope), "hardware_compare":"N/A"},
        "assumptions":[
            "Serialize kernel changes against all participating exception paths",
            "Use the declared clock and keep both active time sources running during idle",
            "Reserve the selected memory, IRQ, DMA and peripheral resources before dispatch",
            "Recheck the physical board, errata and timing with the final image"
        ],
        "inputs":super::review::inputs(hw, source, system, svd),
    });
    result["sha256"] = super::review::digest(&result).into();
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_registered_target_has_an_explicit_scope() {
        for c in chip::PROFILES {
            assert_ne!(scope(Some(c)), "unmapped", "{}", c.mcu);
            if c.protected {
                assert!(arm(c) && c.mpu && !c.cpu_reference());
                let (_, irq) = c.budget_timer().expect("missing compare adapter");
                assert!(irq < c.irq_count);
            }
        }
        let mut future = chip::PROFILES[0];
        future.driver = "unreviewed";
        assert_eq!(scope(Some(&future)), "unmapped");
        assert!(!arm(&future));
    }

    #[test]
    fn unknown_and_disabled_requirements_cannot_pass() {
        let item = |support, required, selected, valid| {
            Check::new(support, required, selected, valid, "test")
        };
        assert_eq!(item(None, true, true, true).status, "UNKNOWN");
        assert_eq!(item(Some(true), true, true, false).status, "UNKNOWN");
        assert_eq!(item(Some(true), true, false, true).status, "FAIL");
        assert_eq!(item(Some(false), true, true, true).status, "FAIL");
        assert_eq!(item(Some(false), false, false, true).status, "N/A");
        assert_eq!(item(Some(true), true, true, true).active, Some(true));
    }
}
