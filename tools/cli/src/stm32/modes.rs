//! Stock STM32 starter eligibility and narrowly scoped historical evidence.
//! These labels cannot be used as a build, verification or flash authorization.
use crate::{project, Fallible};
use serde_json::{json, Value};
use ss_config::chip::{self, reset, Chip};
use std::collections::BTreeMap;

// Existing callers use --class and classification.key. Keep those values
// as a compatibility projection, separate from the selectable modes.
const CAPABILITIES: [&str; 3] = ["unavailable", "standard_only", "standard_protected"];
const EVIDENCE: [&str; 4] = ["starter", "linked", "grouped", "board"];

pub(super) const KEYS: [&str; 4] = [
    "unavailable",
    "standard_only",
    "protected_capable",
    "protected_board_verified",
];

fn historical(mcu: &str) -> Option<Value> {
    // The old G474 ran a *smaller* RC link profile on an RE. Never credit an
    // RC board, full-density RE layout, replacement board or current binary.
    let (run, profile, elf) = match mcu {
        "STM32F407VET6" => (
            "f407ve-quota",
            mcu,
            "7477f79b8a53bccc6b29962a9a0a02fb9c00efd90f2f60cf24538f9a651d8459",
        ),
        "STM32G474RET6" => (
            "g474rc-quota",
            "STM32G474RCT6",
            "e2effd051162db6583610b6ab474c9220da27dc77dcb44629d9f13f474de1037",
        ),
        "STM32H743ZIT6" => (
            "h743zi-quota",
            mcu,
            "57cadfc8b47111ebc398987536e4181b5e00a582d0fe21d25bcc3fe28191db53",
        ),
        _ => return None,
    };
    Some(
        json!({"source":"tests/acceptance/checkpoints/B3.json","run":run,
        "hardware":mcu,"compiled_as":profile,"elf_sha256":elf,
        "scope":"historical Protected quota run only, HSI, matched image",
        "applies_to_current_board":false}),
    )
}

fn classify(
    key: &str,
    reason: Option<&str>,
    template: Option<&str>,
    evidence: Option<Value>,
    part: Option<&str>,
) -> Value {
    let capability = if template.is_some() {
        CAPABILITIES[2]
    } else {
        key
    };
    let mut badges = Vec::new();
    if let Some(part) = part {
        badges.push(EVIDENCE[0]);
        if template.is_some() && super::evidence::LINKED.binary_search(&part).is_ok() {
            badges.push(EVIDENCE[1]);
            if super::evidence::GROUPED.binary_search(&part).is_ok() {
                badges.push(EVIDENCE[2]);
            }
        }
        if evidence.is_some() {
            badges.push(EVIDENCE[3]);
        }
    }
    json!({"key":key,"capability":capability,"evidence":badges,"evidence_reference":part,
        "standard_possible":key!=KEYS[0],"protected_possible":template.is_some(),
        "protected_template":template,"blocker":reason,"historical_reference":evidence,
        "scope":"stock starters only","current_board":"UNKNOWN"})
}

pub(crate) fn below_minimum() -> Value {
    classify(KEYS[0], Some("below_minimum_memory"), None, None, None)
}

fn blocker(c: &Chip) -> &'static str {
    if c.protected && c.budget_timer().is_some() {
        return "protected_image_overflow";
    }
    if c.cubemx_standard() && reset::reviewed_reference(c.mcu) {
        return "port_identity_mismatch";
    }
    if c.thumb1() && c.cpu != "cortex-m0plus" {
        return "thumb1_port";
    }
    if reset::multicore(c.mcu) {
        return "second_core";
    }
    if c.cpu == "cortex-m55" {
        return "pmsav8_port";
    }
    if c.mcu.starts_with("STM32F1") {
        return "f1_compare";
    }
    if c.ram_bytes < 28 * 1024 || c.flash_bytes < 64 * 1024 {
        return "protected_starter_memory";
    }
    if c.mcu.starts_with("STM32G070") || c.mcu.starts_with("STM32G0B0") {
        return "no_tim2";
    }
    if c.mcu.starts_with("STM32WB0") || c.mcu.starts_with("STM32WL3") {
        return "timer_width";
    }
    if c.mcu.starts_with("STM32F3") {
        return "f3_mpu";
    }
    if c.mcu.starts_with("STM32L1") {
        return "l1_compare";
    }
    "no_reviewed_binding"
}

