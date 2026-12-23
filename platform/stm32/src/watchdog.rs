//! STM32 software-start watchdogs. Configuration is immutable after boot.
//! No option byte is ever written. Only the boot path waits for synchronization.
use super::{Device, Kind, Registers};
use ss_core::{Ss, SsResult};

pub const APPLICATION: u32 = 1 << 31;
pub const NONE: usize = usize::MAX;

#[derive(Clone, Copy)]
pub struct Hardware {
    pub independent: u32,
    pub window: u32,
    pub gate: u32,
    pub bit: u8,
    pub shift: u8,
    pub has_window_register: bool,
}

const LEGACY: Hardware = Hardware {
    independent: 0x40003000,
    window: 0x40002c00,
    gate: 0x4002101c,
    bit: 11,
    shift: 7,
    has_window_register: false,
};
pub const F103: Hardware = LEGACY;
pub const F407: Hardware = Hardware {
    gate: 0x40023840,
    ..LEGACY
};
pub const G474: Hardware = Hardware {
    gate: 0x40021058,
    shift: 11,
    has_window_register: true,
    ..LEGACY
};
pub const H743: Hardware = Hardware {
    independent: 0x58004800,
    window: 0x50003000,
    gate: 0x580244e4,
    bit: 6,
    shift: 11,
    has_window_register: true,
};

pub const C031: Hardware = Hardware {
    independent: crate::silicon::c031::IWDG,
    window: crate::silicon::c031::WWDG,
    gate: crate::silicon::c031::RCC + 0x3c,
    ..G474
};
pub const C071: Hardware = Hardware {
    independent: crate::silicon::c071::IWDG,
    window: crate::silicon::c071::WWDG,
    gate: crate::silicon::c071::RCC + 0x3c,
    ..G474
};
pub const G071: Hardware = Hardware {
    independent: crate::silicon::g071::IWDG,
    window: crate::silicon::g071::WWDG,
    gate: crate::silicon::g071::RCC + 0x3c,
    ..G474
};
/// Two compile-time lookups in the actual verified DEVICES table.
pub const fn indexes(devs: &[Device]) -> [usize; 2] {
    let mut out = [NONE; 2];
    let mut i = 0;
    while i < devs.len() {
        if devs[i].enabled {
            match devs[i].kind {
                Kind::Iwdg => out[0] = i,
                Kind::Wwdg => out[1] = i,
                _ => {}
            }
        }
        i += 1
    }
    out
}
pub fn pack(
    windowed: bool,
    advanced: bool,
    manual: bool,
    div: u32,
    load: u32,
    window: u32,
) -> Ss<u32> {
    if !div.is_power_of_two() {
        return Err(SsResult::Invalid);
    }
    let code = if windowed {
        if div > if advanced { 128 } else { 8 }
            || !(0x43..=127).contains(&load)
            || !(0x42..=load).contains(&window)
        {
            return Err(SsResult::Invalid);
        }
        div.trailing_zeros()
    } else {
        if !(4..=256).contains(&div) || load > 4095 || window != 0 {
            return Err(SsResult::Invalid);
        }
        div.trailing_zeros() - 2
    };
    Ok((u32::from(manual) << 31) | (window << 19) | (code << 16) | load)
}

