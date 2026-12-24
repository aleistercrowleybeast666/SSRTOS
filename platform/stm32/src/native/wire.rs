//! Single-wire UART. Configured directions are capabilities. The live
//! control word has exactly one direction active even on a bidirectional link.
use super::*;
const RE: u32 = 4;
const TE: u32 = 8;
const TC: u32 = 64;
const RXNE: u32 = 32;
const TE_ACK: u32 = 1 << 21;
const RE_ACK: u32 = 1 << 22;
const BUSY: u32 = 1 << 16;

impl Route {
    #[inline(always)]
    pub(crate) fn single_wire(&self) -> bool {
        matches!(self.hw.ip, Ip::Uart1 | Ip::Uart2) && self.words[3] & HDSEL != 0
    }
    pub(super) fn check_wire(&self, io: &mut impl Registers, cr3: u32) -> Ss {
        if self.single_wire() && io.read(cr3) & HDSEL == 0 {
            Err(SsResult::Fault)
        } else {
            Ok(())
        }
    }
    fn wire_control(&self, io: &mut impl Registers) -> Ss<(u32, u32)> {
        let (cr, ue) = if self.hw.ip == Ip::Uart1 {
            (self.hw.base + 12, 1 << 13)
        } else {
            (self.hw.base, 1)
        };
        let current = io.read(cr);
        if current & ue == 0 || !matches!(current & (RE | TE), RE | TE) {
            return Err(SsResult::State);
        }
        Ok((cr, current))
    }
    // No spin on an asynchronous kernel clock. A caller can retry before
    // arming any IRQ/DMA source. An IRQ turnaround only arms RXNE afterwards.
    pub(crate) fn wire_ready(&self, io: &mut impl Registers) -> Ss {
        let (_, cr1) = self.wire_control(io)?;
        if self.hw.ip == Ip::Uart2 {
            let expect = if cr1 & RE != 0 { RE_ACK } else { TE_ACK };
            if io.read(self.hw.base + 28) & (RE_ACK | TE_ACK) != expect {
                return Err(SsResult::WouldBlock);
            }
        }
        Ok(())
    }
    pub(crate) fn wire_select(&self, io: &mut impl Registers, transmit: bool) -> Ss {
        let direction = if transmit { TE } else { RE };
        if self.words[1] & direction == 0 {
            return Err(SsResult::Denied);
        }
        let (cr, control) = self.wire_control(io)?;
        if control & direction != 0 {
            return Ok(());
        }
        let legacy = self.hw.ip == Ip::Uart1;
        let s = io.read(self.hw.base + if legacy { 0 } else { 28 });
        if transmit {
            // Do not consume a pending byte or an error just to switch modes.
            if s & (RXNE | 15) != 0 || !legacy && s & BUSY != 0 {
                return Err(SsResult::Busy);
            }
        } else if s & TC == 0 {
            return Err(SsResult::WouldBlock);
        }
        io.write(cr, (control & !(RE | TE)) | direction);
        io.fence();
        if io.read(cr) & (RE | TE) != direction {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        model::{req, Model},
        silicon::*,
    };
    #[test]
    fn hdsel_requires_ack_for_the_live_direction_and_never_flushes_an_unread_byte() {
        for hw in [
            f103::USART1,
            f407::UART5,
            g474::USART3,
            h743::UART7,
            c031::USART2,
            c071::USART2,
            g071::USART1,
            h743::LPUART1,
        ] {
            let b = hw.base;
            let legacy = hw.ip == Ip::Uart1;
            let (cr, sr, rx, tx, ctl) = if legacy {
                (b + 12, b, b + 4, b + 4, b + 20)
            } else {
                (b, b + 28, b + 36, b + 40, b + 8)
            };
            let p = Route {
                hw,
                words: [16_000_000, 12, 0, HDSEL, 1042, 255 | LINE],
            };
            let mut io = Model::default();
            io.map.insert(sr, RE_ACK);
            p.initial_setup(&mut io, true).unwrap();
            assert_eq!(io.read(cr) & 12, RE);
            assert_eq!(io.read(ctl), HDSEL);
            let send = |io: &mut Model| p.transfer(io, req(Operation::UartTx, 0, 0x47));
            let receive = |io: &mut Model| p.transfer(io, req(Operation::UartRx, 0, 0));
            for pending in [1, 8, RXNE] {
                io.map.insert(sr, RE_ACK | pending | 128);
                assert_eq!(send(&mut io), Err(SsResult::Busy));
                assert_eq!(io.read(cr) & 12, RE);
            }
            if !legacy {
                io.map.insert(sr, RE_ACK | BUSY);
                assert_eq!(send(&mut io), Err(SsResult::Busy));
            }
            io.map.insert(rx, 0x13);
            io.map.insert(sr, RE_ACK | RXNE);
            assert_eq!(receive(&mut io), Ok(0x13));
            io.map.insert(sr, RE_ACK | 128);
            if !legacy {
                assert_eq!(send(&mut io), Err(SsResult::WouldBlock));
                assert!(!io.trace.iter().any(|&(a, _)| a == tx));
                io.map.insert(sr, TE_ACK | 128);
            }
            assert_eq!(send(&mut io), Ok(0));
            assert_eq!(io.read(tx), 0x47);
            assert_eq!(io.read(cr) & 12, TE);
            assert_eq!(receive(&mut io), Err(SsResult::WouldBlock));
            assert_eq!(io.read(cr) & 12, TE);
            io.map.insert(sr, TE_ACK | TC | 128);
            assert_eq!(p.tx_complete(&mut io), Ok(()));
            assert_eq!(receive(&mut io), Err(SsResult::WouldBlock));
            assert_eq!(io.read(cr) & 12, RE);
            io.map.insert(sr, RE_ACK | RXNE);
            io.map.insert(rx, 0x45);
            assert_eq!(receive(&mut io), Ok(0x45));
            assert!(!io.trace.iter().any(|&(a, v)| a == cr && v & 12 == 12));
            io.sequence.insert(ctl, [0].into());
            assert_eq!(p.init(&mut io), Err(SsResult::Fault));
        }
    }
}
