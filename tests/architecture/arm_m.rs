//! SVC first dispatch, SysTick and PendSV use the production assembly.
//! The probe only replaces the Rust policy callbacks and the workers.
use super::{Console, HZ, MACHINE};
#[path = "../../arch/arm/frame.rs"]
mod frame;
use core::{arch::asm, fmt::Write, ptr};

const CSR: usize = 0xe000_e010;
const ICSR: usize = 0xe000_ed04;
const CPUID: usize = 0xe000_ed00;
const SHPR3: usize = 0xe000_ed20;
const HARD_FLOAT: bool = cfg!(worker_fp);
const EXC: u32 = if HARD_FLOAT { 0xffff_ffed } else { 0xffff_fffd };
const SYSTEM_HZ: u32 = include!(env!("SS_TEST_CLOCK"));

extern "C" {
    fn ss_arch_worker();
    static ss_worker_spin: u8;
    static ss_worker_end: u8;
}
fn load(address: usize) -> u32 {
    unsafe { ptr::read_volatile(address as *const u32) }
}
fn set(address: usize, x: u32) {
    unsafe { ptr::write_volatile(address as *mut u32, x) }
}

pub(super) fn write(s: &[u8]) {
    for bytes in s.chunks(120) {
        let mut temp = [0u8; 121];
        temp[..bytes.len()].copy_from_slice(bytes);
        unsafe { asm!("bkpt #0xab",inout("r0") 4usize=>_,in("r1")temp.as_ptr(),options(nostack)) }
    }
}
pub(super) fn exit(ok: bool) -> ! {
    let reason = if ok { 0x20026usize } else { 0x20023usize };
    unsafe { asm!("bkpt #0xab",in("r0")0x18usize,in("r1")reason,options(noreturn)) }
}

#[derive(Clone, Copy)]
pub(super) struct Frame(usize);
impl Frame {
    pub(super) const ZERO: Self = Self(0);
    pub(super) fn prepare(mark: usize, top: usize, count: *mut u32) -> Self {
        // The first restore always uses a basic frame. FP workers enable
        // extension state themselves by executing their first VMOV.
        let mut regs = [0u32; 17];
        regs[..8].copy_from_slice(&saved(mark as u32, count));
        regs[8] = 0xffff_fffd;
        regs[14] = mark.rotate_right(5) as u32;
        regs[15] = ss_arch_worker as *const () as u32 & !1;
        regs[16] = 1 << 24;
        let base = top - regs.len() * 4;
        for (i, r) in regs.into_iter().enumerate() {
            set(base + i * 4, r);
        }
        Self(base)
    }
    pub(super) fn disturb(&mut self) {
        // Fault injection mutates only a register marker in our test image.
        let i = if cfg!(inject_fp) { 24 } else { 4 };
        set(self.0 + i * 4, load(self.0 + i * 4) ^ 1)
    }
    pub(super) fn check(&self, mark: usize, top: usize, count: *mut u32) {
        let hw = if HARD_FLOAT { 25 } else { 9 };
        let words = if HARD_FLOAT { 51 } else { 17 };
        let pad = (mark & 1) as u32;
        assert_eq!(self.0 + words * 4, top - 8 * pad as usize);
        let word = |i: usize| load(self.0 + i * 4);
        let expected = saved(mark as u32, count);
        for (i, x) in expected.into_iter().enumerate() {
            assert_eq!(word(i), x, "context marker R{}", i + 4);
        }
        assert_eq!(word(8), EXC);
        assert_eq!(word(hw + 5), mark.rotate_right(5) as u32);
        let pc = word(hw + 6);
        let low = ptr::addr_of!(ss_worker_spin) as u32;
        let high = ptr::addr_of!(ss_worker_end) as u32;
        assert!((low..high).contains(&pc), "pc={pc:#x}");
        assert_eq!(
            word(hw + 7) & 0x0100_03ff,
            (1 << 24) | (pad << 9),
            "stack padding"
        );
        if HARD_FLOAT {
            assert_eq!(word(9), expected[4], "context marker S16");
            assert_eq!(word(24), expected[7], "context marker S31");
            assert_eq!(word(hw + 8), expected[0], "context marker S0");
            assert_eq!(word(hw + 23), expected[2], "context marker S15");
        }
    }
}
fn saved(mark: u32, count: *mut u32) -> [u32; 8] {
    [
        mark,
        count as u32,
        mark.rotate_left(8),
        mark ^ 0x139d_0073,
        !mark,
        mark.rotate_left(2),
        mark.rotate_right(12),
        mark.rotate_left(3),
    ]
}

