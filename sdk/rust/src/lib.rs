//! Typed application calls. The assembly veneers provide the actual ABI.
#![no_std]
extern "C" {
    fn ss_kernel_time_now() -> u32;
    fn ss_kernel_time_sleep(ticks: u32) -> i32;
    fn ss_kernel_thread_yield() -> i32;
    fn ss_kernel_thread_id() -> u16;
    fn ss_comm_notify_send(target: u16, bits: u32) -> i32;
    fn ss_comm_notify_wait(timeout: u32) -> i32;
    fn ss_comm_notify_take_try() -> u32;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(transparent)]
pub struct Error(pub i32);
pub type Result<T = ()> = core::result::Result<T, Error>;
fn checked(status: i32) -> Result {
    if status == 0 {
        Ok(())
    } else {
        Err(Error(status))
    }
}
pub fn now() -> u32 {
    unsafe { ss_kernel_time_now() }
}
pub fn sleep(ticks: u32) -> Result {
    checked(unsafe { ss_kernel_time_sleep(ticks) })
}
pub fn yield_now() -> Result {
    checked(unsafe { ss_kernel_thread_yield() })
}
pub fn thread_id() -> u16 {
    unsafe { ss_kernel_thread_id() }
}
pub fn notify(target: u16, bits: u32) -> Result {
    checked(unsafe { ss_comm_notify_send(target, bits) })
}
pub fn wait(timeout: u32) -> Result {
    checked(unsafe { ss_comm_notify_wait(timeout) })
}
pub fn take() -> Option<core::num::NonZeroU32> {
    core::num::NonZeroU32::new(unsafe { ss_comm_notify_take_try() })
}

pub mod comm {
    use super::{checked, Result};
    extern "C" {
        fn ss_comm_semaphore_take(id: u16, timeout: u32) -> i32;
        fn ss_comm_semaphore_give(id: u16) -> i32;
        fn ss_comm_mutex_lock(id: u16, timeout: u32) -> i32;
        fn ss_comm_mutex_unlock(id: u16) -> i32;
        fn ss_comm_mutex_repair(id: u16) -> i32;
        fn ss_comm_queue_send(id: u16, value: u32, timeout: u32) -> i32;
        fn ss_comm_queue_receive(id: u16, value: *mut u32, timeout: u32) -> i32;
        fn ss_comm_event_post(id: u16, bits: u32) -> i32;
        fn ss_comm_event_wait(id: u16, mask: u32, options: u32, timeout: u32) -> i32;
        fn ss_comm_event_clear(id: u16, bits: u32) -> i32;
    }
    pub fn take(id: u16, timeout: u32) -> Result {
        checked(unsafe { ss_comm_semaphore_take(id, timeout) })
    }
    pub fn give(id: u16) -> Result {
        checked(unsafe { ss_comm_semaphore_give(id) })
    }
    pub fn lock(id: u16, timeout: u32) -> Result {
        checked(unsafe { ss_comm_mutex_lock(id, timeout) })
    }
    pub fn unlock(id: u16) -> Result {
        checked(unsafe { ss_comm_mutex_unlock(id) })
    }
    pub fn repair(id: u16) -> Result {
        checked(unsafe { ss_comm_mutex_repair(id) })
    }
    pub fn send(id: u16, value: u32, timeout: u32) -> Result {
        checked(unsafe { ss_comm_queue_send(id, value, timeout) })
    }
    pub fn receive(id: u16, timeout: u32) -> Result<u32> {
        let mut value = 0;
        checked(unsafe { ss_comm_queue_receive(id, &mut value, timeout) })?;
        Ok(value)
    }
    pub fn post(id: u16, bits: u32) -> Result {
        checked(unsafe { ss_comm_event_post(id, bits) })
    }
    pub fn clear(id: u16, bits: u32) -> Result {
        checked(unsafe { ss_comm_event_clear(id, bits) })
    }
    pub fn wait(id: u16, mask: u32, all: bool, consume: bool, timeout: u32) -> Result {
        checked(unsafe {
            ss_comm_event_wait(
                id,
                mask,
                u32::from(all) | (u32::from(consume) << 1),
                timeout,
            )
        })
    }
}
