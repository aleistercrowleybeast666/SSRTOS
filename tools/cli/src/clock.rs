//! Explicit timer, latency and charge certificates. Rates are not inferred
//! from the largest timing sample or from nominal exception cycle tables.
use crate::{realtime::statement, Fallible, Project};
use serde_json::{json, Value};
use ss_config::Latency;
use std::collections::BTreeSet;

pub(super) struct Clock {
    pub text: String,
    pub report: Value,
}

fn ns(cycles: u128, hz: u32) -> u128 {
    (cycles * 1_000_000_000).div_ceil(u128::from(hz))
}

fn cost_values(b: &Latency) -> [u32; 10] {
    [
        b.delivery_cycles,
        b.masked_cycles,
        b.higher_irq_cycles,
        b.exception_cycles,
        b.tick_body_cycles,
        b.dispatch_cycles,
        b.fpu_cycles,
        b.mpu_cycles,
        b.memory_cycles,
        b.contention_cycles,
    ]
}

#[derive(Debug)]
pub(super) struct Timer<'a> {
    pub id: &'a str,
    pub core_hz: u32,
    pub source_hz: u32,
    pub tick_hz: u32,
    pub systick: bool,
}

impl Timer<'_> {
    pub fn describe(&self, limits: Option<&Latency>, budgets: &BTreeSet<u32>) -> Fallible<Clock> {
        // All callers use either a fixed literal or an ASCII decimal index.
        if !self.id.bytes().all(|c| c.is_ascii_digit())
            || self.tick_hz == 0
            || self.core_hz == 0
            || self.source_hz == 0
            || !self.core_hz.is_multiple_of(self.tick_hz)
            || !self.source_hz.is_multiple_of(self.tick_hz)
        {
            return Err("SS428 unrepresentable timer period".into());
        }
        let p = self.core_hz / self.tick_hz;
        let n = self.source_hz / self.tick_hz;
        if self.systick && (n != p || !(2..=1 << 24).contains(&n)) {
            return Err("SS428 invalid SysTick period".into());
        }
        let index = self.id;
        let timer = format!("rtTimer{index}");
        let kind = if self.systick { "sysTick" } else { "counter" };
        let mut text = format!(
            "\nnamespace SS\ndef {timer} : RtTimer := ⟨.{kind}, {}, {}, {}, {p}, {n}⟩\n",
            self.core_hz, self.source_hz, self.tick_hz
        );
        statement(
            &mut text,
            &format!("cfgTimer{index}"),
            &format!("RtTimerFacts {timer}"),
            &format!("rtTimerSound {timer} (by decide)"),
        );
        let mut report = json!({
            "timer":kind,"nominal_cpu_hz":self.core_hz,"source_hz":self.source_hz,
            "tick_hz":self.tick_hz,"timer_counts_per_tick":n,"cycles_per_tick":p,
            "systick_reload":if self.systick {Some(n-1)} else {None},
            "timer_ratio_checked":true,"status":"unknown","periodic":true,
            "hardware_time_status":"UNKNOWN",
            "assumption":"Constant cycles per tick, bounded event delivery, no missed ticks or unaccounted switches. Declared bounds are hypotheses."
        });
        if let Some(b) = limits {
            let numbers = cost_values(b);
            let lag: u64 = numbers.iter().map(|v| u64::from(*v)).sum();
            let stop = u64::from(p - 1) + lag;
            let lower = b.min_cpu_hz;
            if lower == 0
                || lower > self.core_hz
                || b.max_intervals_per_budget == 0
                || b.stop_limit_ns == 0
            {
                return Err("SS428 invalid frequency bound, interval count or time limit".into());
            }
            let limit = b.stop_limit_ns;
            let bound_ns = ns(u128::from(stop), lower);
            let separated = lag < u64::from(p);
            let within = bound_ns <= u128::from(limit);
            let cost = format!("rtCost{index}");
            let args = format!("{timer} {cost} {lower} {limit}");
            let values = numbers.map(|v| v.to_string()).join(", ");
            text.push_str(&format!("def {cost} : RtCost := ⟨{values}⟩\n"));
            statement(&mut text,&format!("cfgDelay{index}"),
                &format!("rtDelay {cost} = {lag} ∧ rtStopCycles {timer} {cost} = {stop} ∧ rtNs {stop} {lower} = {bound_ns}"),"by decide");
            let mut epochs = vec![];
            if separated && within {
                statement(
                    &mut text,
                    &format!("cfgLatency{index}"),
                    &format!("RtLatencyFacts {args}"),
                    &format!("rtLatencySound {args} (by decide)"),
                );
                let count = b.max_intervals_per_budget;
                for &q in budgets.iter().filter(|v| **v > 0) {
                    let cycles =
                        u128::from(q) * u128::from(p) + u128::from(count) * u128::from(stop);
                    let upper = ns(cycles, lower);
                    statement(&mut text,&format!("cfgEpoch{index}_{q}"),
                        &format!("∀ hz (xs : List RtSlice), {lower} ≤ hz → xs.length ≤ {count} → (xs.map RtSlice.paid).sum ≤ {q} →\n    (∀ s ∈ xs, RtAccounted {timer}.cycles (rtDelay {cost}) s) →\n    (xs.map rtRunCycles).sum * 1000000000 ≤ {upper} * hz"),
                        &format!("rtEpochBound {args} {q} {count} {upper} cfgLatency{index} (by decide)"));
                    epochs.push(json!({"budget_ticks":q,"max_intervals":count,
                        "cycles_decimal":cycles.to_string(),"ns_decimal":upper.to_string()}));
                }
            } else {
                statement(
                    &mut text,
                    &format!("cfgLatencyRefused{index}"),
                    &format!("rtLatencyValid {args} = false"),
                    "by decide",
                );
            }
            report["status"] = if separated && within {
                "conditional"
            } else {
                "insufficient"
            }
            .into();
            report["declared"] = json!(b);
            report["edge_response_cycles"] = json!(lag);
            report["sampling_cycles"] = json!(p - 1);
            report["stop_cycles"] = json!(stop);
            report["stop_ns"] = json!(u64::try_from(bound_ns).ok());
            report["stop_ns_decimal"] = json!(bound_ns.to_string());
            report["strictly_before_next_edge"] = json!(separated);
            report["within_stop_limit"] = json!(within);
            report["epoch_bounds"] = json!(epochs);
        }
        text.push_str("end SS\n");
        Ok(Clock { text, report })
    }
}

