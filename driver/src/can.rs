//! Three physical TX buffers, three retained completions, no pointers into applications.
//! A ticket is consumed only on a terminal status read. An accepted abort is
//! not a completion and never overrides evidence that a frame was sent.
use ss_core::{reached, Ss, SsResult, Tick, MAX_INTERVAL};

pub const EXTENDED: u32 = 1 << 31;
pub const FD: u8 = 1;
pub const BRS: u8 = 2;
pub const ESI: u8 = 4;
pub const DLC: [u8; 16] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64];

pub const fn valid_id(key: u32) -> bool {
    key <= 0x7ff || (key >= EXTENDED && key <= EXTENDED + 0x1fff_ffff)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(C)]
pub struct Frame {
    /// Low 11 bits, or bit 31 plus the low 29 bits. IDE is part of authority.
    pub id: u32,
    pub length: u8,
    pub flags: u8,
    pub reserved: u16,
    pub data: [u8; 64],
}
impl Frame {
    pub const EMPTY: Self = Self {
        id: 0,
        length: 0,
        flags: 0,
        reserved: 0,
        data: [0; 64],
    };
    pub fn dlc(&self, fd: bool, brs: bool) -> Ss<u8> {
        if !valid_id(self.id)
            || self.reserved != 0
            || self.flags & !(FD | BRS) != 0
            || (self.flags & FD == 0 && (self.length > 8 || self.flags != 0))
            || (self.flags & FD != 0 && !fd)
            || (self.flags & BRS != 0 && !brs)
        {
            return Err(SsResult::Invalid);
        }
        DLC.iter()
            .position(|&n| n == self.length)
            .map(|v| v as u8)
            .ok_or(SsResult::Invalid)
    }
}
const _: () = assert!(core::mem::size_of::<Frame>() == 72);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Sample {
    Pending,
    Sent,
    Arbitration,
    Error,
    Cancelled,
    Indeterminate,
}

/// Final or in-progress status. All values are part of the public wire contract.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum TxState {
    Pending = 0,
    Sent = 1,
    Arbitration = 2,
    Error = 3,
    Cancelled = 4,
    Timeout = 5,
    BusOff = 6,
    Disturbed = 7,
    Cancelling = 8,
    Isolated = 9,
    Retrying = 10,
}
impl TxState {
    pub fn terminal(self) -> bool {
        !matches!(self, Self::Pending | Self::Cancelling | Self::Retrying)
    }
}

pub trait TxPort {
    /// A successful submission only means ownership has reached the controller.
    /// The implementation must never use a mailbox in `taken`.
    fn submit(&mut self, frame: &Frame, taken: u8) -> Ss<u8>;
    fn sample(&mut self, index: u8) -> Sample;
    fn bus_off(&mut self) -> bool;
    fn abort(&mut self, mask: u8);
    /// Stop bus access, fail closed if any controller state cannot be cleared.
    fn retire(&mut self) -> Ss;
    fn isolate(&mut self);
}

#[derive(Clone, Copy)]
pub struct Request {
    pub thread: u8,
    pub now: Tick,
    pub interval: Tick,
    pub retries: u8,
    pub detached: bool,
}
#[derive(Clone, Copy, Debug)]
struct Entry {
    token: u32,
    deadline: Tick,
    next: Tick,
    thread: u8,
    mailbox: u8,
    attempts: u8,
    retries: u8,
    detached: bool,
    state: TxState,
    cause: TxState,
}
impl Entry {
    const EMPTY: Self = Self {
        token: 0,
        deadline: 0,
        next: 0,
        thread: 0,
        mailbox: 0,
        attempts: 0,
        retries: 0,
        detached: false,
        state: TxState::Pending,
        cause: TxState::Pending,
    };
    fn active(&self) -> bool {
        self.token != 0 && !self.state.terminal()
    }
    fn mailbox_bit(&self) -> u8 {
        if self.active() && self.state != TxState::Retrying {
            1 << self.mailbox
        } else {
            0
        }
    }
    fn finish(&mut self, state: TxState) {
        self.state = state;
        if self.detached {
            self.token = 0
        }
    }
    fn cancel(&mut self, port: &mut impl TxPort, now: Tick, cause: TxState) {
        if self.state == TxState::Retrying {
            self.cause = cause;
            self.finish(cause);
        } else if self.state == TxState::Pending {
            self.state = TxState::Cancelling;
            self.cause = cause;
            self.next = now.wrapping_add(2);
            port.abort(self.mailbox_bit());
        }
    }
}

