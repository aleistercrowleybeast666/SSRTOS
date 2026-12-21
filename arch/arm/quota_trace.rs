//! SWD-only telemetry. Calls run under PRIMASK, including during restore.
//! This instrumentation changes the executable and its cost. No application
//! pointer, trace value or command is accepted by the dispatch logic.
use super::*;
use ss_arm::budget_log::Log;

#[link_section = ".bss.ss_budget_samples"]
#[used]
#[export_name = "ss_arch_budget_samples"]
static LOG: SingleCore<Log> = SingleCore(UnsafeCell::new(Log::ZERO));

pub(super) fn init() {
    // SAFETY: reset owns the log; no other path runs before unmask.
    unsafe { (*LOG.0.get()).start(BUDGET_COUNTS) }
}

#[no_mangle]
extern "C" fn ss_arch_mask_enter(metric: u32) {
    let now = quota::stamp();
    // SAFETY: no references escape the serialized assembly entry.
    unsafe { (*LOG.0.get()).enter(metric, now) }
}

#[no_mangle]
extern "C" fn ss_arch_mask_leave() {
    let now = quota::stamp();
    // SAFETY: the entry below PRIMASK has completed, before re-enabling IRQs.
    unsafe { (*LOG.0.get()).leave(now) }
}

pub(super) fn record(row: [u32; 8], wall: &ss_kernel::time::wall::Wall) {
    // SAFETY: the only writer is the serialized exception path.
    unsafe { (*LOG.0.get()).record(row, wall.coalesced, wall.maximum_delay) }
}
