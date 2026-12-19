//! A slow independent reference orders by (effective priority, insertion
//! serial). It contains neither intrusive pointers nor a priority bit scan.
use ss_core::FOREVER;
use ss_kernel::{CoreState, State, Wake, NONE, PRIORITIES};

#[derive(Clone, Copy)]
struct Entry {
    base: u8,
    priority: u8,
    threshold: u8,
    rank: u32,
}

fn reference<const N: usize>(
    prior: Option<u8>,
    rotate: bool,
    slots: &mut [Option<Entry>; N],
    mask: u32,
    serial: u32,
) -> Option<u8> {
    let legal = |id: u8| mask & (1 << id) != 0;
    if let Some(t) = prior.filter(|_| rotate) {
        slots[t as usize].as_mut().unwrap().rank = serial;
    }
    let (t, best) = slots
        .iter()
        .enumerate()
        .filter_map(|(id, s)| s.filter(|_| legal(id as u8)).map(|e| (id as u8, e)))
        .min_by_key(|(_, e)| (e.priority, e.rank))?;
    if let Some(old) = prior.filter(|&id| !rotate && legal(id)) {
        let running = slots[old as usize].unwrap();
        if running.threshold.min(running.priority) <= best.priority {
            return Some(old);
        }
    }
    Some(t)
}

#[test]
fn live_state_transitions_match_sorted_reference() {
    const N: usize = 32;
    let mut core = CoreState::<N>::new(u32::MAX - 20, 0);
    let mut slots: [Option<Entry>; N] = [None; N];
    let mut blocked: [Option<(State, Entry)>; N] = [None; N];
    let mut prior = None;
    let mut seed = 0x7182_3bcdu32;
    let mut random = || {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        seed
    };
    let mut actions = [0usize; 8];
    for serial in 1..=150_000u32 {
        let i = random() as usize % N;
        let id = i as u8;
        match (slots[i], blocked[i]) {
            (None, None) => {
                let base = random() as u8 % 32;
                let threshold = random() as u8 % (base + 1);
                slots[i] = Some(Entry {
                    base,
                    priority: base,
                    threshold,
                    rank: serial * 2,
                });
                core.start(id, id / 4, base, threshold).unwrap();
                actions[0] += 1;
            }
            (None, Some((state, mut saved))) => {
                match state {
                    State::Suspended => {
                        core.resume(id).unwrap();
                        actions[1] += 1;
                    }
                    State::Waiting => {
                        core.wake(id, Wake::Signalled).unwrap();
                        actions[2] += 1;
                    }
                    _ => unreachable!(),
                }
                saved.rank = serial * 2;
                slots[i] = Some(saved);
                blocked[i] = None;
            }
            (Some(e), None) => {
                match random() % 6 {
                    0 => {
                        core.remove(id).unwrap();
                        slots[i] = None;
                        actions[3] += 1;
                    }
                    1 => {
                        core.suspend(id).unwrap();
                        blocked[i] = Some((State::Suspended, slots[i].take().unwrap()));
                        actions[4] += 1;
                    }
                    2 => {
                        core.wait(id, 15, FOREVER).unwrap();
                        blocked[i] = Some((State::Waiting, slots[i].take().unwrap()));
                        actions[5] += 1;
                    }
                    _ => {
                        let next = random() as u8 % (e.base + 1);
                        core.set_effective(id, next).unwrap();
                        if next != e.priority {
                            slots[i] = Some(Entry {
                                priority: next,
                                rank: serial * 2,
                                ..e
                            });
                        }
                        actions[6] += 1;
                    }
                }
                if prior == Some(id) && slots[i].is_none() {
                    prior = None;
                }
            }
            _ => unreachable!(),
        }
        let rotate = random().is_multiple_of(5);
        if rotate {
            core.yield_current();
            actions[7] += 1;
        }
        let mask = match random() % 12 {
            0 => 0,
            1 => u32::MAX,
            2 => 1u32 << (random() % 32),
            _ => random(),
        };
        let expected = reference(prior, rotate, &mut slots, mask, serial * 2 + 1);
        assert_eq!(core.select_allowed(mask), expected, "step {serial}");
        assert!(core.consistent(), "step {serial}");
        let bits = slots
            .iter()
            .flatten()
            .fold(0u32, |a, s| a | (1u32 << s.priority));
        assert_eq!(bits, core.bitmap());
        prior = expected;
    }
    assert!(actions.iter().all(|&n| n > 500));
}

fn priority(k: u32, t: u32) -> u8 {
    match k {
        31 => 31,
        63 => t as u8,
        _ if k.is_multiple_of(4) => ((3 * t + k) % 5) as u8,
        _ => ((19 * t + 3 * k) % 32) as u8,
    }
}

fn allow(k: u32, i: u32) -> u32 {
    if k == 63 && i >= 32 {
        return 1 << (i - 32);
    }
    match i % 8 {
        0 => 0,
        1 => u32::MAX,
        2 | 3 => 1 << ((7 * i + k) % 32),
        _ => k
            .wrapping_mul(1_030_513)
            .wrapping_add(i.wrapping_mul(317_821_793)),
    }
}

#[test]
fn paired_lean_grid() {
    let export = std::env::var_os("SS_READY_TRACE").is_some();
    let mut seen = 0u32;
    let mut outcomes = [0usize; 3];
    for k in 0..64u32 {
        let n = 1 + k % 32;
        for i in 0..64u32 {
            let mut c = CoreState::<PRIORITIES>::new(0, 0);
            let mut slots = [None; PRIORITIES];
            for j in 0..32u32 {
                let t = (j * 13 + k * 7) % 32;
                if t >= n {
                    continue;
                }
                let id = t as u8;
                let base = priority(k, t);
                let threshold = if (t + k).is_multiple_of(3) { 0 } else { base };
                c.start(id, 0, base, threshold).unwrap();
                let priority = if n != 32 && (t + k).is_multiple_of(7) {
                    base / 2
                } else {
                    base
                };
                c.set_effective(id, priority).unwrap();
                match (k + 7 * t) % 9 {
                    4 if n != 32 => c.suspend(id).unwrap(),
                    6 if n != 32 => c.wait(id, 1, FOREVER).unwrap(),
                    _ => {
                        slots[t as usize] = Some(Entry {
                            base,
                            priority,
                            threshold,
                            rank: j,
                        })
                    }
                }
            }
            let before = if i.is_multiple_of(4) {
                None
            } else {
                c.select_allowed(1 << ((5 * i + k) % n))
            };
            let rotate = i % 2 == 1;
            if rotate {
                c.yield_current();
            }
            let mask = allow(k, i);
            let want = reference(before, rotate, &mut slots, mask, 32);
            let got = c.select_allowed(mask);
            assert!(c.consistent());
            assert_eq!(want, got);
            if let Some(id) = got {
                seen |= 1 << id;
                outcomes[if got == before { 1 } else { 2 }] += 1;
            } else {
                outcomes[0] += 1;
            }
            if export {
                println!(
                    "RQ1 {k} {i} {n} {} {mask} {} {} {}",
                    c.bitmap(),
                    before.unwrap_or(NONE),
                    u8::from(rotate),
                    got.unwrap_or(NONE)
                );
            }
        }
    }
    assert_eq!(seen, u32::MAX);
    assert!(outcomes.iter().all(|&n| n > 100));
}
