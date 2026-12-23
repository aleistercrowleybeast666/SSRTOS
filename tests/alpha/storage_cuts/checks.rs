//! Cross-check service policy against the compiled port. No direct access to driver state.
use super::*;
use ss_driver::media::Service;
use ss_kernel::protection::{READ, WRITE};

fn policy<H: Hardware<N>, const N: usize>(h: Controller, make: impl Fn(Bus) -> H) {
    use Command::*;
    use Phase::*;
    use SsResult::*;
    let mut m = Slots::new();
    let io = Bus::new();
    let mut a = Route::new(h, io.clone(), make(io.clone()), Program, 0, 1);
    let request = a.request;
    for rights in [0, READ, WRITE, READ | WRITE | 128] {
        a.grant.rights = rights;
        assert_eq!(a.call(&mut m, Start, START, false), Err(Denied));
    }
    a.grant.rights = READ | WRITE;
    a.grant.exclusive = false;
    assert_eq!(a.call(&mut m, Start, START, false), Err(Denied));
    a.grant.exclusive = true;
    assert_eq!(
        a.checked(&mut m, Start, START, false, false, true),
        Err(Denied)
    );
    assert_eq!(
        a.checked(&mut m, Start, START, false, true, false),
        Err(Invalid)
    );
    a.request.command = Read;
    assert_eq!(
        a.checked(&mut m, Start, START, false, true, true),
        Err(Invalid)
    );
    a.request.command = Erase;
    if h == Controller::Nor {
        assert_eq!(
            a.checked(&mut m, Start, START, false, false, false),
            Err(Denied)
        );
        for address in [request.address + 32, 8 * 1024 * 1024] {
            a.request.address = address;
            assert_eq!(a.call(&mut m, Start, START, false), Err(Invalid));
        }
    } else {
        assert_eq!(a.call(&mut m, Start, START, false), Err(Invalid));
    }
    a.request = request;
    for rate in [99, 10001] {
        a.service = Service::new(make(io.clone()), rate);
        assert_eq!(a.call(&mut m, Start, START, false), Err(Invalid));
    }
    assert!(!m.active(1));
    assert_eq!(io.count(), 0);
    a.service = Service::new(make(io.clone()), route::HZ);
    if cfg!(storage_read_only) {
        // Even an erroneous writable flag and broad grant cannot restore a removed opcode.
        let expected = if h == Controller::Nor {
            Denied
        } else {
            Unsupported
        };
        for cmd in [Program, Erase] {
            if cmd == Erase && h != Controller::Nor {
                continue;
            }
            a.request.command = cmd;
            io.begin();
            assert_eq!(a.call(&mut m, Start, START, false), Err(expected));
            assert!(!m.active(1) && !a.service.pending(1, None));
            io.reset_verified(h);
            println!("removed {h:?} {cmd:?} {expected:?}");
        }
    }
    // A failed start must not poison later authorized reads.
    a.request.command = Read;
    a.grant.rights = READ;
    a.writable = false;
    assert_eq!(a.checked(&mut m, Start, START, false, false, false), WAIT);
    a.finish(&mut m, &plan(h, Read).polls, START);
    println!("grants {h:?} ok");
}

fn expired(h: Controller, host: sd::Host) {
    use Phase::*;
    use SsResult::*;
    for cancel in [false, true] {
        let mut m = Slots::new();
        let io = Bus::new();
        let mut a = Route::new(h, io.clone(), sd::Port::new(host, io), Command::Read, 0, 1);
        begin(&mut a, &mut m, false);
        a.service.tick(&mut m, DEADLINE);
        assert!(!m.active(1) && a.service.pending(1, Some(4)));
        a.service.revoke(&mut m, 1, Some(5)).unwrap();
        assert!(a.service.pending(1, None));
        if cancel {
            assert_eq!(a.call(&mut m, Cancel, DEADLINE, false), Result::Ok(()));
        } else {
            a.service.revoke(&mut m, 1, None).unwrap();
        }
        assert!(!a.service.pending(1, None));
        assert_eq!(a.call(&mut m, Poll, DEADLINE, false), Err(Stale));
    }
    println!("expired {h:?} 2");
}

// A bad response must not publish data. Check the observable result, the controller
// reset or abort, then attempt to reuse the same slot with a new owner.
fn anomaly<H: Hardware<N>, const N: usize>(
    h: Controller,
    make: impl Fn(Bus) -> H,
    cmd: Command,
    path: Plan,
    index: usize,
    expected: SsResult,
    inject: impl FnOnce(&Bus),
) {
    let mut m = Slots::new();
    let b = Bus::new();
    let mut r = Route::new(h, b.clone(), make(b.clone()), cmd, 0, 1);
    begin(&mut r, &mut m, false);
    for (i, step) in path.polls[..index].iter().enumerate() {
        r.advance(&mut m, step, at(i), false);
    }
    b.begin();
    inject(&b);
    let now = at(index);
    assert_eq!(
        r.call(&mut m, Phase::Poll, now, false),
        Err(expected),
        "{h:?}/{cmd:?}/{index}"
    );
    b.reset_verified(h);
    assert!(!m.active(1) && !r.service.pending(1, None));
    let isolated = expected == SsResult::Fault;
    let late = if isolated {
        SsResult::Fault
    } else {
        SsResult::Stale
    };
    assert_eq!(r.call(&mut m, Phase::Poll, now, false), Err(late));
    b.set(h.status(), 0);
    retry(&mut r, &mut m, &make, now.wrapping_add(2), isolated);
}

