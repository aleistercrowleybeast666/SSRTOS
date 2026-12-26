//! Protected reserves TIM5 or TIM2 CH1 with a part-specific NVIC line. Neither connects to
//! a pad or to DMA. Accept reset clocks or the exact verified static board plan.
//! Callers serialize these operations in Handler mode under PRIMASK.
use super::{f407, g474, h743, Registers};
use ss_core::{Ss, SsResult};

// Only the audited 32-bit counter and vector combinations are selectable.
// Keep a single compiled instance. The compiler selects it from the chip table.
#[cfg(not(feature = "budget-tim2"))]
mod wiring {
    pub(super) const BASE: u32 = 0x4000_0c00;
    pub(super) const GATE: u32 = 1 << 3;
    pub(super) const ISER: u32 = 0xe000_e104;
    pub(super) const ISPR: u32 = 0xe000_e204;
    pub(super) const ICPR: u32 = 0xe000_e284;
    #[cfg(ss_budget_irq = "46")]
    const LINE: u32 = 46;
    #[cfg(ss_budget_irq = "54")]
    const LINE: u32 = 54;
    #[cfg(not(any(ss_budget_irq = "46", ss_budget_irq = "54")))]
    const LINE: u32 = 50;
    pub(super) const IPR: u32 = 0xe000_e400 + LINE;
    pub(super) const IRQ: u32 = 1 << (LINE - 32);
}
#[cfg(feature = "budget-tim2")]
mod wiring {
    pub(super) const BASE: u32 = 0x4000_0000;
    pub(super) const GATE: u32 = 1 << 0;
    #[cfg(ss_budget_irq = "15")]
    const LINE: u32 = 15;
    #[cfg(ss_budget_irq = "27")]
    const LINE: u32 = 27;
    #[cfg(ss_budget_irq = "41")]
    const LINE: u32 = 41;
    #[cfg(ss_budget_irq = "45")]
    const LINE: u32 = 45;
    #[cfg(not(any(ss_budget_irq = "15", ss_budget_irq = "27", ss_budget_irq = "41", ss_budget_irq = "45")))]
    const LINE: u32 = 28;
    const OFFSET: u32 = (LINE >> 5) << 2;
    pub(super) const ISER: u32 = 0xe000_e100 + OFFSET;
    pub(super) const ISPR: u32 = 0xe000_e200 + OFFSET;
    pub(super) const ICPR: u32 = 0xe000_e280 + OFFSET;
    pub(super) const IPR: u32 = 0xe000_e400 + LINE;
    pub(super) const IRQ: u32 = 1 << (LINE & 31);
}
use wiring::*;

const CR1: u32 = BASE;
const DIER: u32 = BASE + 0x0c;
const SR: u32 = BASE + 0x10;
const CNT: u32 = BASE + 0x24;
const CCR1: u32 = BASE + 0x34;
const CC1: u32 = 1 << 1;

#[derive(Clone, Copy, PartialEq, Eq)]
#[repr(u32)]
pub enum Clock {
    F407 = 1,
    G474 = 2,
    H743 = 3,
    F3 = 4,
    L1 = 5,
    L4 = 6,
    H7ab = 7,
    H7rs = 8,
    Wle = 9,
    Wb = 10,
    H503 = 11,
    H5 = 12,
    L5 = 13,
    U5 = 14,
    U3 = 15,
    Wba = 16,
    Wba50 = 17,
    C0 = 18,
    G0 = 19,
    U0 = 20,
    H7primary = 21,
    Wlprimary = 22,
}

// L4 and WLE choose the reset range in CSR until MSIRGSEL switches
// control to CR. Check the live source and both CPU/APB1 dividers.
fn msi4(io: &mut impl Registers, rcc: u32, has_csr: bool) -> bool {
    let cr = io.read(rcc);
    let range = if has_csr && cr & 8 == 0 {
        (io.read(rcc + 0x94) >> 8) & 15
    } else {
        (cr >> 4) & 15
    };
    cr & 3 == 3 && range == 6 && io.read(rcc + 8) & 0x7fc == 0
}

// Single-domain boot only. These are reads of the current option latches,
// never changes to boot or security policy. No secure aliases are used.
fn single_domain(io: &mut impl Registers) -> bool {
    io.read(0x4002_2040) & (1 << 31) == 0
}

