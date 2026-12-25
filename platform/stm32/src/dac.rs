//! Synchronous right-aligned DAC. The hardware latch persists after the
//! call. There is no DMA, timer owner, ISR or deferred application pointer.
use crate::{
    native::Route,
    silicon::{
        self,
        layout::dac_f4::{DHR12R1, DHR12R2, DHR12RD},
        layout::dac_g4::MCR,
        Ip,
    },
    Registers,
};
use ss_core::{Ss, SsResult};
use ss_driver::{Operation, Request};

const ENABLE: u32 = 0x0001_0001;
#[cfg(test)]
const CODES: u32 = 0x0fff_0fff;
impl Route {
    pub fn is_dac(&self) -> bool {
        matches!(self.hw.ip, Ip::DacF4 | Ip::DacG4 | Ip::DacH7)
    }
    fn dac_config(&self) -> Ss<(u32, u32)> {
        let [hz, active, modes, hf, initial, restore] = self.words;
        let restricted = self.hw == silicon::g474::DAC2;
        if !self.is_dac()
            || !(1..=3).contains(&active)
            || restricted && active != 1
            || hz == 0
            || restore > 1
        {
            return Err(SsResult::Invalid);
        }
        let enable = (active & 1) | ((active & 2) << 15);
        if initial & !(enable * 4095) != 0 || modes & !(enable * 3) != 0 {
            return Err(SsResult::Invalid);
        }
        let g4 = self.hw.ip == Ip::DacG4;
        let expected = if g4 {
            u32::from(hz > 80_000_000) + u32::from(hz > 160_000_000)
        } else {
            0
        };
        if hf != expected
            || (self.hw.ip == Ip::DacF4 && modes & ENABLE != 0)
            || ((self.hw == silicon::g474::DAC3 || self.hw == silicon::g474::DAC4)
                && modes != enable * 3)
        {
            return Err(SsResult::Invalid);
        }
        if self.hw.ip == Ip::DacF4 {
            Ok((enable | modes, 0))
        } else {
            Ok((enable, modes | (hf << 14)))
        }
    }
    pub(crate) fn dac_init(&self, io: &mut impl Registers) -> Ss {
        let (control, mode) = self.dac_config()?;
        self.reset(io)?;
        let b = self.hw.base;
        if io.read(b) & ENABLE != 0 {
            return Err(SsResult::State);
        }
        if self.hw.ip != Ip::DacF4 {
            io.write(b + MCR, mode);
            if io.read(b + MCR) & 0x0007_c007 != mode {
                return Err(SsResult::Io);
            }
        }
        self.dac_load(io, self.words[4])?;
        io.write(b, control);
        io.fence();
        self.dac_enabled(io, control)
    }
    fn dac_enabled(&self, io: &mut impl Registers, control: u32) -> Ss {
        let read = io.read(self.hw.base);
        // No external trigger, DMA or waveform mode may consume data.
        if read != control {
            return Err(SsResult::State);
        }
        Ok(())
    }
    fn dac_load(&self, io: &mut impl Registers, value: u32) -> Ss {
        let (offset, word) = match self.words[1] {
            1 => (DHR12R1, value),
            2 => (DHR12R2, value >> 16),
            3 => (DHR12RD, value),
            _ => return Err(SsResult::Invalid),
        };
        io.write(self.hw.base + offset, word);
        Ok(())
    }
    pub(crate) fn dac_transfer(&self, io: &mut impl Registers, r: Request) -> Ss<u32> {
        let bit = match r.endpoint {
            1 => 1,
            2 => 2,
            _ => return Err(SsResult::Invalid),
        };
        if r.op != Operation::Dac || self.words[1] & bit == 0 || r.value > 4095 {
            return Err(SsResult::Invalid);
        }
        let (control, _) = self.dac_config()?;
        self.dac_enabled(io, control)?;
        io.write(
            self.hw.base + if bit == 1 { DHR12R1 } else { DHR12R2 },
            r.value,
        );
        Ok(0)
    }
    /// Caller checks both channel write grants before one atomic bus write.
    pub fn dac_pair(&self, io: &mut impl Registers, first: u32, second: u32) -> Ss {
        if self.words[1] != 3 || first > 4095 || second > 4095 {
            return Err(SsResult::Invalid);
        }
        let (control, _) = self.dac_config()?;
        self.dac_enabled(io, control)?;
        self.dac_load(io, first | second << 16)
    }
    /// Only the exclusive owner's app stop hook may request restoration.
    pub fn dac_restore(&self, io: &mut impl Registers) -> Ss {
        let (control, _) = self.dac_config()?;
        if self.words[5] == 0 {
            return Ok(());
        }
        self.dac_enabled(io, control)?;
        self.dac_load(io, self.words[4])?;
        io.fence();
        let b = self.hw.base;
        for (bit, reg, shift) in [(1, DHR12R1, 0), (2, DHR12R2, 16)] {
            if self.words[1] & bit != 0
                && io.read(b + reg) & 4095 != (self.words[4] >> shift) & 4095
            {
                return Err(SsResult::Io);
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{req, Model};
    #[test]
    fn selected_channels_and_atomic_pair() {
        for hw in [
            silicon::f407::DAC,
            silicon::g071::DAC1,
            silicon::g474::DAC1,
            silicon::h743::DAC1,
        ] {
            let mut io = Model::default();
            let hf = if hw.ip == Ip::DacG4 { 2 } else { 0 };
            let route = Route {
                hw,
                words: [170_000_000, 3, 2, hf, CODES, 0],
            };
            route.init(&mut io).unwrap();
            let b = hw.base;
            assert_eq!(io.map[&(b + DHR12RD)], CODES);
            if hw.ip == Ip::DacF4 {
                assert_eq!(io.map[&b], ENABLE | 2);
                assert!(!io.map.contains_key(&(b + MCR)))
            } else {
                assert_eq!(io.map[&(b + MCR)], hf << 14 | 2)
            }
            let n = io.writes;
            assert!(route.dac_pair(&mut io, 4096, 4).is_err());
            assert!(route
                .transfer(&mut io, req(Operation::Dac, 1, 4096))
                .is_err());
            assert!(route
                .transfer(&mut io, req(Operation::Timer, 1, 1))
                .is_err());
            assert_eq!(io.writes, n);
            route.dac_pair(&mut io, 7, 650).unwrap();
            assert_eq!(io.writes, n + 1);
            assert_eq!(io.map[&(b + DHR12RD)], 650 << 16 | 7);
            route
                .transfer(&mut io, req(Operation::Dac, 2, 4095))
                .unwrap();
            assert_eq!(io.map[&(b + DHR12R2)], 4095);
            io.map.insert(b, 0);
            assert_eq!(route.dac_pair(&mut io, 1, 2), Err(SsResult::State));
        }
    }
    #[test]
    fn restore_one_channel_does_not_write_its_peer() {
        let hw = silicon::g474::DAC3;
        let mut io = Model::default();
        let mut r = Route {
            hw,
            words: [16_000_000, 2, 0, 0, 42 << 16, 1],
        };
        assert_eq!(r.init(&mut io), Err(SsResult::Invalid));
        assert_eq!(io.writes, 0);
        r.words[2] = 3 << 16;
        r.init(&mut io).unwrap();
        assert!(r.transfer(&mut io, req(Operation::Dac, 1, 1)).is_err());
        assert!(r.dac_pair(&mut io, 1, 1).is_err());
        r.transfer(&mut io, req(Operation::Dac, 2, 7)).unwrap();
        r.dac_restore(&mut io).unwrap();
        assert_eq!(io.map[&(hw.base + DHR12R2)], 42);
        assert!(!io.map.contains_key(&(hw.base + DHR12R1)));
        r.hw = silicon::g474::DAC2;
        assert_eq!(r.init(&mut io), Err(SsResult::Invalid));
    }
}
