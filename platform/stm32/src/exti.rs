//! GPIO EXTI lines. One interrupt at most per arm, then a consumed sample
//! rearms the line. Transitions while latched coalesce. Use input capture
//! for timestamps or counting, not the GPIO event API.
use super::{ip, silicon, Registers};
use ss_core::{Ss, SsResult};

pub type Plan = [u8; 6];
pub const fn irq(pin: u8) -> Option<u8> {
    match pin {
        0..=4 => Some(6 + pin),
        5..=9 => Some(23),
        10..=15 => Some(40),
        _ => None,
    }
}
#[derive(Clone, Copy)]
pub struct Map {
    gate: u32,
    enable_bit: u8,
    sys: u32,
    gpio: u32,
    idr: u32,
    imr: u32,
    pr: u32,
    rtsr: u32,
}
const fn legacy(gate: u32, enable_bit: u8, sys: u32, exti: u32, gpio: u32, idr: u32) -> Map {
    Map {
        gate,
        enable_bit,
        sys,
        gpio,
        idr,
        imr: exti,
        pr: exti + 0x14,
        rtsr: exti + 8,
    }
}
use silicon::{f103, f407, g474, h743};
pub const F103: Map = legacy(
    f103::USART1.enable,
    0,
    f103::AFIO,
    f103::EXTI,
    f103::GPIOA,
    8,
);
pub const F407: Map = legacy(
    f407::USART1.enable,
    14,
    f407::SYSCFG,
    f407::EXTI,
    f407::GPIOA,
    16,
);
pub const G474: Map = legacy(
    g474::USART1.enable,
    0,
    g474::SYSCFG,
    g474::EXTI,
    g474::GPIOA,
    16,
);
pub const H743: Map = Map {
    gate: h743::I2C4.enable,
    enable_bit: 1,
    sys: h743::SYSCFG,
    gpio: h743::GPIOA,
    idr: 16,
    imr: h743::EXTI + 0x80,
    pr: h743::EXTI + 0x88,
    rtsr: h743::EXTI,
};
impl Map {
    pub fn init(&self, io: &mut impl Registers, plan: &[Plan]) -> Ss {
        let mut seen = 0u32;
        for &[_, _, bank, pin, edge, vector] in plan {
            if bank > 6
                || irq(pin) != Some(vector)
                || !(1..=3).contains(&edge)
                || seen & (1 << pin) != 0
            {
                return Err(SsResult::Invalid);
            }
            seen |= 1 << pin;
        }
        ip::clock(io, self.gate, self.enable_bit);
        io.update(self.imr, seen, 0);
        for &[_, _, bank, pin, edge, vector] in plan {
            let bit = 1 << pin;
            let shift = 4 * (pin % 4);
            let reg = self.sys + 8 + 4 * u32::from(pin / 4);
            io.update(reg, 15 << shift, u32::from(bank) << shift);
            io.update(self.rtsr, bit, u32::from(edge & 1) << pin);
            io.update(self.rtsr + 4, bit, u32::from(edge >> 1) << pin);
            io.write(self.pr, bit);
            io.fence();
            if (io.read(reg) >> shift) & 15 != u32::from(bank)
                || io.read(self.imr) & bit != 0
                || (io.read(self.rtsr) >> pin) & 1 != u32::from(edge & 1)
                || (io.read(self.rtsr + 4) >> pin) & 1 != u32::from(edge >> 1)
            {
                return Err(SsResult::Fault);
            }
            ip::enable_irq(io, vector.into());
        }
        Ok(())
    }
}

