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
    mask: u8,
}
impl Binding {
    pub fn new(io: &impl FrameIo, map: Map, route: &Route, row: Plan) -> Ss<Self> {
        let legacy = route.hw.ip == Ip::Uart1;
        let mask = route.words[5] & 511;
        if !route.uart_ring()
            || route.words[5] & IDLE != 0
            || !matches!(mask, 127 | 255)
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
            mask: mask as u8,
        })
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
            .circular(io, b.data(), b.memory)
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
    fn copy(&mut self, io: &mut impl FrameIo, b: &Binding) -> Ss {
        if io.read(b.cr) & DMAR == 0 {
            return Err(SsResult::Io);
        }
        b.errors(io)?;
        if !b.lane.half(io, self.second)? {
            return Err(SsResult::WouldBlock);
        }
        if let Some(l) = &self.lease {
            l.refresh_rx_half(io, self.second)?
        } else {
            io.fence()
        }
        let from = b.memory + u32::from(self.second) * 32;
        for (i, byte) in self.bytes.iter_mut().enumerate() {
            *byte = io.read_byte(from + i as u32) & b.mask;
        }
        io.fence();
        if !b.lane.half(io, self.second)? {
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
        if out.is_empty() {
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