pub(super) struct Timer;
impl Timer {
    pub(super) const fn new() -> Self {
        Self
    }
    pub(super) fn arm(&mut self) {
        let ticks = SYSTEM_HZ / HZ;
        assert!(ticks > 0 && ticks <= 1 << 24 && ticks * HZ == SYSTEM_HZ);
        let cpu = (load(CPUID) >> 4) & 0xfff;
        let _ = writeln!(Console, "SSRTOS id={cpu:x} irq=15 counts={ticks}");
        set(SHPR3, 0x80ff_0000);
        set(CSR + 4, ticks - 1);
        set(CSR + 8, 0);
        set(CSR, 7);
    }
    pub(super) fn ack(&self) -> bool {
        // All callbacks run with interrupts masked by the entry assembly.
        assert_eq!(load(ICSR) & 0x1ff, 14);
        assert_eq!(load(CSR + 4) + 1, SYSTEM_HZ / HZ);
        true
    }
}

#[no_mangle]
extern "C" fn ss_arch_init() {
    set(CSR, 0);
    let ccr = 0xe000_ed14;
    set(ccr, load(ccr) | (1 << 9));
    assert_ne!(load(ccr) & (1 << 9), 0);
}
#[no_mangle]
extern "C" fn ss_arch_first() -> usize {
    assert_eq!(load(ICSR) & 0x1ff, 11);
    unsafe { (*(*ptr::addr_of_mut!(MACHINE)).start()).0 }
}
#[no_mangle]
extern "C" fn ss_arch_tick() {
    assert_eq!(load(ICSR) & 0x1ff, 15);
    assert_ne!(load(CSR) & (1 << 16), 0);
    set(ICSR, 1 << 28);
}
#[no_mangle]
extern "C" fn ss_arch_check_stack(psp: usize, exc: u32) -> u32 {
    let id = unsafe {
        (*ptr::addr_of!(MACHINE))
            .core
            .current()
            .map_or(super::IDLE, usize::from)
    };
    let size = if HARD_FLOAT { 104 } else { 32 };
    assert_eq!(exc, EXC);
    let high = super::top(id);
    let layout = frame::Layout::decode(exc).unwrap();
    assert!(layout.contains(high - 512, high, psp));
    assert_eq!(psp, high - size - 8 * (super::marker(id) & 1));
    let base = ptr::addr_of!(ss_worker_spin) as u32;
    let end = ptr::addr_of!(ss_worker_end) as u32;
    let code = ss_core::Region {
        base,
        size: end - base,
    };
    assert!(layout.valid_thread(high, psp, load(psp + 28), load(psp + 24), code));
    1
}
#[no_mangle]
extern "C" fn ss_arch_switch(psp: usize) -> usize {
    unsafe { (*(*ptr::addr_of_mut!(MACHINE)).interrupt(Frame(psp))).0 }
}
#[no_mangle]
extern "C" fn ss_arch_svc() -> ! {
    panic!("unexpected worker SVC")
}
#[no_mangle]
extern "C" fn ss_platform_irq() -> ! {
    panic!("unexpected external interrupt")
}
#[no_mangle]
extern "C" fn ss_arch_fault(_sp: usize, exc: u32, kind: u32) -> ! {
    panic!("M exception {kind}, EXC_RETURN={exc:#x}")
}
