//! Read-only RTC import. Watchdogs only start after explicit device selection.
//! There is no Cube time/date programming, option-byte or timebase migration.
use super::{chip::Chip, Fields, Import};
pub(super) fn aliases(raw: &mut Fields, chip: &Chip) -> Result<(), String> {
    if chip.driver != "h743" {
        return Ok(());
    }
    for (long, short) in [("IWDG1", "IWDG"), ("WWDG1", "WWDG")] {
        for (key, (_, v)) in raw.iter_mut() {
            if super::numbered(key, "Mcu.IP") && v == long {
                *v = short.to_owned()
            }
        }
        let prefix = format!("{long}.");
        for key in raw
            .keys()
            .filter(|k| k.starts_with(&prefix))
            .cloned()
            .collect::<Vec<_>>()
        {
            let val = raw.remove(&key).unwrap();
            let target = format!("{short}.{}", &key[prefix.len()..]);
            if raw.insert(target.clone(), val).is_some() {
                return Err(format!("SS611 duplicate {target} and {key}"));
            }
        }
    }
    Ok(())
}
pub(super) fn known(k: &str) -> bool {
    matches!(
        k,
        "IWDG.Prescaler"
            | "WWDG.Prescaler"
            | "IWDG.Reload"
            | "WWDG.Counter"
            | "WWDG.Window"
            | "IWDG.Window"
            | "WWDG.EWIMode"
            | "WWDG.EWI"
            | "RTC.AsynchPrediv"
            | "RTC.SynchPrediv"
            | "RTC.HourFormat"
            | "IWDG.IPParameters"
            | "WWDG.IPParameters"
            | "RTC.IPParameters"
    )
}
fn num(s: &str) -> Option<u32> {
    if let Some(v) = s.strip_prefix("0x") {
        u32::from_str_radix(v, 16).ok()
    } else {
        s.parse().ok()
    }
}
pub(super) fn apply(fields: &Fields, out: &mut Import, chip: &Chip) {
    let clocks = out.hardware.clock_rates(chip).ok();
    for d in &mut out.hardware.devices {
        let name = d.name.as_str();
        let get = |k: &str| fields.get(&format!("{name}.{k}")).map(|(_, s)| s.as_str());
        let active = d.settings.get("init") == Some(&1);
        let mut notes = vec![];
        if name == "RTC" {
            if let Some(hz) = clocks
                .as_ref()
                .and_then(|r| r.driver_hz("RTC", chip.driver))
            {
                if fields
                    .get("RCC.RTCFreq_Value")
                    .is_some_and(|(_, s)| num(s) != Some(hz))
                {
                    notes.push("selected oscillator disagrees with RTCFreq_Value")
                }
                if chip.driver == "f103" {
                    if get("AsynchPrediv")
                        .is_some_and(|s| s != "RTC_AUTO_1_SECOND" && num(s) != Some(hz - 1))
                    {
                        notes.push("F103 requires one-second counter increments")
                    }
                } else if get("HourFormat").is_some_and(|s| s != "RTC_HOURFORMAT_24")
                    || get("AsynchPrediv").is_some_and(|s| num(s) != Some(127))
                    || get("SynchPrediv").is_some_and(|s| num(s) != Some(hz / 128 - 1))
                {
                    notes.push("expected 24-hour format and matching 128-way asynchronous divider")
                }
            } else if active {
                notes.push("select an explicit LSE or LSI RTC kernel clock")
            }
            if active {
                out.warnings.push("RTC will read existing state. Date, time and backup domain are not overwritten".into())
            }
        } else if crate::watchdog::device(name) {
            let ww = name == "WWDG";
            let adv = crate::watchdog::advanced(chip.driver);
            let mut params = [
                if ww {
                    if adv {
                        64
                    } else {
                        8
                    }
                } else {
                    32
                },
                if ww { 127 } else { 999 },
                if ww { 104 } else { 0 },
            ];
            for (idx, (key, setting)) in [
                ("Prescaler", "prescaler"),
                (if ww { "Counter" } else { "Reload" }, "reload"),
                ("Window", "window"),
            ]
            .iter()
            .enumerate()
            {
                if let Some(v) = get(key) {
                    if !ww && *key == "Window" {
                        if !matches!(v, "IWDG_WINDOW_DISABLE" | "4095" | "0xFFF" | "0xfff") {
                            notes.push("windowed IWDG is not implemented")
                        }
                        continue;
                    }
                    let raw = if idx == 0 {
                        v.strip_prefix(&format!("{name}_PRESCALER_")).unwrap_or(v)
                    } else {
                        v
                    };
                    if let Some(n) = num(raw) {
                        params[idx] = n;
                        if active {
                            d.settings.insert((*setting).to_owned(), n);
                        }
                    } else {
                        notes.push("expected a literal reload, counter, window and prescaler")
                    }
                } else if active && (idx != 2 || ww) {
                    out.warnings.push(format!(
                        "{name}.{key} omitted, check SSRTOS default {}",
                        params[idx]
                    ));
                }
            }
            if get("EWIMode")
                .or_else(|| get("EWI"))
                .is_some_and(|s| !matches!(s, "WWDG_EWI_DISABLE" | "DISABLE" | "0"))
            {
                notes.push("early wakeup interrupt needs a separate adapter")
            }
            if ss_stm32::watchdog::pack(ww, adv, false, params[0], params[1], params[2]).is_err() {
                notes.push("invalid counter, window or prescaler for this device")
            }
            if active {
                out.warnings.push(format!("{name} starts at boot with a periodic OS heartbeat. Check clock tolerance and refresh margin before flashing."))
            }
        }
        let sink = if active {
            &mut out.conflicts
        } else {
            &mut out.warnings
        };
        sink.extend(notes.into_iter().map(|s| format!("{name} {s}")));
    }
}
#[cfg(test)]
mod tests {
    use super::super::parse;
    const TEXT:&str="Mcu.CPN=STM32H743ZIT6\nMcu.IP0=RTC\nMcu.IP1=IWDG1\nMcu.IP2=WWDG1\nRCC.SYSCLKSource=HSI\nRCC.APB1CLKDivider=2\nRCC.APB2CLKDivider=2\nRCC.RTCClockSelection=RCC_RTCCLKSOURCE_LSI\nRTC.AsynchPrediv=127\nRTC.SynchPrediv=249\nIWDG1.Prescaler=IWDG_PRESCALER_64\nIWDG1.Reload=3000\nIWDG1.Window=IWDG_WINDOW_DISABLE\nWWDG1.Prescaler=WWDG_PRESCALER_64\nWWDG1.Window=101\nWWDG1.Counter=0x7f";
    #[test]
    fn compact_supervision_is_opt_in_and_preserves_a_calendar() {
        for name in ["STM32C031C6T6", "STM32C071RBT6", "STM32G071KBT6"] {
            let raw = TEXT
                .replace("STM32H743ZIT6", name)
                .replace("WDG1", "WDG")
                .replace("WWDG_PRESCALER_64", "WWDG_PRESCALER_128");
            let p = parse(&raw, None, &[]).unwrap();
            assert_eq!(p.hardware.devices.len(), 3);
            assert!(p.hardware.devices.iter().all(|d| d.settings["init"] == 0));
            let p = parse(&raw, None, &["IWDG", "RTC", "WWDG"]).unwrap();
            assert!(p.conflicts.is_empty(), "{name} {:?}", p.conflicts);
            let dev = |key| p.hardware.devices.iter().find(|d| d.name == key).unwrap();
            assert_eq!(dev("WWDG").settings["prescaler"], 128);
            assert!(!dev("RTC").settings.contains_key("allow_set"));
            let bad = raw.replace("WWDG_PRESCALER_128", "WWDG_PRESCALER_256");
            assert!(!parse(&bad, None, &["WWDG"]).unwrap().conflicts.is_empty());
        }
    }
    #[test]
    fn supervision_aliases_do_not_start_peripherals() {
        let p = parse(TEXT, None, &[]).unwrap();
        assert!(p
            .hardware
            .devices
            .iter()
            .all(|d| d.settings.len() == 1 && d.settings["init"] == 0));
        let p = parse(TEXT, None, &["IWDG", "RTC", "WWDG"]).unwrap();
        assert!(p.conflicts.is_empty(), "{p:?}");
        let dev = |name| p.hardware.devices.iter().find(|d| d.name == name).unwrap();
        assert_eq!(dev("IWDG").settings["prescaler"], 64);
        assert_eq!(dev("IWDG").settings["reload"], 3000);
        assert_eq!(dev("RTC").settings.len(), 1);
        assert_eq!(dev("WWDG").settings["reload"], 127);
        assert_eq!(dev("WWDG").settings["window"], 101);
    }
    #[test]
    fn no_implicit_unsupported_watchdog_or_rtc() {
        for raw in [
            TEXT.replace("249", "255"),
            TEXT.replace("0x7f", "65"),
            TEXT.replace("IWDG_WINDOW_DISABLE", "5"),
            format!("{TEXT}\nWWDG1.EWIMode=WWDG_EWI_ENABLE"),
            TEXT.replace("3000", "4096"),
        ] {
            assert!(
                !parse(&raw, None, &["IWDG", "RTC", "WWDG"])
                    .unwrap()
                    .conflicts
                    .is_empty(),
                "{raw}"
            )
        }
        assert!(parse(&format!("{TEXT}\nIWDG.Reload=3000"), None, &[]).is_err())
    }
}
