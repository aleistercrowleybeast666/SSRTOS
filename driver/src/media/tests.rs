use super::*;
const CAP: Capability = Capability {
    owner: 1,
    device: 0,
    rights: READ | WRITE,
    first: 7,
    last: 8,
    exclusive: true,
};
const READ7: Request = Request {
    owner: 1,
    thread: 2,
    device: 0,
    command: Command::Read,
    address: 0x7000,
};
#[derive(Default)]
struct Mock {
    begins: u32,
    aborts: u32,
    busy: bool,
    blocked: bool,
    fail: bool,
}
impl Hardware<32> for Mock {
    fn start(
        &mut self,
        _cmd: Command,
        _address: u32,
        _input: Option<&[u8; 32]>,
        _now: Tick,
        _hz: u32,
    ) -> Ss {
        self.begins += 1;
        if self.fail {
            Err(SsResult::Io)
        } else {
            Ok(())
        }
    }
    fn poll(&mut self, _now: Tick) -> Ss<Option<&[u8; 32]>> {
        if self.fail {
            return Err(SsResult::Io);
        }
        if self.busy {
            Ok(None)
        } else {
            Ok(Some(&[0x42; 32]))
        }
    }
    fn abort(&mut self) -> Ss {
        self.aborts += 1;
        if self.blocked {
            Err(SsResult::Busy)
        } else {
            Ok(())
        }
    }
}
fn op(request: Request, phase: Phase, now: u32) -> Call<'static, 32> {
    Call {
        request,
        phase,
        now,
        writable: true,
        input: if phase == Phase::Start && request.command == Command::Program {
            Some(&[7; 32])
        } else {
            None
        },
    }
}
fn never(_: &[u8; 32]) {
    panic!("unapproved delivery")
}

#[test]
fn exact_units_ranges_opcodes_grants_and_aliases() {
    for code in [0, 4, 255, 0x104, 0x301, 0x10001, u32::MAX] {
        assert_eq!(
            Request::decode(1, 2, 0, code, 0x7000),
            Err(SsResult::Invalid)
        );
    }
    assert_eq!(
        Request::decode(1, 2, 0, 0x201, 0x7000),
        Ok((READ7, Phase::Cancel))
    );
    for a in [0x6fe0, 0x9000, 0x7001, 0x800000, u32::MAX] {
        assert!(Request {
            address: a,
            ..READ7
        }
        .authorize::<32>(&[CAP], true)
        .is_err());
    }
    let erase = Request {
        command: Command::Erase,
        ..READ7
    };
    let write = Request {
        command: Command::Program,
        ..READ7
    };
    assert_eq!(erase.authorize::<32>(&[CAP], false), Err(SsResult::Denied));
    assert_eq!(
        Request {
            address: 0x7020,
            ..erase
        }
        .endpoint::<32>(),
        Err(SsResult::Invalid)
    );
    assert_eq!(erase.endpoint::<512>(), Err(SsResult::Invalid));
    assert_eq!(
        Request {
            address: 8,
            ..write
        }
        .authorize::<512>(&[CAP], true),
        Ok(())
    );
    assert_eq!(
        Request {
            address: 0x8fe0,
            ..write
        }
        .authorize::<32>(&[CAP], true),
        Ok(())
    );
    for g in [
        Capability { owner: 2, ..CAP },
        Capability {
            exclusive: false,
            ..CAP
        },
        Capability {
            rights: READ,
            ..CAP
        },
        Capability {
            rights: WRITE,
            ..CAP
        },
    ] {
        assert_eq!(write.authorize::<32>(&[g], true), Err(SsResult::Denied));
    }
    assert_eq!(
        READ7.authorize::<32>(&[CAP, Capability { owner: 2, ..CAP }], true),
        Err(SsResult::Denied)
    );
}

