//! One bounded register transition per vectored event. The application
//! observes completion via its existing, generation-checked ticket.
use super::*;
use ss_driver::bus::EventPort;
const ENABLED: u32 = 1 << 31;

#[derive(Clone, Copy, Eq, PartialEq)]
pub(super) enum State {
    Off,
    Waiting,
    Spurious,
    Tail,
    Ready,
    Fault(SsResult),
}
impl Route {
    pub(super) fn events(&self) -> bool {
        matches!(
            self.hw.ip,
            Ip::I2C1 | Ip::I2C2 | Ip::Spi1 | Ip::Spi2 | Ip::Spi3 | Ip::Uart1 | Ip::Uart2
        ) && self.words[5] & ENABLED != 0
    }
    fn lines(&self) -> core::ops::RangeInclusive<u32> {
        let start = u32::from(self.hw.irq);
        let error = u32::from(
            matches!(self.hw.ip, Ip::I2C1 | Ip::I2C2)
                && self.words[5] & crate::native::I2C_COMPACT == 0,
        );
        start..=start + error
    }
    fn interrupt_mask(&self, phase: Phase, last: bool) -> Ss<(u32, u32, u32)> {
        let b = self.hw.base;
        #[cfg(any(test, feature = "ip-i2c-target"))]
        if self.i2c_target() {
            return Ok(self.target_irq_mask(phase));
        }
        let (register, clear, set) = match self.hw.ip {
            Ip::I2C1 => {
                let buffers = phase == Phase::Transmit || phase == Phase::Receive && last;
                // Leave ITBUFEN clear for BTF, including the two-byte tail.
                let set = if matches!(phase, Phase::Stop | Phase::Idle) {
                    0
                } else {
                    0x300 | u32::from(buffers) << 10
                };
                (b + 4, 0x700, set)
            }
            Ip::I2C2 => {
                let set = match phase {
                    Phase::Transmit => 2,
                    Phase::Transmitted => 64,
                    Phase::Receive => 4,
                    Phase::Stop => 0,
                    Phase::Idle => return Ok((b, 0xf6, 0)),
                    _ => return Err(SsResult::State),
                };
                (b, 0xf6, 0xb0 | set)
            }
            Ip::Spi1 | Ip::Spi2 => (
                b + 4,
                0xe0,
                match phase {
                    Phase::ShiftOut => 0xa0,
                    Phase::ShiftIn => 0x60,
                    _ => 0,
                },
            ),
            Ip::Spi3 => (
                b + crate::silicon::layout::spi3::IER,
                0x3eb,
                match phase {
                    Phase::ShiftOut => 0x3e2,
                    Phase::ShiftIn => 0x3e1,
                    _ => 0,
                },
            ),
            _ => return Err(SsResult::Unsupported),
        };
        Ok((register, clear, set))
    }
}

