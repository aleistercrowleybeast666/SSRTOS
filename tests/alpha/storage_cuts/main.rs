//! Host-only integration of the unmodified driver manager, media service and STM32 ports.
#![forbid(unsafe_code)]
mod bus;
mod checks;
mod plan;
mod route;
mod waits;
use bus::{Bus, Controller};
use plan::{plan, Plan, Poll};
use route::{at, Route, Slots, DEADLINE, START, WAIT};
use ss_core::{SsResult, Tick};
use ss_driver::media::{Command, Hardware, Phase};
use ss_stm32::{nor, sd};

#[derive(Debug, Clone, Copy, PartialEq)]
enum Cause {
    Cancel,
    Thread,
    Owner,
    Deadline,
    Silent,
    Io,
    Stuck,
}
const CAUSES: [Cause; 7] = [
    Cause::Cancel,
    Cause::Thread,
    Cause::Owner,
    Cause::Deadline,
    Cause::Silent,
    Cause::Io,
    Cause::Stuck,
];
impl Cause {
    fn applies(self, step: &Poll) -> bool {
        match self {
            Self::Silent => step.reply(),
            Self::Io => step.can_error(),
            _ => true,
        }
    }
    fn when(self, index: usize) -> Tick {
        if matches!(self, Self::Silent | Self::Deadline) {
            DEADLINE
        } else {
            at(index).wrapping_add(5)
        }
    }
}

fn terminate<H: Hardware<N>, const N: usize>(
    route: &mut Route<H, N>,
    m: &mut Slots,
    cause: Cause,
    now: Tick,
    isolated: bool,
) {
    let h = route.controller;
    let bus = route.bus.clone();
    let req = route.request;
    let fault = Err(SsResult::Fault);
    bus.begin();
    match cause {
        Cause::Owner => route.service.revoke(m, req.owner, None).unwrap(),
        Cause::Thread => route
            .service
            .revoke(m, req.owner, Some(req.thread))
            .unwrap(),
        Cause::Deadline | Cause::Silent => {
            route.service.tick(m, now - 1);
            assert!(m.active(req.owner));
            route.service.tick(m, now);
            assert!(!m.active(req.owner));
            let expected = if isolated {
                fault
            } else {
                Err(SsResult::Timeout)
            };
            assert_eq!(route.call(m, Phase::Poll, now, false), expected);
        }
        Cause::Cancel | Cause::Stuck => {
            if cause == Cause::Stuck {
                bus.stuck(true);
                bus.set(h.status(), 1 << 5);
            }
            let expected = if isolated { fault } else { Ok(()) };
            assert_eq!(route.call(m, Phase::Cancel, now, false), expected);
        }
        Cause::Io => {
            let (error, reported) = if h == Controller::Nor {
                (1, SsResult::Io)
            } else {
                (4, SsResult::Timeout)
            };
            bus.set(h.status(), error);
            let expected = if isolated { fault } else { Err(reported) };
            assert_eq!(route.call(m, Phase::Poll, now, false), expected);
        }
    }
    bus.reset_verified(h);
    assert!(!m.active(req.owner) && !route.service.pending(req.owner, None));
    // A controller may later look normal. This does not prove the old write completed.
    bus.stuck(false);
    bus.set(bus::Q, (63 << 24) | 1);
    bus.set(h.status(), if h == Controller::Nor { 2 } else { 0x540 });
    let old_ops = bus.count();
    route.service.revoke(m, req.owner, None).unwrap();
    let late = if isolated {
        fault
    } else {
        Err(SsResult::Stale)
    };
    assert_eq!(route.call(m, Phase::Poll, now, false), late);
    assert_eq!(route.call(m, Phase::Cancel, now, false), late);
    if isolated {
        assert_eq!(route.call(m, Phase::Start, now, false), fault);
    }
    assert_eq!(old_ops, bus.count());
    bus.set(h.status(), 0);
}

fn peer<H: Hardware<N>, const N: usize>(
    m: &mut Slots,
    h: Controller,
    make: impl Fn(Bus) -> H,
    now: Tick,
    cut: impl FnOnce(&mut Slots),
) {
    let io = Bus::new();
    let mut second = Route::new(h, io.clone(), make(io.clone()), Command::Read, 1, 2);
    let other = plan(h, Command::Read);
    // Start and advance the peer after the last primary poll and before the cut.
    let time = now.wrapping_sub(1);
    assert_eq!(
        second.call(m, Phase::Start, time.wrapping_sub(4), false),
        WAIT
    );
    second.advance(m, &other.polls[0], time, false);
    let count = io.count();
    assert!(m.active(1) && m.active(2));
    cut(m);
    assert_eq!(count, io.count());
    assert!(m.active(2) && second.service.pending(2, None));
    second.finish(m, &other.polls[1..], time.wrapping_sub(2));
    assert!(!m.active(2));
}

