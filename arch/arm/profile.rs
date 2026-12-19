//! Explicit STM32 lab option. No cycle counter services are exported to user mode.
//! These calls execute on MSP with PRIMASK set, including on the tick path.
use super::*;
use ss_arm::cycles::{self, Log, Metric, Status};

#[link_section = ".bss.ss_cycle_samples"]
#[used]
#[export_name = "ss_arch_cycle_samples"]
static LOG: SingleCore<Log> = SingleCore(UnsafeCell::new(Log::ZERO));
struct Pending {
    counting: bool,
    wake: Option<(usize, u32)>,
    restart: Option<(u8, u32)>,
    exhausted: Option<(usize, u32)>,
}
static PENDING: SingleCore<Pending> = SingleCore(UnsafeCell::new(Pending {
    counting: false,
    wake: None,
    restart: None,
    exhausted: None,
}));

pub(super) fn init() {
    let status = cycles::start(&mut io::Io);
    // Reset still owns all registers and diagnostics. Neither reference escapes.
    unsafe {
        (*LOG.0.get()).init(status, CYCLE_HZ);
        (*PENDING.0.get()).counting = status == Status::Counting;
    }
}

#[inline]
pub(super) fn stamp() -> u32 {
    // No repeated accesses when the DWT is unavailable.
    if unsafe { (*PENDING.0.get()).counting } {
        read(cycles::CYCCNT as usize)
    } else {
        0
    }
}

fn measure(metric: Metric, from: u32, to: u32) {
    // The static log is accessed only by this serialized exception path.
    unsafe { (*LOG.0.get()).record(metric, from, to) }
}

pub(super) fn mpu(from: u32) {
    measure(Metric::Mpu, from, stamp());
}

pub(super) fn tick_entry() -> u32 {
    let from = stamp();
    // Current is a down-counter. No subtraction across a missed reload is
    // recoverable here. This is a modulo-period diagnostic only.
    let current = read(SYSTICK + 8) & 0x00ff_ffff;
    let phase = if current == 0 {
        0
    } else {
        TICK_CYCLES - current
    };
    measure(Metric::TickDelay, 0, phase);
    from
}

pub(super) fn tick_return(from: u32) {
    measure(Metric::TickBody, from, stamp());
}

#[cfg(ss_time)]
pub(super) fn exhausted(id: usize, from: u32) {
    unsafe { (*PENDING.0.get()).exhausted = Some((id, from)) };
}

pub(super) fn syscall(from: u32, id: usize, op: u32, arg: u32) {
    let now = stamp();
    match op {
        8 => measure(Metric::ThreadId, from, now),
        4 => {
            measure(Metric::Notify, from, now);
            if arg as usize != id {
                unsafe { (*PENDING.0.get()).wake = Some((arg as usize, from)) };
            }
        }
        16 => measure(Metric::Semaphore, from, now),
        18 => measure(Metric::Mutex, from, now),
        21 => measure(Metric::Queue, from, now),
        #[cfg(ss_ports)]
        40 => {
            let mut matching = ROUTES
                .iter()
                .filter(|r| r.writer == THREADS[id].app && u32::from(r.source) == arg);
            if let Some(route) = matching.next() {
                if matching.next().is_some() {
                    measure(Metric::Bus, from, now);
                } else if route.mode == ss_app::Mode::State {
                    measure(Metric::State, from, now);
                }
            }
        }
        52 => unsafe { (*PENDING.0.get()).restart = Some((arg as u8, from)) },
        _ => {}
    }
}

pub(super) fn switched(from: u32, old: usize, next: usize) {
    let now = stamp();
    let (wake, restart, exhausted) = unsafe {
        let state = &mut *PENDING.0.get();
        (
            state.wake.take(),
            state.restart.take(),
            state.exhausted.take(),
        )
    };
    if old != next {
        measure(Metric::Switch, from, now);
    }
    // An immediate hand-off is only measured if this very selection
    // reaches the requested thread or partition. Never reuse an old mark.
    if let Some((target, at)) = wake {
        if target == next && old != next {
            measure(Metric::Wake, at, now);
        }
    }
    if let Some((target, at)) = restart {
        if next != IDLE && THREADS[next].app == target {
            measure(Metric::Restart, at, now);
        }
    }
    if let Some((target, at)) = exhausted {
        if target == old && target != next {
            measure(Metric::BudgetStop, at, now);
        }
    }
}
