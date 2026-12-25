//! Normalize only the dedicated full-speed peripheral. Preserve original
//! names in the source snapshot and keep host/dual-role projects unarmed.
use super::{BTreeMap, Device, Fields, Import};

fn controller(name: &str, driver: &str) -> bool {
    matches!(
        (driver, name),
        ("h743" | "f407", "USB_OTG_FS") | ("h743", "USB2_OTG_FS") | ("c071", "USB_DRD_FS")
    )
}
pub(super) fn aliases(data: &mut Fields, driver: &str) {
    if !matches!(driver, "h743" | "f407" | "c071") {
        return;
    }
    for (k, (_, v)) in data {
        if super::numbered(k, "Mcu.IP") && controller(v, driver) {
            *v = "USB".into();
        }
        if k.ends_with(".Signal") {
            if let Some((ip, sig)) = v.rsplit_once('_') {
                if controller(ip, driver) && matches!(sig, "DM" | "DP") {
                    *v = format!("USB_{sig}");
                }
            }
        }
    }
}
pub(super) fn apply(
    data: &Fields,
    out: &mut Import,
    devices: &mut BTreeMap<String, Device>,
    driver: &str,
) {
    if !matches!(driver, "h743" | "f407" | "c071") {
        return;
    }
    let Some(d) = devices.get_mut("USB") else {
        return;
    };
    let active = d.settings.get("init") == Some(&1);
    if driver == "h743" {
        if let Some(internal) = out.clock_review.board.usb_regulator {
            d.settings
                .insert("usb_regulator".into(), u32::from(internal));
        } else if active {
            out.conflicts.push(
                "USB needs --usb-power external or regulator after checking the H743 board".into(),
            );
        }
    }
    for (k, (line, v)) in data {
        let bad = if k.ends_with(".Signal") {
            v.rsplit_once('_')
                .is_some_and(|(ip, _)| controller(ip, driver))
        } else if let Some((_, setting)) = k
            .split_once('.')
            .filter(|(ip, _)| controller(ip, driver) || *ip == "USB")
        {
            out.parameters.insert(k.clone(), v.clone());
            match setting.to_ascii_lowercase().as_str() {
                "mode" | "virtualmode" => !matches!(
                    v.to_ascii_lowercase().as_str(),
                    "device" | "device_only" | "device_fs" | "usb_device"
                ),
                "dma_enable" | "vbus_sensing_enable" | "lpm_enable" | "low_power_enable" => {
                    !matches!(v.as_str(), "DISABLE" | "0" | "false")
                }
                "speed" => !matches!(v.as_str(), "PCD_SPEED_FULL" | "USB_OTG_SPEED_FULL"),
                "phy_itface" => v != "PCD_PHY_EMBEDDED",
                _ => false,
            }
        } else {
            false
        };
        if bad {
            let message=format!("USB FS is device-only with embedded PHY, polling and application VBUS checks. Review {k} at line {line}");
            if active {
                out.conflicts.push(message)
            } else {
                out.warnings.push(message)
            }
        }
    }
    out.warnings.push("USB only maps the FS data pins. Confirm VBUS externally before Attach. No class, VID, PID or host power inferred.".into());
}

pub(super) fn crosscheck(raw: &Fields, out: &mut Import, chip: &crate::chip::Chip) {
    if chip.driver != "c071"
        || !out
            .hardware
            .devices
            .iter()
            .any(|d| d.name == "USB" && d.settings.get("init") == Some(&1))
    {
        return;
    }
    let disabled = ["RCC.HSIUSB48State", "RCC.HSI48State"].iter().any(|k| {
        raw.get(*k).is_some_and(|(_, v)| {
            matches!(v.as_str(), "OFF" | "RCC_HSI48_OFF" | "RCC_HSIUSB48_OFF")
        })
    });
    if out.clock_review.status != "derived"
        || !out.hardware.clock_rates(chip).is_ok_and(|r| {
            r.peripheral_hz.get("USB") == Some(&48_000_000)
                && r.selected
                    .get("USB")
                    .is_some_and(|sel| sel == "HSE" || sel == "HSIUSB48" && !disabled)
        })
    {
        out.conflicts.push("C071 USB clock needs an explicit static plan, HSIUSB48 enabled or 48 MHz HSE, and APB >= 16 MHz".into());
    }
}

