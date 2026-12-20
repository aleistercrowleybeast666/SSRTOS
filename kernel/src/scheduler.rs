use ss_core::{Id, Ss, SsResult, Tick, Timeout, MAX_INTERVAL};

pub const PRIORITIES: usize = 32;
pub const NONE: u8 = u8::MAX;
pub const NOTIFY_KEY: Id = 0xfffe;
pub const SLEEP_KEY: Id = 0xffff;
pub type ThreadId = u8;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Dormant,
    Ready,
    Waiting,
    Suspended,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Wake {
    None,
    Signalled,
    Elapsed,
    TimedOut,
    Cancelled,
    OwnerDied,
}

#[derive(Debug, Clone, Copy)]
pub struct Thread {
    app: u8,
    base: u8,
    priority: u8,
    threshold: u8,
    state: State,
    prev: ThreadId,
    next: ThreadId,
    key: Id,
    // Keep the tag beside the byte fields. Zero is a valid absolute
    // deadline after wraparound, so it cannot double as "wait forever".
    deadline: Tick,
    timed: bool,
    wake: Wake,
}
impl Thread {
    fn matches_queue(&self, level: usize) -> bool {
        if level == PRIORITIES {
            self.state == State::Waiting
        } else {
            self.state == State::Ready && level == self.priority as usize
        }
    }

    const EMPTY: Self = Self {
        app: NONE,
        base: 0,
        priority: 0,
        threshold: 0,
        state: State::Dormant,
        prev: NONE,
        next: NONE,
        key: SLEEP_KEY,
        deadline: 0,
        timed: false,
        wake: Wake::None,
    };
    fn timeout(&self) -> Timeout {
        if self.timed {
            Timeout::At(self.deadline)
        } else {
            Timeout::Never
        }
    }
    pub fn app(&self) -> u8 {
        self.app
    }
    pub fn priority(&self) -> u8 {
        self.priority
    }
    pub fn base(&self) -> u8 {
        self.base
    }
    pub fn state(&self) -> State {
        self.state
    }
    pub fn wake(&self) -> Wake {
        self.wake
    }
    pub fn waiting_key(&self) -> Option<Id> {
        (self.state == State::Waiting).then_some(self.key)
    }
    pub fn waiting_for(&self, key: Id) -> bool {
        self.waiting_key() == Some(key)
    }
}

#[derive(Clone, Copy)]
struct Queue {
    head: u8,
    tail: u8,
}
impl Queue {
    const EMPTY: Self = Self {
        head: NONE,
        tail: NONE,
    };

    fn detach(&mut self, threads: &mut [Thread], prev: u8, next: u8) {
        if threads.len() == 1 {
            *self = Self::EMPTY;
            return;
        }
        if prev == NONE {
            self.head = next;
        } else {
            threads[prev as usize].next = next;
        }
        if next == NONE {
            self.tail = prev;
        } else {
            threads[next as usize].prev = prev;
        }
    }
}

