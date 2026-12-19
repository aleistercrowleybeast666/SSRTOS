use ss_core::SsResult;
use ss_kernel::time::*;
const APP: Limit = Limit {
    budget: 5,
    replenish: 10,
};
const OWNER: Job = Job {
    app: 0,
    limit: Limit {
        budget: 3,
        replenish: 10,
    },
    period: 10,
    deadline: 4,
};
static JOBS: [Job; 3] = [
    OWNER,
    Job {
        app: 0,
        limit: Limit::OFF,
        period: 0,
        deadline: 0,
    },
    Job { app: 1, ..OWNER },
];
static LIMITS: [Limit; 2] = [APP, APP];
static WINDOWS: [Window; 2] = [
    Window {
        app: 0,
        start: 0,
        length: 6,
    },
    Window {
        app: 1,
        start: 7,
        length: 3,
    },
];

#[test]
fn upper_bounds_lost_supply_and_replenishment() {
    let mut s = Schedule::new(&JOBS, &LIMITS, &WINDOWS, 10);
    for i in 0..3 {
        s.activate(i).unwrap();
    }
    assert_eq!(s.eligible(), 3);
    assert_eq!(s.next_event(Some(0)), 3);
    assert_eq!(s.advance(Some(0), 4), Err(SsResult::Invalid));
    assert!(s.advance(Some(0), 3).unwrap().thread_exhausted);
    assert_eq!(s.eligible(), 2);
    s.activate(0).unwrap();
    assert_eq!(s.eligible(), 2);
    assert_eq!(s.advance(Some(0), 1), Err(SsResult::Invalid));
    assert_eq!(s.advance(Some(1), 1).unwrap().deadlines, 4);
    assert!(s.advance(Some(1), 1).unwrap().app_exhausted);
    assert_eq!(s.eligible(), 0);
    s.advance(None, 1).unwrap();
    assert_eq!(s.window_mask(), 0);
    s.advance(None, 1).unwrap();
    assert_eq!(s.eligible(), 4);
    assert_eq!(s.advance(Some(2), 3).unwrap().releases, 4);
    assert_eq!(s.eligible(), 3);
    assert_eq!(s.total(0).unwrap().used(), 5);
    assert_eq!(s.total(0).unwrap().remaining(), 5);
    assert_eq!(s.account(1).unwrap().used(), 2);
}
#[test]
fn periodic_completion_and_release_are_distinct() {
    let mut s = Schedule::new(&JOBS, &LIMITS, &[], 0);
    s.activate(0).unwrap();
    s.advance(Some(0), 2).unwrap();
    assert_eq!(s.complete(0), Ok(8));
    assert_eq!(s.eligible(), 0);
    assert_eq!(s.next_event(None), 8);
    assert_eq!(s.advance(None, 8).unwrap().releases, 1);
    assert_eq!(s.eligible(), 1);
    assert_eq!(s.missed(0), Ok(0));
    assert_eq!(s.advance(None, 4).unwrap().deadlines, 1);
    assert_eq!(s.missed(0), Ok(1));
}
#[test]
fn many_frames_cannot_overspend() {
    let mut s = Schedule::new(&JOBS, &LIMITS, &WINDOWS, 10);
    for id in 0..3 {
        s.activate(id).unwrap();
    }
    let mut counts = [0; 2];
    let frames = if cfg!(miri) { 160 } else { 10_000 };
    for tick in 0..frames * 10 {
        let mask = s.eligible();
        let id = (mask != 0).then(|| mask.trailing_zeros() as usize);
        if let Some(i) = id {
            let app = JOBS[i].app as usize;
            counts[app] += 1;
            assert!(counts[app] <= 5);
            assert_eq!(s.window_mask(), 1 << app);
        }
        s.advance(id, 1).unwrap();
        if tick % 10 == 9 {
            counts = [0; 2];
        }
    }
    assert_eq!(s.total(0).unwrap().used(), frames * 5);
    assert_eq!(s.total(1).unwrap().used(), frames * 3);
}