fn m33_clock(io: &mut impl Registers, rcc: u32, sw: u32, div: u32) -> bool {
    io.read(rcc + 0x1c) & sw == 0 && io.read(rcc + 0x20) & div == 0
}

fn m33_msi(io: &mut impl Registers, base: u32, csr: u32, mask: u32, expected: u32) -> bool {
    // Require the unmodified reset range selected in CSR. Do not infer
    // the timer rate after another program hands over a changed MSI/PLL.
    single_domain(io)
        && io.read(base) & 5 == 5
        && io.read(base + 8) & 0x0080_0000 == 0
        && io.read(base + csr) & mask == expected
        && m33_clock(io, base, 15, 0x7f)
}

// Single-CPU boot contract. Read current latches and live release bits.
// Requires a cold reset with CPU2 never released. These checks cannot
// attest to a previous boot stage, power domain or arbitrary second image.
fn primary_cpu(io: &mut impl Registers, part: u32) -> bool {
    (io.read(0xe000_ed00) >> 4) & 0xfff == part
}

fn h7_primary(io: &mut impl Registers) -> bool {
    primary_cpu(io, 0xc27)
        && io.read(0x5200_201c) & (3 << 22) == 1 << 23 // BCM7=1, BCM4=0
        && io.read(h743::RCC + 0xa0) & 8 == 0 // BOOT_C2
}

fn wl_primary(io: &mut impl Registers) -> bool {
    primary_cpu(io, 0xc24)
        && io.read(0x5800_4020) & (1 << 8) == 0 // ESE=0
        && io.read(0x5800_040c) & (1 << 15) == 0 // C2BOOT
        && io.read(0x5800_0414) & 1 == 0 // C2BOOTS
}

impl Clock {
    pub fn check(self, io: &mut impl Registers) -> Ss {
        let correct = match self {
            Self::F407 => io.read(f407::RCC + 8) & 0x1cfc == 0,
            Self::G474 => io.read(g474::RCC + 8) & 0x7fc == 4,
            Self::C0 | Self::G0 => {
                let divider = if self == Self::C0 { 2 << 11 } else { 0 };
                io.read(0x4002_1000) & 0x3d00 == divider | 0x500
                    && io.read(0x4002_1008) & 0x7f3f == 0
            }
            Self::U0 => msi4(io, 0x4002_1000, true) && io.read(0x4002_1008) & 0x7f3f == 0,
            Self::F3 => io.read(0x4002_1000) & 3 == 3 && io.read(0x4002_1004) & 0x7fc == 0,
            Self::L1 => {
                io.read(0x4002_3800) & 0x300 == 0x300
                    && io.read(0x4002_3804) & 0xe000 == 0xa000
                    && io.read(0x4002_3808) & 0x7fc == 0
            }
            Self::L4 => msi4(io, 0x4002_1000, true),
            Self::Wle => msi4(io, 0x5800_0000, true),
            Self::Wlprimary => wl_primary(io) && msi4(io, 0x5800_0000, true),
            // CPU2 remains held in reset. Never start a wireless stack.
            Self::Wb => msi4(io, 0x5800_0000, false) && io.read(0x5800_040c) & 0x8000 == 0,
            Self::H503 | Self::H5 => {
                (self == Self::H503 || io.read(0x4002_2070) >> 24 == 0xc3)
                    && io.read(0x4402_0c00) & 0x1b == 3
                    && m33_clock(io, 0x4402_0c00, 0x1b, 0x7f)
            }
            Self::L5 => single_domain(io) && msi4(io, 0x4002_1000, true),
            Self::U5 => m33_msi(io, 0x4602_0c00, 0xf4, 0xf000, 0x4000),
            Self::U3 => m33_msi(io, 0x4003_0c00, 0x114, 0x3000, 0x1000),
            Self::Wba | Self::Wba50 => {
                (self == Self::Wba50 || single_domain(io))
                    && io.read(0x4602_0c00) & 0x500 == 0x500
                    && m33_clock(io, 0x4602_0c00, 15, 0x77)
            }
            Self::H743 | Self::H7ab | Self::H7primary => {
                (self != Self::H7primary || h7_primary(io))
                    && io.read(h743::RCC) & 0x1c == 4
                    && io.read(h743::RCC + 0x10) & 0x38 == 0
                    && io.read(h743::RCC + 0x18) & 0xf0f == 0
                    && io.read(h743::RCC + 0x1c) & 0x70 == 0
            }
            Self::H7rs => {
                io.read(h743::RCC) & 0x1c == 4
                    && io.read(h743::RCC + 0x10) & 0x38 == 0
                    && io.read(h743::RCC + 0x18) & 0xf == 0
                    && io.read(h743::RCC + 0x1c) & 0xf == 0
                    && io.read(h743::RCC + 0x20) & 7 == 0
            }
        };
        if correct {
            Ok(())
        } else {
            Err(SsResult::State)
        }
    }

