use super::*;

struct Model {
    channel: [Sample; 3],
    queue: u8,
    aborts: u8,
    isolated: bool,
    off: bool,
    fail_stop: bool,
    last: Frame,
    accepts: u8,
}
impl Model {
    fn new() -> Self {
        Self {
            channel: [Sample::Pending; 3],
            queue: 0,
            aborts: 0,
            isolated: false,
            off: false,
            fail_stop: false,
            last: Frame::EMPTY,
            accepts: 0,
        }
    }
}
impl TxPort for Model {
    fn submit(&mut self, frame: &Frame, taken: u8) -> Ss<u8> {
        if taken & (1 << self.queue) != 0 {
            return Err(SsResult::WouldBlock);
        }
        self.last = *frame;
        let n = self.queue;
        self.queue = (self.queue + 1) % 3;
        self.channel[n as usize] = Sample::Pending;
        self.accepts += 1;
        Ok(n)
    }
    fn sample(&mut self, index: u8) -> Sample {
        self.channel[index as usize]
    }
    fn abort(&mut self, mask: u8) {
        self.aborts |= mask
    }
    fn bus_off(&mut self) -> bool {
        self.off
    }
    fn retire(&mut self) -> Ss {
        if self.fail_stop {
            Err(SsResult::Timeout)
        } else {
            Ok(())
        }
    }
    fn isolate(&mut self) {
        self.isolated = true
    }
}
const JOB: Request = Request {
    thread: 2,
    now: 0,
    interval: 10,
    retries: 0,
    detached: false,
};
#[test]
fn wire_id_length_and_flags() {
    for key in [0, 0x7ff, EXTENDED, EXTENDED | 0x1fff_ffff] {
        for n in 0..=65 {
            for flags in 0..=8 {
                let f = Frame {
                    id: key,
                    length: n,
                    flags,
                    ..Frame::EMPTY
                };
                assert_eq!(f.dlc(false, false).is_ok(), n <= 8 && flags == 0);
                assert_eq!(
                    f.dlc(true, true).is_ok(),
                    (n <= 8 && flags == 0) || (matches!(flags, 1 | 3) && DLC.contains(&n))
                );
                assert_eq!(
                    f.dlc(true, false).is_ok(),
                    (n <= 8 && flags == 0) || (flags == 1 && DLC.contains(&n))
                );
            }
        }
    }
    for id in [0x800, 0x1fff_ffff, 0xa000_0000, u32::MAX] {
        assert!(Frame { id, ..Frame::EMPTY }.dlc(true, true).is_err())
    }
}
#[test]
fn terminal_read_is_once_only_and_cannot_steal_a_ticket() {
    let (mut io, mut tx) = (Model::new(), Engine::<0>::new());
    for i in 1..4 {
        assert_eq!(tx.submit(&mut io, JOB, &Frame::EMPTY), Ok(i));
    }
    assert_eq!(
        tx.submit(&mut io, JOB, &Frame::EMPTY),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(tx.status(3, 1), Err(SsResult::Stale));
    assert_eq!(tx.status(2, 2), Ok([0, 1, 1, 0]));
    io.channel = [Sample::Sent, Sample::Arbitration, Sample::Error];
    tx.tick(&mut io, 1);
    for token in 1..4 {
        assert_eq!(tx.status(2, token), Ok([token, 1, token - 1, 0]));
        assert_eq!(tx.status(2, token), Err(SsResult::Stale));
    }
    tx.sequence = u32::MAX;
    assert_eq!(
        tx.submit(&mut io, JOB, &Frame::EMPTY),
        Err(SsResult::Exhausted)
    );
}
#[test]
fn retries_retain_original_frame_and_advance_only_with_time() {
    let (mut io, mut tx) = (Model::new(), Engine::<3>::new());
    let mut frame = Frame {
        id: 3,
        length: 1,
        ..Frame::EMPTY
    };
    frame.data[0] = 100;
    let token = tx
        .submit(&mut io, Request { retries: 2, ..JOB }, &frame)
        .unwrap();
    frame.data[0] = 42;
    for i in 0..3 {
        io.channel[i] = Sample::Indeterminate;
        tx.tick(&mut io, i as u32);
        tx.tick(&mut io, i as u32);
        assert_eq!(io.accepts, i as u8 + 1);
        if i < 2 {
            assert_eq!(tx.status(2, token).unwrap()[0], 10);
            tx.tick(&mut io, i as u32 + 1);
            assert_ne!(io.last, frame);
            assert_eq!(io.last.data[0], 100);
        }
    }
    assert_eq!(tx.status(2, token), Ok([7, 3, 2, 0]));
    assert!(core::mem::size_of::<Engine<3>>() >= core::mem::size_of::<Engine<0>>() + 3 * 72);
}
#[test]
fn bounded_retry_never_submits_at_expiry_or_after_cancel() {
    for cancel in [false, true] {
        let (mut io, mut tx) = (Model::new(), Engine::<3>::new());
        let token = tx
            .submit(&mut io, Request { retries: 4, ..JOB }, &Frame::EMPTY)
            .unwrap();
        io.channel[0] = Sample::Arbitration;
        tx.tick(&mut io, 9);
        if cancel {
            tx.cancel(&mut io, 2, token, 9).unwrap();
        }
        tx.tick(&mut io, 10);
        assert_eq!(io.accepts, 1);
        assert_eq!(tx.status(2, token).unwrap()[0], if cancel { 4 } else { 5 });
    }
}
#[test]
fn deadline_wrap_and_transmission_despite_cancellation() {
    for sent in [false, true] {
        let (mut io, mut tx) = (Model::new(), Engine::<0>::new());
        let id = tx
            .submit(
                &mut io,
                Request {
                    now: u32::MAX - 4,
                    ..JOB
                },
                &Frame::EMPTY,
            )
            .unwrap();
        tx.tick(&mut io, 4);
        assert_eq!(io.aborts, 0);
        tx.tick(&mut io, 5);
        assert_eq!(io.aborts, 1);
        assert_eq!(tx.status(2, id), Ok([8, 1, 0, 5]));
        io.channel[0] = if sent {
            Sample::Sent
        } else {
            Sample::Cancelled
        };
        tx.tick(&mut io, 6);
        assert_eq!(tx.status(2, id), Ok([if sent { 1 } else { 5 }, 1, 0, 5]));
    }
}
#[test]
fn failed_abort_never_regrants_or_claims_success() {
    let (mut io, mut tx) = (Model::new(), Engine::<0>::new());
    let id = tx.submit(&mut io, JOB, &Frame::EMPTY).unwrap();
    tx.cancel(&mut io, 2, id, 1).unwrap();
    tx.tick(&mut io, 3);
    assert!(tx.isolated() && io.isolated && tx.pending(None));
    assert_eq!(tx.status(2, id), Ok([9, 1, 0, 4]));
    assert_eq!(tx.revoke(&mut io, None), Err(SsResult::State));
    assert_eq!(tx.submit(&mut io, JOB, &Frame::EMPTY), Err(SsResult::State));
    assert_eq!(tx.arm(Ok(())), Err(SsResult::State));
}
#[test]
fn bus_off_forecloses_retries_and_retire_is_confirmed() {
    let (mut io, mut tx) = (Model::new(), Engine::<3>::new());
    let id = tx
        .submit(&mut io, Request { retries: 3, ..JOB }, &Frame::EMPTY)
        .unwrap();
    io.off = true;
    tx.tick(&mut io, 1);
    assert_eq!(io.aborts, 1);
    io.channel[0] = Sample::Cancelled;
    tx.tick(&mut io, 2);
    assert_eq!(tx.status(2, id), Ok([6, 1, 0, 6]));
    assert_eq!(tx.submit(&mut io, JOB, &Frame::EMPTY), Err(SsResult::Io));
    io.off = false;
    tx.revoke(&mut io, None).unwrap();
    tx.arm(Ok(())).unwrap();
    assert_eq!(tx.submit(&mut io, JOB, &Frame::EMPTY), Ok(id + 1));
    io.fail_stop = true;
    assert_eq!(tx.revoke(&mut io, None), Err(SsResult::Timeout));
    assert!(io.isolated);
}
#[test]
fn detached_and_thread_revoke_do_not_drop_sibling_status() {
    let (mut io, mut tx) = (Model::new(), Engine::<0>::new());
    tx.submit(
        &mut io,
        Request {
            detached: true,
            ..JOB
        },
        &Frame::EMPTY,
    )
    .unwrap();
    tx.submit(&mut io, Request { thread: 1, ..JOB }, &Frame::EMPTY)
        .unwrap();
    io.channel[0] = Sample::Sent;
    assert_eq!(tx.status(2, 1), Err(SsResult::Stale));
    tx.revoke(&mut io, Some(2)).unwrap();
    assert_eq!(io.aborts, 1);
    assert!(tx.pending(Some(1)) && !tx.pending(Some(2)));
    tx.revoke(&mut io, None).unwrap();
    tx.arm(Ok(())).unwrap();
    assert_eq!(tx.status(1, 2), Err(SsResult::Stale));
    let id = tx.submit(&mut io, JOB, &Frame::EMPTY).unwrap();
    assert_eq!(id, 3);
}

#[test]
fn tickets_are_bound_to_the_physical_port_even_for_the_same_thread() {
    let mut first = Engine::<0>::new();
    let mut next = Engine::<0>::new();
    let mut a = Model::new();
    let mut b = Model::new();
    let f = Frame::EMPTY;
    for i in 0..3 {
        let t = first.submit_for(&mut a, JOB, &f, 0, 2).unwrap();
        let u = next.submit_for(&mut b, JOB, &f, 1, 2).unwrap();
        assert_eq!((t, u), (2 * i + 1, 2 * i + 2));
        assert_eq!(first.status(JOB.thread, u), Err(SsResult::Stale));
        assert_eq!(next.cancel(&mut b, JOB.thread, t, 0), Err(SsResult::Stale));
    }
    a.fail_stop = true;
    assert_eq!(first.revoke(&mut a, None), Err(SsResult::Timeout));
    assert!(first.isolated() && a.isolated);
    assert!(!next.isolated() && !b.isolated && next.pending(None));
    assert_eq!(b.aborts, 0);
    next.revoke(&mut b, None).unwrap();
    next.arm(Ok(())).unwrap();
    assert_eq!(next.status(JOB.thread, 6), Err(SsResult::Stale));
    assert_eq!(next.submit_for(&mut b, JOB, &f, 1, 2), Ok(8));
    next.sequence = u32::MAX - 1;
    assert_eq!(
        next.submit_for(&mut b, JOB, &f, 1, 2),
        Err(SsResult::Exhausted)
    );
    assert_eq!(
        next.submit_for(&mut b, JOB, &f, 2, 2),
        Err(SsResult::Invalid)
    );
}
