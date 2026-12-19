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