    const fn registers(self) -> (u32, u32, u32) {
        match self {
            Self::F407 => (f407::RCC + 0x40, f407::RCC + 0x20, 0xe004_2008),
            Self::G474 => (g474::RCC + 0x58, g474::RCC + 0x38, 0xe004_2008),
            Self::H743 | Self::H7primary => (h743::RCC + 0xe8, h743::RCC + 0x90, 0x5c00_103c),
            Self::C0 | Self::G0 => (0x4002_103c, 0x4002_102c, 0x4001_5808),
            Self::U0 => (0x4002_1058, 0x4002_1038, 0x4001_5808),
            Self::F3 => (0x4002_101c, 0x4002_1010, 0xe004_2008),
            Self::L1 => (0x4002_3824, 0x4002_3818, 0xe004_2008),
            Self::L4 => (0x4002_1058, 0x4002_1038, 0xe004_2008),
            Self::H7ab | Self::H7rs => (0x5802_4548, 0x5802_4490, 0x5c00_103c),
            Self::H503 | Self::H5 => (0x4402_0c9c, 0x4402_0c74, 0x4402_4008),
            Self::L5 => (0x4002_1058, 0x4002_1038, 0xe004_4008),
            Self::U5 | Self::Wba | Self::Wba50 => (0x4602_0c9c, 0x4602_0c74, 0xe004_4008),
            Self::U3 => (0x4003_0c9c, 0x4003_0c74, 0xe004_4008),
            Self::Wle | Self::Wb | Self::Wlprimary => (0x5800_0058, 0x5800_0038, 0xe004_203c),
        }
    }

    /// Linked descriptor derived from the constants used by the timer code.
    /// The host verifier checks it against an independently decoded port.
    pub const fn binding(self) -> [u32; 8] {
        let (enable, reset, freeze) = self.registers();
        [
            self as u32,
            BASE,
            GATE,
            enable,
            reset,
            freeze,
            IPR - 0xe000_e400,
            IRQ,
        ]
    }

    pub fn init(self, io: &mut impl Registers) -> Ss {
        self.check(io)?;
        self.start_counter(io)
    }

