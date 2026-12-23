//! Interrupt-fed receive FIFO for a single application. Reads may overlap
//! transmit DMA because RX touches neither the TX lease nor its request.
use super::{Ss, SsResult};

pub const CAPACITY: usize = 64;

pub trait Input {
    /// Drop stale hardware data and re-enable reception.
    fn arm(&mut self) -> Ss;
    fn stop(&mut self) -> Ss;
    fn receive(&mut self) -> Ss<u8>;
    fn framed(&self) -> bool {
        false
    }
    fn idle(&self) -> bool {
        false
    }
}

pub struct Receiver {
    bytes: [u8; CAPACITY],
    // Bit n marks the end of a record after the (n+1)th unread byte.
    ends: u64,
    head: usize,
    len: usize,
    gap: Option<SsResult>,
    owned: bool,
}
impl Default for Receiver {
    fn default() -> Self {
        Self::new()
    }
}
impl Receiver {
    pub const fn new() -> Self {
        Self {
            bytes: [0; CAPACITY],
            head: 0,
            ends: 0,
            len: 0,
            gap: None,
            owned: false,
        }
    }
    pub fn active(&self) -> bool {
        self.owned
    }
    pub fn start(&mut self, line: &mut impl Input) -> Ss {
        if self.owned {
            return Err(SsResult::State);
        }
        line.arm()?;
        self.owned = true;
        Ok(())
    }
    pub fn stop(&mut self, line: &mut impl Input) -> Ss {
        line.stop()?;
        *self = Self::new();
        Ok(())
    }
    /// Service only one datum per interrupt. On overflow or a line error,
    /// stop receiving until the reader has consumed the gap indication.
    pub fn irq(&mut self, line: &mut impl Input) -> Ss {
        if !self.owned || self.gap.is_some() {
            return line.stop();
        }
        let reason = match line.receive() {
            Err(SsResult::WouldBlock) => {
                if line.idle() && self.len > 0 {
                    self.ends |= 1u64 << (self.len - 1)
                }
                return Ok(());
            }
            Err(e) => e,
            Ok(_) if self.len == CAPACITY => SsResult::Overflow,
            Ok(byte) => {
                self.bytes[(self.head + self.len) % CAPACITY] = byte;
                self.len += 1;
                if line.idle() || self.len == CAPACITY {
                    self.ends |= 1u64 << (self.len - 1)
                }
                return Ok(());
            }
        };
        self.gap = Some(reason);
        line.stop()
    }
    /// Preserve byte order across a ring wrap. No data from after a gap
    /// accompanies a successful read of the preceding valid prefix.
    pub fn read(&mut self, line: &mut impl Input, out: &mut [u8]) -> Ss<usize> {
        if !self.owned {
            return Err(SsResult::State);
        }
        if out.is_empty() {
            return Err(SsResult::Invalid);
        }
        if self.len == 0 {
            if let Some(reason) = self.gap {
                line.arm()?;
                self.gap = None;
                return Err(reason);
            }
            return Err(SsResult::WouldBlock);
        }
        let mut n = self.len.min(out.len());
        if line.framed() {
            if self.ends != 0 {
                n = n.min(self.ends.trailing_zeros() as usize + 1);
            } else if self.gap.is_none() {
                return Err(SsResult::WouldBlock);
            }
        }
        self.ends = self.ends.checked_shr(n as u32).unwrap_or(0);
        let first = n.min(CAPACITY - self.head);
        out[..first].copy_from_slice(&self.bytes[self.head..self.head + first]);
        out[first..n].copy_from_slice(&self.bytes[..n - first]);
        self.head = (self.head + n) % CAPACITY;
        self.len -= n;
        Ok(n)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Framed {
        byte: Option<u8>,
        idle: bool,
    }
    impl Input for Framed {
        fn arm(&mut self) -> Ss {
            Ok(())
        }
        fn stop(&mut self) -> Ss {
            Ok(())
        }
        fn receive(&mut self) -> Ss<u8> {
            self.byte.take().ok_or(SsResult::WouldBlock)
        }
        fn framed(&self) -> bool {
            true
        }
        fn idle(&self) -> bool {
            self.idle
        }
    }
    #[test]
    fn idle_markers_survive_short_reads_and_physical_wrap() {
        let mut line = Framed {
            byte: None,
            idle: false,
        };
        let mut rx = Receiver::new();
        rx.start(&mut line).unwrap();
        let mut out = [0; CAPACITY];
        for seq in 0..40 {
            line.byte = Some(seq);
            line.idle = false;
            rx.irq(&mut line).unwrap();
            assert_eq!(rx.read(&mut line, &mut out), Err(SsResult::WouldBlock));
            line.byte = Some(seq + 1);
            rx.irq(&mut line).unwrap();
            line.idle = true;
            rx.irq(&mut line).unwrap();
            line.byte = Some(100);
            rx.irq(&mut line).unwrap();
            assert_eq!(rx.read(&mut line, &mut out[..1]), Ok(1));
            assert_eq!(out[0], seq);
            assert_eq!(rx.read(&mut line, &mut out), Ok(1));
            assert_eq!(out[0], seq + 1);
            assert_eq!(rx.read(&mut line, &mut out), Ok(1));
            assert_eq!(out[0], 100);
        }
        line.idle = false;
        for n in 0..CAPACITY {
            line.byte = Some(n as u8);
            rx.irq(&mut line).unwrap();
        }
        assert_eq!(rx.read(&mut line, &mut out), Ok(CAPACITY));
        assert_eq!(rx.read(&mut line, &mut out), Err(SsResult::WouldBlock));
    }
    #[derive(Default)]
    struct Port {
        sample: Option<Ss<u8>>,
        stuck: bool,
        armed: bool,
        reads: usize,
    }
    impl Input for Port {
        fn arm(&mut self) -> Ss {
            if self.stuck {
                return Err(SsResult::Busy);
            }
            self.armed = true;
            self.sample = None;
            Ok(())
        }
        fn stop(&mut self) -> Ss {
            if self.stuck {
                return Err(SsResult::Fault);
            }
            self.armed = false;
            self.sample = None;
            Ok(())
        }
        fn receive(&mut self) -> Ss<u8> {
            self.reads += 1;
            self.sample.take().unwrap_or(Err(SsResult::WouldBlock))
        }
    }
    fn start() -> (Receiver, Port) {
        let mut serial = Port::default();
        let mut queue = Receiver::new();
        queue.start(&mut serial).unwrap();
        (queue, serial)
    }

    #[test]
    fn preserves_prefix_and_signals_a_gap_before_rearming() {
        let (mut q, mut p) = start();
        for b in 0..65 {
            p.sample = Some(Ok(b));
            q.irq(&mut p).unwrap();
        }
        assert_eq!(p.reads, 65);
        assert!(!p.armed);
        // A late pending IRQ must not append or clear the overflow.
        p.sample = Some(Ok(99));
        q.irq(&mut p).unwrap();
        assert_eq!(p.reads, 65);
        let mut buf = [0; 64];
        assert_eq!(q.read(&mut p, &mut buf), Ok(64));
        for (i, b) in buf.iter().enumerate() {
            assert_eq!(i, *b as usize);
        }
        assert!(!p.armed);
        assert_eq!(q.read(&mut p, &mut buf), Err(SsResult::Overflow));
        assert!(p.armed);
        assert_eq!(q.read(&mut p, &mut buf), Err(SsResult::WouldBlock));
    }

    #[test]
    fn repeated_wrap_does_not_reorder_bytes_or_overwrite_short_output() {
        let (mut q, mut p) = start();
        let mut reader = 0u8;
        let mut writer = 0u8;
        for _ in 0..100 {
            for _ in 0..39 {
                p.sample = Some(Ok(writer));
                q.irq(&mut p).unwrap();
                writer = writer.wrapping_add(1);
            }
            let mut out = [0xa5; 24];
            for size in [17, 22] {
                out.fill(0xa5);
                assert_eq!(q.read(&mut p, &mut out[..size]), Ok(size));
                for &b in &out[..size] {
                    assert_eq!(b, reader);
                    reader = reader.wrapping_add(1);
                }
                assert_eq!(out[size], 0xa5);
            }
        }
        assert!(p.armed);
    }

    #[test]
    fn restart_removes_old_data_and_stale_errors() {
        let (mut q, mut p) = start();
        p.sample = Some(Ok(0x77));
        q.irq(&mut p).unwrap();
        p.sample = Some(Err(SsResult::Io));
        q.irq(&mut p).unwrap();
        assert!(!p.armed);
        p.stuck = true;
        assert_eq!(q.stop(&mut p), Err(SsResult::Fault));
        assert!(q.active());
        p.stuck = false;
        q.stop(&mut p).unwrap();
        assert!(!q.active());
        p.sample = Some(Ok(42));
        q.start(&mut p).unwrap();
        q.irq(&mut p).unwrap();
        let mut out = [0u8; 1];
        assert_eq!(q.read(&mut p, &mut out), Err(SsResult::WouldBlock));
        p.sample = Some(Err(SsResult::Io));
        q.irq(&mut p).unwrap();
        p.stuck = true;
        assert_eq!(q.read(&mut p, &mut out), Err(SsResult::Busy));
        p.stuck = false;
        assert_eq!(q.read(&mut p, &mut out), Err(SsResult::Io));
    }
}
