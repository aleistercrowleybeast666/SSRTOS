//! Static, non-blocking storage endpoints. Link values come from SS_APP_CONFIG.
//! One live Client per queue pair. Dropping a handle does not revoke a transaction.
#[repr(transparent)]
#[derive(Clone, Copy, Eq, PartialEq, Debug)]
pub struct StorageResult(pub u32);
impl StorageResult {
    pub const OK: Self = Self(0);
    pub const WAIT: Self = Self(1);
    pub const FULL: Self = Self(2);
    pub const BUSY: Self = Self(3);
    pub const TIMEOUT: Self = Self(4);
    pub const INVALID: Self = Self(5);
    pub const DENIED: Self = Self(6);
    pub const NOT_FOUND: Self = Self(7);
    pub const IO: Self = Self(8);
    pub const STATE: Self = Self(9);
    pub const STALE: Self = Self(10);
    pub const CANCELLED: Self = Self(11);
    pub const OFFLINE: Self = Self(12);
    pub const NO_SPACE: Self = Self(13);
    pub const QUARANTINED: Self = Self(14);

    fn checked(self) -> Result<(), Self> {
        if self == Self::OK {
            Ok(())
        } else {
            Err(self)
        }
    }
}
#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Link {
    pub request: u16,
    pub response: u16,
    pub timeout_ticks: u32,
    pub write: u32,
}

#[repr(C)]
#[derive(Default)]
pub struct Client {
    link: Link,
    ticket: u32,
    issued: u32,
    file: u32,
    offset: u32,
    length: u32,
    active: u32,
}

#[repr(C)]
#[derive(Default)]
pub struct Operation {
    pub action: u32,
    pub file: u32,
    pub offset: u32,
    pub length: u32,
    pub data: [u8; 32],
}
impl Operation {
    pub const READ: u32 = 1;
    pub const WRITE: u32 = 2;
}

#[repr(C)]
#[derive(Default, Debug)]
pub struct Reply {
    pub ticket: u32,
    pub issued: u32,
    pub status: u32,
    pub accepted: u32,
    pub file: u32,
    pub offset: u32,
    pub length: u32,
    pub generation: u32,
    pub data: [u8; 32],
}

#[repr(C)]
#[derive(Default, Debug)]
pub struct Stats {
    pub written: u32,
    pub expired: u32,
    pub invalid: u32,
    pub gaps: u32,
    pub errors: u32,
    pub partial: u32,
    pub sequence: u32,
    pub generation: u32,
    pub next_slot: u32,
}

const _: () = {
    use core::mem::size_of;
    assert!(size_of::<Link>() == 12 && size_of::<Client>() == 36);
    assert!(size_of::<Operation>() == 48 && size_of::<Reply>() == 64);
    assert!(size_of::<Stats>() == 36);
};

type Step = unsafe extern "C" fn(
    *mut core::ffi::c_void,
    u32,
    *const Operation,
    *mut [u8; 32],
) -> StorageResult;
extern "C" {
    fn ss_service_storage_open(c: *mut Client, link: Link) -> StorageResult;
    fn ss_service_storage_submit_try(c: *mut Client, op: *const Operation) -> StorageResult;
    fn ss_service_storage_cancel_try(c: *mut Client) -> StorageResult;
    fn ss_service_storage_collect_try(c: *mut Client, reply: *mut Reply) -> StorageResult;
    fn ss_service_store_advance_try(step: Step, context: *mut core::ffi::c_void) -> StorageResult;
    fn ss_service_store_stats(file: u32, stats: *mut Stats) -> StorageResult;
}

impl Client {
    pub fn open(link: Link) -> Result<Self, StorageResult> {
        let mut c = Self::default();
        // SAFETY: the C constructor initializes an exclusive, layout-checked value.
        unsafe { ss_service_storage_open(&mut c, link) }.checked()?;
        Ok(c)
    }
    pub fn active(&self) -> bool {
        self.active != 0
    }
    pub fn submit_try(&mut self, op: &Operation) -> Result<(), StorageResult> {
        // SAFETY: the operation is copied, and no borrow is retained.
        unsafe { ss_service_storage_submit_try(self, op) }.checked()
    }
    pub fn cancel_try(&mut self) -> Result<(), StorageResult> {
        // SAFETY: the client is exclusive for this single queue write.
        unsafe { ss_service_storage_cancel_try(self) }.checked()
    }
    pub fn collect_try(&mut self) -> Result<Reply, StorageResult> {
        let mut reply = Reply::default();
        // SAFETY: C writes one complete reply on success. It retains neither pointer.
        unsafe { ss_service_storage_collect_try(self, &mut reply) }.checked()?;
        Ok(reply)
    }
}

#[derive(Clone, Copy, Eq, PartialEq, Debug)]
pub enum Phase {
    Begin,
    Poll,
    Abort,
}

/// Run only in the dedicated worker. Return WAIT while work is pending.
/// Only a confirmed safe cancellation may return OK to Abort.
pub trait Backend {
    fn step(&mut self, phase: Phase, op: &Operation, output: &mut [u8; 32]) -> StorageResult;
}
unsafe extern "C" fn dispatch<B: Backend>(
    ptr: *mut core::ffi::c_void,
    phase: u32,
    op: *const Operation,
    out: *mut [u8; 32],
) -> StorageResult {
    let phase = match phase {
        0 => Phase::Begin,
        1 => Phase::Poll,
        2 => Phase::Abort,
        _ => return StorageResult::INVALID,
    };
    // SAFETY: the synchronous C dispatcher receives &mut B below and supplies
    // a live operation plus an independent, initialized 32-byte scratch block.
    unsafe { (&mut *ptr.cast::<B>()).step(phase, &*op, &mut *out) }
}
/// Use a single backend for the lifetime of the owning application. Do not reenter.
pub fn advance_try<B: Backend>(backend: &mut B) -> StorageResult {
    // SAFETY: the C dispatcher only invokes the callback within this call.
    unsafe { ss_service_store_advance_try(dispatch::<B>, (backend as *mut B).cast()) }
}
pub fn stats(file: u32) -> Result<Stats, StorageResult> {
    let mut stats = Stats::default();
    // SAFETY: one exclusive output with the checked SsStoreStats layout.
    unsafe { ss_service_store_stats(file, &mut stats) }.checked()?;
    Ok(stats)
}
