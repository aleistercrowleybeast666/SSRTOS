//! Optional Standard-mode lab capture. SingleCore is exclusively held in the
//! PRIMASK-serialized exception path. Nothing is mapped into application RAM.
use super::*;
use ss_arm::schedule_log::{Log, Row, IDLE as NO_WORKER};

#[link_section = ".bss.ss_schedule_samples"]
#[used]
#[export_name = "ss_arch_schedule_samples"]
static LOG: SingleCore<Log> = SingleCore(UnsafeCell::new(Log::ZERO));

pub(super) fn init() {
    #[cfg(ss_simulation)]
    let status = ss_arm::schedule_log::SIMULATED;
    #[cfg(not(ss_simulation))]
    let status = ss_arm::cycles::start(&mut io::Io) as u32;
    // Reset has initialized .bss, and has not yet enabled SysTick.
    unsafe { (*LOG.0.get()).start(status, CYCLE_HZ, TICK_CYCLES, THREAD_COUNT) };
}

fn actor(id: usize) -> u8 {
    if id == IDLE {
        NO_WORKER
    } else {
        id as u8
    }
}
fn stamp(log: &Log) -> u32 {
    if log.counting() {
        read(ss_arm::cycles::CYCCNT as usize)
    } else {
        0
    }
}

pub(super) fn entry() -> Option<(u32, u32)> {
    // No reference outlives this handler call.
    let log = unsafe { &*LOG.0.get() };
    log.active()
        .then(|| (stamp(log), read(SYSTICK + 8) & 0x00ff_ffff))
}

pub(super) fn charged(
    stamp: Option<(u32, u32)>,
    tick: Tick,
    interrupted: usize,
    charged: Option<usize>,
    events: ss_kernel::time::Events,
) {
    let Some((entry_cycles, systick_value)) = stamp else {
        return;
    };
    let log = unsafe { &mut *LOG.0.get() };
    log.begin(Row {
        tick,
        interrupted: actor(interrupted),
        charged: charged.map_or(NO_WORKER, actor),
        next: NO_WORKER,
        exhausted: events.thread_exhausted as u8 | ((events.app_exhausted as u8) << 1),
        deadlines: events.deadlines,
        releases: events.releases,
        entry_cycles,
        dispatch_cycles: 0,
        systick_value,
    });
}

pub(super) fn dispatched(next: usize) {
    let log = unsafe { &mut *LOG.0.get() };
    if log.active() {
        log.dispatched(actor(next), stamp(log));
    }
}
