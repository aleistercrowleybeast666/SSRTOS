//! Optional controller-private buffers. The runtime maps a
//! logical device to statically allocated windows. No address comes from IPC.
use super::*;
use ss_driver::bus::frame::{Fragment, FramePort, LIMIT};

/// Only the generated platform adapter supplies these addresses. A missing
/// direction is represented by zero. Each used region owns whole cache lines.
#[derive(Clone, Copy)]
pub struct Window {
    pub tx: u32,
    pub rx: u32,
    pub capacity: usize,
}

impl Window {
    fn check(&self, tx: usize, rx: usize) -> Ss {
        let n = self.capacity;
        if !(CAPACITY + 1..=LIMIT).contains(&n) || tx > n || rx > n || tx + rx == 0 {
            return Err(SsResult::Invalid);
        }
        let span = (n as u32).next_multiple_of(32);
        for (active, address) in [(tx != 0, self.tx), (rx != 0, self.rx)] {
            if active && address == 0 {
                return Err(SsResult::Denied);
            }
            if address & 31 != 0 || address.checked_add(span).is_none() {
                return Err(SsResult::State);
            }
        }
        if self.tx != 0 && self.rx != 0 && self.tx.abs_diff(self.rx) < span {
            return Err(SsResult::State);
        }
        Ok(())
    }
}

#[derive(Clone, Copy)]
enum PhaseExt {
    Empty,
    Loading(Transfer),
    Running,
    Draining,
}

pub(super) struct Stream {
    pub(super) window: Window,
    status: PhaseExt,
    position: usize,
    pub(super) reload: usize,
}

impl Stream {
    pub(super) const EMPTY: Self = Self {
        window: Window {
            tx: 0,
            rx: 0,
            capacity: 0,
        },
        status: PhaseExt::Empty,
        position: 0,
        reload: 0,
    };
    pub(super) fn active(&self) -> bool {
        !matches!(self.status, PhaseExt::Empty)
    }
    #[cfg(any(test, feature = "ip-burst", feature = "uart-event-idle"))]
    pub(super) fn draining(&self) -> bool {
        matches!(self.status, PhaseExt::Draining)
    }
    pub(super) fn running(&self) -> bool {
        matches!(self.status, PhaseExt::Running)
    }
}

fn format(p: &Route) -> Ss<(usize, u32)> {
    match p.hw.ip {
        Ip::Spi1 | Ip::Spi2 | Ip::Spi3 => {
            let bits = p.words[5] & 63;
            if !(4..=32).contains(&bits) {
                return Err(SsResult::Invalid);
            }
            Ok((p.width(), u32::MAX >> (32 - bits)))
        }
        Ip::Uart1 | Ip::Uart2 => match p.words[5] & 511 {
            m @ (127 | 255) => Ok((1, m)),
            511 => Ok((2, 511)),
            _ => Err(SsResult::State),
        },
        Ip::I2C1 | Ip::I2C2 => Ok((1, 255)),
        _ => Err(SsResult::Unsupported),
    }
}

impl<R: FrameIo> Controller<'_, R> {
    fn launch(&mut self, op: Transfer) -> Ss {
        self.stream.status = PhaseExt::Running;
        self.stream.position = 0;
        let p = self.route.ok_or(SsResult::State)?;
        #[cfg(any(test, feature = "ip-burst"))]
        if self.dma_for(op.device) {
            return self.start_dma(p, op);
        }
        let _ = op;
        self.begin_routed(p)?;
        #[cfg(any(test, feature = "ip-events"))]
        if p.events() {
            self.arm_events(p)?;
        }
        Ok(())
    }
    fn settled(&mut self, p: &Route) -> Ss<bool> {
        #[cfg(any(test, feature = "ip-events"))]
        if p.events() {
            return self.event_poll(p);
        }
        #[cfg(any(test, feature = "ip-burst"))]
        if self.burst.active() {
            return self.step_dma(p);
        }
        self.advance_routed(p)?;
        Ok(self.phase == Phase::Idle)
    }
}

