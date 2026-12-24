//! SDMMC v2 single-buffer mode. The window is in AXI SRAM and is never
//! part of a user stack. Copies into/out of it are limited to 32 B per step.
use super::{Host, Registers, Ss, SsResult, ICR, STA};
use ss_arm::cache::{Direction, Transfer};

const CONTROL: u32 = 0x50;
const BASE0: u32 = 0x58;
const DMA_FLAGS: u32 = 3 << 27;

pub(super) struct Session {
    host: Host,
    base: u32,
    cursor: usize,
    lease: Option<Transfer>,
    uncertain: bool,
}
impl Session {
    pub(super) fn new(host: Host, base: u32, span: usize) -> Ss<Self> {
        if host == Host::F407
            || !(512..=2048).contains(&span)
            || !span.is_multiple_of(512)
            || !base.is_multiple_of(32)
            || !crate::h7_memory::AXI.range.contains(base, span as u32)
        {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            host,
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
        if self.owned() || io.read(self.host.base() + CONTROL) & 3 != 0 {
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
        let b = self.host.base();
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
        let b = self.host.base();
        io.write(b + CONTROL, 0);
        io.fence();
        let sr = io.read(b + STA);
        self.host.errors(sr, super::Command::Read)?;
        if self.host.active(sr) || io.read(b + CONTROL) & 3 != 0 || io.read(b + BASE0) != self.base
        {
            return Err(SsResult::Fault);
        }
        self.lease.take().ok_or(SsResult::State)?.complete(io);
        io.write(b + ICR, DMA_FLAGS);
        Ok(())
    }
}

impl<const N: usize> super::Stream<N> {
    /// Only CMD17/18/24/25 use the data rate. Keep CMD7, SCR and ACMD6 on
    /// the identification clock. Recheck the exact divider, bus width
    /// and flow-control word before every subsequent data command.
    pub(super) fn select_data_clock<R: Registers>(&mut self, io: &mut R) -> Ss {
        use super::STA;
        if self.host == Host::F407 {
            return Err(SsResult::State);
        }
        let b = self.host.base();
        let status = io.read(b + STA);
        if self.host.active(status) || status & (1 << 20) != 0 {
            return Err(SsResult::Busy);
        }
        self.dma.as_mut().ok_or(SsResult::State)?.check_idle(io)?;
        #[cfg(any(test, feature = "sd-wide"))]
        let width = match self.width {
            super::wide::Width::Single => 0,
            super::wide::Width::Active => 1 << 14,
            _ => return Err(SsResult::State),
        };
        #[cfg(not(any(test, feature = "sd-wide")))]
        let width = 0;
        let clock = self.host.clock(io);
        if clock.startup == 0 || clock.data == 0 {
            return Err(SsResult::State);
        }
        let want = clock.data | width;
        let current = io.read(b + 4);
        if self.data_clock {
            if current != want {
                return Err(SsResult::Io);
            }
            return Ok(());
        }
        if current != clock.startup | width {
            return Err(SsResult::Io);
        }
        io.write(b + 4, want);
        io.fence();
        if io.read(b + 4) != want {
            return Err(SsResult::Io);
        }
        self.data_clock = true;
        Ok(())
    }
}
