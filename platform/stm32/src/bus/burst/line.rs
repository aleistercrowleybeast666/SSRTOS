//! Kernel-only DMA lanes. No interrupt enables, shared descriptors, FIFO
//! bursts or caller-supplied addresses. Stream/request pairing is a host fact.
use crate::{
    ip,
    silicon::{c031, c071, f103, f407, g071, g474, h743},
    Registers,
};
use ss_core::{Ss, SsResult};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Map {
    C031,
    C071,
    G071,
    F103,
    F407,
    G431,
    G474,
    H743,
}
pub use Map::*;

#[derive(Clone, Copy)]
pub(crate) struct Lane {
    pub(super) cr: u32,
    status: u32,
    shift: u32,
    mux: u32,
    request: u32,
    stream: bool,
}

impl Map {
    pub(super) fn memory(self, slot: u8, address: u32) -> Ss<u32> {
        self.region(slot, address, 64)
    }
    pub(super) fn region(self, slot: u8, address: u32, bytes: u32) -> Ss<u32> {
        if address & 31 != 0
            || bytes == 0
            || bytes & 31 != 0
            || bytes > ss_driver::bus::frame::LIMIT as u32
            || address.checked_add(bytes).is_none()
        {
            return Err(SsResult::Invalid);
        }
        if self == G431 && (address < 0x2000_0000 || address + bytes > 0x2000_5800) {
            return Err(SsResult::Invalid);
        }
        if self == H743 {
            let bank = if cfg!(any(test, feature = "ip-bdma")) && slot > 16 {
                crate::h7_memory::SRAM4
            } else {
                crate::h7_memory::AXI
            };
            if !bank.range.contains(address, bytes) {
                return Err(SsResult::Invalid);
            }
        }
        Ok(address)
    }

    pub(crate) fn lane(self, slot: u8, request: u8) -> Ss<Lane> {
        #[cfg(any(test, feature = "ip-bdma"))]
        if self == H743 && (17..=24).contains(&slot) && (9..=14).contains(&request) {
            let n = u32::from(slot - 17);
            return Ok(Lane {
                cr: h743::BDMA + 8 + n * 20,
                status: h743::BDMA,
                shift: n * 4,
                mux: h743::DMAMUX2 + n * 4,
                request: u32::from(request),
                stream: false,
            });
        }
        let limit = match self {
            C031 => c031::DMA_CHANNELS,
            C071 => c071::DMA_CHANNELS,
            G071 => g071::DMA_CHANNELS,
            F103 => 7,
            _ => 16,
        };
        if slot == 0
            || slot > limit
            || !match self {
                F103 => request == 0,
                F407 => request <= 7,
                C031 | C071 | G071 => (1..64).contains(&request),
                G431 => matches!(slot, 1..=6 | 9..=14) && (1..128).contains(&request),
                G474 | H743 => (1..128).contains(&request),
            }
        {
            return Err(SsResult::Invalid);
        }
        let id = u32::from(slot - 1);
        let controller = (id / 8) as usize;
        let n = id % 8;
        let stream = matches!(self, F407 | H743);
        let (base, mux) = match self {
            C031 | C071 | G071 => (c031::DMA1, c031::DMAMUX1 + 4 * id),
            F103 => (f103::DMA1, 0),
            F407 => ([f407::DMA1, f407::DMA2][controller], 0),
            G431 | G474 => {
                // RM0440. The second block starts at channel 6 on category 2.
                let index = if self == G431 && controller == 1 { id - 2 } else { id };
                ([g474::DMA1, g474::DMA2][controller], g474::DMAMUX1 + 4 * index)
            }
            H743 => ([h743::DMA1, h743::DMA2][controller], h743::DMAMUX1 + 4 * id),
        };
        let (cr, status, shift) = if stream {
            (
                base + 16 + 24 * n,
                base + (n / 4) * 4,
                [0, 6, 16, 22][(n % 4) as usize],
            )
        } else {
            (base + 8 + 20 * n, base, 4 * n)
        };
        Ok(Lane {
            cr,
            status,
            shift,
            mux,
            request: u32::from(request),
            stream,
        })
    }

