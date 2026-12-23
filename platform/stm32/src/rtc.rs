//! Counter and calendar RTCs. No backup reset, backup data writes or
//! oscillator changes. One bounded step per serviced tick while setting.
mod calendar;
use super::Registers;
use ss_core::{Ss, SsResult};

#[derive(Clone, Copy)]
pub struct Hardware {
    base: u32,
    pwr: u32,
    dbp: bool,
    control: u32,
    preserve: u32,
}
const COUNTER: u32 = 0;
pub const F103: Hardware = Hardware {
    base: 0x40002800,
    pwr: 0x40007000,
    dbp: true,
    control: COUNTER,
    preserve: 7,
};
pub const F407: Hardware = Hardware {
    control: 8,
    preserve: 0x7f00,
    ..F103
};
pub const G474: Hardware = Hardware {
    control: 24,
    preserve: 0,
    ..F103
};
pub const H743: Hardware = Hardware {
    base: 0x58004000,
    pwr: 0x58024800,
    dbp: true,
    control: 8,
    preserve: 0x2ff00,
};
pub const C031: Hardware = Hardware {
    base: crate::silicon::c031::RTC,
    pwr: crate::silicon::c031::PWR,
    dbp: crate::silicon::c031::BACKUP_DBP,
    control: 24,
    preserve: 0,
};
pub const C071: Hardware = Hardware {
    base: crate::silicon::c071::RTC,
    pwr: crate::silicon::c071::PWR,
    dbp: crate::silicon::c071::BACKUP_DBP,
    control: 24,
    preserve: 0,
};
pub const G071: Hardware = Hardware {
    base: crate::silicon::g071::RTC,
    pwr: crate::silicon::g071::PWR,
    dbp: crate::silicon::g071::BACKUP_DBP,
    control: 24,
    preserve: 0,
};
const CRL: u32 = 4;
const RTOFF: u32 = 1 << 5;
const CNF: u32 = 1 << 4;
const SYNC: u32 = 1 << 3;
const ISR: u32 = 12;
const PRER: u32 = 16;
const WPR: u32 = 36;
const INIT: u32 = 1 << 7;
const READY: u32 = 1 << 6;
const RSF: u32 = 1 << 5;
const DBP: u32 = 1 << 8;

