//! Host-only boundary tests for the published kernel API. No private data access.
#![forbid(unsafe_code)]

use ss_core::{Region, SsResult, MAX_INTERVAL};
use ss_kernel::protection::{Capability, DmaLeases, DmaRequest, DmaWindow, DMA, WRITE};
use ss_kernel::time::{meter::Meter, Job, Limit, Schedule, Window};
use ss_kernel::{CoreState, Notification, Timer, NONE};

const OFF: Limit = Limit::OFF;
const JOB: Job = Job {
    app: 0,
    limit: OFF,
    period: 10,
    deadline: 6,
};
const WINDOW: Window = Window {
    app: 0,
    start: 1,
    length: 2,
};
const LONG: u32 = MAX_INTERVAL + 1;

// Invalid static constructors must stop at their announced assertion. A
// different panic (e.g. indexing outside an array) is a test failure.
fn rejects<R>(f: impl FnOnce() -> R + std::panic::UnwindSafe, condition: &str) {
    let panic = std::panic::catch_unwind(f)
        .err()
        .expect("missing constructor guard");
    let message = panic
        .downcast_ref::<&str>()
        .copied()
        .or_else(|| panic.downcast_ref::<String>().map(String::as_str))
        .expect("non-text panic");
    assert!(
        message.contains("assertion failed") && message.contains(condition),
        "{message}"
    );
}

#[test]
fn boundary_sizes_and_counter_scale() {
    let _ = CoreState::<32>::new(0, MAX_INTERVAL);
    let _ = Meter::<32, 32>::new(1);
    let _ = Meter::<32, 32>::new(0x0100_0000);
    rejects(|| CoreState::<33>::new(0, 0), "N <= 32");
    rejects(|| CoreState::<1>::new(0, LONG), "quantum");
    rejects(|| Meter::<1, 1>::new(0), "unit");
    rejects(|| Meter::<1, 1>::new(0x0100_0001), "unit");
}

#[test]
fn schedule_static_limits_are_checked_before_indexing() {
    let mut valid = Schedule::new(&[JOB; 32], &[OFF; 32], &[], 0);
    valid.activate(31).unwrap();
    assert_eq!(valid.eligible(), 1 << 31);
    rejects(|| Schedule::new(&[JOB; 33], &[OFF], &[], 0), "N <= 32");
    rejects(|| Schedule::new(&[JOB], &[OFF; 33], &[], 0), "A <= 32");
    rejects(
        || Schedule::new(&[JOB], &[OFF], &[WINDOW; 129], 4),
        "W <= 128",
    );
    rejects(|| Schedule::new(&[JOB], &[OFF], &[], 1), "frame");
    rejects(|| Schedule::new(&[JOB], &[OFF], &[WINDOW], 0), "frame");
    rejects(|| Schedule::new(&[JOB], &[OFF], &[WINDOW], LONG), "frame");
}

#[test]
fn one_bad_budget_or_job_field_rejects_configuration() {
    let _ = Schedule::new(
        &[JOB],
        &[Limit {
            budget: MAX_INTERVAL,
            replenish: MAX_INTERVAL,
        }],
        &[],
        0,
    );
    rejects(
        || {
            Schedule::new(
                &[JOB],
                &[Limit {
                    budget: 3,
                    replenish: 2,
                }],
                &[],
                0,
            )
        },
        "budget",
    );
    rejects(
        || {
            Schedule::new(
                &[JOB],
                &[Limit {
                    budget: 0,
                    replenish: 1,
                }],
                &[],
                0,
            )
        },
        "budget",
    );
    rejects(
        || {
            Schedule::new(
                &[JOB],
                &[Limit {
                    budget: 1,
                    replenish: LONG,
                }],
                &[],
                0,
            )
        },
        "replenish",
    );
    rejects(
        || Schedule::new(&[Job { app: 1, ..JOB }], &[OFF], &[], 0),
        "j.app",
    );
    rejects(
        || {
            Schedule::new(
                &[Job {
                    period: LONG,
                    ..JOB
                }],
                &[OFF],
                &[],
                0,
            )
        },
        "j.period",
    );
    rejects(
        || {
            Schedule::new(
                &[Job {
                    deadline: LONG,
                    ..JOB
                }],
                &[OFF],
                &[],
                0,
            )
        },
        "j.deadline",
    );
    rejects(
        || {
            Schedule::new(
                &[Job {
                    deadline: 11,
                    ..JOB
                }],
                &[OFF],
                &[],
                0,
            )
        },
        "j.deadline",
    );
}

#[test]
fn windows_require_order_and_nonempty_half_open_intervals() {
    let mut s = Schedule::new(&[JOB], &[OFF], &[WINDOW, Window { start: 3, ..WINDOW }], 5);
    s.activate(0).unwrap();
    assert_eq!(s.eligible(), 0);
    s.advance(None, 1).unwrap();
    assert_eq!(s.eligible(), 1);
    s.advance(Some(0), 2).unwrap();
    assert_eq!(s.eligible(), 1);
    s.advance(Some(0), 2).unwrap();
    assert_eq!(s.eligible(), 0);
    rejects(
        || Schedule::new(&[JOB], &[OFF], &[Window { app: 1, ..WINDOW }], 5),
        "w.app",
    );
    rejects(
        || {
            Schedule::new(
                &[JOB],
                &[OFF],
                &[Window {
                    length: 0,
                    ..WINDOW
                }],
                5,
            )
        },
        "w.length",
    );
    rejects(
        || Schedule::new(&[JOB], &[OFF], &[WINDOW, Window { start: 2, ..WINDOW }], 5),
        "w.start",
    );
    rejects(
        || Schedule::new(&[JOB], &[OFF], &[Window { start: 5, ..WINDOW }], 5),
        "w.start",
    );
    rejects(
        || {
            Schedule::new(
                &[JOB],
                &[OFF],
                &[Window {
                    length: 5,
                    ..WINDOW
                }],
                5,
            )
        },
        "w.length",
    );
}