pub(crate) fn classification(c: &Chip) -> Value {
    if !c.mcu.starts_with("STM32") {
        return Value::Null;
    }
    // A grade alias can cite its catalogue reference. Only an exact MCU
    // named in historical() can receive the physical record.
    let part = if c.cubemx_standard() {
        reset::canonical_name(c.mcu)
    } else {
        Some(c.mcu)
    };
    let template = project::protected_template(c);
    if !(c.protected && c.supports_mpu() && c.compare_bank().is_some())
        || project::starter_limit(c, template).is_some()
    {
        return classify(KEYS[1], Some(blocker(c)), None, None, part);
    }
    let evidence = historical(c.mcu);
    let key = if evidence.is_some() { KEYS[3] } else { KEYS[2] };
    classify(key, None, Some(template), evidence, part)
}

fn row(c: &Chip, family: &str) -> Value {
    let geometry = c
        .compare_bank()
        .zip(c.budget_timer())
        .and_then(|(b, t)| b.binding(t));
    json!({"part":c.mcu, "cpu":c.cpu, "fpu":c.fpu, "family":family, "package":c.package,
           "ram_bytes":c.ram_bytes, "code_bytes":c.flash_bytes, "irq_count":c.irq_count,
           "clock_hz":c.clock_hz,"reset_source":c.reset_source(), "rust_target":c.target,
           "native":!c.cubemx_standard(), "secondary_condition":c.secondary_condition(), "budget_timer":c.budget_timer(),"compare":geometry,
           "classification":classification(c)})
}

pub(super) fn filtered(
    filter: &str,
    class: Option<&str>,
    capability: Option<&str>,
    badge: Option<&str>,
) -> Fallible<Value> {
    if capability.is_some_and(|k| !CAPABILITIES.contains(&k)) {
        return Err(format!("SS003 --capability expects {}", CAPABILITIES.join(", ")).into());
    }
    if badge.is_some_and(|k| !EVIDENCE.contains(&k)) {
        return Err(format!("SS003 --evidence expects {}", EVIDENCE.join(", ")).into());
    }
    if class.is_some_and(|k| !KEYS.contains(&k)) {
        return Err(format!("SS003 --class expects {}", KEYS.join(", ")).into());
    }
    let pattern = filter.to_ascii_uppercase();
    let mut matches = BTreeMap::new();
    let mut totals = BTreeMap::from(KEYS.map(|k| (k.to_owned(), 0u32)));
    let mut available = BTreeMap::from(CAPABILITIES.map(|k| (k.to_owned(), 0u32)));
    let mut counts = BTreeMap::from(EVIDENCE.map(|k| (k.to_owned(), 0u32)));
    let mut add = |key: &str, item: Value| -> Fallible<()> {
        let category = item["classification"]["key"]
            .as_str()
            .ok_or("SS620 no stock classification")?;
        let info = &item["classification"];
        let mode = info["capability"].as_str().ok_or("SS620 missing mode")?;
        let badges = info["evidence"]
            .as_array()
            .ok_or("SS620 missing evidence")?;
        if class.is_none_or(|k| k == category)
            && capability.is_none_or(|k| k == mode)
            && badge.is_none_or(|k| badges.iter().any(|v| v == k))
        {
            *available.get_mut(mode).ok_or("SS620 invalid mode")? += 1;
            for k in badges {
                *counts
                    .get_mut(k.as_str().unwrap_or_default())
                    .ok_or("SS620 invalid evidence")? += 1;
            }
            *totals
                .get_mut(category)
                .ok_or("SS620 missing classification")? += 1;
            if matches.insert(key.to_owned(), item).is_some() {
                return Err(format!("SS620 duplicate STM32 record {key}").into());
            }
        }
        Ok(())
    };
    for c in chip::PROFILES.iter().filter(|c| c.mcu.starts_with("STM32")) {
        if c.mcu.contains(&pattern) || format!("{}X", &c.mcu[..12]).contains(&pattern) {
            add(c.mcu, row(c, &c.mcu[..7]))?;
        }
    }
    for (name, cpu, family, flash, ram, _) in reset::catalog() {
        if !name.to_ascii_uppercase().contains(&pattern)
            && reset::canonical_name(&pattern) != Some(name)
        {
            continue;
        }
        let (package, d) = reset::reference(name).ok_or("SS620 invalid stock target")?;
        let item = if ram < 4 || flash < 4 {
            json!({"part":name,"cpu":cpu,"family":family,"package":package,
                   "ram_bytes":ram*1024,"code_bytes":flash*1024,"native":false,
                   "classification":below_minimum()})
        } else {
            row(&d.resolve(name, package)?, family)
        };
        add(name, item)?;
    }
    Ok(
        json!({"source":"embedded","database":reset::version(),"totals":totals,
        "capability_totals":available, "evidence_totals":counts,
        "count":matches.len(),"matches":matches.into_values().collect::<Vec<_>>(),
        "scope":"STM32 Cortex-M starter references, not present board, application or driver guarantees"}),
    )
}

