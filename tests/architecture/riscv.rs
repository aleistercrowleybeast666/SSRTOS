//! Exercise the same machine trap assembly as the dual-core RV32 port.
use super::{Console, HZ};
use core::{
    arch::{asm, global_asm},
    fmt::Write,
    mem::size_of,
};
global_asm!(include_str!("rvboot.S"));
#[cfg(target_pointer_width = "64")]
global_asm!(".set SS_RV64, 1", include_str!("../../arch/riscv/trap.S"));
#[cfg(target_pointer_width = "32")]
global_asm!(include_str!("../../arch/riscv/trap.S"));

#[derive(Clone, Copy)]
#[repr(C, align(16))]
pub(super) struct Frame {
    regs: [usize; 32],
    pc: usize,
    status: usize,
    reserved: [usize; 2],
}
const _: () = assert!(
    size_of::<Frame>() == 36 * size_of::<usize>()
        && core::mem::offset_of!(Frame, pc) == 32 * size_of::<usize>()
);
extern "C" {
    pub(super) fn ss_arch_restore(frame: *const Frame) -> !;
    fn ss_arch_worker();
}
impl Frame {
    pub(super) const ZERO: Self = Self {
        regs: [0; 32],
        pc: 0,
        status: 0,
        reserved: [0; 2],
    };
    pub(super) fn prepare(mark: usize, sp: usize, counter: *mut u32) -> Self {
        let mut f = Self::ZERO;
        f.pc = ss_arch_worker as *const () as usize;
        f.status = 0x1880;
        f.regs[1] = mark.rotate_right(5);
        f.regs[2] = sp;
        unsafe { asm!("mv {0}, gp",out(reg) f.regs[3],options(nostack)) }
        f.regs[8] = mark;
        f.regs[9] = counter as usize;
        f.regs[22] = !mark;
        f.regs[27] = mark.rotate_right(13);
        f
    }
    pub(super) fn disturb(&mut self) {
        self.regs[22] ^= 1
    }
    pub(super) fn check(&self, mark: usize, sp: usize, counter: *mut u32) {
        assert_eq!(self.regs[1], mark.rotate_right(5));
        assert_eq!(self.regs[2], sp);
        assert_eq!(self.regs[8], mark);
        assert_eq!(self.regs[9], counter as usize);
        assert_eq!(self.regs[22], !mark, "context marker");
        assert_eq!(self.regs[27], mark.rotate_right(13));
        assert_eq!(self.status & 0x1888, 0x1880);
        let entry = ss_arch_worker as *const () as usize;
        assert!((entry..entry + 16).contains(&self.pc));
    }
}

pub(super) fn write(s: &[u8]) {
    const UART: usize = 0x1000_0000;
    for b in s {
        unsafe {
            while ((UART + 5) as *const u8).read_volatile() & 0x20 == 0 {
                core::hint::spin_loop()
            }
            (UART as *mut u8).write_volatile(*b);
        }
    }
}
pub(super) fn exit(ok: bool) -> ! {
    let value: u32 = if ok { 0x5555 } else { 0x13333 };
    unsafe {
        asm!("fence iorw,iorw", options(nostack));
        (0x10_0000 as *mut u32).write_volatile(value)
    }
    loop {
        core::hint::spin_loop()
    }
}
const MTIME: usize = 0x0200_bff8;
const CMP: usize = 0x0200_4000;
const STEP: u64 = (10_000_000 / HZ) as u64;
pub(super) struct Timer {
    due: u64,
}
impl Timer {
    pub(super) const fn new() -> Self {
        Self { due: 0 }
    }
    #[cfg(target_pointer_width = "32")]
    fn counter() -> u64 {
        let read = |p: usize| unsafe { (p as *const u32).read_volatile() };
        loop {
            let high = read(MTIME + 4);
            let low = read(MTIME);
            if high == read(MTIME + 4) {
                return u64::from(low) | (u64::from(high) << 32);
            }
        }
    }
    #[cfg(target_pointer_width = "64")]
    fn counter() -> u64 {
        unsafe { (MTIME as *const u64).read_volatile() }
    }
    fn program(&self) {
        unsafe {
            #[cfg(target_pointer_width = "32")]
            {
                let p = CMP as *mut u32;
                p.write_volatile(u32::MAX);
                p.add(1).write_volatile((self.due >> 32) as u32);
                p.write_volatile(self.due as u32);
            }
            #[cfg(target_pointer_width = "64")]
            (CMP as *mut u64).write_volatile(self.due);
            asm!("fence iorw,iorw", options(nostack));
        }
    }
    pub(super) fn arm(&mut self) {
        let isa: usize;
        unsafe { asm!("csrr {0}, misa",out(reg)isa,options(nostack)) }
        let _ = writeln!(
            Console,
            "SSRTOS id=rv{} irq=7 counts={STEP} misa={isa:x}",
            usize::BITS
        );
        assert_eq!(isa & 0x1105, 0x1105);
        assert_eq!(isa & ((1 << 3) | (1 << 5) | (1 << 21)), 0);
        self.due = Self::counter() + STEP;
        self.program();
        unsafe { asm!("csrw mie, {0}",in(reg)128usize,options(nostack)) }
    }
    pub(super) fn ack(&mut self) -> bool {
        let now = Self::counter();
        if now < self.due {
            return false;
        }
        assert!(now - self.due < STEP);
        self.due += STEP;
        self.program();
        true
    }
}
#[no_mangle]
unsafe extern "C" fn ss_arch_trap(cpu: usize, frame: *const Frame, cause: usize) -> *const Frame {
    assert_eq!(cpu, 0);
    assert_eq!(cause, (1 << (usize::BITS - 1)) | 7);
    super::interrupt(frame)
}
