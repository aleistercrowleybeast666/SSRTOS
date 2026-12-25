//! One regular sequence at a time. Software sampling advances by one rank
//! per poll. Hardware sequence triggers always use a private DMA destination.
//! Never pulse a reset line shared with another converter.
use super::*;
use crate::{
    ip,
    native::{oversample, ADC_GROUP_REF, ADC_SHARED, ADC_TEMP, ADC_VBAT},
    silicon::{f407, g474, h743},
};

#[cfg(any(test, feature = "ip-scan-cg"))]
mod compact;

const DMA: u32 = 8;
const TRGO: u32 = 16;
const VREF: u32 = 32;
const ADEN: u32 = 1;
const ADSTART: u32 = 4;
const ADSTP: u32 = 16;
const ADRDY: u32 = 1;
const ACTIVE: u32 = ADSTART | ADSTP | 2 | 8 | 1 << 31;
const W1C: u32 = 0x1c;
const RX: usize = 1;

impl Route {
    pub fn adc_channels(&self) -> Option<u32> {
        matches!(
            self.hw.ip,
            Ip::AdcF1 | Ip::AdcF4 | Ip::AdcG4 | Ip::AdcH7 | Ip::AdcCg
        )
        .then(|| self.channel_bits())
    }
    fn channel_bits(&self) -> u32 {
        if cfg!(any(feature = "ip-adc-oversample", test)) {
            oversample::channels(self.hw.ip, &self.words)
        } else {
            self.words[1]
        }
    }
    fn accumulation(&self) -> Ss<u32> {
        if cfg!(any(feature = "ip-adc-oversample", test)) {
            oversample::cfgr2(self.hw.ip, &self.words).ok_or(SsResult::Invalid)
        } else if self.flag_adc(oversample::ENABLED) {
            Err(SsResult::Unsupported)
        } else {
            Ok(0)
        }
    }
    fn legacy_adc(&self) -> bool {
        matches!(self.hw.ip, Ip::AdcF1 | Ip::AdcF4)
    }
    fn flag_adc(&self, bit: u32) -> bool {
        self.words[5] & bit != 0
    }
    fn adc_temp(&self) -> bool {
        cfg!(any(test, feature = "ip-adc-internal")) && self.flag_adc(ADC_TEMP)
    }
    fn adc_vbat(&self) -> bool {
        cfg!(any(test, feature = "ip-adc-internal")) && self.flag_adc(ADC_VBAT)
    }
    fn legacy_reference(&self) -> bool {
        self.flag_adc(VREF) || self.adc_temp()
    }
    fn internal_paths(&self) -> u32 {
        (u32::from(self.flag_adc(VREF | ADC_GROUP_REF)) << 22)
            | (u32::from(self.adc_temp()) << 23)
            | (u32::from(self.adc_vbat()) << 24)
    }
    fn regulator_delay(&self, io: &mut impl Registers) {
        // Includes up to 120 us for the internal sensor, plus regulator margin.
        self.adc_delay(io, if self.adc_temp() { 150 } else { 30 });
    }
    fn ranks(&self) -> usize {
        self.channel_bits().count_ones() as usize
    }
    fn entry(&self, i: usize) -> u32 {
        self.words[[2, 3, 4, 0][i / 4]] >> (8 * (i % 4)) & 255
    }
    fn rank(&self, i: usize) -> u32 {
        self.entry(i) & 31
    }
    fn cycles_per_us(&self) -> u32 {
        self.words[5] >> 18 & 511
    }
    fn resolution(&self) -> u32 {
        self.words[5] >> 6 & 31
    }
    fn buffer_register(&self) -> u32 {
        if self.legacy_adc() {
            0x4c
        } else {
            0x40
        }
    }
    fn adc_delay(&self, io: &mut impl Registers, us: u32) {
        // For power-up only. Each volatile peripheral load consumes at
        // least one core cycle. Do not use the application time service.
        for _ in 0..self.cycles_per_us() * us {
            let _ = io.read(self.hw.base);
        }
    }
    fn sample_times(&self, io: &mut impl Registers) {
        let mut samples = [0u32; 2];
        for i in 0..self.ranks() {
            let ch = self.rank(i);
            let sample = self.entry(i) >> 5;
            samples[(ch / 10) as usize] |= sample << (3 * (ch % 10))
        }
        let b = self.hw.base;
        if self.legacy_adc() {
            io.write(b + 0x10, samples[0]);
            io.write(b + 0x0c, samples[1]);
        } else {
            io.write(b + 0x14, samples[0]);
            io.write(b + 0x18, samples[1]);
            if self.hw.ip == Ip::AdcH7 {
                io.write(b + 0x1c, self.channel_bits())
            }
        }
    }
    fn sequence(&self, io: &mut impl Registers, first: usize, count: usize) {
        let b = self.hw.base;
        if self.legacy_adc() {
            let mut reg = [0u32, 0, (count as u32 - 1) << 20];
            for i in 0..count {
                reg[i / 6] |= self.rank(first + i) << (5 * (i % 6))
            }
            for (i, v) in reg.into_iter().enumerate() {
                io.write(b + 0x34 - i as u32 * 4, v)
            }
        } else {
            let mut reg = [count as u32 - 1, 0, 0, 0];
            // SQ1 starts at bit 6. Subsequent registers hold 5, 5 and 2 ranks.
            for i in 0..count {
                reg[(i + 1) / 5] |= self.rank(first + i) << (6 * ((i + 1) % 5))
            }
            for (i, v) in reg.into_iter().enumerate() {
                io.write(b + 0x30 + i as u32 * 4, v)
            }
        }
    }
    fn legacy_on(&self, io: &mut impl Registers, calibrate: bool) -> Ss {
        let b = self.hw.base;
        let f1 = self.hw.ip == Ip::AdcF1;
        let cr = b + 8;
        if io.read(cr) & 1 != 0 {
            return Err(SsResult::Busy);
        }
        let base = if f1 {
            u32::from(self.legacy_reference()) << 23
        } else {
            0
        };
        io.write(cr, base | 1);
        self.adc_delay(io, if self.legacy_reference() { 25 } else { 4 });
        if f1 && calibrate {
            for action in [8, 4] {
                io.write(cr, base | action | 1);
                ip::wait(io, cr, action, 0)?;
            }
        }
        if io.read(cr) & 1 == 0 {
            return Err(SsResult::Fault);
        }
        io.write(b, 0);
        Ok(())
    }
    fn init_legacy_adc(&self, io: &mut impl Registers) -> Ss {
        let b = self.hw.base;
        let resolution = if self.hw.ip == Ip::AdcF4 {
            let ccr = f407::ADC1.base + 0x304;
            let prescale = if self.words[5] & (1 << 17) != 0 {
                self.words[5] >> 11 & 63
            } else {
                0
            };
            if prescale > 3 {
                return Err(SsResult::Invalid);
            }
            let mode = io.read(ccr);
            let need = prescale << 16;
            if mode & 31 != 0 || mode & (3 << 16) != 0 && mode & (3 << 16) != need {
                return Err(SsResult::Busy);
            }
            if mode & (3 << 16) != need {
                io.update(ccr, 3 << 16, need);
                if io.read(ccr) & (3 << 16) != need {
                    return Err(SsResult::Io);
                }
            }
            let enable =
                (u32::from(self.legacy_reference()) << 23) | (u32::from(self.adc_vbat()) << 22);
            if enable != 0 {
                // The F411 mux permits TSVREFE or VBATE, never both.
                let mask = if self.flag_adc(ADC_SHARED) {
                    3 << 22
                } else {
                    enable
                };
                if enable == 3 << 22 && self.flag_adc(ADC_SHARED) {
                    return Err(SsResult::Invalid);
                }
                io.update(ccr, mask, enable);
                if io.read(ccr) & mask != enable {
                    return Err(SsResult::Io);
                }
            }
            ((12 - self.resolution()) / 2) << 24
        } else {
            0
        };
        let scan = u32::from(self.flag_adc(DMA) && self.ranks() > 1) << 8;
        io.write(b + 4, resolution | scan);
        self.sample_times(io);
        self.legacy_on(io, true)
    }

