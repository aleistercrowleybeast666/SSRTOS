use ss_core::{SsResult, MAX_INTERVAL};
use ss_kernel::time::meter::{elapsed, Meter};
use ss_kernel::time::wall::Wall;
use ss_kernel::time::{Job, Limit, Schedule, Window};
use ss_kernel::{CoreState, Timer, Wake};

const fn job(app: u8, period: u32, deadline: u32, limit: Limit) -> Job {
    Job {
        app,
        limit,
        period,
        deadline,
    }
}

#[test]
fn alpha_sleep_against_absolute_timeout_and_recurring_timer() {
    for to_zero in 1..=64u32 {
        let start = 0u32.wrapping_sub(to_zero);
        for delay in [1, to_zero, to_zero + 1, MAX_INTERVAL] {
            let mut core = CoreState::<2>::new(start, 0);
            core.start(0, 0, 1, 1).unwrap();
            core.start(1, 1, 0, 0).unwrap();
            assert_eq!(core.select(), Some(1));
            core.sleep(delay).unwrap();
            core.wait(0, 5, delay).unwrap();
            assert_eq!(core.select(), None);
            let mut t = Timer::default();
            t.arm(start, delay, 7).unwrap();
            if delay > 1 {
                core.advance(delay - 1).unwrap();
                assert_eq!(core.select(), None);
            }
            assert_eq!(core.next_event(), 1);
            assert_eq!(t.poll(core.now()), 0);
            core.advance(1).unwrap();
            assert_eq!(core.now(), start.wrapping_add(delay));
            assert_eq!(core.thread(0).unwrap().wake(), Wake::TimedOut);
            assert_eq!(core.thread(1).unwrap().wake(), Wake::Elapsed);
            assert_eq!(core.select(), Some(1));
            assert_eq!(t.poll(core.now()), 1);
            core.advance(23).unwrap();
            assert_eq!(t.poll(core.now()), 3);
            assert_eq!(t.remaining(core.now()), Some(5));
            assert!(core.consistent());
        }
    }
}

#[test]
fn alpha_windows_release_and_deadline_share_the_tick_wrap() {
    const JOBS: [Job; 2] = [job(0, 4, 3, Limit::OFF), job(1, 6, 4, Limit::OFF)];
    const WINDOWS: [Window; 2] = [
        Window {
            app: 0,
            start: 0,
            length: 2,
        },
        Window {
            app: 1,
            start: 3,
            length: 3,
        },
    ];
    for to_zero in 1..=24u32 {
        let mut s = Schedule::new(&JOBS, &[Limit::OFF; 2], &WINDOWS, 6);
        let mut core = CoreState::<2>::new(0u32.wrapping_sub(to_zero), 0);
        for i in 0..2 {
            s.activate(i).unwrap();
            core.start(i as u8, i as u8, 1, 1).unwrap();
        }
        for t in 0..144u32 {
            assert_eq!(core.now(), t.wrapping_sub(to_zero));
            assert_eq!(s.phase(), t % 6);
            let owner = match t % 6 {
                0 | 1 => Some(0),
                2 => None,
                _ => Some(1),
            };
            assert_eq!(s.window_mask(), owner.map_or(0, |i| 1 << i));
            assert_eq!(core.select_allowed(s.eligible()), owner);
            let ev = s.advance(owner.map(usize::from), 1).unwrap();
            core.advance(1).unwrap();
            let now = t + 1;
            assert_eq!(
                ev.releases,
                u32::from(now % 4 == 0) + 2 * u32::from(now % 6 == 0)
            );
            assert_eq!(
                ev.deadlines,
                u32::from(now % 4 == 3) + 2 * u32::from(now % 6 == 4)
            );
        }
        assert_eq!((s.missed(0), s.missed(1)), (Ok(36), Ok(24)));
    }
}