/// RETAIN = 0 for one-shot and hardware retransmission. Only bounded
/// software retries retain a private frame per outstanding transaction.
pub struct Engine<const RETAIN: usize> {
    entries: [Entry; 3],
    copies: [Frame; RETAIN],
    sequence: u32,
    isolated: bool,
    stopped: bool,
    off: bool,
}
impl<const RETAIN: usize> Default for Engine<RETAIN> {
    fn default() -> Self {
        Self::new()
    }
}
impl<const RETAIN: usize> Engine<RETAIN> {
    pub const fn new() -> Self {
        assert!(RETAIN == 0 || RETAIN == 3);
        Self {
            entries: [Entry::EMPTY; 3],
            copies: [Frame::EMPTY; RETAIN],
            sequence: 0,
            isolated: false,
            stopped: false,
            off: false,
        }
    }
    pub fn isolated(&self) -> bool {
        self.isolated
    }
    pub fn stopped(&self) -> bool {
        self.stopped
    }
    pub fn bus_off(&self) -> bool {
        self.off
    }
    pub fn pending(&self, thread: Option<u8>) -> bool {
        self.isolated
            || self
                .entries
                .iter()
                .any(|s| s.active() && thread.is_none_or(|t| s.thread == t))
    }
    pub fn arm(&mut self, result: Ss) -> Ss {
        if self.isolated || !self.stopped {
            return Err(SsResult::State);
        }
        if result.is_err() {
            self.isolated = true;
        } else {
            self.stopped = false;
            self.off = false;
        }
        result
    }
    fn taken(&self) -> u8 {
        self.entries.iter().fold(0, |m, s| m | s.mailbox_bit())
    }
    pub fn quarantine(&mut self, port: &mut impl TxPort) {
        port.isolate();
        self.isolated = true;
        for s in &mut self.entries {
            if s.active() {
                s.finish(TxState::Isolated);
            }
        }
    }
    pub fn submit(&mut self, port: &mut impl TxPort, request: Request, frame: &Frame) -> Ss<u32> {
        self.submit_for(port, request, frame, 0, 1)
    }
    /// A controller gets a disjoint interleaved sequence of opaque tokens.
    /// The static (row, count) never changes while a firmware image runs.
    pub fn submit_for(
        &mut self,
        port: &mut impl TxPort,
        request: Request,
        frame: &Frame,
        row: u32,
        count: u32,
    ) -> Ss<u32> {
        if row >= count
            || count > 3
            || request.interval == 0
            || request.interval > MAX_INTERVAL
            || request.retries > 15
            || (request.retries != 0 && RETAIN != 3)
        {
            return Err(SsResult::Invalid);
        }
        self.tick(port, request.now);
        if self.isolated || self.stopped {
            return Err(SsResult::State);
        }
        if self.off || port.bus_off() {
            self.off = true;
            return Err(SsResult::Io);
        }
        let pos = self
            .entries
            .iter()
            .position(|s| s.token == 0)
            .ok_or(SsResult::WouldBlock)?;
        let step = if self.sequence == 0 { row + 1 } else { count };
        let token = self.sequence.checked_add(step).ok_or(SsResult::Exhausted)?;
        let taken = self.taken();
        let index = port.submit(frame, taken)?;
        if index >= 3 || taken & (1 << index) != 0 {
            self.quarantine(port);
            return Err(SsResult::Io);
        }
        self.sequence = token;
        self.entries[pos] = Entry {
            token,
            deadline: request.now.wrapping_add(request.interval),
            thread: request.thread,
            mailbox: index,
            attempts: 1,
            retries: request.retries,
            detached: request.detached,
            ..Entry::EMPTY
        };
        if request.retries != 0 {
            self.copies[pos] = *frame;
        }
        Ok(token)
    }
    /// Process at most three slots. No retry loops in interrupt or SVC context.
    pub fn tick(&mut self, port: &mut impl TxPort, now: Tick) {
        if self.isolated || self.stopped || !self.entries.iter().any(Entry::active) {
            return;
        }
        self.off |= port.bus_off();
        for index in 0..3 {
            if !self.entries[index].active() {
                continue;
            }
            if !self.advance(port, now, index) {
                self.quarantine(port);
                break;
            }
        }
    }
    fn advance(&mut self, port: &mut impl TxPort, now: Tick, index: usize) -> bool {
        let taken = self.taken();
        let s = &mut self.entries[index];
        let due = reached(now, s.deadline);
        if s.state == TxState::Retrying {
            if self.off {
                s.finish(TxState::BusOff);
            } else if due {
                s.finish(TxState::Timeout);
            } else if reached(now, s.next) {
                match port.submit(&self.copies[index], taken) {
                    Ok(mailbox) if mailbox < 3 && taken & (1 << mailbox) == 0 => {
                        s.mailbox = mailbox;
                        s.attempts += 1;
                        s.state = TxState::Pending;
                    }
                    Err(SsResult::WouldBlock) => {}
                    Err(_) => s.finish(TxState::Error),
                    _ => return false,
                }
            }
            return true;
        }
        let obs = port.sample(s.mailbox);
        if obs == Sample::Sent {
            // Hardware success wins a cancellation race. The fourth status
            // word preserves the abort cause, if any, for application policy.
            s.finish(TxState::Sent);
        } else if s.state == TxState::Cancelling {
            if obs != Sample::Pending {
                s.finish(s.cause)
            } else if reached(now, s.next) {
                return false;
            }
        } else if obs == Sample::Pending {
            if self.off {
                s.cancel(port, now, TxState::BusOff)
            } else if due {
                s.cancel(port, now, TxState::Timeout)
            }
        } else if self.off {
            s.finish(TxState::BusOff)
        } else if s.attempts <= s.retries && !due && obs != Sample::Cancelled {
            s.next = now.wrapping_add(1);
            s.state = TxState::Retrying;
        } else {
            s.finish(match obs {
                Sample::Arbitration => TxState::Arbitration,
                Sample::Error => TxState::Error,
                Sample::Cancelled => TxState::Cancelled,
                _ => TxState::Disturbed,
            });
        }
        true
    }
    fn lookup(&mut self, thread: u8, token: u32) -> Ss<&mut Entry> {
        self.entries
            .iter_mut()
            .find(|s| token != 0 && s.token == token && !s.detached && s.thread == thread)
            .ok_or(SsResult::Stale)
    }
    pub fn status(&mut self, thread: u8, token: u32) -> Ss<[u32; 4]> {
        let s = self.lookup(thread, token)?;
        let status = [
            s.state as u32,
            u32::from(s.attempts),
            u32::from(s.mailbox),
            s.cause as u32,
        ];
        if s.state.terminal() {
            *s = Entry::EMPTY;
        }
        Ok(status)
    }
    pub fn cancel(&mut self, port: &mut impl TxPort, thread: u8, token: u32, now: Tick) -> Ss {
        let s = self.lookup(thread, token)?;
        if s.state.terminal() {
            return Err(SsResult::State);
        }
        s.cancel(port, now, TxState::Cancelled);
        Ok(())
    }
    /// Thread exits may not discard a sibling's transactions. Application
    /// stops additionally scrub RX hardware and require a fresh activation.
    pub fn revoke(&mut self, port: &mut impl TxPort, thread: Option<u8>) -> Ss {
        if self.isolated {
            return Err(SsResult::State);
        }
        let matches = |s: &Entry| thread.is_none_or(|id| id == s.thread);
        let mask = self
            .entries
            .iter()
            .filter(|s| matches(s))
            .fold(0, |m, s| m | s.mailbox_bit());
        if mask != 0 {
            port.abort(mask);
        }
        if thread.is_none() && !self.stopped {
            if let Err(error) = port.retire() {
                self.quarantine(port);
                return Err(error);
            }
            self.stopped = true;
        } else if mask != 0 {
            for index in 0..3 {
                if mask & (1 << index) != 0
                    && !(0..32).any(|_| port.sample(index) != Sample::Pending)
                {
                    self.quarantine(port);
                    return Err(SsResult::Timeout);
                }
            }
        }
        for (i, s) in self.entries.iter_mut().enumerate() {
            if matches(s) {
                *s = Entry::EMPTY;
                if let Some(frame) = self.copies.get_mut(i) {
                    *frame = Frame::EMPTY;
                }
            }
        }
        Ok(())
    }
}
#[cfg(test)]
mod tests;
