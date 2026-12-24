//! Single-address finite slave requests. Only a live ticket enables ACK.
//! RX (peer writes) optionally precedes TX (peer reads after repeated START).
//! The two payloads are independent. Never generate master START or STOP.
use super::*;

const V1_AF: u32 = 1 << 10;
const V1_STOPF: u32 = 16;
const V2_NACK: u32 = 16;
const V2_MATCH: u32 = 8;
const V2_FILTER: u32 = 0x1f00;

impl Route {
    pub(in crate::bus) fn i2c_target(&self) -> bool {
        matches!(self.hw.ip, Ip::I2C1 | Ip::I2C2) && self.words[4] & crate::native::I2C_TARGET != 0
    }
    pub(super) fn park_i2c(&self, io: &mut impl Registers) -> Ss {
        let b = self.hw.base;
        let v2 = self.hw.ip == Ip::I2C2;
        let control = if v2 { io.read(b) & V2_FILTER } else { 0 };
        io.write(b, control);
        io.fence();
        if io.read(b) & (if v2 { V2_FILTER | 1 } else { ACK | 1 }) != control {
            return Err(SsResult::Fault);
        }
        // PE clear across several APB accesses before a later rearm. On
        // legacy parts keep reserved OAR1 bit 14 at its required value.
        let empty = if v2 { 0 } else { 1 << 14 };
        io.write(b + 8, empty);
        io.write(b + 12, 0);
        if io.read(b + 8) & 0xffff != empty || io.read(b + 12) & if v2 { 1 << 15 } else { 1 } != 0 {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    #[cfg(any(test, feature = "ip-events"))]
    pub(in crate::bus) fn target_irq_mask(&self, phase: Phase) -> (u32, u32, u32) {
        let b = self.hw.base;
        if self.hw.ip == Ip::I2C1 {
            // After loading a byte wait for BTF (ACK) or AF (NACK). Do
            // not pipeline bytes on TXE before the previous ACK is known.
            let set = match phase {
                Phase::Idle | Phase::Stop => 0,
                Phase::Receive | Phase::Transmit => 0x700,
                _ => 0x300,
            };
            (b + 4, 0x700, set)
        } else {
            let set = match phase {
                Phase::Idle => 0,
                Phase::Receive => 0xbc, // ERR, STOP, NACK, ADDR, RX
                Phase::Transmit | Phase::Transmitted => 0xba,
                _ => 0xb8,
            };
            (b, 0xfe, set)
        }
    }
}
impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn listen_i2c(&mut self, p: &Route) -> Ss {
        if !(8..=119).contains(&self.address) || p.ten_bit() {
            return Err(SsResult::Invalid);
        }
        if !self.extended() {
            if self.rx_len + self.tx_len > CAPACITY {
                return Err(SsResult::Invalid);
            }
            self.data.copy_within(0..self.tx_len, self.rx_len);
        }
        let b = self.base;
        self.phase = Phase::Address;
        let v2 = p.hw.ip == Ip::I2C2;
        let cr = self.io.read(b);
        if cr & 1 != 0 {
            return Err(SsResult::Busy);
        }
        let address = (if v2 { 1 << 15 } else { 1 << 14 }) | (self.address << 1);
        self.io.write(b + 8, address);
        if self.io.read(b + 8) & 0xffff != address {
            return Err(SsResult::Fault);
        }
        let on = if v2 {
            self.io.write(b + 4, 0);
            self.io.write(b + 28, V2_ERROR | V2_STOP | V2_MATCH);
            (cr & V2_FILTER) | 1
        } else {
            1 | ACK
        };
        self.io.write(b, on);
        self.io.fence();
        if self.io.read(b) & if v2 { V2_FILTER | 1 } else { 1 | ACK } != on {
            return Err(SsResult::Fault);
        }
        Ok(())
    }

    fn match_direction(&mut self, peer_reads: bool) -> Ss {
        let first = self.phase == Phase::Address;
        if peer_reads
            && self.tx_len != 0
            && self.received == self.rx_len
            && ((first && self.rx_len == 0) || self.phase == Phase::Receive)
        {
            self.phase = Phase::Transmit;
        } else if !peer_reads && first && self.rx_len != 0 {
            self.phase = Phase::Receive;
        } else {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    fn accept_write(&mut self, dr: u32) -> Ss {
        if self.phase != Phase::Receive || self.received >= self.rx_len {
            return Err(SsResult::Io);
        }
        let value = self.io.read(dr) as u8;
        self.rx_byte(self.received, value);
        self.received += 1;
        Ok(())
    }
    fn answer_read(&mut self, dr: u32) -> Ss {
        if !matches!(self.phase, Phase::Transmit | Phase::Transmitted) || self.sent >= self.tx_len {
            return Err(SsResult::Io);
        }
        let index = if self.extended() {
            self.sent
        } else {
            self.rx_len + self.sent
        };
        let value = self.tx_byte(index);
        self.io.write(dr, u32::from(value));
        self.sent += 1;
        self.phase = Phase::Transmitted;
        Ok(())
    }
    fn final_nack(&mut self) -> Ss {
        if self.phase != Phase::Transmitted || self.sent != self.tx_len {
            return Err(SsResult::Io);
        }
        self.phase = Phase::Stop;
        Ok(())
    }
    fn peer_done(&mut self, p: &Route) -> Ss {
        let expected = if self.tx_len != 0 {
            Phase::Stop
        } else {
            Phase::Receive
        };
        if self.phase != expected || self.received != self.rx_len || self.sent != self.tx_len {
            return Err(SsResult::Io);
        }
        p.park_i2c(&mut self.io)?;
        self.phase = Phase::Idle;
        Ok(())
    }
    fn serve_legacy(&mut self, p: &Route) -> Ss {
        let b = self.base;
        let sr = self.io.read(b + 20);
        if sr & (ERROR & !V1_AF) != 0 {
            return Err(SsResult::Io);
        }
        if sr & V1_AF != 0 {
            self.final_nack()?;
            self.io.write(b + 20, ERROR & !V1_AF);
            self.io.write(b, 1); // no ACK on another selection while retiring
            return Ok(());
        }
        // DR may still hold the last received byte at STOP or repeated START.
        if sr & RXNE != 0 {
            return self.accept_write(b + 16);
        }
        if sr & V1_STOPF != 0 {
            self.io.write(b, 1); // SR1 read followed by CR1 write
            return self.peer_done(p);
        }
        if sr & ADDR != 0 {
            let status = self.io.read(b + 24);
            if status & (MASTER | 1 << 4 | 1 << 7) != 0 {
                return Err(SsResult::Io);
            }
            return self.match_direction(status & 4 != 0);
        }
        if self.phase == Phase::Stop {
            if self.io.read(b + 24) & BUSY == 0 {
                self.peer_done(p)?
            }
        } else if (self.phase == Phase::Transmit && sr & TXE != 0)
            || (self.phase == Phase::Transmitted && sr & BTF != 0)
        {
            self.answer_read(b + 16)?;
        }
        Ok(())
    }
    fn serve_modern(&mut self, p: &Route) -> Ss {
        let b = self.base;
        let sr = self.io.read(b + 24);
        if sr & (V2_ERROR & !V2_NACK) != 0 {
            return Err(SsResult::Io);
        }
        if sr & 4 != 0 {
            return self.accept_write(b + 36);
        }
        if sr & V2_NACK != 0 {
            self.final_nack()?;
            self.io.write(b + 28, V2_NACK);
        }
        if sr & V2_STOP != 0 {
            self.io.write(b + 28, V2_STOP);
            return self.peer_done(p);
        }
        if sr & V2_MATCH != 0 {
            if (sr >> 17) & 127 != self.address {
                return Err(SsResult::Io);
            }
            self.match_direction(sr & (1 << 16) != 0)?;
            self.io.write(b + 28, V2_MATCH);
        } else if sr & 2 != 0 && sr & V2_NACK == 0 {
            self.answer_read(b + 40)?;
        }
        Ok(())
    }
    pub(super) fn serve_i2c(&mut self, p: &Route) -> Ss {
        let result = if p.hw.ip == Ip::I2C2 {
            self.serve_modern(p)
        } else {
            self.serve_legacy(p)
        };
        if result.is_err() {
            // A malformed request must not keep stretching SCL until
            // a user poll. Retain the ticket for checked abort/reset.
            p.park_i2c(&mut self.io)?;
        }
        result
    }
}