#[cfg(test)]
mod tests {
    use crate::ioc::{parse_board, Board};
    #[test]
    fn compact_drd_only_accepts_device_role_and_separate_usb_oscillator() {
        let raw="Mcu.CPN=STM32C071RBT6\nMcu.IP0=USB_DRD_FS\nPA11.Signal=USB_DM\nPA12.Signal=USB_DP\nUSB_DRD_FS.VirtualMode=Device_Only\nNVIC.USB_DRD_FS_IRQn=true:0:0\nRCC.SYSCLKSource=HSI\nRCC.HSISYSCLKDivider=RCC_HSI_DIV1\nRCC.USBClockSelection=RCC_USBCLKSOURCE_HSI48\nRCC.HSI48State=RCC_HSI48_ON";
        let parse = |s: &str| parse_board(s, None, &["USB"], Board::default()).unwrap();
        let p = parse(raw);
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        assert_eq!(p.clock_review.status, "derived");
        let part = crate::chip::profile(&p.hardware.mcu).unwrap();
        let r = p.hardware.clock_rates(part).unwrap();
        assert_eq!(r.selected["USB"], "HSIUSB48");
        assert_eq!(r.peripheral_hz["USB"], 48_000_000);
        assert!(!parse(&raw.replace("Device_Only", "Host_Only"))
            .conflicts
            .is_empty());
        for off in [
            raw.replace("RCC_HSI48_ON", "RCC_HSI48_OFF"),
            raw.replace("RCC_HSI48_ON", "OFF")
                .replace("RCC.USBClockSelection=RCC_USBCLKSOURCE_HSI48\n", ""),
        ] {
            let q = parse(&off);
            assert!(
                q.conflicts.iter().any(|c| c.contains("USB clock")),
                "{:?}",
                q.conflicts
            );
            let preview = parse_board(&off, None, &[], Board::default()).unwrap();
            assert!(preview.conflicts.is_empty(), "{:?}", preview.conflicts);
        }
        for mcu in ["STM32C031C6T6", "STM32G071RBT6"] {
            assert!(!crate::hardware::database(mcu).contains_key("USB"));
        }
    }
    #[test]
    fn fs_alias_power_and_conflicting_roles() {
        let s="Mcu.CPN=STM32H743ZIT6\nMcu.IP0=USB_OTG_FS\nPA11.Signal=USB_OTG_FS_DM\nPA12.Signal=USB_OTG_FS_DP\nUSB_OTG_FS.VirtualMode=Device_Only\nNVIC.OTG_FS_IRQn=true:0:0";
        let input = |text: &str, power| {
            parse_board(
                text,
                None,
                &["USB"],
                Board {
                    usb_regulator: power,
                    ..Board::default()
                },
            )
            .unwrap()
        };
        assert!(input(s, None)
            .conflicts
            .iter()
            .any(|x| x.contains("usb-power")));
        for internal in [true, false] {
            let parsed = input(&s.replace("USB_OTG_FS", "USB2_OTG_FS"), Some(internal));
            assert!(parsed.conflicts.is_empty(), "{:?}", parsed.conflicts);
            let d = &parsed.hardware.devices[0];
            assert_eq!(d.name, "USB");
            assert_eq!(d.settings["usb_regulator"], u32::from(internal));
            assert_eq!(parsed.hardware.pins["PA11"], "USB_DM");
            assert_eq!(parsed.hardware.pins["PA12"], "USB_DP");
        }
        for extra in [
            "USB_OTG_FS.Mode=Host",
            "USB_OTG_FS.dma_enable=ENABLE",
            "PA9.Signal=USB_OTG_FS_VBUS",
            "USB_OTG_FS.speed=PCD_SPEED_HIGH",
        ] {
            assert!(
                !input(&format!("{s}\n{extra}"), Some(false))
                    .conflicts
                    .is_empty(),
                "{extra}"
            );
        }
        assert!(!input(&s.replace("USB_OTG_FS", "USB_OTG_HS"), Some(false))
            .conflicts
            .is_empty());
    }
}
