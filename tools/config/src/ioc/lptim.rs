//! Convert only the pin-free internal clock use case.
use super::{Device, Fields, Import};
use std::collections::BTreeMap;
fn convert(d: &mut Device, key: &str, value: &str) -> bool {
    let option = match (key, value) {
        ("ClockPrescaler" | "Prescaler", v) => {
            let Some(div) = v
                .strip_prefix("LPTIM_PRESCALER_DIV")
                .unwrap_or(v)
                .parse::<u32>()
                .ok()
                .filter(|n| n.is_power_of_two() && *n <= 128)
            else {
                return false;
            };
            ("prescaler", div)
        }
        ("Period" | "AutoReload", v) => {
            let Some(n) = v.parse::<u32>().ok().filter(|n| (1..=65535).contains(n)) else {
                return false;
            };
            ("counts", n + 1)
        }
        ("ClockSource", "LPTIM_CLOCKSOURCE_APBCLOCK_LPOSC")
        | ("CounterSource", "LPTIM_COUNTERSOURCE_INTERNAL")
        | ("TriggerSource", "LPTIM_TRIGSOURCE_SOFTWARE")
        | ("UpdateMode", "LPTIM_UPDATE_IMMEDIATE")
        | ("Input1Source", "LPTIM_INPUT1SOURCE_GPIO")
        | ("Input2Source", "LPTIM_INPUT2SOURCE_GPIO")
        | ("UltraLowPowerClockPolarity", "LPTIM_CLOCKPOLARITY_RISING")
        | ("ClockSampleTime", "LPTIM_CLOCKSAMPLETIME_DIRECTTRANSITION")
        | ("IPParameters", _) => return true,
        _ => return false,
    };
    if d.settings.get(option.0).is_some_and(|v| *v != option.1) {
        return false;
    }
    d.settings.insert(option.0.into(), option.1);
    true
}
pub(super) fn apply(
    data: &Fields,
    p: &mut Import,
    items: &mut BTreeMap<String, Device>,
    db: &BTreeMap<String, super::hardware::Peripheral>,
) {
    for d in items
        .values_mut()
        .filter(|d| crate::lptim::instance(&d.name))
    {
        let active = d.settings.get("init") == Some(&1);
        if active && d.irq.is_none() {
            d.irq = db.get(&d.name).map(|v| v.irq);
            p.warnings.push(format!(
                "{} uses its SSRTOS wake IRQ and ignores CubeMX priorities",
                d.name
            ))
        }
        let prefix = format!("{}.", d.name);
        let external = format!("{}_", d.name);
        for (k, (line, v)) in data {
            if let Some(key) = k.strip_prefix(&prefix) {
                if !convert(d, key, v) {
                    let msg=format!("{} needs internal clock, software trigger and immediate update. Review {k}={v} at line {line}",d.name);
                    if active {
                        p.conflicts.push(msg)
                    } else {
                        p.warnings.push(msg)
                    }
                }
            }
            if active
                && ((k.starts_with('P') && k.ends_with(".Signal") && v.starts_with(&external))
                    || (k.starts_with(&format!("VP_{}_", d.name))
                        && ["PWM", "ENCODER", "EXTERNAL", "TIMEOUT"]
                            .iter()
                            .any(|s| format!("{k}={v}").to_uppercase().contains(s))))
            {
                p.conflicts.push(format!(
                    "{} external pins or unsupported mode at line {line}",
                    d.name
                ));
            }
        }
    }
}
#[cfg(test)]
mod tests {
    use crate::ioc::parse;
    const CASE:&str="Mcu.CPN=STM32G474RET6\nMcu.IP0=LPTIM1\nRCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI\nRCC.LPTIM1ClockSelection=RCC_LPTIM1CLKSOURCE_LSI\nLPTIM1.ClockPrescaler=LPTIM_PRESCALER_DIV8\nLPTIM1.Period=999\nLPTIM1.ClockSource=LPTIM_CLOCKSOURCE_APBCLOCK_LPOSC";
    #[test]
    fn alarm_clock_and_mode() {
        let parsed = parse(CASE, None, &["LPTIM1"]).unwrap();
        assert!(parsed.conflicts.is_empty(), "{:?}", parsed.conflicts);
        let d = &parsed.hardware.devices[0];
        assert_eq!(
            (d.irq, d.settings["prescaler"], d.settings["counts"]),
            (Some(49), 8, 1000)
        );
        assert_eq!(
            parsed.hardware.clock.unwrap().options.kernels["LPTIM1"],
            "LSI"
        );
        for line in [
            "LPTIM1.Prescaler=4",
            "LPTIM1.CounterSource=LPTIM_COUNTERSOURCE_EXTERNAL",
            "PB5.Signal=LPTIM1_IN1",
            "VP_LPTIM1_VS_PWM.Mode=PWM",
        ] {
            let input = format!("{CASE}\n{line}");
            assert!(
                !parse(&input, None, &["LPTIM1"])
                    .unwrap()
                    .conflicts
                    .is_empty(),
                "{line}"
            );
        }
    }
}
