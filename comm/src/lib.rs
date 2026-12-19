//! Fixed storage IPC. The caller holds the kernel critical section for the
//! complete predicate-test, enqueue and wake transaction. No implicit locks.
#![no_std]
#![forbid(unsafe_code)]
mod buffer;
mod events;
mod leases;
mod mutex;
mod sync;
mod transfer;
pub use buffer::*;
pub use events::*;
pub use leases::*;
pub use mutex::*;
pub use ss_kernel::Notification;
pub use sync::*;
pub use transfer::*;
