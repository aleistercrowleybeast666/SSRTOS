//! CubeMX I2C clock fields use different units in the legacy and modern editors.
use super::Fields;
fn explicit(key: &str, s: &str) -> Option<u32> {
    let value = s.parse::<u32>().ok()?;
    let hz = if key == "Speed" {
        value.checked_mul(1000)?
    } else {
        value
    };
    (10_000..=1_000_000).contains(&hz).then_some(hz)
}

pub(super) fn convert(
    data: &Fields,
    name: &str,
    key: &str,
    s: &str,
) -> Option<(&'static str, Option<u32>)> {
    Some(match key {
        "ClockSpeed" | "I2C_Speed_Frequency" | "Speed" => ("speed_hz", explicit(key, s)),
        "I2C_Speed_Mode" => {
            let (min, max) = match s {
                "I2C_Standard" => (10_000, 100_000),
                "I2C_Fast" => (100_001, 400_000),
                "I2C_Fast_Plus" => (400_001, 1_000_000),
                _ => return Some(("speed_hz", None)),
            };
            let desired = ["ClockSpeed", "I2C_Speed_Frequency", "Speed"]
                .iter()
                .find_map(|k| {
                    data.get(&format!("{name}.{k}"))
                        .map(|(_, raw)| explicit(k, raw))
                })
                .unwrap_or(Some(max));
            ("speed_hz", desired.filter(|v| (min..=max).contains(v)))
        }
        "Analog_Filter" | "AnalogFilter" => (
            "analog_filter",
            match s {
                "I2C_ANALOGFILTER_ENABLE" => Some(1),
                "I2C_ANALOGFILTER_DISABLE" => Some(0),
                _ => None,
            },
        ),
        "I2C_Coeff_DF" | "DigitalFilter" => ("digital_filter", s.parse().ok().filter(|&n| n <= 15)),
        "I2C_Rise_Time" => ("rise_ns", s.parse().ok().filter(|&n| n <= 1000)),
        "I2C_Fall_Time" => ("fall_ns", s.parse().ok().filter(|&n| n <= 300)),
        "DutyCycle" => (
            "duty_cycle",
            match s {
                "I2C_DUTYCYCLE_2" => Some(2),
                "I2C_DUTYCYCLE_16_9" => Some(16),
                _ => None,
            },
        ),
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::super::parse;
    #[test]
    fn speed_mode_is_a_class_when_an_explicit_rate_is_present() {
        let s="Mcu.CPN=STM32G474RET6\nI2C1.I2C_Speed_Mode=I2C_Fast\nI2C1.Speed=250\nI2C1.Analog_Filter=I2C_ANALOGFILTER_DISABLE\nI2C1.I2C_Coeff_DF=4\nI2C1.I2C_Rise_Time=203\nI2C1.I2C_Fall_Time=72\n";
        let d = parse(s, None, &["I2C1"]).unwrap();
        assert!(d.conflicts.is_empty());
        let settings = &d.hardware.devices[0].settings;
        for (key, n) in [
            ("speed_hz", 250000),
            ("analog_filter", 0),
            ("digital_filter", 4),
            ("rise_ns", 203),
            ("fall_ns", 72),
        ] {
            assert_eq!(settings[key], n);
        }
        for item in [
            "ClockSpeed=200000",
            "DigitalFilter=16",
            "AnalogFilter=I2C_ANALOGFILTER_ENABLE",
            "DutyCycle=16",
            "ClockSpeed=125",
        ] {
            let d = parse(&format!("{s}I2C1.{item}\n"), None, &["I2C1"]).unwrap();
            assert!(!d.conflicts.is_empty(), "{item}");
        }
        for rate in [90, 401, u32::MAX] {
            let d = parse(
                &s.replace("Speed=250", &format!("Speed={rate}")),
                None,
                &["I2C1"],
            )
            .unwrap();
            assert!(!d.conflicts.is_empty());
        }
        let d = parse(
            "Mcu.CPN=STM32F103C8T6\nI2C1.ClockSpeed=320000\nI2C1.DutyCycle=I2C_DUTYCYCLE_16_9",
            None,
            &["I2C1"],
        )
        .unwrap();
        assert_eq!(d.hardware.devices[0].settings["duty_cycle"], 16);
        assert_eq!(d.hardware.devices[0].settings["speed_hz"], 320000);
    }
}
