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
            owner = self.waited_owner(c.thread(owner)?);
            if owner == NONE {
                return Ok(false);
            }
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
    fn apply_ceilings(&self, priority: &mut [u8]) -> Ss<bool> {
        let mut live = false;
        let mut index = 0;
        while index < M {
            let m = &self.locks[index];
            if m.owner != NONE {
                let id = usize::from(m.owner);
                if id >= priority.len() {
                    return Err(SsResult::Fault);
                }
                if priority[id] == NONE {
                    return Err(SsResult::OwnerDied);
                }
                live = true;
                if let Some(ceiling) = m.ceiling {
                    priority[id] = priority[id].min(ceiling);
                }
            }
            index += 1;
        }
        Ok(live)
    }

    // A thread waits on at most one key. The mutex key range is contiguous
    // and disjoint from notifications, ports and other IPC objects.
    fn waited_owner(&self, t: &ss_kernel::Thread) -> u8 {
        if let Some(key) = t.waiting_key() {
            let index = usize::from(key.wrapping_sub(KEY_BASE));
            if index < M {
                return self.locks[index].owner;
            }
        }
        NONE
    }

    /// Every live owner has been checked by apply_ceilings. Capture the
    /// constant wait graph once under the same exclusive scheduler borrow.
    fn propagate<const N: usize>(&self, c: &CoreState<N>, priority: &mut [u8; N]) {
        let mut owner = [NONE; N];
        let threads = c.threads();
        let mut id = 0;
        while id < N {
            owner[id] = self.waited_owner(&threads[id]);
            id += 1;
        }
        // After k complete passes, every path of at most k edges has
        // contributed its minimum. A simple path uses at most N - 1 edges.
        let mut pass = 1;
        while pass < N {
            let mut changed = false;
            id = 0;
            while id < N {
                let target = usize::from(owner[id]);
                if target < N && priority[id] < priority[target] {
                    priority[target] = priority[id];
                    changed = true;
                }
                id += 1;
            }
            if !changed {
                break;
            }
            pass += 1;
        }
    }

    /// Rebuild from base priorities to withdraw stale donations. No ready
    /// queue is modified until the final priorities are known. Applying them
    /// in thread order preserves FIFO ties across simultaneous changes.
    pub fn refresh<const N: usize>(&self, c: &mut CoreState<N>) -> Ss {
        let mut priority = [NONE; N];
        let threads = c.threads();
        let mut i = 0;
        while i < N {
            if threads[i].state() != State::Dormant {
                priority[i] = threads[i].base();
            }
            i += 1;
        }
        if self.apply_ceilings(&mut priority)? {
            self.propagate(c, &mut priority);
        }
        i = 0;
        while i < N {
            let p = priority[i];
            if p != NONE && p != c.threads()[i].priority() {
                c.set_effective(i as u8, p)?;
            }
            i += 1;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ss_core::FOREVER;

    // Independent oracle: visit each donor's chain and update all reachable
    // owners. Cycles (unreachable through lock()) also exercise termination.
    #[test]
    fn every_five_thread_wait_graph_matches_reachability() {
        const N: usize = 5;
        for encoding in 0..(N + 1).pow(N as u32) {
            let mut state = CoreState::<N>::new(0, 0);
            let mut locks = Mutexes::new([Mutex::new(false, None); N]);
            let mut next = [N; N];
            let mut base = [0; N];
            let mut digits = encoding;
            for i in 0..N {
                let p = ((encoding + 7 * i) % 31 + 1) as u8;
                state.start(i as u8, 0, p, p).unwrap();
                // Previous eligibility can contain a donation that is now stale.
                state.set_effective(i as u8, 0).unwrap();
                let m = &mut locks.locks[N - 1 - i];
                m.owner = i as u8;
                m.depth = 1;
                m.ceiling = (i == 1).then_some(p / 2);
                base[i] = m.ceiling.unwrap_or(p);
                next[i] = digits % (N + 1);
                digits /= N + 1;
                if next[i] != N {
                    let key = KEY_BASE + (N - 1 - next[i]) as Id;
                    state.wait(i as u8, key, FOREVER).unwrap();
                }
            }
            let mut expected = base;
            for (id, &p) in base.iter().enumerate() {
                let mut seen = [false; N];
                let mut current = id;
                while current < N && !seen[current] {
                    expected[current] = expected[current].min(p);
                    seen[current] = true;
                    current = next[current];
                }
            }
            for _ in 0..2 {
                locks.refresh(&mut state).unwrap();
                for (t, p) in state.threads().iter().zip(expected) {
                    assert_eq!(t.priority(), p, "graph {encoding}");
                }
                assert!(state.consistent());
            }
        }
    }

    #[test]
    fn last_mutex_key_and_longest_reverse_chain_withdraw_on_wake() {
        let mut state = CoreState::<32>::new(u32::MAX - 3, 0);
        let mut locks = Mutexes::new([Mutex::new(false, None); 256]);
        for i in 0..32u8 {
            let p = 31 - i;
            state.start(i, 0, p, p).unwrap();
            locks.locks[255 - usize::from(i)].owner = i;
            if i > 0 {
                state
                    .wait(i, KEY_BASE + 256 - Id::from(i), FOREVER)
                    .unwrap();
            }
        }
        locks.refresh(&mut state).unwrap();
        assert!(state.threads().iter().all(|t| t.priority() == 0));
        assert!(locks.would_cycle(&state, 31, 0).unwrap());
        for key in [0, KEY_BASE - 1, KEY_BASE + 256, Id::MAX] {
            state.wake(31, Wake::Cancelled).unwrap();
            state.wait(31, key, FOREVER).unwrap();
            locks.refresh(&mut state).unwrap();
            assert_eq!(state.thread(0).unwrap().priority(), 1);
            assert!(!locks.would_cycle(&state, 31, 0).unwrap());
            assert!(state.consistent());
        }
    }

    #[test]
    fn invalid_or_dormant_owner_is_rejected_before_priority_changes() {
        let mut state = CoreState::<2>::new(0, 0);
        state.start(0, 0, 12, 12).unwrap();
        let mut locks = Mutexes::new([Mutex::new(false, Some(3)); 2]);
        locks.locks[0].owner = 0;
        locks.locks[1].owner = 1;
        assert_eq!(locks.refresh(&mut state), Err(SsResult::OwnerDied));
        locks.locks[1].owner = 2;
        assert_eq!(locks.refresh(&mut state), Err(SsResult::Fault));
        assert_eq!(state.thread(0).unwrap().priority(), 12);
    }
}