#[test]
fn no_publish_on_stale_or_revoked_or_expired_request() {
    use Phase::*;
    let mut s = Service::new(Mock::default(), 100);
    let mut m = Manager::<1>::new();
    let t = u32::MAX - 5;
    assert_eq!(
        s.call(&mut m, &[CAP], op(READ7, Start, t), never),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(
        s.call(&mut m, &[CAP], op(READ7, Start, t), never),
        Err(SsResult::Busy)
    );
    for bad in [
        Request { owner: 2, ..READ7 },
        Request { thread: 1, ..READ7 },
        Request {
            address: 0x7020,
            ..READ7
        },
    ] {
        assert!(s.call(&mut m, &[CAP], op(bad, Poll, t), never).is_err());
        assert!(s.call(&mut m, &[CAP], op(bad, Cancel, t), never).is_err());
    }
    s.revoke(&mut m, 1, Some(0)).unwrap();
    assert!(s.pending(1, None));
    s.tick(&mut m, 193);
    assert!(m.active(1));
    s.tick(&mut m, 194);
    assert!(!m.active(1) && s.pending(1, None));
    assert_eq!(
        s.call(&mut m, &[CAP], op(READ7, Poll, 195), never),
        Err(SsResult::Timeout)
    );
    assert_eq!(
        s.call(&mut m, &[CAP], op(READ7, Poll, 195), never),
        Err(SsResult::Stale)
    );
    for n in 0..1000 {
        let t = 200 + n;
        assert_eq!(
            s.call(&mut m, &[CAP], op(READ7, Start, t), never),
            Err(SsResult::WouldBlock)
        );
        s.revoke(&mut m, 1, None).unwrap();
        assert_eq!(
            s.call(&mut m, &[CAP], op(READ7, Poll, t), never),
            Err(SsResult::Stale)
        );
    }
    assert_eq!(s.port.aborts, 1001);
    assert_eq!(
        s.call(&mut m, &[CAP], op(READ7, Start, 2000), never),
        Err(SsResult::WouldBlock)
    );
    let mut delivered = 0;
    s.call(&mut m, &[CAP], op(READ7, Poll, 2001), |b| {
        assert_eq!(b, &[0x42; 32]);
        delivered += 1;
    })
    .unwrap();
    assert_eq!(delivered, 1);
}

#[test]
fn uncertain_pio_never_rearms_or_stops_other_controller() {
    use Phase::*;
    for cause in 0..4 {
        let mut s = Service::new(
            Mock {
                blocked: true,
                ..Mock::default()
            },
            100,
        );
        let mut m = Manager::<2>::new();
        let w = Request {
            command: Command::Program,
            ..READ7
        };
        assert_eq!(
            s.call(&mut m, &[CAP], op(w, Start, 0), never),
            Err(SsResult::WouldBlock)
        );
        let ticket = s.active.unwrap().1;
        match cause {
            0 => s.tick(&mut m, 200),
            1 => s.revoke(&mut m, 1, None).unwrap(),
            2 => assert_eq!(
                s.call(&mut m, &[CAP], op(w, Cancel, 1), never),
                Err(SsResult::Fault)
            ),
            _ => {
                s.port.fail = true;
                assert_eq!(
                    s.call(&mut m, &[CAP], op(w, Poll, 1), never),
                    Err(SsResult::Fault)
                );
            }
        }
        s.port.blocked = false;
        s.revoke(&mut m, 1, None).unwrap();
        assert!(!s.pending(1, None) && !m.active(1));
        assert_eq!(m.finish(ticket, true), Err(SsResult::Stale));
        assert_eq!(m.check_idle(0), Err(SsResult::Busy));
        assert_eq!(
            s.call(&mut m, &[CAP], op(READ7, Start, 300), never),
            Err(SsResult::Fault)
        );
        assert_eq!(m.reserve(2, 2, 0, 300, 5), Err(SsResult::Busy));
        let other = m.reserve(2, 3, 1, 300, 5).unwrap();
        m.finish(other, true).unwrap();
        assert_eq!((s.port.begins, s.port.aborts), (1, 1));
    }
}