impl<R: FrameIo> Controller<'_, R> {
    fn mask_events(&mut self, p: &Route, phase: Phase) -> Ss<u32> {
        let last = self.received + 1 == self.rx_len;
        #[cfg(any(test, feature = "uart-events"))]
        let serial = matches!(p.hw.ip, Ip::Uart1 | Ip::Uart2);
        #[cfg(not(any(test, feature = "uart-events")))]
        let serial = false;
        let (reg, mask, value) = if serial {
            let register = p.hw.base + if p.hw.ip == Ip::Uart1 { 12 } else { 0 };
            #[cfg(any(test, feature = "ip-uart-wire"))]
            let listening = !p.single_wire() || phase == Phase::Receive;
            #[cfg(not(any(test, feature = "ip-uart-wire")))]
            let listening = true;
            let rx = if phase != Phase::Idle && listening && self.received < self.rx_len {
                32
            } else {
                0
            };
            let tx = match phase {
                Phase::Transmit => 128,
                Phase::Transmitted => 64,
                _ => 0,
            };
            // Enable IDLE only after the first complete frame. No empty
            // replies and no storm from a line that was already idle.
            let idle = if cfg!(any(test, feature = "uart-event-idle"))
                && p.words[5] & crate::native::IDLE != 0
            {
                16
            } else {
                0
            };
            let listen = if rx != 0 && self.received != 0 {
                idle
            } else {
                0
            };
            (register, 0xe0 | idle, rx | tx | listen)
        } else {
            p.interrupt_mask(phase, last)?
        };
        #[cfg(any(test, feature = "ip-frames"))]
        let value = if p.hw.ip == Ip::I2C2
            && self.stream.reload != 0
            && matches!(phase, Phase::Transmit | Phase::Receive)
        {
            value | 64 // TCIE also enables TCR.
        } else {
            value
        };
        self.io.update(reg, mask, value);
        self.io.fence();
        // The last TXTF on SPI v3 can automatically clear data enables.
        if value == 0 && self.io.read(reg) & mask != 0 {
            return Err(SsResult::Fault);
        }
        Ok(value)
    }
    fn disarm(&mut self, p: &Route) -> Ss {
        let mut status = self.mask_events(p, Phase::Idle).map(|_| ());
        for irq in p.lines() {
            let offset = (irq / 32) * 4;
            let bit = 1 << (irq % 32);
            self.io.write(0xe000_e180 + offset, bit);
            self.io.write(0xe000_e280 + offset, bit);
            self.io.fence();
            if self.io.read(0xe000_e100 + offset) & bit != 0
                || self.io.read(0xe000_e200 + offset) & bit != 0
            {
                status = Err(SsResult::Busy)
            }
        }
        status
    }
    pub(super) fn arm_events(&mut self, p: &Route) -> Ss {
        self.events = State::Waiting;
        for irq in p.lines() {
            crate::ip::enable_irq(&mut self.io, irq)
        }
        if self.mask_events(p, self.phase)? == 0 {
            return Err(SsResult::State);
        }
        Ok(())
    }
    fn transition(&mut self, p: &Route) -> Ss {
        let before = (self.phase, self.sent, self.received, self.rx_len);
        #[cfg(any(test, feature = "ip-frames"))]
        let remaining = self.stream.reload;
        self.advance_routed(p)?;
        if self.phase == Phase::Idle {
            self.disarm(p)?;
            self.events = State::Ready;
            return Ok(());
        }
        // A delayed NVIC indication may have outlived its source. Suppress
        // level-sensitive storms, even if a peripheral stops making progress.
        #[cfg(any(test, feature = "ip-frames"))]
        let same = remaining == self.stream.reload;
        #[cfg(not(any(test, feature = "ip-frames")))]
        let same = true;
        if same && before == (self.phase, self.sent, self.received, self.rx_len) {
            if self.events == State::Spurious {
                return Err(SsResult::Io);
            }
            self.events = State::Spurious;
        } else {
            self.events = State::Waiting;
        }
        if self.mask_events(p, self.phase)? == 0 {
            // Some IPs expose no event for BSY clearing or STOP release.
            // Leave the final line check and any H7 hold time to thread polls.
            self.disarm(p)?;
            self.events = State::Tail;
        }
        Ok(())
    }
    pub(super) fn event_poll(&mut self, p: &Route) -> Ss<bool> {
        match self.events {
            State::Fault(e) => return Err(e),
            State::Tail => {
                self.advance_routed(p)?;
                if self.phase != Phase::Idle {
                    return Ok(false);
                }
            }
            State::Ready => {}
            State::Waiting | State::Spurious => return Ok(false),
            State::Off => return Err(SsResult::State),
        }
        self.events = State::Off;
        Ok(true)
    }
    pub(super) fn cancel_event(&mut self, p: &Route) -> Ss {
        let disabled = self.disarm(p);
        let stopped = if self.phase != Phase::Idle {
            self.abort_routed(p)
        } else {
            Ok(())
        };
        disabled?;
        stopped?;
        self.events = State::Off;
        self.phase = Phase::Idle;
        Ok(())
    }
}
impl<R: FrameIo> EventPort for Controller<'_, R> {
    fn event(&mut self, irq: u32) {
        let Some(p) = self
            .route
            .filter(|r| r.events() && r.lines().contains(&irq))
        else {
            return;
        };
        if !matches!(self.events, State::Waiting | State::Spurious) {
            return;
        }
        if let Err(e) = self.transition(p) {
            let failure = self.disarm(p).err().unwrap_or(e);
            self.events = State::Fault(failure);
        }
    }
}
