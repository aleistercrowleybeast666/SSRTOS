use ss_core::{Handle, Id, Ss, SsResult, INVALID_ID};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Sample<T> {
    pub value: T,
    pub sequence: u32,
    pub tick: u64,
    pub generation: u32,
}

/// Latest-value copy. Publication and snapshots require the same critical
/// section. Freshness uses an extended clock and rejects a backwards jump.
pub struct State<T: Copy> {
    sample: Option<Sample<T>>,
    sequence: u32,
}
impl<T: Copy> Default for State<T> {
    fn default() -> Self {
        Self::new()
    }
}
impl<T: Copy> State<T> {
    pub const fn new() -> Self {
        Self {
            sample: None,
            sequence: 0,
        }
    }
    pub fn publish(&mut self, value: T, tick: u64, generation: u32) {
        self.sequence = self.sequence.wrapping_add(1);
        self.sample = Some(Sample {
            value,
            sequence: self.sequence,
            tick,
            generation,
        });
    }
    pub fn read(&self, now: u64, max_age: u32) -> Ss<Sample<T>> {
        let s = self.sample.ok_or(SsResult::Empty)?;
        let age = now.checked_sub(s.tick).ok_or(SsResult::Stale)?;
        if max_age != 0 && age > u64::from(max_age) {
            return Err(SsResult::Expired);
        }
        Ok(s)
    }
    pub fn invalidate(&mut self) {
        self.sample = None;
    }
}
/// Kernel-mediated single-writer/multiple-reader snapshots.
pub struct Shared<T: Copy> {
    owner: Id,
    readers: u32,
    data: State<T>,
}
impl<T: Copy> Shared<T> {
    pub fn new(owner: Id, readers: u32) -> Ss<Self> {
        if owner >= 32 {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            owner,
            readers,
            data: State::new(),
        })
    }
    pub fn commit(&mut self, caller: Id, value: T, now: u64, generation: u32) -> Ss {
        if caller != self.owner {
            return Err(SsResult::Denied);
        }
        self.data.publish(value, now, generation);
        Ok(())
    }
    pub fn snapshot(&self, caller: Id, now: u64, max_age: u32) -> Ss<Sample<T>> {
        if caller != self.owner && (caller >= 32 || self.readers & (1 << caller) == 0) {
            return Err(SsResult::Denied);
        }
        self.data.read(now, max_age)
    }
    pub fn invalidate(&mut self, caller: Id) -> Ss {
        if caller != self.owner {
            return Err(SsResult::Denied);
        }
        self.data.invalidate();
        Ok(())
    }
}

#[derive(Clone, Copy)]
struct Slot<T: Copy> {
    value: Option<T>,
    owner: Id,
    generation: u32,
}
/// At generation exhaustion the slot is retired. A transfer rotates the
/// generation, so even a transfer back cannot revive the previous handle.
pub struct Pool<T: Copy, const N: usize> {
    slots: [Slot<T>; N],
}
impl<T: Copy, const N: usize> Default for Pool<T, N> {
    fn default() -> Self {
        Self::new()
    }
}
impl<T: Copy, const N: usize> Pool<T, N> {
    pub const fn new() -> Self {
        assert!(N <= u16::MAX as usize);
        Self {
            slots: [Slot {
                value: None,
                owner: INVALID_ID,
                generation: 0,
            }; N],
        }
    }
    pub fn allocate(&mut self, owner: Id, value: T) -> Ss<Handle> {
        if owner == INVALID_ID {
            return Err(SsResult::Invalid);
        }
        let (index, s) = self
            .slots
            .iter_mut()
            .enumerate()
            .find(|(_, s)| s.value.is_none() && s.generation != u32::MAX)
            .ok_or(SsResult::Exhausted)?;
        s.generation += 1;
        s.owner = owner;
        s.value = Some(value);
        Ok(Handle {
            owner,
            slot: index as Id,
            generation: s.generation,
        })
    }
    fn check(&self, caller: Id, h: Handle) -> Ss<usize> {
        let s = self.slots.get(h.slot as usize).ok_or(SsResult::Invalid)?;
        if s.value.is_none() || s.generation != h.generation {
            return Err(SsResult::Stale);
        }
        if s.owner != caller || h.owner != caller {
            return Err(SsResult::Denied);
        }
        Ok(h.slot as usize)
    }
    pub fn get(&self, caller: Id, h: Handle) -> Ss<&T> {
        self.slots[self.check(caller, h)?]
            .value
            .as_ref()
            .ok_or(SsResult::Stale)
    }
    pub fn get_mut(&mut self, caller: Id, h: Handle) -> Ss<&mut T> {
        let i = self.check(caller, h)?;
        self.slots[i].value.as_mut().ok_or(SsResult::Stale)
    }
    pub fn transfer(&mut self, caller: Id, h: Handle, to: Id) -> Ss<Handle> {
        if to == INVALID_ID {
            return Err(SsResult::Invalid);
        }
        let i = self.check(caller, h)?;
        let s = &mut self.slots[i];
        s.generation = s.generation.checked_add(1).ok_or(SsResult::Exhausted)?;
        s.owner = to;
        Ok(Handle {
            slot: h.slot,
            owner: to,
            generation: s.generation,
        })
    }
    pub fn release(&mut self, caller: Id, h: Handle) -> Ss<T> {
        let i = self.check(caller, h)?;
        self.slots[i].value.take().ok_or(SsResult::Stale)
    }
    pub fn reclaim(&mut self, owner: Id) -> usize {
        let mut count = 0;
        for s in &mut self.slots {
            if s.owner == owner && s.value.take().is_some() {
                count += 1;
            }
        }
        count
    }
}