pub(super) fn project(p: &Project) -> Fallible<Clock> {
    let chip = p.chip()?;
    let kernel = &p.system.kernel;
    if chip.bare() || kernel.tickless {
        return Ok(Clock {
            text: String::new(),
            report: json!({"status":"unknown","timer_ratio_checked":false,
            "hardware_time_status":"UNKNOWN","reason":"Only periodic Cortex-M project timers are currently mapped."}),
        });
    }
    let budgets: BTreeSet<_> = p
        .system
        .apps
        .iter()
        .flat_map(|a| {
            std::iter::once(a.budget_ticks).chain(a.threads.iter().map(|t| t.budget_ticks))
        })
        .collect();
    let mut clock = Timer {
        id: "0",
        core_hz: p.hardware.cpu_hz,
        source_hz: p.hardware.cpu_hz,
        tick_hz: kernel.tick_hz,
        systick: true,
    }
    .describe(kernel.latency.as_ref(), &budgets)?;
    let rates = p.rates()?;
    clock.report["clock_tree"] = json!(rates);
    if p.system.mode == ss_config::Mode::Protected {
        let timer = rates.budget_hz.ok_or("SS407 missing budget timer")?;
        clock.report["physical_budget"] = json!({"counter_hz": timer, "counts_per_tick":timer / kernel.tick_hz,
            "cpu_cycles_per_tick":p.hardware.cpu_hz/kernel.tick_hz, "stop_bound_ns":null});
    }
    clock.report["target"] = json!({"mcu":chip.mcu,"cpu":chip.cpu,"fpu":chip.fpu,
        "mpu":kernel.mpu,"icache":p.hardware.icache,"dcache":p.hardware.dcache});
    Ok(clock)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn timer(n: u32) -> Timer<'static> {
        Timer {
            id: "0",
            core_hz: n,
            source_hz: n,
            tick_hz: 1,
            systick: true,
        }
    }
    #[test]
    fn cycle_rounding_and_reload_boundaries() {
        for n in [1, 2, 16_777_216, 16_777_217] {
            let result = timer(n).describe(None, &BTreeSet::new());
            assert_eq!(result.is_ok(), (2..=16_777_216).contains(&n));
        }
        assert_eq!(ns(1, 64_000_000), 16);
        assert_eq!(ns(2, 16_000_000), 125);
        let mut rv = timer(1_000_000);
        rv.systick = false;
        rv.tick_hz = 2000;
        rv.source_hz = 32768;
        assert!(rv.describe(None, &BTreeSet::new()).is_err());
    }
}
