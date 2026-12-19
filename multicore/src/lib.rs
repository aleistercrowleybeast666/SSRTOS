//! Optional static multiprocessor partition and inter-core communication.
#![no_std]
#![forbid(unsafe_code)]
#[cfg(test)]
extern crate std;

#[cfg(target_has_atomic = "32")]
pub mod channel;
pub mod local;
