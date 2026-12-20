use ss_core::{Id, Ss, SsResult, Tick};
use ss_kernel::{CoreState, State, Wake, NONE};

const KEY_BASE: Id = 0x8000;

#[derive(Clone, Copy, Debug)]
pub struct Mutex {
    owner: u8,
    depth: u16,
    recursive: bool,
    ceiling: Option<u8>,
    poisoned: bool,
}
impl Mutex {
    pub const fn new(recursive: bool, ceiling: Option<u8>) -> Self {
        Self {
            owner: NONE,
            depth: 0,
            recursive,
            ceiling,
            poisoned: false,
        }
    }
    pub fn owner(&self) -> Option<u8> {
        (self.owner != NONE).then_some(self.owner)
    }
    pub fn inconsistent(&self) -> bool {
        self.poisoned
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Lock {
    Acquired,
    Waiting,
    OwnerDied,
}

/// One domain of locks per core. Cross-application mutexes are refused.
/// KEY_BASE..KEY_BASE+M are reserved for the table. Recompute after cancellation
/// or expiry, before selecting a successor, to withdraw stale donations.
pub struct Mutexes<const M: usize> {
    locks: [Mutex; M],
}
impl<const M: usize> Mutexes<M> {
    pub const fn new(locks: [Mutex; M]) -> Self {
        assert!(M <= 256);
        Self { locks }
    }
    pub fn get(&self, index: usize) -> Ss<&Mutex> {
        self.locks.get(index).ok_or(SsResult::Invalid)
    }
    /// Owner domain has stopped and all its waiters have been removed.
    pub fn reset(&mut self, index: usize) -> Ss {
        let m = self.locks.get_mut(index).ok_or(SsResult::Invalid)?;
        if m.owner != NONE {
            return Err(SsResult::Busy);
        }
        m.poisoned = false;
        Ok(())
    }
    pub fn held(&self, thread: u8) -> bool {
        thread != NONE && self.locks.iter().any(|m| m.owner == thread)
    }
    fn would_cycle<const N: usize>(
        &self,
        c: &CoreState<N>,
        mut owner: u8,
        requester: u8,
    ) -> Ss<bool> {
        for _ in 0..N {
            if owner == requester {
                return Ok(true);
            }
            let t = c.thread(owner)?;
            let Some((_, m)) = self
                .locks
                .iter()
                .enumerate()
                .find(|(i, _)| t.waiting_for(KEY_BASE + *i as Id))
            else {
                return Ok(false);
            };
            if m.owner == NONE {
                return Ok(false);
            }
            owner = m.owner;
        }
        Ok(true)
    }
    pub fn lock<const N: usize>(
        &mut self,
        c: &mut CoreState<N>,
        index: usize,
        timeout: Tick,
    ) -> Ss<Lock> {
        let id = c.current().ok_or(SsResult::Context)?;
        let m = *self.get(index)?;
        if m.ceiling
            .is_some_and(|p| p > c.thread(id).map_or(0, |t| t.base()))
        {
            return Err(SsResult::Invalid);
        }
        if m.owner == id {
            if !m.recursive {
                return Err(SsResult::Deadlock);
            }
            self.locks[index].depth = m.depth.checked_add(1).ok_or(SsResult::Overflow)?;
            return Ok(Lock::Acquired);
        }
        if m.owner == NONE {
            self.locks[index].owner = id;
            self.locks[index].depth = 1;
            self.refresh(c)?;
            return Ok(if m.poisoned {
                Lock::OwnerDied
            } else {
                Lock::Acquired
            });
        }
        self.wait_for_lock(c, index, id, m.owner, timeout)
    }
    fn wait_for_lock<const N: usize>(
        &mut self,
        c: &mut CoreState<N>,
        index: usize,
        id: u8,
        owner: u8,
        timeout: Tick,
    ) -> Ss<Lock> {
        if c.thread(owner)?.app() != c.thread(id)?.app() {
            return Err(SsResult::Denied);
        }
        if timeout == 0 {
            return Err(SsResult::WouldBlock);
        }
        if self.would_cycle(c, owner, id)? {
            return Err(SsResult::Deadlock);
        }
        c.wait(id, KEY_BASE + index as Id, timeout)?;
        self.refresh(c)?;
        Ok(Lock::Waiting)
    }
    pub fn repair<const N: usize>(&mut self, c: &CoreState<N>, index: usize) -> Ss {
        let m = self.locks.get_mut(index).ok_or(SsResult::Invalid)?;
        if m.owner != c.current().ok_or(SsResult::Context)? {
            return Err(SsResult::Denied);
        }
        if !m.poisoned {
            return Err(SsResult::State);
        }
        m.poisoned = false;
        Ok(())
    }
    fn handoff<const N: usize>(&mut self, c: &mut CoreState<N>, index: usize) -> Ss {
        let m = &mut self.locks[index];
        m.owner = c.best_waiter(KEY_BASE + index as Id).unwrap_or(NONE);
        m.depth = 0;
        if m.owner != NONE {
            m.depth = 1;
            c.wake(
                m.owner,
                if m.poisoned {
                    Wake::OwnerDied
                } else {
                    Wake::Signalled
                },
            )?;
        }
        Ok(())
    }
    pub fn unlock<const N: usize>(&mut self, c: &mut CoreState<N>, index: usize) -> Ss {
        let id = c.current().ok_or(SsResult::Context)?;
        let m = self.locks.get_mut(index).ok_or(SsResult::Invalid)?;
        if m.owner != id {
            return Err(SsResult::Denied);
        }
        if m.depth > 1 {
            m.depth -= 1;
            return Ok(());
        }
        self.handoff(c, index)?;
        self.refresh(c)
    }
    pub fn abandon<const N: usize>(&mut self, c: &mut CoreState<N>, id: u8) -> Ss {
        let t = *c.thread(id)?;
        if t.state() == State::Waiting {
            c.wake(id, Wake::Cancelled)?;
        }
        for i in 0..M {
            if self.locks[i].owner == id {
                self.locks[i].poisoned = true;
                self.handoff(c, i)?;
            }
        }
        self.refresh(c)
    }
    fn apply_ceilings(&self, priority: &mut [u8]) -> Ss {
        for m in &self.locks {
            if let Some(id) = m.owner() {
                let v = priority.get_mut(id as usize).ok_or(SsResult::Fault)?;
                if *v == NONE {
                    return Err(SsResult::OwnerDied);
                }
                *v = (*v).min(m.ceiling.unwrap_or(NONE));
            }
        }
        Ok(())
    }
    /// Owners have already been checked by apply_ceilings. Preserve the
    /// original in-place donation order within each propagation pass.
    fn propagate<const N: usize>(&self, c: &CoreState<N>, priority: &mut [u8; N]) -> Ss<bool> {
        let mut changed = false;
        for (i, m) in self.locks.iter().enumerate() {
            let Some(id) = m.owner() else {
                continue;
            };
            let owner = id as usize;
            for j in 0..N {
                if c.thread(j as u8)?.waiting_for(KEY_BASE + i as Id)
                    && priority[j] < priority[owner]
                {
                    priority[owner] = priority[j];
                    changed = true;
                }
            }
        }
        Ok(changed)
    }

    /// Fixed-point propagation over at most N-1 wait edges. The foreground
    /// switch path need not do this when no lock or waiting state changed.
    pub fn refresh<const N: usize>(&self, c: &mut CoreState<N>) -> Ss {
        let mut priority = [NONE; N];
        for (i, p) in priority.iter_mut().enumerate() {
            let t = c.thread(i as u8)?;
            if t.state() != State::Dormant {
                *p = t.base();
            }
        }
        self.apply_ceilings(&mut priority)?;
        for _ in 0..N {
            if !self.propagate(c, &mut priority)? {
                break;
            }
        }
        for (i, p) in priority.into_iter().enumerate() {
            if p != NONE {
                c.set_effective(i as u8, p)?;
            }
        }
        Ok(())
    }
}
