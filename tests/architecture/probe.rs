//! Bare-metal architecture tests, not a BSP. The full scheduler and budget
//! accounting come directly from the workspace, linked without a host shim.
#![no_std]
#![no_main]

use core::{
    fmt::{self, Write},
    ptr,
};
use ss_kernel::{
    time::{Job, Limit, Schedule, Window},
    CoreState,
};

#[cfg(profile_m)]
#[path = "arm_m.rs"]
mod port;
#[cfg(all(target_arch = "arm", not(profile_m)))]
#[path = "arm_r.rs"]
mod port;
#[cfg(any(target_arch = "riscv32", target_arch = "riscv64"))]
#[path = "riscv.rs"]
mod port;
use port::{Frame, Timer};

const HZ: u32 = 500;
const FRAMES: u32 = 128;
const START: u32 = u32::MAX - 511;
const IDLE: usize = 3;
const TASK: [usize; 8] = [0, 0, 1, IDLE, 2, 2, 2, 2];
const WINDOWS: [Window; 2] = [
    Window {
        app: 0,
        start: 0,
        length: 4,
    },
    Window {
        app: 1,
        start: 4,
        length: 4,
    },
];
const APPS: [Limit; 2] = [
    Limit {
        budget: 3,
        replenish: 8,
    },
    Limit {
        budget: 4,
        replenish: 8,
    },
];
// Deliberately non-cooperative work. Every missed deadline is expected.
const JOBS: [Job; 3] = [
    Job {
        app: 0,
        limit: Limit {
            budget: 2,
            replenish: 8,
        },
        period: 8,
        deadline: 2,
    },
    Job {
        app: 0,
        limit: Limit::OFF,
        period: 8,
        deadline: 3,
    },
    Job {
        app: 1,
        limit: Limit::OFF,
        period: 8,
        deadline: 8,
    },
];

struct Console;
impl Write for Console {
    fn write_str(&mut self, s: &str) -> fmt::Result {
        port::write(s.as_bytes());
        Ok(())
    }
}
#[panic_handler]
fn panic(info: &core::panic::PanicInfo<'_>) -> ! {
    let _ = writeln!(Console, "SSRTOS FAIL {info}");
    port::exit(false)
}

#[repr(align(16))]
struct Stack([u8; 512]);
static mut STACKS: [Stack; 4] = [const { Stack([0; 512]) }; 4];
// Workers execute only assembly. Read their counters with interrupts disabled.
static mut COUNT: [u32; 4] = [0; 4];

