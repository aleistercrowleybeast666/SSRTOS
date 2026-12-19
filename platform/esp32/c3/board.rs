//! ESP32-C3 ROM-loaded RAM or Espressif QEMU, machine mode.
use core::arch::{asm, global_asm};
global_asm!(include_str!("boot.S"));
#[path = "../timer.rs"]
mod timg;
pub use timg::Clock;
#[cfg(ss_simulation)]
#[path = "../diagnostic.rs"]
mod diagnostic;

const SYSTEM: usize = 0x600c_0000;
const MATRIX: usize = 0x600c_2000;
const IRQ: u32 = 1;
pub const TIMER_IRQ: u32 = 0x8000_0000 | IRQ;
#[inline(always)]
fn load(p: usize) -> u32 {
    unsafe { (p as *const u32).read_volatile() }
}
#[inline(always)]
fn store(p: usize, v: u32) {
    unsafe { (p as *mut u32).write_volatile(v) }
}
fn fence() {
    unsafe { asm!("fence iorw,iorw", options(nostack)) }
}
pub fn release() {}
fn timer(_: usize) -> usize {
    0x6001_f000
}
fn initialize(cpu: usize) -> usize {
    // The bootstrap owns TIMG0 T0. Leave the external clock tree,
    // watchdog policy, flash pins, RTC and security options alone.
    store(SYSTEM + 0x10, load(SYSTEM + 0x10) | (1 << 13));
    store(SYSTEM + 0x18, load(SYSTEM + 0x18) & !(1 << 13));
    store(MATRIX + 0x104, 0);
    store(MATRIX + 0x80, IRQ);
    store(MATRIX + 0x108, load(MATRIX + 0x108) & !(1 << IRQ));
    store(MATRIX + 0x118, 1);
    store(MATRIX + 0x194, 1);
    store(MATRIX + 0x104, 1 << IRQ);
    timer(cpu)
}
pub fn finish(code: u32) -> ! {
    unsafe { asm!("csrci mstatus,8", options(nostack)) }
    #[cfg(ss_simulation)]
    diagnostic::terminal(code, b"ESP32-C3");
    #[cfg(not(ss_simulation))]
    let _ = code;
    loop {
        unsafe { asm!("wfi", options(nostack)) }
    }
}
