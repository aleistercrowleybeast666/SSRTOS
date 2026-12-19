//! Ownership metadata for app-local zero-copy block transfers. The kernel
//! alone holds this ledger. Each pool has a disjoint contiguous range of
//! global slot numbers. Payload bytes remain in the application's data region.
use core::ops::Range;
use ss_core::{BlockHandle, Id, Ss, SsResult, INVALID_ID};

#[derive(Clone, Copy, Eq, PartialEq)]
enum Status {
    Free,
    Held,
    Queued,
}

#[derive(Clone, Copy)]
struct Record {
    low: u32,
    high: u32,
    owner: Id,
    status: Status,
}

impl Record {
    const EMPTY: Self = Self {
        low: 0,
        high: 0,
        owner: INVALID_ID,
        status: Status::Free,
    };
    fn grant(self, index: usize) -> BlockHandle {
        BlockHandle {
            slot: index as Id,
            owner: self.owner,
            generation_lo: self.low,
            generation_hi: self.high,
        }
    }

    fn advance(&mut self) -> Ss {
        let generation = (u64::from(self.high) << 32) | u64::from(self.low);
        let next = generation.checked_add(1).ok_or(SsResult::Exhausted)?;
        self.low = next as u32;
        self.high = (next >> 32) as u32;
        Ok(())
    }

    fn free(&mut self) {
        // Never reset the generation, even on application restart.
        self.owner = INVALID_ID;
        self.status = Status::Free;
    }
}

/// Caller serializes an entire operation (including payload initialization
/// or clearing) and supplies a trusted, disjoint, per-object slot range.
/// The FIFO stores only indices. There is one descriptor per pending block.
pub struct BlockLedger<const N: usize> {
    slots: [Record; N],
    order: [Id; N],
    len: usize,
}

impl<const N: usize> Default for BlockLedger<N> {
    fn default() -> Self {
        Self::new()
    }
}

impl<const N: usize> BlockLedger<N> {
    pub const fn new() -> Self {
        assert!(N <= u16::MAX as usize);
        Self {
            slots: [Record::EMPTY; N],
            order: [0; N],
            len: 0,
        }
    }

    fn check_range(range: &Range<usize>) -> Ss {
        if range.is_empty() || range.end > N {
            Err(SsResult::Invalid)
        } else {
            Ok(())
        }
    }

    pub fn acquire(&mut self, range: Range<usize>, caller: Id) -> Ss<BlockHandle> {
        Self::check_range(&range)?;
        if caller == INVALID_ID {
            return Err(SsResult::Invalid);
        }
        for index in range {
            let slot = &mut self.slots[index];
            if slot.status == Status::Free && slot.advance().is_ok() {
                slot.owner = caller;
                slot.status = Status::Held;
                return Ok(slot.grant(index));
            }
        }
        Err(SsResult::Exhausted)
    }

    pub fn resolve(&self, range: Range<usize>, caller: Id, handle: BlockHandle) -> Ss<usize> {
        Self::check_range(&range)?;
        let index = usize::from(handle.slot);
        if !range.contains(&index) {
            return Err(SsResult::Invalid);
        }
        let slot = self.slots[index];
        if slot.status != Status::Held
            || handle.generation_lo != slot.low
            || handle.generation_hi != slot.high
        {
            return Err(SsResult::Stale);
        }
        if slot.owner != caller || handle.owner != caller {
            return Err(SsResult::Denied);
        }
        Ok(index)
    }

    pub fn send(&mut self, range: Range<usize>, caller: Id, handle: BlockHandle, target: Id) -> Ss {
        if target == INVALID_ID {
            return Err(SsResult::Invalid);
        }
        let index = self.resolve(range, caller, handle)?;
        let next = self.order.get_mut(self.len).ok_or(SsResult::Fault)?;
        let slot = &mut self.slots[index];
        slot.advance()?;
        slot.owner = target;
        slot.status = Status::Queued;
        *next = handle.slot;
        self.len += 1;
        Ok(())
    }