    fn init_calibrated_adc(&self, io: &mut impl Registers, cfgr2: u32) -> Ss {
        let b = self.hw.base;
        let cr = b + 8;
        let h7 = self.hw.ip == Ip::AdcH7;
        let group = if h7 {
            if b == h743::ADC3.base {
                b
            } else {
                h743::ADC1.base
            }
        } else if b >= g474::ADC3.base {
            g474::ADC3.base
        } else {
            g474::ADC1.base
        };
        let common = group + 0x308;
        let selection = if self.words[5] & (1 << 17) != 0 {
            self.words[5] >> 11 & 63
        } else if h7 {
            3
        } else {
            2
        };
        if selection > 44 || selection > 3 && selection % 4 != 0 {
            return Err(SsResult::Invalid);
        }
        let clock = selection << 16;
        let mode = io.read(common);
        if mode & 31 != 0 || !matches!(mode & (63 << 16), 0) && mode & (63 << 16) != clock {
            return Err(SsResult::Busy);
        }
        let wanted = mode | clock | self.internal_paths();
        if wanted != mode {
            io.write(common, wanted)
        }
        if io.read(common) != wanted {
            return Err(SsResult::Io);
        }
        let boost = if h7 && io.read(0x5c00_1000) >> 16 > 0x1003 {
            1 << 8
        } else {
            0
        };
        io.update(cr, 1 << 29, 0);
        io.update(cr, if h7 { 3 << 8 } else { 0 }, 1 << 28 | boost);
        self.regulator_delay(io);
        if h7 {
            ip::wait(io, b, 1 << 12, 1 << 12)?
        }
        let clear = 1 << 30 | if h7 { 1 << 16 } else { 0 };
        io.update(cr, clear, 1 << 31);
        ip::wait(io, cr, 1 << 31, 0)?;
        for _ in 0..64 {
            let _ = io.read(common);
        }
        let res = if h7 {
            (16 - self.resolution()) / 2 << 2
        } else {
            (12 - self.resolution()) / 2 << 3
        };
        io.write(b + 12, res);
        io.write(b + 16, cfgr2);
        if io.read(b + 16) != cfgr2 {
            return Err(SsResult::Io);
        }
        self.sample_times(io);
        io.write(b, ADRDY | W1C);
        io.update(cr, 0, ADEN);
        ip::wait(io, b, ADRDY, ADRDY)
    }
    pub(crate) fn scan_init(&self, io: &mut impl Registers) -> Ss {
        let valid = match self.hw.ip {
            Ip::AdcF1 => self.resolution() == 12,
            Ip::AdcF4 | Ip::AdcG4 | Ip::AdcCg => matches!(self.resolution(), 6 | 8 | 10 | 12),
            Ip::AdcH7 => matches!(self.resolution(), 10 | 12 | 14 | 16),
            _ => false,
        };
        if !valid
            || self.flag_adc(ADC_TEMP | ADC_VBAT) && !cfg!(any(test, feature = "ip-adc-internal"))
            || !(1..=16).contains(&self.ranks())
            || !(1..=500).contains(&self.cycles_per_us())
            || self.flag_adc(TRGO) && !self.flag_adc(DMA)
        {
            return Err(SsResult::Invalid);
        }
        let mut mask = 0;
        for i in 0..self.ranks() {
            let n = self.rank(i);
            if n >= match self.hw.ip {
                Ip::AdcCg => 23,
                Ip::AdcF1 => 18,
                Ip::AdcF4 => 19,
                _ => 20,
            } {
                return Err(SsResult::Invalid);
            }
            mask |= 1 << n;
        }
        if mask != self.channel_bits() || (self.ranks()..16).any(|i| self.entry(i) != 0) {
            return Err(SsResult::Invalid);
        }
        let cfgr2 = self.accumulation()?;
        let hw = self.hw;
        ip::clock(io, hw.enable, hw.bit);
        if io.read(hw.enable) & (1 << hw.bit) == 0 {
            return Err(SsResult::Io);
        }
        if io.read(hw.base + 8) & (if self.legacy_adc() { 1 } else { ACTIVE | ADEN }) != 0 {
            return Err(SsResult::Busy);
        }
        if self.hw.ip == Ip::AdcCg {
            #[cfg(any(test, feature = "ip-scan-cg"))]
            return self.compact_init(io, cfgr2);
            #[cfg(not(any(test, feature = "ip-scan-cg")))]
            return Err(SsResult::Unsupported);
        }
        if cfg!(all(not(test), target_os = "none", feature = "ip-scan-cg")) {
            return Err(SsResult::Unsupported);
        }
        if self.legacy_adc() {
            self.init_legacy_adc(io)
        } else {
            self.init_calibrated_adc(io, cfgr2)
        }
    }

