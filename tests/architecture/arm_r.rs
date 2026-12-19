//! Integer System-mode workers with a separate IRQ stack. No MPU/FPU claims.
use super::{Console, HZ};
use core::{arch::asm, fmt::Write, mem::size_of};

#[derive(Clone, Copy)]
#[repr(C, align(8))]
pub(super) struct Frame {
    regs: [usize; 13],
    pc: usize,
    sp: usize,
    lr: usize,
    psr: usize,
    reserved: usize,
}
const _: () = assert!(size_of::<Frame>() == 72 && core::mem::offset_of!(Frame, psr) == 64);
extern "C" {
    pub(super) fn ss_arch_restore(frame: *const Frame) -> !;
    fn ss_arch_worker();
}
impl Frame {
    pub(super) const ZERO: Self = Self {
        regs: [0; 13],
        pc: 0,
        sp: 0,
        lr: 0,
        psr: 0,
        reserved: 0,
    };
    pub(super) fn prepare(mark: usize, sp: usize, counter: *mut u32) -> Self {
        let mut f = Self::ZERO;
        f.pc = ss_arch_worker as *const () as usize;
        f.sp = sp;
        f.lr = mark.rotate_right(5);
        f.psr = 0x5f; // System mode, FIQ disabled, IRQ enabled
        f.regs[4] = mark;
        f.regs[5] = counter as usize;
        f.regs[8] = !mark;
        f.regs[11] = mark.rotate_left(3);
        f
    }
    pub(super) fn disturb(&mut self) {
        self.regs[8] ^= 1
    }
    pub(super) fn check(&self, mark: usize, sp: usize, counter: *mut u32) {
        assert_eq!(self.regs[4], mark);
        assert_eq!(self.regs[5], counter as usize);
        assert_eq!(self.regs[8], !mark, "context marker");
        assert_eq!(self.regs[11], mark.rotate_left(3));
        assert_eq!(self.sp, sp);
        assert_eq!(self.lr, mark.rotate_right(5));
        assert_eq!(self.psr & 0xff, 0x5f);
        let entry = ss_arch_worker as *const () as usize;
        assert!((entry..entry + 16).contains(&self.pc));
    }
}

pub(super) fn write(s: &[u8]) {
    for bytes in s.chunks(120) {
        let mut temp = [0u8; 121];
        temp[..bytes.len()].copy_from_slice(bytes);
        unsafe {
            asm!("svc #0x123456",inout("r0") 4usize=>_,in("r1") temp.as_ptr(),options(nostack))
        }
    }
}
pub(super) fn exit(ok: bool) -> ! {
    let reason = if ok { 0x20026usize } else { 0x20023usize };
    unsafe { asm!("svc #0x123456",in("r0") 0x18usize,in("r1") reason,options(noreturn)) }
}

fn read(address: usize) -> u32 {
    unsafe { (address as *const u32).read_volatile() }
}
fn set(address: usize, value: u32) {
    unsafe { (address as *mut u32).write_volatile(value) }
}
fn sync() {
    unsafe { asm!("dsb sy", "isb sy", options(nostack)) }
}
fn cpu() -> u32 {
    let id: u32;
    unsafe { asm!("mrc p15, 0, {0}, c0, c0, 0", out(reg) id,options(nostack)) }
    (id >> 4) & 0xfff
}

