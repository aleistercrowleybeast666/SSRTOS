use crate::Request;
use ss_core::{Id, Ss, SsResult};
use ss_kernel::CoreState;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Overflow {
    Reject,
    DropOldest,
    Block,
    Fault,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Delivery {
    Sent,
    Replaced,
    Waiting,
}

#[derive(Clone, Copy, Debug)]
pub struct Queue<T: Copy, const N: usize> {
    data: [Option<T>; N],
    head: usize,
    count: usize,
    policy: Overflow,
    dropped: u32,
}
impl<T: Copy, const N: usize> Queue<T, N> {
    pub const fn new(policy: Overflow) -> Self {
        assert!(N > 0);
        Self {
            data: [None; N],
            head: 0,
            count: 0,
            policy,
            dropped: 0,
        }
    }
    pub fn len(&self) -> usize {
        self.count
    }
    pub fn is_full(&self) -> bool {
        self.count == N
    }
    pub fn is_empty(&self) -> bool {
        self.count == 0
    }
    pub fn dropped(&self) -> u32 {
        self.dropped
    }
    pub fn clear(&mut self) {
        self.head = 0;
        self.count = 0;
    }
    pub fn peek(&self) -> Ss<T> {
        if self.count == 0 {
            return Err(SsResult::Empty);
        }
        self.data[self.head].ok_or(SsResult::Fault)
    }
    pub fn push(&mut self, value: T) -> Ss<Delivery> {
        let mut result = Delivery::Sent;
        if self.is_full() {
            match self.policy {
                Overflow::Reject => return Err(SsResult::Full),
                Overflow::Block => return Err(SsResult::WouldBlock),
                Overflow::Fault => return Err(SsResult::Fault),
                Overflow::DropOldest => {
                    self.pop()?;
                    self.dropped = self.dropped.saturating_add(1);
                    result = Delivery::Replaced;
                }
            }
        }
        self.data[(self.head + self.count) % N] = Some(value);
        self.count += 1;
        Ok(result)
    }
    pub fn pop(&mut self) -> Ss<T> {
        if self.count == 0 {
            return Err(SsResult::Empty);
        }
        let value = self.data[self.head].take().ok_or(SsResult::Fault)?;
        self.head = (self.head + 1) % N;
        self.count -= 1;
        Ok(value)
    }
    /// Waiting never consumes the caller's message. Retry with the remaining
    /// time after a signal. No reference to user memory survives this call.
    pub fn send<const TCB: usize>(
        &mut self,
        core: &mut CoreState<TCB>,
        keys: QueueKeys,
        request: Request,
        value: T,
    ) -> Ss<Delivery> {
        match self.push(value) {
            Err(SsResult::WouldBlock) => {
                request.block(core, keys.writable)?;
                Ok(Delivery::Waiting)
            }
            Ok(d) => {
                core.signal(keys.readable);
                Ok(d)
            }
            Err(e) => Err(e),
        }
    }
    pub fn receive<const TCB: usize>(
        &mut self,
        core: &mut CoreState<TCB>,
        keys: QueueKeys,
        request: Request,
    ) -> Ss<Option<T>> {
        match self.pop() {
            Err(SsResult::Empty) => {
                request.block(core, keys.readable)?;
                Ok(None)
            }
            Ok(value) => {
                core.signal(keys.writable);
                Ok(Some(value))
            }
            Err(e) => Err(e),
        }
    }
}
#[derive(Clone, Copy)]
pub struct QueueKeys {
    pub readable: Id,
    pub writable: Id,
}
pub type Mailbox<T> = Queue<T, 1>;

/// Indices for one statically assigned byte range. The firmware builder packs
/// objects of different capacities into a single fixed array without padding.
#[derive(Clone, Copy, Default)]
pub struct ByteCursor {
    head: usize,
    count: usize,
}

impl ByteCursor {
    pub const fn new() -> Self {
        Self { head: 0, count: 0 }
    }

    pub fn available(&self) -> usize {
        self.count
    }

    pub fn bind<'a>(&'a mut self, bytes: &'a mut [u8]) -> Ss<ByteRing<'a>> {
        if self.head >= bytes.len() || self.count > bytes.len() {
            return Err(SsResult::Invalid);
        }
        Ok(ByteRing {
            position: self,
            bytes,
        })
    }

    pub fn next_len(&self, bytes: &[u8]) -> Ss<usize> {
        if self.head >= bytes.len() || self.count > bytes.len() {
            return Err(SsResult::Invalid);
        }
        if self.count == 0 {
            return Err(SsResult::Empty);
        }
        if self.count < 2 {
            return Err(SsResult::Fault);
        }
        let header = [bytes[self.head], bytes[(self.head + 1) % bytes.len()]];
        let len = usize::from(u16::from_le_bytes(header));
        if len == 0 || len > self.count - 2 {
            return Err(SsResult::Fault);
        }
        Ok(len)
    }
}

/// A cursor is always bound to the same exclusive backing region until reset.
/// Use stream methods OR message methods for one object, never mix formats.
pub struct ByteRing<'a> {
    position: &'a mut ByteCursor,
    bytes: &'a mut [u8],
}