    fn scan_start(&self, io: &mut impl Registers, first: usize) -> Ss {
        if self.hw.ip == Ip::AdcCg {
            #[cfg(any(test, feature = "ip-scan-cg"))]
            return self.compact_start(io, first);
            #[cfg(not(any(test, feature = "ip-scan-cg")))]
            return Err(SsResult::Unsupported);
        }
        if cfg!(all(not(test), target_os = "none", feature = "ip-scan-cg")) {
            return Err(SsResult::Unsupported);
        }
        let b = self.hw.base;
        let dma = self.flag_adc(DMA);
        let trigger = self.flag_adc(TRGO);
        self.sequence(io, first, if dma { self.ranks() } else { 1 });
        if self.legacy_adc() {
            io.write(b, 0);
            let ctrl = if self.hw.ip == Ip::AdcF1 {
                let source = if trigger {
                    4 << 17
                } else {
                    (7 << 17) | (1 << 22)
                };
                u32::from(self.legacy_reference()) << 23 | source | (1 << 20)
            } else if trigger {
                (8 << 24) | (1 << 28)
            } else {
                1 << 30
            };
            io.write(b + 8, ctrl | 1 | u32::from(dma) << 8);
        } else {
            io.write(b, W1C);
            let edge = if trigger { 4 << 5 | 1 << 10 } else { 0 };
            io.update(b + 12, 0xfe3, edge | u32::from(dma));
            io.update(b + 8, 0, ADSTART);
        }
        Ok(())
    }
    fn scan_stop(&self, io: &mut impl Registers, aborted: bool) -> Ss {
        let b = self.hw.base;
        if self.legacy_adc() {
            if aborted || self.flag_adc(DMA) {
                // Writing ADON=1 twice can trigger an F1 conversion. Power
                // down just this converter before removing its DMA request.
                let base = u32::from(self.hw.ip == Ip::AdcF1 && self.legacy_reference()) << 23;
                io.write(b + 8, base);
                io.fence();
                ip::wait_samples::<32>(io, b + 8, 257, 0)?;
                let _ = io.read(b + 0x4c);
                io.write(b, 0);
            }
        } else {
            if io.read(b + 8) & ADSTART != 0 {
                io.update(b + 8, 0, ADSTP);
                ip::wait_samples::<64>(io, b + 8, ADSTP | ADSTART, 0)?;
            }
            let requests = if self.hw.ip == Ip::AdcCg {
                0xdc3
            } else {
                0xfe3
            };
            io.update(b + 12, requests, 0);
            if io.read(b + 12) & requests != 0 {
                return Err(SsResult::Fault);
            }
            if aborted {
                let _ = io.read(b + 0x40);
            }
            io.write(b, W1C);
        }
        io.fence();
        Ok(())
    }
}

impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn begin_scan(&mut self, p: &Route, op: Transfer) -> Ss {
        let cr = self.io.read(self.base + 8);
        if p.legacy_adc() {
            if cr & 1 == 0 {
                p.legacy_on(&mut self.io, false)?
            } else if cr & 256 != 0 || self.io.read(self.base) & 0x12 == 16 {
                return Err(SsResult::Busy);
            }
        } else if cr & (ACTIVE | ADEN) != ADEN {
            return Err(SsResult::Busy);
        }
        if p.flag_adc(DMA) {
            #[cfg(not(any(test, feature = "ip-burst")))]
            {
                let _ = op;
                return Err(SsResult::Unsupported);
            }
            #[cfg(any(test, feature = "ip-burst"))]
            {
                let row = self
                    .burst
                    .plans
                    .iter()
                    .find(|r| u16::from(r[0]) == op.device)
                    .ok_or(SsResult::Unsupported)?;
                if self.burst.active()
                    || u16::from(row[1]) != op.owner
                    || row[2] != 0
                    || row[4] == 0
                {
                    return Err(SsResult::Denied);
                }
                self.phase = Phase::Start;
                self.burst.bound = Some(row);
                self.prepare_dma(RX, p.buffer_register(), 2, self.rx_len)?;
            }
        }
        p.scan_start(&mut self.io, 0)?;
        self.phase = Phase::Receive;
        Ok(())
    }
    pub(super) fn step_scan(&mut self, p: &Route) -> Ss<bool> {
        if self.phase != Phase::Receive {
            return Err(SsResult::State);
        }
        let b = p.hw.base;
        let status = self.io.read(b);
        let over = match p.hw.ip {
            Ip::AdcF1 => 0,
            Ip::AdcF4 => 32,
            _ => 16,
        };
        if status & over != 0 {
            return Err(SsResult::Overflow);
        }
        if p.flag_adc(DMA) {
            #[cfg(not(any(test, feature = "ip-burst")))]
            return Err(SsResult::Unsupported);
            #[cfg(any(test, feature = "ip-burst"))]
            {
                if !self.burst.complete(&mut self.io, RX)? {
                    return Ok(false);
                }
                if !p.legacy_adc() && status & 8 == 0 {
                    return Ok(false);
                }
                p.scan_stop(&mut self.io, false)?;
                if self.burst.release(&mut self.io, true)? != 0 {
                    return Err(SsResult::Io);
                }
                let memory = self.burst.buffer(&self.io, RX)?;
                for i in 0..self.rx_len {
                    self.data[i] = self.io.read_byte(memory + i as u32)
                }
                self.received = self.rx_len;
                self.end_dma();
                return Ok(true);
            }
        }
        let ready = if p.legacy_adc() { 2 } else { 4 };
        if status & ready == 0 {
            return Ok(false);
        }
        let sample = self.io.read(b + p.buffer_register()) as u16;
        self.data[self.received..self.received + 2].copy_from_slice(&sample.to_le_bytes());
        self.received += 2;
        self.io.write(b, if p.legacy_adc() { 0 } else { W1C });
        if self.received == self.rx_len {
            self.phase = Phase::Idle;
            return Ok(true);
        }
        p.scan_start(&mut self.io, self.received / 2)?;
        Ok(false)
    }
    pub(super) fn abort_scan(&mut self, p: &Route) -> Ss {
        if self.phase == Phase::Idle {
            return Ok(());
        }
        let halted = p.scan_stop(&mut self.io, true);
        #[cfg(any(test, feature = "ip-burst"))]
        if self.burst.active() {
            let quiet = self.burst.release(&mut self.io, false);
            halted?;
            quiet?;
            self.end_dma();
        }
        halted?;
        self.phase = Phase::Idle;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        model::{Model, D},
        silicon::{f103, Instance},
    };
    fn plan(hw: Instance, ranks: &[u32], flags: u32) -> Route {
        let mut words = [0, 0, 0, 0, 0, flags | 12 << 6 | 16 << 18];
        for (i, &ch) in ranks.iter().enumerate() {
            words[1] |= 1 << ch;
            words[[2, 3, 4, 0][i / 4]] |= (ch | (flags & 7) << 5) << (8 * (i % 4));
        }
        Route { hw, words }
    }
    fn compact_init(p: &Route, io: &mut Model) {
        let b = p.hw.base;
        io.w1c.insert(b, b);
        io.sequence.insert(b + 8, [0, 1 << 31, 0, 0].into());
        io.sequence.insert(
            b,
            core::iter::repeat_n(0, if p.adc_temp() { 150 * 16 } else { 30 * 16 })
                .chain([1 << 11])
                .chain(core::iter::repeat_n(0, 2 * 16))
                .chain([1 << 13, ADRDY])
                .collect(),
        );
        p.init(io).unwrap();
        assert!(io.sequence[&b].is_empty());
        assert_eq!(io.read(b + 8), 1 << 28 | ADEN);
        assert_eq!(io.read(b + 12) & 3, 0);
        assert_eq!(
            io.read(b + 0x308) & (1 << 22),
            u32::from(p.flag_adc(VREF)) << 22
        );
    }
    #[test]
    fn compact_software_channel_changes_require_acknowledgement() {
        let mut p = plan(crate::silicon::c071::ADC1, &[22, 3, 10], VREF | 7);
        p.words[2] &= !(7 << 13);
        let b = p.hw.base;
        let devices = [Device {
            kind: Kind::Route(0),
            ..D
        }];
        let mut c = Controller::new(Host::Routed, Model::default(), &devices)
            .with_routes(core::slice::from_ref(&p));
        compact_init(&p, &mut c.io);
        assert_eq!(c.io.read(b + 16), 1 << 30 | 1 << 29);
        c.io.sequence.insert(b, [1 << 13].into());
        c.start(request(3), &[]).unwrap();
        for (i, ch) in [22, 3, 10].into_iter().enumerate() {
            assert_eq!(c.io.read(b + 0x28), 1 << ch);
            assert_eq!(c.io.read(b + 0x14), if i == 1 { 0 } else { 0x77 });
            c.io.write(b + 8, 1 << 28 | ADEN);
            c.io.write(b + 0x40, ch + 0x100);
            c.io.map.insert(b, 12);
            if i < 2 {
                c.io.sequence.insert(b, [12, 1 << 13].into());
                assert_eq!(c.step(), Ok(None));
            }
        }
        assert_eq!(c.step(), Ok(Some(&[22, 1, 3, 1, 10, 1][..])));
        // No acknowledgement on reselecting the first channel. The driver
        // must never strobe ADSTART just because CHSELR readback matches.
        assert_eq!(c.start(request(3), &[]), Err(SsResult::Timeout));
        assert_eq!(c.io.read(b + 8) & 4, 0);
    }
    #[test]
    fn compact_without_calibration_completion_never_arms_a_request() {
        let p = plan(crate::silicon::c031::ADC1, &[2, 3], DMA | 3);
        let b = p.hw.base;
        let mut m = Model::default();
        m.w1c.insert(b, b);
        assert_eq!(p.init(&mut m), Err(SsResult::Timeout));
        assert_eq!(m.read(b + 8) & (ADSTART | ADEN), 0);
        assert_eq!(m.read(b + 12) & 3, 0);
        assert_eq!(p.init(&mut m), Err(SsResult::Busy));
    }
    #[test]
    fn compact_dma_trgo_stops_before_releasing_and_reuses_sequence() {
        use crate::silicon::g071;
        let p = plan(
            g071::ADC1,
            &[3, 1, 13],
            VREF | DMA | TRGO | 7 | 1 << 17 | 8 << 11,
        );
        let b = p.hw.base;
        let devices = [Device {
            kind: Kind::Route(0),
            dma: true,
            ..D
        }];
        let mut c = Controller::new(Host::Routed, Model::default(), &devices)
            .with_routes(core::slice::from_ref(&p))
            .with_dma(burst::G071, &[[0, 1, 0, 0, 1, 5, 255, 0]]);
        compact_init(&p, &mut c.io);
        assert_eq!(c.io.read(b + 16), 1 << 29);
        assert_eq!(c.io.read(b + 0x308), 1 << 22 | 2 << 18);
        assert_eq!(c.io.read(b + 0x28), 0xfd13);
        c.io.w1c.insert(g071::DMA1 + 4, g071::DMA1);
        c.start(request(3), &[]).unwrap();
        assert_eq!(c.io.read(b + 12), 1 << 21 | 3 << 6 | 1 << 10 | 1);
        assert_eq!(c.io.read(g071::DMAMUX1), 5);
        assert_eq!(c.abort(), Err(SsResult::Timeout));
        assert!(c.burst.active());
        c.io.write(b + 8, 1 << 28 | ADEN);
        c.abort().unwrap();
        assert_eq!(c.io.read(b + 12), 1 << 21);
        assert!(!c.burst.active());
        c.start(request(3), &[]).unwrap();
        c.io.write(g071::DMA1, 2);
        c.io.write(g071::DMA1 + 12, 0);
        assert_eq!(c.step(), Ok(None));
        c.io.write(b + 8, 1 << 28 | ADEN);
        c.io.map.insert(b, 8);
        c.io.write_byte(0x2400_0003, 9);
        assert_eq!(c.step(), Ok(Some(&[0, 0, 0, 9, 0, 0][..])));
        assert_eq!(c.io.read(g071::DMAMUX1), 0);
        assert_eq!(c.io.trace.iter().filter(|(a, _)| *a == b + 0x28).count(), 1);
    }
    #[test]
    fn hardware_accumulation_programs_only_the_requested_controller() {
        use crate::silicon::c031;
        let mut small = plan(c031::ADC1, &[22, 10], VREF | DMA | TRGO | 7);
        assert!(oversample::Accumulation {
            ratio: 64,
            shift: 4
        }
        .try_pack(false, &mut small.words));
        let mut io = Model::default();
        compact_init(&small, &mut io);
        assert_eq!(small.adc_channels(), Some(1 << 22 | 1 << 10));
        assert_eq!(small.ranks(), 2);
        assert_eq!(io.read(small.hw.base + 16), 3 << 29 | 1 | 5 << 2 | 4 << 5);
        for hw in [g474::ADC1, h743::ADC3] {
            let h7 = hw.ip == Ip::AdcH7;
            let b = hw.base;
            let mut p = plan(hw, &[17, 3], DMA | TRGO | 6);
            let ratio = if h7 { 777 } else { 256 };
            let shift = if h7 { 10 } else { 5 };
            assert!(oversample::Accumulation { ratio, shift }.try_pack(h7, &mut p.words));
            let cfg = 1 | (shift << 5) | if h7 { 776 << 16 } else { 7 << 2 };
            for fail in [false, true] {
                let mut io = Model::default();
                io.w1c.insert(b, b);
                io.sequence.insert(b + 8, [0, 0, 0, 0, 1 << 31, 0].into());
                io.sequence.insert(
                    b,
                    core::iter::repeat_n(0, 30 * 16)
                        .chain([1 << 12, ADRDY])
                        .collect(),
                );
                if fail {
                    io.sequence.insert(b + 16, [0].into());
                    assert_eq!(p.init(&mut io), Err(SsResult::Io));
                    assert_eq!(io.read(b + 8) & ADEN, 0);
                } else {
                    p.init(&mut io).unwrap();
                    assert_eq!(io.read(b + 16), cfg);
                    if h7 {
                        assert_eq!(io.read(b + 0x1c), 1 << 17 | 1 << 3);
                    }
                    assert_eq!(p.adc_channels(), Some(1 << 17 | 1 << 3));
                    assert_eq!(p.ranks(), 2);
                }
            }
        }
    }
    #[test]
    fn f4_internal_inputs_and_mutually_exclusive_mux() {
        let mut io = Model::default();
        let ccr = f407::ADC1.base + 0x304;
        let mut p = plan(
            f407::ADC1,
            &[16, 17, 18, 3],
            ADC_TEMP | ADC_VBAT | VREF | DMA | 7,
        );
        p.words[2] &= !(7 << 29);
        p.init(&mut io).unwrap();
        assert_eq!(io.read(ccr), 3 << 22);
        assert_eq!(io.read(p.hw.base + 0x10), 0);
        assert_eq!(io.read(p.hw.base + 12), 0x1ff << 18);
        for (before, flag, after) in [(1 << 23, ADC_VBAT, 1 << 22), (1 << 22, ADC_TEMP, 1 << 23)] {
            let mut m = Model::default();
            m.write(ccr, before | 1 << 13);
            let p = plan(f407::ADC1, &[18], ADC_SHARED | flag | 7);
            p.init(&mut m).unwrap();
            assert_eq!(m.read(ccr), after | 1 << 13);
        }
        let p = plan(f407::ADC1, &[18], ADC_SHARED | ADC_TEMP | ADC_VBAT | 7);
        assert_eq!(p.init(&mut Model::default()), Err(SsResult::Invalid));
    }
    #[test]
    fn internal_path_startup_preserves_reserved_bits_and_rank_mask() {
        use crate::silicon::{c031, g071};
        for (hw, ch, flags, enable) in [
            (c031::ADC1, 9, ADC_TEMP, 1 << 23),
            (g071::ADC1, 12, ADC_TEMP, 1 << 23),
            (g071::ADC1, 14, ADC_VBAT, 1 << 24),
        ] {
            let p = plan(hw, &[ch], flags | 7);
            let mut io = Model::default();
            io.write(hw.base + 0x308, 1 << 30);
            compact_init(&p, &mut io);
            assert_eq!(io.read(hw.base + 0x308), 1 << 30 | enable);
            assert_eq!(p.adc_channels(), Some(1 << ch));
        }
        let p = plan(g474::ADC3, &[2], ADC_GROUP_REF | ADC_TEMP | ADC_VBAT | 7);
        assert_eq!(p.internal_paths(), 7 << 22);
        assert_eq!(p.adc_channels(), Some(4));
    }
    #[test]
    fn all_sixteen_ranks_have_independent_sample_codes() {
        let ranks: [u32; 16] = core::array::from_fn(|i| 15 - i as u32);
        let mut route = plan(f407::ADC1, &ranks, DMA);
        for i in 0..16 {
            route.words[[2, 3, 4, 0][i / 4]] |= ((i as u32) & 7) << (8 * (i % 4) + 5);
        }
        let mut io = Model::default();
        route.sample_times(&mut io);
        for (i, &ch) in ranks.iter().enumerate() {
            let reg = route.hw.base + if ch < 10 { 0x10 } else { 0xc };
            assert_eq!(route.rank(i), ch);
            assert_eq!(io.read(reg) >> (3 * (ch % 10)) & 7, (i as u32) & 7)
        }
        assert_eq!(route.cycles_per_us(), 16);
        assert_eq!(route.words[1], 65535)
    }
    fn request(count: usize) -> Transfer {
        Transfer {
            bus: Bus::Adc,
            owner: 1,
            thread: 0,
            device: 0,
            endpoint: 0,
            receive: count * 2,
            timeout: 25,
        }
    }
    #[test]
    fn sequence_boundaries_in_all_four_sqr_registers() {
        let ranks = [4, 2, 8, 1, 3, 12, 6, 7, 5, 0, 9, 11, 10, 14, 15, 13];
        for hw in [f103::ADC1, f407::ADC3, g474::ADC2, h743::ADC1] {
            let p = plan(hw, &ranks, DMA);
            let b = hw.base;
            let mut m = Model::default();
            p.sequence(&mut m, 0, 16);
            if p.legacy_adc() {
                assert_eq!(
                    m.read(b + 0x2c),
                    15 << 20 | 13 << 15 | 15 << 10 | 14 << 5 | 10
                );
                assert_eq!(m.read(b + 0x30) & 31, 6);
                assert_eq!(m.read(b + 0x34) >> 25, 12);
            } else {
                assert_eq!(m.read(b + 0x30) & 63, 15);
                assert_eq!(m.read(b + 0x34) & 31, 3);
                assert_eq!(m.read(b + 0x38) & 31, 0);
                assert_eq!(m.read(b + 0x3c), 15 | 13 << 6);
            }
            assert_eq!(p.reset(&mut m), Err(SsResult::Unsupported));
        }
    }
    #[test]
    fn non_dma_scan_preserves_pin_order_and_discards_overruns() {
        let mut p = plan(f407::ADC1, &[13, 1, 17], VREF | 2);
        p.words[2] |= 7 << 21;
        let b = p.hw.base;
        let devices = [Device {
            kind: Kind::Route(0),
            ..D
        }];
        let mut c = Controller::new(Host::Routed, Model::default(), &devices)
            .with_routes(core::slice::from_ref(&p));
        p.init(&mut c.io).unwrap();
        assert_eq!(c.io.read(b + 12) >> 21 & 7, 7);
        assert_eq!(c.io.read(b + 12) >> 9 & 7, 2);
        c.start(request(3), &[]).unwrap();
        for (i, ch) in [13, 1, 17].into_iter().enumerate() {
            assert_eq!(c.io.read(b + 0x34), ch);
            assert_eq!(c.step(), Ok(None));
            c.io.write(b + 0x4c, 0x120 + ch);
            c.io.write(b, 2);
            if i < 2 {
                assert_eq!(c.step(), Ok(None))
            }
        }
        assert_eq!(c.step(), Ok(Some(&[45, 1, 33, 1, 49, 1][..])));
        c.start(request(3), &[]).unwrap();
        c.io.write(b, 0x22);
        assert_eq!(c.step(), Err(SsResult::Overflow));
        c.abort().unwrap();
        assert_eq!(c.io.read(b + 8) & 1, 0);
        c.start(request(3), &[]).unwrap();
        assert_eq!(c.io.read(b + 0x34), 13);
    }
    #[test]
    fn hardware_trigger_follows_dma_enable_and_delivers_only_after_eos() {
        let p = plan(g474::ADC1, &[1, 2, 18], VREF | DMA | TRGO | 7);
        let b = p.hw.base;
        let devices = [Device {
            kind: Kind::Route(0),
            dma: true,
            ..D
        }];
        let mut c = Controller::new(Host::Routed, Model::default(), &devices)
            .with_routes(core::slice::from_ref(&p))
            .with_dma(burst::G474, &[[0, 1, 0, 0, 1, 5, 255, 0]]);
        let io = &mut c.io;
        io.write(b + 8, ADEN);
        io.w1c.insert(b, b);
        io.w1c.insert(g474::DMA1 + 4, g474::DMA1);
        c.start(request(3), &[]).unwrap();
        let ch = g474::DMA1 + 8;
        assert_eq!(c.io.read(ch + 4), 3);
        assert_eq!(c.io.read(ch + 8), b + 0x40);
        assert_eq!(c.io.read(b + 12), 1 | 4 << 5 | 1 << 10);
        assert_eq!(c.io.read(b + 0x30), 2 | 1 << 6 | 2 << 12 | 18 << 18);
        let trace = &c.io.trace;
        assert!(
            trace
                .iter()
                .position(|&(a, v)| a == ch && v & 1 != 0)
                .unwrap()
                < trace
                    .iter()
                    .position(|&(a, v)| a == b + 8 && v & 4 != 0)
                    .unwrap()
        );
        c.io.write(g474::DMA1, 2);
        c.io.write(ch + 4, 0);
        assert_eq!(c.step(), Ok(None));
        c.io.map.insert(b, 8);
        c.io.write(b + 8, 1);
        c.io.write_byte(0x2400_0005, 15);
        assert_eq!(c.step(), Ok(Some(&[0, 0, 0, 0, 0, 15][..])));
        assert_eq!(c.io.read(g474::DMAMUX1), 0);
        assert_eq!(c.io.read(b + 12) & 0xfe3, 0);
        c.start(request(3), &[]).unwrap();
        assert_eq!(c.abort(), Err(SsResult::Timeout));
        assert!(c.burst.active());
        c.io.write(b + 8, 1);
        c.abort().unwrap();
        assert!(!c.burst.active());
    }
    #[test]
    fn calibration_and_common_clock_failures_leave_other_instances_alone() {
        let mut io = Model::default();
        let p = plan(h743::ADC2, &[5, 17], DMA);
        let ccr = h743::ADC1.base + 0x308;
        io.write(ccr, 1 << 16);
        assert_eq!(p.init(&mut io), Err(SsResult::Busy));
        assert_eq!(io.read(ccr), 1 << 16);
        io.write(ccr, 0);
        assert_eq!(p.init(&mut io), Err(SsResult::Timeout));
        assert_eq!(io.read(p.hw.base + 8) & 1, 0);
        assert!(!io.trace.iter().any(|&(a, _)| a == p.hw.reset));
        assert_eq!(
            plan(g474::ADC1, &[1, 1], DMA).init(&mut io),
            Err(SsResult::Invalid)
        );
    }
}
