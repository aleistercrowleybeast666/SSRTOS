//! Port contracts for reset-clock STM32 targets without a native device backend.
//! A generated TOML fingerprint proves consistency only. Every item below is
//! re-resolved against SDK-owned facts before a compare source is exposed.
use super::{Chip, TargetProfile};
mod parts;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Bank {
    F407,
    G474,
    H743,
    F3,
    L1,
    L4,
    H7ab,
    H7rs,
    Wle,
    Wb,
    H503,
    H5,
    L5,
    U5,
    U3,
    Wba,
    Wba50,
    C0,
    G0,
    U0,
    H7primary,
    Wlprimary,
}

impl Bank {
    /// Independent of the firmware implementation in ss_stm32::budget.
    pub fn binding(self, timer: (&str, u16)) -> Option<[u32; 8]> {
        let (tag, gate, reset, freeze) = match self {
            Self::F407 => (1, 0x40023840, 0x40023820, 0xe0042008),
            Self::G474 => (2, 0x40021058, 0x40021038, 0xe0042008),
            Self::H743 => (3, 0x580244e8, 0x58024490, 0x5c00103c),
            Self::F3 => (4, 0x4002101c, 0x40021010, 0xe0042008),
            Self::L1 => (5, 0x40023824, 0x40023818, 0xe0042008),
            Self::L4 => (6, 0x40021058, 0x40021038, 0xe0042008),
            Self::H7ab => (7, 0x58024548, 0x58024490, 0x5c00103c),
            Self::H7rs => (8, 0x58024548, 0x58024490, 0x5c00103c),
            Self::Wle => (9, 0x58000058, 0x58000038, 0xe004203c),
            Self::Wb => (10, 0x58000058, 0x58000038, 0xe004203c),
            Self::H503 => (11, 0x44020c9c, 0x44020c74, 0x44024008),
            Self::H5 => (12, 0x44020c9c, 0x44020c74, 0x44024008),
            Self::L5 => (13, 0x40021058, 0x40021038, 0xe0044008),
            Self::U5 => (14, 0x46020c9c, 0x46020c74, 0xe0044008),
            Self::U3 => (15, 0x40030c9c, 0x40030c74, 0xe0044008),
            Self::Wba => (16, 0x46020c9c, 0x46020c74, 0xe0044008),
            Self::Wba50 => (17, 0x46020c9c, 0x46020c74, 0xe0044008),
            Self::C0 => (18, 0x4002103c, 0x4002102c, 0x40015808),
            Self::G0 => (19, 0x4002103c, 0x4002102c, 0x40015808),
            Self::U0 => (20, 0x40021058, 0x40021038, 0x40015808),
            Self::H7primary => (21, 0x580244e8, 0x58024490, 0x5c00103c),
            Self::Wlprimary => (22, 0x58000058, 0x58000038, 0xe004203c),
        };
        let (base, mask) = match (self, timer) {
            (Self::F407 | Self::G474 | Self::H743 | Self::H7ab | Self::H7primary, ("TIM5", 50))
            | (Self::H7rs, ("TIM5", 54))
            | (Self::L1, ("TIM5", 46)) => (0x40000c00, 8),
            (Self::G474 | Self::F3 | Self::L4 | Self::Wb, ("TIM2", 28))
            | (Self::H503 | Self::H5 | Self::L5 | Self::U5 | Self::U3, ("TIM2", 45))
            | (Self::Wba | Self::Wba50, ("TIM2", 41))
            | (Self::C0 | Self::G0 | Self::U0, ("TIM2", 15))
            | (Self::Wle | Self::Wlprimary, ("TIM2", 27)) => (0x40000000, 1),
            _ => return None,
        };
        let irq = u32::from(timer.1);
        Some([tag, base, mask, gate, reset, freeze, irq, 1 << (irq % 32)])
    }
}

struct Header {
    family: &'static str,
    series: &'static str,
    define: &'static str,
    cpu: &'static str,
    fpu: Option<&'static str>,
    hz: u32,
    flash: u32,
    ram: u32,
    vectors: u16,
    multicore: bool,
    compare: Option<Compare>,
}

struct Compare {
    clock: Bank,
    timer: u8,
    irq: u16,
    cmsis_vectors: u16,
    hash: &'static str,
}

// CubeMX reference, package, CMSIS index, Flash KiB, contiguous RAM KiB, XML identity.
struct Order(&'static str, &'static str, usize, u32, u32, &'static str);

fn entry(name: &str) -> Option<&'static Order> {
    if !(13..=14).contains(&name.len()) || !name.bytes().all(|b| b.is_ascii_alphanumeric()) {
        return None;
    }
    // Keep the suffix (e.g. Q for an SMPS part). Only the exact position
    // of CubeMX's temperature-grade wildcard is interchangeable.
    let mut key = [0u8; 14];
    key[..name.len()].copy_from_slice(name.as_bytes());
    key.make_ascii_uppercase();
    let grade = if key.starts_with(b"STM32WBA") { 13 } else { 12 };
    if !key[grade].is_ascii_digit() && key[grade] != b'X' {
        return None;
    }
    key[grade] = b'x';
    let pos = parts::ORDERS
        .binary_search_by(|o| o.0.as_bytes().cmp(&key[..name.len()]))
        .ok()?;
    parts::ORDERS.get(pos)
}

