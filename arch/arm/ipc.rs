//! SVC adapter for static, app-local IPC. A token handed directly to a waiter
//! cannot be stolen by another thread before the awakened thread is scheduled.
use super::*;
#[cfg(ss_pool)]
#[path = "blocks.rs"]
mod blocks;
#[cfg(ss_pool)]
pub(super) use blocks::Base;
#[cfg(ss_mutex)]
use ss_comm::Lock;
#[cfg(ss_event)]
use ss_comm::Match;
use ss_comm::{Flags, Mutexes, Overflow, Semaphore};

// Discriminants remain stable when unrelated object families are omitted.
#[repr(u8)]
#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Kind {
    #[cfg(ss_semaphore)]
    Semaphore = 0,
    #[cfg(ss_mutex)]
    Mutex = 1,
    #[cfg(ss_queue)]
    Queue = 2,
    #[cfg(ss_event)]
    Event = 3,
    #[cfg(ss_stream)]
    Stream = 4,
    #[cfg(ss_message)]
    Message = 5,
    #[cfg(ss_waitset)]
    WaitSet = 6,
    #[cfg(ss_pool)]
    Pool = 7,
}
#[repr(C)]
#[derive(Clone, Copy)]
pub(super) struct Def {
    pub owner: u8,
    pub kind: Kind,
    pub policy: Overflow,
    pub flags: u8,
    pub slot: usize,
    pub capacity: usize,
    pub offset: usize,
}
const _: () = assert!(core::mem::size_of::<Def>() == 16);

#[cfg(ss_semaphore)]
pub(super) const fn initial_sem(d: Def) -> Semaphore {
    match Semaphore::new(d.offset as u16, d.capacity as u16) {
        Ok(v) => v,
        Err(_) => panic!("invalid semaphore"),
    }
}

#[cfg(ss_mutex)]
pub(super) const fn initial_lock(d: Def) -> ss_comm::Mutex {
    let level = d.flags >> 1;
    ss_comm::Mutex::new(
        d.flags & 1 != 0,
        if level < 32 { Some(level) } else { None },
    )
}
#[allow(dead_code)] // Non-selected kinds have zero-length arrays.
pub(super) struct Objects {
    sem: [Semaphore; IPC_SEMS],
    locks: Mutexes<IPC_LOCKS>,
    flags: [Flags; IPC_EVENTS],
    #[cfg(ss_event_links)]
    posted: [u32; IPC_EVENTS],
    head: [usize; IPC_QUEUES],
    len: [usize; IPC_QUEUES],
    words: [u32; IPC_WORDS],
    rings: [ss_comm::ByteCursor; IPC_RINGS],
    bytes: [u8; IPC_BYTES],
    #[cfg(ss_pool)]
    blocks: ss_comm::BlockLedger<IPC_BLOCKS>,
}
impl Objects {
    pub(super) const fn new() -> Self {
        Self {
            sem: SEM_INIT,
            locks: Mutexes::new(LOCK_INIT),
            flags: [Flags::new(); IPC_EVENTS],
            #[cfg(ss_event_links)]
            posted: [0; IPC_EVENTS],
            head: [0; IPC_QUEUES],
            len: [0; IPC_QUEUES],
            words: [0; IPC_WORDS],
            rings: [ss_comm::ByteCursor::new(); IPC_RINGS],
            bytes: [0; IPC_BYTES],
            #[cfg(ss_pool)]
            blocks: ss_comm::BlockLedger::new(),
        }
    }
    #[cfg(all(ss_mutex, any(ss_time, ss_lifecycle)))]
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
        for &d in &IPC {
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
                    #[cfg(ss_stream)]
                    Kind::Stream => self.clear_ring(d),
                    #[cfg(ss_message)]
                    Kind::Message => self.clear_ring(d),
                    #[cfg(ss_waitset)]
                    Kind::WaitSet => {}
                    #[cfg(ss_pool)]
                    Kind::Pool => self.reset_pool(d)?,
                }
            }
        }
        Ok(())
    }
    #[cfg(all(ss_lifecycle, any(ss_stream, ss_message)))]
    fn clear_ring(&mut self, d: Def) {
        self.rings[d.slot] = ss_comm::ByteCursor::new();
        self.bytes[d.offset..d.offset + d.capacity].fill(0);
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
#[cfg(ss_waitset)]
impl Objects {
    fn members(d: Def) -> &'static [u8] {
        &IPC_MEMBERS[d.offset..d.offset + d.capacity]
    }
    fn affected(&self, d: Def, source: usize, _op: u32) -> bool {
        #[cfg(ss_event_links)]
        if _op == 23 {
            return Self::members(d).iter().any(|&n| {
                let object = IPC[n as usize];
                object.kind == Kind::Event && self.posted[object.slot] != 0
            });
        }
        Self::members(d).contains(&(source as u8))
    }
    /// Level-triggered readiness, tested after direct deliveries and event
    /// clears. Waiting does not reserve or consume the underlying resource.
    fn ready(&self, d: Def, _caller: u16) -> u32 {
        let mut mask = 0;
        for (i, &index) in Self::members(d).iter().enumerate() {
            let item = IPC[index as usize];
            let set = match item.kind {
                #[cfg(ss_semaphore)]
                Kind::Semaphore => self.sem[item.slot].count() != 0,
                #[cfg(ss_queue)]
                Kind::Queue => self.len[item.slot] != 0,
                #[cfg(ss_event)]
                Kind::Event => self.flags[item.slot].bits() != 0,
                #[cfg(ss_stream)]
                Kind::Stream => self.rings[item.slot].available() != 0,
                #[cfg(ss_message)]
                Kind::Message => self.rings[item.slot].available() != 0,
                #[cfg(ss_pool)]
                Kind::Pool => self.blocks.pending(item.span(), _caller),
                _ => false,
            };
            if set {
                mask |= 1 << i;
            }
        }
        mask
    }
}

