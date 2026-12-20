use ss_core::{Ss, SsResult};

mod records;
pub use records::{RecordFabric, RecordInfo, RecordLayout};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u8)]
pub enum Mode {
    State,
    Queue,
    Event,
    Stream,
    Rpc,
    Buffer,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u8)]
pub enum Policy {
    Reject,
    DropOldest,
    Block,
    Fault,
}

#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct Route {
    pub writer: u8,
    pub source: u16,
    pub reader: u8,
    pub target: u16,
    pub offset: usize,
    pub capacity: usize,
    pub mode: Mode,
    pub policy: Policy,
    pub max_age: u32,
}
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Message {
    pub value: u32,
    pub sequence: u32,
    pub timestamp: u64,
    pub generation: u32,
}
impl Message {
    const EMPTY: Self = Self {
        value: 0,
        sequence: 0,
        timestamp: 0,
        generation: 0,
    };
}
#[derive(Clone, Copy, Debug, Default)]
pub struct Metadata {
    pub published: u32,
    pub consumed: u32,
    pub lost: u32,
    pub invalidations: u32,
}
#[derive(Clone, Copy, Debug)]
pub struct Delivery {
    pub delivered: u32,
    pub failed: u32,
    pub first_error: SsResult,
}
impl Delivery {
    pub fn status(&self) -> Ss {
        if self.failed == 0 && self.delivered != 0 {
            Ok(())
        } else if self.delivered != 0 {
            Err(SsResult::Partial)
        } else if self.failed != 0 {
            Err(self.first_error)
        } else {
            Err(SsResult::Denied)
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Call {
    Idle,
    Queued,
    Dispatched,
    Replied,
}

#[derive(Clone, Copy)]
struct Cursor {
    head: usize,
    len: usize,
    seq: u32,
    call: Call,
    meta: Metadata,
}
impl Cursor {
    const EMPTY: Self = Self {
        head: 0,
        len: 0,
        seq: 0,
        call: Call::Idle,
        meta: Metadata {
            published: 0,
            consumed: 0,
            lost: 0,
            invalidations: 0,
        },
    };
}
/// Exactly one cursor per connection. The immutable route table and payload
/// store are sized at build time. A single core owns the complete transaction.
pub struct Fabric<const C: usize, const W: usize> {
    routes: &'static [Route; C],
    state: [Cursor; C],
    storage: [Message; W],
}
impl<const C: usize, const W: usize> Fabric<C, W> {
    pub const fn new(routes: &'static [Route; C]) -> Self {
        assert!(C <= 32);
        let mut i = 0;
        let mut next = 0;
        while i < C {
            let r = routes[i];
            assert!(r.offset == next && r.capacity > 0 && r.capacity <= W - next);
            assert!(r.reader < 32 && r.writer < 32);
            if matches!(r.mode, Mode::State | Mode::Event | Mode::Rpc) {
                assert!(r.capacity == 1);
            }
            let mut j = 0;
            while j < i {
                assert!(routes[j].reader != r.reader || routes[j].target != r.target);
                j += 1;
            }
            next += r.capacity;
            i += 1;
        }
        assert!(next == W);
        Self {
            routes,
            state: [Cursor::EMPTY; C],
            storage: [Message::EMPTY; W],
        }
    }
    pub fn metadata(&self, index: usize) -> Ss<Metadata> {
        self.state
            .get(index)
            .map(|s| s.meta)
            .ok_or(SsResult::Invalid)
    }
    pub fn input(&self, app: u8, port: u16) -> Ss<usize> {
        self.routes
            .iter()
            .position(|r| r.reader == app && r.target == port)
            .ok_or(SsResult::Denied)
    }
    pub fn ready(&self, app: u8, port: u16) -> Ss<bool> {
        let i = self.input(app, port)?;
        Ok(self.state[i].len != 0)
    }
    pub fn publish(
        &mut self,
        app: u8,
        port: u16,
        value: u32,
        now: u64,
        generation: u32,
        receiving: u32,
    ) -> Delivery {
        let mut report = Delivery {
            delivered: 0,
            failed: 0,
            first_error: SsResult::Ok,
        };
        for i in 0..C {
            let r = self.routes[i];
            if r.writer != app || r.source != port {
                continue;
            }
            let status = if receiving & (1 << r.reader) == 0 {
                Err(SsResult::State)
            } else {
                self.send(i, r, value, now, generation)
            };
            match status {
                Ok(()) => report.delivered |= 1 << i,
                Err(e) => {
                    if report.failed == 0 {
                        report.first_error = e;
                    }
                    report.failed |= 1 << i;
                }
            }
        }
        report
    }
    fn send(&mut self, i: usize, r: Route, mut value: u32, now: u64, generation: u32) -> Ss {
        let s = &mut self.state[i];
        if r.mode == Mode::Stream && value > 255 {
            return Err(SsResult::Invalid);
        }
        if r.mode == Mode::Rpc && s.call != Call::Idle {
            return Err(SsResult::Busy);
        }
        if r.mode == Mode::Event && value == 0 {
            return Err(SsResult::Invalid);
        }
        if s.len == r.capacity {
            match r.mode {
                Mode::State => {}
                Mode::Event => value |= self.storage[r.offset].value,
                _ => match r.policy {
                    Policy::Reject => return Err(SsResult::Full),
                    Policy::Block => return Err(SsResult::WouldBlock),
                    Policy::Fault => return Err(SsResult::Fault),
                    Policy::DropOldest => s.meta.lost = s.meta.lost.saturating_add(1),
                },
            }
            s.head = (s.head + 1) % r.capacity;
            s.len -= 1;
        }
        if r.mode == Mode::Rpc {
            if s.seq == u32::MAX {
                return Err(SsResult::Exhausted);
            }
            s.call = Call::Queued;
        }
        s.seq = s.seq.wrapping_add(1);
        s.meta.published = s.meta.published.saturating_add(1);
        let slot = r.offset + (s.head + s.len) % r.capacity;
        self.storage[slot] = Message {
            value,
            sequence: s.seq,
            timestamp: now,
            generation,
        };
        s.len += 1;
        Ok(())
    }
    pub fn take(&mut self, app: u8, port: u16, now: u64) -> Ss<Message> {
        let i = self.input(app, port)?;
        let r = self.routes[i];
        let s = &mut self.state[i];
        if s.len == 0 {
            return Err(SsResult::Empty);
        }
        let msg = self.storage[r.offset + s.head];
        let age = now.checked_sub(msg.timestamp).ok_or(SsResult::Stale)?;
        if r.mode != Mode::State {
            s.head = (s.head + 1) % r.capacity;
            s.len -= 1;
        }
        if r.max_age != 0 && age > u64::from(r.max_age) {
            if r.mode == Mode::State {
                s.len = 0;
            }
            s.meta.lost = s.meta.lost.saturating_add(1);
            s.call = Call::Idle;
            return Err(SsResult::Expired);
        }
        s.meta.consumed = s.meta.consumed.saturating_add(1);
        if r.mode == Mode::Rpc {
            s.call = Call::Dispatched;
        }
        Ok(msg)
    }
    pub fn reply(&mut self, app: u8, port: u16, sequence: u32, value: u32, now: u64) -> Ss {
        let i = self.input(app, port)?;
        let r = self.routes[i];
        let s = &mut self.state[i];
        if r.mode != Mode::Rpc || s.call != Call::Dispatched || s.seq != sequence {
            return Err(SsResult::Stale);
        }
        self.storage[r.offset].value = value;
        self.storage[r.offset].timestamp = now;
        s.call = Call::Replied;
        Ok(())
    }
    pub fn collect(&mut self, app: u8, port: u16, now: u64) -> Ss<Message> {
        let i = self
            .routes
            .iter()
            .position(|r| r.writer == app && r.source == port && r.mode == Mode::Rpc)
            .ok_or(SsResult::Denied)?;
        let r = self.routes[i];
        let s = &mut self.state[i];
        let reply = self.storage[r.offset];
        if s.call == Call::Idle {
            return Err(SsResult::Empty);
        }
        let age = now.checked_sub(reply.timestamp).ok_or(SsResult::Stale)?;
        if r.max_age != 0 && age > u64::from(r.max_age) {
            s.call = Call::Idle;
            s.len = 0;
            return Err(SsResult::Expired);
        }
        if s.call != Call::Replied {
            return Err(SsResult::WouldBlock);
        }
        s.call = Call::Idle;
        Ok(reply)
    }
    /// Dispatched and replied calls can outlive the request queue entry.
    pub fn pending(&self, app: u8) -> bool {
        self.routes.iter().zip(&self.state).any(|(r, s)| {
            (r.writer == app || r.reader == app) && (s.len != 0 || s.call != Call::Idle)
        })
    }
    /// Invalidates both pending inputs and published outputs, including RPCs.
    /// The returned mask indexes affected connections for waiter cancellation.
    pub fn reset_app(&mut self, app: u8) -> u32 {
        let mut mask = 0;
        for (i, r) in self.routes.iter().enumerate() {
            if r.writer == app || r.reader == app {
                let s = &mut self.state[i];
                s.len = 0;
                s.head = 0;
                s.call = Call::Idle;
                s.meta.invalidations = s.meta.invalidations.saturating_add(1);
                mask |= 1 << i;
            }
        }
        mask
    }
}