fn lookup(name: &str) -> Option<&'static Order> {
    entry(name).filter(|r| r.header().compare.is_some())
}

impl Order {
    fn header(&self) -> &'static Header {
        &parts::HEADERS[self.2]
    }

    fn descriptor(&self, mcu: &str, cmsis: bool) -> TargetProfile {
        let h = self.header();
        let cmsis_header = h.compare.as_ref().filter(|_| cmsis);
        let mut t = TargetProfile {
            source: if cmsis_header.is_some() {
                "cubemx+cmsis"
            } else {
                "cubemx"
            }
            .into(),
            family: h.family.into(),
            series: h.series.into(),
            cmsis_define: h.define.into(),
            cpu: h.cpu.into(),
            fpu: h.fpu.map(str::to_owned),
            flash_base: h.flash,
            flash_max_bytes: self.3 * 1024,
            ram_base: h.ram,
            ram_max_bytes: self.4 * 1024,
            irq_count: cmsis_header.map_or(h.vectors, |c| c.cmsis_vectors),
            reset_clock_hz: h.hz,
            tcm_axi_shared: None,
            db_version: Some(parts::VERSION.into()),
            db_sha256: Some(self.5.into()),
            header_sha256: cmsis_header.map(|c| c.hash.to_owned()),
            profile_sha256: None,
        };
        t.profile_sha256 = Some(t.identity(mcu, self.1));
        t
    }
}

/// Available without CubeMX, Python or a vendor pack. No synthetic order
/// suffix is ever written to a board configuration.
pub fn reference(mcu: &str) -> Option<(&'static str, TargetProfile)> {
    let row = entry(mcu)?;
    Some((row.1, row.descriptor(mcu, false)))
}

/// Reset-clock baseline inventory. Some devices are below the minimum.
pub fn catalog() -> impl Iterator<Item = (&'static str, &'static str, &'static str, u32, u32, bool)>
{
    parts::ORDERS.iter().map(|r| {
        let h = r.header();
        (r.0, h.cpu, h.family, r.3, r.4, h.multicore)
    })
}

pub fn version() -> &'static str {
    parts::VERSION
}

pub fn canonical_name(mcu: &str) -> Option<&'static str> {
    entry(mcu).map(|r| r.0)
}

pub fn reviewed_reference(mcu: &str) -> bool {
    lookup(mcu).is_some()
}

pub fn multicore(mcu: &str) -> bool {
    entry(mcu).is_some_and(|r| r.header().multicore)
}

pub fn references() -> impl Iterator<Item = &'static str> {
    parts::ORDERS
        .iter()
        .filter(|r| r.header().compare.is_some())
        .map(|r| r.0)
}

pub(super) fn approved(t: &TargetProfile, mcu: &str, package: &str) -> bool {
    let Some(row) = lookup(mcu) else { return false };
    if row.1 != package || t.profile_sha256.is_none() {
        return false;
    }
    let mut expected = row.descriptor(mcu, t.source == "cubemx+cmsis");
    // ram_window independently checks the board-specific H72/73 option.
    expected.tcm_axi_shared = t.tcm_axi_shared;
    *t == expected
}

pub(super) fn timer(c: &Chip<'_>) -> Option<(&'static str, u16)> {
    let h = lookup(c.mcu)?.header().compare.as_ref()?;
    let name = match h.timer {
        2 => "TIM2",
        5 => "TIM5",
        _ => return None,
    };
    let selected = (name, h.irq);
    (c.protected && c.supports_mpu() && c.irq_count > h.irq && h.clock.binding(selected).is_some())
        .then_some(selected)
}

