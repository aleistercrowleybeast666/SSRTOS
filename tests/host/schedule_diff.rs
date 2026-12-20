// Copied to a temporary directory by schedule_diff.py with both revisions.
#![allow(dead_code)]
#[path = "current.rs"]
mod new;
#[path = "original.rs"]
mod old;
fn rand(seed: &mut u32) -> u32 {
    let mut v = *seed;
    v ^= v << 13;
    v ^= v >> 17;
    v ^= v << 5;
    *seed = v;
    v
}
fn compare<const N: usize, const A: usize, const W: usize>(steps: u64, seed: &mut u32) {
    let params: [(u8, u32, u32, u32, u32); N] = std::array::from_fn(|i| {
        let app = (i % A) as u8;
        let replenish = if i % 3 == 1 { 0 } else { 1 + rand(seed) % 68 };
        let budget = if replenish == 0 {
            0
        } else {
            1 + rand(seed) % replenish
        };
        let period = if i % 5 == 2 { 0 } else { 1 + rand(seed) % 210 };
        let due = if period == 0 {
            rand(seed) % 2
        } else {
            rand(seed) % (period + 1)
        };
        (app, budget, replenish, period, due)
    });
    let limits: [(u32, u32); A] = std::array::from_fn(|i| {
        if i % 3 == 1 {
            (0, 0)
        } else {
            let replenish = 1 + rand(seed) % 99;
            (1 + rand(seed) % replenish, replenish)
        }
    });
    let windows: [(u8, u32, u32); W] = std::array::from_fn(|k| {
        (
            (rand(seed) as usize % A) as u8,
            6 * k as u32,
            1 + rand(seed) % 6,
        )
    });
    macro_rules! start {
        ($m:ident) => {{
            let jobs = params.map(|(app, budget, replenish, period, deadline)| $m::Job {
                app,
                limit: $m::Limit { budget, replenish },
                period,
                deadline,
            });
            let apps = limits.map(|(budget, replenish)| $m::Limit { budget, replenish });
            let table = windows.map(|(app, start, length)| $m::Window { app, start, length });
            $m::Schedule::new(
                Box::leak(Box::new(jobs)),
                Box::leak(Box::new(apps)),
                Box::leak(Box::new(table)),
                (6 * W) as u32,
            )
        }};
    }
    let mut a = start!(old);
    let mut b = start!(new);
    for i in 0..N {
        assert_eq!(a.activate(i), b.activate(i));
    }
    macro_rules! event {
        ($e:expr) => {{
            let v = $e;
            (v.thread_exhausted, v.app_exhausted, v.deadlines, v.releases)
        }};
    }
    macro_rules! account {
        ($e:expr) => {{
            let v = $e.unwrap();
            (v.remaining(), v.exhaustions(), v.used())
        }};
    }
    for k in 0..steps {
        let id = rand(seed) as usize % N;
        match rand(seed) % 24 {
            0 => assert_eq!(a.activate(id), b.activate(id)),
            1 => assert_eq!(a.deactivate(id), b.deactivate(id)),
            2..=4 => assert_eq!(a.complete(id), b.complete(id)),
            _ => (),
        }
        let actor = (rand(seed) % 4 != 0).then_some(id);
        assert_eq!(a.window_mask(), b.window_mask());
        assert_eq!(a.eligible(), b.eligible());
        assert_eq!(a.next_event(actor), b.next_event(actor));
        let charged = actor.filter(|i| a.eligible() & (1 << i) != 0);
        let bound = a.next_event(charged);
        assert!(bound > 0);
        let dt = match rand(seed) % 12 {
            0 => 0,
            1 => bound + 1,
            2 => 1 + rand(seed) % bound,
            3 | 4 => bound,
            _ => 1,
        };
        if k % 5 == 0 {
            assert_eq!(
                a.advance(actor, dt).map(|e| event!(e)),
                b.advance(actor, dt).map(|e| event!(e))
            );
        } else {
            let reference = a.advance(charged, dt).map(|e| (charged, event!(e)));
            let got = b.advance_sampled(actor, dt).map(|(i, e)| (i, event!(e)));
            assert_eq!(reference, got);
        }
        assert_eq!(a.phase(), b.phase());
        assert_eq!(a.next_event(None), b.next_event(None));
        for i in 0..N {
            assert_eq!(a.missed(i), b.missed(i));
            assert_eq!(account!(a.account(i)), account!(b.account(i)));
        }
        for i in 0..A {
            assert_eq!(account!(a.total(i)), account!(b.total(i)));
        }
    }
    println!(
        "PASS {} jobs, {} applications, {} windows, {} operations",
        N, A, W, steps
    );
}
fn main() {
    let mut seed = 0xbdc31a5;
    compare::<1, 1, 0>(100_000, &mut seed);
    compare::<2, 2, 2>(100_000, &mut seed);
    compare::<3, 2, 3>(100_000, &mut seed);
    compare::<8, 4, 9>(100_000, &mut seed);
    compare::<10, 7, 11>(100_000, &mut seed);
    compare::<16, 13, 3>(100_000, &mut seed);
    compare::<16, 4, 127>(100_000, &mut seed);
    compare::<32, 32, 128>(100_000, &mut seed);
    compare::<32, 1, 0>(100_000, &mut seed);
    compare::<32, 16, 60>(100_000, &mut seed);
}
