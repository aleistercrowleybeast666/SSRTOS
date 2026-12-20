use ss_core::{SsResult, FOREVER};
use ss_kernel::*;

#[test]
fn priorities_rotation_threshold_and_idle() {
    let mut c = CoreState::<4>::new(0, 3);
    assert_eq!(c.select(), None);
    c.start(0, 0, 20, 10).unwrap();
    c.start(1, 0, 20, 20).unwrap();
    assert_eq!(c.select(), Some(0));
    c.start(2, 0, 11, 11).unwrap();
    assert_eq!(c.select(), Some(0));
    c.start(3, 1, 1, 1).unwrap();
    assert_eq!(c.select(), Some(3));
    c.sleep(50).unwrap();
    assert_eq!(c.select(), Some(2));
    c.suspend(2).unwrap();
    assert_eq!(c.select(), Some(0));
    c.advance(3).unwrap();
    assert_eq!(c.select(), Some(1));
    assert_eq!(c.select_allowed(0), None);
    assert_eq!(c.select_allowed(1), Some(0));
    assert!(c.consistent());
}

#[test]
fn wait_is_priority_then_fifo_and_timeout_rolls_over() {
    let mut c = CoreState::<4>::new(u32::MAX - 3, 0);
    for (id, p) in [(3, 12), (1, 8), (0, 8), (2, 10)] {
        c.start(id, 0, p, p).unwrap();
        c.wait(id, 7, if id == 2 { 5 } else { FOREVER }).unwrap();
    }
    assert_eq!(c.select(), None);
    assert_eq!(c.signal(7), Some(1));
    assert_eq!(c.signal(7), Some(0));
    assert_eq!(c.next_event(), 5);
    c.advance(4).unwrap();
    assert_eq!(c.best_waiter(7), Some(2));
    c.advance(1).unwrap();
    assert_eq!(c.thread(2).unwrap().wake(), Wake::TimedOut);
    assert_eq!(c.best_waiter(7), Some(3));
    assert_eq!(c.select(), Some(1));
    assert!(c.consistent());
}
#[test]
fn notification_coalesces_and_preempts() {
    let mut c = CoreState::<2>::new(0, 0);
    let mut n = Notification::new();
    c.start(0, 0, 20, 20).unwrap();
    c.start(1, 0, 0, 0).unwrap();
    assert_eq!(c.select(), Some(1));
    c.wait(1, NOTIFY_KEY, 10).unwrap();
    assert_eq!(c.select(), Some(0));
    n.send(&mut c, 1, 1).unwrap();
    n.send(&mut c, 1, 4).unwrap();
    assert_eq!(c.select(), Some(1));
    assert_eq!(n.take(), Ok(5));
    assert_eq!(n.take(), Err(SsResult::Empty));
    c.advance(12).unwrap();
    assert_eq!(c.thread(1).unwrap().wake(), Wake::Signalled);
}
#[test]
fn timers_coalesce_missed_periods() {
    let mut timer = Timer::default();
    timer.arm(u32::MAX - 2, 4, 10).unwrap();
    assert_eq!(timer.poll(0), 0);
    assert_eq!(timer.poll(27), 3);
    assert_eq!(timer.remaining(27), Some(4));
    timer.cancel();
    assert_eq!(timer.poll(100), 0);
}
#[test]
fn deterministic_state_machine_stress() {
    let mut c = CoreState::<32>::new(u32::MAX - 123, 4);
    let mut seed = 0x12345678u32;
    let steps = if cfg!(miri) { 1024 } else { 100_000 };
    for i in 0..steps {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        let id = (seed % 32) as u8;
        let p = ((seed >> 5) % 32) as u8;
        let key = (seed >> 10) as u16 % 4;
        let _ = match seed >> 28 {
            0..=3 => c.start(id, id % 3, p, p),
            4 => c.remove(id),
            5 => c.set_effective(id, p),
            6 => c.suspend(id),
            7 => c.resume(id),
            8 | 9 => c.wait(id, key, u32::from(p)),
            10 => c.wake(id, Wake::Cancelled),
            11 => {
                c.signal(key);
                Ok(())
            }
            12 => {
                c.yield_current();
                Ok(())
            }
            _ => c.advance(u32::from(p)),
        };
        let mask = seed.rotate_left(12);
        let selected = c.select_allowed(mask);
        let best = (0..32)
            .filter(|&i| mask & (1 << i) != 0 && c.thread(i).unwrap().state() == State::Ready)
            .map(|i| c.thread(i).unwrap().priority())
            .min();
        assert_eq!(
            selected.map(|id| c.thread(id).unwrap().priority()),
            best,
            "step {i}"
        );
        assert!(c.consistent(), "step {i}");
    }
}

#[test]
fn unrestricted_top_matches_a_filtered_walk_at_every_priority() {
    for level in 0..32 {
        for quantum in [0, 1, 3] {
            let mut direct = CoreState::<4>::new(u32::MAX - 1, quantum);
            let mut filtered = CoreState::<4>::new(u32::MAX - 1, quantum);
            for s in [&mut direct, &mut filtered] {
                for (id, p) in [(0, 31), (1, level), (2, level), (3, 30)] {
                    s.start(id, 0, p, p).unwrap();
                }
            }
            for step in 0..80 {
                let pick = direct.select();
                assert_eq!(pick, filtered.select_allowed(15));
                for s in [&mut direct, &mut filtered] {
                    if pick.is_some() && step % 5 == 1 {
                        s.sleep(3).unwrap();
                    } else if step % 7 == 0 {
                        s.yield_current();
                    }
                    s.advance(1).unwrap();
                    assert!(s.consistent());
                }
            }
        }
    }
}

