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
