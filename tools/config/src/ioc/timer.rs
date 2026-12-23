//! Cube timer assignments vary by version. Parse only explicit, compatible
//! selections. Preserve raw settings for other presets or slave triggers.
use super::{Fields, Import};
use crate::chip::Chip;

pub fn signal(n: &str) -> Option<&str> {
    let s = n.strip_prefix("S_").unwrap_or(n);
    let s = s.strip_suffix("_ETR").unwrap_or(s);
    let (dev, ch) = s.split_once("_CH")?;
    (crate::routing::timer(dev) && matches!(ch, "1" | "2" | "3" | "4" | "1N" | "2N" | "3N"))
        .then_some(s)
}

fn number(data: &Fields, key: &str) -> Option<u32> {
    let s = data.get(key)?.1.trim();
    if let Some(s) = s.strip_prefix("0x") {
        u32::from_str_radix(s, 16).ok()
    } else {
        s.parse().ok()
    }
}
pub fn apply(data: &Fields, p: &mut Import, chip: &Chip) {
    let rates = p.hardware.clock_rates(chip).ok();
    for d in p
        .hardware
        .devices
        .iter_mut()
        .filter(|d| crate::routing::timer(&d.name))
    {
        let key = |s: &str| format!("{}.{s}", d.name);
        let active = d.settings.get("init") == Some(&1);
        let mut notes = vec![];
        let enc = data.get(&key("EncoderMode")).map(|(_, v)| v.as_str());
        let encoder = matches!(
            enc,
            Some("TIM_ENCODERMODE_TI12" | "TIM_ENCODERMODE_TI1" | "TIM_ENCODERMODE_TI2")
        );
        if encoder {
            d.settings.insert("encoder".into(), 1);
            if enc != Some("TIM_ENCODERMODE_TI12") {
                d.settings.insert(
                    "encoder_input".into(),
                    if enc == Some("TIM_ENCODERMODE_TI1") {
                        1
                    } else {
                        2
                    },
                );
            }
        } else if enc.is_some() {
            notes.push("unknown encoder input selection");
        }
        let choice = |field: &str| data.get(&key(field)).map(|(_, v)| v.as_str());
        let mode = match choice("CounterMode") {
            Some("TIM_COUNTERMODE_DOWN") => 1,
            Some("TIM_COUNTERMODE_CENTERALIGNED1") => 2,
            Some("TIM_COUNTERMODE_CENTERALIGNED2") => 3,
            Some("TIM_COUNTERMODE_CENTERALIGNED3") => 4,
            None | Some("TIM_COUNTERMODE_UP") => 0,
            _ => {
                notes.push("unknown counter mode");
                0
            }
        };
        if mode != 0 && !encoder {
            d.settings.insert("counter_mode".into(), mode);
        }
        match choice("ClockDivision") {
            Some("TIM_CLOCKDIVISION_DIV2") => {
                d.settings.insert("clock_divider".into(), 2);
            }
            Some("TIM_CLOCKDIVISION_DIV4") => {
                d.settings.insert("clock_divider".into(), 4);
            }
            None | Some("TIM_CLOCKDIVISION_DIV1") => (),
            _ => notes.push("unknown sampling clock division"),
        }
        if data.contains_key(&key("RepetitionCounter")) {
            match number(data, &key("RepetitionCounter")) {
                Some(0) => (),
                Some(repeat @ 1..=255) => {
                    d.settings.insert("repetition".into(), repeat);
                }
                _ => notes.push("unresolved or unsupported repetition counter"),
            }
        }
        let mut filters = std::collections::BTreeSet::new();
        for pad in &d.pins {
            let Some(pin) = p.hardware.pins.get(pad) else {
                continue;
            };
            let Some((_, suffix)) = pin.split_once("_CH") else {
                continue;
            };
            let complementary = suffix.ends_with('N');
            let Ok(ch) = suffix.trim_end_matches('N').parse::<u8>() else {
                continue;
            };
            if !(1..=4).contains(&ch) {
                continue;
            }
            let bit = 1 << (ch - 1);
            let polarity = if complementary {
                "OCNPolarity"
            } else {
                "OCPolarity"
            };
            if let Some(r) = choice(&format!("{polarity}_{ch}"))
                .or_else(|| (ch == 1).then(|| choice(polarity)).flatten())
            {
                match r {
                    "TIM_OCPOLARITY_LOW" | "TIM_OCNPOLARITY_LOW" => {
                        *d.settings
                            .entry(if complementary {
                                "n_active_low".into()
                            } else {
                                "active_low".into()
                            })
                            .or_default() |= bit;
                    }
                    "TIM_OCPOLARITY_HIGH" | "TIM_OCNPOLARITY_HIGH" => (),
                    _ => notes.push("unsupported output polarity"),
                }
            }
            if complementary {
                *d.settings.entry("complementary".into()).or_default() |= bit;
                continue;
            }
            if choice(&format!("IC{ch}Polarity")) == Some("TIM_ICPOLARITY_FALLING") {
                *d.settings.entry("falling".into()).or_default() |= bit;
            }
            if data.contains_key(&key(&format!("IC{ch}Filter"))) {
                match number(data, &key(&format!("IC{ch}Filter"))) {
                    Some(f @ 0..=15) => {
                        filters.insert(f);
                    }
                    _ => notes.push("unresolved input filter"),
                }
            }
            if encoder {
                continue;
            }
            let indexed = format!("TIM_CHANNEL_{ch}");
            let mut roles = std::collections::BTreeSet::new();
            for (k, (_, v)) in data {
                let text = if k.starts_with(&format!("SH.S_{pin}."))
                    || k.starts_with(&format!("SH.S_{pin}_ETR."))
                {
                    v.as_str()
                } else if k.starts_with(&key("Channel")) && v == &indexed {
                    k.as_str()
                } else {
                    continue;
                };
                let role = text.to_ascii_lowercase().replace([' ', '_'], "");
                if role.contains("pwmgeneration") || role.contains("pwmchannel") {
                    roles.insert("pwm");
                } else if role.contains("inputcapture") || role.contains("inputchannel") {
                    roles.insert("capture");
                } else if role.contains("outputcompare")
                    && data
                        .get(&key(&format!("OCMode_{ch}")))
                        .is_some_and(|(_, v)| v == "TIM_OCMODE_TOGGLE")
                {
                    roles.insert("compare");
                }
            }
            if roles.len() == 1 {
                let mode = *roles.first().unwrap();
                *d.settings.entry(mode.into()).or_default() |= bit;
            } else if d.route_timer(chip.driver) || !roles.is_empty() {
                notes.push("review channel role, including capture or PWM, before enabling");
            } else {
                p.warnings.push(format!(
                    "{} CH{ch} uses legacy CH1 default without a mode declaration",
                    d.name
                ));
            }
        }
        if filters.len() > 1 {
            notes.push("input filter must be the same on selected inputs")
        } else if let Some(&f) = filters.first().filter(|&&f| f != 0) {
            d.settings.insert("input_filter".into(), f);
        }
        let one = data.get(&key("OnePulseMode")).map(|(_, v)| v.as_str());
        if one == Some("TIM_OPMODE_SINGLE") {
            d.settings.insert("one_pulse".into(), 1);
        }
        if one.is_some() && !matches!(one, Some("TIM_OPMODE_SINGLE" | "TIM_OPMODE_REPETITIVE")) {
            notes.push("unrecognized one-pulse mode")
        }
        if let Some((_, trgo)) = data.get(&key("MasterOutputTrigger")) {
            if trgo == "TIM_TRGO_UPDATE" && d.name == "TIM3" && one == Some("TIM_OPMODE_SINGLE") {
                d.settings.insert("trgo".into(), 1);
            } else if trgo != "TIM_TRGO_RESET" {
                notes.push("TRGO requires explicit TIM3 one-shot update")
            }
        }
        let period = number(data, &key("Period")).and_then(|v| v.checked_add(1));
        if data.contains_key(&key("Period")) && period.is_none() {
            notes.push("unresolved auto-reload expression");
        }
        if let Some(count) = period {
            if encoder {
                d.settings.insert("period_counts".into(), count);
            } else {
                let prescaler = number(data, &key("Prescaler"))
                    .or_else(|| (!data.contains_key(&key("Prescaler"))).then_some(0));
                let hz = rates
                    .as_ref()
                    .and_then(|r| r.driver_hz(&d.name, chip.driver));
                match (prescaler, hz) {
                    (Some(psc), Some(hz))
                        if psc <= 65535 && hz > 0 && p.clock_review.status == "derived" =>
                    {
                        if mode == 0
                            && u64::from(psc + 1) * 1_000_000 == u64::from(hz)
                            && count <= 65535
                        {
                            d.settings.insert("period_us".into(), count);
                        } else {
                            d.settings.insert("period_counts".into(), count);
                            d.settings.insert("prescaler".into(), psc);
                        }
                    }
                    _ => notes.push("check timer clock and prescaler before applying the period"),
                }
            }
        }
        if data.contains_key(&key("DeadTime")) && d.settings.get("complementary").is_some() {
            if let Some(n) = number(data, &key("DeadTime")).filter(|n| (1..=255).contains(n)) {
                d.settings
                    .insert("deadtime_ticks".into(), crate::routing::dead_ticks(n as u8));
            } else {
                notes.push("review dead-time clock and encoded DTG value");
            }
        }
        if encoder && data.get(&key("Prescaler")).is_some_and(|(_, v)| v != "0") {
            notes.push("encoder prescaler must be zero");
        }
        for note in notes {
            let target = if active {
                &mut p.conflicts
            } else {
                &mut p.warnings
            };
            target.push(format!("{} {note}", d.name));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::super::parse;
    #[test]
    fn encoder_arr_max_and_timer_signal_aliases() {
        let raw="Mcu.CPN=STM32G474RET6\nPA6.Signal=S_TIM3_CH1\nPA7.Signal=S_TIM3_CH2\nSH.S_TIM3_CH1.0=TIM3_CH1,Encoder_Interface\nSH.S_TIM3_CH2.0=TIM3_CH2,Encoder_Interface\nTIM3.EncoderMode=TIM_ENCODERMODE_TI12\nTIM3.Period=65535";
        let p = parse(raw, None, &["TIM3"]).unwrap();
        assert!(p.conflicts.is_empty());
        let d = &p.hardware.devices[0];
        assert_eq!(d.settings["encoder"], 1);
        assert_eq!(d.settings["period_counts"], 65536);
        assert_eq!(p.hardware.pins["PA7"], "TIM3_CH2");
        let single = parse(&raw.replace("TI12", "TI1"), None, &["TIM3"]).unwrap();
        assert!(single.conflicts.is_empty());
        assert_eq!(single.hardware.devices[0].settings["encoder_input"], 1);
        assert!(!parse(&raw.replace("TI12", "UNKNOWN"), None, &["TIM3"])
            .unwrap()
            .conflicts
            .is_empty());
    }
    #[test]
    fn explicit_channel_role_needs_a_clock_for_period_conversion() {
        let raw="Mcu.CPN=STM32F407VET6\nPB6.Signal=S_TIM4_CH1\nSH.S_TIM4_CH1.0=TIM4_CH1,PWM Generation1 CH1\nTIM4.Period=999\nTIM4.Prescaler=15";
        assert!(!parse(raw, None, &["TIM4"]).unwrap().conflicts.is_empty());
        let p = parse(
            &format!("{raw}\nRCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI"),
            None,
            &["TIM4"],
        )
        .unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        let t = &p.hardware.devices[0];
        assert_eq!(t.settings["pwm"], 1);
        assert_eq!(t.settings["period_us"], 1000);
    }
}

#[cfg(test)]
mod timing {
    #[test]
    fn raw_divisors_and_encoded_deadtime() {
        let ioc="Mcu.CPN=STM32F407VET6\nRCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI\nPA8.Signal=S_TIM1_CH1\nSH.S_TIM1_CH1.0=TIM1_CH1,PWM Generation1 CH1\nPB13.Signal=TIM1_CH1N\nTIM1.DeadTime=255\nTIM1.ClockDivision=TIM_CLOCKDIVISION_DIV2\nTIM1.CounterMode=TIM_COUNTERMODE_CENTERALIGNED2\nTIM1.OCNPolarity_1=TIM_OCNPOLARITY_LOW\nTIM1.Period=142\nTIM1.Prescaler=1";
        let p = crate::ioc::parse(ioc, None, &["TIM1"]).unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        let opt = &p.hardware.devices[0].settings;
        assert_eq!((opt["prescaler"], opt["period_counts"]), (1, 143));
        assert_eq!((opt["counter_mode"], opt["clock_divider"]), (3, 2));
        assert_eq!((opt["deadtime_ticks"], opt["n_active_low"]), (1008, 1));
    }
}
