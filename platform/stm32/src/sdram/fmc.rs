//! One H743 FMC SDRAM bank with the reset address map. No external memory
//! is used by the kernel, allocator, boot stacks or DMA.
use super::{apply, Controller, Ss, SsResult};
use crate::{h743::RCC, ip, Registers};

const MUX: u32 = RCC + 0x4c;
const RESET: u32 = RCC + 0x7c;
const GATE: u32 = RCC + 0xd4;
const FMC: u32 = 1 << 12;
const BCR1: u32 = 0x5200_4000;
const ENABLE: u32 = 1 << 31;
const BMAP: u32 = 3 << 24;
const SDCR: u32 = BCR1 + 0x140;
const SDTR: u32 = BCR1 + 0x148;
const SDCMR: u32 = BCR1 + 0x150;
const SDRTR: u32 = BCR1 + 0x154;
const SDSR: u32 = BCR1 + 0x158;
const RE: u32 = 1;
const MODES: u32 = 15 << 1;

struct Port<'a, T> {
    io: &'a mut T,
    cycles_per_us: u32,
    guard: u32,
}

impl<T: Registers> Port<'_, T> {
    fn checked(&mut self, address: u32, mask: u32, value: u32) -> Ss {
        if value & !mask != 0 {
            return Err(SsResult::Invalid);
        }
        self.io.update(address, mask, value);
        self.io.fence();
        if self.io.read(address) & mask != value {
            return Err(SsResult::Io);
        }
        Ok(())
    }

    // H743 SDSR has mode and refresh flags. Do not infer completion from
    // the reserved BUSY bit used by other FMC revisions. Each volatile read
    // and DSB is at least one core cycle. Called only before starting threads.
    fn hold(&mut self, cycles: u32) {
        for _ in 0..cycles {
            let _ = self.io.read(SDSR);
            self.io.fence();
        }
    }
}

impl<T: Registers> Controller for Port<'_, T> {
    fn set_control(&mut self, bank: usize, mask: u32, value: u32) -> Ss {
        if !(1..=2).contains(&bank) || mask & !0x7fff != 0 {
            return Err(SsResult::Invalid);
        }
        self.checked(SDCR + 4 * (bank as u32 - 1), mask, value)
    }
    fn set_timing(&mut self, bank: usize, mask: u32, value: u32) -> Ss {
        if !(1..=2).contains(&bank) || mask & !0x0fff_ffff != 0 {
            return Err(SsResult::Invalid);
        }
        self.checked(SDTR + 4 * (bank as u32 - 1), mask, value)
    }
    fn enable(&mut self) -> Ss {
        // Leave async bank 1 disabled. Enable the FMC without swapping banks.
        self.checked(BCR1, ENABLE | BMAP | 1, ENABLE)
    }
    fn command(&mut self, command: u32) -> Ss {
        self.io.write(SDCMR, command);
        self.io.fence();
        self.hold(self.guard);
        healthy(self.io)
    }
    fn wait_us(&mut self, delay: u32) -> Ss {
        self.hold(
            delay
                .checked_mul(self.cycles_per_us)
                .ok_or(SsResult::Invalid)?,
        );
        Ok(())
    }
    fn refresh(&mut self, count: u32) -> Ss {
        // REIE=0, CRE=0. Do not clear a refresh failure on behalf of the user.
        self.io.write(SDRTR, count << 1);
        self.io.fence();
        if self.io.read(SDRTR) & 0x7ffe != count << 1 {
            return Err(SsResult::Io);
        }
        healthy(self.io)
    }
}

/// Recheck hardware ownership before giving the application a window.
pub fn healthy(io: &mut impl Registers) -> Ss {
    if io.read(GATE) & FMC == 0
        || io.read(BCR1) & (ENABLE | BMAP) != ENABLE
        || io.read(SDSR) & (RE | MODES) != 0
    {
        return Err(SsResult::Io);
    }
    Ok(())
}

/// Consume only the compiler-generated table. An unavailable or active FMC
/// is an error. Do not reset another image's memory controller.
pub fn start(io: &mut impl Registers, p: &[u32; 19]) -> Ss {
    let target = match p[0] {
        0xc000_0000 => 16,
        0xd000_0000 => 8,
        _ => return Err(SsResult::Invalid),
    };
    if !p[1].is_power_of_two()
        || !(1 << 20..=1 << 27).contains(&p[1])
        || !(41..=8191).contains(&p[2])
        || !(1..=1000).contains(&p[3])
        || !(256..=1_000_000).contains(&p[4])
        || p[5] > 3
        || !(100..=1_000_000).contains(&p[6])
        || p[15] != target | 1
        || p[16] != target | 2
        || p[17] != target | 3 | (7 << 5)
        || p[18] & !(3 << 13) != target | 4 | (1 << 18)
        || p[18] & (3 << 13) == 0
    {
        return Err(SsResult::Invalid);
    }
    if io.read(MUX) & 3 != p[5] || io.read(GATE) & FMC != 0 || io.read(RESET) & FMC != 0 {
        return Err(SsResult::State);
    }
    ip::clock(io, GATE, 12);
    if io.read(GATE) & FMC == 0 {
        return Err(SsResult::Io);
    }
    if io.read(BCR1) & (ENABLE | BMAP) != 0 {
        return Err(SsResult::State);
    }
    io.update(RESET, 0, FMC);
    io.fence();
    io.update(RESET, FMC, 0);
    io.fence();
    if io.read(RESET) & FMC != 0 {
        return Err(SsResult::Io);
    }
    let mut port = Port {
        io,
        cycles_per_us: p[3],
        guard: p[4],
    };
    apply(
        &mut port,
        [(p[7], p[8]), (p[9], p[10])],
        [(p[11], p[12]), (p[13], p[14])],
        [p[15], p[16], p[17], p[18]],
        p[6],
        p[2],
    )
}