/// The running thread stays on its ready queue. Idle has no TCB or ready bit.
/// A single FIFO links all waiters. Key lookup and time scans visit at most N TCBs.
pub struct CoreState<const N: usize> {
    threads: [Thread; N],
    ready: [Queue; PRIORITIES],
    waiting: Queue,
    bitmap: u32,
    current: u8,
    now: Tick,
    quantum: Tick,
    slice: Tick,
    rotate: bool,
}
impl<const N: usize> CoreState<N> {
    pub const fn new(now: Tick, quantum: Tick) -> Self {
        assert!(N <= 32 && quantum <= MAX_INTERVAL);
        Self {
            threads: [Thread::EMPTY; N],
            ready: [Queue::EMPTY; PRIORITIES],
            waiting: Queue::EMPTY,
            bitmap: 0,
            current: NONE,
            now,
            quantum,
            slice: quantum,
            rotate: false,
        }
    }
    pub fn now(&self) -> Tick {
        self.now
    }
    pub fn bitmap(&self) -> u32 {
        self.bitmap
    }
    pub fn current(&self) -> Option<ThreadId> {
        (self.current != NONE).then_some(self.current)
    }
    /// Read-only view for a bounded scheduler pass. The borrow cannot
    /// survive a queue mutation and includes dormant slots.
    pub fn threads(&self) -> &[Thread; N] {
        &self.threads
    }
    pub fn thread(&self, id: ThreadId) -> Ss<&Thread> {
        self.threads.get(id as usize).ok_or(SsResult::Invalid)
    }
    pub fn start(&mut self, id: ThreadId, app: u8, priority: u8, threshold: u8) -> Ss {
        if priority >= PRIORITIES as u8 || threshold > priority || app == NONE {
            return Err(SsResult::Invalid);
        }
        if self.thread(id)?.state != State::Dormant {
            return Err(SsResult::State);
        }
        self.threads[id as usize] = Thread {
            app,
            base: priority,
            priority,
            threshold,
            ..Thread::EMPTY
        };
        self.enqueue(id, State::Ready);
        Ok(())
    }
    pub fn remove(&mut self, id: ThreadId) -> Ss {
        if self.thread(id)?.state == State::Dormant {
            return Err(SsResult::State);
        }
        self.unlink(id);
        self.threads[id as usize] = Thread::EMPTY;
        Ok(())
    }
    fn enqueue(&mut self, id: u8, state: State) {
        let p = self.threads[id as usize].priority;
        let q = if state == State::Ready {
            self.bitmap |= 1 << p;
            &mut self.ready[p as usize]
        } else {
            &mut self.waiting
        };
        if N == 1 || q.tail == NONE {
            q.head = id;
        } else {
            self.threads[q.tail as usize].next = id;
        }
        let t = &mut self.threads[id as usize];
        t.prev = q.tail;
        t.next = NONE;
        t.state = state;
        q.tail = id;
    }
    fn unlink(&mut self, id: u8) {
        let t = self.threads[id as usize];
        let q = match t.state {
            State::Ready => &mut self.ready[t.priority as usize],
            State::Waiting => &mut self.waiting,
            _ => return,
        };
        q.detach(&mut self.threads, t.prev, t.next);
        if q.head == NONE && t.state == State::Ready {
            self.bitmap &= !(1 << t.priority);
        }
        if self.current == id {
            self.current = NONE;
            self.rotate = false;
        }
        let old = &mut self.threads[id as usize];
        old.prev = NONE;
        old.next = NONE;
    }
    pub fn suspend(&mut self, id: u8) -> Ss {
        if self.thread(id)?.state != State::Ready {
            return Err(SsResult::State);
        }
        self.unlink(id);
        self.threads[id as usize].state = State::Suspended;
        Ok(())
    }
    pub fn resume(&mut self, id: u8) -> Ss {
        if self.thread(id)?.state != State::Suspended {
            return Err(SsResult::State);
        }
        self.enqueue(id, State::Ready);
        Ok(())
    }
    pub fn set_effective(&mut self, id: u8, p: u8) -> Ss {
        let t = *self.thread(id)?;
        if t.state == State::Dormant || p > t.base {
            return Err(SsResult::Invalid);
        }
        if p != t.priority {
            let current = self.current == id;
            if t.state == State::Ready {
                self.unlink(id);
            }
            self.threads[id as usize].priority = p;
            if t.state == State::Ready {
                self.enqueue(id, State::Ready);
            }
            if current {
                self.current = id;
            }
        }
        Ok(())
    }
    pub fn wait(&mut self, id: u8, key: Id, ticks: Tick) -> Ss {
        if self.thread(id)?.state != State::Ready {
            return Err(SsResult::State);
        }
        if ticks == 0 {
            return Err(SsResult::WouldBlock);
        }
        let timeout = Timeout::after(self.now, ticks)?;
        self.unlink(id);
        let t = &mut self.threads[id as usize];
        t.key = key;
        (t.timed, t.deadline) = match timeout {
            Timeout::At(end) => (true, end),
            Timeout::Never => (false, 0),
        };
        t.wake = Wake::None;
        self.enqueue(id, State::Waiting);
        Ok(())
    }
    pub fn sleep(&mut self, ticks: Tick) -> Ss {
        let id = self.current().ok_or(SsResult::Context)?;
        if ticks == 0 {
            self.yield_current();
            return Ok(());
        }
        if ticks > MAX_INTERVAL {
            return Err(SsResult::Invalid);
        }
        self.wait(id, SLEEP_KEY, ticks)
    }
    pub fn wake(&mut self, id: u8, reason: Wake) -> Ss {
        let t = *self.thread(id)?;
        if t.state != State::Waiting {
            return Err(SsResult::State);
        }
        // A waiting thread is never current and has no ready bit. Move
        // directly between lists. enqueue overwrites both old links.
        self.waiting.detach(&mut self.threads, t.prev, t.next);
        let t = &mut self.threads[id as usize];
        t.wake = reason;
        t.timed = false;
        t.deadline = 0;
        self.enqueue(id, State::Ready);
        Ok(())
    }
    pub fn best_waiter(&self, key: Id) -> Option<u8> {
        let mut node = self.waiting.head;
        let mut priority = NONE;
        let mut best = None;
        for _ in 0..N {
            if node == NONE {
                break;
            }
            let t = &self.threads[node as usize];
            if t.key == key && t.priority < priority {
                priority = t.priority;
                best = Some(node);
            }
            node = t.next;
        }
        best
    }
    pub fn signal(&mut self, key: Id) -> Option<u8> {
        let id = self.best_waiter(key)?;
        self.wake(id, Wake::Signalled).ok()?;
        Some(id)
    }
    pub fn yield_current(&mut self) {
        self.rotate = true;
    }
    pub fn select(&mut self) -> Option<u8> {
        self.select_allowed(u32::MAX)
    }
    /// Bit i allows thread i to run. Windows and budgets supply this mask.
    pub fn select_allowed(&mut self, mask: u32) -> Option<u8> {
        let prev = self.current;
        let rotate = self.rotate;
        self.rotate = false;
        if N > 1 && prev != NONE && rotate {
            self.unlink(prev);
            self.enqueue(prev, State::Ready);
        }
        let mut pick = self.first_allowed(mask);
        if prev != NONE && !rotate && mask & (1 << prev) != 0 && pick != NONE {
            let running = self.threads[prev as usize];
            if self.threads[pick as usize].priority >= running.threshold.min(running.priority) {
                pick = prev;
            }
        }
        self.current = pick;
        if prev != pick || rotate {
            self.slice = self.quantum;
        }
        self.current()
    }
    #[inline]
    fn first_allowed(&self, mask: u32) -> u8 {
        // An unrestricted dispatch needs only the first occupied FIFO.
        // trailing_zeros(0) is 32, just outside this 32-entry table.
        if mask == u32::MAX {
            return self
                .ready
                .get(self.bitmap.trailing_zeros() as usize)
                .map_or(NONE, |q| q.head);
        }
        let mut levels = self.bitmap;
        for _ in 0..PRIORITIES {
            if levels == 0 {
                break;
            }
            let level = levels.trailing_zeros();
            levels &= levels - 1;
            let mut id = self.ready[level as usize].head;
            for _ in 0..N {
                if id == NONE {
                    break;
                }
                if mask & (1 << id) != 0 {
                    return id;
                }
                id = self.threads[id as usize].next;
            }
        }
        NONE
    }
    /// Return the number of ticks to the next wait expiry or slice boundary.
    pub fn next_event(&self) -> Tick {
        let mut dt = if self.current != NONE && self.quantum > 0 {
            self.slice
        } else {
            MAX_INTERVAL
        };
        for t in &self.threads {
            if t.state == State::Waiting {
                dt = dt.min(t.timeout().remaining(self.now));
            }
        }
        dt
    }
    pub fn advance(&mut self, elapsed: Tick) -> Ss {
        self.advance_with_events(elapsed).map(|_| ())
    }
    /// Returns whether this time advance can change who runs. A false result
    /// never cancels an existing dispatch request. Callers with additional
    /// eligibility constraints still have to evaluate their own events.
    pub fn advance_with_events(&mut self, elapsed: Tick) -> Ss<bool> {
        if elapsed > MAX_INTERVAL {
            return Err(SsResult::Invalid);
        }
        self.now = self.now.wrapping_add(elapsed);
        if self.current != NONE && self.quantum > 0 {
            self.slice = self.slice.saturating_sub(elapsed);
            if self.slice == 0 {
                self.rotate = true;
            }
        }
        let mut dispatch = self.rotate || (self.current == NONE && self.bitmap != 0);
        // Traverse in wait order, also when equal-priority deadlines coincide.
        let mut id = self.waiting.head;
        for _ in 0..N {
            if id == NONE {
                break;
            }
            let t = self.threads[id as usize];
            if t.timeout().due(self.now) {
                dispatch = true;
                self.wake(
                    id,
                    if t.key == SLEEP_KEY {
                        Wake::Elapsed
                    } else {
                        Wake::TimedOut
                    },
                )?;
            }
            id = t.next;
        }
        Ok(dispatch)
    }