#[test]
fn alpha_two_apps_exhaust_in_one_epoch_without_minting_budget() {
    const LIM: Limit = Limit {
        budget: 1,
        replenish: 4,
    };
    const JOBS: [Job; 3] = [
        job(0, 0, 0, LIM),
        job(1, 0, 0, LIM),
        job(2, 0, 0, Limit::OFF),
    ];
    let mut s = Schedule::new(&JOBS, &[LIM, LIM, Limit::OFF], &[], 0);
    let mut m = Meter::new(100);
    let mut core = CoreState::<3>::new(u32::MAX - 2, 0);
    for i in 0..3u8 {
        s.activate(usize::from(i)).unwrap();
        core.start(i, i, i, i).unwrap();
    }
    let mut stamp = u32::MAX - 97;
    let mut wall = Wall::new(stamp);
    for _ in 0..4096 {
        for i in 0..2usize {
            assert_eq!(core.select_allowed(s.eligible()), Some(i as u8));
            let grant = m.grant(&s, i).unwrap();
            assert_eq!(grant, 100);
            let end = stamp.wrapping_add(grant + 3);
            let event = m.charge(&mut s, i, elapsed(stamp, end).unwrap()).unwrap();
            stamp = end;
            assert!(event.thread_exhausted && event.app_exhausted);
            s.deactivate(i).unwrap();
            s.activate(i).unwrap();
            assert_eq!(m.grant(&s, i), Ok(0));
            assert_eq!(m.charge(&mut s, i, 1), Err(SsResult::State));
        }
        assert_eq!(s.eligible(), 4);
        assert_eq!(core.select_allowed(s.eligible()), Some(2));
        // Settle the two elapsed periods. Only job 2 is supplied until replenishment.
        assert_eq!(wall.due(stamp, 100), Ok(2));
        for _ in 0..2 {
            m.tick(&mut s);
            core.advance(1).unwrap();
        }
        assert_eq!(s.eligible(), 4);
        m.charge(&mut s, 2, 194).unwrap();
        stamp = stamp.wrapping_add(194);
        assert_eq!(wall.due(stamp, 100), Ok(2));
        for _ in 0..2 {
            m.tick(&mut s);
            core.advance(1).unwrap();
        }
        assert_eq!(s.eligible(), 7);
    }
    for app in 0..2 {
        assert_eq!(s.total(app).unwrap().exhaustions(), 4096);
        assert_eq!(m.app(app).unwrap().peak_excess, 3);
        assert_eq!(m.app(app).unwrap().counts, 4096 * 103);
    }
    assert_eq!(m.app(2).unwrap().counts, 4096 * 194);
    assert_eq!(
        elapsed(stamp, stamp.wrapping_add(MAX_INTERVAL + 1)),
        Err(SsResult::Overflow)
    );
}

#[test]
fn alpha_idle_normal_near_capacity_saturated_and_backlogged() {
    for demand in [0u32, 4, 14, 15, 20] {
        let mut c = CoreState::<2>::new(u32::MAX - 321, 0);
        c.start(0, 0, 0, 0).unwrap();
        c.start(1, 1, 8, 8).unwrap();
        c.suspend(0).unwrap();
        c.suspend(1).unwrap();
        let mut pending = 0;
        let mut served = [0u32; 3];
        let active = demand != 0;
        for _ in 0..4096 {
            if active {
                c.resume(0).unwrap();
                if pending == 0 {
                    c.resume(1).unwrap();
                }
                pending += demand;
            }
            for offset in 0..16u32 {
                let selected = c.select();
                let expected = if !active {
                    None
                } else if offset == 0 {
                    Some(0)
                } else if offset <= demand {
                    Some(1)
                } else {
                    None
                };
                assert_eq!(selected, expected);
                served[usize::from(selected.unwrap_or(2))] += 1;
                if selected == Some(0) {
                    c.suspend(0).unwrap();
                } else if selected == Some(1) {
                    pending -= 1;
                    if pending == 0 {
                        c.suspend(1).unwrap();
                    }
                }
                c.advance(1).unwrap();
                assert!(c.consistent());
            }
        }
        let critical = u32::from(active);
        let low = demand.min(15);
        assert_eq!(
            served,
            [4096 * critical, 4096 * low, 4096 * (16 - critical - low)]
        );
        assert_eq!(pending, 4096 * (demand - low));
    }
}