#[test]
fn invalid_charge_and_lifecycle_calls_preserve_supply() {
    let mut s = Schedule::new(&[JOB], &[OFF], &[WINDOW], 3);
    assert_eq!(s.deactivate(1), Err(SsResult::Invalid));
    assert_eq!(s.complete(1), Err(SsResult::State));
    assert_eq!(s.advance(Some(0), 1), Err(SsResult::State));
    s.activate(0).unwrap();
    assert_eq!(s.advance(Some(1), 1), Err(SsResult::Invalid));
    assert_eq!(s.advance(Some(0), 0), Err(SsResult::Invalid));
    assert_eq!(s.advance(None, 2), Err(SsResult::Invalid));
    assert_eq!(s.advance(Some(0), 1), Err(SsResult::State));
    assert_eq!(s.next_event(None), 1);
    assert_eq!(s.account(0).unwrap().used(), 0);
    assert_eq!(s.total(0).unwrap().used(), 0);
    s.advance(None, 1).unwrap();
    s.advance(Some(0), 2).unwrap();
    assert_eq!(s.account(0).unwrap().used(), 2);
    assert_eq!(s.total(0).unwrap().used(), 2);
}

#[test]
fn invalid_start_sleep_and_notify_have_no_side_effects() {
    let mut scheduler = CoreState::<3>::new(u32::MAX, 1);
    for (app, priority, threshold) in [(0, 32, 0), (0, 7, 8), (NONE, 7, 7)] {
        assert_eq!(
            scheduler.start(0, app, priority, threshold),
            Err(SsResult::Invalid)
        );
        assert_eq!(scheduler.bitmap(), 0);
        assert!(scheduler.consistent());
    }
    scheduler.start(0, 0, 31, 31).unwrap();
    scheduler.start(1, 0, 31, 31).unwrap();
    assert_eq!(scheduler.select(), Some(0));
    let mut slot = Notification::new();
    assert_eq!(slot.send(&mut scheduler, 1, 0), Err(SsResult::Invalid));
    assert_eq!(slot.send(&mut scheduler, 2, 1), Err(SsResult::Invalid));
    assert!(!slot.pending());
    assert_eq!(scheduler.sleep(LONG), Err(SsResult::Invalid));
    assert_eq!(scheduler.select(), Some(0));
    scheduler.sleep(0).unwrap();
    assert_eq!(scheduler.select(), Some(1));
    assert_eq!(scheduler.now(), u32::MAX);
    assert!(scheduler.consistent());
}

#[test]
fn occupied_dma_stream_excludes_even_nonoverlapping_requests() {
    let shared = Region {
        base: 0x2000_0000,
        size: 256,
    };
    let window = DmaWindow {
        private: shared,
        reachable: shared,
        cache_line: 32,
        coherent: false,
    };
    let cap = Capability {
        owner: 1,
        device: 4,
        rights: WRITE | DMA,
        first: 7,
        last: 7,
        exclusive: true,
    };
    let first = DmaRequest {
        owner: 1,
        device: 4,
        endpoint: 7,
        address: shared.base,
        length: 32,
        device_writes_memory: false,
    };
    let next = DmaRequest {
        address: shared.base + 32,
        ..first
    };
    let mut leases = DmaLeases::<2>::new();
    leases.start(0, &window, &cap, first).unwrap();
    assert_eq!(leases.start(0, &window, &cap, next), Err(SsResult::Busy));
    assert_eq!(leases.finish(0, 1, false), Err(SsResult::Busy));
    assert_eq!(leases.start(1, &window, &cap, first), Err(SsResult::Busy));
    leases.start(1, &window, &cap, next).unwrap();
    leases.finish(0, 1, true).unwrap();
    assert!(leases.busy(1));
    leases.finish(1, 1, true).unwrap();
    assert!(!leases.busy(1));
}

#[test]
fn oneshot_wrap_invalid_rearm_and_late_poll() {
    let mut timer = Timer::default();
    timer.arm(u32::MAX - 1, 3, 0).unwrap();
    assert_eq!(timer.arm(0, LONG, 1), Err(SsResult::Invalid));
    assert_eq!(timer.arm(0, 1, LONG), Err(SsResult::Invalid));
    assert_eq!(timer.remaining(u32::MAX), Some(2));
    assert_eq!(timer.remaining(1), Some(0));
    assert_eq!(timer.poll(3), 1);
    assert_eq!(timer.remaining(3), None);
    assert_eq!(timer.poll(3), 0);
    timer.arm(3, 0, 1).unwrap();
    assert_eq!(timer.poll(3 + MAX_INTERVAL), MAX_INTERVAL + 1);
    assert_eq!(timer.remaining(3 + MAX_INTERVAL), Some(1));
}
