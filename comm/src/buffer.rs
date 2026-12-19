use crate::Request;
use ss_core::{Id, Ss, SsResult};
use ss_kernel::CoreState;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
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

/// Stream writes may be partial. Framed writes below are all-or-nothing.
#[derive(Clone, Copy)]
pub struct Stream<const N: usize> {
    bytes: [u8; N],
    head: usize,
    count: usize,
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
            head: 0,
            count: 0,
        }
    }
    pub fn available(&self) -> usize {
        self.count
    }
    pub fn space(&self) -> usize {
        N - self.count
    }
    pub fn write(&mut self, data: &[u8]) -> usize {
        let len = data.len().min(self.space());
        let tail = (self.head + self.count) % N;
        let first = len.min(N - tail);
        self.bytes[tail..tail + first].copy_from_slice(&data[..first]);
        self.bytes[..len - first].copy_from_slice(&data[first..len]);
        self.count += len;
        len
    }
    pub fn read(&mut self, out: &mut [u8]) -> usize {
        let len = out.len().min(self.count);
        let first = len.min(N - self.head);
        out[..first].copy_from_slice(&self.bytes[self.head..self.head + first]);
        out[first..len].copy_from_slice(&self.bytes[..len - first]);
        self.count -= len;
        self.head = (self.head + len) % N;
        len
    }
}
#[derive(Clone, Copy, Default)]
pub struct Messages<const N: usize>(Stream<N>);
impl<const N: usize> Messages<N> {
    pub fn push(&mut self, bytes: &[u8]) -> Ss {
        let len = u16::try_from(bytes.len()).map_err(|_| SsResult::Invalid)?;
        if len == 0 {
            return Err(SsResult::Invalid);
        }
        if self.0.space() < bytes.len() + 2 {
            return Err(SsResult::Full);
        }
        self.0.write(&len.to_le_bytes());
        self.0.write(bytes);
        Ok(())
    }
    pub fn next_len(&self) -> Ss<usize> {
        if self.0.available() < 2 {
            return Err(SsResult::Empty);
        }
        let i = self.0.head;
        Ok(u16::from_le_bytes([self.0.bytes[i], self.0.bytes[(i + 1) % N]]) as usize)
    }
    pub fn pop(&mut self, out: &mut [u8]) -> Ss<usize> {
        let len = self.next_len()?;
        if out.len() < len {
            return Err(SsResult::Overflow);
        }
        if self.0.available() < len + 2 {
            return Err(SsResult::Fault);
        }
        self.0.read(&mut [0; 2]);
        Ok(self.0.read(&mut out[..len]))
    }
}
