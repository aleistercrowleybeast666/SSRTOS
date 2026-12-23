//! SDMMC v2 single-buffer mode. The window is in AXI SRAM and is never
//! part of a user stack. Copies into/out of it are limited to 32 B per step.
use super::{Host, Registers, Ss, SsResult, ICR, STA};
use ss_arm::cache::{Direction, Transfer};

const CONTROL: u32 = 0x50;
const BASE0: u32 = 0x58;
const DMA_FLAGS: u32 = 3 << 27;

pub(super) struct Session {
    base: u32,
    cursor: usize,
    lease: Option<Transfer>,
    uncertain: bool,
}
impl Session {
    pub(super) fn new(host: Host, base: u32, span: usize) -> Ss<Self> {
        if host != Host::H743
            || !(512..=2048).contains(&span)
            || !span.is_multiple_of(512)
            || !base.is_multiple_of(32)
            || base < 0x2400_0000
            || base > 0x2408_0000 - span as u32
        {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            base,
            cursor: 0,
            lease: None,
            uncertain: false,
        })
    }
    pub(super) fn owned(&self) -> bool {
        self.uncertain || self.lease.is_some()
    }

    pub(super) fn check_idle(&mut self, io: &mut impl Registers) -> Ss {
        if self.owned() || io.read(Host::H743.base() + CONTROL) & 3 != 0 {
            self.uncertain = true;
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    #[cfg(any(test, feature = "sd-write"))]
    pub(super) fn upload(&mut self, io: &mut impl Registers, data: &[u8]) -> Ss<bool> {
        if self.owned() {
            return Err(SsResult::State);
        }
        let end = self.cursor + 32;
        for word in data
            .get(self.cursor..end)
            .ok_or(SsResult::State)?
            .chunks_exact(4)
        {
            let value = u32::from_le_bytes(word.try_into().map_err(|_| SsResult::State)?);
            io.write(self.base + self.cursor as u32, value);
            self.cursor += 4;
        }
        Ok(self.cursor == data.len())
    }
    pub(super) fn download(&mut self, io: &mut impl Registers, data: &mut [u8]) -> Ss<bool> {
        if self.owned() {
            return Err(SsResult::State);
        }
        let end = self.cursor + 32;
        for word in data
            .get_mut(self.cursor..end)
            .ok_or(SsResult::State)?
            .chunks_exact_mut(4)
        {
            word.copy_from_slice(&io.read(self.base + self.cursor as u32).to_le_bytes());
            self.cursor += 4;
        }
        Ok(self.cursor == data.len())
    }
    pub(super) fn arm(&mut self, io: &mut impl Registers, bytes: usize, rx: bool) -> Ss {
        let b = Host::H743.base();
        self.check_idle(io)?;
        if self.cursor != if rx { 0 } else { bytes } {
            return Err(SsResult::State);
        }
        let direction = if rx {
            Direction::FromDevice
        } else {
            Direction::ToDevice
        };
        // Only whole cache lines within this permanent allocation are used.
        self.lease = Some(Transfer::begin(io, self.base, bytes as u32, direction)?);
        io.write(b + ICR, DMA_FLAGS);
        io.write(b + BASE0, self.base);
        io.fence();
        if io.read(b + BASE0) != self.base {
            return Err(SsResult::Fault);
        }
        io.write(b + CONTROL, 1);
        io.fence();
        if io.read(b + CONTROL) & 3 != 1 {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    /// DATAEND, zero remaining bytes and idle DPSM/CPSM were checked by
    /// the caller. Recheck the engine and late errors before cache handoff.
    pub(super) fn finish(&mut self, io: &mut impl Registers) -> Ss {
        let b = Host::H743.base();
        io.write(b + CONTROL, 0);
        io.fence();
        let sr = io.read(b + STA);
        Host::H743.errors(sr, super::Command::Read)?;
        if Host::H743.active(sr) || io.read(b + CONTROL) & 3 != 0 || io.read(b + BASE0) != self.base
        {
            return Err(SsResult::Fault);
        }
        self.lease.take().ok_or(SsResult::State)?.complete(io);
        io.write(b + ICR, DMA_FLAGS);
        Ok(())
    }
}
