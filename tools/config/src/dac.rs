//! Native, synchronous, unsigned DAC outputs. Internal-only paths never
//! assign GPIO. An enabled output always has a destination and an owner.
use crate::{Device, Project};

pub fn instance(name: &str) -> bool {
    matches!(name, "DAC" | "DAC1" | "DAC2" | "DAC3" | "DAC4")
}
pub fn setting(key: &str) -> bool {
    matches!(
        key,
        "unbuffered_mask" | "internal_mask" | "initial1" | "initial2" | "reset_on_stop"
    )
}
impl Device {
    fn analog_pads(&self) -> u32 {
        self.pins.iter().fold(0, |m, pad| {
            m | match pad.as_str() {
                "PA4" | "PA6" => 1,
                "PA5" => 2,
                _ => 0,
            }
        })
    }
    fn outputs(&self) -> u32 {
        self.analog_pads() | self.settings.get("internal_mask").copied().unwrap_or(0)
    }
    fn active_dac(&self) -> bool {
        instance(&self.name) && self.settings.get("init") == Some(&1)
    }
}
impl Project {
    pub fn dac_pair(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.active_dac() && d.outputs() == 3)
    }
    pub fn restore_dac(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.active_dac() && d.settings.get("reset_on_stop") == Some(&1))
    }
}
pub fn words(d: &Device, driver: &str, hz: u32) -> Result<[u32; 6], &'static str> {
    let opt = |k: &str| d.settings.get(k).copied().unwrap_or(0);
    let active = d.outputs();
    let pads = d.analog_pads();
    let internal = opt("internal_mask");
    let unbuffered = opt("unbuffered_mask");
    let stop = opt("reset_on_stop");
    let first = opt("initial1");
    let second = opt("initial2");
    if active == 0 || active > 3 || d.name == "DAC2" && active != 1 || stop > 1 || hz == 0 {
        return Err(
            "DAC requires at least one implemented channel, a clock and reset_on_stop=0 or 1",
        );
    }
    if internal != 0 && driver == "f407"
        || unbuffered & !active != 0
        || unbuffered & internal & pads != 0
    {
        return Err(
            "DAC internal routing needs G0/G4/H7. Buffered output is required for internal + pad",
        );
    }
    if first.max(second) > 4095
        || (active & 1 == 0 && d.settings.contains_key("initial1"))
        || (active & 2 == 0 && d.settings.contains_key("initial2"))
    {
        return Err("DAC initial values must be 12-bit codes on selected channels");
    }
    let mode = |bit: u32| match (pads & bit != 0, internal & bit != 0, unbuffered & bit != 0) {
        (false, true, _) => 3u32,
        (true, false, true) => 2,
        (true, true, false) => 1,
        _ => 0,
    };
    let high = if driver == "g474" {
        u32::from(hz > 80_000_000) + u32::from(hz > 160_000_000)
    } else {
        0
    };
    Ok([
        hz,
        active,
        mode(1) | (mode(2) << 16),
        high,
        first | second << 16,
        stop,
    ])
}

#[cfg(test)]
mod tests {
    use super::*;
    fn device(input: &str) -> Device {
        toml::from_str(input).unwrap()
    }
    #[test]
    fn frequency_masks_and_unused_outputs() {
        let d=device("name='DAC1'\npins=['PA4','PA5']\nsettings={internal_mask=1,unbuffered_mask=2,initial2=4095}");
        for (hz, h) in [
            (80_000_000, 0),
            (80_000_001, 1),
            (160_000_000, 1),
            (160_000_001, 2),
        ] {
            assert_eq!(
                words(&d, "g474", hz),
                Ok([hz, 3, 0x20001, h, 0x0fff0000, 0])
            );
        }
        assert!(words(&d, "f407", 16_000_000).is_err());
        assert_eq!(
            words(&d, "g071", 64_000_000),
            Ok([64_000_000, 3, 0x20001, 0, 0x0fff0000, 0])
        );
        let g = device("name='DAC3'\nsettings={internal_mask=3}");
        assert_eq!(words(&g, "g474", 16_000_000).unwrap()[2], 0x30003);
        for settings in [
            "internal_mask=2",
            "internal_mask=1,initial2=1",
            "internal_mask=1,initial1=4096",
            "internal_mask=4",
            "internal_mask=1,reset_on_stop=2",
            "unbuffered_mask=1",
        ] {
            let x = device(&format!("name='DAC2'\nsettings={{{settings}}}"));
            assert!(words(&x, "g474", 16_000_000).is_err());
        }
    }
}