#[test]
fn periodic_ticks_can_skip_only_when_the_dispatch_decision_is_unchanged() {
    for quantum in [0, 1, 2, 7, 29] {
        let mut every_tick = CoreState::<8>::new(u32::MAX - 100, quantum);
        let mut on_event = CoreState::<8>::new(u32::MAX - 100, quantum);
        for c in [&mut every_tick, &mut on_event] {
            for i in 0..8 {
                let priority = [2, 8, 8, 2, 5, 3, 9, 11][i as usize];
                c.start(i, 0, priority, priority.min(6)).unwrap();
            }
            c.select();
        }
        let mut skipped = 0;
        for tick in 0u32..6000 {
            let mut pending = false;
            if every_tick.current().is_some() {
                for c in [&mut every_tick, &mut on_event] {
                    if tick % 5 == 0 {
                        c.sleep(tick % 28 + 1).unwrap();
                        pending = true;
                    } else if tick % 13 == 0 {
                        c.yield_current();
                        pending = true;
                    }
                }
            }
            every_tick.advance(1).unwrap();
            every_tick.select();
            let event = on_event.advance_with_events(1).unwrap();
            if pending || event {
                on_event.select();
            } else {
                skipped += 1;
            }
            assert_eq!(on_event.now(), every_tick.now());
            assert_eq!(
                on_event.current(),
                every_tick.current(),
                "q={quantum} tick={tick}"
            );
            assert_eq!(on_event.bitmap(), every_tick.bitmap());
            assert_eq!(on_event.next_event(), every_tick.next_event());
            assert!(on_event.consistent());
        }
        if quantum != 1 {
            assert!(skipped > 0);
        }
    }
}

#[test]
fn idle_ticks_and_simultaneous_timeouts_request_the_first_dispatch() {
    let mut c = CoreState::<2>::new(u32::MAX - 1, 0);
    assert!(!c.advance_with_events(1).unwrap());
    c.start(1, 0, 4, 4).unwrap();
    c.start(0, 0, 4, 4).unwrap();
    assert!(c.advance_with_events(0).unwrap());
    for id in [1, 0] {
        assert_eq!(c.select(), Some(id));
        c.wait(id, 5, 3).unwrap();
    }
    assert_eq!(c.select(), None);
    assert!(!c.advance_with_events(2).unwrap());
    assert!(c.advance_with_events(1).unwrap());
    assert_eq!(c.select(), Some(1));
    assert_eq!(c.thread(1).unwrap().wake(), Wake::TimedOut);
    assert_eq!(c.thread(0).unwrap().wake(), Wake::TimedOut);
    assert_eq!(c.advance_with_events(FOREVER), Err(SsResult::Invalid));
    assert!(c.consistent());
}

#[test]
fn compact_timeout_distinguishes_zero_deadline_from_forever() {
    assert!(core::mem::size_of::<Thread>() <= 16);
    let mut c = CoreState::<5>::new(u32::MAX - 3, 0);
    for (id, ticks) in [(0, 4), (1, FOREVER), (2, 4), (3, 8), (4, FOREVER)] {
        c.start(id, 0, 3, 3).unwrap();
        c.wait(id, 1, ticks).unwrap();
    }
    assert_eq!(c.next_event(), 4);
    assert!(c.advance_with_events(4).unwrap());
    assert_eq!(c.now(), 0);
    assert_eq!(c.select(), Some(0));
    assert_eq!(c.thread(0).unwrap().wake(), Wake::TimedOut);
    assert_eq!(c.thread(2).unwrap().wake(), Wake::TimedOut);
    assert!(c.thread(1).unwrap().waiting_for(1));
    c.wake(3, Wake::Signalled).unwrap();
    assert_eq!(c.next_event(), ss_core::MAX_INTERVAL);
    c.wait(3, 1, FOREVER).unwrap();
    assert!(!c.advance_with_events(ss_core::MAX_INTERVAL).unwrap());
    for id in [1, 4, 3] {
        assert_eq!(c.signal(1), Some(id));
        assert_eq!(c.thread(id).unwrap().wake(), Wake::Signalled);
        assert!(c.consistent());
    }
    assert_eq!(c.signal(1), None);
    assert_eq!(c.wake(3, Wake::Cancelled), Err(SsResult::State));
    assert_eq!(c.current(), Some(0));
    assert!(c.consistent());
}

#[test]
fn single_slot_requeues_without_stale_links_or_lost_slices() {
    let mut c = CoreState::<1>::new(u32::MAX - 1, 2);
    for p in 0..32 {
        c.start(0, 0, p, p).unwrap();
        assert_eq!(c.select(), Some(0));
        c.yield_current();
        assert_eq!(c.select_allowed(0), None);
        assert_eq!(c.select(), Some(0));
        assert!(!c.advance_with_events(1).unwrap());
        assert!(c.advance_with_events(1).unwrap());
        assert_eq!(c.select(), Some(0));
        assert_eq!(c.next_event(), 2);
        assert!(c.consistent());
        c.wait(0, 0, FOREVER).unwrap();
        assert_eq!(c.select(), None);
        assert!(c.consistent());
        c.wake(0, Wake::Cancelled).unwrap();
        c.suspend(0).unwrap();
        c.resume(0).unwrap();
        assert_eq!(c.select(), Some(0));
        c.remove(0).unwrap();
        assert!(c.consistent());
    }
}
