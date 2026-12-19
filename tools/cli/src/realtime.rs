//! Conditional discrete-time certificates. Only checked integers and fixed
//! declarations are interpolated. This mode does not compile any user code.
use crate::{analysis, args::Args, build::write_json, inputs, output, proof, Fallible, Project};
use serde_json::{json, Value};
use std::{fs, path::Path, process::Command};

#[derive(Default)]
pub(super) struct Certificate {
    pub text: String,
    deadlines: usize,
    minima: usize,
    shortfalls: usize,
}

pub(super) fn statement(dst: &mut String, name: &str, prop: &str, proof: &str) {
    dst.push_str(&format!(
        "theorem {name} :\n    {prop} :=\n  {proof}\n#print axioms {name}\n"
    ));
}

pub(super) fn certificate(p: &Project, timing: &Value) -> Fallible<Certificate> {
    let s = &p.system;
    let k = &s.kernel;
    let f = k.frame_ticks;
    let mut result = Certificate::default();
    let mut rows = timing["rows"]
        .as_array()
        .ok_or("SS425 missing timing rows")?
        .iter();
    let mut declarations = String::new();
    for (a, app) in s.apps.iter().enumerate() {
        let windows = s
            .windows
            .iter()
            .filter(|w| w.app == app.name)
            .map(|w| format!("({}, {})", w.start_ticks, w.start_ticks + w.length_ticks))
            .collect::<Vec<_>>()
            .join(", ");
        let tasks = app
            .threads
            .iter()
            .enumerate()
            .map(|(i, t)| {
                format!(
                    "⟨{i}, {}, {}, {}, {}, {}, {}⟩",
                    t.priority,
                    t.period_ticks,
                    t.replenish_ticks,
                    t.deadline_ticks,
                    t.budget_ticks,
                    t.wcet_ticks.unwrap_or(0)
                )
            })
            .collect::<Vec<_>>();
        let mut checks = String::new();
        let mut has_jobs = false;
        for (i, t) in app.threads.iter().enumerate() {
            let row = rows.next().ok_or("SS425 missing timing row")?;
            if row["app"] != app.name || row["entry"] != t.entry {
                return Err("SS425 timing row order changed".into());
            }
            let d = t.deadline_ticks;
            if d == 0 || d > f {
                continue;
            }
            let low = row["gross_supply_ticks"]
                .as_u64()
                .ok_or("SS425 missing supply")?;
            let phase = row["minimum_phase_ticks"]
                .as_u64()
                .ok_or("SS425 missing phase")?;
            result.minima += 1;
            let ws = format!("rtWindows{a}");
            if row["status"] == "conditional" {
                let block = app.max_block_ticks.ok_or("SS425 missing blocking cost")?;
                let irq = k.irq_bound_ticks.ok_or("SS425 missing IRQ cost")?;
                let os = k.overhead_ticks.ok_or("SS425 missing OS cost")?;
                let args = format!(
                    "{f} {} {} {block} {irq} {os} {low} {phase} {ws} rtTasks{a} {}",
                    app.replenish_ticks, app.budget_ticks, tasks[i]
                );
                statement(
                    &mut checks,
                    &format!("cfgDeadline{a}_{i}"),
                    &format!("RtGuarantee {args}"),
                    &format!("rtSound {args} (by decide)"),
                );
                has_jobs = true;
                result.deadlines += 1;
            } else {
                statement(&mut checks, &format!("cfgMinimum{a}_{i}"),
                    &format!("(∀ q, q < {f} → {low} ≤ rtSupply {f} {d} q {ws}) ∧\n    (∃ q, q < {f} ∧ rtSupply {f} {d} q {ws} = {low})"),
                    &format!("rtExactMinimum {f} {d} {low} {phase} {ws} (by decide) (by decide)"));
            }
            if let Some(r) = t.wcet_ticks.filter(|r| u64::from(*r) > low) {
                statement(&mut checks, &format!("cfgShortfall{a}_{i}"),
                    &format!("∃ xs : List RtSlot, RtTrace {f} {ws} {phase} {r} xs ∧ xs.length = {d} ∧ 0 < rtRun {r} xs"),
                    &format!("rtShortfallWitness {f} {d} {phase} {r} {ws} (by decide) (by decide)"));
                result.shortfalls += 1;
            }
        }
        if !checks.is_empty() {
            declarations.push_str(&format!("def rtWindows{a} : RtWindows := [{windows}]\n"));
            if has_jobs {
                declarations.push_str(&format!(
                    "def rtTasks{a} : List RtTask := [{}]\n",
                    tasks.join(", ")
                ));
            }
            declarations.push_str(&checks);
        }
    }
    if rows.next().is_some() {
        return Err("SS425 extra timing row".into());
    }
    if !declarations.is_empty() {
        result.text = format!("\nnamespace SS\nset_option maxRecDepth 8192\nset_option maxHeartbeats 8000000\n{declarations}end SS\n");
    }
    Ok(result)
}

fn tool(flags: &[&str], dir: &Path) -> Fallible<String> {
    let out = Command::new("lean")
        .args(flags)
        .current_dir(dir)
        .env_remove("LEAN_PATH")
        .env_remove("LEAN_SRC_PATH")
        .env_remove("LEAN_SYSROOT")
        .env_remove("LEAN_OPTS")
        .output()
        .map_err(|e| format!("SS440 cannot execute Lean: {e}"))?;
    if !out.status.success() {
        let msg = format!(
            "{}{}",
            String::from_utf8_lossy(&out.stdout),
            String::from_utf8_lossy(&out.stderr)
        );
        return Err(format!(
            "SS422 Lean rejected real-time certificate: {}",
            msg.chars().take(1600).collect::<String>()
        )
        .into());
    }
    Ok(String::from_utf8(out.stdout)?)
}

