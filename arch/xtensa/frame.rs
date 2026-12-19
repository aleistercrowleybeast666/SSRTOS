//! Xtensa LX7, little-endian windowed ABI. All physical windows are
//! captured in their cyclic order relative to the interrupted WINDOWBASE.
use super::Entry;
use core::mem::{offset_of, size_of};
pub(super) const SP: usize = 1;
pub(super) const ARG: usize = 2;
pub(super) const OP: usize = 7;
pub(super) const SYSCALL: u32 = 1;
pub(super) const STEP: u32 = 3;

#[repr(C, align(16))]
#[derive(Clone, Copy)]
pub(super) struct Frame {
    pub(super) r: [u32; 64],
    pub(super) pc: u32,
    ps: u32,
    window_base: u32,
    window_start: u32,
    // SAR, LBEG, LEND, LCOUNT, THREADPTR, SCOMPARE1, BR,
    // ACCLO, ACCHI, M0..M3, FCR and FSR.
    special: [u32; 15],
    fp: [u32; 16],
    reserved: u32,
}

const _: () = assert!(
    size_of::<Frame>() == 400
        && offset_of!(Frame, pc) == 256
        && offset_of!(Frame, special) == 272
        && offset_of!(Frame, fp) == 332
);

impl Frame {
    pub(super) const ZERO: Self = Self {
        r: [0; 64],
        pc: 0,
        ps: 0,
        window_base: 0,
        window_start: 0,
        special: [0; 15],
        fp: [0; 16],
        reserved: 0,
    };

    pub(super) fn new(_: usize, entry: Entry, top: u32) -> Self {
        extern "C" {
            fn ss_arch_start_thread();
        }
        let mut f = Self::ZERO;
        // Allocate a bottom caller with an initialized extra save area.
        // It has no caller of its own to provide the spill pointer.
        f.r[SP] = top - 48;
        unsafe { ((top - 60) as *mut u32).write(top) }
        f.r[ARG] = entry as u32;
        f.pc = ss_arch_start_thread as *const () as u32;
        f.ps = 0x40030; // WOE, UM and EXCM until RFE
        f.window_start = 1;
        f
    }
}

pub(super) extern "C" fn idle() {
    extern "C" {
        fn ss_arch_wait();
    }
    loop {
        unsafe { ss_arch_wait() }
    }
}
