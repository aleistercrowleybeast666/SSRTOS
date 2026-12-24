//! General and advanced TIM IP. No implicit starts, trigger interrupts or
//! DMA requests. The host plan describes a single owner for all channels.
use super::{ip, native::Route, silicon::Ip, Registers};
use ss_core::{Ss, SsResult};
use ss_driver::{Operation, Request, TimerCommand};

pub const ADVANCED: u32 = 1;
pub const ENCODER: u32 = 2;
pub const ONE_PULSE: u32 = 4;
pub const TRGO: u32 = 8;
/// Only active when at least one timer uses per-channel options. Legacy
/// descriptors use the common ICxF and leave the high halves untouched.
pub const CHANNELS: u32 = 1 << 29;
const EXT: bool = cfg!(any(
    test,
    feature = "ip-timer-channels",
    not(feature = "fixed-ip")
));
const CEN: u32 = 1;
const OPM: u32 = 8;
const ARPE: u32 = 128;
const DIER: u32 = 0xc;
const SR: u32 = 0x10;
const EGR: u32 = 0x14;
const CCMR1: u32 = 0x18;
const CCER: u32 = 0x20;
const CNT: u32 = 0x24;
const PSC: u32 = 0x28;
const ARR: u32 = 0x2c;
const CCR1: u32 = 0x34;
const BDTR: u32 = 0x44;
const RCR: u32 = 0x30;
const MOE: u32 = 1 << 15;