/// The editor needs the order references only. Full reasons are resolved by
/// assess, so a UI cache cannot substitute for the validated project data.
pub(crate) fn summary() -> Fallible<Value> {
    let stock = filtered("", None, None, None)?;
    let mut capabilities = BTreeMap::from(CAPABILITIES.map(|k| (k, Vec::new())));
    let mut badges = BTreeMap::from(EVIDENCE.map(|k| (k, Vec::new())));
    let mut groups = BTreeMap::from(KEYS.map(|k| (k, Vec::new())));
    for row in stock["matches"]
        .as_array()
        .ok_or("SS620 missing STM32 rows")?
    {
        let c = &row["classification"];
        capabilities
            .get_mut(c["capability"].as_str().unwrap_or_default())
            .ok_or("SS620 invalid mode")?
            .push(&row["part"]);
        for key in c["evidence"].as_array().ok_or("SS620 missing evidence")? {
            badges
                .get_mut(key.as_str().unwrap_or_default())
                .ok_or("SS620 invalid evidence")?
                .push(&row["part"]);
        }
        let class = row["classification"]["key"]
            .as_str()
            .ok_or("SS620 missing STM32 class")?;
        groups
            .get_mut(class)
            .ok_or("SS620 invalid STM32 class")?
            .push(&row["part"]);
    }
    Ok(
        json!({"capabilities":capabilities,"evidence":badges,"classes":groups,"count":stock["count"],"database":stock["database"]}),
    )
}

