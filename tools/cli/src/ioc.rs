mod merge;
use crate::{
    args::Args,
    editor::{self, Text},
    output, Fallible, Project,
};
use serde_json::{json, Value};
use std::{fs, io::Write, path::Path};
pub(crate) fn board(args: &Args) -> Fallible<ss_config::ioc::Board> {
    let hz = |k: &str| -> Fallible<Option<u32>> {
        args.value(k)
            .map(|s| {
                s.parse::<u32>()
                    .ok()
                    .filter(|n| *n > 0)
                    .ok_or_else(|| format!("SS003 {k} requires a positive integer").into())
            })
            .transpose()
    };
    let mode = |k: &str| -> Fallible<Option<String>> {
        match args.value(k) {
            Some(v @ ("crystal" | "bypass")) => Ok(Some(v.into())),
            None => Ok(None),
            _ => Err(format!("SS003 {k} requires crystal or bypass").into()),
        }
    };
    let source = match args.value("--pll-source") {
        Some(v @ ("HSI" | "CSI" | "HSE")) => Some(v.to_string()),
        None => None,
        _ => return Err("SS003 --pll-source requires HSI, CSI or HSE".into()),
    };
    Ok(ss_config::ioc::Board {
        hse_hz: hz("--hse-hz")?,
        lse_hz: hz("--lse-hz")?,
        hse_mode: mode("--hse-mode")?,
        lse_mode: mode("--lse-mode")?,
        pll_source: source,
        vdd_min_mv: hz("--vdd-min-mv")?,
        confirm_ldo: args.has("--ldo"),
        usb_regulator:match args.value("--usb-power") {
            Some("external")=>Some(false),Some("regulator")=>Some(true),
            None=>None,_=>return Err("SS003 --usb-power requires external or regulator".into()),
        },
    })
}
/// A pin-only IOC does not request a conversion sequence. Existing flat
/// Standard projects may use the single-read ABI without scan permissions.
/// Never erase a user sampling setting, an actual scan or a DMA assignment.
fn preserve_scalar_adc(old: &Project, p: &mut ss_config::ioc::Import) {
    if old.system.mode != ss_config::Mode::Standard
        || old.system.kernel.enforce_permissions
        || p.parameters.keys().any(|k| k.starts_with("ADC1."))
        || p.dma_routes.iter().any(|a| a.request == "ADC1")
        || p.requested_clocks
            .keys()
            .any(|k| k.to_ascii_uppercase().contains("ADC"))
        || old.hardware.devices.iter().any(|d| {
            d.name == "ADC1" && (d.dma.is_some() || d.settings.keys().any(|k| k != "init"))
        })
    {
        return;
    }
    let Some(chip) = ss_config::chip::profile(&p.hardware.mcu) else {
        return;
    };
    let Some(seq) = p
        .adc_sequences
        .iter()
        .find(|s| s.device == "ADC1" && s.activated)
    else {
        return;
    };
    let &[channel] = seq.channels.as_slice() else {
        return;
    };
    if seq.vrefint
        || seq.temperature
        || seq.vbat
        || seq.trigger_tim != 0
        || !matches!(
            (chip.driver, channel),
            ("f103" | "f407", 0..=9) | ("g474", 1..=2)
        )
    {
        return;
    }
    let Some(d) = p.hardware.devices.iter_mut().find(|d| d.name == "ADC1") else {
        return;
    };
    if !d.scan()
        || d.pins.len() != 1
        || d.dma.is_some()
        || d.settings.keys().any(|k| {
            !matches!(k.as_str(), "init" | "scan" | "resolution")
                && k != &format!("sample_ch{channel}")
        })
    {
        return;
    }
    d.settings.retain(|k, _| k == "init");
    p.adc_sequences.retain(|s| s.device != "ADC1");
    p.warnings.push(format!("ADC1 channel {channel} has only a pin assignment. Using the Standard single-read driver and its fixed sample time."));
}

