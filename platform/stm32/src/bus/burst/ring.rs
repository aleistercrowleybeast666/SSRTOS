//! Continuous UART RX. Each completed half owns a whole 32-byte cache line.
//! An application never sees or writes the DMA allocation. HT and TC are
//! sticky until CPU acknowledgement; missing an edge invalidates a block.
use super::*;
use crate::native::IDLE;
const HALF: usize = 32;
const DMAR: u32 = 1 << 6;

pub struct Binding {
    map: Map,
    slot: u8,
    lane: line::Lane,
    base: u32,
    cr: u32,
    memory: u32,
    legacy: bool,
    #[cfg(any(test, feature = "uart-ring-idle"))]
    idle: bool,
    mask: u16,
}
impl Binding {
    pub fn new(io: &impl FrameIo, map: Map, route: &Route, row: Plan) -> Ss<Self> {
        let legacy = route.hw.ip == Ip::Uart1;
        let mask = route.words[5] & 511;
        if !route.uart_ring()
            || !cfg!(any(test, feature = "uart-ring-idle")) && route.words[5] & IDLE != 0
            || !(matches!(mask, 127 | 255) || mask == 511 && super::serial_width(route) == 2)
            || route.words[1] & 4 == 0
            || row[4] == 0
            || row[7] == 255
            || row[2] == row[4]
            || row[6] == row[7]
        {
            return Err(SsResult::Invalid);
        }
        let memory = io.dma_buffer(row[7]).ok_or(SsResult::State)?;
        if memory & 31 != 0
            || memory.checked_add(64).is_none()
            || map == H743 && !(0x2400_0000..=0x2407_ffc0).contains(&memory)
        {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            map,
            slot: row[4],
            lane: map.lane(row[4], row[5])?,
            base: route.hw.base,
            cr: route.hw.base + if legacy { 20 } else { 8 },
            memory,
            legacy,
            #[cfg(any(test, feature = "uart-ring-idle"))]
            idle: route.words[5] & IDLE != 0,
            mask: mask as u16,
        })
    }
    pub fn frame_bytes(&self) -> usize {
        if cfg!(any(test, feature = "uart-dma9")) && self.mask == 511 {
            2
        } else {
            1
        }
    }
    fn byte_mask(&self, i: usize) -> u8 {
        (self.mask >> (8 * (i % self.frame_bytes()))) as u8
    }
    fn data(&self) -> u32 {
        self.base + if self.legacy { 4 } else { 36 }
    }
    fn status(&self, io: &mut impl Registers) -> u32 {
        io.read(self.base + if self.legacy { 0 } else { 28 })
    }
    fn gate(&self, io: &mut impl Registers, enable: bool) -> Ss {
        let value = if enable { DMAR } else { 0 };
        io.update(self.cr, DMAR, value);
        io.fence();
        if io.read(self.cr) & DMAR != value {
            return Err(SsResult::Fault);
        }
        Ok(())
    }
    fn errors(&self, io: &mut impl Registers) -> Ss {
        match self.status(io) & 15 {
            0 => Ok(()),
            v if v & 8 != 0 => Err(SsResult::Overflow),
            _ => Err(SsResult::Io),
        }
    }
    fn flush(&self, io: &mut impl Registers) {
        // Called only with the DMA lane stopped. ORE/IDLE use SR then DR
        // on legacy parts. No TX flags or TX DMA request bits are touched.
        let sr = self.status(io);
        if self.legacy || sr & 32 != 0 {
            let _ = io.read(self.data());
        }
        if !self.legacy {
            io.write(self.base + 32, 0x1f);
        }
        io.fence();
    }
}