#[cfg(ss_waitset)]
impl Runtime {
    fn wake_sets(&mut self, source: usize, op: u32) -> Ss {
        // Iterate threads, never all configured sets. At most 32 source
        // indices per subscribed waiter. No heap or subscription lists.
        for id in 0..THREAD_COUNT {
            let Some(key) = self.core.thread(id as u8)?.waiting_key() else {
                continue;
            };
            if !(0x100..0x300).contains(&key) || key & 1 != 0 {
                continue;
            }
            let Some(&d) = IPC.get(usize::from((key - 0x100) / 2)) else {
                continue;
            };
            if d.kind != Kind::WaitSet
                || d.owner != THREADS[id].app
                || !self.ipc.affected(d, source, op)
            {
                continue;
            }
            let ready = self.ipc.ready(d, id as u16);
            if ready == 0 {
                continue;
            }
            let frame = self.saved[id].pending;
            let ptr = read(frame + 4) as usize;
            let reason = if self.output_word(id, frame, ptr).is_ok() {
                write(ptr, ready);
                Wake::Signalled
            } else {
                // A sibling can change the stacked argument while this
                // thread sleeps. Never roll back an already committed post.
                Wake::Cancelled
            };
            self.core.wake(id as u8, reason)?;
            schedule();
        }
        Ok(())
    }
}

#[cfg(any(ss_stream, ss_message))]
impl Runtime {
    /// Length and output count are the third and fourth AAPCS arguments.
    /// The entire transfer runs inside this SVC. No borrowed app pointers
    /// survive it, and the kernel never creates a reference to app memory.
    #[inline(never)]
    fn transfer_bytes(&mut self, frame: usize, d: Def, op: u32, addr: usize) -> Ss {
        let size = read(frame + 8) as usize;
        if !(1..=256).contains(&size) {
            return Err(SsResult::Invalid);
        }
        let context = &self.saved[self.actual];
        if addr < context.user_sp || !context.contains(addr, size) {
            return Err(SsResult::Denied);
        }
        let out = read(frame + 12) as usize;
        if op != 28 {
            self.output_word(self.actual, frame, out)?;
            if out < addr + size && addr < out + 4 {
                return Err(SsResult::Denied);
            }
            write(out, 0);
        }
        let mut scratch = [0u8; 256];
        let data = &mut scratch[..size];
        let send = op == 26 || op == 28;
        if send {
            // SAFETY: checked active stack span, disjoint from handler MSP.
            unsafe {
                core::ptr::copy_nonoverlapping(addr as *const u8, data.as_mut_ptr(), size);
            }
        }
        let mut ring =
            self.ipc.rings[d.slot].bind(&mut self.ipc.bytes[d.offset..d.offset + d.capacity])?;
        let n = match op {
            #[cfg(ss_stream)]
            26 => match ring.write(data) {
                0 => return Err(SsResult::Full),
                len => len,
            },
            #[cfg(ss_stream)]
            27 => match ring.read(data) {
                0 => return Err(SsResult::Empty),
                len => len,
            },
            #[cfg(ss_message)]
            28 => return ring.push(data),
            #[cfg(ss_message)]
            29 => {
                let need = ring.next_len()?;
                if need > size {
                    write(out, need as u32);
                    return Err(SsResult::Overflow);
                }
                ring.pop(data)?
            }
            _ => return Err(SsResult::Invalid),
        };
        if !send {
            // SAFETY: n is bounded by size, the count cannot alias data.
            unsafe {
                core::ptr::copy_nonoverlapping(data.as_ptr(), addr as *mut u8, n);
            }
        }
        write(out, n as u32);
        Ok(())
    }
}

