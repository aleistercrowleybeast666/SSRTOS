//! Safe scoped access to native SSRTOS blocks. A block cannot be cloned or
//! moved to a different Rust thread. Transfer goes through the kernel FIFO.
use super::{checked, Error, Result};
use core::marker::PhantomData;
use ss_core::{BlockHandle, INVALID_ID};

#[repr(C)]
struct View {
    data: *mut u8,
    len: u32,
}

extern "C" {
    fn ss_comm_pool_acquire_try(pool: u16, lease: *mut BlockHandle) -> i32;
    fn ss_comm_pool_receive_try(pool: u16, lease: *mut BlockHandle) -> i32;
    fn ss_comm_pool_view(pool: u16, lease: *const BlockHandle, view: *mut View) -> i32;
    fn ss_comm_pool_send_try(pool: u16, lease: *const BlockHandle, target: u16) -> i32;
    fn ss_comm_pool_release(pool: u16, lease: *const BlockHandle) -> i32;
}

/// A unique lease within one application. Drop returns any still-owned
/// block. Use explicit release to report errors. Native code in this app
/// must respect the same single-owner rule and must never keep old views.
#[must_use]
pub struct Block {
    pool: u16,
    handle: BlockHandle,
    active: bool,
    local: PhantomData<*mut ()>,
}

impl Block {
    fn obtain(pool: u16, incoming: bool) -> Result<Self> {
        let mut handle = BlockHandle {
            slot: INVALID_ID,
            owner: INVALID_ID,
            generation_lo: 0,
            generation_hi: 0,
        };
        // SAFETY: the stack output is fully writable and lives through this call.
        checked(unsafe {
            if incoming {
                ss_comm_pool_receive_try(pool, &mut handle)
            } else {
                ss_comm_pool_acquire_try(pool, &mut handle)
            }
        })?;
        Ok(Self {
            pool,
            handle,
            active: true,
            local: PhantomData,
        })
    }

    /// Acquire an unused, cleared block, or return EXHAUSTED.
    pub fn acquire(pool: u16) -> Result<Self> {
        Self::obtain(pool, false)
    }

    /// Receive the oldest queued block addressed to the calling thread.
    pub fn receive(pool: u16) -> Result<Self> {
        Self::obtain(pool, true)
    }

    fn token(&self) -> Result<BlockHandle> {
        if self.active {
            Ok(self.handle)
        } else {
            Err(Error::STALE)
        }
    }

    /// No kernel copy. The borrow cannot outlive a send or release.
    pub fn bytes_mut(&mut self) -> Result<&mut [u8]> {
        let handle = self.token()?;
        let mut view = View {
            data: core::ptr::null_mut(),
            len: 0,
        };
        // SAFETY: two separate live stack records, never lent across a wait.
        checked(unsafe { ss_comm_pool_view(self.pool, &handle, &mut view) })?;
        if view.data.is_null() || !(4..=1024).contains(&view.len) || !view.len.is_multiple_of(4) {
            return Err(Error::FAULT);
        }
        // SAFETY: a successful view denotes an initialized, exclusive block
        // reserved by the linker. Only one Block can possess this generation.
        // The current thread cannot safely release or send it during the borrow.
        Ok(unsafe { core::slice::from_raw_parts_mut(view.data, view.len as usize) })
    }

    /// Transfer ownership, preserving this lease on failure. On success,
    /// subsequent calls on this object return STALE.
    pub fn send(&mut self, target: u16) -> Result {
        let handle = self.token()?;
        // SAFETY: only the stack copy of the token is passed to this SVC.
        checked(unsafe { ss_comm_pool_send_try(self.pool, &handle, target) })?;
        self.active = false;
        Ok(())
    }

    pub fn release(&mut self) -> Result {
        let handle = self.token()?;
        // SAFETY: the stack record is readable. There are no live safe views.
        checked(unsafe { ss_comm_pool_release(self.pool, &handle) })?;
        self.active = false;
        Ok(())
    }
}
impl Drop for Block {
    fn drop(&mut self) {
        if self.active {
            let _ = self.release();
        }
    }
}
