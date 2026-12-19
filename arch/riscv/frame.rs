//! RV32 machine-mode frame. Only the integer ABI is supported.
use super::Entry;
use core::{
    arch::{asm, global_asm},
    mem::size_of,
};
global_asm!(include_str!("trap.S"));
global_asm!(include_str!("syscalls.S"));
pub(super) const SP: usize = 2;
pub(super) const ARG: usize = 10;
pub(super) const OP: usize = 17;
pub(super) const SYSCALL: u32 = 11;
pub(super) const STEP: u32 = 4;
#[repr(C, align(16))]
#[derive(Clone, Copy)]
pub(super) struct Frame {
    pub(super) r: [u32; 32],
    pub(super) pc: u32,
    status: u32,
    reserved: [u32; 2],
}
const _: () = assert!(size_of::<Frame>() == 144 && core::mem::offset_of!(Frame, pc) == 128);
impl Frame {
    pub(super) const ZERO: Self = Self {
        r: [0; 32],
        pc: 0,
        status: 0,
        reserved: [0; 2],
    };
    pub(super) fn new(cpu: usize, entry: Entry, top: u32) -> Self {
        extern "C" {
            fn ss_kernel_thread_exit();
        }
        let mut f = Self::ZERO;
        f.r[1] = ss_kernel_thread_exit as *const () as u32;
        f.r[2] = top;
        unsafe { asm!("mv {out},gp",out=out(reg) f.r[3],options(nomem,nostack)) }
        f.r[4] = cpu as u32;
        f.pc = entry as u32;
        f.status = 0x1880; // return to M-mode with MPIE set
        f
    }
}
pub(super) extern "C" fn idle() {
    loop {
        unsafe { asm!("wfi", options(nostack)) }
    }
}