impl Runtime {
    #[cfg(any(ss_event, ss_queue, ss_semaphore, ss_waitset))]
    fn park(&mut self, frame: usize, key: u16, timeout: u32) -> Ss {
        self.core.wait(self.actual as u8, key, timeout)?;
        self.saved[self.actual].pending = frame;
        schedule();
        Ok(())
    }
    /// Finish the whole graph before evaluating consuming waits. Only one
    /// pass over threads is needed, even with multiple paths to one target.
    #[cfg(ss_event_links)]
    fn post_events(&mut self, slot: usize, set: u32) -> Ss {
        EVENT_LINKS.post(&mut self.ipc.flags, &mut self.ipc.posted, slot, set)?;
        for i in 0..THREAD_COUNT {
            let Some(key) = self.core.thread(i as u8)?.waiting_key() else {
                continue;
            };
            if !(0x100..0x300).contains(&key) || key & 1 != 0 {
                continue;
            }
            let Some(&obj) = IPC.get(usize::from((key - 0x100) / 2)) else {
                continue;
            };
            if obj.kind != Kind::Event
                || obj.owner != THREADS[i].app
                || self.ipc.posted[obj.slot] == 0
            {
                continue;
            }
            let dst = self.saved[i].pending;
            if test(&mut self.ipc.flags[obj.slot], read(dst + 4), read(dst + 8)).is_ok() {
                self.core.wake(i as u8, Wake::Signalled)?;
                schedule();
            }
        }
        Ok(())
    }
    pub(super) fn ipc_call(&mut self, frame: usize, op: u32, object: usize, arg: u32) -> Ss<u32> {
        let d = *IPC.get(object).ok_or(SsResult::Invalid)?;
        if THREADS[self.actual].app != d.owner {
            return Err(SsResult::Denied);
        }
        #[cfg(any(ss_event, ss_queue, ss_semaphore, ss_waitset))]
        let key = 0x100 + object as u16 * 2;
        #[cfg(any(ss_event, ss_queue, ss_semaphore, ss_mutex))]
        let slot = d.slot;
        #[cfg(any(ss_queue, ss_event, ss_waitset))]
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
            #[cfg(ss_event_links)]
            (23, Kind::Event) => self.post_events(slot, arg)?,
            #[cfg(all(ss_event, not(ss_event_links)))]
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
            #[cfg(ss_stream)]
            (26 | 27, Kind::Stream) => self.transfer_bytes(frame, d, op, arg as usize)?,
            #[cfg(ss_message)]
            (28 | 29, Kind::Message) => self.transfer_bytes(frame, d, op, arg as usize)?,
            #[cfg(ss_pool)]
            (70..=74, Kind::Pool) => self.pool_call(frame, d, op, arg as usize)?,
            #[cfg(ss_waitset)]
            (30, Kind::WaitSet) => {
                self.output_word(self.actual, frame, arg as usize)?;
                let ready = self.ipc.ready(d, self.actual as u16);
                write(arg as usize, ready);
                if ready == 0 {
                    self.park(frame, key, extra)?;
                }
            }
            _ => return Err(SsResult::Invalid),
        }
        #[cfg(ss_waitset)]
        if matches!(op, 17 | 21 | 23 | 26 | 28 | 72) {
            self.wake_sets(object, op)?;
        }
        Ok(0)
    }
}
