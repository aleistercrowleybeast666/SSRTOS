//! Protected reserves TIM5 CH1 (IRQ 50) or G4 TIM2 CH1 (IRQ 28). Neither connects to
//! a pad or to DMA. Accept reset clocks or the exact verified static board plan.
//! Callers serialize these operations in Handler mode under PRIMASK.
use super::{f407, g474, h743, Registers};
use ss_core::{Ss, SsResult};

// RM0440 G4 parts without TIM5 use the other 32-bit APB1 timer.
// Keep a single compiled instance. The compiler selects it from the chip table.
#[cfg(not(feature = "budget-tim2"))]
mod wiring {
    pub(super) const BASE: u32 = 0x4000_0c00;
    pub(super) const GATE: u32 = 1 << 3;
    pub(super) const ISER: u32 = 0xe000_e104;
    pub(super) const ISPR: u32 = 0xe000_e204;
    pub(super) const ICPR: u32 = 0xe000_e284;
    pub(super) const IPR: u32 = 0xe000_e400 + 50;
    pub(super) const IRQ: u32 = 1 << (50 - 32);
}
#[cfg(feature = "budget-tim2")]
mod wiring {
    pub(super) const BASE: u32 = 0x4000_0000;
    pub(super) const GATE: u32 = 1 << 0;
    pub(super) const ISER: u32 = 0xe000_e100;
    pub(super) const ISPR: u32 = 0xe000_e200;
    pub(super) const ICPR: u32 = 0xe000_e280;
    pub(super) const IPR: u32 = 0xe000_e400 + 28;
    pub(super) const IRQ: u32 = 1 << 28;
}
use wiring::*;

const CR1: u32 = BASE;
const DIER: u32 = BASE + 0x0c;
const SR: u32 = BASE + 0x10;
const CNT: u32 = BASE + 0x24;
const CCR1: u32 = BASE + 0x34;
const CC1: u32 = 1 << 1;

#[derive(Clone, Copy)]
pub enum Clock {
    F407,
    G474,
    H743,
}

impl Clock {
    pub fn check(self, io: &mut impl Registers) -> Ss {
        let correct = match self {
            Self::F407 => io.read(f407::RCC + 8) & 0x1cfc == 0,
            Self::G474 => io.read(g474::RCC + 8) & 0x7fc == 4,
            Self::H743 => {
                io.read(h743::RCC) & 0x1c == 4
                    && io.read(h743::RCC + 0x10) & 0x38 == 0
                    && io.read(h743::RCC + 0x18) & 0xf0f == 0
                    && io.read(h743::RCC + 0x1c) & 0x70 == 0
            }
        };
        if correct {
            Ok(())
        } else {
            Err(SsResult::State)
        }
    }

    fn registers(self) -> (u32, u32, u32) {
        match self {
            Self::F407 => (f407::RCC + 0x40, f407::RCC + 0x20, 0xe004_2008),
            Self::G474 => (g474::RCC + 0x58, g474::RCC + 0x38, 0xe004_2008),
            Self::H743 => (h743::RCC + 0xe8, h743::RCC + 0x90, 0x5c00_103c),
        }
    }

    pub fn init(self, io: &mut impl Registers) -> Ss {
        self.check(io)?;
        self.start_counter(io)
    }

    pub fn init_configured(self, io: &mut impl Registers, checks: &[[u32; 3]]) -> Ss {
        if !super::clock::matches(io, checks) {
            return Err(SsResult::State);
        }
        self.start_counter(io)
    }

    fn start_counter(self, io: &mut impl Registers) -> Ss {
        let (enable, reset, freeze) = self.registers();
        io.update(enable, 0, GATE);
        if io.read(enable) & GATE == 0 {
            return Err(SsResult::State);
        }
        io.update(reset, 0, GATE);
        io.update(reset, GATE, 0);
        // Best effort for SWD inspection. Debug halts are outside the contract.
        io.update(freeze, 0, GATE);
        io.write(CR1, 0);
        io.write(DIER, 0);
        io.write(BASE + 0x20, 0); // CCER: no output
        io.write(BASE + 0x18, 0); // CCMR1: frozen output compare
        io.write(BASE + 0x28, 0); // PSC
        io.write(BASE + 0x2c, u32::MAX);
        io.write(BASE + 0x14, 1); // EGR.UG loads PSC and resets CNT
        io.write(CCR1, 32);
        io.write(SR, 0);
        io.write(CR1, 1);
        io.fence();
        // Boot-only bounded loop checks the actual compare flag, not only
        // the accessibility of a register bank.
        for _ in 0..256 {
            if io.read(SR) & CC1 != 0 && now(io) >= 32 {
                disarm(io);
                io.write_byte(IPR, 0x60);
                io.write(ISER, IRQ);
                io.fence();
                if io.read_byte(IPR) == 0x60 && io.read(ISER) & IRQ != 0 {
                    return Ok(());
                }
                return Err(SsResult::State);
            }
        }
        Err(SsResult::Timeout)
    }
}

