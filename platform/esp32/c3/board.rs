//! Reference ESP32-C3 cold start from ROM-loaded RAM or Espressif QEMU.
//! CPU interrupts are vectored, MTIME/CLINT is not available on this part.
use core::arch::{asm, global_asm};
global_asm!(include_str!("boot.S"));

const SYSTEM: usize = 0x600c_0000;
const MATRIX: usize = 0x600c_2000;
const TIMG0: usize = 0x6001_f000;
#[cfg(ss_simulation)]
const UART0: usize = 0x6000_0000;
const IRQ: u32 = 1;
pub const TIMER_IRQ: u32 = 0x8000_0000 | IRQ;
const TIMER: u32 = (1 << 31) | (1 << 30) | (1 << 29) | (40 << 13) | (1 << 10) | (1 << 9);
const STEP: u32 = 1_000_000 / super::HZ;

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
pub struct Clock;
impl Clock {
    pub fn start(_: usize) -> Self {
        // The bootstrap owns TIMG0 T0 only. Leave watchdog policy, RTC,
        // security settings, flash pins and the external clock tree alone.
        store(SYSTEM + 0x10, load(SYSTEM + 0x10) | (1 << 13));
        store(SYSTEM + 0x18, load(SYSTEM + 0x18) & !(1 << 13));
        store(MATRIX + 0x104, 0);
        store(TIMG0, TIMER & !((1 << 31) | (1 << 10)));
        store(TIMG0 + 0x18, 0);
        store(TIMG0 + 0x1c, 0);
        store(TIMG0 + 0x20, 1);
        store(TIMG0 + 0x10, STEP);
        store(TIMG0 + 0x14, 0);
        store(TIMG0 + 0x7c, 1);
        store(TIMG0 + 0x70, 1);
        store(MATRIX + 0x80, IRQ);
        store(MATRIX + 0x108, load(MATRIX + 0x108) & !(1 << IRQ));
        store(MATRIX + 0x118, 1);
        store(MATRIX + 0x194, 1);
        store(MATRIX + 0x104, 1 << IRQ);
        store(TIMG0, TIMER);
        fence();
        Self
    }
    pub fn advance(&mut self, _: usize) -> bool {
        if load(TIMG0 + 0x78) & 1 == 0 {
            return false;
        }
        store(TIMG0 + 0x7c, 1);
        store(TIMG0, TIMER);
        fence();
        true
    }
}
#[cfg(ss_simulation)]
fn print(bytes: &[u8]) {
    for &byte in bytes {
        for _ in 0..200_000 {
            if ((load(UART0 + 0x1c) >> 16) & 0x3ff) < 126 {
                break;
            }
        }
        store(UART0, byte as u32);
    }
    fence();
}
pub fn finish(code: u32) -> ! {
    unsafe { asm!("csrci mstatus,8", options(nostack)) }
    #[cfg(not(ss_simulation))]
    let _ = code;
    #[cfg(ss_simulation)]
    if code == 0 {
        print(concat!("PASS SSRTOS ", env!("SS_FIXTURE"), " ESP32-C3\n").as_bytes());
    } else {
        print(b"FAIL SSRTOS ESP32-C3 ");
        for i in (0..8).rev() {
            print(&[b"0123456789abcdef"[((code >> (i * 4)) & 15) as usize]]);
        }
        print(b"\n");
    }
    loop {
        unsafe { asm!("wfi", options(nostack)) }
    }
}
