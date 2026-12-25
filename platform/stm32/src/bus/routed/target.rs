//! Pre-armed, finite simultaneous exchange with one external controller.
//! NSS is read through GPIO IDR. No SS, SCK or CSTART output is ever requested.
//! The master must select only after successful arming. Without DMA it must
//! leave enough time between words to service RX and reload TX.
use super::*;

impl Route {
    pub(in crate::bus) fn spi_target(&self) -> bool {
        matches!(self.hw.ip, Ip::Spi1 | Ip::Spi2 | Ip::Spi3)
            && self.words[5] & crate::native::SPI_TARGET != 0
    }
    fn nss_high(&self, io: &mut impl Registers) -> bool {
        io.read(self.words[4]) & (1 << ((self.words[5] >> 8) & 15)) != 0
    }
    fn spi_status(&self) -> u32 {
        self.hw.base + if self.hw.ip == Ip::Spi3 { v3reg::SR } else { 8 }
    }
    fn target_tx(&self) -> u32 {
        self.hw.base
            + if self.hw.ip == Ip::Spi3 {
                v3reg::TXDR
            } else {
                12
            }
    }
    fn target_status(&self, io: &mut impl Registers) -> Ss<u32> {
        let sr = io.read(self.spi_status());
        if sr
            & if self.hw.ip == Ip::Spi3 {
                V3_ERROR
            } else {
                SPI_ERROR
            }
            != 0
        {
            return Err(SsResult::Io);
        }
        Ok(sr)
    }
}

impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn listen_spi(&mut self, p: &Route, frames: usize) -> Ss {
        let b = self.base;
        let [_, a, c, cs, idr, flags] = p.words;
        let v3 = p.hw.ip == Ip::Spi3;
        if cs != 0
            || idr == 0
            || idr & 3 != 0
            || flags & HALF != 0
            || self.tx_len != self.rx_len
            || self.address != 0
        {
            return Err(SsResult::Invalid);
        }
        if !p.nss_high(&mut self.io) || p.target_status(&mut self.io)? & SPI_RXNE != 0 {
            return Err(SsResult::Busy);
        }
        let spe = if v3 {
            if c & ((1 << 22) | V3_SSM | (1 << 29) | (1 << 28)) != 0
                || self.io.read(b + 12) != c
                || self.io.read(b) & (1 | V3_CSTART) != 0
            {
                return Err(SsResult::State);
            }
            self.io.write(b + v3reg::IFCR, V3_CLEAR);
            self.io.write(b + 4, frames as u32);
            if self.io.read(b + 4) != frames as u32 {
                return Err(SsResult::Invalid);
            }
            1
        } else {
            if a & ((1 << 2) | (1 << 9) | 64) != 0
                || c & 4 != 0
                || self.io.read(b) != a
                || self.io.read(b + 4) != c
            {
                return Err(SsResult::State);
            }
            64
        };
        // A readback failure after enabling must go through checked abort.
        self.phase = Phase::Drain;
        self.io.write(b, if v3 { spe } else { a | spe });
        self.io.fence();
        if self.io.read(b) & spe == 0 {
            return Err(SsResult::Io);
        }
        #[cfg(any(test, feature = "ip-burst"))]
        if self.burst.active() {
            return Ok(());
        }
        crate::ip::wait_samples::<16>(&mut self.io, p.spi_status(), SPI_TXE, SPI_TXE)?;
        self.write_frame(p.target_tx(), p.width());
        self.check_preload(p)?;
        self.phase = Phase::ShiftIn;
        Ok(())
    }

    pub(in crate::bus) fn check_preload(&mut self, p: &Route) -> Ss {
        self.io.fence();
        if !p.nss_high(&mut self.io) || p.target_status(&mut self.io)? & SPI_RXNE != 0 {
            return Err(SsResult::Busy);
        }
        Ok(())
    }

    pub(super) fn shift_target(&mut self, p: &Route) -> Ss {
        let v3 = p.hw.ip == Ip::Spi3;
        let nss = p.nss_high(&mut self.io);
        let sr = p.target_status(&mut self.io)?;
        if !nss {
            self.address = 1;
        }
        match self.phase {
            Phase::ShiftIn => {
                if sr & SPI_RXNE == 0 {
                    if nss && self.address != 0 {
                        return Err(SsResult::Io);
                    }
                    return Ok(());
                }
                self.read_frame(self.base + if v3 { v3reg::RXDR } else { 12 }, p);
                if self.received == self.rx_len {
                    self.phase = Phase::Drain;
                    return Ok(());
                }
                if nss {
                    return Err(SsResult::Io);
                }
                self.phase = Phase::ShiftOut;
                if sr & SPI_TXE != 0 {
                    self.write_frame(p.target_tx(), p.width());
                    self.phase = Phase::ShiftIn;
                }
            }
            Phase::ShiftOut => {
                if nss || sr & SPI_RXNE != 0 {
                    return Err(SsResult::Io);
                }
                if sr & SPI_TXE != 0 {
                    self.write_frame(p.target_tx(), p.width());
                    self.phase = Phase::ShiftIn;
                }
            }
            Phase::Drain => {
                if sr & SPI_RXNE != 0 {
                    return Err(SsResult::Io);
                }
                // BSY can remain set after the last byte in slave mode
                // (e.g. ES0182). Require the external select to be released
                // and, for v3, hardware end-of-transfer. DMA also checks TC.
                if !nss || v3 && sr & V3_EOT == 0 {
                    return Ok(());
                }
                // Reload the disabled configuration so no residual word can
                // be shifted out after a change of owner or a short selection.
                p.spi_init(&mut self.io)?;
                self.phase = Phase::Idle;
            }
            _ => return Err(SsResult::State),
        }
        Ok(())
    }
}