impl ByteRing<'_> {
    pub fn space(&self) -> usize {
        self.bytes.len() - self.position.count
    }

    pub fn write(&mut self, data: &[u8]) -> usize {
        let size = self.bytes.len();
        let len = data.len().min(self.space());
        let tail = (self.position.head + self.position.count) % size;
        let first = len.min(size - tail);
        self.bytes[tail..tail + first].copy_from_slice(&data[..first]);
        self.bytes[..len - first].copy_from_slice(&data[first..len]);
        self.position.count += len;
        len
    }

    pub fn read(&mut self, out: &mut [u8]) -> usize {
        let size = self.bytes.len();
        let head = self.position.head;
        let len = out.len().min(self.position.count);
        let first = len.min(size - head);
        out[..first].copy_from_slice(&self.bytes[head..head + first]);
        out[first..len].copy_from_slice(&self.bytes[..len - first]);
        self.position.count -= len;
        self.position.head = (head + len) % size;
        len
    }

    pub fn push(&mut self, data: &[u8]) -> Ss {
        let len = u16::try_from(data.len()).map_err(|_| SsResult::Invalid)?;
        if len == 0 {
            return Err(SsResult::Invalid);
        }
        if self.space() < data.len() + 2 {
            return Err(SsResult::Full);
        }
        self.write(&len.to_le_bytes());
        self.write(data);
        Ok(())
    }

    pub fn next_len(&self) -> Ss<usize> {
        self.position.next_len(self.bytes)
    }

    pub fn pop(&mut self, out: &mut [u8]) -> Ss<usize> {
        let len = self.next_len()?;
        if out.len() < len {
            return Err(SsResult::Overflow);
        }
        self.read(&mut [0; 2]);
        Ok(self.read(&mut out[..len]))
    }
}

/// Stream writes may be partial. Framed writes below are all-or-nothing.
#[derive(Clone, Copy)]
pub struct Stream<const N: usize> {
    bytes: [u8; N],
    position: ByteCursor,
}
impl<const N: usize> Default for Stream<N> {
    fn default() -> Self {
        Self::new()
    }
}
impl<const N: usize> Stream<N> {
    pub const fn new() -> Self {
        assert!(N > 0);
        Self {
            bytes: [0; N],
            position: ByteCursor::new(),
        }
    }
    fn ring(&mut self) -> ByteRing<'_> {
        // The size of the backing array cannot change.
        ByteRing {
            position: &mut self.position,
            bytes: &mut self.bytes,
        }
    }
    pub fn available(&self) -> usize {
        self.position.available()
    }
    pub fn space(&self) -> usize {
        N - self.available()
    }
    pub fn write(&mut self, data: &[u8]) -> usize {
        self.ring().write(data)
    }
    pub fn read(&mut self, out: &mut [u8]) -> usize {
        self.ring().read(out)
    }
}
#[derive(Clone, Copy, Default)]
pub struct Messages<const N: usize>(Stream<N>);
impl<const N: usize> Messages<N> {
    pub fn push(&mut self, bytes: &[u8]) -> Ss {
        self.0.ring().push(bytes)
    }
    pub fn next_len(&self) -> Ss<usize> {
        self.0.position.next_len(&self.0.bytes)
    }
    pub fn pop(&mut self, out: &mut [u8]) -> Ss<usize> {
        self.0.ring().pop(out)
    }
}