/// Re-evaluate only previously active sequences and transfers. Passing
/// init through the merge without their associated ranks would erase a
/// valid configuration on the second import of an unchanged IOC.
fn retain_modes(
    raw: &str,
    args: &Args,
    original: &Text,
    enable: &[&str],
    report: &mut ss_config::ioc::Import,
) -> Fallible<()> {
    let old = original.project()?;
    if old.hardware.mcu != report.hardware.mcu {
        return Ok(());
    }
    let existing = old
        .hardware
        .devices
        .iter()
        .filter(|d| {
            d.settings.get("init") == Some(&1)
                && !enable.contains(&d.name.as_str())
                && (d.scan() || d.burst() || ss_config::lptim::instance(&d.name) || matches!(d.name.as_str(), "WWDG" | "IWDG" | "RTC" | "USB"))
                && report.hardware.devices.iter().any(|s| s.name == d.name)
        })
        .collect::<Vec<_>>();
    if existing.is_empty() {
        return Ok(());
    }
    let mut active = enable.to_vec();
    active.extend(existing.iter().map(|d| d.name.as_str()));
    // A triggered ADC cannot be transplanted without its existing timer.
    if existing
        .iter()
        .any(|d| d.settings.get("trigger_tim") == Some(&3))
        && !active.contains(&"TIM3")
        && old
            .hardware
            .devices
            .iter()
            .any(|d| d.name == "TIM3" && d.settings.get("init") == Some(&1))
    {
        active.push("TIM3");
    }
    let mut pins=board(args)?;
    if let Some(d)=existing.iter().find(|d|d.name=="USB") {
        if pins.usb_regulator.is_none() {
            pins.usb_regulator=d.settings.get("usb_regulator").and_then(|v|match v {0=>Some(false),1=>Some(true),_=>None});
        }
    }
    let mut next = ss_config::ioc::parse_board(raw, args.value("--mcu"), &active, pins)?;
    for before in existing {
        if let Some(after) = next.hardware.devices.iter().find(|d| d.name == before.name) {
            if before.dma != after.dma
                || ["dma_rx", "dma_tx", "dma_circular", "trigger_tim", "scan"]
                    .iter()
                    .any(|k| {
                        before.settings.get(*k).copied().unwrap_or(0)
                            != after.settings.get(*k).copied().unwrap_or(0)
                    })
            {
                next.conflicts.push(format!(
                    "{} acquisition mode changed. Review and explicitly pass --enable {}",
                    before.name, before.name
                ))
            }
        }
    }
    *report = next;
    Ok(())
}
pub(crate) fn enabled<'a>(args: &'a Args<'_>) -> Fallible<Vec<&'a str>> {
    let enable = args
        .value("--enable")
        .map(|s| s.split(',').map(|n| if n=="QUADSPI1" {"QUADSPI"} else {n}).collect::<Vec<_>>())
        .unwrap_or_default();
    if enable
        .iter()
        .enumerate()
        .any(|(i, n)| !ss_config::identifier(n) || enable[..i].contains(n))
    {
        return Err("SS003 --enable expects unique controller names".into());
    }
    Ok(enable)
}

pub(crate) fn clock_choice(report: &mut ss_config::ioc::Import, args: &Args) -> bool {
    let explicit_clock = report.clock_review.status == "derived" && !args.has("--keep-clock");
    if report.clock_review.status == "unsupported" && !args.has("--keep-clock") {
        report.conflicts.push(format!(
            "{}; use --keep-clock to preserve the project clock explicitly",
            report.clock_review.message
        ));
    }
    if args.has("--keep-clock") {
        report
            .warnings
            .push("Using the existing project clock by request".into());
        report.hardware.clock = None;
        report.hardware.cpu_hz = ss_config::chip::profile(&report.hardware.mcu)
            .unwrap()
            .clock_hz;
    }
    explicit_clock
}

