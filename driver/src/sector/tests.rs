use super::*;
use ss_kernel::protection::{READ, WRITE};
const GRANT: Capability = Capability {
    owner: 3,
    device: 1,
    rights: READ,
    first: 5,
    last: 9,
    exclusive: true,
};
const OP: Read = Read {
    owner: 3,
    thread: 0,
    device: 1,
    lba: 6,
};
struct Model {
    started: usize,
    stopped: usize,
    polls: usize,
    fail: bool,
    locked: bool,
}
impl Hardware for Model {
    fn start(&mut self, lba: u32, _: Tick, rate: u32) -> Ss {
        assert!((5..=9).contains(&lba));
        assert_eq!(rate, 500);
        self.started += 1;
        Ok(())
    }
    fn poll(&mut self, _: Tick) -> Ss<Option<&[u8; 512]>> {
        self.polls += 1;
        if self.fail {
            return Err(SsResult::Io);
        }
        Ok(self.polls.is_multiple_of(2).then_some(&[0x31; 512]))
    }
    fn abort(&mut self) -> Ss {
        self.stopped += 1;
        if self.locked {
            Err(SsResult::Busy)
        } else {
            Ok(())
        }
    }
}
fn service() -> Service<Model, 2> {
    Service::new(
        Model {
            started: 0,
            stopped: 0,
            polls: 0,
            fail: false,
            locked: false,
        },
        500,
    )
}
fn none(_: &[u8; 512]) {
    panic!("premature publication")
}
#[test]
fn grants_device_owner_exclusive_mode_and_endpoint() {
    let mut m = Manager::<2>::new();
    let mut s = service();
    for op in [
        Read { owner: 2, ..OP },
        Read { device: 0, ..OP },
        Read { lba: 4, ..OP },
        Read { lba: 10, ..OP },
    ] {
        assert_eq!(s.read(&mut m, &[GRANT], op, 0, none), Err(SsResult::Denied));
    }
    for grant in [
        Capability {
            exclusive: false,
            ..GRANT
        },
        Capability {
            rights: READ | WRITE,
            ..GRANT
        },
    ] {
        assert_eq!(s.read(&mut m, &[grant], OP, 0, none), Err(SsResult::Denied));
    }
    assert_eq!(
        s.read(&mut m, &[GRANT], Read { thread: 2, ..OP }, 0, none),
        Err(SsResult::Invalid)
    );
    assert_eq!(
        m.check_transfer(&[GRANT], 3, OP.request()),
        Err(SsResult::Invalid)
    );
    assert_eq!(s.hardware.started, 0);
    assert!(!m.active(3));
}
#[test]
fn only_owner_completes_and_only_once() {
    let mut m = Manager::<2>::new();
    let mut s = service();
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 0, none),
        Err(SsResult::WouldBlock)
    );
    let ticket = s.active.unwrap().1;
    assert_eq!(
        s.read(&mut m, &[GRANT], Read { lba: 9, ..OP }, 1, none),
        Err(SsResult::Busy)
    );
    assert_eq!(
        s.read(&mut m, &[GRANT], Read { thread: 1, ..OP }, 1, none),
        Err(SsResult::Busy)
    );
    assert_eq!(s.read(&mut m, &[], OP, 1, none), Err(SsResult::Denied));
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 2, none),
        Err(SsResult::WouldBlock)
    );
    let mut out = [0; 512];
    s.read(&mut m, &[GRANT], OP, 3, |bytes| out.copy_from_slice(bytes))
        .unwrap();
    assert_eq!(out, [0x31; 512]);
    assert!(!m.active(3));
    assert_eq!(m.finish(ticket, true), Err(SsResult::Stale));
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 4, none),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(s.hardware.started, 2);
}
#[test]
fn abandon_reclaims_at_deadline_across_wrap_and_delivers_once() {
    let mut s = service();
    let mut m = Manager::<2>::new();
    let other = Read { thread: 1, ..OP };
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, u32::MAX - 10, none),
        Err(SsResult::WouldBlock)
    );
    s.tick(&mut m, 988);
    assert!(m.active(3));
    s.tick(&mut m, 989);
    assert!(!m.active(3));
    assert_eq!(
        s.read(&mut m, &[GRANT], other, 990, none),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 991, none),
        Err(SsResult::Timeout)
    );
    assert_eq!(s.read(&mut m, &[GRANT], OP, 992, none), Err(SsResult::Busy));
    s.cancel(&mut m, 3, Some(0)).unwrap();
    assert!(m.active(3));
    s.cancel(&mut m, 3, None).unwrap();
    assert!(!m.active(3));
    assert_eq!(s.hardware.stopped, 2);
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 1000, none),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 2000, none),
        Err(SsResult::Timeout)
    );
}
#[test]
fn failed_reset_quarantines_until_lifecycle_recovery() {
    let mut s = service();
    let mut m = Manager::<2>::new();
    s.hardware.fail = true;
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 0, none),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(s.read(&mut m, &[GRANT], OP, 1, none), Err(SsResult::Io));
    assert!(!m.active(3));
    s.hardware.locked = true;
    assert_eq!(
        s.read(&mut m, &[GRANT], OP, 2, none),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(s.read(&mut m, &[GRANT], OP, 3, none), Err(SsResult::Busy));
    assert_eq!(s.read(&mut m, &[GRANT], OP, 4, none), Err(SsResult::Fault));
    assert_eq!(s.cancel(&mut m, 3, None), Err(SsResult::Busy));
    assert!(m.active(3));
    s.hardware.locked = false;
    s.cancel(&mut m, 3, None).unwrap();
    assert!(!m.active(3));
}
