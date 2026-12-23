//! Negotiate the card bus while preserving the host clock and flow control.
//! The application and IDMA buffers are never used for the eight-byte SCR.
use super::*;

#[derive(Clone, Copy, Eq, PartialEq, Debug)]
pub(super) enum Width {
    Single,
    Requested,
    Offered,
    Active,
}

impl<R, const N: usize, W> Card<R, N, W> {
    pub const fn four_bit(mut self) -> Self {
        self.reader.width = Width::Requested;
        self
    }
}

impl<const N: usize> Stream<N> {
    #[inline(never)]
    pub(super) fn negotiate(&mut self, io: &mut impl Registers, now: Tick) -> Ss {
        let b = self.host.base();
        let status = io.read(b + STA);
        let scr = self.phase == Phase::Capabilities;
        self.host
            .errors(status, if scr { Command::Scr } else { Command::Width })?;
        if self.host.active(status) || self.host == Host::H743 && status & (1 << 20) != 0 {
            return Ok(());
        }
        if scr {
            // SCR is smaller than the H7 half-full threshold. Only after
            // DATAEND, count zero and idle may we read exactly two words.
            if status & DATAEND == 0 {
                return Ok(());
            }
            if self.width != Width::Requested
                || !self.host.complete(io, status, 8, 8)
                || match self.host {
                    Host::F407 => status & (1 << 21) == 0,
                    Host::H743 => status & (1 << 19) != 0,
                }
            {
                return Err(SsResult::Io);
            }
            let first = io.read(b + FIFO);
            let _ = io.read(b + FIFO);
            io.write(b + DCTRL, 0);
            // FIFO packs the first wire byte into bits 7:0. SCR[51:48]
            // is the low nibble of byte 1. Require both bus widths.
            if first & 0xf0 != 0 || first & 0x0500 != 0x0500 {
                return Err(SsResult::Unsupported);
            }
            self.width = Width::Offered;
            self.phase = Phase::Issue(Command::App, now.wrapping_add(2));
        } else {
            if self.width != Width::Offered || self.phase != Phase::Switch {
                return Err(SsResult::State);
            }
            // ACMD6(2) was acknowledged. Change only WIDBUS while idle.
            let bit = if self.host == Host::F407 {
                1 << 11
            } else {
                1 << 14
            };
            let register = b + 4;
            let old = io.read(register);
            if old & (bit * 3) != 0 {
                return Err(SsResult::State);
            }
            io.write(register, old | bit);
            io.fence();
            if io.read(register) != old | bit {
                return Err(SsResult::Io);
            }
            self.width = Width::Active;
            self.phase = Phase::Issue(Command::Status, now.wrapping_add(2));
        }
        Ok(())
    }
}