    /// Structural audit for tests and supervisors, outside the switch path.
    pub fn consistent(&self) -> bool {
        let mut seen = 0u32;
        for (level, q) in self
            .ready
            .iter()
            .chain(core::iter::once(&self.waiting))
            .enumerate()
        {
            if level < PRIORITIES && (q.head != NONE) != (self.bitmap & (1 << level) != 0) {
                return false;
            }
            let mut id = q.head;
            let mut prev = NONE;
            for _ in 0..N {
                if id == NONE {
                    break;
                }
                let Ok(t) = self.thread(id) else {
                    return false;
                };
                if seen & (1 << id) != 0 || t.prev != prev {
                    return false;
                }
                if !t.matches_queue(level) {
                    return false;
                }
                seen |= 1 << id;
                prev = id;
                id = t.next;
            }
            if id != NONE || q.tail != prev {
                return false;
            }
        }
        self.threads.iter().enumerate().all(|(i, t)| {
            matches!(t.state, State::Waiting | State::Ready) == (seen & (1 << i) != 0)
        }) && self
            .current()
            .is_none_or(|id| self.thread(id).is_ok_and(|t| t.state == State::Ready))
    }
}

/// Allocate only for threads with a configured notification slot.
#[derive(Clone, Copy, Default)]
pub struct Notification {
    bits: u32,
}
impl Notification {
    pub const fn new() -> Self {
        Self { bits: 0 }
    }
    pub fn send<const N: usize>(&mut self, core: &mut CoreState<N>, target: u8, bits: u32) -> Ss {
        let t = core.thread(target)?;
        if bits == 0 || t.state == State::Dormant {
            return Err(SsResult::Invalid);
        }
        self.bits |= bits;
        if t.waiting_for(NOTIFY_KEY) {
            core.wake(target, Wake::Signalled)?;
        }
        Ok(())
    }
    pub fn pending(&self) -> bool {
        self.bits != 0
    }
    pub fn take(&mut self) -> Ss<u32> {
        if self.bits == 0 {
            return Err(SsResult::Empty);
        }
        Ok(core::mem::take(&mut self.bits))
    }
}