fn config(dir: &Path) -> Fallible<(String, String)> {
    Ok((
        fs::read_to_string(dir.join("hardware.toml"))?,
        fs::read_to_string(dir.join("system.toml"))?,
    ))
}

pub(super) fn run(root: &Path, list: &[String]) -> Fallible<Value> {
    let args = Args::parse(
        list,
        &["--check", "--strict", "--require-latency", "--matrix"],
        &[],
        0,
        1,
    )?;
    let check = args.has("--check");
    let dir = args.dir().canonicalize()?;
    let _lock = output::lock(&dir)?;
    let (hw, sys) = config(&dir)?;
    let p = Project::parse(&hw, &sys)?;
    let timing = analysis::timing(&p);
    let cert = certificate(&p, &timing)?;
    let count = timing["rows"].as_array().unwrap().len();
    let deadline_status = if count != 0 && cert.deadlines == count {
        "conditional"
    } else if timing["rows"]
        .as_array()
        .unwrap()
        .iter()
        .any(|r| r["status"] == "insufficient")
    {
        "insufficient"
    } else {
        "unknown"
    };
    let model = proof::model(root, "SSRealtime")?;
    let clock_model = proof::model(root, "SSClock")?;
    let clock = crate::clock::project(&p)?;
    let status = if clock.report["status"] == "insufficient" {
        "insufficient"
    } else {
        deadline_status
    };
    let mut source = format!(
        "{model}{}{}{}",
        cert.text,
        clock_model.trim_start_matches("import Std\n"),
        clock.text
    );
    let mut extra = None;
    let folder = if args.has("--matrix") {
        let matrix = crate::matrix::generate(root, &p)?;
        source.push_str(&matrix.source);
        extra = Some(matrix.report);
        "realtime-matrix"
    } else {
        "realtime"
    };
    let (out, destination) = if check {
        let path = dir.join(".ss").join(folder);
        if !output::managed(&path)? {
            return Err("SS426 no real-time evidence, run ss realtime".into());
        }
        (path.clone(), path)
    } else {
        output::prepare(&dir, folder)?
    };
    if check {
        if fs::read_to_string(inputs::local(&out, "Realtime.lean")?)? != source {
            return Err("SS426 changed real-time certificate".into());
        }
    } else {
        fs::write(out.join("Realtime.lean"), &source)?;
    }
    let version = tool(&["--version"], &out)?;
    let pinned: toml::Value = toml::from_str(include_str!("../../profiles/protected-v1.toml"))?;
    if Some(tool(&["-g"], &out)?.trim()) != pinned["lean_commit"].as_str() {
        return Err("SS440 unexpected Lean compiler".into());
    }
    let flags = ["-t0", "-DwarningAsError=true", "-j2", "Realtime.lean"];
    let log = tool(&flags, &out)?;
    let deps = proof::audit(&source, &log)?;
    let mut report = json!({
        "schema":1,"project":p.system.name,"mcu":p.hardware.mcu,"cpu":p.chip()?.cpu,
        "status":status, "deadline_status":deadline_status, "mode":p.system.mode, "scope":"CONDITIONAL_MODEL_ONLY",
        "latency":clock.report,
        "lean":version.trim(),"flags":flags,"log_sha256":ss_verify::hash(log.as_bytes()),"theorems":deps.len(),"transitive_axioms":deps,
        "deadline_certificates":cert.deadlines, "minimum_certificates":cert.minima,
        "gross_shortfall_witnesses":cert.shortfalls,
        "timing":timing,"verified_protected":false, "implementation_proven":false,
        "hardware_time_proven":false,
        "inputs":{"hardware.toml":ss_verify::hash(hw.as_bytes()),"system.toml":ss_verify::hash(sys.as_bytes()),
          "clock_model":ss_verify::hash(clock_model.as_bytes()), "model":ss_verify::hash(model.as_bytes()),"Realtime.lean":ss_verify::hash(source.as_bytes())}
    });
    if let Some(details) = extra {
        if !crate::matrix::unchanged(root, &details)? {
            return Err("SS426 architecture assumptions changed while proving".into());
        }
        report["matrix"] = details;
    }
    if config(&dir)? != (hw, sys)
        || proof::model(root, "SSRealtime")? != model
        || proof::model(root, "SSClock")? != clock_model
        || fs::read_to_string(inputs::local(&out, "Realtime.lean")?)? != source
    {
        return Err("SS426 real-time inputs changed while proving".into());
    }
    if check {
        let archived = fs::read_to_string(inputs::local(&out, "lean.log")?)?;
        let stored: Value =
            serde_json::from_slice(&fs::read(inputs::local(&out, "report.json")?)?)?;
        if report != stored || deps != proof::audit(&source, &archived)? || archived != log {
            return Err("SS426 real-time evidence does not match replay".into());
        }
    } else {
        fs::write(out.join("lean.log"), log)?;
        write_json(&out.join("report.json"), &report)?;
        output::publish(&out, &destination)?;
    }
    if args.has("--require-latency") && clock.report["status"] != "conditional" {
        return Err(format!(
            "SS427 latency is unknown or insufficient, see .ss/{folder}/report.json"
        )
        .into());
    }
    if args.has("--strict") && status != "conditional" {
        return Err(format!("SS427 {status} timing, see .ss/{folder}/report.json").into());
    }
    Ok(report)
}
