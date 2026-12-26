//! A configuration, an installed adapter and a verified image are different claims.
mod activation;
use crate::{args::Args, evidence, stm32, Fallible, Project};
use serde_json::{json, Value};
use ss_config::{chip, Mode};
use std::{fs, path::Path};

fn block(all: &mut Vec<String>, condition: bool, message: &str) {
    if condition {
        all.push(message.to_owned());
    }
}

fn reasons(p: &Project, mode: Mode) -> Vec<String> {
    let mut trial = p.clone();
    trial.system.mode = mode;
    let mut issues = Vec::new();
    if mode == Mode::Protected {
        let s = &trial.system;
        let kernel = &s.kernel;
        block(&mut issues, !kernel.mpu, "kernel.mpu must be true");
        block(
            &mut issues,
            !kernel.enforce_permissions,
            "kernel.enforce_permissions must be true",
        );
        block(
            &mut issues,
            !kernel.recovery,
            "kernel.recovery must be true",
        );
        block(
            &mut issues,
            kernel.frame_ticks == 0 || s.windows.is_empty(),
            "configure a frame and time windows",
        );
        block(
            &mut issues,
            kernel.tickless,
            "tickless conflicts with protected time windows",
        );
        block(&mut issues, s.build.opt != "0", "build.opt must be 0");
        block(&mut issues, s.build.lto, "build.lto must be false");
        block(&mut issues, !s.build.lean, "build.lean must be true");
        block(&mut issues, !s.build.impact, "build.impact must be true");
        if let Ok(chip) = trial.chip() {
            if let Some((timer, irq)) = chip.budget_timer() {
                if trial
                    .hardware
                    .devices
                    .iter()
                    .any(|d| d.name == timer || d.irq == Some(irq))
                {
                    issues.push(format!("{timer} / IRQ {irq} reserved for the budget timer"));
                }
            }
        }
    }
    if let Err(e) = trial.validate() {
        issues.push(e.to_string());
    }
    issues
}

fn mode_report(chip: &chip::Chip<'_>, p: Option<&Project>, mode: Mode, extra: &[String]) -> Value {
    let hardware_ok =
        mode == Mode::Standard || (chip.protected && chip.mpu && chip.budget_timer().is_some());
    let mut why = p.map_or_else(Vec::new, |p| reasons(p, mode));
    block(
        &mut why,
        !hardware_ok,
        if chip.cubemx_standard() {
            "no matching reviewed reset-clock MPU and hardware budget compare for this part, memory, database and CMSIS profile"
        } else if chip.driver == "g474" && chip.budget_timer().is_none() {
            "This part has no selected budget timer in the supported deployment profile"
        } else {
            "no qualified MPU, exception and budget combination in this port"
        },
    );
    why.extend_from_slice(extra);
    json!({"adapter":hardware_ok, "configured":p.is_some_and(|project| project.system.mode == mode),
        "configuration": if !why.is_empty() {"FAIL"} else if p.is_some() {"PASS"} else {"UNKNOWN"},
        "reasons":why})
}

fn record(root: &Path, dir: &Path, mode: Mode) -> Value {
    if !dir.join(".ss/build/report.json").is_file() {
        return json!({"status":"UNKNOWN","reason":"build and verify a target image first"});
    }
    match evidence::query(root, dir, "verify", false) {
        Ok(v)
            if v["verification"]["status"] == "PASS"
                && v["verification"]["scope"] == "artifact"
                && v["mode"] == json!(mode)
                && v["simulation"] == false =>
        {
            json!({"status":"PASS","scope":"artifact","mode":mode,
                "elf_sha256":v["elf_sha256"],"bin_sha256":v["bin_sha256"],
                "verification":v["verification"],"lean_theorems":v["lean_theorems"]})
        }
        Ok(_) => json!({"status":"UNKNOWN","reason":"no matching authoritative artifact verdict"}),
        Err(e) => json!({"status":"FAIL","reason":e.to_string()}),
    }
}

