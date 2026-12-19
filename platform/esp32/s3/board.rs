//! ESP32-S3 trusted Standard cold start. Each core owns a separate TIMG
//! and raises the other core's CPU interrupt after publishing a block.
use ss_amp::channel::{Doorbell, Signals};
use ss_core::Ss;
#[path = "../timer.rs"]
mod timg;
pub use timg::Clock;
#[cfg(ss_simulation)]
#[path = "../diagnostic.rs"]
mod diagnostic;

const SYSTEM: usize = 0x600c0000;
const MATRIX: usize = 0x600c2000;
const FROM_CPU: usize = SYSTEM + 0x30;
pub const TIMER_IRQ: u32 = 4; // Xtensa level 1 exception
static SIGNALS: [Signals; 2] = [const { Signals::new() }; 2];
extern "C" {
    fn ss_arch_sync();
    fn ss_arch_mask();
    fn ss_arch_enable();
    fn ss_arch_halt() -> !;
    fn _start();
    static mut __boot_word: u32;
}
#[inline(always)]
fn load(p: usize) -> u32 {
    unsafe { (p as *const u32).read_volatile() }
}
#[inline(always)]
fn store(p: usize, v: u32) {
    unsafe { (p as *mut u32).write_volatile(v) }
}
fn fence() {
    unsafe { ss_arch_sync() }
}

pub fn release() {
    // CPU0 is the sole owner of the matrix during initialization. Route
    // only the two local inputs per core. Avoid a race on clock registers.
    let mask = (1 << 13) | (1 << 15);
    store(SYSTEM + 0x18, load(SYSTEM + 0x18) | mask);
    store(SYSTEM + 0x20, load(SYSTEM + 0x20) & !mask);
    for cpu in 0..2 {
        store(FROM_CPU + cpu * 4, 0);
        let m = MATRIX + cpu * 0x800;
        store(m + 0xc8 + cpu * 12, 1);
        store(m + 0x13c + cpu * 4, 2);
    }
    fence();
    // Direct ELF launch uses the initialized release word. ROM launch
    // also publishes the application CPU entry via CORE_1_CONTROL_1.
    unsafe { core::ptr::addr_of_mut!(__boot_word).write_volatile(0x5353_5232) }
    fence();
    store(SYSTEM + 4, _start as *const () as u32);
    fence();
    store(SYSTEM, 2);
    fence();
}
fn timer(cpu: usize) -> usize {
    0x6001_f000 + cpu * 0x1000
}
fn initialize(cpu: usize) -> usize {
    unsafe { ss_arch_enable() }
    timer(cpu)
}
struct Kick(usize);
impl Doorbell for Kick {
    fn raise(&self) {
        fence();
        store(FROM_CPU + 4 * self.0, 1);
        fence();
    }
}
pub fn notify(cpu: usize, mask: u32) -> Ss {
    SIGNALS[cpu].post(mask, &Kick(cpu))
}
pub fn acknowledge(cpu: usize) -> Option<u32> {
    let reg = FROM_CPU + 4 * cpu;
    if load(reg) & 1 == 0 {
        return None;
    }
    // Deassert the level before atomically draining. A concurrent post
    // either joins this batch or leaves another level asserted.
    store(reg, 0);
    fence();
    Some(SIGNALS[cpu].take())
}
pub fn finish(code: u32) -> ! {
    unsafe { ss_arch_mask() }
    #[cfg(ss_simulation)]
    diagnostic::terminal(code, b"ESP32-S3");
    #[cfg(not(ss_simulation))]
    let _ = code;
    unsafe { ss_arch_halt() }
}
