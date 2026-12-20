//! Standard-mode resources drawn from preconfigured, per-application quotas.
//! These entry points are linked only for projects with a dynamic allocation.
//! The kernel verifies domain, owner and generation on each ticket operation.
use super::{checked, Error, Result};
use core::{ptr::NonNull, slice};

#[repr(C)]
#[derive(Default)]
struct RawAllocation {
    ticket: u32,
    address: u32,
}
const _: () = assert!(core::mem::size_of::<RawAllocation>() == 8);

extern "C" {
    fn ss_app_heap_allocate(bytes: u32, out: *mut RawAllocation) -> i32;
    fn ss_app_heap_free(ticket: u32) -> i32;
    fn ss_kernel_thread_create(entry: u16, priority: u32, ticket: *mut u32) -> i32;
    fn ss_kernel_thread_destroy(ticket: u32) -> i32;
    fn ss_comm_object_create(kind: u32, parameter: u32, ticket: *mut u32) -> i32;
    fn ss_comm_object_destroy(ticket: u32) -> i32;
    fn ss_comm_object_apply_try(
        ticket: u32,
        operation: u32,
        argument: u32,
        result: *mut u32,
    ) -> i32;
}

/// Unique non-Send allocation. Explicit release reports errors. Normal scope
/// exit returns the allocation. Terminating a thread cannot run Drop.
#[must_use]
pub struct Allocation {
    ticket: u32,
    storage: Option<NonNull<u8>>,
    length: usize,
}

impl Allocation {
    pub fn allocate(bytes: usize) -> Result<Self> {
        if bytes == 0 {
            return Err(Error::INVALID);
        }
        if bytes > isize::MAX as usize {
            return Err(Error::OVERFLOW);
        }
        let len = u32::try_from(bytes).map_err(|_| Error::OVERFLOW)?;
        let mut raw = RawAllocation::default();
        // SAFETY: writable aligned ticket/address pair on the caller's stack.
        checked(unsafe { ss_app_heap_allocate(len, &mut raw) })?;
        if raw.address == 0
            || !raw.address.is_multiple_of(8)
            || raw.address.checked_add(len).is_none()
        {
            // A malformed successful return violates the ABI. Relinquish this
            // ticket without dereferencing an untrusted address in the caller.
            unsafe { ss_app_heap_free(raw.ticket) };
            return Err(Error::FAULT);
        }
        Ok(Self {
            ticket: raw.ticket,
            storage: NonNull::new(core::ptr::with_exposed_provenance_mut(raw.address as usize)),
            length: bytes,
        })
    }

    /// Only the requested bytes are exposed, excluding any alignment padding.
    pub fn bytes_mut(&mut self) -> Result<&mut [u8]> {
        let base = self.storage.ok_or(Error::STALE)?;
        // SAFETY: the kernel exposes a cleared and disjoint live allocation
        // in the application's heap. The private ticket is never duplicated
        // by this SDK. Native code must not free or reuse a Rust-owned ticket.
        // The exclusive borrow prevents release or Drop while a slice is live.
        Ok(unsafe { slice::from_raw_parts_mut(base.as_ptr(), self.length) })
    }

    pub fn release(&mut self) -> Result {
        if self.storage.is_none() {
            return Err(Error::STALE);
        }
        checked(unsafe { ss_app_heap_free(self.ticket) })?;
        self.storage = None;
        Ok(())
    }
}

impl Drop for Allocation {
    fn drop(&mut self) {
        if self.storage.is_some() {
            let _ = self.release();
        }
    }
}

/// A worker ticket is not a thread ID. Dropping it does not kill the worker.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(transparent)]
pub struct Worker(pub u32);

impl Worker {
    /// Entry is an index in this application's build-time allowlist.
    pub fn create(entry: u16, priority: u8) -> Result<Self> {
        let mut ticket = 0;
        checked(unsafe { ss_kernel_thread_create(entry, priority.into(), &mut ticket) })?;
        Ok(Self(ticket))
    }

    pub fn destroy(self) -> Result {
        checked(unsafe { ss_kernel_thread_destroy(self.0) })
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum Kind {
    Semaphore = 1,
    Mutex,
    Queue,
    Timer,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Give,
    Take,
    Lock,
    Unlock,
    Repair,
    Send(u32),
    Receive,
    Arm(u32),
    Poll,
    Cancel,
    Periodic(u32),
}

/// A ticket can be passed through a queue within the same application.
/// Copies are non-owning. Destruction is explicit and invalidates all copies.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Object {
    pub kind: Kind,
    pub ticket: u32,
}

impl Object {
    /// Parameter is the semaphore limit, 8 for a queue, or 0 otherwise.
    pub fn create(kind: Kind, parameter: u32) -> Result<Self> {
        let mut ticket = 0;
        checked(unsafe { ss_comm_object_create(kind as u32, parameter, &mut ticket) })?;
        Ok(Self { kind, ticket })
    }

    pub fn destroy(self) -> Result {
        checked(unsafe { ss_comm_object_destroy(self.ticket) })
    }

    /// Nonblocking operation. The local kind only selects the operation code.
    /// When importing a ticket the caller must supply the actual kind.
    pub fn apply_try(self, action: Action) -> Result<u32> {
        let (op, value) = match (self.kind, action) {
            (Kind::Semaphore, Action::Give) | (Kind::Mutex, Action::Lock) => (1, 0),
            (Kind::Semaphore, Action::Take)
            | (Kind::Mutex, Action::Unlock)
            | (Kind::Queue, Action::Receive)
            | (Kind::Timer, Action::Poll) => (2, 0),
            (Kind::Mutex, Action::Repair) | (Kind::Timer, Action::Cancel) => (3, 0),
            (Kind::Queue, Action::Send(n)) | (Kind::Timer, Action::Arm(n)) => (1, n),
            (Kind::Timer, Action::Periodic(n)) => (4, n),
            _ => return Err(Error::INVALID),
        };
        let mut result = 0;
        checked(unsafe { ss_comm_object_apply_try(self.ticket, op, value, &mut result) })?;
        Ok(result)
    }
}