fn marker(id: usize) -> usize {
    0x1533_7011usize ^ (0x2011_0335 * id)
}
fn counter(id: usize) -> *mut u32 {
    assert!(id < 4);
    unsafe { ptr::addr_of_mut!(COUNT).cast::<u32>().add(id) }
}
fn top(id: usize) -> usize {
    assert!(id < 4);
    unsafe { ptr::addr_of_mut!(STACKS[id].0).cast::<u8>().add(512) as usize }
}
struct Machine {
    core: CoreState<3>,
    time: Schedule<3, 2, 2>,
    threads: [Frame; 4],
    work: [u32; 4],
    charges: [u32; 4],
    trace: [u8; 8 * FRAMES as usize],
    ticks: u32,
    switches: u32,
    timer: Timer,
}
impl Machine {
    const fn new() -> Self {
        Self {
            core: CoreState::new(START, 0),
            time: Schedule::new(&JOBS, &APPS, &WINDOWS, 8),
            threads: [Frame::ZERO; 4],
            work: [0; 4],
            charges: [0; 4],
            trace: [0; 8 * FRAMES as usize],
            ticks: 0,
            switches: 0,
            timer: Timer::new(),
        }
    }
    fn start(&mut self) -> *const Frame {
        for (i, f) in self.threads.iter_mut().enumerate() {
            *f = Frame::prepare(marker(i), top(i), counter(i));
            if i != IDLE {
                self.time.activate(i).unwrap();
                self.core
                    .start(i as u8, JOBS[i].app, 2 + i as u8, 2 + i as u8)
                    .unwrap();
            }
        }
        assert_eq!(self.core.select_allowed(self.time.eligible()), Some(0));
        self.timer.arm();
        &self.threads[0]
    }
    fn interrupt(&mut self, mut frame: Frame) -> *const Frame {
        // The timer comparator may still assert during propagation of a write.
        let actual = self.timer.ack();
        let id = self.core.current().map_or(IDLE, usize::from);
        if cfg!(inject_context) && self.ticks == 17 {
            frame.disturb();
        }
        frame.check(marker(id), top(id), counter(id));
        self.threads[id] = frame;
        if !actual {
            return &self.threads[id];
        }
        let phase = (self.ticks & 7) as usize;
        assert_eq!(id, TASK[phase]);
        assert_eq!(self.time.phase(), phase as u32);
        for i in 0..4 {
            let value = unsafe { counter(i).read_volatile() };
            assert_eq!(
                value != self.work[i],
                i == id,
                "progress t={} worker={i}",
                self.ticks
            );
            self.work[i] = value;
        }
        let charged = (id != IDLE).then_some(id);
        let e = self.time.advance(charged, 1).unwrap();
        self.trace[self.ticks as usize] = id as u8
            | ((e.thread_exhausted as u8) << 2)
            | ((e.app_exhausted as u8) << 3)
            | ((e.deadlines as u8) << 4)
            | (u8::from(e.releases != 0) << 7);
        self.charges[id] += 1;
        self.ticks += 1;
        self.core.advance(1).unwrap();
        assert_eq!(self.core.now(), START.wrapping_add(self.ticks));
        assert_eq!(e.thread_exhausted, phase == 1);
        assert_eq!(e.app_exhausted, phase == 2 || phase == 7);
        assert_eq!(e.deadlines, [0, 1, 2, 0, 0, 0, 0, 4][phase]);
        assert_eq!(e.releases, if phase == 7 { 7 } else { 0 });
        let next = self
            .core
            .select_allowed(self.time.eligible())
            .map_or(IDLE, usize::from);
        assert_eq!(next, TASK[(phase + 1) & 7]);
        assert!(self.core.consistent());
        self.switches += u32::from(next != id);
        if self.ticks == 8 * FRAMES {
            self.finish()
        }
        &self.threads[next]
    }
    fn finish(&self) -> ! {
        assert_eq!(self.charges, [2 * FRAMES, FRAMES, 4 * FRAMES, FRAMES]);
        for id in 0..3 {
            let a = self.time.account(id).unwrap();
            assert_eq!(a.used(), self.charges[id] as u64);
            assert_eq!(a.exhaustions(), if id == 0 { FRAMES } else { 0 });
            assert_eq!(self.time.missed(id).unwrap(), FRAMES);
        }
        for app in 0..2 {
            let total = self.time.total(app).unwrap();
            assert_eq!(total.used(), u64::from(FRAMES) * (3 + app as u64));
            assert_eq!(total.exhaustions(), FRAMES);
        }
        assert_eq!(self.switches, 4 * FRAMES);
        // Print only after the last charged tick. No I/O perturbs a tested slice.
        port::write(b"SSRTOS TRACE ");
        for b in self.trace.iter() {
            let _ = write!(Console, "{b:02x}");
        }
        port::write(b"\n");
        let _=writeln!(Console,"SSRTOS PASS ticks={} now={} switches={} charges={},{},{},{} deadline_events={} worker_updates={},{},{},{}",self.ticks,self.core.now(),self.switches,
            self.charges[0],self.charges[1],self.charges[2],self.charges[3],FRAMES*3,self.work[0],self.work[1],self.work[2],self.work[3]);
        port::exit(true)
    }
}

// Single CPU with non-nested entry. Exceptions use a separate stack and
// always copy the saved frame before restoring any worker.
static mut MACHINE: Machine = Machine::new();
#[cfg(not(profile_m))]
#[no_mangle]
extern "C" fn ss_arch_start() -> ! {
    let first = unsafe { (*ptr::addr_of_mut!(MACHINE)).start() };
    unsafe { port::ss_arch_restore(first) }
}
#[cfg(not(profile_m))]
unsafe fn interrupt(frame: *const Frame) -> *const Frame {
    (*ptr::addr_of_mut!(MACHINE)).interrupt(frame.read())
}