pub fn now(io: &mut impl Registers) -> u32 {
    io.read(CNT)
}

pub fn disarm(io: &mut impl Registers) {
    io.write(DIER, 0);
    io.write(SR, 0);
    io.fence();
    io.write(ICPR, IRQ);
    io.fence();
}

/// Start with interrupts masked and the previous match disarmed. A deadline
/// may pass while CCR, SR and DIER are being updated. Explicitly pend the
/// exception in that case, even when clearing SR erased the match.
pub fn arm(io: &mut impl Registers, grant: u32) -> u32 {
    let start = now(io);
    io.write(CCR1, start.wrapping_add(grant));
    io.write(SR, 0);
    io.write(DIER, CC1);
    io.fence();
    if now(io).wrapping_sub(start) >= grant {
        io.write(ISPR, IRQ);
        io.fence();
    }
    start
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::Model;

    #[test]
    fn reset_clocks_and_boot_compare() {
        for (clock, addr, val, divider, bit) in [
            (Clock::F407, f407::RCC + 8, 0, f407::RCC + 8, 12),
            (Clock::G474, g474::RCC + 8, 4, g474::RCC + 8, 10),
            (Clock::H743, h743::RCC, 4, h743::RCC + 0x1c, 6),
        ] {
            let mut m = Model::default();
            m.map.insert(addr, val);
            m.map.insert(
                divider,
                m.map.get(&divider).copied().unwrap_or(0) | (1 << bit),
            );
            assert_eq!(clock.init(&mut m), Err(SsResult::State));
            assert_eq!(m.writes, 0);
            m.map.remove(&divider);
            m.map.insert(addr, val);
            assert_eq!(clock.init(&mut m), Err(SsResult::Timeout));
            assert!(!m.map.contains_key(&ISER));
            m.sequence.insert(SR, [0, CC1].into());
            m.map.insert(CNT, 40);
            clock.init(&mut m).unwrap();
            assert_eq!(m.map[&ISER], IRQ);
            assert_eq!(m.map[&DIER], 0);
            assert_eq!(m.map[&(BASE + 0x20)], 0);
        }
    }

    #[test]
    fn g4_has_one_selected_gate_and_one_irq_even_for_large_grants() {
        let mut m = Model::default();
        let (base, mask, line, other) = if cfg!(feature = "budget-tim2") {
            (0x4000_0000, 1, 28u32, 0x4000_0c00)
        } else {
            (0x4000_0c00, 8, 50u32, 0x4000_0000)
        };
        m.map.insert(g474::RCC + 8, 4);
        m.map.insert(base + 0x24, 0x8000);
        m.sequence.insert(base + 0x10, [CC1].into());
        Clock::G474.init(&mut m).unwrap();
        assert_eq!(m.map[&(g474::RCC + 0x58)], mask);
        assert_eq!(m.map[&(g474::RCC + 0x38)], 0);
        assert_eq!(m.map[&(0xe000_e100 + 4 * (line / 32))], 1 << (line % 32));
        assert_eq!(m.read_byte(0xe000_e400 + line), 0x60);
        assert_eq!(arm(&mut m, 0x1_1234), 0x8000);
        assert_eq!(m.map[&(base + 0x34)], 0x1_9234);
        disarm(&mut m);
        assert_eq!(m.map[&(base + 0x0c)], 0);
        assert!(m.map.keys().all(|&addr| !(other..other + 0x400).contains(&addr)));
    }

    #[test]
    fn pending_is_never_lost_while_programming_compare() {
        for dt in [0, 8, 9, 10] {
            let mut m = Model::default();
            let start = u32::MAX - 3;
            m.sequence
                .insert(CNT, [start, start.wrapping_add(dt)].into());
            assert_eq!(arm(&mut m, 9), start);
            assert_eq!(m.map[&CCR1], 5);
            assert_eq!(m.map.contains_key(&ISPR), dt >= 9);
            assert_eq!(m.map[&DIER], CC1);
            disarm(&mut m);
            assert_eq!(m.map[&DIER], 0);
            assert_eq!(m.map[&ICPR], IRQ);
        }
    }
}