fn describe(chip: &chip::Chip<'_>, p: Option<&Project>, blocked: &[String]) -> Value {
    json!({"part":chip.mcu, "package":chip.package, "cpu":chip.cpu, "mpu":chip.mpu, "driver":chip.driver,
        "classification":stm32::modes::classification(chip),
        "tier": if chip.cubemx_standard() { "cubemx_standard" } else { "native_reviewed" },
        "budget_timer":chip.budget_timer(),"reset_source":chip.reset_source(),
        "protected_scope": if chip.protected {if chip.reset_protected() {"reset_cpu_mpu_compare"} else {"native"}} else {"none"},
        "recognized":true,"variant":chip::variant(chip.mcu), "adapter":true,
        "standard":mode_report(chip,p,Mode::Standard,blocked),
        "protected":mode_report(chip,p,Mode::Protected,blocked),
        "protected_starter":if chip.protected {
            let name=crate::project::protected_template(chip);
            json!({"template":name,"restriction":crate::project::starter_limit(chip,name),
                   "stack_alignment":chip.mpu_guard_bytes(),"mpu_guard_bytes":chip.mpu_guard_bytes(),
                   "single_domain":chip.driver=="v8m",
                   "secondary_condition":chip.secondary_condition(),
                   "hardfault_only":chip.thumb1(),
                   "tick_hz":if chip.cubemx_standard() {crate::project::reset_starter_tick(chip.clock_hz)} else {1000},
                   "scope":"stock template only, custom images need a link and verify"})
        } else { Value::Null },
        "artifact":{"status":"UNKNOWN"}, "physical":{"status":"UNKNOWN","reason":"match board, binary and setup separately"},
        "protected_evidence":{"status":"UNKNOWN","scope":"no matching deployment evidence"},
        "backends":crate::vendor::setup::describe(chip,p), "automatic_fallback":false})
}

fn from_project(root: &Path, path: &Path) -> Fallible<Value> {
    let parsed = Project::read(path);
    // A valid TOML pair with a rejected policy should still explain both options.
    let project = match &parsed {
        Ok(valid) => valid.clone(),
        Err(_) => Project {
            hardware: toml::from_str(&fs::read_to_string(path.join("hardware.toml"))?)?,
            system: toml::from_str(&fs::read_to_string(path.join("system.toml"))?)?,
        },
    };
    let chip = match project.hardware.chip() {
        Ok(chip) => chip,
        Err(e) => {
            let mut result = unknown(&project.hardware.mcu, &e.to_string());
            result["diagnostic"] = json!(e);
            result["source"] = json!("project");
            if project.hardware.target.is_some() {
                result["standard"]["configuration"] = json!("FAIL");
                result["protected"]["configuration"] = json!("FAIL");
            }
            return Ok(result);
        }
    };
    let mut result = describe(&chip, Some(&project), &[]);
    result["source"] = json!("project");
    if let Some(t) = &project.hardware.target {
        if chip.mcu.starts_with("STM32H72") || chip.mcu.starts_with("STM32H73") {
            result["axi_sram"] = json!({"limit_bytes":chip.ram_bytes,
                "tcm_axi_shared":t.tcm_axi_shared,"hardware_readback":"NOT_RUN",
                "source": if t.tcm_axi_shared.is_some() { "board declaration" } else { "fixed window" }});
        }
        result["target_identity"] = if t.profile_sha256.is_some() {
            json!({"status":"MATCH", "scope":"generated descriptor only", "hash":t.profile_sha256})
        } else {
            json!({"status":"UNKNOWN", "reason":"legacy unbound profile, review against local CubeMX metadata"})
        };
    }
    result["sdk"] = crate::sdk_link::status(root, path).unwrap_or_else(
        |e| json!({"status":"FAIL","reason":e.to_string(),"evidence_reuse":"invalidated"}),
    );
    result["mode"] = json!(project.system.mode);
    result["devices"] = json!(project.hardware.devices);
    if let Err(e) = parsed {
        result["diagnostic"] = json!(e);
    } else {
        result["memory_limits"] = json!(crate::memory::limits(&project,false));
        let v = record(root, path, project.system.mode);
        if project.system.mode == Mode::Protected && v["status"] == "PASS" {
            result["protected_evidence"] = json!({"status":"PASS","scope":"artifact",
                "conditions":"Only the checked configuration, toolchain, proofs and image. No physical or product guarantee."});
        }
        result["artifact"] = v;
    }
    Ok(result)
}