impl Hardware {
    fn enable(&self, io: &mut impl Registers) -> Ss {
        let bit = 1u32 << self.bit;
        io.update(self.gate, 0, bit);
        io.fence();
        if io.read(self.gate) & bit == 0 {
            Err(SsResult::Io)
        } else {
            Ok(())
        }
    }
    pub fn arm(&self, io: &mut impl Registers, d: Device) -> Ss {
        if !d.enabled {
            return Err(SsResult::State);
        }
        let value = d.parameter;
        let reload = value & 65535;
        let window = (value >> 19) & 127;
        let prescaler = (value >> 16) & 7;
        let gap = matches!(d.kind, Kind::Wwdg);
        if !matches!(d.kind, Kind::Wwdg | Kind::Iwdg)
            || pack(
                gap,
                self.shift == 11,
                value & APPLICATION != 0,
                (if gap { 1 } else { 4 }) << prescaler,
                reload,
                window,
            )? != value
        {
            return Err(SsResult::Invalid);
        }
        if gap {
            self.enable(io)?;
            let b = self.window;
            let shift = self.shift;
            let mask = if shift == 11 { 0x3a7f } else { 0x3ff };
            let cfg = window | (prescaler << shift);
            if io.read(b) & 0x80 != 0 {
                return Err(SsResult::Busy);
            }
            io.write(b + 4, cfg);
            io.fence();
            if io.read(b + 4) & mask != cfg {
                return Err(SsResult::Io);
            }
            io.write(b, 0x80 | reload);
            io.fence();
            if io.read(b) & 0x80 == 0 {
                return Err(SsResult::Io);
            }
        } else {
            let b = self.independent;
            if io.read(b + 12) & 7 != 0
                || self.has_window_register && io.read(b + 16) & 4095 != 4095
            {
                return Err(SsResult::Busy);
            }
            io.write(b, 0xcccc);
            io.write(b, 0x5555);
            io.write(b + 4, prescaler);
            io.write(b + 8, reload);
            io.fence();
            for _ in 0..250_000 {
                if io.read(b + 12) & 7 == 0 {
                    if io.read(b + 4) & 7 != prescaler || io.read(b + 8) & 4095 != reload {
                        return Err(SsResult::Io);
                    }
                    io.write(b, 0xaaaa);
                    io.fence();
                    return Ok(());
                }
            }
            return Err(SsResult::Timeout);
        }
        Ok(())
    }
    pub fn status(&self, io: &mut impl Registers, d: Device) -> Ss<u32> {
        if !d.enabled {
            return Err(SsResult::State);
        }
        match d.kind {
            Kind::Iwdg => Ok(io.read(self.independent + 12) & 7),
            Kind::Wwdg => Ok(io.read(self.window) & 255),
            _ => Err(SsResult::Unsupported),
        }
    }
    pub fn refresh(&self, io: &mut impl Registers, d: Device, application: bool) -> Ss {
        if (d.parameter & APPLICATION != 0) != application {
            return Err(SsResult::Denied);
        }
        let status = self.status(io, d)?;
        if d.kind == Kind::Iwdg {
            if status != 0 {
                return Err(SsResult::WouldBlock);
            }
            io.write(self.independent, 0xaaaa);
        } else {
            let counter = status & 127;
            let window = (d.parameter >> 19) & 127;
            if status & 128 == 0 {
                return Err(SsResult::State);
            }
            if counter >= window {
                return Err(SsResult::WouldBlock);
            }
            if counter <= 0x40 {
                return Err(SsResult::Timeout);
            }
            io.write(self.window, 0x80 | (d.parameter & 127))
        }
        io.fence();
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Model, D};
    #[test]
    fn independent_start_reload_and_busy_window_are_explicit() {
        for h in [F103, F407, G474, H743, C031, C071, G071] {
            let b = h.independent;
            let d = Device {
                kind: Kind::Iwdg,
                parameter: pack(false, false, false, 32, 999, 0).unwrap(),
                ..D
            };
            let mut io = Model::default();
            if h.has_window_register {
                assert_eq!(h.arm(&mut io, d), Err(SsResult::Busy));
                assert!(io.trace.is_empty());
                io.write(b + 16, 4095);
            }
            h.arm(&mut io, d).unwrap();
            assert!(io.trace.ends_with(&[
                (b, 0xcccc),
                (b, 0x5555),
                (b + 4, 3),
                (b + 8, 999),
                (b, 0xaaaa)
            ]));
            io.trace.clear();
            assert_eq!(h.refresh(&mut io, d, true), Err(SsResult::Denied));
            io.map.insert(b + 12, 3);
            assert_eq!(h.refresh(&mut io, d, false), Err(SsResult::WouldBlock));
            assert!(io.trace.is_empty());
            io.map.insert(b + 12, 0);
            h.refresh(&mut io, d, false).unwrap();
            assert_eq!(io.trace, [(b, 0xaaaa)]);
        }
    }
    #[test]
    fn window_does_not_refresh_early_late_or_for_wrong_owner() {
        for h in [F103, F407, G474, H743, C031, C071, G071] {
            let div = if h.shift == 11 { 128 } else { 8 };
            let d = Device {
                kind: Kind::Wwdg,
                parameter: pack(true, h.shift == 11, true, div, 127, 106).unwrap(),
                ..D
            };
            let mut io = Model::default();
            h.arm(&mut io, d).unwrap();
            assert_eq!(
                io.map[&(h.window + 4)],
                106 | (div.trailing_zeros() << h.shift)
            );
            assert_eq!(h.arm(&mut io, d), Err(SsResult::Busy));
            for n in 0..128 {
                io.trace.clear();
                io.map.insert(h.window, 128 | n);
                assert_eq!(h.refresh(&mut io, d, false), Err(SsResult::Denied));
                let result = h.refresh(&mut io, d, true);
                if (65..106).contains(&n) {
                    assert_eq!(result, Ok(()));
                    assert_eq!(io.trace, [(h.window, 255)]);
                } else {
                    assert!(io.trace.is_empty());
                    assert_eq!(
                        result,
                        Err(if n >= 106 {
                            SsResult::WouldBlock
                        } else {
                            SsResult::Timeout
                        })
                    );
                }
            }
        }
    }
    #[test]
    fn bad_divisors_and_corrupt_descriptors_never_start() {
        for n in [0, 1, 2, 3, 5, 512, u32::MAX] {
            assert!(pack(false, true, false, n, 4095, 0).is_err())
        }
        let mut io = Model::default();
        assert!(pack(true, false, false, 16, 127, 95).is_err());
        for parameter in [0xFFFF, 0x1000, 1 << 27, 7 << 16] {
            assert!(F103
                .arm(
                    &mut io,
                    Device {
                        kind: Kind::Iwdg,
                        parameter,
                        ..D
                    }
                )
                .is_err())
        }
        assert!(io.trace.is_empty());
    }
}
