//! Interrupt-driven UART with fixed or IDLE-terminated receive. RX and TX make independent
//! progress without retaining application pointers or borrowing DMA lanes.
use super::*;

impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn begin_serial(&mut self, p: &Route) -> Ss {
        let mask = p.words[5] & 511;
        let width = if mask == 511 { 2 } else { 1 };
        if !self.extended() && self.tx_len + self.rx_len > CAPACITY
            || (self.tx_len | self.rx_len) % width != 0
            || self.tx_len != 0 && p.words[1] & 8 == 0
            || self.rx_len != 0 && p.words[1] & 4 == 0
            || !matches!(mask, 127 | 255 | 511)
        {
            return Err(SsResult::Invalid);
        }
        if !self.extended() {
            for frame in self.data[..self.tx_len].chunks_exact(width) {
                let value = u32::from(frame[0]) | (u32::from(*frame.get(1).unwrap_or(&0)) << 8);
                if value > mask {
                    return Err(SsResult::Invalid);
                }
            }
        }
        p.line_ready(&mut self.io)?;
        #[cfg(any(test, feature = "ip-uart-wire"))]
        if p.single_wire() {
            p.wire_select(&mut self.io, self.tx_len != 0)?;
            p.wire_ready(&mut self.io)?;
        }
        if self.rx_len != 0 && p.words[5] & crate::native::IDLE != 0 {
            #[cfg(not(any(test, feature = "uart-event-idle")))]
            return Err(SsResult::Unsupported);
            #[cfg(any(test, feature = "uart-event-idle"))]
            {
                let b = p.hw.base;
                if p.hw.ip == Ip::Uart1 {
                    // An idle boundary already pending on an empty port
                    // predates the request. Never discard a pending frame or
                    // clear its line error as a side effect of the SR/DR pair.
                    if self.io.read(b) & 63 == 16 {
                        self.io.read(b + 4);
                    }
                } else {
                    self.io.write(b + 32, 16);
                }
                self.io.fence();
            }
        }
        // Keep TX at the end. An early RX burst cannot overwrite unsent data.
        if !self.extended() {
            self.data.copy_within(..self.tx_len, CAPACITY - self.tx_len);
        }
        self.phase = if self.tx_len == 0 {
            Phase::Receive
        } else {
            Phase::Transmit
        };
        Ok(())
    }

    pub(super) fn shift_serial(&mut self, p: &Route) -> Ss {
        let legacy = p.hw.ip == Ip::Uart1;
        let b = p.hw.base;
        let mask = p.words[5] & 511;
        let wide = mask == 511;
        let sr = self.io.read(b + if legacy { 0 } else { 28 });
        #[cfg(any(test, feature = "ip-uart-wire"))]
        let tx_leg = p.single_wire() && self.phase != Phase::Receive;
        #[cfg(not(any(test, feature = "ip-uart-wire")))]
        let tx_leg = false;
        if !tx_leg && self.received < self.rx_len {
            // The ticket is failed in full. On cancellation or error the
            // event engine masks the IRQ and resets this instance only.
            if sr & 15 != 0 {
                return Err(if sr & 8 != 0 {
                    SsResult::Overflow
                } else {
                    SsResult::Io
                });
            }
            if sr & 32 != 0 {
                let value = self.io.read(b + if legacy { 4 } else { 36 }) & mask;
                self.rx_byte(self.received, value as u8);
                self.received += 1;
                if wide {
                    self.rx_byte(self.received, (value >> 8) as u8);
                    self.received += 1;
                }
            }
            #[cfg(any(test, feature = "uart-event-idle"))]
            if p.words[5] & crate::native::IDLE != 0 && sr & 16 != 0 && self.received != 0 {
                if legacy {
                    // Reading the last frame above has already cleared IDLE.
                    if sr & 32 == 0 {
                        self.io.read(b + 4);
                    }
                } else {
                    self.io.write(b + 32, 16);
                }
                self.io.fence();
                // End only this RX leg. A pending TX must still reach TC.
                self.rx_len = self.received;
            }
        }
        // A TC bit sampled before writing DR/TDR cannot retire that byte.
        match self.phase {
            Phase::Transmit if sr & 128 != 0 => {
                let start = if self.extended() {
                    self.sent
                } else {
                    CAPACITY - self.tx_len + self.sent
                };
                let mut value = u32::from(self.tx_byte(start));
                if wide {
                    value |= u32::from(self.tx_byte(start + 1)) << 8;
                }
                self.io.write(b + if legacy { 4 } else { 40 }, value);
                self.sent += 1 + usize::from(wide);
                if self.sent == self.tx_len {
                    self.phase = Phase::Transmitted;
                }
            }
            Phase::Transmitted if sr & 64 != 0 => {
                #[cfg(any(test, feature = "ip-uart-wire"))]
                if p.single_wire() && p.words[1] & 4 != 0 {
                    p.wire_select(&mut self.io, false)?;
                }
                self.phase = Phase::Receive
            }
            _ => {}
        }
        if self.phase == Phase::Receive && self.received == self.rx_len {
            self.phase = Phase::Idle;
        }
        Ok(())
    }
}
