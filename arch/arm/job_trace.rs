//! Hardware-only SSJ1 acquisition. The assembly handlers serialize these
//! calls with PRIMASK set. All pointers stay inside kernel-owned storage.
use super::*;
use ss_arm::cycles;
use ss_arm::job_log::{Call, Log, Pending};

#[link_section = ".bss.ss_job_samples"]
#[used]
#[export_name = "ss_arch_job_samples"]
static LOG: SingleCore<Log> = SingleCore(UnsafeCell::new(Log::ZERO));

#[link_section = ".bss.ss_job_pending"]
#[used]
#[export_name = "ss_arch_job_pending"]
static SLOTS: SingleCore<Pending<THREAD_COUNT>> = SingleCore(UnsafeCell::new(Pending::ZERO));

pub(super) fn init() {
    let status = cycles::start(&mut io::Io);
    // SAFETY: reset has exclusive ownership until the first context restore.
    unsafe { (*LOG.0.get()).start(status, CYCLE_HZ, TICK_CYCLES, THREAD_COUNT) }
}

pub(super) fn dispatched(id: usize, tick: Tick) {
    if id == IDLE {
        return;
    }
    // SAFETY: reset or a serialized switch. The log and slots are distinct.
    unsafe {
        let log = &mut *LOG.0.get();
        if log.active() {
            let stamp = read(cycles::CYCCNT as usize);
            log.dispatch(&mut *SLOTS.0.get(), id, tick, stamp);
        }
    }
}

pub(super) fn begin() -> Option<u32> {
    // SAFETY: only a serialized SVC accesses this observation.
    unsafe { (*LOG.0.get()).active() }.then(|| read(cycles::CYCCNT as usize))
}

pub(super) fn end(stamp: Option<u32>, id: usize, tick: Tick, op: u32, ok: bool) {
    if let Some(before) = stamp {
        let after = read(cycles::CYCCNT as usize);
        // SAFETY: neither mutable reference escapes this serialized SVC.
        unsafe {
            (*LOG.0.get()).syscall(
                &mut *SLOTS.0.get(),
                id,
                Call {
                    op,
                    before,
                    after,
                    tick,
                    ok,
                },
            );
        }
    }
}

pub(super) fn reject() {
    // SAFETY: the tick or fault handler is serialized with SVC.
    unsafe { (*LOG.0.get()).reject() }
}
