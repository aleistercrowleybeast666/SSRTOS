//! Discrete cyclic supply and conservative fixed-priority demand screening.
use serde_json::{json, Value};
use ss_config::{Project, Window};

fn overlap(start: u64, end: u64, lo: u64, hi: u64) -> u64 {
    end.min(hi).saturating_sub(start.max(lo))
}

/// Minimum gross supply over every possible start phase. For the partial
/// frame, intersection length is piecewise linear with breakpoints when the
/// start or end of the interval coincides with a window edge.
pub fn minimum(frame: u32, windows: &[Window], owner: &str, span: u32) -> (u64, u32) {
    let f = u64::from(frame);
    let span = u64::from(span);
    if f == 0 {
        return (span, 0);
    }
    let tail = span % f;
    let slots: Vec<_> = windows
        .iter()
        .filter(|w| w.app == owner)
        .map(|w| {
            let lo = u64::from(w.start_ticks);
            (lo, lo + u64::from(w.length_ticks))
        })
        .collect();
    let full = span / f * slots.iter().map(|(a, b)| b - a).sum::<u64>();
    let mut minimum = (tail, 0u32);
    for &(lo, hi) in &slots {
        for phase in [lo, hi, (lo + f - tail) % f, (hi + f - tail) % f] {
            let service = slots
                .iter()
                .map(|&(a, b)| {
                    overlap(phase, phase + tail, a, b) + overlap(phase, phase + tail, a + f, b + f)
                })
                .sum::<u64>();
            minimum = minimum.min((service, (phase % f) as u32));
        }
    }
    if slots.is_empty() {
        (0, 0)
    } else {
        (full + minimum.0, minimum.1)
    }
}
pub fn timing(p: &Project) -> Value {
    let s = &p.system;
    let k = &s.kernel;
    let mut rows = Vec::new();
    for app in &s.apps {
        for t in &app.threads {
            let span = t.deadline_ticks;
            let (gross, witness) = minimum(k.frame_ticks, &s.windows, &app.name, span);
            let mut unknown = Vec::new();
            if p.chip().is_ok_and(|c| c.cores() > 1) {
                unknown.push("inter-core IPI, atomic retry and shared-bus interference bounds");
            }
            if span == 0 || t.period_ticks == 0 {
                unknown.push("no constrained periodic deadline");
            }
            if k.tickless {
                unknown.push("variable tick intervals");
            }
            if app.dynamic.is_some() {
                unknown.push("dynamic arrivals");
            }
            if app
                .threads
                .iter()
                .any(|u| u.threshold.is_some_and(|x| x != u.priority))
            {
                unknown.push("preemption thresholds");
            }
            if k.frame_ticks == 0 {
                unknown.push("no reserved application windows");
            }
            if app.max_block_ticks.is_none() {
                unknown.push("blocking bound");
            }
            if k.irq_bound_ticks.is_none() || k.overhead_ticks.is_none() {
                unknown.push("IRQ or kernel/recovery bound");
            }
            if t.wcet_ticks.is_none() {
                unknown.push("job WCET");
            }
            if t.budget_ticks == 0
                || t.replenish_ticks != t.period_ticks
                || t.period_ticks != k.frame_ticks
                || app.replenish_ticks != k.frame_ticks
            {
                unknown.push("budget, release and frame alignment");
            }
            let mut demand =
                u64::from(t.wcet_ticks.unwrap_or(0)) + u64::from(app.max_block_ticks.unwrap_or(0));
            let mut frame_load = 0u64;
            for other in &app.threads {
                if other.period_ticks == 0
                    || other.deadline_ticks == 0
                    || other.wcet_ticks.is_none()
                {
                    unknown.push("peer execution or arrival bound");
                    continue;
                }
                if other.period_ticks != k.frame_ticks
                    || other.replenish_ticks != k.frame_ticks
                    || other.wcet_ticks > Some(other.budget_ticks)
                {
                    unknown.push("peer budget alignment");
                }
                let cost = u64::from(other.wcet_ticks.unwrap());
                frame_load = frame_load.saturating_add(cost);
                if other.entry != t.entry && other.priority <= t.priority {
                    demand =
                        demand.saturating_add(u64::from(span.div_ceil(other.period_ticks)) * cost);
                }
            }
            // Every interval of length D can touch at most ceil(D/F)+1 frames.
            let touched = if k.frame_ticks == 0 {
                1
            } else {
                u64::from(span.div_ceil(k.frame_ticks)) + 1
            };
            let reserve = touched.saturating_mul(
                u64::from(k.irq_bound_ticks.unwrap_or(0))
                    + u64::from(k.overhead_ticks.unwrap_or(0)),
            );
            let net = gross.saturating_sub(reserve);
            unknown.sort_unstable();
            unknown.dedup();
            let result = if !unknown.is_empty() {
                "unknown"
            } else if demand > net
                || frame_load > u64::from(app.budget_ticks)
                || t.wcet_ticks > Some(t.budget_ticks)
            {
                "insufficient"
            } else {
                "conditional"
            };
            rows.push(json!({"app":app.name,"entry":t.entry,"period_ticks":t.period_ticks,"deadline_ticks":span,
                "thread_budget_ticks":t.budget_ticks,"app_budget_ticks":app.budget_ticks,
                "gross_supply_ticks":gross,"minimum_phase_ticks":witness,"net_supply_if_stated_bounds_hold":net,
                "reserve_ticks":reserve,"frame_load_ticks":frame_load,
                "known_demand_ticks":demand,"status":result,"missing_or_unsupported":unknown}));
        }
    }
    json!({"basis":"synchronous, frame-aligned releases, no self-suspension or independent jitter, stated WCET, blocking and overhead bounds",
       "rows":rows,"hardware_bounds_status":"UNKNOWN","stop_latency_bound_ticks":null,"schedulability_status":"UNKNOWN"})
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn long_intervals_use_wide_sums_without_unfolding_the_period() {
        let max = 0x7fff_ffff;
        let windows = [
            Window {
                app: "a".into(),
                start_ticks: 0,
                length_ticks: 1,
            },
            Window {
                app: "a".into(),
                start_ticks: max - 23,
                length_ticks: 23,
            },
        ];
        let (value, phase) = minimum(max, &windows, "a", max - 4);
        assert_eq!(value, 20);
        assert!(phase < max);
        assert_eq!(minimum(max, &windows, "a", max), (24, 0));
        assert_eq!(minimum(0, &[], "a", max), (u64::from(max), 0));
    }
    #[test]
    fn supply_matches_exhaustive_integral() {
        for f in 2..=10 {
            for mask in 0..(1u32 << f) {
                let windows: Vec<_> = (0..f)
                    .filter(|i| mask & (1 << i) != 0)
                    .map(|i| Window {
                        app: "p".into(),
                        start_ticks: i,
                        length_ticks: 1,
                    })
                    .collect();
                for span in 1..=2 * f + 1 {
                    let expected = (0..f)
                        .map(|i| (i..i + span).filter(|t| mask & (1 << (t % f)) != 0).count())
                        .min()
                        .unwrap();
                    let (gross, phase) = minimum(f, &windows, "p", span);
                    assert!(phase < f);
                    let witnessed = (phase..phase + span)
                        .filter(|t| mask & (1 << (t % f)) != 0)
                        .count();
                    assert_eq!(gross, expected as u64);
                    assert_eq!(witnessed, expected);
                }
            }
        }
    }
}
