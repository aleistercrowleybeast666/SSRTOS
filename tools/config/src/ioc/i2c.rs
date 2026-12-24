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

pub(super) fn address_field(k: &str) -> bool {
    matches!(
        k,
        "OwnAddress"
            | "OwnAddress1"
            | "OwnAddress2"
            | "OwnAddress22"
            | "DualAddressMode"
            | "GeneralCallMode"
            | "NoStretchMode"
    ) || k.to_ascii_lowercase().starts_with("smbus")
}

pub(super) fn address(data: &Fields, d: &crate::Device) -> Result<Option<u32>, &'static str> {
    let key = |k: &str| format!("{}.{k}", d.name);
    let value = |k: &str| data.get(&key(k)).map(|(_, v)| v.as_str());
    let num = |k: &str| -> Result<Option<u32>, &'static str> {
        value(k)
            .map(|s| {
                match s.strip_prefix("0x").or_else(|| s.strip_prefix("0X")) {
                    Some(hex) => u32::from_str_radix(hex, 16),
                    None => s.parse(),
                }
                .map_err(|_| "expected a numeric I2C own address")
            })
            .transpose()
    };
    let prefix = key("");
    if data.keys().any(|k| {
        k.strip_prefix(&prefix)
            .is_some_and(|v| v.to_ascii_lowercase().starts_with("smbus"))
    }) {
        return Err(
            "SMBus needs an explicit adapter. Do not assume ordinary I2C timing or addressing",
        );
    }
    if value("DualAddressMode").is_some_and(|v| v != "I2C_DUALADDRESS_DISABLE")
        || value("GeneralCallMode").is_some_and(|v| v != "I2C_GENERALCALL_DISABLE")
        || value("NoStretchMode").is_some_and(|v| v != "I2C_NOSTRETCH_DISABLE")
        || num("OwnAddress2")?.unwrap_or(0) != 0
        || num("OwnAddress22")?.unwrap_or(0) != 0
    {
        return Err("only one individual I2C address with clock stretching is supported");
    }
    let own = num("OwnAddress")?.unwrap_or(0);
    if num("OwnAddress1")?.is_some_and(|v| Some(v) != own.checked_mul(2)) {
        return Err("check unshifted OwnAddress and the derived register value OwnAddress1");
    }
    if own == 0 {
        return Ok(None);
    }
    if !(8..=119).contains(&own) || d.settings.get("address_bits") == Some(&10) {
        return Err("I2C slave requires an unshifted 7-bit OwnAddress from 8 through 119");
    }
    Ok(Some(own))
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
    fn unshifted_addresses_and_derived_registers_must_agree() {
        let s = "Mcu.CPN=STM32F407VET6\nI2C1.OwnAddress=0x42\nI2C1.OwnAddress1=132\n";
        let d = parse(s, None, &["I2C1"]).unwrap();
        assert!(d.conflicts.is_empty());
        assert_eq!(d.hardware.devices[0].settings["slave_address"], 66);
        let d = parse(&s.replace("0x42", "0").replace("132", "0"), None, &["I2C1"]).unwrap();
        assert!(!d.hardware.devices[0].i2c_target());
        for suffix in [
            "OwnAddress1=132",
            "OwnAddress=0x07",
            "OwnAddress=120",
            "OwnAddress=x",
            "OwnAddress=66\nI2C1.OwnAddress1=66",
            "OwnAddress=66\nI2C1.AddressingMode=I2C_ADDRESSINGMODE_10BIT",
            "GeneralCallMode=I2C_GENERALCALL_ENABLE",
            "DualAddressMode=I2C_DUALADDRESS_ENABLE",
            "NoStretchMode=I2C_NOSTRETCH_ENABLE",
            "OwnAddress2=42",
            "SMBusPeripheralMode=HOST",
        ] {
            let s = format!("Mcu.CPN=STM32F407VET6\nI2C1.{suffix}");
            assert!(
                !parse(&s, None, &["I2C1"]).unwrap().conflicts.is_empty(),
                "{suffix}"
            );
            assert!(
                !parse(&s, None, &[]).unwrap().warnings.is_empty(),
                "{suffix}"
            );
        }
    }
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
