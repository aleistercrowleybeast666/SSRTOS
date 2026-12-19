use ss_comm::*;
use ss_core::{SsResult, FOREVER};
use ss_kernel::{CoreState, Wake};

#[test]
fn full_policies_and_isr_wake() {
    let keys = QueueKeys {
        readable: 14,
        writable: 15,
    };
    let mut c = CoreState::<2>::new(0, 0);
    c.start(0, 0, 10, 10).unwrap();
    c.start(1, 0, 4, 4).unwrap();
    assert_eq!(c.select(), Some(1));
    let mut q = Queue::<u32, 1>::new(Overflow::Block);
    assert_eq!(
        q.receive(&mut c, keys, Request::Thread { timeout: 5 }),
        Ok(None)
    );
    assert_eq!(c.select(), Some(0));
    assert_eq!(q.send(&mut c, keys, Request::Isr, 14), Ok(Delivery::Sent));
    assert_eq!(
        q.send(&mut c, keys, Request::Isr, 15),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(c.select(), Some(1));
    assert_eq!(
        q.send(&mut c, keys, Request::Thread { timeout: 2 }, 42),
        Ok(Delivery::Waiting)
    );
    c.advance(2).unwrap();
    assert_eq!(c.thread(1).unwrap().wake(), Wake::TimedOut);
    assert_eq!(q.pop(), Ok(14));
    for (policy, result) in [
        (Overflow::Reject, Err(SsResult::Full)),
        (Overflow::Fault, Err(SsResult::Fault)),
        (Overflow::DropOldest, Ok(Delivery::Replaced)),
    ] {
        let mut m = Mailbox::new(policy);
        m.push(1).unwrap();
        assert_eq!(m.push(2), result);
        assert_eq!(m.dropped(), u32::from(result.is_ok()));
        assert_eq!(m.pop(), Ok(if result.is_ok() { 2 } else { 1 }));
    }
}
#[test]
fn chained_inheritance_retracts_and_deadlocks_are_refused() {
    let mut c = CoreState::<3>::new(0, 0);
    let mut m = Mutexes::new([Mutex::new(false, None); 2]);
    c.start(0, 0, 20, 20).unwrap();
    c.select();
    m.lock(&mut c, 0, FOREVER).unwrap();
    c.start(1, 0, 10, 10).unwrap();
    c.select();
    m.lock(&mut c, 1, FOREVER).unwrap();
    assert_eq!(m.lock(&mut c, 0, FOREVER), Ok(Lock::Waiting));
    assert_eq!(c.select(), Some(0));
    assert_eq!(m.lock(&mut c, 1, 10), Err(SsResult::Deadlock));
    c.start(2, 0, 1, 1).unwrap();
    c.select();
    assert_eq!(m.lock(&mut c, 1, 4), Ok(Lock::Waiting));
    assert_eq!(c.select(), Some(0));
    for id in 0..=1 {
        assert_eq!(c.thread(id).unwrap().priority(), 1);
    }
    c.advance(4).unwrap();
    m.refresh(&mut c).unwrap();
    assert_eq!(c.thread(0).unwrap().priority(), 10);
    assert_eq!(c.thread(2).unwrap().wake(), Wake::TimedOut);
    m.unlock(&mut c, 0).unwrap();
    assert_eq!(c.thread(0).unwrap().priority(), 20);
    assert_eq!(m.get(0).unwrap().owner(), Some(1));
    assert!(c.consistent());
}
#[test]
fn recursion_ceiling_ownership_and_abandonment() {
    let mut c = CoreState::<3>::new(0, 0);
    let mut m = Mutexes::new([Mutex::new(true, Some(4))]);
    c.start(0, 0, 25, 25).unwrap();
    c.select();
    for _ in 0..2 {
        m.lock(&mut c, 0, 10).unwrap();
    }
    assert_eq!(c.thread(0).unwrap().priority(), 4);
    m.unlock(&mut c, 0).unwrap();
    assert!(m.held(0));
    c.start(1, 0, 8, 8).unwrap();
    c.start(2, 1, 6, 6).unwrap();
    c.select_allowed(4);
    assert_eq!(m.unlock(&mut c, 0), Err(SsResult::Denied));
    assert_eq!(m.lock(&mut c, 0, 10), Err(SsResult::Denied));
    c.select_allowed(2);
    m.lock(&mut c, 0, 10).unwrap();
    m.abandon(&mut c, 0).unwrap();
    c.remove(0).unwrap();
    assert_eq!(c.select(), Some(1));
    assert_eq!(c.thread(1).unwrap().wake(), Wake::OwnerDied);
    assert!(m.get(0).unwrap().inconsistent());
    m.repair(&c, 0).unwrap();
    m.unlock(&mut c, 0).unwrap();
    assert!(!m.held(1));
}
#[test]
fn events_and_semaphore() {
    let mut c = CoreState::<1>::new(5, 0);
    c.start(0, 0, 3, 3).unwrap();
    c.select();
    let mut sem = Semaphore::binary(false);
    assert_eq!(
        sem.acquire(&mut c, 1, Request::Isr),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(
        sem.acquire(&mut c, 1, Request::Thread { timeout: 10 }),
        Ok(false)
    );
    sem.release(&mut c, 1).unwrap();
    c.select();
    assert_eq!(sem.give(), Err(SsResult::Full));
    sem.take().unwrap();
    let mut w = WaitSet::new([3, 4]).unwrap();
    assert_eq!(
        w.events().wait(
            &mut c,
            8,
            Request::Thread { timeout: 5 },
            7,
            Match::All,
            true
        ),
        Ok(None)
    );
    assert_eq!(w.signal(&mut c, 8, 0), Ok(1));
    assert_eq!(
        w.events().take(7, Match::All, true),
        Err(SsResult::WouldBlock)
    );
    w.post(1).unwrap();
    assert_eq!(w.events().take(7, Match::All, true), Ok(7));
    assert_eq!(w.events().bits(), 0);
}
#[test]
fn wrap_stream_and_framed_messages() {
    let mut s = Stream::<5>::new();
    assert_eq!(s.write(b"ABCDEF"), 5);
    let mut buf = [0; 6];
    assert_eq!(s.read(&mut buf[..3]), 3);
    s.write(b"ghi");
    assert_eq!(s.read(&mut buf), 5);
    assert_eq!(&buf[..5], b"DEghi");
    let mut m = Messages::<8>::default();
    for _ in 0..20 {
        m.push(b"hello").unwrap();
        assert_eq!(m.push(b"!"), Err(SsResult::Full));
        assert_eq!(m.pop(&mut buf[..3]), Err(SsResult::Overflow));
        assert_eq!(m.pop(&mut buf), Ok(5));
        assert_eq!(&buf[..5], b"hello");
    }
}
#[test]
fn zero_copy_no_resurrection_or_double_return() {
    let mut p = Pool::<[u8; 32], 1>::new();
    let a = p.allocate(1, [0; 32]).unwrap();
    let addr = p.get(1, a).unwrap().as_ptr();
    assert_eq!(p.allocate(1, [0; 32]), Err(SsResult::Exhausted));
    assert_eq!(p.release(2, a), Err(SsResult::Denied));
    let b = p.transfer(1, a, 2).unwrap();
    assert_eq!(p.get(2, b).unwrap().as_ptr(), addr);
    let c = p.transfer(2, b, 1).unwrap();
    assert_eq!(p.get(1, a), Err(SsResult::Stale));
    p.release(1, c).unwrap();
    assert_eq!(p.release(1, c), Err(SsResult::Stale));
}
#[test]
fn rpc_late_replies_and_cancellation() {
    let mut rpc = Rpc::<u32, u32, 2>::new(2, 3).unwrap();
    let a = rpc.request(0, 10).unwrap();
    let b = rpc.request(1, 11).unwrap();
    rpc.cancel(0, a).unwrap();
    assert_eq!(rpc.accept(1), Err(SsResult::Denied));
    assert_eq!(rpc.accept(2), Ok((b, 11)));
    assert_eq!(rpc.collect(1, b), Err(SsResult::WouldBlock));
    rpc.reply(2, b, 22).unwrap();
    assert_eq!(rpc.collect(1, b), Ok(22));
    assert_eq!(rpc.reply(2, b, 3), Err(SsResult::Stale));
}
#[test]
fn snapshot_acl_age_generation() {
    let mut s = Shared::new(0, 2).unwrap();
    assert_eq!(s.commit(1, 12, 0, 0), Err(SsResult::Denied));
    let tick = u64::from(u32::MAX);
    s.commit(0, 12, tick, 4).unwrap();
    assert_eq!(s.snapshot(1, tick + 1, 2).unwrap().generation, 4);
    assert_eq!(s.snapshot(1, tick + 3, 2), Err(SsResult::Expired));
    assert_eq!(s.snapshot(31, tick + 1, 2), Err(SsResult::Denied));
    s.invalidate(0).unwrap();
    assert_eq!(s.snapshot(1, tick + 3, 2), Err(SsResult::Empty));
}
#[test]
fn concurrent_producers_under_explicit_critical_section() {
    let q = std::sync::Mutex::new(Queue::<u32, 1000>::new(Overflow::Reject));
    std::thread::scope(|scope| {
        for i in 0..4 {
            let shared = &q;
            scope.spawn(move || {
                for j in 0..250 {
                    shared.lock().unwrap().push(i * 250 + j).unwrap();
                }
            });
        }
    });
    let mut queue = q.into_inner().unwrap();
    let mut values: Vec<u32> = (0..1000).map(|_| queue.pop().unwrap()).collect();
    values.sort_unstable();
    assert_eq!(values, (0..1000).collect::<Vec<u32>>());
}
