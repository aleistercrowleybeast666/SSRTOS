//! Copy-only serial DMA transactions. The caller has no way to select a
//! register, request, memory address or descriptor. Static assignments are
//! cross-checked in the linked image, then matched to the application here.
use super::*;
use ss_arm::cache::{Direction, Transfer as Lease};
#[cfg(any(test, feature = "ip-i2c1-dma"))]
mod i2c1;
pub(crate) mod line;
#[cfg(any(test, feature = "uart-ring"))]
pub mod ring;
pub use line::{Map, C031, C071, F103, F407, G071, G431, G474, H743};
pub type Plan = [u8; 8];

/// Prime the reserved SRAM4 ECC words before caches or any DMA clients
/// start. Caller supplies the verified linker allocation, never an app buffer.
/// Reject a warm handoff with a live BDMA channel or a dirty data cache.
#[cfg(any(test, feature = "ip-bdma"))]
pub fn init_bdma(io: &mut impl Registers, start: u32, bytes: u32) -> Ss {
    if bytes > 8 * 64 || bytes % 64 != 0 {
        return Err(SsResult::Invalid);
    }
    prime_sram4(io, start, bytes)
}

#[cfg(all(any(test, feature = "ip-bdma"), any(test, feature = "ip-frames")))]
pub fn init_bdma_frames(io: &mut impl Registers, start: u32, short_slots: u32, extra: u32) -> Ss {
    if !(1..=8).contains(&short_slots)
        || extra > short_slots * ss_driver::bus::frame::LIMIT as u32
        || extra % 32 != 0
    {
        return Err(SsResult::Invalid);
    }
    prime_sram4(io, start, short_slots * 64 + extra)
}

#[cfg(any(test, feature = "ip-bdma"))]
fn prime_sram4(io: &mut impl Registers, start: u32, bytes: u32) -> Ss {
    use crate::{h7_memory::SRAM4, silicon::h743};
    if start != SRAM4.range.base || bytes == 0 || !SRAM4.range.contains(start, bytes) {
        return Err(SsResult::Invalid);
    }
    if io.read(0xe000_ed14) & (1 << 16) != 0 {
        return Err(SsResult::State);
    }
    H743.clock(io, 17)?;
    let sleep = h743::RCC + 0x108;
    let keep = (1 << 29) | (1 << 21);
    io.update(sleep, 0, keep);
    io.fence();
    if io.read(sleep) & keep != keep {
        return Err(SsResult::Io);
    }
    for n in 0..8 {
        if io.read(h743::BDMA + 8 + n * 20) & 1 != 0 {
            return Err(SsResult::Busy);
        }
    }
    for word in 0..bytes / 4 {
        io.write(start + 4 * word, 0);
    }
    io.fence();
    Ok(())
}

const TX: usize = 0;
const RX: usize = 1;

pub(super) struct State<'a> {
    map: Map,
    pub(super) plans: &'a [Plan],
    pub(super) bound: Option<&'a Plan>,
    held: u8,
    leases: [Option<Lease>; 2],
    started: bool,
}
impl<'a> State<'a> {
    pub(super) const fn empty() -> Self {
        Self {
            map: F103,
            plans: &[],
            bound: None,
            held: 0,
            leases: [None, None],
            started: false,
        }
    }
    pub(super) fn active(&self) -> bool {
        self.bound.is_some()
    }
    fn lane(&self, dir: usize) -> Ss<line::Lane> {
        let row = self.bound.ok_or(SsResult::State)?;
        self.map.lane(row[2 + dir * 2], row[3 + dir * 2])
    }
    pub(super) fn buffer(&self, io: &impl FrameIo, dir: usize) -> Ss<u32> {
        let row = self.bound.ok_or(SsResult::State)?;
        let address = io.dma_buffer(row[6 + dir]).ok_or(SsResult::State)?;
        self.map.memory(row[2 + 2 * dir], address)
    }
    pub(super) fn complete(&self, io: &mut impl Registers, dir: usize) -> Ss<bool> {
        if self.held & (1 << dir) == 0 {
            return Ok(true);
        }
        self.lane(dir)?.complete(io)
    }
    pub(super) fn release(&mut self, io: &mut impl Registers, check_errors: bool) -> Ss<usize> {
        let mut rx_left = 0;
        let mut result = Ok(());
        for dir in [TX, RX] {
            if self.held & (1 << dir) == 0 {
                continue;
            }
            match self.lane(dir)?.stop(io, check_errors) {
                Ok(n) => {
                    if dir == RX {
                        rx_left = n as usize
                    }
                }
                Err(e) => result = Err(e),
            }
        }
        // On failure keep *both* buffers owned until a successful abort.
        result?;
        for lease in &mut self.leases {
            if let Some(l) = lease.take() {
                l.complete(io)
            }
        }
        io.fence();
        self.held = 0;
        Ok(rx_left)
    }
}

