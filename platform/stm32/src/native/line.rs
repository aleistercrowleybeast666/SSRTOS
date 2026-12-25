//! Synchronous USART side operations. No receive-data reads, blocking or
//! assumed completion of a remote device. TC does not include a DE hold time.
use super::{Ip, Registers, Route, Ss, SsResult, LINE};
use crate::silicon::layout::{uart1, uart2};
const LINEN: u32 = 1 << 14;
const DETECTED: u32 = 1 << 8;
const SENT: u32 = (1 << 6) | (1 << 7);
impl Route {
    pub fn owns_line(&self) -> bool {
        matches!(self.hw.ip, Ip::Uart1 | Ip::Uart2) && self.words[5] & LINE != 0
    }
    fn line_status(&self, io: &mut impl Registers, required: u32) -> Ss<(u32, u32)> {
        if !self.owns_line() || self.words[1] & required == 0 {
            return Err(SsResult::Unsupported);
        }
        self.line_ready(io)?;
        let b = self.hw.base;
        let (ctrl, status, ue) = if self.hw.ip == Ip::Uart1 {
            (uart1::CR1, uart1::SR, 1 << 13)
        } else {
            (uart2::CR1, uart2::ISR, 1)
        };
        let cr1 = io.read(b + ctrl);
        if cr1 & (ue | required) != ue | required {
            return Err(SsResult::State);
        }
        Ok((cr1, io.read(b + status)))
    }
    fn lin(&self, io: &mut impl Registers) -> Ss {
        if !self.owns_line() || self.words[2] & LINEN == 0 {
            return Err(SsResult::Unsupported);
        }
        let offset = if self.hw.ip == Ip::Uart1 {
            uart1::CR2
        } else {
            uart2::CR2
        };
        if io.read(self.hw.base + offset) & LINEN == 0 {
            return Err(SsResult::State);
        }
        Ok(())
    }
    fn tx_free(&self, io: &mut impl Registers) -> Ss<u32> {
        let (cr1, status) = self.line_status(io, 8)?;
        let pending = if self.hw.ip == Ip::Uart1 {
            cr1 & 1
        } else {
            status & (1 << 18)
        };
        if status & SENT != SENT || pending != 0 {
            return Err(SsResult::WouldBlock);
        }
        Ok(cr1)
    }
    pub fn tx_complete(&self, io: &mut impl Registers) -> Ss {
        self.tx_free(io).map(|_| ())
    }
    pub fn lin_send_break(&self, io: &mut impl Registers) -> Ss {
        self.lin(io)?;
        let cr1 = self.tx_free(io)?;
        if self.hw.ip == Ip::Uart1 {
            io.write(self.hw.base + uart1::CR1, cr1 | 1);
        } else {
            // Write-only request, never read-modify-write RQR.
            io.write(self.hw.base + uart2::RQR, 1 << 1);
        }
        Ok(())
    }
    pub fn lin_take_break(&self, io: &mut impl Registers) -> Ss {
        self.lin(io)?;
        if self.line_status(io, 4)?.1 & DETECTED == 0 {
            return Err(SsResult::WouldBlock);
        }
        if self.hw.ip == Ip::Uart1 {
            // Older SR is rc_w0. Preserve RXNE, TC and (on USART) CTS.
            // UART4/5 have no CTS bit. Reserved bits stay at reset value.
            let cts = if self.hw.base == crate::silicon::f407::UART4.base
                || self.hw.base == crate::silicon::f407::UART5.base
            {
                0
            } else {
                1 << 9
            };
            io.write(self.hw.base + uart1::SR, cts | (1 << 6) | (1 << 5));
        } else {
            io.write(self.hw.base + uart2::ICR, DETECTED);
        }
        Ok(())
    }
    /// Clears TX data stalled by CTS as well as RX framing state. No
    /// attempt to start the port again before the owner is restarted.
    pub fn stop_line(&self, io: &mut impl Registers) -> Ss {
        if !self.owns_line() {
            return Err(SsResult::Invalid);
        }
        self.reset(io)?;
        let (ctrl, ue) = if self.hw.ip == Ip::Uart1 {
            (uart1::CR1, 1 << 13)
        } else {
            (uart2::CR1, 1)
        };
        if io.read(self.hw.base + ctrl) & (ue | 12) != 0 {
            return Err(SsResult::State);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{model::Model, silicon};
    fn fixture(ip: crate::silicon::Instance) -> Route {
        Route {
            hw: ip,
            words: [16_000_000, 12, LINEN | 32, 0, 833, 255 | LINE],
        }
    }
    #[test]
    fn lin_legacy_break_clear_does_not_consume_pending_byte() {
        for hw in [
            silicon::f103::USART2,
            silicon::f407::USART3,
            silicon::f407::UART4,
        ] {
            let r = fixture(hw);
            let mut io = Model::default();
            let b = hw.base;
            r.init(&mut io).unwrap();
            assert_eq!(r.lin_send_break(&mut io), Err(SsResult::WouldBlock));
            io.map.insert(b, SENT | DETECTED | 32);
            r.lin_take_break(&mut io).unwrap();
            assert_eq!(
                io.map[&b],
                if hw == silicon::f407::UART4 { 96 } else { 608 }
            );
            io.map.insert(b, SENT);
            r.lin_send_break(&mut io).unwrap();
            assert_eq!(io.map[&(b + 12)], (1 << 13) | 13);
            assert_eq!(r.lin_send_break(&mut io), Err(SsResult::WouldBlock));
            assert_eq!(r.stop_line(&mut io), Err(SsResult::State));
            io.map.insert(b + 12, 0);
            r.stop_line(&mut io).unwrap();
            assert_eq!(r.tx_complete(&mut io), Err(SsResult::State));
            r.init(&mut io).unwrap();
            r.tx_complete(&mut io).unwrap();
        }
    }
    #[test]
    fn requested_break_and_w1c_are_independent_of_data_and_errors() {
        for hw in [silicon::g474::UART4, silicon::h743::USART3] {
            let mut r = fixture(hw);
            let b = hw.base;
            let mut io = Model::default();
            io.map.insert(b + 28, (3 << 21) | SENT);
            io.w1c.insert(b + 32, b + 28);
            r.init(&mut io).unwrap();
            assert_eq!(r.lin_take_break(&mut io), Err(SsResult::WouldBlock));
            r.lin_send_break(&mut io).unwrap();
            assert_eq!(io.map[&(b + 24)], 2);
            io.map.insert(b + 28, (1 << 18) | DETECTED | SENT | 35);
            assert_eq!(r.tx_complete(&mut io), Err(SsResult::WouldBlock));
            r.lin_take_break(&mut io).unwrap();
            assert_eq!(io.map[&(b + 28)], (1 << 18) | SENT | 35);
            r.words[2] = 0;
            assert_eq!(r.lin_send_break(&mut io), Err(SsResult::Unsupported));
            r.words[5] = 255;
            assert_eq!(r.stop_line(&mut io), Err(SsResult::Invalid));
        }
    }
}