pub struct Stream {
    lease: Option<Lease>,
    active: bool,
    running: bool,
    second: bool,
    bytes: [u8; HALF],
    next: usize,
}
impl Stream {
    pub const fn new() -> Self {
        Self {
            lease: None,
            active: false,
            running: false,
            second: false,
            bytes: [0; HALF],
            next: HALF,
        }
    }
    pub fn active(&self) -> bool {
        self.active
    }
    pub fn start(&mut self, io: &mut impl FrameIo, b: &Binding) -> Ss {
        if self.active {
            return Err(SsResult::Busy);
        }
        b.map.clock(io, b.slot)?;
        if io.read(b.cr) & DMAR != 0 {
            return Err(SsResult::Busy);
        }
        b.lane.ready(io)?;
        b.flush(io);
        if b.map == H743 {
            self.lease = Some(Lease::begin(io, b.memory, 64, Direction::FromDevice)?);
        }
        self.active = true;
        let start = b
            .lane
            .circular(io, b.data(), b.memory, b.frame_bytes())
            .and_then(|_| b.gate(io, true));
        if let Err(e) = start {
            self.stop(io, b)?;
            return Err(e);
        }
        self.running = true;
        Ok(())
    }
    pub fn stop(&mut self, io: &mut impl FrameIo, b: &Binding) -> Ss {
        self.running = false;
        if self.active {
            let gate = b.gate(io, false);
            let lane = b.lane.stop(io, false);
            gate?;
            lane?;
            if let Some(lease) = self.lease.take() {
                lease.complete(io)
            }
            b.flush(io);
        }
        *self = Self::new();
        Ok(())
    }
    /// Drain a short DMA tail only after the current lane has acknowledged
    /// disable. In particular, never equate a live stream's NDTR with a
    /// count of committed bytes in CPU-visible memory.
    #[cfg(any(test, feature = "uart-ring-idle"))]
    fn idle_tail(&mut self, io: &mut impl FrameIo, b: &Binding) -> Ss {
        if !b.idle || b.status(io) & (32 | 16) != 16 {
            return Err(SsResult::WouldBlock);
        }
        let width = b.frame_bytes() as u32;
        let end = (if self.second { 32 } else { 64 }) / width;
        let before = b.lane.remaining(io);
        if before == end {
            return Err(SsResult::WouldBlock);
        }
        if !(end - (32 / width - 1)..end).contains(&before) {
            // At an HT/TC boundary the next call uses the ordinary full
            // half path. Do not acknowledge an edge that we didn't copy.
            if b.lane.half(io, self.second, b.frame_bytes())? {
                return Err(SsResult::WouldBlock);
            }
            return Err(SsResult::Overflow);
        }
        b.gate(io, false)?;
        if b.lane.half(io, self.second, b.frame_bytes())? {
            b.gate(io, true)?;
            return Err(SsResult::WouldBlock);
        }
        let final_count = b.lane.stop(io, true)?;
        if final_count != before {
            return Err(SsResult::Overflow);
        }
        b.errors(io)?;
        if !b.legacy {
            io.write(b.base + 32, 16)
        }
        // On v1 use the prior SR read and the next receive DMA read of DR.
        // A CPU read of DR here could steal the next byte. An empty stream
        // never publishes a packet even if IDLE remains latched.
        if let Some(lease) = &self.lease {
            lease.refresh_rx_half(io, self.second)?
        } else {
            io.fence()
        }
        let length = ((end - final_count) * width) as usize;
        let base = b.memory + u32::from(self.second) * 32;
        for i in 0..length {
            self.bytes[HALF - length + i] = io.read_byte(base + i as u32) & b.byte_mask(i);
        }
        io.fence();
        b.lane.circular(io, b.data(), b.memory, b.frame_bytes())?;
        b.gate(io, true)?;
        b.errors(io)?;
        self.second = false;
        self.next = HALF - length;
        Ok(())
    }
    fn copy(&mut self, io: &mut impl FrameIo, b: &Binding) -> Ss {
        if io.read(b.cr) & DMAR == 0 {
            return Err(SsResult::Io);
        }
        b.errors(io)?;
        if !b.lane.half(io, self.second, b.frame_bytes())? {
            #[cfg(any(test, feature = "uart-ring-idle"))]
            return self.idle_tail(io, b);
            #[cfg(not(any(test, feature = "uart-ring-idle")))]
            return Err(SsResult::WouldBlock);
        }
        if let Some(l) = &self.lease {
            l.refresh_rx_half(io, self.second)?
        } else {
            io.fence()
        }
        let from = b.memory + u32::from(self.second) * 32;
        for (i, byte) in self.bytes.iter_mut().enumerate() {
            *byte = io.read_byte(from + i as u32) & b.byte_mask(i);
        }
        io.fence();
        if !b.lane.half(io, self.second, b.frame_bytes())? {
            return Err(SsResult::Overflow);
        }
        b.lane.acknowledge(io, self.second)?;
        b.errors(io)?;
        self.second = !self.second;
        self.next = 0;
        Ok(())
    }
    pub fn read(&mut self, io: &mut impl FrameIo, b: &Binding, out: &mut [u8]) -> Ss<usize> {
        if !self.running {
            return Err(SsResult::State);
        }
        if out.is_empty() || !out.len().is_multiple_of(b.frame_bytes()) {
            return Err(SsResult::Invalid);
        }
        if self.next == HALF {
            match self.copy(io, b) {
                Ok(()) => {}
                Err(SsResult::WouldBlock) => return Err(SsResult::WouldBlock),
                Err(e) => {
                    // Drop any possibly overwritten data and surface the gap
                    // before accepting a block from the replacement stream.
                    self.stop(io, b)?;
                    self.start(io, b)?;
                    return Err(e);
                }
            }
        }
        let count = out.len().min(HALF - self.next);
        out[..count].copy_from_slice(&self.bytes[self.next..self.next + count]);
        self.next += count;
        Ok(count)
    }
}
impl Default for Stream {
    fn default() -> Self {
        Self::new()
    }
}
