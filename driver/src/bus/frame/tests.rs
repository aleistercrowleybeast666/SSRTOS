use super::*;
use crate::{DMA, READ, WRITE};

const WRITE_OP: Transfer = Transfer {
    bus: Bus::Uart,
    owner: 1,
    thread: 2,
    device: 0,
    endpoint: 0,
    receive: 130,
    timeout: 10,
};
const ACCESS: Capability = Capability {
    owner: 1,
    device: 0,
    first: 0,
    last: 0,
    rights: READ | WRITE | DMA,
    exclusive: true,
};
#[derive(Default)]
struct Mock {
    size: usize,
    loaded: usize,
    sent: usize,
    response: usize,
    long: bool,
    stuck: bool,
    fail: bool,
    prefix: bool,
    armed: bool,
    opens: u32,
    aborts: u32,
}
impl Port for Mock {
    fn dma_for(&self, _: Id) -> bool {
        true
    }
    fn idle_prefix(&self) -> bool {
        self.prefix
    }
    fn framed(&self) -> bool {
        self.long
    }
    fn start(&mut self, _: Transfer, _: &[u8]) -> Ss {
        Ok(())
    }
    fn step(&mut self) -> Ss<Option<&[u8]>> {
        Ok(Some(&[]))
    }
    fn abort(&mut self) -> Ss {
        self.aborts += 1;
        if self.stuck {
            return Err(SsResult::Fault);
        }
        self.long = false;
        self.armed = false;
        Ok(())
    }
}
impl FramePort for Mock {
    fn limit(&self, _: Id) -> usize {
        LIMIT
    }
    fn open(&mut self, op: Transfer, tx: usize) -> Ss {
        self.opens += 1;
        self.long = true;
        self.sent = 0;
        self.response = op.receive;
        self.loaded = 0;
        self.size = tx;
        self.armed = tx == 0;
        if self.fail && self.armed {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    fn put(&mut self, offset: usize, bytes: &[u8]) -> Ss {
        if self.loaded != offset || offset + bytes.len() > self.size {
            return Err(SsResult::Invalid);
        }
        self.loaded += bytes.len();
        self.armed = self.loaded == self.size;
        if self.fail && self.armed {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    fn take(&mut self) -> Ss<Option<Fragment>> {
        if !self.armed {
            return Ok(None);
        }
        let part = Fragment {
            total: self.response,
            offset: self.sent,
            bytes: [0; CAPACITY],
        };
        self.sent += part.size();
        if part.last() {
            self.armed = false;
            self.long = false;
        }
        Ok(Some(part))
    }
}
type S = Service<Mock>;
fn run(s: &mut S, m: &mut Manager<1>, tx: usize, now: Tick) -> Transaction {
    let generation = s.start_frame(m, &[ACCESS], WRITE_OP, tx, now).unwrap();
    Transaction {
        owner: 1,
        thread: 2,
        device: 0,
        generation,
    }
}

#[test]
fn legacy_limits_unchanged_and_frame_authorization_precedes_allocation() {
    let mut m = Manager::<1>::new();
    let mut s = Service::new(Mock::default(), 20);
    assert_eq!(
        s.start(&mut m, &[ACCESS], WRITE_OP, &[], 0),
        Err(SsResult::Invalid)
    );
    for bit in [READ, WRITE, DMA] {
        let g = Capability {
            rights: ACCESS.rights & !bit,
            ..ACCESS
        };
        assert_eq!(
            s.start_frame(&mut m, &[g], WRITE_OP, 130, 0),
            Err(SsResult::Denied)
        );
    }
    for op in [
        Transfer {
            receive: LIMIT + 1,
            ..WRITE_OP
        },
        Transfer {
            timeout: 0,
            ..WRITE_OP
        },
        Transfer {
            timeout: 21,
            ..WRITE_OP
        },
    ] {
        assert_eq!(
            s.start_frame(&mut m, &[ACCESS], op, 1, 0),
            Err(SsResult::Invalid)
        );
    }
    assert_eq!(
        s.start_frame(&mut m, &[ACCESS], WRITE_OP, usize::MAX, 0),
        Err(SsResult::Invalid)
    );
    assert_eq!(s.port.opens, 0);
    let t = run(&mut s, &mut m, LIMIT, 0);
    assert_eq!(s.poll(&mut m, t, 1, |_| panic!()), Err(SsResult::Invalid));
    assert_eq!(
        s.read_frame(&mut m, t, 1, |_| panic!()),
        Err(SsResult::WouldBlock)
    );
    s.cancel(&mut m, t).unwrap();
    let op = Transfer {
        receive: 0,
        ..WRITE_OP
    };
    let n = s.start(&mut m, &[ACCESS], op, &[1], 1).unwrap();
    let t = Transaction { generation: n, ..t };
    assert_eq!(
        s.read_frame(&mut m, t, 2, |_| panic!()),
        Err(SsResult::Invalid)
    );
    s.poll(&mut m, t, 2, |v| assert!(v.is_empty())).unwrap();
}

#[test]
fn deadline_covers_upload_drain_and_rollover() {
    for phase in 0..3 {
        let mut m = Manager::<1>::new();
        let mut s = Service::new(Mock::default(), 20);
        let t = run(&mut s, &mut m, 64, u32::MAX - 4);
        s.write_frame(&mut m, t, 2, 0, &[1; 16]).unwrap();
        assert!(!s.port.armed);
        if phase > 0 {
            s.write_frame(&mut m, t, 3, 16, &[2; 48]).unwrap();
        }
        if phase > 1 {
            s.read_frame(&mut m, t, 4, |p| assert_eq!(p.size(), 64))
                .unwrap();
        }
        s.tick(&mut m, 5);
        assert_eq!(s.port.aborts, 1);
        assert_eq!(
            s.write_frame(&mut m, t, 6, 0, &[0; 32]),
            Err(SsResult::Timeout)
        );
        assert_eq!(
            s.read_frame(&mut m, t, 6, |_| panic!()),
            Err(SsResult::Stale)
        );
        let next = run(&mut s, &mut m, 0, 6);
        assert_ne!(t, next);
        assert_eq!(s.cancel(&mut m, t), Err(SsResult::Stale));
        s.revoke(&mut m, 1, None).unwrap();
        assert!(!s.pending(1, None));
    }
}

#[test]
fn one_device_and_thread_own_every_chunk() {
    let mut m = Manager::<1>::new();
    let mut s = Service::new(Mock::default(), 20);
    let t = run(&mut s, &mut m, 130, 0);
    for bad in [
        Transaction { owner: 2, ..t },
        Transaction { thread: 3, ..t },
        Transaction { device: 1, ..t },
        Transaction {
            generation: t.generation + 1,
            ..t
        },
    ] {
        assert_eq!(s.write_frame(&mut m, bad, 1, 0, &[1]), Err(SsResult::Stale));
    }
    for (i, chunk) in [4; 130].chunks(CAPACITY).enumerate() {
        s.write_frame(&mut m, t, 1, i * CAPACITY, chunk).unwrap();
    }
    for expected in [(0, 64), (64, 64), (128, 2)] {
        assert_eq!(
            s.start_frame(&mut m, &[ACCESS], WRITE_OP, 1, 2),
            Err(SsResult::Busy)
        );
        s.read_frame(&mut m, t, 2, |p| assert_eq!((p.offset, p.size()), expected))
            .unwrap();
    }
    assert_eq!(
        s.read_frame(&mut m, t, 3, |_| panic!()),
        Err(SsResult::Stale)
    );
}

#[test]
fn upload_error_and_unconfirmed_stop_do_not_rearm_an_old_transfer() {
    let mut m = Manager::<1>::new();
    let mut s = Service::new(Mock::default(), 20);
    for (off, b) in [(usize::MAX, 1), (0, 0), (1, 1), (0, 65)] {
        let t = run(&mut s, &mut m, 64, 0);
        assert_eq!(
            s.write_frame(&mut m, t, 0, off, &[0; 65][..b]),
            Err(SsResult::Invalid)
        );
        assert_eq!(s.cancel(&mut m, t), Err(SsResult::Stale));
    }
    s.port.fail = true;
    assert_eq!(
        s.start_frame(&mut m, &[ACCESS], WRITE_OP, 0, 0),
        Err(SsResult::Io)
    );
    let t = run(&mut s, &mut m, 16, 0);
    s.port.stuck = true;
    assert_eq!(
        s.write_frame(&mut m, t, 0, 0, &[1; 16]),
        Err(SsResult::Busy)
    );
    assert_eq!(
        s.read_frame(&mut m, t, 0, |_| panic!()),
        Err(SsResult::Fault)
    );
    assert_eq!(
        s.start_frame(&mut m, &[ACCESS], WRITE_OP, 1, 0),
        Err(SsResult::Busy)
    );
    s.port.stuck = false;
    s.revoke(&mut m, 1, None).unwrap();
    assert!(!s.pending(1, None));
}

#[test]
fn early_receive_requires_idle_and_nonempty_data() {
    for (prefix, n) in [(false, 129), (true, 0), (true, 131), (true, 1), (true, 65)] {
        let mut m = Manager::<1>::new();
        let mut s = Service::new(
            Mock {
                prefix,
                ..Default::default()
            },
            20,
        );
        let t = run(&mut s, &mut m, 0, 0);
        s.port.response = n;
        let mut seen = 0;
        let result = s.read_frame(&mut m, t, 1, |p| seen = p.size());
        if prefix && (1..130).contains(&n) {
            assert_eq!(result, Ok(()));
            assert_eq!(seen, n.min(CAPACITY));
        } else {
            assert_eq!(result, Err(SsResult::Io));
            assert_eq!(seen, 0);
        }
    }
}