fn unknown(part: &str, reason: &str) -> Value {
    let unresolved = json!({"adapter":false, "configuration":"UNKNOWN","reasons":[reason]});
    json!({"part":part,"classification":Value::Null,"recognized":false,"adapter":false,"standard":unresolved,"protected":unresolved,
        "protected_evidence":{"status":"UNKNOWN"},"artifact":{"status":"UNKNOWN"},
        "physical":{"status":"UNKNOWN"},"automatic_fallback":false})
}

fn from_ioc(root: &Path, path: &Path, options: &Args) -> Fallible<Value> {
    let mcu = options.value("--mcu").map(crate::project::requested_part);
    let enable = crate::ioc::enabled(options)?;
    if fs::metadata(path)?.len() > 4 * 1024 * 1024 {
        return Err("SS610 oversized IOC file".into());
    }
    let raw = fs::read_to_string(path)?;
    let mut parsed =
        match ss_config::ioc::parse_board(&raw, mcu, &enable, crate::ioc::board(options)?) {
            Ok(i) => {
                crate::project::native_inputs(options)?;
                i
            },
            Err(error) if error.starts_with("SS612") => {
                let mut args = vec!["--ioc", path.to_str().ok_or("SS610 expected a UTF-8 path")?];
                if let Some(name) = mcu {
                    args.extend(["--mcu", name]);
                }
                for key in ["--db", "--pack", "--header"] {
                    if let Some(value) = options.value(key) {
                        args.extend([key, value]);
                    }
                }
                let mut result = unknown(mcu.unwrap_or(""), &error);
                match stm32::host(root, "inspect", &args) {
                    Ok(info) => {
                        if info["target"]["supported_mcu"] == true {
                            let pins = crate::project::cubemx_ioc_pins(&info["ioc"], &raw)?;
                            if let Ok(hw) = crate::project::cubemx_hardware(
                                &info["target"],
                                "CubeMX-IOC-Standard",
                                pins,
                            ) {
                                if let Ok(chip) = hw.chip() {
                                    let mut out = describe(&chip, None, &[]);
                                    out["standard"]["starter"] =
                                        crate::project::cubemx_candidate(root, &hw, "minimal", options);
                                    for template in ["rust_app", "mixed"] {
                                        out["standard"]["templates"][template] =
                                            crate::project::cubemx_candidate(root, &hw, template, options);
                                    }
                                    out["protected"]["starter"] = crate::project::cubemx_candidate(
                                        root, &hw, crate::project::protected_template(&chip), options);
                                    out["enabled"] = json!([]);
                                    out["requested"] = json!(enable);
                                    out["reference_only"] = json!({
                                        "instances":info["ioc"]["instances"],"clocks":info["ioc"]["clocks"],
                                        "source_sha256":info["ioc"]["sha256"]});
                                    out["clock"] = json!({"status":"reset_only","hz":hw.cpu_hz});
                                    out["identity"] = info["identity"].clone();
                                    out["target"] = info["target"].clone();
                                    out["pins"] = json!(hw.pins);
                                    out["warnings"] = info["target"]["warnings"].clone();
                                    out["available"] = json!(info["devices"]
                                        .as_object()
                                        .map(|obj| obj.keys().collect::<Vec<_>>()));
                                    out["source"] = json!("IOC");
                                    out["requires"] = json!([
                                        "CubeMX target uses reset clock without compiled native STM32 peripheral drivers",
                                        "Attach local STM32Cube HAL/LL drivers via ss vendor in flat Standard mode if peripheral access is needed",
                                        "build and verify"
                                    ]);
                                    return Ok(out);
                                }
                            }
                        }
                        result["classification"] = json!(stm32::target_class(&info["target"]));
                        result["recognized"] = json!(true);
                        result["part"] = info["part"].clone();
                        result["identity"] = info["identity"].clone();
                        if !info["target"].is_null() {
                            result["tier"] = info["target"]["tier"].clone();
                            result["target"] = info["target"].clone();
                            if let Some(reason) = info["target"]["reason"].as_str() {
                                result["standard"]["reasons"] = json!([reason]);
                                result["protected"]["reasons"] = json!([reason]);
                            }
                        }
                        result["available"] = json!(info["devices"]
                            .as_object()
                            .map(|obj| obj.keys().collect::<Vec<_>>()));
                    }
                    Err(e) => result["inventory_error"] = json!(e.to_string()),
                }
                result["source"] = json!("IOC");
                return Ok(result);
            }
            Err(e) => return Err(e.into()),
        };
    crate::ioc::clock_choice(&mut parsed, options);
    let part = &parsed.hardware.mcu;
    let profile = chip::profile(part).ok_or("SS612 unrecognized part")?;
    let blocks = parsed.conflicts.clone();
    let required = parsed.unmapped_devices();
    let mut info = describe(profile, None, &blocks);
    if let Some((timer, irq)) = profile.budget_timer() {
        if required.contains(timer)
            || parsed
                .hardware
                .devices
                .iter()
                .any(|d| d.name == timer || d.irq == Some(irq))
        {
            info["protected"]["configuration"] = json!("FAIL");
            info["protected"]["reasons"]
                .as_array_mut()
                .unwrap()
                .push(json!(format!(
                    "{timer} / IRQ {irq} reserved for the budget timer"
                )));
        }
    }
    let isolated = crate::project::protected_template(profile);
    for (mode, template) in [("standard", "minimal"), ("protected", isolated)] {
        let proposal = if info[mode]["configuration"] == "FAIL" {
            json!({"status":"FAIL","template":template,"reasons":info[mode]["reasons"]})
        } else {
            crate::project::candidate(root, &parsed, options, template)
        };
        info[mode]["starter"] = proposal;
    }
    // Offer single-owner examples using the same path that will materialize them.
    if info["standard"]["configuration"] != "FAIL" {
        for template in ["rust_app", "mixed", "usb_cdc"] {
            if template == "usb_cdc" && !parsed.hardware.devices.iter().any(|d| d.name == "USB") {
                continue;
            }
            info["standard"]["templates"][template] =
                crate::project::candidate(root, &parsed, options, template);
        }
    }
    if info["protected"]["configuration"]!="FAIL"
        && parsed.hardware.devices.iter().any(|d| d.name=="QUADSPI") {
        info["protected"]["templates"]["serial_nor"] =
            crate::project::candidate(root,&parsed,options,"serial_nor");
    }
    info["activation"] = activation::assess(root, &raw, &parsed, options, &info, isolated);
    info["enabled"] = json!(enable);
    info["warnings"] = json!(parsed.warnings);
    info["pins"] = json!(parsed.hardware.pins);
    info["source"] = json!("IOC");
    info["clock"] = json!(parsed.clock_review);
    info["devices"] = json!(parsed.hardware.devices);
    // Keep the historical aggregate. Some Cube "IP" names describe
    // middleware / project layout and do not identify hardware instances.
    let (manual, unresolved): (Vec<_>, Vec<_>) = required
        .iter()
        .partition(|ip| matches!(ip.as_str(), "FATFS" | "FREERTOS" | "MEMORYMAP"));
    info["manual_import"] = json!(manual);
    info["unresolved_ip"] = json!(unresolved);
    info["unmapped"] = json!(required);
    info["annotations"] = json!(parsed.unknown.len());
    info["dma_review"] = json!(parsed.dma);
    info["irq_review"] = json!(parsed.interrupts);
    info["requires"] = json!([
        "review ownership and pin conflicts",
        "complete system.toml and timing contracts",
        "build and verify"
    ]);
    Ok(info)
}

