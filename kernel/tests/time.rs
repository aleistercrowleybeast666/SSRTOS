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

#[test]
fn sampled_ticks_match_explicit_billing_and_reject_invalid_skips() {
    let mut fast = Schedule::new(&JOBS, &LIMITS, &WINDOWS, 10);
    let mut reference = Schedule::new(&JOBS, &LIMITS, &WINDOWS, 10);
    for id in 0..3 {
        fast.activate(id).unwrap();
        reference.activate(id).unwrap();
    }
    assert_eq!(fast.advance_sampled(None, 0), Err(SsResult::Invalid));
    assert_eq!(fast.advance_sampled(Some(3), 1), Err(SsResult::Invalid));
    assert_eq!(
        fast.advance_sampled(Some(usize::MAX), 1),
        Err(SsResult::Invalid)
    );
    let mut seed = 0x86e3_72a1u32;
    let steps = if cfg!(miri) { 320 } else { 60_000 };
    for _ in 0..steps {
        seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        let i = (seed >> 27) as usize % 3;
        match (seed >> 18) & 31 {
            0 => assert_eq!(fast.activate(i), reference.activate(i)),
            1 => assert_eq!(fast.deactivate(i), reference.deactivate(i)),
            2..=4 => assert_eq!(fast.complete(i), reference.complete(i)),
            _ => (),
        }
        let actor = (seed & 3 != 0).then_some(i);
        let charged = actor.filter(|id| reference.eligible() & (1 << id) != 0);
        let boundary = reference.next_event(charged);
        assert!(boundary > 0);
        if seed & 64 != 0 {
            assert_eq!(
                fast.advance_sampled(actor, boundary + 1),
                Err(SsResult::Invalid)
            );
        }
        let dt = if seed & 32 != 0 { 1 } else { boundary };
        let expected = reference.advance(charged, dt).unwrap();
        assert_eq!(fast.advance_sampled(actor, dt), Ok((charged, expected)));
        assert_eq!(fast.eligible(), reference.eligible());
        assert_eq!(fast.phase(), reference.phase());
        assert_eq!(fast.next_event(None), reference.next_event(None));
        for id in 0..3 {
            let a = fast.account(id).unwrap();
            let b = reference.account(id).unwrap();
            assert_eq!(a.remaining(), b.remaining());
            assert_eq!(a.used(), b.used());
            assert_eq!(a.exhaustions(), b.exhaustions());
            assert_eq!(fast.missed(id), reference.missed(id));
        }
        for app in 0..2 {
            let a = fast.total(app).unwrap();
            let b = reference.total(app).unwrap();
            assert_eq!(a.remaining(), b.remaining());
            assert_eq!(a.used(), b.used());
            assert_eq!(a.exhaustions(), b.exhaustions());
        }
    }
}

#[test]
fn ordered_windows_match_linear_scan_with_gaps_and_adjacent_edges() {
    const fn windows() -> [Window; 128] {
        let mut entries = [Window {
            app: 0,
            start: 0,
            length: 1,
        }; 128];
        let mut i = 0;
        while i < entries.len() {
            entries[i] = Window {
                app: ((i / 2) % 2) as u8,
                start: 1 + 4 * i as u32,
                length: 1 + (i % 4) as u32,
            };
            i += 1;
        }
        entries
    }
    static TABLE: [Window; 128] = windows();
    let mut s = Schedule::new(&[], &[Limit::OFF; 2], &TABLE, 516);
    for phase in 0..516 {
        let mut next = 516;
        let mut mask = 0;
        for w in TABLE.iter() {
            if w.start > phase {
                next = next.min(w.start);
            } else if phase < w.start + w.length {
                next = next.min(w.start + w.length);
                mask = 1 << w.app;
            }
        }
        assert_eq!(s.phase(), phase);
        assert_eq!(s.window_mask(), mask);
        assert_eq!(s.next_event(None), next - phase);
        assert_eq!(s.advance_sampled(None, 1), Ok((None, Events::default())));
    }
    assert_eq!(s.phase(), 0);
    // Exercise both advance APIs across repeated frames, including the
    // trailing gap after all 128 entries and a refused skip on each edge.
    let mut absolute = 0u32;
    for step in 0..4096 {
        let phase = absolute % 516;
        let window = TABLE.iter().find(|w| w.start + w.length > phase);
        let (mask, end) = match window {
            Some(w) if w.start > phase => (0, w.start),
            Some(w) => (1 << w.app, w.start + w.length),
            None => (0, 516),
        };
        let maximum = end - phase;
        assert_eq!(
            (s.phase(), s.window_mask(), s.next_event(None)),
            (phase, mask, maximum)
        );
        assert_eq!(s.advance(None, maximum + 1), Err(SsResult::Invalid));
        assert_eq!(s.advance_sampled(None, maximum + 1), Err(SsResult::Invalid));
        assert_eq!(
            (s.phase(), s.window_mask(), s.next_event(None)),
            (phase, mask, maximum)
        );
        let delta = 1 + ((step * 19) % maximum);
        if step % 2 == 0 {
            s.advance_sampled(None, delta).unwrap();
        } else {
            s.advance(None, delta).unwrap();
        }
        absolute += delta;
    }
    assert!(absolute / 516 >= 8);
}

#[test]
fn very_long_final_window_wraps_without_a_stale_cursor() {
    use ss_core::MAX_INTERVAL;
    static WINDOWS: [Window; 2] = [
        Window {
            app: 0,
            start: 0,
            length: 1,
        },
        Window {
            app: 1,
            start: 1,
            length: MAX_INTERVAL - 1,
        },
    ];
    let mut s = Schedule::new(&[], &[Limit::OFF; 2], &WINDOWS, MAX_INTERVAL);
    for _ in 0..5 {
        assert_eq!((s.phase(), s.window_mask()), (0, 1));
        s.advance_sampled(None, 1).unwrap();
        assert_eq!((s.phase(), s.window_mask()), (1, 2));
        s.advance(None, MAX_INTERVAL - 1).unwrap();
    }
}

#[test]
fn full_mask_and_large_tickless_intervals_remain_bounded() {
    const JOB: Job = Job {
        app: 31,
        limit: Limit::OFF,
        period: 0,
        deadline: 0,
    };
    let mut s = Schedule::new(&[JOB; 32], &[Limit::OFF; 32], &[], 0);
    s.activate(31).unwrap();
    assert_eq!(s.eligible(), 1 << 31);
    assert_eq!(
        s.advance_sampled(Some(31), u32::MAX),
        Err(SsResult::Invalid)
    );
    for _ in 0..4 {
        let (charged, events) = s.advance_sampled(Some(31), ss_core::MAX_INTERVAL).unwrap();
        assert_eq!(charged, Some(31));
        assert_eq!(events, Events::default());
    }
    assert_eq!(
        s.account(31).unwrap().used(),
        4 * u64::from(ss_core::MAX_INTERVAL)
    );
}