fn gate(p: &Route) -> Ss<(u32, u32)> {
    let b = p.hw.base;
    let uart_mask = if p.uart_ring() { 0x80 } else { 0xc0 };
    Ok(match p.hw.ip {
        Ip::Uart1 => (b + 20, uart_mask),
        Ip::Uart2 => (b + 8, uart_mask),
        Ip::Spi1 | Ip::Spi2 => (b + 4, 3),
        Ip::Spi3 => (b + 8, 0xc000),
        #[cfg(any(test, feature = "ip-i2c1-dma"))]
        Ip::I2C1 => (b + 4, i2c1::DMAEN | i2c1::LAST),
        Ip::I2C2 => (b, 0xc000),
        _ => return Err(SsResult::Unsupported),
    })
}
fn enable(io: &mut impl Registers, p: &Route, bits: u32) -> Ss {
    let (address, mask) = gate(p)?;
    io.update(address, mask, bits);
    io.fence();
    if io.read(address) & mask != bits {
        return Err(SsResult::Fault);
    }
    Ok(())
}
// NDTR counts peripheral transfers. Request lengths and the C/Rust ABI
// count bytes, including the high byte of each nine-bit payload.
fn serial_width(p: &Route) -> usize {
    if cfg!(any(test, feature = "uart-dma9")) && p.words[5] & 511 == 511 {
        2
    } else {
        1
    }
}
fn data_registers(p: &Route) -> Ss<(u32, u32, usize)> {
    Ok(match p.hw.ip {
        Ip::Uart1 if selected::UART => (4, 4, serial_width(p)),
        Ip::Uart2 if selected::UART => (40, 36, serial_width(p)),
        Ip::Spi1 | Ip::Spi2 if selected::STEP_SPI => (12, 12, p.width()),
        Ip::Spi3 if selected::STEP_SPI => (
            crate::silicon::layout::spi3::TXDR,
            crate::silicon::layout::spi3::RXDR,
            p.width(),
        ),
        #[cfg(any(test, feature = "ip-i2c1-dma"))]
        Ip::I2C1 if selected::STEP_I2C => (16, 16, 1),
        Ip::I2C2 if selected::STEP_I2C => (40, 36, 1),
        _ => return Err(SsResult::Unsupported),
    })
}

