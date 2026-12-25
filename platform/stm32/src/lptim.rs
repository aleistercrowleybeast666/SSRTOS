//! G4/H7 internal-clock LPTIM. Reset through RCC rather than clearing
//! ENABLE near an interrupt. No polling loop during asynchronous ARR sync.
use crate::{
    ip,
    native::Route,
    silicon::{layout::lptim::*, Ip},
    Registers,
};
use ss_core::{Ss, SsResult};
type Owner = (u16, u8);
const MATCH: u32 = 1 << 1;
const LOADED: u32 = 1 << 4;
const PERIODIC: u32 = 1;
const NOTIFY: u32 = 2;
const ENABLE: u32 = 1;
const SINGLE: u32 = 2;
const RELOAD: u32 = 4;
const IDLE: u32 = 0;
const ARMING: u32 = 1;
const RUNNING: u32 = 2;
const FIRED: u32 = 3;
const BROKEN: u32 = 4;

impl Route {
    fn mask_wake(&self, io: &mut impl Registers) -> Ss {
        let irq = u32::from(self.hw.irq);
        let bank = 4 * (irq / 32);
        let bit = 1 << (irq % 32);
        io.write(0xe000_e180 + bank, bit);
        io.fence();
        if io.read(0xe000_e100 + bank) & bit != 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    /// Reset just this controller, mask its IRQ and turn off its dedicated
    /// APB interface clock and sleep gate. Never change the shared source.
    pub(crate) fn park(&self, io: &mut impl Registers) -> Ss {
        if self.hw.ip != Ip::Lptim {
            return Err(SsResult::Unsupported);
        }
        // Still reset a potentially asserted source if masking the NVIC
        // line failed. Never reassign an unconfirmed controller.
        let masked = self.mask_wake(io);
        self.reset(io)?;
        let b = self.hw.base;
        if io.read(b + CR) & 1 != 0 || io.read(b + IER) != 0 {
            return Err(SsResult::State);
        }
        let irq = u32::from(self.hw.irq);
        io.write(0xe000_e280 + 4 * (irq / 32), 1 << (irq % 32));
        let gate = 1 << self.hw.bit;
        io.update(self.words[2], gate, 0);
        io.update(self.hw.enable, gate, 0);
        io.fence();
        if (io.read(self.hw.enable) | io.read(self.words[2])) & gate != 0 {
            return Err(SsResult::Io);
        }
        masked
    }
    fn arm(&self, io: &mut impl Registers, counts: u32) -> Ss {
        self.park(io)?;
        let gate = 1 << self.hw.bit;
        ip::clock(io, self.hw.enable, self.hw.bit);
        io.update(self.words[2], 0, gate);
        io.fence();
        if io.read(self.hw.enable) & io.read(self.words[2]) & gate == 0 {
            return Err(SsResult::Io);
        }
        let b = self.hw.base;
        let presc = self.words[1].trailing_zeros() << 9;
        io.write(b + CFGR, presc);
        io.write(b + IER, MATCH | LOADED);
        io.write(b + CR, ENABLE);
        io.fence();
        if io.read(b + CR) & ENABLE == 0
            || io.read(b + IER) != (MATCH | LOADED)
            || io.read(b + CFGR) != presc
        {
            return Err(SsResult::Io);
        }
        io.write(b + ARR, counts - 1);
        io.fence();
        ip::enable_irq(io, self.hw.irq.into());
        let irq = u32::from(self.hw.irq);
        if io.read(0xe000_e100 + 4 * (irq / 32)) & (1 << (irq % 32)) == 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    fn read_count(&self, io: &mut impl Registers) -> Ss<u32> {
        // A kernel clock asynchronous to APB requires matching samples.
        let mut a = io.read(self.hw.base + CNT);
        for _ in 0..3 {
            let b = io.read(self.hw.base + CNT);
            if a == b {
                return Ok(b);
            }
            a = b;
        }
        Err(SsResult::WouldBlock)
    }
}

/// Only one outstanding client. A notification bit is a hint. It cannot
/// create a timer event or transfer ownership to a restarted thread.
pub struct Alarm {
    owner: Option<Owner>,
    last: Option<u32>,
    phase: u32,
    counts: u32,
    flags: u32,
    events: u32,
    deadline: u32,
    error: Option<SsResult>,
}
impl Default for Alarm {
    fn default() -> Self {
        Self::new()
    }
}
impl Alarm {
    pub const fn new() -> Self {
        Self {
            owner: None,
            last: None,
            phase: IDLE,
            counts: 0,
            flags: 0,
            events: 0,
            deadline: 0,
            error: None,
        }
    }
    pub fn pending(&self, app: u16, thread: Option<u8>) -> bool {
        self.owner
            .is_some_and(|(a, t)| a == app && thread.is_none_or(|i| i == t))
    }
    /// The three arguments are period in prescaled input cycles, mode and
    /// a finite lease in OS ticks. No lease extends through half a tick wrap.
    pub fn start(
        &mut self,
        io: &mut impl Registers,
        r: &Route,
        owner: Owner,
        now: u32,
        args: [u32; 3],
    ) -> Ss {
        let [requested, flags, timeout] = args;
        let counts = if requested == 0 {
            r.words[4]
        } else {
            requested
        };
        if r.hw.ip != Ip::Lptim
            || !(2..=65536).contains(&counts)
            || flags > 3
            || timeout == 0
            || timeout > ss_core::MAX_INTERVAL
            || flags & PERIODIC != 0 && counts < r.words[3]
        {
            return Err(SsResult::Invalid);
        }
        if flags & NOTIFY != 0 && r.words[5] == 0 {
            return Err(SsResult::Unsupported);
        }
        if self.phase == BROKEN {
            return Err(SsResult::Fault);
        }
        if self.owner.is_some() {
            return Err(SsResult::Busy);
        }
        if self.last == Some(now) {
            return Err(SsResult::WouldBlock);
        }
        self.last = Some(now);
        if let Err(e) = r.arm(io, counts) {
            if r.park(io).is_err() {
                self.phase = BROKEN;
            }
            return Err(e);
        }
        self.phase = ARMING;
        self.counts = counts;
        self.flags = flags;
        self.events = 0;
        self.deadline = now.wrapping_add(timeout);
        self.owner = Some(owner);
        self.error = None;
        Ok(())
    }
    fn signal(&self) -> Option<u8> {
        if self.flags & NOTIFY == 0 {
            return None;
        }
        self.owner.map(|x| x.1)
    }
    fn stop(&mut self, io: &mut impl Registers, r: &Route, reason: Option<SsResult>) {
        if let Err(e) = r.park(io) {
            self.phase = BROKEN;
            self.error = Some(e);
        } else {
            self.phase = FIRED;
            self.error = reason;
        }
    }
    pub fn expire(&mut self, io: &mut impl Registers, r: &Route, now: u32) -> Option<u8> {
        if !matches!(self.phase, ARMING | RUNNING) || !ss_core::reached(now, self.deadline) {
            return None;
        }
        self.stop(io, r, Some(SsResult::Timeout));
        self.signal()
    }
    pub fn interrupt(&mut self, io: &mut impl Registers, r: &Route, now: u32) -> Option<u8> {
        if !matches!(self.phase, ARMING | RUNNING) {
            return None;
        }
        if ss_core::reached(now, self.deadline) {
            return self.expire(io, r, now);
        }
        let b = r.hw.base;
        let status = io.read(b + ISR) & (LOADED | MATCH);
        if status == 0 {
            return None;
        }
        if self.phase == ARMING && status == LOADED {
            io.write(b + ICR, LOADED);
            io.fence();
            io.write(
                b + CR,
                ENABLE
                    | if self.flags & PERIODIC != 0 {
                        RELOAD
                    } else {
                        SINGLE
                    },
            );
            io.fence();
            self.phase = RUNNING;
            return None;
        }
        if self.phase != RUNNING || status != MATCH {
            self.stop(io, r, Some(SsResult::Io));
            return self.signal();
        }
        io.write(b + ICR, MATCH);
        io.fence();
        self.events = self.events.saturating_add(1);
        if self.flags & PERIODIC == 0 {
            self.stop(io, r, None)
        }
        self.signal()
    }
    pub fn sample(&self, io: &mut impl Registers, r: &Route, owner: Owner) -> Ss<[u32; 8]> {
        if self.owner.is_some_and(|x| x != owner) {
            return Err(SsResult::Denied);
        }
        let cnt = if self.phase == RUNNING {
            r.read_count(io)?
        } else {
            0
        };
        Ok([
            r.words[0],
            r.words[1],
            r.words[3],
            r.words[4],
            self.phase,
            self.counts,
            cnt,
            self.events,
        ])
    }
    fn release(&mut self) {
        self.owner = None;
        self.events = 0;
        self.error = None;
        self.counts = 0;
        self.flags = 0;
        if self.phase != BROKEN {
            self.phase = IDLE;
        }
    }
    pub fn take(&mut self, owner: Owner) -> Ss<u32> {
        if self.owner != Some(owner) {
            return Err(SsResult::Stale);
        }
        if let Some(e) = self.error {
            self.release();
            return Err(e);
        }
        if self.events == 0 {
            return Err(SsResult::WouldBlock);
        }
        let n = core::mem::take(&mut self.events);
        if self.phase == FIRED {
            self.release();
        }
        Ok(n)
    }
    pub fn revoke(
        &mut self,
        io: &mut impl Registers,
        r: &Route,
        app: u16,
        thread: Option<u8>,
    ) -> Ss {
        if !self.pending(app, thread) {
            return Ok(());
        }
        if matches!(self.phase, ARMING | RUNNING) {
            self.stop(io, r, None)
        }
        self.release();
        if self.phase == BROKEN {
            Err(SsResult::Io)
        } else {
            Ok(())
        }
    }
}

#[cfg(test)]
mod tests;