pub(crate) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let args = Args::parse(
        list,
        &["--ldo", "--keep-clock"],
        &[
            "--mcu",
            "--db",
            "--pack",
            "--header",
            "--enable",
            "--endpoints",
            "--hse-hz",
            "--hse-mode",
            "--lse-hz",
            "--lse-mode",
            "--pll-source",
            "--vdd-min-mv",
            "--usb-power",
        ],
        0,
        1,
    )?;
    let specific = args
        .forward()
        .iter()
        .any(|k| k.starts_with("--") && !matches!(*k, "--mcu" | "--db" | "--header" | "--pack"));
    if args.words.is_empty() && args.has("--mcu") && !specific {
        let part = crate::project::requested_part(args.value("--mcu").unwrap());
        if let Some(c) = chip::profile(part) {
            crate::project::native_inputs(&args)?;
            return Ok(describe(c, None, &[]));
        }
        let mut info = unknown(part, "no installed adapter");
        let mut filters = vec!["--mcu", part];
        for key in ["--db", "--pack", "--header"] {
            if let Some(value) = args.value(key) {
                filters.extend([key, value]);
            }
        }
        match stm32::assess_mcu(root, &filters) {
            Ok(catalog) => {
                if catalog["target"]["supported_mcu"] == true {
                    if let Ok(hw) = crate::project::cubemx_hardware(
                        &catalog["target"],
                        "CubeMX-Standard",
                        Default::default(),
                    ) {
                        if let Ok(chip) = hw.chip() {
                            let mut out = describe(&chip, None, &[]);
                            out["identity"] = catalog["identity"].clone();
                            out["target"] = catalog["target"].clone();
                            out["warnings"] = catalog["target"]["warnings"].clone();
                            out["generation"] = catalog["status"].clone();
                            return Ok(out);
                        }
                    }
                }
                info["classification"] = json!(stm32::target_class(&catalog["target"]));
                info["recognized"] = json!(true);
                info["identity"] = catalog["identity"].clone();
                info["generation"] = catalog["status"].clone();
                if !catalog["target"].is_null() {
                    info["tier"] = catalog["target"]["tier"].clone();
                    info["target"] = catalog["target"].clone();
                    if let Some(reason) = catalog["target"]["reason"].as_str() {
                        info["standard"]["reasons"] = json!([reason]);
                        info["protected"]["reasons"] = json!([reason]);
                    }
                }
            }
            Err(e) => info["inventory_error"] = json!(e.to_string()),
        }
        return Ok(info);
    }
    let mut path = args.dir().canonicalize()?;
    if path.is_dir() && !path.join("system.toml").exists() {
        let files: Vec<_> = path
            .read_dir()?
            .filter_map(Result::ok)
            .map(|e| e.path())
            .filter(|f| {
                f.extension()
                    .is_some_and(|ext| ext.eq_ignore_ascii_case("ioc"))
            })
            .collect();
        if files.len() != 1 {
            return Err("SS621 choose a project or a single IOC explicitly".into());
        }
        path = files[0].clone();
    }
    if path.is_file()
        && path
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("ioc"))
    {
        from_ioc(root, &path, &args)
    } else if path.is_dir() && !args.has("--mcu") && !args.has("--db") && !args.has("--pack") && !args.has("--header") && !specific {
        from_project(root, &path)
    } else {
        Err("SS621 expected an SSRTOS project or CubeMX IOC file".into())
    }
}
