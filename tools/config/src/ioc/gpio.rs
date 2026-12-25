use super::{Device, Fields, Import};

pub fn is_exti(signal: &str) -> bool {
    signal
        .strip_prefix("GPXTI")
        .or_else(|| signal.strip_prefix("GPIO_EXTI"))
        .is_some_and(|s| s.parse::<u8>().is_ok_and(|v| v < 16))
}
pub fn property(k: &str) -> bool {
    k.split_once('.').is_some_and(|(_, attr)| {
        matches!(
            attr,
            "GPIO_PuPd"
                | "GPIO_Pu"
                | "GPIO_Speed"
                | "GPIO_ModeDefaultEXTI"
                | "GPIO_ModeDefaultOutputPP"
                | "PinState"
                | "GPIO_Mode"
        )
    })
}

pub fn apply(
    data: &Fields,
    pin: &str,
    pad: &str,
    v: &str,
    d: &mut Device,
    out: &mut Import,
    enable: bool,
) {
    let Some((_, n)) = crate::hardware::pin_id(pad) else {
        return;
    };
    let bit = 1u32 << n;
    let mut edge = false;
    let mut set = |key: &str| *d.settings.entry(key.into()).or_default() |= bit;
    if is_exti(v)
        && v.trim_start_matches("GPIO_EXTI")
            .trim_start_matches("GPXTI")
            .parse::<u8>()
            != Ok(n)
    {
        out.conflicts.push(format!("EXTI number mismatch on {pad}"));
    }
    for k in [
        "GPIO_PuPd",
        "GPIO_Pu",
        "GPIO_Speed",
        "GPIO_ModeDefaultEXTI",
        "GPIO_ModeDefaultOutputPP",
        "PinState",
        "GPIO_Mode",
    ] {
        let key = format!("{pin}.{k}");
        let Some((line, s)) = data.get(&key) else {
            continue;
        };
        out.parameters.insert(key.clone(), s.clone());
        if matches!(k, "GPIO_PuPd" | "GPIO_Pu")
            && matches!(s.as_str(), "GPIO_PULLUP" | "GPIO_PULLDOWN")
            && v == "GPIO_Output"
            && crate::chip::profile(&out.hardware.mcu).is_some_and(|c| c.driver == "f103")
        {
            // ST's F1 GPIO init consumes Pull in input/EXTI modes only.
            // Preserve the property in the report, not as an output pull bit.
            let reason = format!("{pad}: F1 output mode cannot provide {s}. Cube HAL also ignores this field. Check external bias for open-drain use");
            out.warnings.push(reason.clone());
            out.unknown.push(super::Note {
                line: *line,
                key,
                value: s.clone(),
                reason,
            });
            continue;
        }
        match (k, s.as_str()) {
            ("GPIO_PuPd" | "GPIO_Pu", "GPIO_PULLUP") => set("pull_up"),
            ("GPIO_PuPd" | "GPIO_Pu", "GPIO_PULLDOWN") => set("pull_down"),
            ("GPIO_PuPd" | "GPIO_Pu", "GPIO_NOPULL") => {}
            ("GPIO_Speed", "GPIO_SPEED_FREQ_LOW") => set("speed_low"),
            ("GPIO_Speed", "GPIO_SPEED_FREQ_MEDIUM") => set("speed_medium"),
            ("GPIO_Speed", "GPIO_SPEED_FREQ_HIGH") => set("speed_high"),
            ("GPIO_Speed", "GPIO_SPEED_FREQ_VERY_HIGH") => set("speed_very_high"),
            ("GPIO_Mode" | "GPIO_ModeDefaultOutputPP", "GPIO_MODE_OUTPUT_OD") => set("open_drain"),
            (
                "GPIO_Mode" | "GPIO_ModeDefaultOutputPP",
                "GPIO_MODE_OUTPUT_PP" | "GPIO_MODE_INPUT",
            ) => {}
            ("PinState", "GPIO_PIN_SET") => set("initial_high"),
            ("PinState", "GPIO_PIN_RESET") => {}
            (
                "GPIO_Mode" | "GPIO_ModeDefaultEXTI",
                "GPIO_MODE_IT_RISING" | "GPIO_MODE_IT_FALLING" | "GPIO_MODE_IT_RISING_FALLING",
            ) if is_exti(v) => {
                edge = true;
                if s.contains("RISING") {
                    set("rising")
                }
                if s.contains("FALLING") {
                    set("falling")
                }
            }
            _ => out.unknown.push(super::Note {
                line: *line,
                key,
                value: s.clone(),
                reason: "unsupported GPIO option, verify before enabling".into(),
            }),
        }
    }
    if is_exti(v) && !edge {
        let msg = format!("review {pad} EXTI edge mode before enabling");
        if enable {
            out.conflicts.push(msg)
        } else {
            out.warnings.push(msg)
        }
    }
}
#[cfg(test)]
mod tests {
    #[test]
    fn capture_gpio_styles_and_edge_defaults_without_implied_init() {
        let raw="Mcu.CPN=STM32F407VET6\nPB5.Signal=GPXTI5\nPB5.GPIO_PuPd=GPIO_PULLUP\nPB5.GPIO_ModeDefaultEXTI=GPIO_MODE_IT_RISING_FALLING\nPB6.Signal=GPIO_Output\nPB6.GPIO_Speed=GPIO_SPEED_FREQ_MEDIUM\nPB6.GPIO_ModeDefaultOutputPP=GPIO_MODE_OUTPUT_OD\nPB6.PinState=GPIO_PIN_SET";
        let result = super::super::parse(raw, None, &[]).unwrap();
        assert!(result.conflicts.is_empty());
        let d = &result.hardware.devices[0];
        for k in ["rising", "falling", "pull_up"] {
            assert_eq!(d.settings[k], 32);
        }
        for k in ["open_drain", "initial_high", "speed_medium"] {
            assert_eq!(d.settings[k], 64);
        }
        assert_eq!(d.settings["init"], 0);
        let bad = super::super::parse(&raw.replace("GPXTI5", "GPXTI15"), None, &["GPIOB"]).unwrap();
        assert!(!bad.conflicts.is_empty())
    }
}
