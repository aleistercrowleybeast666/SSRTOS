//! Exact nominal PWM/counter period synthesis. No frequency rounding.
//! A center-aligned cycle visits the two endpoints only once.
use super::Device;

pub(super) fn solve(
    d: &Device,
    hz: u32,
    limit: u32,
    center: bool,
) -> Result<Option<(u32, u32)>, &'static str> {
    let s = &d.settings;
    let ns = s.get("period_ns");
    let rate = s.get("frequency_hz");
    if rate.is_none() && ns.is_none() {
        return Ok(None);
    }
    if ns.is_some() && rate.is_some()
        || hz == 0
        || ["period_us", "period_counts", "prescaler"]
            .iter()
            .any(|&k| s.contains_key(k))
        || ["encoder", "trgo"].iter().any(|&k| s.get(k) == Some(&1))
    {
        return Err("select one timer frequency_hz or period_ns without PSC, period_counts, period_us, encoder or ADC TRGO");
    }
    let ticks = if let Some(&rate) = rate {
        if rate == 0 || !hz.is_multiple_of(rate) {
            return Err("timer frequency_hz has no exact integer clock ratio");
        }
        u64::from(hz / rate)
    } else {
        let product = u64::from(hz) * u64::from(ns.copied().unwrap_or(0));
        if product == 0 || !product.is_multiple_of(1_000_000_000) {
            return Err("timer period_ns is not a positive integral number of source cycles");
        }
        product / 1_000_000_000
    };
    if center && ticks % 2 != 0 {
        return Err("center-aligned timer cycle needs an even number of clocks");
    }
    let span = ticks / (1 + u64::from(center));
    let add = u64::from(center);
    let minimum = span.div_ceil(u64::from(limit) - add);
    for div in minimum.max(1)..=65536.min(span) {
        if span.is_multiple_of(div) {
            let counts = span / div + add;
            if counts >= 2 && counts <= u64::from(limit) {
                return Ok(Some(((div - 1) as u32, counts as u32)));
            }
        }
    }
    Err("no exact timer prescaler and auto-reload. Use explicit prescaler and period_counts")
}

#[cfg(test)]
mod tests {
    fn plan(opts: &str, hz: u32) -> Result<[u32; 6], &'static str> {
        let d = toml::from_str(&format!("name='TIM3'\nsettings={{init=1,{opts}}}")).unwrap();
        super::super::words(&d, "f407", hz)
    }
    #[test]
    fn reject_inexact_microseconds_and_keep_count_units_explicit() {
        for hz in [1_000_001, 11_999_999, 12_500_000, 999_999, 100_500_000] {
            assert!(plan("period_us=1000,pwm=1", hz).is_err());
            assert!(plan("capture=1", hz).is_err());
            assert!(plan("encoder=1,period_counts=65536", hz).is_ok());
        }
        for opts in ["period_ns=1000000", "frequency_hz=1000"] {
            assert_eq!(&plan(opts, 12_500_000).unwrap()[1..3], &[0, 12500]);
        }
        assert_eq!(
            &plan("period_us=1000", 12_000_000).unwrap()[1..3],
            &[11, 1000]
        );
        for other in [
            "frequency_hz=12",
            "period_us=1",
            "prescaler=2",
            "encoder=1",
            "period_counts=100",
            "trgo=1,one_pulse=1",
        ] {
            assert!(plan(&format!("period_ns=1000000,{other}"), 12_500_000).is_err());
        }
        for opts in [
            "period_ns=0",
            "frequency_hz=0",
            "frequency_hz=3",
            "period_ns=7",
            "frequency_hz=12500000",
            "frequency_hz=100000,counter_mode=3",
        ] {
            assert!(plan(opts, 12_500_000).is_err());
        }
    }
    #[test]
    fn exact_auto_reload_is_maximal_in_up_down_and_center_modes() {
        for f in [1u32, 10, 25, 1000, 2000, 10000, 50000, 1_000_000] {
            for mode in 0..5 {
                let plan = plan(
                    &format!("frequency_hz={f},pwm=1,counter_mode={mode}"),
                    120_000_000,
                )
                .unwrap();
                let period = |n| if mode < 2 { n } else { 2 * (n - 1) };
                assert_eq!(period(plan[2]) * (plan[1] + 1) * f, 120_000_000);
                assert!(plan[2] <= 65535);
                for div in 1..=plan[1] {
                    let total = 120_000_000 / f;
                    let t = total / div;
                    assert!(total % div != 0 || (mode >= 2 && t % 2 != 0) || t > period(65535));
                }
            }
        }
    }
}