/// Range arguments are byte offsets relative to the selected bank.
/// Only complete aligned 32-bit words are exposed by this API.
pub fn window(base: u32, capacity: u32, offset: u32, len: u32) -> Ss<(u32, u32)> {
    if !matches!(base, 0xc000_0000 | 0xd000_0000)
        || capacity > 1 << 27
        || (offset | len) & 3 != 0
        || len == 0
        || offset.checked_add(len).is_none_or(|end| end > capacity)
    {
        return Err(SsResult::Invalid);
    }
    Ok((base + offset, offset + len - 1))
}

#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;
    use crate::model::Model;
    use crate::sdram::tests::{G, T};
    use std::vec::Vec;

    fn words(bank: u8) -> [u32; 19] {
        let mut part = G;
        part.bank = bank;
        part.plan(64_000_000, T).unwrap().words(64, 512, 0)
    }

    #[test]
    fn both_banks_use_selected_command_target_and_common_fields() {
        for bank in [1, 2] {
            let p = words(bank);
            let mut io = Model::default();
            io.map.insert(SDCR, 0x8000_0000);
            io.map.insert(SDTR, 0x8000_0000);
            start(&mut io, &p).unwrap();
            let commands = io
                .trace
                .iter()
                .filter_map(|&(r, v)| (r == SDCMR).then_some(v))
                .collect::<Vec<_>>();
            assert_eq!(&commands, &p[15..]);
            assert_eq!(io.map[&BCR1] & (BMAP | ENABLE | 1), ENABLE);
            assert_eq!(io.map[&SDCR], 0x8000_0000 | p[8]);
            assert_eq!(io.map[&SDTR], 0x8000_0000 | p[12]);
            assert_eq!(io.map[&SDRTR], 480 << 1);
            if bank == 2 {
                assert_eq!(io.map[&(SDCR + 4)], p[10]);
                assert_eq!(io.map[&(SDTR + 4)], p[14]);
            }
            assert!(io.reads >= p[6] as usize * 64 + 4 * 512);
            assert!(!io.trace.iter().any(|(r, _)| *r >= 0xc000_0000));
            assert_eq!(start(&mut io, &p), Err(SsResult::State));
        }
    }
    #[test]
    fn clock_ownership_failures_do_not_issue_sdram_commands() {
        let p = words(1);
        for (reg, bits) in [
            (GATE, FMC),
            (RESET, FMC),
            (MUX, 1),
            (BCR1, ENABLE),
            (BCR1, BMAP),
        ] {
            let mut io = Model::default();
            io.map.insert(reg, bits);
            assert_eq!(start(&mut io, &p), Err(SsResult::State));
            assert!(!io.trace.iter().any(|(r, _)| *r == RESET || *r == SDCMR));
        }
        for i in [0, 1, 2, 3, 4, 5, 6, 15, 16, 17, 18] {
            let mut bad = p;
            bad[i] = u32::MAX;
            let mut io = Model::default();
            assert_eq!(start(&mut io, &bad), Err(SsResult::Invalid));
            assert_eq!(io.writes, 0);
        }
        let mut io = Model::default();
        io.w1c.insert(SDCR, SDCR);
        assert_eq!(start(&mut io, &p), Err(SsResult::Io));
        assert!(!io.map.contains_key(&SDCMR));
        let mut io = Model::default();
        io.map.insert(SDSR, RE);
        assert_eq!(start(&mut io, &p), Err(SsResult::Io));
        assert_eq!(io.map[&SDCMR], 17);
        assert!(!io.map.contains_key(&SDRTR));
    }
    #[test]
    fn exact_grant_boundaries_refresh_and_recovery_failure() {
        let base = 0xc000_0000;
        assert_eq!(window(base, 4096, 4092, 4), Ok((base + 4092, 4095)));
        for (offset, n) in [
            (0, 0),
            (2, 4),
            (0, 3),
            (4092, 8),
            (4096, 4),
            (0xffff_fffc, 8),
        ] {
            assert!(window(base, 4096, offset, n).is_err());
        }
        let mut io = Model::default();
        start(&mut io, &words(2)).unwrap();
        for state in [1, 2, 4, 8, 16] {
            io.map.insert(SDSR, state);
            assert_eq!(healthy(&mut io), Err(SsResult::Io));
        }
    }
    #[test]
    fn spread_uses_opposite_clock_endpoints() {
        let mut t = T;
        t.max_clock_hz = 33_000_000;
        t.trp_ns = 31;
        let p = G.plan_range(62_000_000, 66_000_000, t).unwrap();
        assert_eq!(p.clock_floor_hz, 31_000_000);
        assert_eq!(p.refresh_count, 464);
        assert_eq!(p.cycles[5], 2);
        assert!(G.plan_range(62_000_000, 66_000_001, t).is_err());
        assert!(G.plan_range(64_000_000, 62_000_000, t).is_err());
    }
}
