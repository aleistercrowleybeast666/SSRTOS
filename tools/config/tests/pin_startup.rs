//! Compare package admission with the real startup adapters, including every
//! exposed port. A successful link alone cannot show that boot accepts a pin.
use ss_config::chip::{Chip, PROFILES};
use ss_stm32::{compact::Compact, f103::F103, f407::F407, g474::G474, h743::H743, Pin, Registers};
use std::collections::{BTreeMap, BTreeSet};

#[derive(Default)]
struct Bus(BTreeMap<u32, u32>);
impl Registers for &mut Bus {
    fn read(&mut self, a: u32) -> u32 {
        self.0.get(&a).copied().unwrap_or(0)
    }
    fn write(&mut self, a: u32, v: u32) {
        self.0.insert(a, v);
    }
    fn read_byte(&mut self, _: u32) -> u8 {
        panic!("unexpected byte read")
    }
    fn write_byte(&mut self, _: u32, _: u8) {
        panic!("unexpected byte write")
    }
    fn fence(&mut self) {}
}
fn configure(chip: &Chip, pin: Pin, io: &mut Bus) -> ss_core::Ss {
    let devices = &[];
    match chip.driver {
        "f103" => F103 { io, devices }.configure_bonded_pin(pin, &chip.gpio[..5]),
        "f407" => F407 { io, devices }.configure_pin(pin),
        "g474" => G474 { io, devices }.configure_pin(pin),
        "h743" => H743 { io, devices }.configure_pin(pin),
        "c031" | "c071" | "g071" => Compact { io, devices }.configure_pin(pin),
        other => panic!("add startup probe for {other}"),
    }
}
fn sample(bank: u8, index: u8, mode: u8, af: u8) -> Pin {
    Pin {
        bank,
        index,
        mode,
        af,
        open_drain: false,
        high: false,
        pull: 0,
        speed: 0,
    }
}

#[test]
fn each_bonded_and_admitted_gpio_reaches_boot() {
    let mut failed = BTreeSet::new();
    let mut count = 0;
    for chip in PROFILES.iter().filter(|p| p.mcu.starts_with("STM32")) {
        for bank in 0..chip.gpio.len() as u8 {
            for index in 0..16 {
                if !chip.allows_pad(bank, index) {
                    continue;
                }
                count += 1;
                for mode in [0, 1] {
                    let mut io = Bus::default();
                    let result = configure(chip, sample(bank, index, mode, 0), &mut io);
                    if result.is_err() || io.0.is_empty() {
                        failed.insert(format!("{} P{}{index}", chip.driver, (b'A' + bank) as char));
                    }
                }
            }
        }
    }
    println!("{count} admitted package pads, input + output");
    assert!(failed.is_empty(), "{failed:?}");
}

#[test]
fn v2_catalog_alternate_functions_reach_the_expected_register_and_gate() {
    let mut failed = BTreeSet::new();
    let mut count = 0;
    for chip in PROFILES.iter() {
        let (gpio, gate) = match chip.driver {
            "h743" => (0x5802_0000, 0x5802_44e0),
            "f407" => (0x4002_0000, 0x4002_3830),
            "g474" => (0x4800_0000, 0x4002_104c),
            "c031" | "c071" | "g071" => (0x5000_0000, 0x4002_1034),
            _ => continue,
        };
        for (device, def) in ss_config::hardware::database(chip.mcu) {
            for (pad, signal) in &def.pins {
                let Some(af) = def.pin_af.get(pad).copied().or(def.af) else {
                    continue;
                };
                let bank = pad.as_bytes()[1] - b'A';
                let index: u8 = pad[2..].parse().unwrap();
                let mut io = Bus::default();
                count += 1;
                let result = configure(chip, sample(bank, index, 2, af), &mut io);
                let base = gpio + 1024 * u32::from(bank);
                let reg = base + 0x20 + 4 * u32::from(index / 8);
                if result.is_err()
                    || io.0.get(&gate) != Some(&(1 << bank))
                    || io.0.get(&reg) != Some(&(u32::from(af) << (4 * (index % 8))))
                    || io.0.get(&base) != Some(&(2 << (index * 2)))
                {
                    failed.insert(format!("{} {device} {pad}/{signal}", chip.mcu));
                }
            }
        }
    }
    println!("{count} GPIO v2 catalog pad/AF pairs including package variants");
    assert!(failed.is_empty(), "{failed:?}");
}