fn retry<H: Hardware<N>, const N: usize>(
    first: &mut Route<H, N>,
    m: &mut Slots,
    make: &impl Fn(Bus) -> H,
    now: Tick,
    isolated: bool,
) {
    let h = first.controller;
    let io = first.bus.clone();
    let ops = io.count();
    // A fresh service must not be able to take the same isolated manager slot.
    let mut other = Route::new(h, io.clone(), make(io.clone()), Command::Read, 0, 3);
    let status = other.call(m, Phase::Start, now, false);
    assert_eq!(io.count(), ops);
    if isolated {
        assert_eq!(status, Err(SsResult::Busy));
        assert!(!m.active(3));
        return;
    }
    assert_eq!(status, WAIT);
    assert!(m.active(3));
    other.finish(m, &plan(h, Command::Read).polls, now);
}
fn begin<H: Hardware<N>, const N: usize>(route: &mut Route<H, N>, m: &mut Slots, warm: bool) {
    if warm {
        // Use another block and a preceding transaction in the opposite direction.
        let saved = route.request;
        let first = route.grant.first;
        route.request.command = if saved.command == Command::Read {
            Command::Program
        } else {
            Command::Read
        };
        route.request.address -= 1;
        route.grant.first -= 1;
        let mut head = plan(route.controller, route.request.command);
        for p in &mut head.polls {
            if let Poll::SdIssue(17 | 24, arg) = p {
                *arg = route.request.address;
            }
        }
        let time = START.wrapping_sub(128);
        assert_eq!(route.call(m, Phase::Start, time, false), WAIT);
        route.finish(m, &head.polls, time);
        route.request = saved;
        route.grant.first = first;
    }
    let ops = route.bus.count();
    assert_eq!(route.call(m, Phase::Start, START, false), WAIT);
    assert_eq!(route.bus.count(), ops);
}

fn trial<H: Hardware<N>, const N: usize>(
    h: Controller,
    cmd: Command,
    make: &impl Fn(Bus) -> H,
    path: &Plan,
    index: usize,
    cause: Cause,
) -> bool {
    let mut m = Slots::new();
    let b = Bus::new();
    let mut route = Route::new(h, b.clone(), make(b.clone()), cmd, 0, 1);
    begin(&mut route, &mut m, path.warm);
    for (i, step) in path.polls[..index].iter().enumerate() {
        route.advance(&mut m, step, at(i), false);
    }
    route.foreign(&mut m, at(index).wrapping_sub(1));
    if cause == Cause::Silent {
        b.set(h.status(), 0);
        for t in [at(index), DEADLINE - 7, DEADLINE - 6] {
            assert_eq!(route.call(&mut m, Phase::Poll, t, false), WAIT);
            assert!(m.active(1));
            b.expect_quiet();
        }
    }
    let isolated = path.unconfirmed.contains(&index) || cause == Cause::Stuck;
    let now = cause.when(index);
    let delta = now.wrapping_sub(at(index));
    assert!((5..=2 * route::HZ).contains(&delta));
    let cut = |slots: &mut Slots| terminate(&mut route, slots, cause, now, isolated);
    if h == Controller::Nor {
        peer(
            &mut m,
            Controller::H743,
            |io| sd::Port::new(sd::Host::H743, io),
            now,
            cut,
        );
    } else {
        peer(&mut m, Controller::Nor, nor::Port::new, now, cut);
    }
    // Do not count a peer response as proof of recovery of this service.
    let after = now.wrapping_add(128);
    if !isolated {
        route.request.command = Command::Read;
        route.request.thread += 1;
        assert_eq!(route.call(&mut m, Phase::Start, after, false), WAIT);
        route.finish(&mut m, &plan(h, Command::Read).polls, after);
    }
    retry(&mut route, &mut m, make, after.wrapping_add(128), isolated);
    isolated
}

fn series<H: Hardware<N>, const N: usize>(
    h: Controller,
    cmd: Command,
    make: impl Fn(Bus) -> H,
    warm: bool,
) {
    let path = if warm {
        plan::warm_sd(cmd)
    } else {
        plan(h, cmd)
    };
    let kind = if warm { "Warm" } else { "" };
    let mut m = Slots::new();
    let io = Bus::new();
    let mut route = Route::new(h, io.clone(), make(io), cmd, 0, 1);
    begin(&mut route, &mut m, path.warm);
    route.finish(&mut m, &path.polls, START);
    println!(
        "normal {h:?} {kind}{cmd:?} {} {} {}",
        path.polls.len(),
        path.unconfirmed.start,
        path.unconfirmed.end
    );
    for cause in CAUSES {
        let mut outcomes = String::new();
        for (index, step) in path.polls.iter().enumerate() {
            let result = if !cause.applies(step) {
                '-'
            } else if trial(h, cmd, &make, &path, index, cause) {
                'I'
            } else {
                'R'
            };
            outcomes.push(result);
        }
        println!("cuts {h:?} {kind}{cmd:?} {cause:?} {outcomes}");
    }
}

fn main() {
    checks::exercise();
    if cfg!(storage_read_only) {
        return;
    }
    waits::exercise();
    for warm in [false, true] {
        for cmd in [Command::Read, Command::Program] {
            series(
                Controller::F407,
                cmd,
                |io| sd::Port::new(sd::Host::F407, io),
                warm,
            );
            series(
                Controller::H743,
                cmd,
                |io| sd::Port::new(sd::Host::H743, io),
                warm,
            );
            if !warm {
                series(Controller::Nor, cmd, nor::Port::new, false);
            }
        }
        if !warm {
            series(Controller::Nor, Command::Erase, nor::Port::new, false);
        }
    }
}
