//! SVC adapter for static, app-local IPC. A token handed directly to a waiter
//! cannot be stolen by another thread before the awakened thread is scheduled.
use super::*;
#[cfg(ss_mutex)]
use ss_comm::Lock;
#[cfg(ss_event)]
use ss_comm::Match;
use ss_comm::{Flags, Mutexes, Overflow, Semaphore};

// The generated table contains just the requested subset of these kinds.
#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Kind {
    #[cfg(ss_semaphore)]
    Semaphore,
    #[cfg(ss_mutex)]
    Mutex,
    #[cfg(ss_queue)]
    Queue,
    #[cfg(ss_event)]
    Event,
}
#[cfg_attr(not(ss_queue), allow(dead_code))]
#[derive(Clone, Copy)]
pub(super) struct Def {
    pub owner: u8,
    pub kind: Kind,
    pub slot: usize,
    pub capacity: usize,
    pub offset: usize,
    pub policy: Overflow,
}
#[allow(dead_code)] // Non-selected kinds have zero-length arrays.
pub(super) struct Objects {
    sem: [Semaphore; IPC_SEMS],
    locks: Mutexes<IPC_LOCKS>,
    flags: [Flags; IPC_EVENTS],
    head: [usize; IPC_QUEUES],
    len: [usize; IPC_QUEUES],
    words: [u32; IPC_WORDS],
}
impl Objects {
    pub(super) const fn new() -> Self {
        Self {
            sem: SEM_INIT,
            locks: Mutexes::new(LOCK_INIT),
            flags: [Flags::new(); IPC_EVENTS],
            head: [0; IPC_QUEUES],
            len: [0; IPC_QUEUES],
            words: [0; IPC_WORDS],
        }
    }
    #[cfg(all(ss_time, ss_mutex))]
    pub(super) fn held(&self, id: u8) -> bool {
        self.locks.held(id)
    }
    #[cfg(ss_mutex)]
    pub(super) fn refresh(&self, core: &mut CoreState<THREAD_COUNT>) -> Ss {
        self.locks.refresh(core)
    }
    #[cfg(ss_mutex)]
    pub(super) fn abandon(&mut self, core: &mut CoreState<THREAD_COUNT>, id: u8) -> Ss {
        self.locks.abandon(core, id)
    }
    #[cfg(ss_lifecycle)]
    pub(super) fn reset(&mut self, owner: u8) -> Ss {
        for d in IPC {
            if d.owner == owner {
                match d.kind {
                    #[cfg(ss_semaphore)]
                    Kind::Semaphore => self.sem[d.slot] = SEM_INIT[d.slot],
                    #[cfg(ss_mutex)]
                    Kind::Mutex => self.locks.reset(d.slot)?,
                    #[cfg(ss_queue)]
                    Kind::Queue => {
                        self.head[d.slot] = 0;
                        self.len[d.slot] = 0;
                        self.words[d.offset..d.offset + d.capacity].fill(0);
                    }
                    #[cfg(ss_event)]
                    Kind::Event => self.flags[d.slot] = Flags::new(),
                }
            }
        }
        Ok(())
    }
    #[cfg(ss_queue)]
    fn push(&mut self, d: Def, value: u32) {
        let tail = (self.head[d.slot] + self.len[d.slot]) % d.capacity;
        self.words[d.offset + tail] = value;
        self.len[d.slot] += 1;
    }
    #[cfg(ss_queue)]
    fn pop(&mut self, d: Def) -> u32 {
        let v = self.words[d.offset + self.head[d.slot]];
        self.head[d.slot] = (self.head[d.slot] + 1) % d.capacity;
        self.len[d.slot] -= 1;
        v
    }
}
#[cfg(ss_event)]
fn test(f: &mut Flags, mask: u32, options: u32) -> Ss<u32> {
    if options & !3 != 0 {
        return Err(SsResult::Invalid);
    }
    f.take(
        mask,
        if options & 1 == 0 {
            Match::Any
        } else {
            Match::All
        },
        options & 2 != 0,
    )
}
impl Runtime {
    #[cfg(any(ss_event, ss_queue, ss_semaphore))]
    fn park(&mut self, frame: usize, key: u16, timeout: u32) -> Ss {
        self.core.wait(self.actual as u8, key, timeout)?;
        self.saved[self.actual].pending = frame;
        schedule();
        Ok(())
    }
    pub(super) fn ipc_call(&mut self, frame: usize, op: u32, object: usize, arg: u32) -> Ss<u32> {
        let d = *IPC.get(object).ok_or(SsResult::Invalid)?;
        if THREADS[self.actual].app != d.owner {
            return Err(SsResult::Denied);
        }
        #[cfg(any(ss_event, ss_queue, ss_semaphore))]
        let key = 0x100 + object as u16 * 2;
        let slot = d.slot;
        #[cfg(any(ss_queue, ss_event))]
        let extra = read(frame + 8);
        match (op, d.kind) {
            #[cfg(ss_semaphore)]
            (16, Kind::Semaphore) => {
                if self.ipc.sem[slot].take().is_err() {
                    self.park(frame, key, arg)?;
                }
            }
            #[cfg(ss_semaphore)]
            (17, Kind::Semaphore) => {
                if self.core.signal(key).is_none() {
                    self.ipc.sem[slot].give()?;
                } else {
                    schedule();
                }
            }
            #[cfg(ss_mutex)]
            (18, Kind::Mutex) => match self.ipc.locks.lock(&mut self.core, slot, arg)? {
                Lock::Waiting => {
                    self.saved[self.actual].pending = frame;
                    schedule();
                }
                Lock::OwnerDied => return Err(SsResult::OwnerDied),
                Lock::Acquired => {}
            },
            #[cfg(ss_mutex)]
            (19, Kind::Mutex) => {
                self.ipc.locks.unlock(&mut self.core, slot)?;
                schedule();
            }
            #[cfg(ss_mutex)]
            (20, Kind::Mutex) => self.ipc.locks.repair(&self.core, slot)?,
            #[cfg(ss_queue)]
            (21, Kind::Queue) => {
                if let Some(id) = self.core.best_waiter(key) {
                    let dest = self.saved[id as usize].pending;
                    let ptr = read(dest + 4) as usize;
                    // Revalidate after blocking, even though this is app-local.
                    self.output_word(id as usize, dest, ptr)?;
                    write(ptr, arg);
                    self.core.wake(id, Wake::Signalled)?;
                    schedule();
                } else {
                    if self.ipc.len[slot] == d.capacity {
                        match d.policy {
                            Overflow::Reject => return Err(SsResult::Full),
                            Overflow::Fault => return Err(SsResult::Fault),
                            Overflow::DropOldest => {
                                self.ipc.pop(d);
                            }
                            Overflow::Block => {
                                self.park(frame, key + 1, extra)?;
                                return Ok(0);
                            }
                        }
                    }
                    self.ipc.push(d, arg);
                }
            }
            #[cfg(ss_queue)]
            (22, Kind::Queue) => {
                self.output_word(self.actual, frame, arg as usize)?;
                if self.ipc.len[slot] == 0 {
                    self.park(frame, key, extra)?;
                } else {
                    let value = self.ipc.pop(d);
                    write(arg as usize, value);
                    if let Some(id) = self.core.best_waiter(key + 1) {
                        self.ipc.push(d, read(self.saved[id as usize].pending + 4));
                        self.core.wake(id, Wake::Signalled)?;
                        schedule();
                    }
                }
            }
            #[cfg(ss_event)]
            (23, Kind::Event) => {
                if arg == 0 {
                    return Err(SsResult::Invalid);
                }
                self.ipc.flags[slot].post(arg);
                // Fixed thread order is the arbitration rule for clear-on-match.
                for i in 0..THREAD_COUNT {
                    if self.core.thread(i as u8)?.waiting_for(key) {
                        let dst = self.saved[i].pending;
                        if test(&mut self.ipc.flags[slot], read(dst + 4), read(dst + 8)).is_ok() {
                            self.core.wake(i as u8, Wake::Signalled)?;
                            schedule();
                        }
                    }
                }
            }
            #[cfg(ss_event)]
            (24, Kind::Event) => match test(&mut self.ipc.flags[slot], arg, extra) {
                Ok(_) => {}
                Err(SsResult::WouldBlock) => self.park(frame, key, read(frame + 12))?,
                Err(e) => return Err(e),
            },
            #[cfg(ss_event)]
            (25, Kind::Event) => self.ipc.flags[slot].clear(arg),
            _ => return Err(SsResult::Invalid),
        }
        Ok(0)
    }
}