impl Hardware {
    fn writable(self, io: &mut impl Registers) -> Ss<bool> {
        // The C0 calendar has its own WPR but no PWR backup-domain gate.
        let locked = self.dbp && io.read(self.pwr) & DBP == 0;
        if locked {
            io.update(self.pwr, 0, DBP);
            io.fence();
            if !self.access(io, DBP) {
                io.update(self.pwr, DBP, 0);
                io.fence();
                return Err(SsResult::State);
            }
        }
        if self.control != COUNTER {
            io.write(self.base + WPR, 0xca);
            io.write(self.base + WPR, 0x53);
        }
        Ok(locked)
    }
    fn access(self, io: &mut impl Registers, expected: u32) -> bool {
        (0..16).any(|_| io.read(self.pwr) & DBP == expected)
    }
    fn close(self, io: &mut impl Registers, locked: bool) -> Ss {
        if self.control != COUNTER {
            io.write(self.base + WPR, 0xff);
        }
        io.fence();
        if locked {
            io.update(self.pwr, DBP, 0);
            io.fence();
            if !self.access(io, 0) {
                return Err(SsResult::State);
            }
        }
        Ok(())
    }
    /// Synchronize APB shadows after reset. Leave retained calendar, alarms
    /// and initial prescalers untouched. Never steal another owner's INIT.
    pub fn sync(self, io: &mut impl Registers) -> Ss {
        let counter = self.control == COUNTER;
        let busy = if counter {
            io.read(self.base + CRL) & (RTOFF | CNF) != RTOFF
        } else {
            io.read(self.base + ISR) & INIT != 0
        };
        if busy {
            return Err(SsResult::Busy);
        }
        let lock = self.writable(io)?;
        io.write(self.base + if counter { CRL } else { ISR }, self.preserve);
        self.close(io, lock)
    }
    fn synchronized(self, io: &mut impl Registers) -> bool {
        if self.control == COUNTER {
            io.read(self.base + CRL) & (RTOFF | CNF | SYNC) == RTOFF | SYNC
        } else {
            io.read(self.base + ISR) & (INIT | READY | RSF) == RSF
        }
    }
    fn read(self, io: &mut impl Registers, hz: u32) -> Ss<u32> {
        if !self.synchronized(io) {
            return Err(SsResult::WouldBlock);
        }
        if self.control == COUNTER {
            // F1 PRLH/PRLL are write-only. A retained counter presupposes
            // seconds and a compatible epoch. Never infer either from DIV.
            let hi = io.read(self.base + 24) & 0xffff;
            let lo = io.read(self.base + 28) & 0xffff;
            if hi != io.read(self.base + 24) & 0xffff {
                return Err(SsResult::WouldBlock);
            }
            let s = (hi << 16) | lo;
            return if (calendar::FIRST..=calendar::LAST).contains(&s) {
                Ok(s)
            } else {
                Err(SsResult::State)
            };
        }
        if io.read(self.base + self.control) & 0x60 != 0 {
            return Err(SsResult::Unsupported);
        }
        let pr = io.read(self.base + PRER);
        if ((pr >> 16 & 127) + 1) * ((pr & 32767) + 1) != hz {
            return Err(SsResult::State);
        }
        // DR must follow TR even when samples disagree, to unlock shadows.
        let tr = io.read(self.base);
        let dr = io.read(self.base + 4);
        let tr2 = io.read(self.base);
        let dr2 = io.read(self.base + 4);
        if (tr, dr) != (tr2, dr2) {
            return Err(SsResult::WouldBlock);
        }
        calendar::parse(tr, dr)
    }
    fn enter(self, io: &mut impl Registers, hz: u32, seconds: u32) -> Ss {
        if self.control == COUNTER {
            if io.read(self.base) & 7 != 0 {
                return Err(SsResult::Unsupported);
            }
            if io.read(self.base + CRL) & (RTOFF | CNF) != RTOFF {
                return Err(SsResult::WouldBlock);
            }
            let lock = self.writable(io)?;
            io.write(self.base + CRL, self.preserve | SYNC | CNF);
            io.write(self.base + 8, 0);
            io.write(self.base + 12, hz - 1);
            io.write(self.base + 24, seconds >> 16);
            io.write(self.base + 28, seconds & 0xffff);
            io.write(self.base + CRL, self.preserve);
            return self.close(io, lock);
        }
        // Reject running alarms, shifts, 12 h format, reference clock,
        // shadow bypass, wakeup, timestamps and associated interrupts.
        if io.read(self.base + self.control) & 0xff70 != 0 {
            return Err(SsResult::Unsupported);
        }
        if io.read(self.base + ISR) & (INIT | READY | 8) != 0 {
            return Err(SsResult::WouldBlock);
        }
        let lock = self.writable(io)?;
        io.write(self.base + ISR, self.preserve | RSF | INIT);
        self.close(io, lock)
    }
    fn leave(self, io: &mut impl Registers, values: Option<(u32, [u32; 2])>) -> Ss {
        let lock = self.writable(io)?;
        if let Some((hz, [tr, dr])) = values {
            let div = hz / 128 - 1;
            io.write(self.base + PRER, div);
            io.write(self.base + PRER, (127 << 16) | div);
            io.write(self.base, tr);
            io.write(self.base + 4, dr);
        }
        io.write(self.base + ISR, self.preserve);
        self.close(io, lock)?;
        if io.read(self.base + ISR) & INIT != 0 {
            return Err(SsResult::State);
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Phase {
    Idle,
    Entering,
    Sync,
    Done(Ss),
    Isolated,
}
pub struct Request {
    phase: Phase,
    caller: (u16, u8),
    remain: u8,
    hz: u32,
    seconds: u32,
    calendar: [u32; 2],
}
impl Request {
    pub const fn new() -> Self {
        Self {
            phase: Phase::Idle,
            caller: (0, 0),
            remain: 0,
            hz: 0,
            seconds: 0,
            calendar: [0; 2],
        }
    }
    pub fn read_try(&self, hw: Hardware, io: &mut impl Registers, hz: u32) -> Ss<u32> {
        match self.phase {
            Phase::Sync | Phase::Entering => Err(SsResult::WouldBlock),
            Phase::Isolated => Err(SsResult::State),
            _ => hw.read(io, hz),
        }
    }
    pub fn start(
        &mut self,
        hw: Hardware,
        io: &mut impl Registers,
        hz: u32,
        caller: (u16, u8),
        seconds: u32,
    ) -> Ss {
        if self.phase == Phase::Isolated {
            return Err(SsResult::State);
        }
        if self.phase != Phase::Idle {
            return Err(SsResult::Busy);
        }
        if !matches!(hz, 32000 | 32768 | 40000) || hz == 40000 && hw.control != COUNTER {
            return Err(SsResult::Invalid);
        }
        self.calendar = calendar::encode(seconds)?;
        self.caller = caller;
        self.hz = hz;
        self.seconds = seconds;
        if let Err(e) = hw.enter(io, hz, seconds) {
            if e == SsResult::State {
                self.phase = Phase::Isolated
            }
            return Err(e);
        }
        self.phase = if hw.control == COUNTER {
            Phase::Sync
        } else {
            Phase::Entering
        };
        self.remain = 8;
        Ok(())
    }
    pub fn step(&mut self, hw: Hardware, io: &mut impl Registers) {
        match self.phase {
            Phase::Entering => {
                if io.read(hw.base + ISR) & (INIT | READY) == INIT | READY {
                    self.phase = if hw.leave(io, Some((self.hz, self.calendar))).is_ok() {
                        Phase::Sync
                    } else {
                        Phase::Isolated
                    };
                    return;
                }
            }
            Phase::Sync => {
                if hw.synchronized(io) {
                    let result = hw.read(io, self.hz);
                    if result != Err(SsResult::WouldBlock) {
                        self.phase = Phase::Done(result.and_then(|s| {
                            if s.wrapping_sub(self.seconds) <= 2 {
                                Ok(())
                            } else {
                                Err(SsResult::State)
                            }
                        }));
                        return;
                    }
                }
            }
            _ => return,
        }
        self.remain -= 1;
        if self.remain == 0 {
            self.phase = if self.phase == Phase::Entering && hw.leave(io, None).is_ok() {
                Phase::Done(Err(SsResult::Timeout))
            } else {
                Phase::Isolated
            };
        }
    }
    pub fn take(&mut self, caller: (u16, u8)) -> Ss {
        if caller != self.caller {
            return Err(SsResult::State);
        }
        match self.phase {
            Phase::Done(v) => {
                self.phase = Phase::Idle;
                v
            }
            Phase::Entering | Phase::Sync => Err(SsResult::WouldBlock),
            Phase::Isolated => Err(SsResult::State),
            _ => Err(SsResult::State),
        }
    }
    pub fn pending(&self, owner: u16, thread: Option<u8>) -> bool {
        self.phase != Phase::Idle
            && owner == self.caller.0
            && thread.is_none_or(|t| t == self.caller.1)
    }
    pub fn revoke(
        &mut self,
        hw: Hardware,
        io: &mut impl Registers,
        owner: u16,
        thread: Option<u8>,
    ) -> Ss {
        if !self.pending(owner, thread) {
            return Ok(());
        }
        // No rollback of an already committed date. Wait for visible
        // quiescence without spinning or accepting a new owner.
        match self.phase {
            Phase::Entering => {
                if let Err(e) = hw.leave(io, None) {
                    self.phase = Phase::Isolated;
                    return Err(e);
                }
            }
            Phase::Sync if !hw.synchronized(io) => return Err(SsResult::Busy),
            Phase::Isolated => return Err(SsResult::State),
            _ => {}
        }
        *self = Self::new();
        Ok(())
    }
}
impl Default for Request {
    fn default() -> Self {
        Self::new()
    }
}
#[cfg(test)]
mod tests;