pub(super) fn convert(
    dev: &mut Device,
    key: &str,
    v: &str,
    active: bool,
    conflicts: &mut Vec<String>,
) -> bool {
    let Some((name, field)) = key.split_once('.') else {
        return false;
    };
    if !instance(name) || name != dev.name {
        return false;
    }
    let (field, bit) = if let Some(k) = field.strip_suffix('1') {
        (k, 1)
    } else if let Some(k) = field.strip_suffix('2') {
        (k, 2)
    } else {
        return false;
    };
    let field = field
        .trim_end_matches('_')
        .strip_prefix("DAC_")
        .unwrap_or(field.trim_end_matches('_'));
    let on_pad = dev.pins.iter().any(|p| match p.as_str() {
        "PA4" | "PA6" => bit == 1,
        "PA5" => bit == 2,
        _ => false,
    });
    let flag = match (field, v) {
        ("OutputBuffer", "DAC_OUTPUTBUFFER_DISABLE") => Some("unbuffered_mask"),
        ("OutputBuffer", "DAC_OUTPUTBUFFER_ENABLE") => None,
        ("ConnectOnChipPeripheral", "DAC_CHIPCONNECT_INTERNAL") if !on_pad => Some("internal_mask"),
        ("ConnectOnChipPeripheral", "DAC_CHIPCONNECT_BOTH") if on_pad => Some("internal_mask"),
        ("ConnectOnChipPeripheral", "DAC_CHIPCONNECT_EXTERNAL") if on_pad => None,
        ("Trigger", "DAC_TRIGGER_NONE") | ("SampleAndHold", "DAC_SAMPLEANDHOLD_DISABLE") => None,
        ("Trigger" | "SampleAndHold" | "ConnectOnChipPeripheral" | "OutputBuffer", _) if active => {
            conflicts.push(format!(
                "incompatible synchronous DAC setting or pad {key}={v}"
            ));
            return true;
        }
        _ => return false,
    };
    if let Some(k) = flag {
        *dev.settings.entry(k.into()).or_insert(0) |= bit;
    }
    true
}

#[cfg(test)]
mod imported {
    #[test]
    fn pins_buffer_and_incompatible_triggers() {
        let s="Mcu.CPN=STM32G474RET6\nPA4.Signal=DAC1_OUT1\nDAC1.DAC_ConnectOnChipPeripheral1=DAC_CHIPCONNECT_BOTH\nDAC1.DAC_OutputBuffer2=DAC_OUTPUTBUFFER_DISABLE\nDAC1.DAC_ConnectOnChipPeripheral2=DAC_CHIPCONNECT_INTERNAL\nNVIC.TIM6_DAC_IRQn=true:5:0\n";
        let p = crate::ioc::parse(s, None, &["DAC1"]).unwrap();
        let d = &p.hardware.devices[0];
        assert!(p.conflicts.is_empty());
        assert_eq!(d.irq, None);
        assert_eq!(d.settings["internal_mask"], 3);
        assert_eq!(d.settings["unbuffered_mask"], 2);
        let input = format!("{s}DAC1.DAC_Trigger1=DAC_TRIGGER_T6_TRGO\n");
        let p = crate::ioc::parse(&input, None, &["DAC1"]).unwrap();
        assert!(p.conflicts.iter().any(|v| v.contains("synchronous DAC")));
        let g0 = "Mcu.CPN=STM32G071RBT6\nPA4.Signal=DAC1_OUT1\nPA5.Signal=DAC1_OUT2\nDAC1.DAC_OutputBuffer2=DAC_OUTPUTBUFFER_DISABLE\nNVIC.TIM6_DAC_LPTIM1_IRQn=true:0:0\n";
        let p = crate::ioc::parse(g0, None, &["DAC1"]).unwrap();
        assert!(p.conflicts.is_empty(), "{:?}", p.conflicts);
        let d = &p.hardware.devices[0];
        assert_eq!(d.irq, None);
        assert_eq!(d.settings["unbuffered_mask"], 2);
    }
}
