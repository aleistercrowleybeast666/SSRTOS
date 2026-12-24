//! STM32C0/G0 ADC1. Stop, W1C and channel transfer acknowledgement are
//! local to the device. The DMA engine never sees the calibration word.
use super::*;
use crate::native::compact_adc::{sequence, CompactSequence};

const CCRDY: u32 = 1 << 13;
const EOCAL: u32 = 1 << 11;
const ENABLE_REGULATOR: u32 = 1 << 28;
const ADCAL: u32 = 1 << 31;
const LOW_TRIGGER_RATE: u32 = 1 << 29;
const TRIGGER_AND_DMA: u32 = 3 << 10 | 7 << 6 | 3;

impl Route {
    fn compact_plan(&self, first: usize) -> Ss<CompactSequence> {
        let mut ranks = [0u8; 16];
        let count = if self.flag_adc(DMA) { self.ranks() } else { 1 };
        if count == 0 || count > 16 || first + count > self.ranks() {
            return Err(SsResult::Invalid);
        }
        for (i, rank) in ranks[..count].iter_mut().enumerate() {
            *rank = self.entry(first + i) as u8;
        }
        sequence(&ranks[..count]).map_err(|_| SsResult::Invalid)
    }
    fn set_channels(&self, io: &mut impl Registers, plan: CompactSequence) -> Ss {
        let b = self.hw.base;
        ip::wait_samples::<128>(io, b + 8, ACTIVE, 0)?;
        io.write(b + 0x14, plan.smpr);
        io.write(b, CCRDY);
        io.write(b + 0x28, plan.chselr);
        ip::wait_samples::<256>(io, b, CCRDY, CCRDY)?;
        io.write(b, CCRDY);
        if io.read(b + 0x28) != plan.chselr || io.read(b + 0x14) != plan.smpr {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    pub(super) fn compact_init(&self, io: &mut impl Registers, cfgr2: u32) -> Ss {
        let plan = self.compact_plan(0)?;
        let b = self.hw.base;
        let clock = if self.flag_adc(1 << 17) {
            self.words[5] >> 11 & 63
        } else {
            1
        };
        if clock > 44 || clock > 3 && clock & 3 != 0 {
            return Err(SsResult::Invalid);
        }
        let common = self.internal_paths() | (clock >> 2) << 18;
        // Bit 24 is reserved on C0. Do not touch it on a temperature-only route.
        let mask = (0x1f << 18) | self.internal_paths();
        io.write(b + 4, 0);
        io.write(b + 12, 0); // DMA off while self-calibrating.
        io.update(b + 0x308, mask, common);
        let mode = (clock & 3) << 30 | LOW_TRIGGER_RATE | cfgr2;
        io.write(b + 16, mode);
        if io.read(b + 0x308) & mask != common
            || io.read(b + 16) != mode
            || io.read(b + 12) & 3 != 0
        {
            return Err(SsResult::Io);
        }
        io.write(b + 8, ENABLE_REGULATOR);
        self.regulator_delay(io);
        io.write(b, EOCAL);
        io.write(b + 8, ENABLE_REGULATOR | ADCAL);
        ip::wait(io, b + 8, ADCAL, 0)?;
        ip::wait(io, b, EOCAL, EOCAL)?;
        let _ = io.read(b + 0x40);
        io.write(b, EOCAL | W1C);
        self.adc_delay(io, 2);
        let cfg = plan.cfgr1 | ((12 - self.resolution()) / 2) << 3;
        io.write(b + 12, cfg);
        if io.read(b + 12) != cfg {
            return Err(SsResult::Io);
        }
        self.set_channels(io, plan)?;
        io.write(b, ADRDY | W1C);
        io.write(b + 8, ENABLE_REGULATOR | ADEN);
        ip::wait(io, b, ADRDY, ADRDY)
    }
    pub(super) fn compact_start(&self, io: &mut impl Registers, first: usize) -> Ss {
        let b = self.hw.base;
        // DMA and single conversions use the sequence transferred before ADEN.
        // Software multi-rank mode resets to the first channel for every request.
        if !self.flag_adc(DMA) && self.ranks() > 1 {
            self.set_channels(io, self.compact_plan(first)?)?;
        }
        let edge = if self.flag_adc(TRGO) {
            3 << 6 | 1 << 10
        } else {
            0
        };
        let cfg = edge | u32::from(self.flag_adc(DMA));
        io.write(b, W1C);
        io.update(b + 12, TRIGGER_AND_DMA, cfg);
        if io.read(b + 12) & TRIGGER_AND_DMA != cfg {
            return Err(SsResult::Io);
        }
        io.update(b + 8, 0, ADSTART);
        Ok(())
    }
}
