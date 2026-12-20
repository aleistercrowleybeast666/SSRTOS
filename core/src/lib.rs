//! Shared wire and time contract. No allocation, no architecture dependencies.
#![no_std]
#![forbid(unsafe_code)]

pub mod usb;

pub type Tick = u32;
pub type Id = u16;
pub const ABI_VERSION: u32 = 0x0001_0000;
pub const INVALID_ID: Id = Id::MAX;
pub const FOREVER: Tick = Tick::MAX;
pub const MAX_INTERVAL: Tick = i32::MAX as u32;

/// Maximum bytes in a single fixed port message and in the copies to
/// destinations of one publication. These are not limits on byte streams.
pub const PORT_MESSAGE_MAX_BYTES: usize = 512;
pub const PORT_FANOUT_MAX_BYTES: usize = 1024;

#[derive(Debug, Copy, Clone, Eq, PartialEq)]
#[repr(i32)]
pub enum SsResult {
    Ok = 0,
    Invalid = -1,
    Full = -2,
    Empty = -3,
    Timeout = -4,
    Denied = -5,
    Busy = -6,
    Stale = -7,
    State = -8,
    Overflow = -9,
    Context = -10,
    Fault = -11,
    Unsupported = -12,
    Exhausted = -13,
    OwnerDied = -14,
    Partial = -15,
    Deadlock = -16,
    Cancelled = -17,
    WouldBlock = -18,
    Expired = -19,
    Io = -20,
}
pub type Ss<T = ()> = Result<T, SsResult>;

/// Only compare instants known to be separated by at most MAX_INTERVAL.
#[inline]
pub const fn reached(now: Tick, deadline: Tick) -> bool {
    (now.wrapping_sub(deadline) as i32) >= 0
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Timeout {
    Never,
    At(Tick),
}
impl Timeout {
    pub fn after(now: Tick, interval: Tick) -> Ss<Self> {
        match interval {
            FOREVER => Ok(Self::Never),
            0..=MAX_INTERVAL => Ok(Self::At(now.wrapping_add(interval))),
            _ => Err(SsResult::Invalid),
        }
    }
    pub const fn due(self, now: Tick) -> bool {
        match self {
            Self::Never => false,
            Self::At(t) => reached(now, t),
        }
    }
    pub const fn remaining(self, now: Tick) -> Tick {
        match self {
            Self::Never => FOREVER,
            Self::At(t) => {
                if reached(now, t) {
                    0
                } else {
                    t.wrapping_sub(now)
                }
            }
        }
    }
}

/// A generation must never wrap into an old, still valid capability.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(C)]
pub struct Handle {
    pub slot: Id,
    pub owner: Id,
    pub generation: u32,
}

/// Dedicated 12-byte block transfer ABI. Both 32-bit words are required,
/// including on targets without native 64-bit loads. Generic Handle is unchanged.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(C)]
pub struct BlockHandle {
    pub slot: Id,
    pub owner: Id,
    pub generation_lo: u32,
    pub generation_hi: u32,
}

impl BlockHandle {
    pub const fn generation(self) -> u64 {
        ((self.generation_hi as u64) << 32) | self.generation_lo as u64
    }
}
const _: () = assert!(core::mem::size_of::<BlockHandle>() == 12);

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[repr(C)]
pub struct Region {
    pub base: u32,
    pub size: u32,
}
impl Region {
    pub const fn valid(self) -> bool {
        self.size > 0 && self.base.checked_add(self.size - 1).is_some()
    }
    pub const fn contains(self, address: u32, length: u32) -> bool {
        self.valid()
            && address >= self.base
            && length != 0
            && length <= self.size
            && address - self.base <= self.size - length
    }
    pub const fn overlaps(self, other: Self) -> bool {
        self.contains(other.base, 1) || other.contains(self.base, 1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn timeout_across_rollover() {
        let now = u32::MAX - 3;
        let expiry = Timeout::after(now, 6).unwrap();
        assert_eq!(expiry.remaining(0), 2);
        assert!(!expiry.due(1));
        assert!(expiry.due(2));
        assert!(!Timeout::after(now, FOREVER).unwrap().due(123));
        assert_eq!(
            Timeout::after(now, MAX_INTERVAL + 1),
            Err(SsResult::Invalid)
        );
    }
    #[test]
    fn ranges_do_not_wrap() {
        let r = Region {
            base: 0xffff_f000,
            size: 4096,
        };
        assert!(r.contains(u32::MAX, 1));
        assert!(!r.contains(u32::MAX, 2));
        assert!(!r.contains(0, 1));
        assert!(!r.contains(r.base, 0));
        assert!(!Region {
            base: 2,
            size: u32::MAX
        }
        .valid());
        assert_eq!(core::mem::size_of::<Handle>(), 8);
        assert_eq!(core::mem::size_of::<SsResult>(), 4);
    }
}