/// No vendor file is read on the default MCU-only path. An explicit database,
/// pack, header or IOC is always parsed and checked instead.
pub(super) fn embedded(part: &str) -> Option<Value> {
    let name = reset::canonical_name(part)?;
    let upper = part.to_ascii_uppercase();
    let mcu = if name.eq_ignore_ascii_case(&upper) {
        name
    } else {
        &upper
    };
    let (package, t) = reset::reference(mcu)?;
    let ram = t.ram_window(mcu).ok()?;
    let tiny = ram < 4096 || t.flash_max_bytes < 4096;
    let chip = t.resolve(mcu, package).ok();
    let multicore = reset::multicore(mcu);
    let mut warnings =
        vec!["Review boot, memory and clock conditions on the actual board before use"];
    if multicore {
        warnings.push("Primary CPU only. Keep the other core stopped");
    }
    if t.family == "STM32N6" {
        warnings.push("No internal flash. RAM boot by FSBL or debugger");
    }
    if ram < 8192 {
        warnings.push("Limited RAM. Check the linked image, MSP and thread stacks");
    }
    Some(
        json!({"schema":1,"part":mcu,"reference":name,"package":package,"family":t.family,
        "supported_mcu":true,"reason":tiny.then_some("SS203 recognized device below the 4096 byte minimum for RAM or code space"),
        "tier":"cubemx_standard","origin":"embedded","target":t,"starter_ram_bytes":ram,
        "multicore":multicore,"code_in_ram":t.family=="STM32N6","warnings":warnings,
        "driver":chip.as_ref().map(|c|c.driver),"rust_target":chip.as_ref().map(|c|c.target),
        "cmsis_header":Value::Null}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reset_clock_ioc_digest_has_no_device_authority() {
        use crate::Project;
        let root =
            std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../examples/protected_app");
        let mut p = Project::read(&root).unwrap();
        let t = embedded("STM32L476RGT6").unwrap();
        let hw = project::cubemx_hardware(
            &t,
            "CubeMX-IOC-Standard",
            BTreeMap::from([("PA2".to_owned(), "USART2_TX".to_owned())]),
        )
        .unwrap();
        project::cubemx_starter("protected_app", &mut p, hw).unwrap();
        crate::ioc::seed(&mut p.hardware).unwrap();
        p.validate().unwrap();
        assert!(p.hardware.devices.is_empty() && p.system.apps[0].permissions.is_empty());
        for (k, v) in [
            ("ioc.baseline", "x".repeat(64)),
            ("ioc.baseline", "a".repeat(63)),
            ("ioc.other", "0".repeat(64)),
            ("USART2", "0".repeat(64)),
        ] {
            let mut changed = p.clone();
            changed.hardware.external.insert(k.into(), v);
            assert!(changed
                .validate()
                .unwrap_err()
                .to_string()
                .contains("SS407"));
        }
        let mut bound = p.clone();
        bound
            .hardware
            .bindings
            .insert("serial".into(), "USART2".into());
        assert!(bound.validate().unwrap_err().to_string().contains("SS407"));
        {
            let mut changed = p;
            changed.hardware.icache = true;
            assert!(changed.validate().is_err());
            changed.hardware.icache = false;
            changed.hardware.dcache = true;
            assert!(changed.validate().is_err());
        }
    }

    #[test]
    fn catalog_matches_actual_starter_admission_for_every_order() {
        let examples = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../examples");
        let load = |template: &str| crate::Project::read(&examples.join(template)).unwrap();
        let base = load("minimal");
        let normal = load("protected_app");
        let small = load("protected_small");
        let mut seen = [0usize; 3];
        for c in chip::PROFILES.iter().filter(|c| c.mcu.starts_with("STM32")) {
            let info = classification(c);
            assert!(
                project::starter_board("minimal", &base, c).is_some(),
                "{}",
                c.mcu
            );
            let name = project::protected_template(c);
            let p = if name == "protected_small" {
                &small
            } else {
                &normal
            };
            let accepted = project::starter_board(name, p, c).is_some();
            assert_eq!(info["protected_possible"], accepted, "{}", c.mcu);
            seen[0] += 1;
            seen[1] += usize::from(accepted);
        }
        for (part, ..) in reset::catalog() {
            let t = embedded(part).unwrap();
            let hw = project::cubemx_hardware(&t, "CubeMX-Standard", Default::default());
            if t["reason"].is_string() {
                assert!(hw.is_err(), "{part}");
                seen[2] += 1;
                continue;
            }
            let hw = hw.unwrap();
            let c = hw.chip().unwrap();
            let info = classification(&c);
            project::cubemx_starter("minimal", &mut base.clone(), hw.clone())
                .unwrap_or_else(|e| panic!("{part} minimal {e}"));
            let name = project::protected_template(&c);
            let mut p = if name == "protected_small" {
                small.clone()
            } else {
                normal.clone()
            };
            let protected = project::cubemx_starter(name, &mut p, hw);
            assert_eq!(
                info["protected_possible"],
                protected.is_ok(),
                "{part} {name} {protected:?}"
            );
            seen[0] += 1;
            seen[1] += usize::from(protected.is_ok());
        }
        assert_eq!(seen, [2420, 1704, 22]);
    }

    #[test]
    fn compact_starters_reserve_the_whole_exception_stack() {
        let examples = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../examples");
        for (name, kib, app, user_stack, guard) in [
            ("STM32C071CBUxN", 24, 4096, 2048, 256),
            ("STM32G411C8T6", 22, 2048, 1536, 32),
            ("STM32F373CBT6", 24, 4096, 2048, 32),
        ] {
            let record = embedded(name).unwrap_or_else(|| panic!("missing {name}"));
            let hw =
                project::cubemx_hardware(&record, "CubeMX-Standard", Default::default()).unwrap();
            let mut p = crate::Project::read(&examples.join("protected_small")).unwrap();
            project::cubemx_starter("protected_small", &mut p, hw).unwrap();
            let c = p.chip().unwrap();
            assert!(c.compact_protected_ram());
            assert_eq!(
                c.isolated_kernel_reserve(ss_config::Mode::Standard),
                24 * 1024
            );
            assert_eq!(c.mpu_guard_bytes(), guard);
            assert_eq!(p.hardware.ram_bytes, kib * 1024);
            assert_eq!(p.system.apps[0].ram_bytes, app);
            assert_eq!(p.system.apps[0].threads[0].stack_bytes, user_stack);
            for sim in [false, true] {
                let map = c.memory(sim, p.hardware.ram_bank);
                let part = &p.partitions_for(sim).unwrap()[0];
                assert_eq!(part.ram, map.ram + 20 * 1024);
                assert_eq!(part.ram + app, map.ram + kib * 1024);
            }
            p.system.apps[0].ram_bytes *= 2;
            assert!(p.validate().unwrap_err().to_string().contains("SS405"));
        }
    }

    fn list(filter: &str, class: Option<&str>) -> Fallible<Value> {
        filtered(filter, class, None, None)
    }

    #[test]
    fn capabilities_and_evidence_are_independent() {
        let v = filtered("", None, None, None).unwrap();
        assert_eq!(
            v["capability_totals"],
            json!({"unavailable":22,"standard_only":716,"standard_protected":1704})
        );
        assert_eq!(
            v["evidence_totals"],
            json!({"starter":2420,"linked":687,"grouped":81,"board":3})
        );
        let stock = summary().unwrap();
        for (field, total) in [
            ("capabilities", "capability_totals"),
            ("evidence", "evidence_totals"),
        ] {
            for (k, members) in stock[field].as_object().unwrap() {
                assert_eq!(
                    members.as_array().unwrap().len() as u64,
                    v[total][k].as_u64().unwrap()
                );
            }
        }
        let current = filtered(
            "F407ZGT6",
            None,
            Some("standard_protected"),
            Some("grouped"),
        )
        .unwrap();
        assert_eq!(current["count"], 1);
        let c = &current["matches"][0]["classification"];
        assert_eq!(c["evidence"], json!(["starter", "linked", "grouped"]));
        assert!(c["historical_reference"].is_null());
        assert_eq!(
            filtered("", None, Some("standard_only"), Some("linked")).unwrap()["count"],
            0
        );
        assert!(filtered("", None, Some("protected_board_verified"), None).is_err());
        assert!(filtered("", None, None, Some("certified")).is_err());
    }

    #[test]
    fn inventory_has_one_stock_class_per_reference() {
        let v = list("", None).unwrap();
        assert_eq!(v["count"], 2442);
        assert_eq!(
            v["totals"],
            json!({"unavailable":22,"standard_only":716,
            "protected_capable":1701,"protected_board_verified":3})
        );
        for r in v["matches"].as_array().unwrap() {
            let c = &r["classification"];
            assert_eq!(c["current_board"], "UNKNOWN");
            if c["protected_possible"] == true {
                assert!(c["standard_possible"] == true && r["compare"].is_array());
            }
            assert_eq!(c["historical_reference"].is_object(), c["key"] == KEYS[3]);
        }
    }

    #[test]
    fn history_does_not_spread_to_other_densities_or_projects() {
        let g474 = list("g474r", Some(KEYS[3])).unwrap();
        assert_eq!(g474["count"], 1);
        let r = &g474["matches"][0];
        assert_eq!(r["part"], "STM32G474RET6");
        let old = &r["classification"]["historical_reference"];
        assert_eq!(old["compiled_as"], "STM32G474RCT6");
        assert_eq!(old["applies_to_current_board"], false);
        assert_eq!(list("STM32G431CBT6", None).unwrap()["count"], 1);
        assert_eq!(list("STM32L476RGT6", None).unwrap()["count"], 1);
        assert!(list("", Some("certified")).is_err());
    }
}