#[derive(Clone, Copy, Debug)]
enum Call<Q: Copy, R: Copy> {
    Queued(Q),
    Dispatched,
    Replied(R),
}
pub struct Rpc<Q: Copy, R: Copy, const N: usize> {
    server: Id,
    clients: u32,
    slots: Pool<Call<Q, R>, N>,
    pending: crate::Queue<Handle, N>,
}
impl<Q: Copy, R: Copy, const N: usize> Rpc<Q, R, N> {
    pub fn new(server: Id, clients: u32) -> Ss<Self> {
        if server >= 32 || clients == 0 {
            return Err(SsResult::Invalid);
        }
        Ok(Self {
            server,
            clients,
            slots: Pool::new(),
            pending: crate::Queue::new(crate::Overflow::Reject),
        })
    }
    pub fn request(&mut self, caller: Id, input: Q) -> Ss<Handle> {
        if caller >= 32 || self.clients & (1 << caller) == 0 {
            return Err(SsResult::Denied);
        }
        let token = self.slots.allocate(caller, Call::Queued(input))?;
        if let Err(e) = self.pending.push(token) {
            self.slots.release(caller, token)?;
            return Err(e);
        }
        Ok(token)
    }
    pub fn accept(&mut self, server: Id) -> Ss<(Handle, Q)> {
        if self.server != server {
            return Err(SsResult::Denied);
        }
        let h = self.pending.pop()?;
        let v = self.slots.get_mut(h.owner, h)?;
        let Call::Queued(q) = *v else {
            return Err(SsResult::Fault);
        };
        *v = Call::Dispatched;
        Ok((h, q))
    }
    pub fn reply(&mut self, server: Id, h: Handle, response: R) -> Ss {
        if self.server != server {
            return Err(SsResult::Denied);
        }
        let slot = self.slots.get_mut(h.owner, h)?;
        if !matches!(slot, Call::Dispatched) {
            return Err(SsResult::State);
        }
        *slot = Call::Replied(response);
        Ok(())
    }
    pub fn collect(&mut self, caller: Id, h: Handle) -> Ss<R> {
        let Call::Replied(r) = *self.slots.get(caller, h)? else {
            return Err(SsResult::WouldBlock);
        };
        self.slots.release(caller, h)?;
        Ok(r)
    }
    pub fn cancel(&mut self, caller: Id, h: Handle) -> Ss {
        if matches!(self.slots.release(caller, h)?, Call::Queued(_)) {
            for _ in 0..self.pending.len() {
                let next = self.pending.pop()?;
                if next != h {
                    self.pending.push(next)?;
                }
            }
        }
        Ok(())
    }
}
