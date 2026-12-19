//! RV32 integer context port. Trusted machine-mode Standard configuration.
//! Neither PMP isolation nor coprocessor context is claimed.
#![no_std]
#![no_main]

use core::{
    arch::{asm, global_asm},
    cell::UnsafeCell,
    mem::size_of,
};
use ss_amp::local::{Binding, Local, Partition};
use ss_core::{Ss, SsResult};
use ss_kernel::{
    time::{Job, Limit, Schedule, Window},
    Wake, NOTIFY_KEY,
};
#[cfg(ss_esp32c3)]
#[path = "../../platform/esp32/c3/board.rs"]
mod board;
#[cfg(ss_rvvirt)]
#[path = "../../platform/virt/board.rs"]
mod board;
#[cfg(ss_rvvirt)]
mod port;
global_asm!(include_str!("trap.S"));
global_asm!(include_str!("syscalls.S"));

type Entry = unsafe extern "C" fn();
#[repr(C, align(16))]
#[derive(Clone, Copy)]
pub struct Frame {
    r: [u32; 32],
    pc: u32,
    status: u32,
    reserved: [u32; 2],
}
const _: () = assert!(size_of::<Frame>() == 144 && core::mem::offset_of!(Frame, pc) == 128);
impl Frame {
    const ZERO: Self = Self {
        r: [0; 32],
        pc: 0,
        status: 0,
        reserved: [0; 2],
    };
    fn new(cpu: usize, entry: Entry, top: u32) -> Self {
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
#[repr(C)]
struct Task {
    entry: Entry,
    offset: u32,
    bytes: u32,
    app: u8,
    cpu: u8,
    priority: u8,
    notify: u8,
}
#[repr(transparent)]
struct Cell<T>(UnsafeCell<T>);
impl<T> Cell<T> {
    const fn new(value: T) -> Self {
        Self(UnsafeCell::new(value))
    }
}
// All access is private to this module. The boot CPU alone initializes
// shared state. Each cell is then permanently owned by one non-nesting
// hart, or split once into endpoints that use atomic shared payloads.
unsafe impl<T: Send> Sync for Cell<T> {}
include!(env!("SS_BINDINGS"));

const IDLE: usize = COUNT;
const IDLE_SIZE: u32 = 512;
const GUARD: u32 = 0x53534744;
#[repr(C, align(16))]
struct Stacks([u8; STACK_BYTES + CORES * IDLE_SIZE as usize]);
#[used]
#[link_section = ".ss.stacks"]
static STACKS: Cell<Stacks> = Cell::new(Stacks([0; STACK_BYTES + CORES * IDLE_SIZE as usize]));
fn stack_bounds(id: usize, cpu: usize) -> (u32, u32) {
    let origin = STACKS.0.get() as u32;
    let (start, n) = if id == IDLE {
        (STACK_BYTES as u32 + cpu as u32 * IDLE_SIZE, IDLE_SIZE)
    } else {
        (TASKS[id].offset, TASKS[id].bytes)
    };
    (origin + start, origin + start + n)
}
#[cfg(ss_rvvirt)]
fn check_words(id: usize, frame: &Frame, ptr: u32, n: u32) -> Ss {
    let (_, top) = stack_bounds(id, 0);
    if ptr & 3 != 0 || ptr < frame.r[2] || ptr > top || top - ptr < n * 4 {
        return Err(SsResult::Denied);
    }
    Ok(())
}
#[cfg(ss_rvvirt)]
fn copy_words(ptr: u32, data: &[u32]) {
    unsafe { core::ptr::copy_nonoverlapping(data.as_ptr(), ptr as *mut u32, data.len()) }
}
extern "C" fn idle() {
    loop {
        unsafe { asm!("wfi", options(nostack)) }
    }
}

struct Processor {
    local: Local<COUNT, APPS, WINDOWS, NOTES, 0>,
    clock: board::Clock,
    elapsed: u64,
    ipis: u32,
    blocked: [bool; COUNT],
}
impl Processor {
    fn current(&self) -> usize {
        self.local.scheduler().current().map_or(IDLE, usize::from)
    }
    fn timer(&mut self, cpu: usize) {
        if self.clock.advance(cpu) {
            self.elapsed = self.elapsed.wrapping_add(1);
            if self.local.tick().is_err() {
                board::finish(0x401)
            }
        }
    }
    fn call(&mut self, id: usize, f: &Frame) -> Ss<u32> {
        if id == IDLE {
            return Err(SsResult::Context);
        }
        let op = f.r[17];
        let a = f.r[10];
        let b = f.r[11];
        match op {
            1 => return Ok(self.local.scheduler().now()),
            2 => self.local.sleep(a)?,
            3 => {
                self.local.yield_current();
            }
            4 => {
                let target = TASKS.get(a as usize).ok_or(SsResult::Invalid)?;
                if target.app != TASKS[id].app {
                    return Err(SsResult::Denied);
                }
                if target.notify == 0 {
                    return Err(SsResult::Unsupported);
                }
                self.local.notify(a as u8, b)?;
            }
            5 => {
                if TASKS[id].notify == 0 {
                    return Err(SsResult::Unsupported);
                }
                if !self.local.pending(id as u8)? {
                    self.local.block(NOTIFY_KEY, a)?;
                    self.blocked[id] = true;
                }
            }
            6 => return Ok(self.local.take(id as u8).unwrap_or(0)),
            7 => self.local.exit()?,
            8 => return Ok(id as u32),
            #[cfg(ss_rvvirt)]
            40..=42 => return self.port(op, id, f),
            120 => return Ok(self.local.cpu() as u32),
            121 => return Ok(self.ipis),
            #[cfg(ss_simulation)]
            250 => board::finish(a),
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
}
static CPU: [Cell<Option<Processor>>; CORES] = [const { Cell::new(None) }; CORES];
static CONTEXT: [Cell<[Frame; COUNT + 1]>; CORES] =
    [const { Cell::new([Frame::ZERO; COUNT + 1]) }; CORES];

#[no_mangle]
extern "C" fn ss_arch_boot(cpu: usize) -> *const Frame {
    if cpu >= CORES {
        board::finish(0x100)
    }
    if cpu == 0 {
        #[cfg(ss_rvvirt)]
        for r in ROUTES.iter() {
            unsafe { r.channel.split() }
        }
        board::release();
    }
    let frames = unsafe { &mut *CONTEXT[cpu].0.get() };
    for (id, f) in frames.iter_mut().enumerate() {
        if id != IDLE && TASKS[id].cpu as usize != cpu {
            continue;
        }
        let (start, top) = stack_bounds(id, cpu);
        unsafe { (start as *mut u32).write_volatile(GUARD) }
        *f = Frame::new(cpu, if id == IDLE { idle } else { TASKS[id].entry }, top);
    }
    let supply = Schedule::new(&JOBS, &LIMITS, &SLOTS[cpu], FRAME);
    let local = MAP
        .with_storage(cpu as u8, 0, QUANTUM, supply, ENABLED)
        .unwrap();
    let clock = board::Clock::start(cpu);
    let p = Processor {
        local,
        clock,
        elapsed: 0,
        ipis: 0,
        blocked: [false; COUNT],
    };
    let selected = p.current();
    unsafe { *CPU[cpu].0.get() = Some(p) }
    &frames[selected]
}

#[no_mangle]
unsafe extern "C" fn ss_arch_trap(cpu: usize, incoming: *const Frame, cause: u32) -> *const Frame {
    let p = (*CPU[cpu].0.get()).as_mut().unwrap();
    let frames = &mut *CONTEXT[cpu].0.get();
    let id = p.current();
    let mut f = incoming.read();
    let (base, top) = stack_bounds(id, cpu);
    if f.r[2] & 15 != 0
        || f.r[2] <= base
        || f.r[2] > top
        || (base as *const u32).read_volatile() != GUARD
    {
        board::finish(0x200 + id as u32)
    }
    match cause {
        11 => {
            f.pc = f.pc.wrapping_add(4); // ecall has no compressed form
            f.r[10] = p.call(id, &f).unwrap_or_else(|e| e as u32);
            // Drain a level already asserted while MIE was masked. The
            // Espressif QEMU matrix can leave it pending across mret.
            // advance() consumes a latched alarm at most once.
            #[cfg(ss_esp32c3)]
            p.timer(cpu);
        }
        #[cfg(ss_rvvirt)]
        0x80000003 => p.interrupt(board::acknowledge(cpu)),
        board::TIMER_IRQ => p.timer(cpu),
        _ => board::finish(0x300 + (cause & 255)),
    }
    frames[id] = f;
    let next = p.current();
    if next != IDLE && p.blocked[next] {
        p.blocked[next] = false;
        frames[next].r[10] = match p.local.scheduler().thread(next as u8).unwrap().wake() {
            Wake::TimedOut => SsResult::Timeout as u32,
            Wake::Signalled => 0,
            _ => SsResult::Cancelled as u32,
        };
    }
    &frames[next]
}
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    board::finish(0xff01)
}