impl Route {
    fn flag(&self, f: u32) -> bool {
        self.words[4] & f != 0
    }
    fn inputs(&self) -> u32 {
        if self.flag(ENCODER) {
            3
        } else {
            (self.words[3] >> 8) & 15
        }
    }
    fn outputs(&self) -> u32 {
        let w = self.words[3];
        (w | (w >> 4)) & 15
    }
    fn channels(&self) -> u32 {
        match self.words[5] >> 20 & 3 {
            0 => 4,
            n => n - 1,
        }
    }
    fn clock_mode(&self) -> u32 {
        let ckd = (self.words[4] >> 24) & 3;
        let mode = (self.words[4] >> 26) & 7;
        let bits = match mode {
            1 => 1 << 4,
            2..=4 => (mode - 1) << 5,
            _ => 0,
        };
        (ckd << 8) | bits
    }
    fn fourth_pair(&self) -> bool {
        // Only G4 has CC4NE among the current ports. Match the full gate
        // and instance identity. Bus addresses repeat across families.
        use super::silicon::g474;
        self.hw == g474::TIM1 || self.hw == g474::TIM8 || self.hw == g474::TIM20
    }
    fn pwm2_mask(&self) -> u32 {
        if EXT && self.flag(CHANNELS) && !self.flag(ENCODER) {
            self.words[5] >> 16 & 15
        } else {
            0
        }
    }
    fn capture_mode(&self, i: u32) -> u32 {
        if EXT && self.flag(CHANNELS) {
            let filter = (self.words[3] >> (16 + i * 4)) & 15;
            let divider = (self.words[5] >> (24 + i * 2)) & 3;
            let input = 1 + ((self.words[4] >> (8 + i)) & 1);
            return input | divider << 2 | filter << 4;
        }
        1 | ((self.words[4] >> 8 & 15) << 4)
    }
    fn gate_mask(&self) -> u32 {
        let mut mask = 0;
        let n = self.words[3] >> 12 & 15;
        let falling = (self.words[4] >> 4 | self.words[5] >> 8) & 15;
        let opposite = self.words[5] >> 12 & 15;
        for k in 0..4 {
            let bit = 1 << k;
            if (self.inputs() | self.outputs()) & bit != 0 {
                mask |= 1 << (4 * k)
            }
            if EXT && self.flag(CHANNELS) && self.words[4] & (bit << 12) != 0 {
                // CCxP and CCxNP together, never the complementary output enable.
                mask |= 10 << (4 * k)
            }
            if falling & bit != 0 {
                mask |= 2 << (4 * k)
            }
            if n & bit != 0 {
                mask |= (4 | u32::from(opposite & bit != 0) << 3) << (4 * k)
            }
        }
        mask
    }
    fn channel_mode(&self, i: u32) -> u32 {
        let bit = 1 << i;
        if self.inputs() & bit != 0 {
            if EXT {
                self.capture_mode(i)
            } else {
                1 | ((self.words[4] >> 8 & 15) << 4)
            }
        } else if self.words[3] & bit != 0 {
            if self.flag(ONE_PULSE) || EXT && (self.pwm2_mask() & bit) != 0 {
                0x78
            } else {
                0x68
            }
        } else if self.outputs() & bit != 0 {
            0x38
        }
        // toggle, CCR shadow
        else {
            0
        }
    }
    fn latch_timer(&self, io: &mut impl Registers) -> Ss {
        let b = self.hw.base;
        io.write(b + SR, 0);
        // During a software update, use the stopped counter enable as
        // TRGO. MMS=0 would itself propagate UG to an armed converter.
        if self.flag(TRGO) {
            io.write(b + 4, 1 << 4)
        }
        io.write(b + EGR, 1);
        ip::wait_samples::<32>(io, b + SR, 1, 1)?;
        if self.flag(TRGO) {
            io.write(b + 4, 2 << 4)
        }
        io.write(b + SR, 0);
        io.fence();
        if io.read(b + SR) & 1 != 0 {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    pub(crate) fn timer_init(&self, io: &mut impl Registers) -> Ss {
        if self.hw.ip != Ip::Tim || self.words[2] < 2 || self.words[1] > 65535 {
            return Err(SsResult::Invalid);
        }
        let n = self.words[3] >> 12 & 15;
        let np = self.words[5] >> 12 & 15;
        if n & !self.words[3] != 0
            || np & !n != 0
            || n != 0 && (!self.flag(ADVANCED) || self.words[4] >> 16 & 255 == 0)
            || n & 8 != 0 && !self.fourth_pair()
        {
            return Err(SsResult::Invalid);
        }
        if EXT && self.flag(CHANNELS) {
            let both = self.words[4] >> 12 & 15;
            let indirect = self.words[4] >> 8 & 15;
            let capture = self.words[3] >> 8 & 15;
            if (indirect | both) & !capture != 0
                || both & (self.words[4] >> 4) != 0
                || self.pwm2_mask() & !self.words[3] != 0
            {
                return Err(SsResult::Invalid);
            }
        }
        let count = self.channels();
        if self.inputs() | self.outputs() >= (1 << count)
            || self.flag(ADVANCED) && count == 0
            || self.flag(ENCODER) && count != 4
        {
            return Err(SsResult::Invalid);
        }
        self.reset(io)?;
        let b = self.hw.base;
        io.write(
            b,
            self.clock_mode() | ARPE | if self.flag(ONE_PULSE) { OPM } else { 0 },
        );
        io.write(b + DIER, 0);
        if self.channels() != 0 {
            io.write(b + CCER, 0);
        }
        if self.flag(ADVANCED) {
            io.write(b + RCR, self.words[5] & 255);
            io.write(b + BDTR, self.words[4] >> 16 & 255);
            if io.read(b + RCR) & 255 != self.words[5] & 255
                || io.read(b + BDTR) & 255 != self.words[4] >> 16 & 255
            {
                return Err(SsResult::State);
            }
        }
        io.write(b + PSC, self.words[1]);
        io.write(b + ARR, self.words[2] - 1);
        if count != 0 {
            io.write(
                b + CCMR1,
                self.channel_mode(0)
                    | if count > 1 {
                        self.channel_mode(1) << 8
                    } else {
                        0
                    },
            );
        }
        if count > 2 {
            io.write(
                b + CCMR1 + 4,
                self.channel_mode(2) | self.channel_mode(3) << 8,
            );
        }
        for k in 0..count {
            if self.outputs() & (1 << k) != 0 {
                let zero = if self.flag(ONE_PULSE)
                    || self.words[3] & (1 << k) == 0
                    || (EXT && self.pwm2_mask() & (1 << k) != 0)
                {
                    self.words[2]
                } else {
                    0
                };
                io.write(b + CCR1 + 4 * k, zero);
            }
        }
        self.latch_timer(io)?;
        if self.flag(ENCODER) {
            let input = self.words[5] >> 16 & 3;
            io.write(b + 8, if input == 0 { 3 } else { input });
        }
        if io.read(b + ARR) != self.words[2] - 1 || io.read(b + PSC) != self.words[1] {
            return Err(SsResult::State);
        }
        self.timer_off(io)
    }
    fn timer_off(&self, io: &mut impl Registers) -> Ss {
        let b = self.hw.base;
        if self.flag(ADVANCED) {
            io.update(b + BDTR, MOE, 0);
        }
        if self.channels() != 0 {
            io.write(b + CCER, 0);
        }
        io.update(b, CEN, 0);
        io.fence();
        if io.read(b) & CEN != 0
            || (self.channels() != 0 && io.read(b + CCER) != 0)
            || io.read(b + DIER) != 0
            || (self.flag(ADVANCED) && io.read(b + BDTR) & MOE != 0)
        {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    fn start_timer(&self, io: &mut impl Registers) -> Ss {
        let b = self.hw.base;
        if io.read(b) & CEN != 0 {
            return Err(SsResult::Busy);
        }
        self.timer_off(io)?;
        self.latch_timer(io)?;
        let mask = self.gate_mask();
        if self.channels() != 0 {
            io.write(b + CCER, mask);
        }
        let drive = self.flag(ADVANCED) && self.outputs() != 0;
        if drive {
            io.update(b + BDTR, 0, MOE);
        }
        io.fence();
        if (self.channels() != 0 && io.read(b + CCER) != mask)
            || drive && io.read(b + BDTR) & MOE == 0
        {
            self.timer_off(io)?;
            return Err(SsResult::Fault);
        }
        io.update(b, 0, CEN);
        if !self.flag(ONE_PULSE) && io.read(b) & CEN == 0 {
            self.timer_off(io)?;
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    pub fn timer_command(&self, io: &mut impl Registers, cmd: TimerCommand) -> Ss<u32> {
        if self.hw.ip != Ip::Tim {
            return Err(SsResult::Unsupported);
        }
        let b = self.hw.base;
        match cmd {
            TimerCommand::Configure(_) => return Err(SsResult::Unsupported),
            TimerCommand::Reset => {
                self.timer_off(io)?;
                self.timer_init(io)?;
            }
            TimerCommand::Run(true) => self.start_timer(io)?,
            TimerCommand::Run(false) => self.timer_off(io)?,
            TimerCommand::Query(k) => {
                return Ok(match k {
                    0 if !self.flag(ENCODER) => self.words[2],
                    1 if self.words[3] & 1 != 0 => {
                        let raw = io.read(b + CCR1);
                        if self.flag(ONE_PULSE) {
                            self.words[2].checked_sub(raw).ok_or(SsResult::Fault)?
                        } else {
                            raw
                        }
                    }
                    2 => io.read(b) & CEN,
                    3 if self.outputs() & 1 != 0 => (io.read(b + SR) >> 1) & 1,
                    4 => io.read(b + SR) & 1,
                    _ => return Err(SsResult::Invalid),
                })
            }
        }
        Ok(0)
    }
    pub(crate) fn timer_transfer(&self, io: &mut impl Registers, r: Request) -> Ss<u32> {
        let b = self.hw.base;
        match r.op {
            Operation::Timer if r.endpoint == 0 => Ok(io.read(b + CNT)),
            Operation::Timer if (1..=4).contains(&r.endpoint) => {
                let k = r.endpoint - 1;
                if (self.words[3] >> 8) & (1 << k) == 0 {
                    return Err(SsResult::Denied);
                }
                let pending = 2 << k;
                let over = 1 << (9 + k);
                let sr = io.read(b + SR);
                if sr & pending == 0 {
                    return Err(SsResult::WouldBlock);
                }
                // Reading CCR clears CCxIF. Overcapture is rc_w0 and must
                // never deliver the latest value as a lossless sample.
                let value = io.read(b + CCR1 + 4 * k);
                if (sr | io.read(b + SR)) & over != 0 {
                    let channels = (1u32 << self.channels()) - 1;
                    io.write(b + SR, (1 | channels << 1 | channels << 9) & !over);
                    return Err(SsResult::Overflow);
                }
                Ok(value)
            }
            Operation::Pwm if (1..=4).contains(&r.endpoint) => {
                let k = r.endpoint - 1;
                if self.outputs() & (1 << k) == 0 {
                    return Err(SsResult::Denied);
                }
                let period = self.words[2];
                let pwm = self.words[3] & (1 << k) != 0;
                if r.value > period || r.value == period && (!pwm || self.flag(ONE_PULSE)) {
                    return Err(SsResult::Invalid);
                }
                let val = if self.flag(ONE_PULSE) {
                    period - r.value
                } else {
                    r.value
                };
                io.write(b + CCR1 + 4 * k, val);
                Ok(0)
            }
            _ => Err(SsResult::Invalid),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        model::{req, Model},
        silicon::*,
    };
    fn plan(hw: Instance, channels: u32, flags: u32) -> Route {
        Route {
            hw,
            words: [
                16_000_000,
                if flags & ENCODER != 0 { 0 } else { 15 },
                1000,
                channels,
                flags,
                0,
            ],
        }
    }
    fn latch(io: &mut Model, b: u32) {
        io.sequence.insert(b + SR, [1, 0].into());
    }
    #[test]
    fn basic_and_reduced_timers_never_touch_absent_channels() {
        for (hw, code, count) in [(f407::TIM6, 1, 0), (h743::TIM14, 2, 1), (g474::TIM15, 3, 2)] {
            let mut p = plan(hw, (1 << count) - 1, if code == 3 { ADVANCED } else { 0 });
            p.words[5] = code << 20;
            let b = p.hw.base;
            let mut io = Model::default();
            latch(&mut io, b);
            p.init(&mut io).unwrap();
            latch(&mut io, b);
            p.timer_command(&mut io, TimerCommand::Run(true)).unwrap();
            p.timer_command(&mut io, TimerCommand::Run(false)).unwrap();
            assert!(!io.map.contains_key(&(b + CCMR1 + 4)));
            assert_eq!(io.map.contains_key(&(b + CCER)), count != 0);
            assert_eq!(io.map.contains_key(&(b + BDTR)), code == 3);
            for k in 0..4 {
                assert_eq!(io.map.contains_key(&(b + CCR1 + k * 4)), k < count)
            }
        }
    }
    #[test]
    fn fourth_pair_reaches_ccer_only_when_supported_and_running() {
        for hw in [
            g474::TIM1,
            g474::TIM8,
            g474::TIM20,
            f407::TIM1,
            h743::TIM8,
            g474::TIM15,
        ] {
            let mut p = plan(hw, 0x8008, ADVANCED | 8 << 16);
            p.words[5] = 8 << 12;
            let b = p.hw.base;
            let mut io = Model::default();
            if [f407::TIM1, h743::TIM8, g474::TIM15].contains(&hw) {
                assert_eq!(p.timer_init(&mut io), Err(SsResult::Invalid));
                assert!(io.map.is_empty());
                continue;
            }
            latch(&mut io, b);
            p.init(&mut io).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0);
            latch(&mut io, b);
            p.timer_command(&mut io, TimerCommand::Run(true)).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0xd000);
            assert_eq!(io.map[&(b + BDTR)], MOE | 8);
            p.timer_command(&mut io, TimerCommand::Run(false)).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0);
            assert_eq!(io.map[&(b + BDTR)] & MOE, 0);
        }
    }
    #[test]
    fn clock_divisor_polarity_and_all_dead_time_fields_are_preserved() {
        let mut p = plan(g474::TIM1, 0x1001, ADVANCED | 255 << 16 | 2 << 24 | 3 << 26);
        p.words[5] = 1 << 8 | 1 << 12 | 23;
        let mut io = Model::default();
        let b = p.hw.base;
        latch(&mut io, b);
        p.init(&mut io).unwrap();
        assert_eq!(io.map[&(b + BDTR)], 255);
        assert_eq!(io.map[&(b + RCR)], 23);
        assert_eq!(io.map[&b], ARPE | 2 << 8 | 2 << 5);
        assert_eq!(io.map[&(b + CCER)], 0);
        latch(&mut io, b);
        p.timer_command(&mut io, TimerCommand::Run(true)).unwrap();
        assert_eq!(io.map[&(b + CCER)], 15);
        assert_eq!(io.map[&(b + BDTR)], MOE | 255);
    }
    #[test]
    fn software_reload_does_not_trigger_an_armed_adc() {
        let p = plan(g474::TIM3, 0, TRGO | ONE_PULSE);
        let b = p.hw.base;
        let mut io = Model::default();
        latch(&mut io, b);
        p.init(&mut io).unwrap();
        io.trace.clear();
        latch(&mut io, b);
        p.timer_command(&mut io, TimerCommand::Run(true)).unwrap();
        let pos = |a, v| io.trace.iter().position(|&x| x == (a, v)).unwrap();
        assert!(pos(b + 4, 16) < pos(b + EGR, 1));
        assert!(pos(b + EGR, 1) < pos(b + 4, 32));
        assert!(pos(b + 4, 32) < pos(b, ARPE | OPM | CEN));
        assert_eq!(io.read(b + CCER), 0);
    }
    #[test]
    fn paired_input_edges_dividers_and_pwm2_never_share_output_enable() {
        for hw in [f407::TIM3, g474::TIM4, h743::TIM2] {
            // CH1 direct, CH2 indirect TI1, CH3 both, CH4 PWM2.
            let mut p = plan(hw, 0x0fc20708, CHANNELS | 2 << 4 | 2 << 8 | 4 << 12);
            p.words[5] = 8 << 16 | 0x39 << 24;
            let b = p.hw.base;
            let mut io = Model::default();
            latch(&mut io, b);
            p.init(&mut io).unwrap();
            assert_eq!(io.map[&(b + CCMR1)], 0xca25);
            assert_eq!(io.map[&(b + CCMR1 + 4)], 0x78fd);
            assert_eq!(io.map[&(b + CCR1 + 12)], 1000);
            assert_eq!(p.transfer(&mut io, req(Operation::Pwm, 4, 123)), Ok(0));
            assert_eq!(io.map[&(b + CCR1 + 12)], 123);
            latch(&mut io, b);
            p.timer_command(&mut io, TimerCommand::Run(true)).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0x1b31);
            p.timer_command(&mut io, TimerCommand::Run(false)).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0);
            p.words[4] |= 8 << 12;
            assert_eq!(p.init(&mut io), Err(SsResult::Invalid));
        }
    }
    #[test]
    fn all_input_capture_channels_program_their_own_bits() {
        for k in 0..4 {
            for filter in 0..16 {
                for code in 0..4 {
                    let mut p = plan(
                        h743::TIM3,
                        (1 << (8 + k)) | filter << (16 + 4 * k),
                        CHANNELS | (1 << (12 + k)),
                    );
                    p.words[5] = code << (24 + 2 * k);
                    assert_eq!(p.gate_mask(), 11 << (4 * k));
                    for ch in 0..4 {
                        assert_eq!(
                            p.channel_mode(ch),
                            if ch == k {
                                1 + 4 * code + 16 * filter
                            } else {
                                0
                            }
                        );
                    }
                }
            }
        }
    }
    #[test]
    fn two_outputs_compare_and_capture_have_independent_registers() {
        for hw in [f103::TIM2, f407::TIM3, g474::TIM4, h743::TIM2] {
            let p = plan(hw, 0x483, 4 << 4 | 3 << 8);
            let b = hw.base;
            let mut io = Model::default();
            latch(&mut io, b);
            p.init(&mut io).unwrap();
            assert_eq!(io.map[&(b + CCMR1)], 0x6868);
            assert_eq!(io.map[&(b + CCMR1 + 4)], 0x3831);
            assert_eq!(io.map[&(b + CCER)], 0);
            assert_eq!(p.transfer(&mut io, req(Operation::Pwm, 2, 1000)), Ok(0));
            assert_eq!(
                p.transfer(&mut io, req(Operation::Pwm, 3, 3)),
                Err(SsResult::Denied)
            );
            assert_eq!(
                p.transfer(&mut io, req(Operation::Pwm, 4, 1000)),
                Err(SsResult::Invalid)
            );
            latch(&mut io, b);
            p.timer_command(&mut io, TimerCommand::Run(true)).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0x1311);
            assert_eq!(io.map[&(b + CCR1 + 4)], 1000);
            let capture = req(Operation::Timer, 3, 0);
            assert_eq!(p.transfer(&mut io, capture), Err(SsResult::WouldBlock));
            io.map.insert(b + SR, 8);
            io.map.insert(b + CCR1 + 8, 456);
            assert_eq!(p.transfer(&mut io, capture), Ok(456));
            io.sequence.insert(b + SR, [8, 1 << 11].into());
            assert_eq!(p.transfer(&mut io, capture), Err(SsResult::Overflow));
            assert_eq!(io.map[&(b + SR)] & (1 << 11), 0);
            p.timer_command(&mut io, TimerCommand::Run(false)).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0);
            assert!(!io.map.contains_key(&(b + BDTR)));
        }
    }
    #[test]
    fn encoder_single_pulse_and_dead_time_enable_only_after_run() {
        let mut io = Model::default();
        for (channels, flags) in [
            (0, ENCODER | ADVANCED),
            (2, ONE_PULSE | ADVANCED),
            (0x1001, ADVANCED | 16 << 16),
        ] {
            let p = plan(g474::TIM8, channels, flags);
            let b = p.hw.base;
            let mut io = Model::default();
            latch(&mut io, b);
            p.init(&mut io).unwrap();
            assert_eq!(io.map[&(b + BDTR)] & MOE, 0);
            if p.flag(ENCODER) {
                assert_eq!(io.map[&(b + 8)], 3);
                assert_eq!(io.map[&(b + CCMR1)], 257);
            }
            if p.flag(ONE_PULSE) {
                assert_eq!(io.map[&b], ARPE | OPM);
                p.transfer(&mut io, req(Operation::Pwm, 2, 400)).unwrap();
                assert_eq!(io.map[&(b + CCR1 + 4)], 600);
            }
            latch(&mut io, b);
            p.timer_command(&mut io, TimerCommand::Run(true)).unwrap();
            assert_eq!(io.map[&(b + BDTR)] & MOE != 0, channels != 0);
            if channels == 0x1001 {
                assert_eq!(io.map[&(b + BDTR)], MOE | 16);
                assert_eq!(io.map[&(b + CCER)], 5);
            }
            latch(&mut io, b);
            p.timer_command(&mut io, TimerCommand::Reset).unwrap();
            assert_eq!(io.map[&(b + CCER)], 0);
            assert_eq!(io.map[&(b + BDTR)] & MOE, 0);
        }
        let p = plan(f407::TIM3, 1, 0);
        assert_eq!(p.init(&mut io), Err(SsResult::Timeout));
        assert_eq!(io.map[&(p.hw.base + CCER)], 0);
    }
}