fn sd_replies(h: Controller, host: sd::Host) {
    use Command::*;
    use SsResult::*;
    const STA: u32 = 0x34;
    const RESP: u32 = 0x14;
    let fifo = if h == Controller::F407 {
        1 << 21
    } else {
        1 << 15
    };
    for (name, cmd, i, reg, value, expected) in [
        ("crc", Read, 3, STA, 1, Io),
        ("cmd", Read, 3, 0x10, 9, Io),
        ("echo", Read, 3, RESP, 0x1ab, Unsupported),
        ("app", Read, 5, RESP, 0, Io),
        ("voltage", Read, 11, RESP, 0xc000_0000, Unsupported),
        ("capacity", Read, 11, RESP, 0x80ff_8000, Unsupported),
        ("switch", Read, 11, RESP, 0xc1ff_8000, Unsupported),
        ("rca_error", Read, 15, RESP, 0x12000, Io),
        ("no_rca", Read, 15, RESP, 0, Io),
        ("csd_version", Read, 17, RESP, 0, Unsupported),
        ("csd_length", Read, 17, 0x18, 8 << 16, Unsupported),
        ("csd_size", Read, 17, 0x1c, 0x100f_0000, Unsupported),
        ("locked", Read, 21, RESP, 1 << 25, Io),
        ("bad_state", Read, 21, RESP, 0, Io),
        ("data_crc", Read, 24, STA, 2, Io),
        ("short", Read, 24, STA, 0x500, Io),
        ("long", Read, 40, STA, fifo, Overflow),
        ("remaining", Read, 40, 0x30, 4, Io),
        ("program_nack", Program, 23, RESP, 1 << 25, Fault),
        ("early_end", Program, 24, STA, 0x500, Fault),
        ("status_error", Program, 44, RESP, 1 << 25, Fault),
        (
            "host_end",
            Read,
            40,
            STA,
            if h == Controller::F407 {
                0x100
            } else {
                1 << 11
            },
            Io,
        ),
    ] {
        anomaly(
            h,
            |io| sd::Port::new(host, io),
            cmd,
            plan(h, cmd),
            i,
            expected,
            |b| {
                match i {
                    3 | 5 | 11 | 15 | 17 | 21 | 23 | 40 | 44 => plan(h, cmd).polls[i].apply(h, b),
                    24 => {}
                    _ => unreachable!(),
                }
                b.set(h.base() + reg, value);
            },
        );
        println!("edge {h:?} {name} {expected:?}");
    }
}

fn nor_replies() {
    use Command::*;
    use SsResult::*;
    let h = Controller::Nor;
    // Change the final byte transferred in the indicated Wait state.
    for (name, cmd, i, value, expected) in [
        ("wel", Read, 1, 2, Fault),
        ("identity", Read, 4, 0x18, Unsupported),
        ("block_protect", Program, 1, 4, Denied),
        ("complement", Program, 7, 0x40, Denied),
        ("not_blank", Program, 10, 0, Full),
        ("missing_wel", Program, 16, 0, Fault),
        ("wel_after", Program, 25, 2, Fault),
        ("verify", Program, 28, 0, Io),
        ("erase_first", Erase, 25, 0, Io),
        ("erase_last", Erase, 406, 0, Io),
    ] {
        let mut p = plan(h, cmd);
        let Poll::NorReply(bytes) = &mut p.polls[i] else {
            panic!("not a reply")
        };
        *bytes.last_mut().unwrap() = value;
        anomaly(h, nor::Port::new, cmd, p, i + 1, expected, |b| {
            b.set(h.status(), 2)
        });
        println!("edge {h:?} {name} {expected:?}");
    }
    for (name, reg, value, i, expected) in [
        ("short_id", 8, 2 | (2 << 8), 4, Io),
        ("ctrl", 0, 0, 0, Fault),
        ("geometry", 4, 0, 0, Fault),
        ("not_ready", 8, 1 << 5, 0, Busy),
    ] {
        anomaly(h, nor::Port::new, Read, plan(h, Read), i, expected, |b| {
            b.set(bus::Q + reg, value)
        });
        println!("edge {h:?} {name} {expected:?}");
    }
}

pub fn exercise() {
    for (h, host) in [
        (Controller::F407, sd::Host::F407),
        (Controller::H743, sd::Host::H743),
    ] {
        policy(h, |io| sd::Port::new(host, io));
        if !cfg!(storage_read_only) {
            expired(h, host);
            sd_replies(h, host);
        }
    }
    policy(Controller::Nor, nor::Port::new);
    if !cfg!(storage_read_only) {
        nor_replies();
    }
}