impl<R: FrameIo> FramePort for Controller<'_, R> {
    fn limit(&self, device: u16) -> usize {
        self.io.frame_window(device).map_or(0, |w| w.capacity)
    }
    fn open(&mut self, op: Transfer, tx: usize) -> Ss {
        if self.armed() || self.stream.active() {
            return Err(SsResult::Busy);
        }
        let window = self
            .io
            .frame_window(op.device)
            .ok_or(SsResult::Unsupported)?;
        window.check(tx, op.receive)?;
        #[cfg(any(test, feature = "ip-burst"))]
        if self.dma_for(op.device) {
            // Check the entire allocation before touching even one TX byte.
            self.check_windows(op, tx, window)?;
        }
        self.resolve(op, tx, window.capacity)?;
        let p = self.route.ok_or(SsResult::Unsupported)?;
        let (width, _) = format(p)?;
        if !(tx | op.receive).is_multiple_of(width) {
            return Err(SsResult::Invalid);
        }
        if matches!(p.hw.ip, Ip::Spi1 | Ip::Spi2 | Ip::Spi3) {
            let half = p.words[5] & 64 != 0;
            if !half && tx != op.receive
                || half && (tx != 0 && op.receive != 0 || tx == 0 && p.hw.ip != Ip::Spi3)
            {
                return Err(SsResult::Invalid);
            }
        }
        self.stream = Stream {
            window,
            status: PhaseExt::Loading(op),
            ..Stream::EMPTY
        };
        self.tx_len = tx;
        self.rx_len = op.receive;
        self.sent = 0;
        self.received = 0;
        self.address = op.endpoint;
        if tx == 0 {
            self.launch(op)?;
        }
        Ok(())
    }
    fn put(&mut self, offset: usize, bytes: &[u8]) -> Ss {
        let PhaseExt::Loading(op) = self.stream.status else {
            return Err(SsResult::State);
        };
        let end = offset.checked_add(bytes.len()).ok_or(SsResult::Invalid)?;
        if self.stream.position != offset
            || bytes.is_empty()
            || bytes.len() > CAPACITY
            || end > self.tx_len
        {
            return Err(SsResult::Invalid);
        }
        let (width, mask) = format(self.route.ok_or(SsResult::State)?)?;
        // Check partial words at their absolute byte position, including a
        // ninth bit split across two uploads. Never scan a whole frame here.
        for (i, &v) in bytes.iter().enumerate() {
            let pos = offset + i;
            if v & !((mask >> (8 * (pos % width))) as u8) != 0 {
                return Err(SsResult::Invalid);
            }
            self.io.write_byte(self.stream.window.tx + pos as u32, v);
        }
        self.stream.position = end;
        if end == self.tx_len {
            self.launch(op)?;
        }
        Ok(())
    }
    fn take(&mut self) -> Ss<Option<Fragment>> {
        let p = self.route.ok_or(SsResult::State)?;
        match self.stream.status {
            PhaseExt::Empty => return Err(SsResult::Stale),
            PhaseExt::Loading(_) => return Ok(None),
            PhaseExt::Running => {
                if !self.settled(p)? {
                    return Ok(None);
                }
                self.stream.status = PhaseExt::Draining;
            }
            PhaseExt::Draining => (),
        }
        if self.received > self.rx_len || self.stream.position > self.received {
            return Err(SsResult::Io);
        }
        let mut part = Fragment {
            total: self.received,
            offset: self.stream.position,
            bytes: [0; CAPACITY],
        };
        let (width, mask) = format(p)?;
        let n = part.size();
        for (i, v) in part.bytes[..n].iter_mut().enumerate() {
            let pos = part.offset + i;
            *v = self.io.read_byte(self.stream.window.rx + pos as u32)
                & (mask >> (8 * (pos % width))) as u8;
        }
        self.stream.position += n;
        if part.last() {
            self.stream = Stream::EMPTY;
        }
        Ok(Some(part))
    }
}

#[cfg(test)]
mod tests;
