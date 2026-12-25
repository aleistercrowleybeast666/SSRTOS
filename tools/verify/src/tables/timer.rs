//! Check physical units directly against final route bytes. Do not call the
//! generator's PSC/ARR solver: a matching table could reproduce a bad plan.
use super::{check, word, Project, Result};

pub(super) fn verify(p: &Project, name: &str, row: &[u8]) -> Result<()> {
    let d = p
        .hardware
        .devices
        .iter()
        .find(|d| d.name == name)
        .ok_or("missing timer configuration")?;
    let hz = p
        .rates()?
        .driver_hz(name, p.chip()?.driver)
        .ok_or("missing timer rate")?;
    check(
        word(row, 16) == hz && valid(d, hz, word(row, 20), word(row, 24), word(row, 32) >> 26 & 7),
        "timer rate, units or cycle length mismatch",
    )
}

fn valid(d: &ss_config::Device, hz: u32, psc: u32, counts: u32, mode: u32) -> bool {
    let s = &d.settings;
    if hz == 0 || psc > 65535 || counts < 2 || mode != s.get("counter_mode").copied().unwrap_or(0) {
        return false;
    }
    if s.get("encoder") == Some(&1) {
        return psc == 0 && counts == s.get("period_counts").copied().unwrap_or(65535);
    }
    if let Some(&raw) = s.get("period_counts") {
        return raw == counts && psc == s.get("prescaler").copied().unwrap_or(0);
    }
    let divider = u128::from(psc) + 1;
    let source = u128::from(hz);
    let cycle_ticks = if mode >= 2 {
        2 * u128::from(counts - 1)
    } else {
        u128::from(counts)
    };
    let clocks = divider * cycle_ticks;
    if let Some(&ns) = s.get("period_ns") {
        return clocks * 1_000_000_000 == source * u128::from(ns);
    }
    if let Some(&frequency) = s.get("frequency_hz") {
        return clocks * u128::from(frequency) == source;
    }
    // The public PWM and input-capture units must be 1 us as well.
    source == divider * 1_000_000 && counts == s.get("period_us").copied().unwrap_or(1000)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn dev(spec: serde_json::Value) -> ss_config::Device {
        serde_json::from_value(serde_json::json!({"name":"TIM3","settings":spec})).unwrap()
    }
    #[test]
    fn rejects_a_self_consistent_descriptor_with_wrong_pwm_units() {
        let request = dev(serde_json::json!({"period_us":1000}));
        assert!(!valid(&request, 12_500_000, 11, 1000, 0));
        assert!(!valid(&request, 12_500_000, 24, 500, 0));
        assert!(valid(&request, 12_000_000, 11, 1000, 0));
        let c = dev(serde_json::json!({"period_ns":1000000,"counter_mode":3}));
        assert!(valid(&c, 12_500_000, 0, 6251, 3));
        assert!(!valid(&c, 12_500_000, 0, 6250, 3));
        assert!(!valid(&c, 12_500_000, 0, 12500, 0));
        let f = dev(serde_json::json!({"frequency_hz":999}));
        assert!(!valid(&f, 1_000_000, 0, 1001, 0));
    }
}
