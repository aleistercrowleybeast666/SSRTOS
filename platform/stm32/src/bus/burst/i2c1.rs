//! I2C v1 has one request gate for both directions. Both streams can be
//! armed before START, but DMAEN is held off until the data address is
//! acknowledged. The v1 data register never receives address bytes via DMA.
use super::*;

pub(super) const DMAEN: u32 = 1 << 11;
pub(super) const LAST: u32 = 1 << 12;
const TRA: u32 = 1 << 2;
const ARLO: u32 = 1 << 9;

impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn check_v1_dma(&mut self) -> Ss {
        let b = self.base;
        if !matches!(self.burst.map, F103 | F407) || self.tx_len + self.rx_len == 0 {
            return Err(SsResult::Invalid);
        }
        if self.io.read(b + 0x18) & (MASTER | BUSY) != 0
            || self.io.read(b) & (START | STOP | 1) != 1
        {
            return Err(SsResult::Busy);
        }
        Ok(())
    }
    fn dma_address(&mut self, p: &Route) -> Ss {
        let b = self.base;
        let input = self.sent == self.tx_len;
        let one = input && self.rx_len == 1;
        if one {
            // EV6. NACK a single byte without waiting for a DMA EOT_1.
            self.io.update(b, ACK | POS, 0);
        }
        enable(
            &mut self.io,
            p,
            DMAEN | if input && !one { LAST } else { 0 },
        )?;
        // The SR1 read in v1_dma_ready and this SR2 read release ADDR.
        let mode = self.io.read(b + 0x18) & (MASTER | TRA);
        if one && mode == MASTER {
            self.io.update(b, 0, STOP);
        }
        if mode != if input { MASTER } else { MASTER | TRA } {
            return Err(SsResult::Io);
        }
        self.phase = if input {
            Phase::Receive
        } else {
            Phase::Transmit
        };
        Ok(())
    }
    pub(super) fn v1_dma_ready(&mut self, p: &Route, tx: bool, rx: bool) -> Ss<bool> {
        let b = self.base;
        let sr = self.io.read(b + 0x14);
        if sr & ERROR != 0 {
            if sr & ARLO != 0 {
                self.phase = Phase::Lost;
            }
            return Err(SsResult::Io);
        }
        match self.phase {
            // A pure ten-bit read needs an address-only write header
            // and repeated START. Do not open the request gate for it.
            #[cfg(any(test, feature = "ip-i2c10"))]
            Phase::TenAck if self.tx_len != 0 && sr & ADDR != 0 => self.dma_address(p)?,
            Phase::Address if sr & ADDR != 0 => self.dma_address(p)?,
            Phase::Transmit if tx && sr & BTF != 0 => {
                enable(&mut self.io, p, 0)?;
                self.sent = self.tx_len;
                self.transmitted();
            }
            Phase::Receive if rx => {
                enable(&mut self.io, p, 0)?;
                if self.rx_len != 1 {
                    self.io.update(b, 0, STOP);
                }
                self.phase = Phase::Stop;
            }
            // Never invoke the CPU DR handlers for a DMA data phase.
            Phase::Transmit | Phase::Receive => {}
            _ => self.i2c_event(sr)?,
        }
        Ok(self.phase == Phase::Idle && tx && rx)
    }
}
