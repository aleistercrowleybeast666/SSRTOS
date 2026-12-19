//! App-local block pool SVC transactions. The kernel owns the slot ledger.
//! A pointer can only address its owner's linker-reserved BSS prefix.
use super::*;
use ss_core::BlockHandle;

#[repr(transparent)]
pub(crate) struct Base(pub(crate) *mut u8);
// SAFETY: an immutable table of raw linker addresses, never Rust references
// into an application. The critical section serializes kernel operations.
unsafe impl Sync for Base {}

impl Def {
    pub(super) fn span(self) -> core::ops::Range<usize> {
        self.slot..self.slot + self.capacity
    }

    fn size(self) -> usize {
        (usize::from(self.flags) + 1) * 4
    }

    fn address(self, index: usize) -> *mut u8 {
        let offset = self.offset + (index - self.slot) * self.size();
        POOL_BASE[self.owner as usize].0.wrapping_add(offset)
    }

    fn clear(self, index: usize) {
        // SAFETY: the descriptor and the globally unique slot were checked.
        // The caller no longer holds the payload. Neither the saved thread
        // stack nor any kernel object can overlap the reserved range.
        unsafe {
            core::ptr::write_bytes(self.address(index), 0, self.size());
        }
    }
}

impl Objects {
    /// Clear active blocks, including queued deliveries to a departing ID.
    pub(crate) fn revoke_blocks(&mut self, owner: u8, thread: u8) -> Ss {
        for &d in &IPC {
            if d.owner == owner && d.kind == Kind::Pool {
                self.blocks
                    .revoke(d.span(), Some(u16::from(thread)), |i| d.clear(i))?;
            }
        }
        Ok(())
    }

    #[cfg(ss_lifecycle)]
    pub(super) fn reset_pool(&mut self, d: Def) -> Ss {
        // Clear the full extent, including free blocks an app could have
        // changed through a dangling native pointer within its own MPU domain.
        self.blocks.revoke(d.span(), None, |_| {})?;
        // SAFETY: only called with the app and its DMA stopped.
        unsafe {
            core::ptr::write_bytes(d.address(d.slot), 0, d.capacity * d.size());
        }
        Ok(())
    }
}

impl Runtime {
    fn stack_record(&self, frame: usize, address: usize, len: usize) -> Ss {
        self.output_word(self.actual, frame, address)?;
        if !self.saved[self.actual].contains(address, len) {
            return Err(SsResult::Denied);
        }
        Ok(())
    }

    pub(super) fn pool_call(&mut self, frame: usize, d: Def, op: u32, address: usize) -> Ss {
        self.stack_record(frame, address, 12)?;
        let caller = self.actual as u16;
        if op == 70 || op == 73 {
            let handle = if op == 70 {
                let h = self.ipc.blocks.acquire(d.span(), caller)?;
                d.clear(h.slot as usize);
                h
            } else {
                self.ipc.blocks.receive(d.span(), caller)?
            };
            write(address, u32::from(handle.slot) | (u32::from(caller) << 16));
            write(address + 4, handle.generation_lo);
            write(address + 8, handle.generation_hi);
            return Ok(());
        }
        let packed = read(address);
        let handle = BlockHandle {
            slot: packed as u16,
            owner: (packed >> 16) as u16,
            generation_lo: read(address + 4),
            generation_hi: read(address + 8),
        };
        let arg = read(frame + 8) as usize;
        match op {
            71 => {
                self.stack_record(frame, arg, 8)?;
                if address < arg + 8 && arg < address + 12 {
                    return Err(SsResult::Denied);
                }
                let index = self.ipc.blocks.resolve(d.span(), caller, handle)?;
                write(arg, d.address(index) as u32);
                write(arg + 4, d.size() as u32);
            }
            72 => {
                let target = THREADS.get(arg).ok_or(SsResult::Invalid)?;
                if target.app != d.owner {
                    return Err(SsResult::Denied);
                }
                if self.core.thread(arg as u8)?.state() == ss_kernel::State::Dormant {
                    return Err(SsResult::State);
                }
                self.ipc.blocks.send(d.span(), caller, handle, arg as u16)?;
            }
            74 => {
                let index = self.ipc.blocks.release(d.span(), caller, handle)?;
                d.clear(index);
            }
            _ => return Err(SsResult::Invalid),
        }
        Ok(())
    }
}
