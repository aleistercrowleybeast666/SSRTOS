//! QEMU virt only. Direct M-mode entry, CLINT timebase, software interrupt,
//! polled console and the SiFive test exit device. No SBI or monitor.
use core::arch::{asm, global_asm};
use ss_amp::channel::{Doorbell, Signals};
use ss_core::Ss;

global_asm!(include_str!("boot.S"));
pub const TIMER_IRQ: u32 = 0x80000007;
const CLINT: usize = 0x0200_0000;
const MTIME: usize = CLINT + 0xbff8;
const UART: usize = 0x1000_0000;
const EXIT: usize = 0x0010_0000;
const STEP: u64 = (10_000_000 / super::HZ) as u64;
static SIGNALS: [Signals; 2] = [const { Signals::new() }; 2];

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

pub fn release() {
    extern "C" {
        static mut __boot_word: u32;
    }
    fence();
    unsafe { core::ptr::addr_of_mut!(__boot_word).write_volatile(0x53534254) }
}
fn time() -> u64 {
    loop {
        let hi = load(MTIME + 4);
        let lo = load(MTIME);
        if hi == load(MTIME + 4) {
            return (u64::from(hi) << 32) | u64::from(lo);
        }
    }
}
fn program(cpu: usize, due: u64) {
    let cmp = CLINT + 0x4000 + cpu * 8;
    // An RV32 split update must not create an earlier transient compare.
    store(cmp, u32::MAX);
    store(cmp + 4, (due >> 32) as u32);
    store(cmp, due as u32);
    fence();
}

pub struct Clock {
    due: u64,
}
impl Clock {
    pub fn start(cpu: usize) -> Self {
        let due = time() + STEP;
        program(cpu, due);
        unsafe { asm!("csrs mie, {mask}",mask=in(reg) 0x88u32, options(nostack)) }
        Self { due }
    }
    pub fn advance(&mut self, cpu: usize) -> bool {
        // A deasserted compare can still give a spurious timer interrupt.
        if time() < self.due {
            return false;
        }
        self.due = self.due.wrapping_add(STEP);
        program(cpu, self.due);
        true
    }
}
struct Kick(usize);
impl Doorbell for Kick {
    fn raise(&self) {
        fence();
        store(CLINT + 4 * self.0, 1);
        fence();
    }
}
pub fn notify(cpu: usize, mask: u32) -> Ss {
    SIGNALS[cpu].post(mask, &Kick(cpu))
}
pub fn acknowledge(cpu: usize) -> u32 {
    store(CLINT + 4 * cpu, 0);
    fence();
    SIGNALS[cpu].take()
}

pub fn print(bytes: &[u8]) {
    for &b in bytes {
        for _ in 0..100000 {
            if unsafe { ((UART + 5) as *const u8).read_volatile() } & 32 != 0 {
                break;
            }
        }
        unsafe { (UART as *mut u8).write_volatile(b) }
    }
}
pub fn finish(code: u32) -> ! {
    unsafe { asm!("csrci mstatus,8", options(nostack)) }
    if code == 0 {
        print(concat!("PASS SSRTOS ", env!("SS_FIXTURE"), " RV32 virt\n").as_bytes());
    } else {
        print(b"FAIL SSRTOS RV32 ");
        for i in (0..8).rev() {
            print(&[b"0123456789abcdef"[((code >> (i * 4)) & 15) as usize]]);
        }
        print(b"\n");
    }
    fence();
    store(
        EXIT,
        if code == 0 {
            0x5555
        } else {
            ((code & 0xffff) << 16) | 0x3333
        },
    );
    loop {
        unsafe { asm!("wfi", options(nostack)) }
    }
}