#[cfg(r5)]
pub(super) struct Timer;
#[cfg(r5)]
impl Timer {
    const CPU: usize = 0x1004_0000;
    const DIST: usize = Self::CPU + 0x1000;
    const SP804: usize = 0x1001_1000;
    const N: u32 = 1_000_000 / HZ;
    pub(super) const fn new() -> Self {
        Self
    }
    pub(super) fn arm(&mut self) {
        let _ = writeln!(Console, "SSRTOS id={:03x} irq=36 counts={}", cpu(), Self::N);
        assert_eq!(cpu(), 0xc15);
        set(Self::SP804 + 8, 0);
        set(Self::SP804 + 12, 1);
        set(Self::DIST + 0x424, 0x40); // priority for SPI 4 (INTID 36)
        set(Self::DIST + 0x824, 1);
        set(Self::DIST + 0x104, 1 << 4);
        set(Self::DIST, 1);
        set(Self::CPU + 4, 0xf0);
        set(Self::CPU, 1);
        sync();
        set(Self::SP804, Self::N);
        set(Self::SP804 + 8, 0xe2);
        sync();
    }
    pub(super) fn ack(&mut self) -> bool {
        let irq = read(Self::CPU + 12);
        assert_eq!(irq & 1023, 36);
        assert_eq!(read(Self::SP804 + 20) & 1, 1);
        set(Self::SP804 + 12, 1);
        sync();
        set(Self::CPU + 16, irq);
        sync();
        true
    }
}

#[cfg(r52)]
pub(super) struct Timer {
    step: u64,
    due: u64,
}
#[cfg(r52)]
impl Timer {
    const DIST: usize = 0xf000_0000;
    const REDIST: usize = Self::DIST + 0x0010_0000;
    const PPI: usize = Self::REDIST + 0x10000;
    pub(super) const fn new() -> Self {
        Self { step: 0, due: 0 }
    }
    fn counter() -> u64 {
        let lo: u32;
        let hi: u32;
        unsafe { asm!("isb","mrrc p15, 0, {0}, {1}, c14",out(reg) lo,out(reg) hi,options(nostack)) }
        u64::from(lo) | (u64::from(hi) << 32)
    }
    fn program(&self) {
        unsafe {
            asm!("mcrr p15, 2, {0}, {1}, c14","isb",in(reg) self.due as u32,in(reg)(self.due>>32) as u32,options(nostack))
        }
    }
    pub(super) fn arm(&mut self) {
        let freq: u32;
        unsafe { asm!("mrc p15, 0, {0}, c14, c0, 0",out(reg)freq,options(nostack)) }
        assert!(freq > HZ && freq % HZ == 0);
        self.step = u64::from(freq / HZ);
        let _ = writeln!(
            Console,
            "SSRTOS id={:03x} irq=30 counts={}",
            cpu(),
            self.step
        );
        assert_eq!(cpu(), 0xd13);
        set(Self::REDIST + 0x14, 0);
        let mut attempts = 0;
        while read(Self::REDIST + 0x14) & 4 != 0 {
            attempts += 1;
            assert!(attempts < 10000)
        }
        set(Self::PPI + 0x80, 1 << 30);
        set(Self::PPI + 0x41c, 0x0040_0000);
        set(Self::PPI + 0x100, 1 << 30);
        set(Self::DIST, 0x12);
        sync();
        unsafe {
            asm!("mcr p15, 0, {one}, c12, c12, 5","isb", // ICC_SRE
                 "mcr p15, 0, {pmr}, c4, c6, 0", // ICC_PMR
                 "mcr p15, 0, {one}, c12, c12, 7","isb", // ICC_IGRPEN1
                 one=in(reg)1u32,pmr=in(reg)0xf0u32,options(nostack));
        }
        self.due = Self::counter() + self.step;
        self.program();
        unsafe { asm!("mcr p15, 0, {0}, c14, c2, 1","isb",in(reg)1u32,options(nostack)) }
    }
    pub(super) fn ack(&mut self) -> bool {
        let irq: u32;
        unsafe { asm!("mrc p15, 0, {0}, c12, c12, 0",out(reg)irq,options(nostack)) }
        assert_eq!(irq, 30);
        let now = Self::counter();
        let actual = now >= self.due;
        if actual {
            assert!(now - self.due < self.step);
            self.due += self.step;
            self.program();
        }
        sync();
        unsafe { asm!("mcr p15, 0, {0}, c12, c12, 1","isb",in(reg)irq,options(nostack)) }
        actual
    }
}

#[no_mangle]
unsafe extern "C" fn ss_arch_step(frame: *const Frame) -> *const Frame {
    super::interrupt(frame)
}
