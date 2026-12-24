//! Single address view for the STM32H742/743/750/753 SRAM banks. Alternate aliases
//! are intentionally excluded. Reachability does not imply clocks or grants.
use ss_core::{Region, Ss, SsResult};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Master {
    Dma12,
    Mdma,
    Bdma,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Bank {
    pub name: &'static str,
    pub domain: u8,
    pub range: Region,
    pub tcm: bool,
    pub retained: bool,
}
const fn bank(
    name: &'static str,
    domain: u8,
    base: u32,
    kib: u32,
    tcm: bool,
    retained: bool,
) -> Bank {
    Bank {
        name,
        domain,
        range: Region {
            base,
            size: kib * 1024,
        },
        tcm,
        retained,
    }
}
const AXI_512: Bank = bank("AXI SRAM", 1, 0x2400_0000, 512, false, false);
const AXI_384: Bank = bank("AXI SRAM", 1, 0x2400_0000, 384, false, false);
pub const SRAM4: Bank = bank("SRAM4", 3, 0x3800_0000, 64, false, false);
pub const BANKS_512: &[Bank] = &[
    bank("ITCM", 1, 0, 64, true, false),
    bank("DTCM", 1, 0x2000_0000, 128, true, false),
    AXI_512,
    bank("SRAM1", 2, 0x3000_0000, 128, false, false),
    bank("SRAM2", 2, 0x3002_0000, 128, false, false),
    bank("SRAM3", 2, 0x3004_0000, 32, false, false),
    SRAM4,
    bank("Backup SRAM", 3, 0x3880_0000, 4, false, true),
];
pub const BANKS_384: &[Bank] = &[
    BANKS_512[0],
    BANKS_512[1],
    AXI_384,
    bank("SRAM1", 2, 0x3000_0000, 32, false, false),
    bank("SRAM2", 2, 0x3002_0000, 16, false, false),
    SRAM4,
    BANKS_512[7],
];
pub const AXI: Bank = if cfg!(feature = "axi-384") {
    AXI_384
} else {
    AXI_512
};
pub const BANKS: &[Bank] = if cfg!(feature = "axi-384") {
    BANKS_384
} else {
    BANKS_512
};

impl Bank {
    pub const fn reachable(&self, master: Master) -> bool {
        match master {
            Master::Dma12 => !self.tcm,
            Master::Bdma => self.domain == 3,
            Master::Mdma => true,
        }
    }
}
pub fn identify(base: u32, bytes: u32) -> Ss<&'static Bank> {
    if bytes == 0 {
        return Err(SsResult::Invalid);
    }
    BANKS
        .iter()
        .find(|bank| bank.range.contains(base, bytes))
        .ok_or(SsResult::Denied)
}
/// Validate physical reachability, not application authorization. Refuse
/// backup SRAM and spans crossing banks even where a bus bridge could work.
pub fn check(master: Master, base: u32, bytes: u32) -> Ss<&'static Bank> {
    let area = identify(base, bytes)?;
    if area.retained || !area.reachable(master) {
        return Err(SsResult::Denied);
    }
    Ok(area)
}
/// Reference UART bounce buffers occupy two whole lines in D1 AXI SRAM.
pub fn check_tx(address: u32, len: u32) -> Ss {
    if !(1..=64).contains(&len) || !address.is_multiple_of(ss_arm::cache::LINE) {
        return Err(SsResult::Invalid);
    }
    if *check(Master::Dma12, address, 64)? != AXI {
        return Err(SsResult::Denied);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn all_banks_boundaries_and_aliases() {
        for bank in BANKS {
            let p = bank.range;
            assert_eq!(identify(p.base, p.size), Ok(bank));
            assert_eq!(identify(p.base + p.size - 1, 1), Ok(bank));
            assert!(identify(p.base + p.size - 1, 2).is_err());
            assert!(identify(p.base, 0).is_err());
            for master in [Master::Mdma, Master::Bdma, Master::Dma12] {
                assert_eq!(
                    check(master, p.base, 32).is_ok(),
                    bank.reachable(master) && !bank.retained
                )
            }
        }
        assert!(check(Master::Dma12, 0x1000_0000, 32).is_err());
        assert!(check(Master::Mdma, 0xffff_fff0, 32).is_err());
        assert!(check(Master::Bdma, 0x3800_0000, 32).is_ok());
        assert!(check(Master::Dma12, 0x2000_0000, 32).is_err());
        assert!(check(Master::Mdma, 0x2000_0000, 32).is_ok());
    }
    #[test]
    fn linked_h7_uses_only_real_domains() {
        for address in [0x2406_0000, 0x3000_8000, 0x3002_4000, 0x3004_0000] {
            assert_eq!(
                check(Master::Dma12, address, 32).is_err(),
                cfg!(feature = "axi-384")
            );
        }
        assert!(check(Master::Dma12, 0x2405_ffe0, 32).is_ok());
        assert!(check(Master::Bdma, 0x3800_ffe0, 32).is_ok());
    }
    #[test]
    fn uart_allocation_has_no_implicit_cache_line_sharing() {
        let end = AXI.range.base + AXI.range.size;
        for (address, n) in [(0x24000000, 1), (end - 64, 64)] {
            check_tx(address, n).unwrap();
        }
        for (address, n) in [
            (0x24000001, 1),
            (end - 32, 1),
            (0x24000000, 65),
            (0x24000000, 0),
            (0x30000000, 4),
            (0x20000000, 32),
            (0x38000000, 8),
        ] {
            assert!(check_tx(address, n).is_err());
        }
    }
}