    pub(crate) fn clock(self, io: &mut impl Registers, slot: u8) -> Ss {
        let bank = u32::from(slot > 8);
        let (reg, mask) = match self {
            C031 | C071 | G071 => (c031::RCC + 0x38, 1),
            F103 => (f103::RCC + 0x14, 1),
            F407 => (f407::RCC + 0x30, 1 << (21 + bank)),
            G431 | G474 => (g474::RCC + 0x48, 4 | 1 << bank),
            #[cfg(any(test, feature = "ip-bdma"))]
            H743 if (17..=24).contains(&slot) => (h743::RCC + 0xe0, 1 << 21),
            H743 => (h743::RCC + 0xd8, 1 << bank),
        };
        io.update(reg, 0, mask);
        if io.read(reg) & mask != mask {
            return Err(SsResult::Io);
        }
        io.fence();
        Ok(())
    }
}

impl Lane {
    fn clear(self, io: &mut impl Registers) -> Ss {
        // ES0392, BDMA 2.4.1. Global flag clear is legal here only
        // after EN read back as zero. Active ring ACK uses HT/TC only.
        #[cfg(any(test, feature = "ip-bdma"))]
        if self.status == h743::BDMA {
            self.ready(io)?;
        }
        let mask = if self.stream { 0x3d } else { 0xf } << self.shift;
        io.write(self.status + if self.stream { 8 } else { 4 }, mask);
        io.fence();
        ip::wait_samples::<8>(io, self.status, mask, 0)
    }
    fn selector(self, io: &mut impl Registers, value: u32) -> Ss {
        if self.mux != 0 {
            // No synchronization or request generator. A readback rejects
            // stale event/synchronization controls before enabling a channel.
            io.write(self.mux, value);
            io.fence();
            if io.read(self.mux) != value {
                return Err(SsResult::Fault);
            }
        }
        Ok(())
    }
    pub(crate) fn ready(self, io: &mut impl Registers) -> Ss {
        if io.read(self.cr) & 1 != 0 {
            return Err(SsResult::Busy);
        }
        Ok(())
    }
    /// A peripheral address is selected by the IP driver. Its request gate
    /// must be closed until every associated Rx/Tx channel has been prepared.
    pub(crate) fn arm(
        self,
        io: &mut impl Registers,
        periph: u32,
        memory: u32,
        bytes: usize,
        width: usize,
        tx: bool,
    ) -> Ss {
        self.configure(io, periph, memory, bytes, width, tx, false)
    }
    #[cfg(any(test, feature = "uart-ring"))]
    pub(super) fn circular(
        self,
        io: &mut impl Registers,
        periph: u32,
        memory: u32,
        width: usize,
    ) -> Ss {
        self.configure(io, periph, memory, 64, width, false, true)
    }
    #[allow(clippy::too_many_arguments)]
    fn configure(
        self,
        io: &mut impl Registers,
        periph: u32,
        memory: u32,
        bytes: usize,
        width: usize,
        tx: bool,
        circular: bool,
    ) -> Ss {
        if bytes == 0
            || bytes
                > if cfg!(any(test, feature = "ip-frames")) && !circular {
                    ss_driver::bus::frame::LIMIT
                } else {
                    64
                }
            || !matches!(width, 1 | 2 | 4)
            || !bytes.is_multiple_of(width)
            || memory & 31 != 0
            || periph % (width as u32) != 0
        {
            return Err(SsResult::Invalid);
        }
        #[cfg(any(test, feature = "ip-bdma"))]
        if self.status == h743::BDMA {
            // The second mux has overlapping request numbers with the first.
            // Require the exact register, direction and the whole aligned range.
            let expected = match (self.request, tx) {
                (9, false) => h743::LPUART1.base + 36,
                (10, true) => h743::LPUART1.base + 40,
                (11, false) => h743::SPI6.base + crate::silicon::layout::spi3::RXDR,
                (12, true) => h743::SPI6.base + crate::silicon::layout::spi3::TXDR,
                (13, false) => h743::I2C4.base + 36,
                (14, true) => h743::I2C4.base + 40,
                _ => return Err(SsResult::Invalid),
            };
            if periph != expected
                || !crate::h7_memory::SRAM4
                    .range
                    .contains(memory, (bytes as u32).max(64).next_multiple_of(32))
            {
                return Err(SsResult::Invalid);
            }
        }
        self.ready(io)?;
        self.clear(io)?;
        self.selector(io, self.request)?;
        let size = width.trailing_zeros();
        let pattern = if self.stream {
            // Direct mode, natural beat sizes. Do not copy DMAMUX IDs to
            // the reserved upper bits of an H7 stream control register.
            io.write(self.cr + 20, 0);
            let channel = if self.mux == 0 { self.request << 25 } else { 0 };
            channel | size << 13 | size << 11 | 1 << 10 | u32::from(tx) << 6
        } else {
            size << 10 | size << 8 | 1 << 7 | u32::from(tx) << 4
        };
        let pattern = pattern
            | if circular {
                if self.stream {
                    1 << 8
                } else {
                    1 << 5
                }
            } else {
                0
            };
        let count = (bytes / width) as u32;
        for (offset, value) in [(0, pattern), (4, count), (8, periph), (12, memory)] {
            io.write(self.cr + offset, value);
            if io.read(self.cr + offset) != value {
                return Err(SsResult::Io);
            }
        }
        io.fence();
        io.write(self.cr, pattern | 1);
        io.fence();
        if io.read(self.cr) & 1 == 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    pub(crate) fn remaining(self, io: &mut impl Registers) -> u32 {
        io.read(self.cr + 4)
    }
    fn flags(self, io: &mut impl Registers) -> Ss<u32> {
        let flags = io.read(self.status) >> self.shift;
        // In direct mode transfer and direct-mode errors are terminal.
        if flags & if self.stream { 12 } else { 8 } != 0 {
            return Err(SsResult::Io);
        }
        Ok(flags)
    }
    #[cfg(any(test, feature = "uart-ring"))]
    pub(super) fn half(self, io: &mut impl Registers, second: bool, width: usize) -> Ss<bool> {
        let flags = self.flags(io)?;
        if io.read(self.cr) & 1 == 0 {
            return Err(SsResult::Io);
        }
        let (ht, tc) = if self.stream { (16, 32) } else { (4, 2) };
        let (ready, other) = if second { (tc, ht) } else { (ht, tc) };
        if flags & other != 0 {
            return Err(SsResult::Overflow);
        }
        if flags & ready == 0 {
            return Ok(false);
        }
        let left = self
            .remaining(io)
            .checked_mul(width as u32)
            .ok_or(SsResult::Overflow)?;
        if if second {
            !(33..=64).contains(&left)
        } else {
            !(1..=32).contains(&left)
        } {
            return Err(SsResult::Overflow);
        }
        Ok(true)
    }
    #[cfg(any(test, feature = "uart-ring"))]
    pub(super) fn acknowledge(self, io: &mut impl Registers, second: bool) -> Ss {
        let flag = match (self.stream, second) {
            (true, false) => 16,
            (true, true) => 32,
            (false, false) => 4,
            (false, true) => 2,
        };
        // Clear only the consumed half. A second edge during the CPU copy
        // means the buffer may already be in use. Never return that block.
        io.write(
            self.status + if self.stream { 8 } else { 4 },
            flag << self.shift,
        );
        io.fence();
        let flags = self.flags(io)?;
        if flags & if self.stream { 48 } else { 6 } != 0 {
            return Err(SsResult::Overflow);
        }
        Ok(())
    }
    pub(crate) fn complete(self, io: &mut impl Registers) -> Ss<bool> {
        let flags = self.flags(io)?;
        if flags & if self.stream { 32 } else { 2 } == 0 {
            return Ok(false);
        }
        if self.remaining(io) != 0 {
            return Err(SsResult::Io);
        }
        Ok(true)
    }
    /// Return final NDTR after disabling the channel. Never consume a TC
    /// flag produced by software disabling a stream as a successful transfer.
    pub(crate) fn stop(self, io: &mut impl Registers, check_errors: bool) -> Ss<u32> {
        io.update(self.cr, 1, 0);
        io.fence();
        ip::wait_samples::<32>(io, self.cr, 1, 0)?;
        let remaining = self.remaining(io);
        let status = self.flags(io);
        self.selector(io, 0)?;
        self.clear(io)?;
        if check_errors {
            status?;
        }
        Ok(remaining)
    }
}