    pub fn init_configured(self, io: &mut impl Registers, checks: &[[u32; 3]]) -> Ss {
        if matches!(self, Self::H7primary | Self::Wlprimary) || !super::clock::matches(io, checks) {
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
        // The 32-count boot probe alone would also pass on a 16-bit timer.
        if io.read(BASE + 0x2c) != u32::MAX {
            return Err(SsResult::State);
        }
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
                // The M0+ NVIC only accepts word accesses. IRQ15 is
                // byte 3 of IPR3. Preserve the other priority fields.
                #[cfg(ss_budget_irq = "15")]
                io.update(IPR & !3, 0xff00_0000, 0x4000_0000);
                #[cfg(not(ss_budget_irq = "15"))]
                io.write_byte(IPR, 0x60);
                io.write(ISER, IRQ);
                io.fence();
                #[cfg(ss_budget_irq = "15")]
                let priority_ok = io.read(IPR & !3) >> 24 == 0x40;
                #[cfg(not(ss_budget_irq = "15"))]
                let priority_ok = io.read_byte(IPR) == 0x60;
                if priority_ok && io.read(ISER) & IRQ != 0 {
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
    fn primary_only_rejects_a_clock_plan_in_place_of_boot_state() {
        for clock in [Clock::Wlprimary, Clock::H7primary] {
            let mut m = Model::default();
            assert_eq!(clock.init_configured(&mut m, &[]), Err(SsResult::State));
            assert_eq!(m.writes, 0);
        }
    }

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
    fn reviewed_reset_ports_reject_clock_drift_before_mmio_writes() {
        let cases: &[(Clock, &[(u32, u32)], &[(u32, u32)])] = &[
            (
                Clock::F3,
                &[(0x4002_1000, 3)],
                &[(0x4002_1000, 2), (0x4002_1004, 4), (0x4002_1004, 0x100)],
            ),
            (
                Clock::L1,
                &[(0x4002_3800, 0x300), (0x4002_3804, 0xa000)],
                &[
                    (0x4002_3800, 0x200),
                    (0x4002_3804, 0x2000),
                    (0x4002_3808, 0x10),
                ],
            ),
            (
                Clock::L4,
                &[(0x4002_1000, 3), (0x4002_1094, 0x600)],
                &[(0x4002_1000, 8), (0x4002_1094, 0x100), (0x4002_1008, 0x400)],
            ),
            (
                Clock::L4,
                &[(0x4002_1000, 0x6b)],
                &[(0x4002_1000, 0x10), (0x4002_1008, 4)],
            ),
            (
                Clock::H7primary,
                &[(h743::RCC, 4), (0xe000_ed00, 0x411f_c271), (0x5200_201c, 1 << 23)],
                &[(0xe000_ed00, 0x30), (0x5200_201c, 1 << 22), (0x5200_201c, 1 << 23),
                  (h743::RCC + 0xa0, 8), (h743::RCC + 0x18, 0x100)],
            ),
            (
                Clock::Wlprimary,
                &[(0x5800_0000, 3), (0x5800_0094, 0x600), (0xe000_ed00, 0x410f_c241)],
                &[(0xe000_ed00, 0x30), (0x5800_4020, 0x100), (0x5800_040c, 0x8000),
                  (0x5800_0414, 1), (0x5800_0094, 0x200)],
            ),
            (
                Clock::Wle,
                &[(0x5800_0000, 3), (0x5800_0094, 0x600)],
                &[(0x5800_0000, 2), (0x5800_0094, 0x200), (0x5800_0008, 0x80)],
            ),
            (
                Clock::Wb,
                &[(0x5800_0000, 0x63)],
                &[(0x5800_0000, 0x10), (0x5800_0008, 4), (0x5800_040c, 0x8000)],
            ),
            (
                Clock::H7ab,
                &[(h743::RCC, 4)],
                &[(h743::RCC + 0x1c, 0x40), (h743::RCC + 0x18, 0x800)],
            ),
            (
                Clock::H7rs,
                &[(h743::RCC, 4)],
                &[
                    (h743::RCC, 8),
                    (h743::RCC + 0x10, 8),
                    (h743::RCC + 0x18, 8),
                    (h743::RCC + 0x1c, 8),
                    (h743::RCC + 0x20, 4),
                ],
            ),
            (
                Clock::H503,
                &[(0x4402_0c00, 3)],
                &[(0x4402_0c00, 8), (0x4402_0c1c, 8), (0x4402_0c20, 0x40)],
            ),
            (
                Clock::H5,
                &[(0x4402_0c00, 3), (0x4002_2070, 0xc300_0000)],
                &[
                    (0x4002_2070, 0x7700_0000),
                    (0x4402_0c00, 2),
                    (0x4402_0c20, 0x10),
                ],
            ),
            (
                Clock::L5,
                &[(0x4002_1000, 3), (0x4002_1094, 0x600)],
                &[
                    (0x4002_2040, 0x8000_0000),
                    (0x4002_1094, 0x200),
                    (0x4002_1008, 4),
                ],
            ),
            (
                Clock::U5,
                &[(0x4602_0c00, 5), (0x4602_0cf4, 0x4000)],
                &[
                    (0x4002_2040, 1 << 31),
                    (0x4602_0c08, 1 << 23),
                    (0x4602_0cf4, 0x2000),
                    (0x4602_0c20, 8),
                ],
            ),
            (
                Clock::U3,
                &[(0x4003_0c00, 5), (0x4003_0d14, 0x1000)],
                &[
                    (0x4002_2040, 1 << 31),
                    (0x4003_0c08, 1 << 23),
                    (0x4003_0d14, 0x2000),
                    (0x4003_0c1c, 8),
                ],
            ),
            (
                Clock::Wba,
                &[(0x4602_0c00, 0x500)],
                &[
                    (0x4002_2040, 1 << 31),
                    (0x4602_0c00, 0x400),
                    (0x4602_0c20, 0x10),
                ],
            ),
            (
                Clock::G0,
                &[(0x4002_1000, 0x500)],
                &[(0x4002_1000, 0x400), (0x4002_1000, 0x800), (0x4002_1008, 1), (0x4002_1008, 0x1000)],
            ),
            (
                Clock::C0,
                &[(0x4002_1000, 0x1500)],
                &[(0x4002_1000, 0x1000), (0x4002_1008, 8), (0x4002_1008, 0x800)],
            ),
            (
                Clock::U0,
                &[(0x4002_1000, 3), (0x4002_1094, 0x600)],
                &[(0x4002_1000, 8), (0x4002_1094, 0x100), (0x4002_1008, 0x4000)],
            ),
            (
                Clock::Wba50,
                &[(0x4602_0c00, 0x500)],
                &[(0x4602_0c00, 0x100), (0x4602_0c1c, 4), (0x4602_0c20, 2)],
            ),
        ];
        for &(clock, valid, changes) in cases {
            let mut m = Model::default();
            m.map.extend(valid.iter().copied());
            clock.check(&mut m).unwrap();
            for &(address, mask) in changes {
                *m.map.entry(address).or_default() ^= mask;
                assert_eq!(clock.init(&mut m), Err(SsResult::State));
                assert_eq!(m.writes, 0);
                *m.map.entry(address).or_default() ^= mask;
            }
            m.sequence.insert(SR, [CC1].into());
            m.map.insert(CNT, 40);
            clock.init(&mut m).unwrap();
            let [_, base, gate, en, rst, freeze, vec, irq] = clock.binding();
            assert_eq!((base, gate, irq), (BASE, GATE, 1 << (vec % 32)));
            assert_eq!((m.map[&en], m.map[&rst], m.map[&freeze]), (gate, 0, gate));
            assert_eq!(m.map[&(0xe000_e100 + vec / 32 * 4)], irq);
        }
    }

    #[test]
    fn truncated_reload_is_rejected_before_start_or_interrupt_enable() {
        let mut m = Model::default();
        m.sequence.insert(BASE + 0x2c, [0xffff].into());
        assert_eq!(Clock::F407.init(&mut m), Err(SsResult::State));
        assert_eq!(m.map[&CR1], 0);
        assert!(!m.map.contains_key(&ISER));
    }

    #[test]
    fn selected_gate_and_irq_even_for_large_grants() {
        let mut m = Model::default();
        let (base, mask, line, other) = if cfg!(ss_budget_irq = "15") {
            m.map.insert(0xe000_e40c, 0xc080_4000);
            (0x4000_0000, 1, 15u32, 0x4000_0c00)
        } else if cfg!(ss_budget_irq = "27") {
            (0x4000_0000, 1, 27u32, 0x4000_0c00)
        } else if cfg!(ss_budget_irq = "41") {
            (0x4000_0000, 1, 41u32, 0x4000_0c00)
        } else if cfg!(ss_budget_irq = "45") {
            (0x4000_0000, 1, 45u32, 0x4000_0c00)
        } else if cfg!(ss_budget_irq = "46") {
            (0x4000_0c00, 8, 46u32, 0x4000_0000)
        } else if cfg!(ss_budget_irq = "54") {
            (0x4000_0c00, 8, 54u32, 0x4000_0000)
        } else if cfg!(feature = "budget-tim2") {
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
        if line == 15 {
            assert_eq!(m.map[&0xe000_e40c], 0x4080_4000);
            assert!(!m.map.contains_key(&0xe000_e40f));
        } else {
            assert_eq!(m.read_byte(0xe000_e400 + line), 0x60);
        }
        assert_eq!(arm(&mut m, 0x1_1234), 0x8000);
        assert_eq!(m.map[&(base + 0x34)], 0x1_9234);
        disarm(&mut m);
        assert_eq!(m.map[&(base + 0x0c)], 0);
        assert!(m
            .map
            .keys()
            .all(|&addr| !(other..other + 0x400).contains(&addr)));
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