impl<'a, R: FrameIo> Controller<'a, R> {
    pub const fn with_dma(mut self, map: Map, plans: &'a [Plan]) -> Self {
        self.burst.map = map;
        self.burst.plans = plans;
        self
    }
    #[cfg(any(test, feature = "ip-frames"))]
    pub(super) fn check_windows(
        &self,
        op: Transfer,
        tx: usize,
        window: super::frame::Window,
    ) -> Ss {
        let row = self
            .burst
            .plans
            .iter()
            .find(|r| u16::from(r[0]) == op.device)
            .ok_or(SsResult::Unsupported)?;
        if self.burst.active() || u16::from(row[1]) != op.owner {
            return Err(SsResult::Denied);
        }
        let span = (window.capacity as u32).next_multiple_of(32);
        for (n, addr, slot) in [(tx, window.tx, row[2]), (op.receive, window.rx, row[4])] {
            if n > 0 {
                if slot == 0 {
                    return Err(SsResult::Denied);
                }
                self.burst.map.region(slot, addr, span)?;
            }
        }
        Ok(())
    }
    fn check_dma(&mut self, p: &Route, op: Transfer, width: usize) -> Ss<&'a Plan> {
        let row = self
            .burst
            .plans
            .iter()
            .find(|r| u16::from(r[0]) == op.device)
            .ok_or(SsResult::Unsupported)?;
        if self.burst.active()
            || u16::from(row[1]) != op.owner
            || self.tx_len > 0 && row[2] == 0
            || self.rx_len > 0 && row[4] == 0
        {
            return Err(SsResult::Denied);
        }
        if self.tx_len > 0 && self.rx_len > 0 && (row[2] == row[4] || row[6] == row[7]) {
            return Err(SsResult::Invalid);
        }
        let (reg, mask) = gate(p)?;
        if self.io.read(reg) & mask != 0 {
            return Err(SsResult::Busy);
        }
        let b = self.base;
        match op.bus {
            Bus::Spi
                if !self.tx_len.max(self.rx_len).is_multiple_of(width)
                    || self.tx_len + self.rx_len == 0
                    || if p.words[5] & 64 == 0 {
                        self.tx_len != self.rx_len
                    } else {
                        self.tx_len * self.rx_len != 0 || self.tx_len == 0 && p.hw.ip != Ip::Spi3
                    } =>
            {
                return Err(SsResult::Invalid)
            }
            Bus::Spi if self.io.read(b) & if p.hw.ip == Ip::Spi3 { 1 } else { 64 } != 0 => {
                return Err(SsResult::Busy)
            }
            Bus::Uart => {
                p.line_ready(&mut self.io)?;
                if p.split_uart()
                    && (self.tx_len > 0 && p.words[5] & crate::native::CPU_TX != 0
                        || self.rx_len > 0 && p.words[5] & crate::native::CPU_RX != 0)
                {
                    return Err(SsResult::Denied);
                }
                if p.uart_ring() && self.rx_len != 0 {
                    return Err(SsResult::Unsupported);
                }
                let mask = p.words[5] & 511;
                if !(matches!(mask, 127 | 255) || mask == 511 && width == 2)
                    || !self.tx_len.is_multiple_of(width)
                    || !self.rx_len.is_multiple_of(width)
                    || !self.extended()
                        && self.data[..self.tx_len]
                            .iter()
                            .enumerate()
                            .any(|(i, &v)| v & !((mask >> (8 * (i % width))) as u8) != 0)
                {
                    return Err(SsResult::Invalid);
                }
            }
            #[cfg(any(test, feature = "ip-i2c1-dma"))]
            Bus::I2c if p.hw.ip == Ip::I2C1 => self.check_v1_dma()?,
            Bus::I2c if self.io.read(b + 24) & 0x8004 != 0 || self.io.read(b) & 1 == 0 => {
                return Err(SsResult::Busy)
            }
            _ => {}
        }
        Ok(row)
    }

    pub(super) fn prepare_dma(&mut self, dir: usize, reg: u32, width: usize, count: usize) -> Ss {
        let map = self.burst.map;
        let row = self.burst.bound.ok_or(SsResult::State)?;
        #[cfg(any(test, feature = "ip-frames"))]
        let (memory, span) = if self.stream.active() {
            let window = self.stream.window;
            let memory = if dir == TX { window.tx } else { window.rx };
            let span = (count as u32).next_multiple_of(32);
            if memory == 0 || count > window.capacity {
                return Err(SsResult::Denied);
            }
            (map.region(row[2 + 2 * dir], memory, span)?, span)
        } else {
            (self.burst.buffer(&self.io, dir)?, 64)
        };
        #[cfg(not(any(test, feature = "ip-frames")))]
        let (memory, span) = (self.burst.buffer(&self.io, dir)?, 64);
        let lane = self.burst.lane(dir)?;
        map.clock(&mut self.io, row[2 + 2 * dir])?;
        self.burst.held |= 1 << dir;
        lane.ready(&mut self.io)?;
        if dir == TX && !self.extended() {
            for (i, &value) in self.data[..count].iter().enumerate() {
                self.io.write_byte(memory + i as u32, value)
            }
        }
        if map == H743 {
            let access = if dir == TX {
                Direction::ToDevice
            } else {
                Direction::FromDevice
            };
            self.burst.leases[dir] = Some(Lease::begin(&mut self.io, memory, span, access)?);
        }
        lane.arm(
            &mut self.io,
            self.base + reg,
            memory,
            count,
            width,
            dir == TX,
        )
    }

    pub(super) fn start_dma(&mut self, p: &Route, op: Transfer) -> Ss {
        let (out, input, width) = data_registers(p)?;
        let row = self.check_dma(p, op, width)?;
        #[cfg(any(test, feature = "ip-uart-wire"))]
        if p.single_wire() {
            if self.tx_len != 0 && self.rx_len != 0 {
                return Err(SsResult::Invalid);
            }
            p.wire_select(&mut self.io, self.tx_len != 0)?;
            p.wire_ready(&mut self.io)?;
        }
        self.burst.bound = Some(row);
        if self.rx_len > 0 {
            self.prepare_dma(RX, input, width, self.rx_len)?
        }
        if self.tx_len > 0 {
            self.prepare_dma(TX, out, width, self.tx_len)?
        }
        self.burst.started = true;
        match op.bus {
            Bus::Raster | Bus::UartIrq | Bus::Adc | Bus::Recover => {
                return Err(SsResult::Unsupported)
            }
            Bus::Spi => {
                let directions = u32::from(self.rx_len > 0) | (u32::from(self.tx_len > 0) << 1);
                if p.hw.ip == Ip::Spi3 {
                    // CFG1 is writable only with SPE clear. Start comes after CS.
                    enable(&mut self.io, p, directions << 14)?;
                    self.start_spi(p)?;
                } else {
                    self.start_spi(p)?;
                    // Do not feed TXE until the software CS line is asserted.
                    enable(&mut self.io, p, directions)?;
                }
                #[cfg(any(test, feature = "ip-spi-target"))]
                if p.spi_target() {
                    self.confirm_target_dma(p, width)?;
                }
                self.phase = Phase::Drain;
            }
            #[cfg(any(test, feature = "ip-i2c1-dma"))]
            Bus::I2c if p.hw.ip == Ip::I2C1 => self.begin_routed(p)?,
            Bus::I2c => {
                self.io.write(self.base + 28, 0x3f30);
                enable(
                    &mut self.io,
                    p,
                    if self.tx_len > 0 { 0x4000 } else { 0x8000 },
                )?;
                self.start_i2c2(self.tx_len == 0);
            }
            Bus::Uart => {
                self.clear_serial(p);
                let mask = u32::from(self.tx_len > 0) << 7 | u32::from(self.rx_len > 0) << 6;
                enable(&mut self.io, p, mask)?;
                self.phase = Phase::Receive;
            }
        }
        Ok(())
    }

    fn clear_serial(&mut self, p: &Route) {
        let b = self.base;
        if p.hw.ip == Ip::Uart1 {
            let _ = self.io.read(b);
            if self.rx_len > 0 {
                let _ = self.io.read(b + 4);
            }
        } else {
            if self.rx_len > 0 {
                if self.io.read(b + 28) & 32 != 0 {
                    let _ = self.io.read(b + 36);
                }
                self.io.write(b + 32, 0x1f);
            }
            // On a shared UART the write to TDR clears TC. Leave the idle
            // indication intact if cancellation wins before the first byte.
            if self.tx_len > 0 && !p.split_uart() && !p.uart_ring() {
                self.io.write(b + 32, 64);
            }
        }
    }

    fn uart_ready(&mut self, p: &Route, tx: bool, rx: bool) -> Ss<bool> {
        let legacy = p.hw.ip == Ip::Uart1;
        let status = self.io.read(self.base + if legacy { 0 } else { 28 });
        if self.rx_len > 0 && status & 15 != 0 {
            return Err(if status & 8 != 0 {
                SsResult::Overflow
            } else {
                SsResult::Io
            });
        }
        if !rx && status & 16 != 0 && self.idle_prefix() {
            let remaining = self.burst.lane(RX)?.remaining(&mut self.io) as usize;
            if remaining < self.rx_len / serial_width(p) {
                // Freeze receipt before retiring the prefix. TX may still
                // have to wait for the final stop bit in a later poll.
                enable(&mut self.io, p, if self.tx_len > 0 { 128 } else { 0 })?;
                self.phase = Phase::Stop;
            } else if legacy {
                // Legacy IDLE is cleared by reading SR followed by DR.
                if status & 32 == 0 {
                    let _ = self.io.read(self.base + 4);
                }
            } else {
                self.io.write(self.base + 32, 16)
            }
        }
        Ok(tx && (self.tx_len == 0 || status & 64 != 0) && (rx || self.phase == Phase::Stop))
    }
    fn i2c_ready(&mut self, p: &Route, tx: bool, rx: bool) -> Ss<bool> {
        let b = self.base;
        let s = self.io.read(b + 24);
        if s & 0x3f10 != 0 {
            if s & (1 << 9) != 0 {
                self.phase = Phase::Lost
            }
            self.io.write(b + 28, s & 0x3f30);
            return Err(SsResult::Io);
        }
        #[cfg(any(test, feature = "ip-frames"))]
        if self.stream.active() && self.reload_i2c2(s, true)? {
            return Ok(false);
        }
        if self.phase == Phase::Transmit && self.rx_len > 0 {
            if s & 32 != 0 {
                return Err(SsResult::Io);
            }
            if tx && s & 64 != 0 {
                enable(&mut self.io, p, 0x8000)?;
                self.start_i2c2(true);
            }
            return Ok(false);
        }
        if s & 32 == 0 || !tx || !rx {
            return Ok(false);
        }
        self.io.write(b + 28, 32);
        self.io.write(b + 4, 0);
        Ok(true)
    }
    // Neither NSS nor SCK can be delayed by a local call. Refuse to
    // advertise readiness unless the DMA engine consumed a TX word.
    #[cfg(any(test, feature = "ip-spi-target"))]
    fn confirm_target_dma(&mut self, p: &Route, width: usize) -> Ss {
        let tx = self.burst.lane(TX)?;
        let count = (self.tx_len / width) as u32;
        for _ in 0..32 {
            if tx.remaining(&mut self.io) < count {
                self.burst.complete(&mut self.io, TX)?;
                return self.check_preload(p);
            }
        }
        Err(SsResult::Timeout)
    }

    fn spi_ready(&mut self, p: &Route, tx: bool, rx: bool) -> Ss<bool> {
        let v3 = p.hw.ip == Ip::Spi3;
        if self.io.read(
            self.base
                + if v3 {
                    crate::silicon::layout::spi3::SR
                } else {
                    8
                },
        ) & if v3 { 0x3e0 } else { SPI_ERROR }
            != 0
        {
            return Err(SsResult::Io);
        }
        if !tx || !rx {
            return Ok(false);
        }
        // Reuse the final BSY/EOT and H7 erratum guard, never a data step.
        if !matches!(self.phase, Phase::Drain | Phase::Guard) {
            return Err(SsResult::State);
        }
        self.shift(p)?;
        Ok(self.phase == Phase::Idle)
    }

    pub(super) fn step_dma(&mut self, p: &Route) -> Ss<bool> {
        if !self.burst.started {
            return Err(SsResult::State);
        }
        let tx = self.burst.complete(&mut self.io, TX)?;
        let rx = self.burst.complete(&mut self.io, RX)?;
        let ready = match p.hw.ip {
            Ip::Uart1 | Ip::Uart2 if selected::UART => self.uart_ready(p, tx, rx)?,
            #[cfg(any(test, feature = "ip-i2c1-dma"))]
            Ip::I2C1 if selected::STEP_I2C => self.v1_dma_ready(p, tx, rx)?,
            Ip::I2C2 if selected::STEP_I2C => self.i2c_ready(p, tx, rx)?,
            Ip::Spi1 | Ip::Spi2 | Ip::Spi3 if selected::STEP_SPI => self.spi_ready(p, tx, rx)?,
            _ => return Err(SsResult::State),
        };
        if !ready {
            return Ok(false);
        }
        enable(&mut self.io, p, 0)?;
        #[cfg(any(test, feature = "ip-uart-wire"))]
        if p.single_wire() && self.tx_len != 0 && p.words[1] & 4 != 0 {
            p.wire_select(&mut self.io, false)?;
        }
        let remaining = self.burst.release(&mut self.io, true)?;
        let prefix = self.idle_prefix();
        let left = if prefix {
            remaining.checked_mul(serial_width(p)).ok_or(SsResult::Io)?
        } else {
            remaining
        };
        if left != 0 && (!prefix || left >= self.rx_len) {
            return Err(SsResult::Io);
        }
        self.received = self.rx_len - left;
        if self.received > 0 && !self.extended() {
            let base = self.burst.buffer(&self.io, RX)?;
            let (width, mask) = match p.hw.ip {
                Ip::Uart1 | Ip::Uart2 => (serial_width(p), p.words[5] & 511),
                Ip::Spi1 | Ip::Spi2 | Ip::Spi3 => (p.width(), u32::MAX >> (32 - (p.words[5] & 63))),
                _ => (1, 255),
            };
            for i in 0..self.received {
                self.data[i] =
                    self.io.read_byte(base + i as u32) & (mask >> (8 * (i % width))) as u8;
            }
        }
        self.end_dma();
        Ok(true)
    }
    pub(super) fn end_dma(&mut self) {
        self.burst.started = false;
        self.burst.bound = None;
        self.phase = Phase::Idle;
    }
    pub(super) fn abort_dma(&mut self, p: &Route) -> Ss {
        // A running SPI v3 locks CFG1. Reset it before disabling the streams.
        // If either the peripheral or a DMA line cannot be brought to rest,
        // retain the binding so the manager can retry or quarantine.
        let mut result = Ok(());
        if self.burst.started {
            if p.hw.ip != Ip::Spi3 {
                result = enable(&mut self.io, p, 0)
            }
            let reset = match p.hw.ip {
                // A continuous receive stream shares the UART. Never reset
                // it to cancel TX. Confirm the last stop bit after DMA stop.
                Ip::Uart1 | Ip::Uart2 if p.uart_ring() || p.split_uart() => Ok(()),
                Ip::Uart1 | Ip::Uart2 => p.init(&mut self.io),
                _ => self.abort_routed(p),
            };
            result = result.and(reset).and(enable(&mut self.io, p, 0));
        }
        let quiet = self.burst.release(&mut self.io, false);
        result?;
        quiet?;
        if (p.uart_ring() || p.split_uart())
            && self.burst.started
            && self.tx_len != 0
            && self
                .io
                .read(self.base + if p.hw.ip == Ip::Uart1 { 0 } else { 28 })
                & 64
                == 0
        {
            return Err(SsResult::Busy);
        }
        self.end_dma();
        Ok(())
    }
}

#[cfg(test)]
mod tests;
