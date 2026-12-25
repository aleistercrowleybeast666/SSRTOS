//! Explicit single-master bus clear following UM10204 §3.1.16.
//! Every GPIO edge uses open drain. At most one transition per call,
//! with a complete kernel tick between successive actions.
use super::*;
use crate::silicon::{f103, f407, g474, h743};

#[derive(Clone, Copy, PartialEq, Eq)]
enum Stage {
    Off,
    Check,
    Raise,
    WaitHigh,
    StopClock,
    StopData,
    StopRaise,
    StopRelease,
    CheckStop,
}
pub(super) struct Clear {
    stage: Stage,
    pulses: u8,
    last: Option<u32>,
}
impl Clear {
    pub(super) const fn new() -> Self {
        Self {
            stage: Stage::Off,
            pulses: 0,
            last: None,
        }
    }
    pub(super) fn active(&self) -> bool {
        self.stage != Stage::Off
    }
}

#[derive(Clone, Copy)]
struct Pad {
    base: u32,
    n: u32,
    f1: bool,
}
impl Pad {
    fn decode(word: u32, shift: u32) -> Ss<Self> {
        let family = (word >> 24) & 3;
        let compact = word & crate::native::I2C_COMPACT != 0;
        let gpio = if compact {
            crate::silicon::c031::GPIOA
        } else {
            [f103::GPIOA, f407::GPIOA, g474::GPIOA, h743::GPIOA][family as usize]
        };
        let id = word >> shift & 127;
        // Two seven-bit fields hold lines through PH15. PH is present
        // only on the big F4 and H7 packages supported by this mapping.
        let last = if compact {
            3
        } else {
            [4, 7, 6, 7][family as usize]
        };
        if id / 16 > last {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            base: gpio + 1024 * (id / 16),
            n: id % 16,
            f1: !compact && family == 0,
        })
    }
    fn high(self, io: &mut impl Registers) -> bool {
        io.read(self.base + if self.f1 { 8 } else { 16 }) & (1 << self.n) != 0
    }
    fn level(self, io: &mut impl Registers, release: bool) {
        let bit = if release { self.n } else { self.n + 16 };
        io.write(self.base + if self.f1 { 16 } else { 24 }, 1 << bit);
        io.fence();
    }
    fn mode(self, gpio: bool) -> (u32, u32, u32) {
        if self.f1 {
            let shift = (self.n % 8) * 4;
            (
                self.base + 4 * (self.n / 8),
                15 << shift,
                (if gpio { 6 } else { 14 }) << shift,
            )
        } else {
            let shift = self.n * 2;
            (self.base, 3 << shift, (if gpio { 1 } else { 2 }) << shift)
        }
    }
    fn check(self, io: &mut impl Registers, gpio: bool) -> Ss {
        let (address, mask, bits) = self.mode(gpio);
        if io.read(address) & mask != bits
            || !self.f1 && io.read(self.base + 4) & (1 << self.n) == 0
        {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    fn configure(self, io: &mut impl Registers, gpio: bool) -> Ss {
        let (address, mask, bits) = self.mode(gpio);
        self.level(io, true);
        io.update(address, mask, bits);
        io.fence();
        self.check(io, gpio)
    }
}

fn pads(p: &Route) -> Ss<(Pad, Pad)> {
    let flags = p.words[5];
    if flags & (1 << 23) == 0
        || !matches!(p.hw.ip, Ip::I2C1 | Ip::I2C2)
        || flags >> 9 & 127 == flags >> 16 & 127
    {
        return Err(SsResult::Invalid);
    }
    Ok((Pad::decode(flags, 9)?, Pad::decode(flags, 16)?))
}

impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn clear_start(&mut self, p: &Route) -> Ss {
        let (clock, data) = pads(p)?;
        clock.check(&mut self.io, false)?;
        data.check(&mut self.io, false)?;
        let b = self.base;
        let (reg, mask) = if p.hw.ip == Ip::I2C1 {
            (b + 4, 0x1f00)
        } else {
            (b, 0xc0fe)
        };
        if self.io.read(reg) & mask != 0 {
            return Err(SsResult::Busy);
        }
        self.recovery = Clear {
            stage: Stage::Check,
            pulses: 0,
            last: None,
        };
        self.io.update(b, 1, 0);
        self.io.fence();
        if self.io.read(b) & 1 != 0 {
            return Err(SsResult::Fault);
        }
        clock.configure(&mut self.io, true)?;
        data.configure(&mut self.io, true)
    }

    pub(super) fn clear_step(&mut self, p: &Route, now: u32) -> Ss<bool> {
        if self
            .recovery
            .last
            .is_some_and(|last| now.wrapping_sub(last) < 2)
        {
            return Ok(false);
        }
        self.recovery.last = Some(now);
        let (clock, data) = pads(p)?;
        let io = &mut self.io;
        self.recovery.stage = match self.recovery.stage {
            Stage::Check | Stage::WaitHigh => {
                if !clock.high(io) {
                    return Ok(false);
                }
                if data.high(io) {
                    if self.recovery.pulses == 0 {
                        self.clear_finish(p)?;
                        return Ok(true);
                    }
                    Stage::StopClock
                } else {
                    if self.recovery.pulses == 9 {
                        return Err(SsResult::Io);
                    }
                    clock.level(io, false);
                    Stage::Raise
                }
            }
            Stage::Raise => {
                if clock.high(io) {
                    return Err(SsResult::Fault);
                }
                clock.level(io, true);
                self.recovery.pulses += 1;
                Stage::WaitHigh
            }
            Stage::StopClock => {
                clock.level(io, false);
                Stage::StopData
            }
            Stage::StopData => {
                if clock.high(io) {
                    return Err(SsResult::Fault);
                }
                data.level(io, false);
                Stage::StopRaise
            }
            Stage::StopRaise => {
                if data.high(io) {
                    return Err(SsResult::Fault);
                }
                clock.level(io, true);
                Stage::StopRelease
            }
            Stage::StopRelease => {
                if !clock.high(io) {
                    return Ok(false);
                }
                data.level(io, true);
                Stage::CheckStop
            }
            Stage::CheckStop => {
                if !clock.high(io) || !data.high(io) {
                    return Err(SsResult::Io);
                }
                self.clear_finish(p)?;
                return Ok(true);
            }
            Stage::Off => return Err(SsResult::State),
        };
        Ok(false)
    }

    pub(super) fn clear_finish(&mut self, p: &Route) -> Ss {
        let (clock, data) = pads(p)?;
        // The pad release must also run after a failed edge or an expiry.
        let c = clock.configure(&mut self.io, false);
        let d = data.configure(&mut self.io, false);
        c.and(d)?;
        p.i2c_init(&mut self.io)?;
        let b = p.hw.base;
        let busy = if p.hw.ip == Ip::I2C1 {
            MASTER | BUSY
        } else {
            0x8004
        };
        if self.io.read(b + 24) & busy != 0 {
            return Err(SsResult::Busy);
        }
        self.recovery = Clear::new();
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Model, D};
    use crate::silicon::{f103, f407, g474, h743, Instance};
    const DEVICE: [Device; 1] = [Device {
        kind: Kind::Route(0),
        ..D
    }];
    fn route(hw: Instance, family: u32) -> Route {
        let flags = (family << 24) | (1 << 23) | (23 << 16) | (22 << 9);
        Route {
            hw,
            words: [16_000_000, 16, 80, 17, 0, flags],
        }
    }
    fn request() -> Transfer {
        Transfer {
            bus: Bus::Recover,
            owner: 0,
            device: 0,
            thread: 0,
            receive: 0,
            endpoint: 0,
            timeout: 80,
        }
    }
    fn fixture(p: &Route) -> Controller<'_, Model> {
        let mut io = Model::default();
        p.init(&mut io).unwrap();
        let (a, b) = pads(p).unwrap();
        for pin in [a, b] {
            let (reg, _, bits) = pin.mode(false);
            io.update(reg, 0, bits);
            if !pin.f1 {
                io.update(pin.base + 4, 0, 1 << pin.n)
            }
        }
        io.trace.clear();
        Controller::new(Host::Routed, io, &DEVICE).with_routes(core::slice::from_ref(p))
    }
    fn lines(c: &mut Controller<'_, Model>, p: &Route, levels: u32) {
        let (a, _) = pads(p).unwrap();
        c.io.write(a.base + if a.f1 { 8 } else { 16 }, levels << 6);
    }
    fn restored(c: &mut Controller<'_, Model>, p: &Route) {
        let (a, b) = pads(p).unwrap();
        assert!(a.check(&mut c.io, false).is_ok() && b.check(&mut c.io, false).is_ok());
        assert_eq!(c.io.read(p.hw.base) & 1, 1);
        assert!(!c.armed());
    }
    #[test]
    fn one_pulse_then_stop_or_cancel_after_each_step() {
        for (hw, family) in [
            (f103::I2C1, 0),
            (f407::I2C1, 1),
            (g474::I2C1, 2),
            (h743::I2C1, 3),
        ] {
            let p = route(hw, family);
            let inputs = [1, 0, 3, 3, 2, 0, 1, 3];
            for stop in 0..=inputs.len() {
                let mut c = fixture(&p);
                c.start(request(), &[]).unwrap();
                for (i, level) in inputs.iter().take(stop).enumerate() {
                    let now = u32::MAX.wrapping_add(2 * i as u32);
                    lines(&mut c, &p, *level);
                    let done = c.step_at(now).unwrap().is_some();
                    assert_eq!(done, i == inputs.len() - 1);
                    if !done {
                        let count = c.io.writes;
                        assert_eq!(c.step_at(now.wrapping_add(1)), Ok(None));
                        assert_eq!(c.io.writes, count);
                    }
                }
                if stop < inputs.len() {
                    c.abort().unwrap()
                }
                restored(&mut c, &p);
            }
        }
    }
    #[test]
    fn upper_gpio_port_h_is_preserved_in_both_recovery_fields() {
        for (hw, family, base) in [(f407::I2C2, 1, f407::GPIOA), (h743::I2C2, 3, h743::GPIOA)] {
            let mut p = route(hw, family);
            p.words[5] = (family << 24) | (1 << 23) | (117 << 16) | (116 << 9);
            let (scl, sda) = pads(&p).unwrap();
            assert_eq!(
                (scl.base, sda.base, scl.n, sda.n),
                (base + 7 * 1024, base + 7 * 1024, 4, 5)
            );
            let mut c = fixture(&p);
            c.start(request(), &[]).unwrap();
            c.abort().unwrap();
            restored(&mut c, &p);
            p.words[5] = (2 << 24) | (1 << 23) | (117 << 16) | (116 << 9);
            assert!(pads(&p).is_err());
        }
    }
    #[test]
    fn held_lines_and_bad_drive_mode_never_force_high() {
        let p = route(h743::I2C1, 3);
        let mut c = fixture(&p);
        let (a, b) = pads(&p).unwrap();
        c.io.write(a.base + 4, 0);
        assert_eq!(c.start(request(), &[]), Err(SsResult::Fault));
        assert_eq!(c.io.read(p.hw.base) & 1, 1);
        c.io.write(a.base + 4, 3 << 6);
        c.start(request(), &[]).unwrap();
        let before = c.io.writes;
        for n in 0..10 {
            assert_eq!(c.step_at(n), Ok(None))
        }
        assert_eq!(c.io.writes, before);
        for i in 0..9 {
            lines(&mut c, &p, 1);
            assert_eq!(c.step_at(12 + i * 4), Ok(None));
            lines(&mut c, &p, 0);
            assert_eq!(c.step_at(14 + i * 4), Ok(None));
        }
        lines(&mut c, &p, 1);
        assert_eq!(c.step_at(48), Err(SsResult::Io));
        assert_eq!(c.recovery.pulses, 9);
        assert!(!c
            .io
            .trace
            .iter()
            .any(|&(reg, bits)| reg == b.base + 24 && bits == 1 << (16 + b.n)));
        c.io.write(p.hw.base + 24, 0x8000);
        assert_eq!(c.abort(), Err(SsResult::Busy));
        assert!(c.armed());
        c.io.write(p.hw.base + 24, 0);
        c.abort().unwrap();
        restored(&mut c, &p);
    }
}
