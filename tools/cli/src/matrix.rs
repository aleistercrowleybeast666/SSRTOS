//! Explicit counter, interrupt and context hypotheses for alternative
//! architectures. No project hardware selection or linker setting changes.
use crate::{clock::Timer, proof, realtime::statement, Fallible, Project};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use ss_config::Latency;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    path::Path,
};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Spec {
    version: u32,
    stack_used_bytes: u32,
    stack_reserve_bytes: u32,
    horizon_ticks: u32,
    targets: Vec<Target>,
    profiles: BTreeMap<String, Profile>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Target {
    cpu: String,
    profile: String,
    implemented_bits: Option<u32>,
    preempt_bits: Option<u32>,
    counter_bits: Option<u32>,
    gic: Option<Gic>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Gic {
    group_bits: u32,
    timer: u32,
    ordinary: u32,
    mask: u32,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    core_hz: u32,
    source_hz: u32,
    irqs: Vec<Irq>,
    bounds: Latency,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Irq {
    cost: u32,
    period: u32,
    jitter: u32,
    carry: u32,
}

fn workload(irqs: &[Irq], x: u64) -> u128 {
    irqs.iter()
        .map(|q| {
            let arrivals = u128::from(q.carry)
                + (u128::from(x) + u128::from(q.jitter)).div_ceil(u128::from(q.period));
            arrivals * u128::from(q.cost)
        })
        .sum()
}

fn interfere(
    index: usize,
    irqs: &[Irq],
    limit: u64,
    allowance: u32,
    text: &mut String,
) -> Fallible<Value> {
    if irqs.is_empty()
        || irqs.len() > 32
        || irqs.iter().any(|q| q.period == 0 || q.cost == 0)
        || limit <= u64::from(allowance)
        || workload(irqs, limit) > u128::from(allowance)
    {
        return Err("SS429 invalid IRQ envelope or inadequate interference allowance".into());
    }
    let base = limit - u64::from(allowance);
    let mut x = base;
    let mut n = 0;
    // Check the least solution by replaying a short numerical witness in Lean.
    loop {
        let next = u128::from(base) + workload(irqs, x);
        if next == u128::from(x) {
            break;
        }
        if next > u128::from(limit) || next < u128::from(x) || n >= 256 {
            return Err("SS429 IRQ recurrence exceeds bound or iteration limit".into());
        }
        x = u64::try_from(next)?;
        n += 1;
    }
    let rows = irqs
        .iter()
        .map(|q| format!("⟨{}, {}, {}, {}⟩", q.cost, q.period, q.jitter, q.carry))
        .collect::<Vec<_>>()
        .join(", ");
    let qs = format!("rtIrqs{index}");
    let cost = format!("rtCost{index}");
    text.push_str(&format!("def {qs} : List RtIrq := [{rows}]\n"));
    let jobs = format!("{qs} (rtDelay {cost} - {cost}.higher)");
    let args = format!("{jobs} {cost}.higher {x}");
    statement(text,&format!("cfgInterference{index}"),
        &format!("RtIrqFacts {args} ∧ RtBusy {jobs} {x} ∧\n    (∀ y, (rtDelay {cost} - {cost}.higher) + rtWorkload {qs} y ≤ y → {x} ≤ y)"),
        &format!("rtIrqExact {args} {n} (by decide) (by decide)"));
    Ok(
        json!({"arrivals":irqs,"non_irq_cycles":base,"cycles_at_limit":u64::try_from(workload(irqs,limit))?,
        "least_fixed_point_cycles":x,"iterations":n,"irq_allowance_cycles":allowance}),
    )
}

fn cortex_m(
    target: &Target,
    fp: bool,
    stack: u32,
    spec: &Spec,
    index: usize,
    text: &mut String,
) -> Fallible<Value> {
    let (arch, max_fp, min_bits, max_bits) = match target.cpu.as_str() {
        "cortex-m0" | "cortex-m0plus" | "cortex-m1" => ("Armv6-M", false, 2, 2),
        "cortex-m3" => ("Armv7-M", false, 3, 8),
        "cortex-m4" | "cortex-m7" => ("Armv7E-M", true, 3, 8),
        "cortex-m23" => ("Armv8-M Baseline", false, 2, 2),
        "cortex-m33" | "cortex-m35p" => ("Armv8-M Mainline", true, 3, 8),
        "cortex-m52" | "cortex-m55" | "cortex-m85" => ("Armv8.1-M Mainline", true, 3, 8),
        _ => return Err("SS429 unsupported M-profile scenario".into()),
    };
    let bits = target.implemented_bits.ok_or("SS429 missing NVIC width")?;
    let pre = target
        .preempt_bits
        .ok_or("SS429 missing preemption width")?;
    if !(min_bits..=max_bits).contains(&bits)
        || !(2..=bits.min(7)).contains(&pre)
        || target.counter_bits.is_some()
        || target.gic.is_some()
        || (fp && !max_fp)
    {
        return Err("SS429 inconsistent M-profile exception configuration".into());
    }
    let reserve = spec.stack_reserve_bytes;
    let used = spec.stack_used_bytes;
    let frame = if fp { 208 } else { 72 };
    if u64::from(reserve) + u64::from(used) + frame > u64::from(stack) {
        return Err(format!("SS429 insufficient stack for {} scenario", target.cpu).into());
    }
    let name = format!("rtContext{index}");
    text.push_str(&format!(
        "def {name} : RtMContext := ⟨{bits}, {pre}, {fp}, {stack}, {reserve}, {used}⟩\n"
    ));
    statement(
        text,
        &format!("cfgContext{index}"),
        &format!("RtMFacts {name}"),
        &format!("rtMSound {name} (by decide)"),
    );
    let priorities = [0x40u32, 0x80, 0xff].map(|x| x >> (8 - pre));
    Ok(
        json!({"architecture":arch,"timer":"SysTick","mask":"PRIMASK",
        "nvic_bits":bits,"effective_group_bits":pre,"svc_tick_pendsv":priorities,
        "fp_context":fp,"one_domain":true,"mve_context":false,"thread_stack_bytes":stack,
        "reserve_bytes":reserve,"assumed_stack_use_bytes":used,"max_context_bytes":frame,
        "handler_stack_checked":false}),
    )
}

fn counter(
    target: &Target,
    profile: &Profile,
    window: u32,
    index: usize,
    text: &mut String,
) -> Fallible<Value> {
    let (arch, kind, width, gic) = match target.cpu.as_str() {
        "cortex-r5" => ("Armv7-R", "BSP free-running compare", 32, true),
        "cortex-r52" => ("Armv8-R", "generic physical timer", 56, true),
        "rv32imac" => ("RV32IMAC", "mtimecmp split write", 64, false),
        "rv64imac" => ("RV64IMAC", "mtimecmp aligned write", 64, false),
        _ => return Err("SS429 unsupported counter CPU".into()),
    };
    if target.counter_bits != Some(width)
        || target.gic.is_some() != gic
        || target.implemented_bits.is_some()
        || target.preempt_bits.is_some()
        || profile.bounds.fpu_cycles != 0
        || profile.bounds.mpu_cycles != 0
        || window == 0
    {
        return Err("SS429 inconsistent comparator or GIC assumptions".into());
    }
    let timer = format!("rtTimer{index}");
    let args = format!("{timer}.counts {timer}.cycles (rtDelay rtCost{index}) {window} {width}");
    statement(
        text,
        &format!("cfgCounter{index}"),
        &format!("RtCounterFacts {args}"),
        &format!("rtCounterSound {args} (by decide)"),
    );
    if let Some(g) = &target.gic {
        let args = format!("{} {} {} {}", g.group_bits, g.timer, g.ordinary, g.mask);
        if !(1..=7).contains(&g.group_bits)
            || g.timer >= g.mask
            || g.mask > 255
            || g.ordinary > 255
            || g.timer >> (8 - g.group_bits) >= g.ordinary >> (8 - g.group_bits)
        {
            return Err("SS429 GIC mask or grouped priority blocks timer".into());
        }
        statement(
            text,
            &format!("cfgGic{index}"),
            &format!(
                "{} < {} ∧ (∀ r, {} ≤ r → r ≤ 255 → rtPriority {} {} < rtPriority {} r)",
                g.timer, g.mask, g.ordinary, g.group_bits, g.timer, g.group_bits
            ),
            &format!("rtGicSound {args} (by decide)"),
        );
    }
    Ok(
        json!({"architecture":arch,"timer":kind,"counter_usable_bits":width,"gic":target.gic,
        "mask":if gic {"IRQ. FIQ and exceptions must be bounded separately"} else {"MIE/MTIE"},
        "horizon_ticks_from_zero":window,"assumed_aligned_edges":true,"wrap_supported":false,
        "fp_context":false,"handler_stack_checked":false,"checks_split_update":target.cpu=="rv32imac"}),
    )
}

pub(super) struct Matrix {
    pub source: String,
    pub report: Value,
}

fn read(root: &Path) -> Fallible<(String, String)> {
    Ok((
        proof::model(root, "SSArch")?,
        fs::read_to_string(root.join("proof/targets.toml"))?,
    ))
}

pub(super) fn unchanged(root: &Path, report: &Value) -> Fallible<bool> {
    let (model, config) = read(root)?;
    Ok(report["model_sha256"] == ss_verify::hash(model.as_bytes())
        && report["scenarios_sha256"] == ss_verify::hash(config.as_bytes()))
}

pub(super) fn generate(root: &Path, p: &Project) -> Fallible<Matrix> {
    let (model, config) = read(root)?;
    let spec: Spec = toml::from_str(&config)?;
    let mut source = model.trim_start_matches("import Std\n").to_owned();
    let mut rows = Vec::new();
    let mut seen = BTreeSet::new();
    let kernel = &p.system.kernel;
    if spec.version != 1
        || spec.targets.is_empty()
        || spec.targets.len() > 32
        || kernel.tickless
        || p.chip()?.bare()
        || spec.stack_used_bytes == 0
    {
        return Err(
            "SS429 expected single-core periodic Cortex-M reference project and valid scenarios"
                .into(),
        );
    }
    let budgets = p
        .system
        .apps
        .iter()
        .flat_map(|a| {
            std::iter::once(a.budget_ticks).chain(a.threads.iter().map(|t| t.budget_ticks))
        })
        .collect();
    let stack = p
        .system
        .apps
        .iter()
        .flat_map(|a| &a.threads)
        .map(|t| t.stack_bytes)
        .min()
        .ok_or("SS429 no static thread stack")?;
    for (i, t) in spec.targets.iter().enumerate() {
        if !seen.insert(&t.cpu) {
            return Err("SS429 duplicate CPU scenario".into());
        }
        let index = i + 1;
        let b = spec
            .profiles
            .get(&t.profile)
            .ok_or("SS429 missing target limits")?;
        let is_m = t.cpu.starts_with("cortex-m");
        let timer = Timer {
            id: &index.to_string(),
            core_hz: b.core_hz,
            source_hz: b.source_hz,
            tick_hz: kernel.tick_hz,
            systick: is_m,
        };
        let clock = timer.describe(Some(&b.bounds), &budgets)?;
        let lag = clock.report["edge_response_cycles"]
            .as_u64()
            .ok_or("SS429 missing delay")?;
        let bounds = &b.bounds;
        if clock.report["status"] != "conditional"
            || bounds.exception_cycles == 0
            || bounds.memory_cycles == 0
            || bounds.dispatch_cycles == 0
            || bounds.tick_body_cycles == 0
            || bounds.masked_cycles == 0
        {
            return Err(format!("SS429 clock contract insufficient for {}", t.cpu).into());
        }
        source.push_str(&clock.text);
        source.push_str("\nnamespace SS\n");
        let mut inter = interfere(index, &b.irqs, lag, bounds.higher_irq_cycles, &mut source)?;
        let fixed = inter["least_fixed_point_cycles"]
            .as_u64()
            .ok_or("SS429 no fixed point")?;
        let lower = bounds.min_cpu_hz;
        let period = b.core_hz / kernel.tick_hz;
        let stop = ((u128::from(period - 1) + u128::from(fixed)) * 1_000_000_000)
            .div_ceil(u128::from(lower));
        inter["stop_ns"] = json!(u64::try_from(stop)?);
        let jobs = format!(
            "rtIrqs{index} (rtDelay rtCost{index} - rtCost{index}.higher) rtCost{index}.higher"
        );
        let limits = format!("rtTimer{index}.cycles {lower} {stop}");
        statement(&mut source,&format!("cfgResponse{index}"),
            &format!("RtResponseFacts {jobs} {limits}"),
            &format!("rtResponseSound {jobs} {fixed} {limits} cfgInterference{index}.1 cfgInterference{index}.2.1 (by decide)"));
        let arch = if is_m {
            cortex_m(t, bounds.fpu_cycles > 0, stack, &spec, index, &mut source)?
        } else {
            let span =
                (u128::from(spec.horizon_ticks) + 1) * u128::from(b.source_hz / kernel.tick_hz);
            if span >= 1u128.checked_shl(t.counter_bits.unwrap_or(0)).unwrap_or(0) {
                return Err("SS429 counter range exceeded".into());
            }
            counter(t, b, spec.horizon_ticks, index, &mut source)?
        };
        source.push_str("end SS\n");
        rows.push(
            json!({"index":index,"cpu":t.cpu,"profile":t.profile,"status":"conditional",
            "architecture":arch,"latency":clock.report,"interference":inter,
            "firmware_port_status":"N/A","hardware_time_status":"UNKNOWN"}),
        );
    }
    Ok(Matrix {
        source,
        report: json!({"model_sha256":ss_verify::hash(model.as_bytes()),
        "scenarios_sha256":ss_verify::hash(config.as_bytes()),"targets":rows,
        "scope":"REFERENCE_SCENARIOS_ONLY","shared_inputs":"tick rate, budgets, minimum static stack and abstract job demand",
        "limitations":"No hardware or binary proof, no actual clock or compiler cost inference, no cross-domain or vector state."}),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn source(period: u32) -> Irq {
        Irq {
            cost: 100,
            period,
            jitter: 3,
            carry: 1,
        }
    }
    #[test]
    fn admission_and_fixed_point() {
        assert_eq!(workload(&[source(1000)], 997), 200);
        assert_eq!(workload(&[source(1000)], 998), 300);
        let mut text = String::new();
        let v = interfere(1, &[source(1000)], 1200, 300, &mut text).unwrap();
        assert_eq!(v["least_fixed_point_cycles"], 1200);
        assert_eq!(v["iterations"], 2);
        assert!(interfere(1, &[source(1000)], 1200, 299, &mut text).is_err());
        assert!(interfere(1, &[source(0)], 1200, 300, &mut text).is_err());
        assert!(interfere(1, &[source(1)], u32::MAX as u64, u32::MAX - 1, &mut text).is_err());
    }
}