impl Chip<'_> {
    pub fn compare_bank(&self) -> Option<Bank> {
        let source = self.budget_timer()?;
        let bank = match self.driver {
            "f407" => Bank::F407,
            "g474" => Bank::G474,
            "g071" => Bank::G0,
            "c071" => Bank::C0,
            "h743" => Bank::H743,
            "v6m" | "v7m" | "v7em" | "v8m" => lookup(self.mcu)?.header().compare.as_ref()?.clock,
            _ => return None,
        };
        bank.binding(source).map(|_| bank)
    }

    pub fn secondary_condition(&self) -> Option<&'static str> {
        match self.compare_bank()? {
            Bank::H7primary => Some("cm7_only_bcm4_off"),
            Bank::Wlprimary => Some("cm4_only_ese_off"),
            Bank::Wb => Some("cm4_only_cpu2_held"),
            _ => None,
        }
    }

    pub fn reset_source(&self) -> &'static str {
        match self.mcu.get(..7) {
            Some(
                "STM32L0" | "STM32L1" | "STM32L4" | "STM32L5" | "STM32U0" | "STM32U3" | "STM32U5",
            ) => "MSI",
            Some("STM32WB")
                if !self.mcu.starts_with("STM32WB0") && !self.mcu.starts_with("STM32WBA") =>
            {
                "MSI"
            }
            Some("STM32WL") if !self.mcu.starts_with("STM32WL3") => "MSI",
            _ => "HSI",
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_port_contracts_survive_reopening_with_or_without_cmsis() {
        assert!(parts::ORDERS.windows(2).all(|w| w[0].0 < w[1].0));
        assert_eq!(parts::ORDERS.len(), 2227);
        assert_eq!(references().count(), 1520);
        for record in parts::ORDERS {
            assert_eq!(entry(record.0).unwrap().0, record.0);
            assert_eq!(canonical_name(&record.0.replace('x', "6")), Some(record.0));
            let (package, t) = reference(record.0).unwrap();
            if record.4 < 4 {
                assert!(t.resolve(record.0, package).is_err());
                continue;
            }
            let c = t.resolve(record.0, package).unwrap();
            assert_eq!(
                c.protected,
                record.header().compare.is_some(),
                "{}",
                record.0
            );
            assert_eq!(c.budget_timer().is_some(), c.protected);
        }
        for row in parts::ORDERS
            .iter()
            .filter(|r| r.header().compare.is_some())
        {
            assert!(super::super::profile(&row.0.replace('x', "6")).is_none());
            for cmsis in [false, true] {
                let mcu = row.0.replace('x', "6");
                let t = row.descriptor(&mcu, cmsis);
                let c = t.resolve(&mcu, row.1).unwrap();
                assert!(
                    c.cubemx_standard() && c.protected && c.supports_mpu(),
                    "{mcu}"
                );
                let timer = c.budget_timer().unwrap();
                let binding = c.compare_bank().unwrap().binding(timer).unwrap();
                assert_eq!(binding[6], u32::from(timer.1));
                let minimal = match (mcu.get(..9), c.ram_bytes) {
                    (Some("STM32G411"), 22528) => 22,
                    (Some("STM32C071" | "STM32F373"), 24576) => 24,
                    _ => 28,
                };
                assert_eq!(c.compact_protected_ram(), minimal < 28);
                assert!(c.irq_count > timer.1 && c.ram_bytes >= minimal * 1024 && c.flash_bytes >= 65536);
            }
        }
    }

    #[test]
    fn dual_parts_require_the_correct_secondary_boot_contract() {
        for (part, condition, irq) in [
            ("STM32H747XIH6", "cm7_only_bcm4_off", 50),
            ("STM32WL55JCI6", "cm4_only_ese_off", 27),
            ("STM32WB55RGV6", "cm4_only_cpu2_held", 28),
        ] {
            for cmsis in [true, false] {
                let row = lookup(part).unwrap();
                let t = row.descriptor(part, cmsis);
                let c = t.resolve(part, row.1).unwrap();
                assert_eq!(c.secondary_condition(), Some(condition));
                assert_eq!(c.budget_timer().unwrap().1, irq);
                assert!(c.protected && c.reset_protected() && c.supports_mpu());
                let mut other = t.clone();
                other.irq_count = 16;
                other.profile_sha256 = Some(other.identity(part, row.1));
                if let Ok(draft) = other.resolve(part, row.1) {
                    assert!(!draft.protected && draft.compare_bank().is_none());
                }
            }
        }
    }

    #[test]
    fn recomputed_user_fingerprint_does_not_replace_reviewed_facts() {
        let mcu = "STM32L476RGT6";
        let row = lookup(mcu).unwrap();
        for cmsis in [false, true] {
            for i in 0..12 {
                let mut d = row.descriptor(mcu, cmsis);
                let mut package = row.1;
                match i {
                    0 => d.irq_count = 16,
                    1 => d.ram_max_bytes += 4096,
                    2 => d.reset_clock_hz *= 2,
                    3 => d.flash_base += 1024,
                    4 => d.ram_base += 4096,
                    5 => d.db_sha256 = Some("a".repeat(64)),
                    6 => d.flash_max_bytes += 4096,
                    7 => d.header_sha256 = Some("b".repeat(64)),
                    8 => d.db_version = Some("new".into()),
                    9 => d.series = "stm32l4zz".into(),
                    10 => d.cmsis_define = "STM32L476xA".into(),
                    _ => package = "LQFP100",
                }
                d.profile_sha256 = Some(d.identity(mcu, package));
                if let Ok(chip) = d.resolve(mcu, package) {
                    assert!(
                        !chip.protected && !chip.mpu && chip.budget_timer().is_none(),
                        "{i}"
                    );
                }
            }
        }
        for part in [
            "STM32L476",
            "STM32L476RGT",
            "STM32L476RGTA",
            "STM32L476RGT6Q",
            "STM32F103C8T6",
            "STM32F303C8T6",
            "STM32H747XIH6Q",
            "STM32L476RG🐦",
        ] {
            assert!(lookup(part).is_none(), "{part}");
        }
    }
}