    /// A waiting thread only observes deliveries addressed to that thread.
    pub fn pending(&self, range: Range<usize>, caller: Id) -> bool {
        self.slots.get(range).is_some_and(|slots| {
            slots
                .iter()
                .any(|s| s.owner == caller && s.status == Status::Queued)
        })
    }

    pub fn receive(&mut self, range: Range<usize>, caller: Id) -> Ss<BlockHandle> {
        Self::check_range(&range)?;
        if caller == INVALID_ID {
            return Err(SsResult::Invalid);
        }
        for pos in 0..self.len {
            let index = usize::from(self.order[pos]);
            if range.contains(&index) && self.slots[index].owner == caller {
                let slot = &mut self.slots[index];
                if slot.status != Status::Queued {
                    return Err(SsResult::Fault);
                }
                self.order.copy_within(pos + 1..self.len, pos);
                self.len -= 1;
                slot.status = Status::Held;
                return Ok(slot.grant(index));
            }
        }
        Err(SsResult::Empty)
    }

    /// Return the global index so the caller can scrub the exact block.
    pub fn release(&mut self, range: Range<usize>, caller: Id, handle: BlockHandle) -> Ss<usize> {
        let index = self.resolve(range, caller, handle)?;
        self.slots[index].free();
        Ok(index)
    }

    /// Remove held as well as unclaimed transfers. Preserve relative order of
    /// deliveries to surviving threads, including those using other pools.
    pub fn revoke(
        &mut self,
        range: Range<usize>,
        owner: Option<Id>,
        mut clear: impl FnMut(usize),
    ) -> Ss {
        Self::check_range(&range)?;
        if owner == Some(INVALID_ID) {
            return Err(SsResult::Invalid);
        }
        let mut dirty = false;
        for index in range {
            let slot = &mut self.slots[index];
            if slot.status != Status::Free && owner.is_none_or(|id| slot.owner == id) {
                dirty |= slot.status == Status::Queued;
                clear(index);
                slot.free();
            }
        }
        if dirty {
            let mut keep = 0;
            for pos in 0..self.len {
                let id = self.order[pos];
                if self.slots[usize::from(id)].status == Status::Queued {
                    self.order[keep] = id;
                    keep += 1;
                }
            }
            self.len = keep;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn carry_on_send_cannot_revive_a_previous_low_word() {
        let mut ledger = BlockLedger::<1>::new();
        ledger.slots[0].low = u32::MAX - 1;
        let before = ledger.acquire(0..1, 1).unwrap();
        assert_eq!(before.generation(), u64::from(u32::MAX));
        ledger.send(0..1, 1, before, 1).unwrap();
        let after = ledger.receive(0..1, 1).unwrap();
        assert_eq!(after.generation(), 1 << 32);
        let old = BlockHandle {
            generation_hi: 0,
            ..after
        };
        assert_eq!(ledger.resolve(0..1, 1, old), Err(SsResult::Stale));
        ledger.release(0..1, 1, after).unwrap();
        assert_eq!(ledger.acquire(0..1, 1).unwrap().generation(), (1 << 32) + 1);
    }

    #[test]
    fn retire_at_last_generation_and_preserve_owner_on_failed_send() {
        let mut ledger = BlockLedger::<2>::new();
        ledger.slots[0].low = u32::MAX - 1;
        ledger.slots[0].high = u32::MAX;
        let h = ledger.acquire(0..1, 1).unwrap();
        assert_eq!(ledger.send(0..1, 1, h, 2), Err(SsResult::Exhausted));
        assert_eq!(ledger.resolve(0..1, 1, h), Ok(0));
        assert!(!ledger.pending(0..1, 2));
        ledger.release(0..1, 1, h).unwrap();
        ledger.revoke(0..2, None, |_| panic!()).unwrap();
        assert_eq!(ledger.acquire(0..1, 1), Err(SsResult::Exhausted));
        assert_eq!(ledger.acquire(0..2, 1).unwrap().slot, 1);
    }
}