pub(crate) fn initial(dir: &Path, hardware: &mut ss_config::Hardware) -> Fallible<()> {
    let _guard = output::lock(dir)?;
    merge::initial(hardware)?.persist(dir, &hardware.mcu)
}
pub(crate) fn seed(hardware: &mut ss_config::Hardware) -> Fallible<()> {
    merge::initial(hardware)?;
    Ok(())
}
pub(super) fn import(root: &Path, list: &[String]) -> Fallible<Value> {
    let args = Args::parse(
        list,
        &["--apply", "--keep-clock", "--ldo"],
        &[
            "--mcu",
            "--enable",
            "--out",
            "--review",
            "--prefer",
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
    let prefer = args.value("--prefer");
    if !matches!(prefer, None | Some("local" | "ioc"))
        || (prefer.is_some() && args.words.len() != 2)
        || (args.has("--review") && !args.has("--apply"))
    {
        return Err(
            "SS003 --prefer local|ioc requires a project; --review requires --apply".into(),
        );
    }
    let apply = args.has("--apply");
    let src = Path::new(args.words[0]);
    if !src
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|s| s.eq_ignore_ascii_case("ioc"))
        || fs::metadata(src)?.len() > 4 * 1024 * 1024
    {
        return Err("SS610 expected a .ioc file of at most 4 MiB".into());
    }
    if apply && (args.has("--out") || args.words.len() != 2) {
        return Err("SS003 --apply requires a project and no --out".into());
    }
    let raw = fs::read_to_string(src)?;
    let enable = enabled(&args)?;
    let board = board(&args)?;
    let mut report = ss_config::ioc::parse_board(&raw, args.value("--mcu"), &enable, board)?;
    let dir = if let Some(path) = args.words.get(1) {
        Some(Path::new(path).canonicalize()?)
    } else {
        None
    };
    let _lock = if apply {
        Some(output::lock(dir.as_ref().unwrap())?)
    } else {
        None
    };
    let original = Text::read(
        dir.as_deref()
            .unwrap_or(&root.join("examples/minimal").canonicalize()?),
    )?;
    if dir.is_some() {
        retain_modes(&raw, &args, &original, &enable, &mut report)?;
    }
    let explicit_clock = clock_choice(&mut report, &args);
    let proposed_clock = json!(report.hardware.clock);
    let mut merge = merge::Merge::default();
    if let Some(dir) = dir.as_deref() {
        let old = original.project()?;
        if old.hardware.mcu != report.hardware.mcu {
            report
                .conflicts
                .push("current project has a different MCU".into());
        } else {
            preserve_scalar_adc(&old, &mut report);
            // A pre-existing DMA assignment may be retained without re-enabling
            // other routes. No automatic first activation of a new DMA owner.
            for dev in &mut report.hardware.devices {
                let dma_key = format!("ioc.dma.{}", dev.name);
                if let Some(route) = report.hardware.external.get(&dma_key) {
                    if old.hardware.devices.iter().any(|d| {
                        d.name == dev.name
                            && d.settings.get("init") == Some(&1)
                            && d.dma.as_ref() == Some(route)
                    }) {
                        dev.dma = report.hardware.external.remove(&dma_key);
                        report.warnings.retain(|w| {
                            !w.contains(&format!("until {} is explicitly enabled", dev.name))
                        });
                    }
                }
            }
            merge = merge::propose(
                dir,
                &old.hardware,
                &mut report.hardware,
                prefer,
                !explicit_clock,
                &enable,
                &mut report.warnings,
            )?;
            report.conflicts.extend(merge.conflicts.iter().cloned());
        }
    }
    let mut hw = toml::to_string_pretty(&report.hardware)?;
    match Project::parse(&hw, &original.system) {
        Err(e) => report.conflicts.push(e.to_string()),
        Ok(model) if dir.is_some() => {
            hw = editor::from_model(&original, model)?.hardware;
        }
        _ => {}
    }
    let revision = original.revision();
    let review = ss_verify::hash(&serde_json::to_vec(&json!([
        revision,
        ss_verify::hash(raw.as_bytes()),
        prefer,
        enable,
        explicit_clock,
        &report.clock_review.board,
        merge.prior,
        merge.changes,
        report.conflicts,
        hw
    ]))?);
    let mut result = json!(report);
    result["revision"] = revision.into();
    result["review"] = review.clone().into();
    result["review_required"] = (merge.needs_review || prefer.is_some()).into();
    result["has_baseline"] = merge.prior.into();
    result["changes"] = json!(merge.changes);
    result["clock_applied_to_proposal"] = (explicit_clock
        && json!(report.hardware.clock) == proposed_clock
        && report.conflicts.is_empty())
    .into();
    result["hardware_toml"] = hw.clone().into();
    result["can_apply"] = report.conflicts.is_empty().into();
    result["applied"] = false.into();
    result["source_sha256"] = ss_verify::hash(raw.as_bytes()).into();
    if apply || args.has("--out") {
        if !report.conflicts.is_empty() {
            return Err(format!("SS614 {}", report.conflicts.join(", ")).into());
        }
        if let Some(file) = args.value("--out") {
            if !file.to_ascii_lowercase().ends_with(".toml") {
                return Err("SS615 --out must name a new TOML file".into());
            }
            fs::OpenOptions::new()
                .create_new(true)
                .write(true)
                .open(file)?
                .write_all(hw.as_bytes())?;
            result["written"] = file.into();
        }
        if apply {
            if args.value("--review").is_some_and(|r| r != review)
                || ((merge.needs_review || prefer.is_some()) && !args.has("--review"))
                || fs::read(src)? != raw.as_bytes()
            {
                return Err(
                    "SS617 import needs a fresh review; preview and supply --review <review>"
                        .into(),
                );
            }
            merge.persist(dir.as_deref().unwrap(), &report.hardware.mcu)?;
            let draft = Text {
                hardware: hw,
                system: original.system.clone(),
            };
            result["saved"] = editor::publish(dir.as_ref().unwrap(), &original, &draft)?;
            result["applied"] = true.into();
        }
    }
    Ok(result)
}