#[derive(Default)]
pub struct Events {
    armed: u32,
    ready: u32,
    level: u32,
}
impl Events {
    pub const fn new() -> Self {
        Self {
            armed: 0,
            ready: 0,
            level: 0,
        }
    }
    pub fn take(
        &mut self,
        io: &mut impl Registers,
        map: Map,
        plan: &[Plan],
        owner: u16,
        device: u16,
        pin: u32,
    ) -> Ss<u32> {
        if pin >= 16
            || !plan.iter().any(|r| {
                u16::from(r[0]) == device && u16::from(r[1]) == owner && u32::from(r[3]) == pin
            })
        {
            return Err(SsResult::Denied);
        }
        let bit = 1 << pin;
        if self.armed & bit == 0 {
            io.write(map.pr, bit);
            io.update(map.imr, 0, bit);
            io.fence();
            if io.read(map.imr) & bit == 0 {
                return Err(SsResult::Fault);
            }
            self.armed |= bit;
        }
        if self.ready & bit == 0 {
            return Err(SsResult::WouldBlock);
        }
        self.ready &= !bit;
        Ok((self.level >> pin) & 1)
    }
    /// Handle all active lines in this hardware vector. Never clear
    /// another vector's PR flag or publish to an application stack.
    pub fn interrupt(&mut self, io: &mut impl Registers, map: Map, plan: &[Plan], irq: u32) -> Ss {
        let mut group = 0;
        for r in plan {
            if u32::from(r[5]) == irq {
                group |= 1u32 << r[3]
            }
        }
        if group == 0 {
            return Err(SsResult::Unsupported);
        }
        let pending = group & self.armed & io.read(map.pr);
        if pending == 0 {
            return Ok(());
        }
        io.update(map.imr, pending, 0);
        io.write(map.pr, pending);
        io.fence();
        if io.read(map.imr) & pending != 0 {
            return Err(SsResult::Fault);
        }
        for &[_, _, bank, pin, ..] in plan {
            let bit = 1u32 << pin;
            if pending & bit == 0 {
                continue;
            }
            let now = io.read(map.gpio + 1024 * u32::from(bank) + map.idr);
            self.level = self.level & !bit | now & bit;
        }
        self.ready |= pending;
        self.armed &= !pending;
        Ok(())
    }
    pub fn stop(&mut self, io: &mut impl Registers, map: Map, plan: &[Plan], owner: u8) -> Ss {
        let mut mask = 0u32;
        for r in plan {
            if r[1] == owner {
                mask |= 1 << r[3];
            }
        }
        if mask == 0 {
            return Ok(());
        }
        io.update(map.imr, mask, 0);
        io.write(map.pr, mask);
        io.fence();
        if io.read(map.imr) & mask != 0 {
            return Err(SsResult::Fault);
        }
        self.armed &= !mask;
        self.ready &= !mask;
        self.level &= !mask;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::Model;
    const PLAN: [Plan; 3] = [
        [0, 0, 0, 6, 3, 23],
        [1, 1, 1, 7, 1, 23],
        [1, 1, 1, 10, 2, 40],
    ];
    #[test]
    fn shared_vectors_are_masked_per_line_and_never_replay_old_events() {
        for map in [F103, F407, G474, H743] {
            let mut io = Model::default();
            let mut e = Events::new();
            io.w1c.insert(map.pr, map.pr);
            io.map.insert(map.imr, 1);
            io.map.insert(map.rtsr, 1);
            map.init(&mut io, &PLAN).unwrap();
            assert_eq!(io.map[&map.imr], 1);
            assert_eq!(io.map[&map.rtsr], 1 | 64 | 128);
            assert_eq!(io.map[&(map.rtsr + 4)], 64 | 1024);
            assert_eq!(io.map[&(map.sys + 12)], 1 << 12);
            assert_eq!(e.take(&mut io, map, &PLAN, 0, 1, 7), Err(SsResult::Denied));
            assert_eq!(e.take(&mut io, map, &PLAN, 1, 1, 33), Err(SsResult::Denied));
            for &[device, owner, _, pin, ..] in &PLAN {
                assert_eq!(
                    e.take(&mut io, map, &PLAN, owner.into(), device.into(), pin.into()),
                    Err(SsResult::WouldBlock)
                );
            }
            io.map.insert(map.pr, 1 | 64 | 128 | 1024);
            io.map.insert(map.gpio + map.idr, 64);
            e.interrupt(&mut io, map, &PLAN, 23).unwrap();
            assert_eq!(io.map[&map.pr], 1 | 1024);
            assert_eq!(io.map[&map.imr], 1 | 1024);
            assert_eq!(e.take(&mut io, map, &PLAN, 1, 1, 7), Ok(0));
            assert_eq!(e.take(&mut io, map, &PLAN, 0, 0, 6), Ok(1));
            assert_eq!(
                e.take(&mut io, map, &PLAN, 0, 0, 6),
                Err(SsResult::WouldBlock)
            );
            e.interrupt(&mut io, map, &PLAN, 40).unwrap();
            e.stop(&mut io, map, &PLAN, 1).unwrap();
            assert_eq!(io.map[&map.imr], 1 | 64);
            assert_eq!(
                e.take(&mut io, map, &PLAN, 1, 1, 10),
                Err(SsResult::WouldBlock)
            );
            assert_eq!(
                e.interrupt(&mut io, map, &PLAN, 26),
                Err(SsResult::Unsupported)
            );
        }
    }
    #[test]
    fn conflicting_routes_and_mask_failure_do_not_release_a_line() {
        let mut io = Model::default();
        let map = H743;
        assert_eq!(
            map.init(&mut io, &[PLAN[0], PLAN[0]]),
            Err(SsResult::Invalid)
        );
        assert_eq!(
            map.init(&mut io, &[[0, 0, 2, 17, 1, 6]]),
            Err(SsResult::Invalid)
        );
        assert!(io.trace.is_empty());
        map.init(&mut io, &PLAN).unwrap();
        let mut e = Events::new();
        e.take(&mut io, map, &PLAN, 0, 0, 6).unwrap_err();
        io.sequence.insert(map.imr, [64, 64].into());
        assert_eq!(e.stop(&mut io, map, &PLAN, 0), Err(SsResult::Fault));
        assert_eq!(e.armed, 64);
    }
}
