//! Protocol-specific boundary checks supplementary to the normal-path cuts.
use super::*;
use ss_core::SsResult::{Busy, Fault, Invalid};
use ss_driver::media::Phase::{Poll as Advance, Start};

fn set_lba(route: &mut Route<sd::Port<Bus>, 512>, address: u32) {
    route.request.address = address;
    route.grant.first = address;
    route.grant.last = address;
}

fn capacity(h: Controller, host: sd::Host) {
    // SDHC/SDXC C_SIZE values. Exercise the last LBA of a synthetic 64 GiB
    // card and the largest representable sector. No allocation by card size.
    for size in [0x1_ffffu32, 0x3f_ffff] {
        let mut m = Slots::new();
        let b = Bus::new();
        let mut r = Route::new(
            h,
            b.clone(),
            sd::Port::new(host, b.clone()),
            Command::Read,
            0,
            1,
        );
        let mut path = plan(h, Command::Read);
        let end = (((u64::from(size) + 1) * 1024) - 1) as u32;
        set_lba(&mut r, end);
        path.polls[22] = Poll::SdIssue(17, end);
        begin(&mut r, &mut m, false);
        for (i, p) in path.polls.iter().enumerate() {
            if i == 17 {
                p.apply(h, &b);
                b.set(h.base() + 0x18, (9 << 16) | (size >> 16));
                b.set(h.base() + 0x1c, size << 16);
                assert_eq!(r.call(&mut m, Advance, at(i), false), WAIT);
                b.expect_quiet();
            } else {
                r.advance(&mut m, p, at(i), i + 1 == path.polls.len());
            }
        }
        assert!(!m.active(1));
        if let Some(beyond) = end.checked_add(1) {
            // Let the capability cover the requested block. CSD is the last guard.
            set_lba(&mut r, beyond);
            let t = at(path.polls.len());
            assert_eq!(r.call(&mut m, Start, t, false), Err(Invalid));
            b.reset_verified(h);
            assert!(!m.active(1));
            let mut new = plan(h, Command::Read);
            let next = t.wrapping_add(4);
            assert_eq!(r.call(&mut m, Start, next, false), WAIT);
            for (i, p) in new.polls.drain(..17).enumerate() {
                r.advance(&mut m, &p, next.wrapping_add(4 + 2 * i as u32), false);
            }
            new.polls[0].apply(h, &b);
            b.set(h.base() + 0x18, (9 << 16) | (size >> 16));
            b.set(h.base() + 0x1c, size << 16);
            assert_eq!(
                r.call(&mut m, Advance, next.wrapping_add(38), false),
                Err(Invalid)
            );
            b.reset_verified(h);
            assert!(!m.active(1));
        }
        println!("last {h:?} {end}");
    }
}

fn sd_delays(h: Controller, host: sd::Host) {
    let mut m = Slots::new();
    let b = Bus::new();
    let mut r = Route::new(
        h,
        b.clone(),
        sd::Port::new(host, b.clone()),
        Command::Read,
        0,
        1,
    );
    begin(&mut r, &mut m, false);
    // Guard tick, busy state machines, then BUSYD0 on SDMMC1.
    for (offset, status) in [
        (1, 0),
        (3, 1 << 12),
        (
            4,
            if h == Controller::H743 {
                1 << 20
            } else {
                1 << 11
            },
        ),
    ] {
        b.set(h.status(), status);
        assert_eq!(
            r.call(&mut m, Advance, START.wrapping_add(offset), false),
            WAIT
        );
        b.expect_quiet();
    }
    let mut t = START.wrapping_add(4);
    for cmd in [Command::Read, Command::Program] {
        let path = if cmd == Command::Read {
            plan(h, cmd)
        } else {
            plan::warm_sd(cmd)
        };
        if cmd == Command::Program {
            r.request.command = cmd;
            assert_eq!(r.call(&mut m, Start, t, false), WAIT);
        }
        for (i, p) in path.polls.iter().enumerate() {
            t = t.wrapping_add(2);
            if matches!(p, Poll::SdEnd) {
                if cmd == Command::Program {
                    b.set(h.status(), 1 << 14);
                    assert_eq!(r.call(&mut m, Advance, t, false), WAIT);
                    b.expect_quiet();
                    t = t.wrapping_add(2);
                }
                b.set(h.status(), 0x500 | (1 << 12));
                assert_eq!(r.call(&mut m, Advance, t, false), WAIT);
                b.expect_quiet();
                t = t.wrapping_add(2);
            }
            if matches!(p, Poll::SdReply(41, _)) && h == Controller::F407 {
                p.apply(h, &b);
                b.set(h.status(), 1); // F407 R3 has no CRC
                assert_eq!(r.call(&mut m, Advance, t, false), WAIT);
                b.expect_quiet();
            } else if matches!(p, Poll::SdReceive(15)) {
                p.apply(h, &b);
                b.set(h.status(), b.value(h.status()) | 0x500);
                assert_eq!(r.call(&mut m, Advance, t, false), WAIT);
                b.begin();
            } else {
                r.advance(&mut m, p, t, i + 1 == path.polls.len());
            }
        }
        assert!(!m.active(1));
        t = t.wrapping_add(2);
    }
    println!("delayed {h:?} ok");
}

fn nor_delays() {
    let mut m = Slots::new();
    let h = Controller::Nor;
    let b = Bus::new();
    let mut r = Route::new(h, b.clone(), nor::Port::new(b.clone()), Command::Read, 0, 1);
    begin(&mut r, &mut m, false);
    r.advance(&mut m, &Poll::NorIssue(5, None), at(0), false);
    r.advance(&mut m, &Poll::NorReply(vec![1]), at(1), false);
    b.set(h.status(), 1 << 5);
    assert_eq!(r.call(&mut m, Advance, at(2), false), WAIT);
    b.expect_quiet();
    r.advance(&mut m, &Poll::NorDrain, at(3), false);
    r.finish(&mut m, &plan(h, Command::Read).polls, at(3));
    println!("delayed {h:?} ok");
}

fn reset(h: Controller, host: sd::Host) {
    for hold in [false, true] {
        let mut m = Slots::new();
        let b = Bus::new();
        let make = |io| sd::Port::new(host, io);
        let mut r = Route::new(h, b.clone(), make(b.clone()), Command::Read, 0, 1);
        begin(&mut r, &mut m, false);
        r.advance(&mut m, &Poll::SdIssue(0, 0), at(0), false);
        b.reset_latch(hold);
        assert_eq!(r.call(&mut m, Phase::Cancel, at(1), false), Err(Fault));
        assert!(!m.active(1));
        assert!(b.written(h.base()).is_empty());
        assert!(b.written(h.base() + 4).is_empty());
        assert_eq!(r.call(&mut m, Start, at(2), false), Err(Fault));
        let mut second = Route::new(h, b.clone(), make(b.clone()), Command::Read, 0, 3);
        assert_eq!(second.call(&mut m, Start, at(3), false), Err(Busy));
        println!("latch {h:?} {hold} Fault");
    }
}

pub fn exercise() {
    for (h, host) in [
        (Controller::F407, sd::Host::F407),
        (Controller::H743, sd::Host::H743),
    ] {
        capacity(h, host);
        sd_delays(h, host);
        reset(h, host);
    }
    nor_delays();
}
