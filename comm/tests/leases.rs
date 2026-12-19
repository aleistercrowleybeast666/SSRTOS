use ss_comm::BlockLedger;
use ss_core::{BlockHandle, SsResult, INVALID_ID};

#[test]
fn interleaved_recipients_and_revoke_survivors() {
    let mut l = BlockLedger::<6>::new();
    assert_eq!(l.acquire(0..7, 1), Err(SsResult::Invalid));
    assert_eq!(l.acquire(1..1, 1), Err(SsResult::Invalid));
    assert_eq!(l.acquire(0..4, INVALID_ID), Err(SsResult::Invalid));
    let a = l.acquire(0..4, 1).unwrap();
    let b = l.acquire(0..4, 2).unwrap();
    let c = l.acquire(0..4, 2).unwrap();
    let d = l.acquire(0..4, 1).unwrap();
    let e = l.acquire(4..6, 2).unwrap();
    let f = l.acquire(4..6, 3).unwrap();
    assert_eq!(l.acquire(0..4, 1), Err(SsResult::Exhausted));
    assert_eq!(l.resolve(4..6, 1, a), Err(SsResult::Invalid));
    assert_eq!(l.resolve(0..4, 2, a), Err(SsResult::Denied));
    assert_eq!(
        l.resolve(0..4, 1, BlockHandle { owner: 2, ..a }),
        Err(SsResult::Denied)
    );
    assert_eq!(l.release(0..4, 2, a), Err(SsResult::Denied));
    l.send(0..4, 1, d, 3).unwrap();
    l.send(4..6, 2, e, 3).unwrap();
    l.send(0..4, 2, c, 2).unwrap();
    l.send(0..4, 1, a, 3).unwrap();
    assert_eq!(l.send(0..4, 1, a, 3), Err(SsResult::Stale));
    assert_eq!(l.receive(0..4, 1), Err(SsResult::Empty));
    assert!(l.pending(0..4, 3));
    let mut cleared = Vec::new();
    l.revoke(0..4, Some(2), |slot| cleared.push(slot)).unwrap();
    assert_eq!(cleared, [1, 2]);
    assert!(!l.pending(0..4, 2));
    assert_eq!(l.release(0..4, 2, b), Err(SsResult::Stale));
    let received = l.receive(0..4, 3).unwrap();
    assert_eq!(received.slot, d.slot);
    assert_eq!(received.generation(), d.generation() + 1);
    assert_eq!(l.receive(0..4, 3).unwrap().slot, a.slot);
    assert_eq!(l.receive(0..4, 3), Err(SsResult::Empty));
    assert_eq!(l.receive(4..6, 3).unwrap().slot, e.slot);
    l.send(0..4, 3, received, 1).unwrap();
    let back = l.receive(0..4, 1).unwrap();
    assert_eq!(l.release(0..4, 1, d), Err(SsResult::Stale));
    assert_eq!(l.release(0..4, 1, back), Ok(3));
    assert_eq!(l.release(0..4, 1, back), Err(SsResult::Stale));
    assert_eq!(l.release(4..6, 3, f), Ok(5));
    l.revoke(0..4, None, |_| {}).unwrap();
    assert_eq!(l.acquire(0..4, 1).unwrap().generation(), 3);
}

#[test]
fn all_slots_pending_in_reverse_order() {
    let mut l = BlockLedger::<256>::new();
    let span = 0..256;
    let held: Vec<_> = span
        .clone()
        .map(|_| l.acquire(span.clone(), 11).unwrap())
        .collect();
    for &h in held.iter().rev() {
        l.send(span.clone(), 11, h, 7).unwrap();
    }
    assert_eq!(l.acquire(span.clone(), 11), Err(SsResult::Exhausted));
    for oldest in held.iter().rev() {
        assert!(l.pending(span.clone(), 7));
        let token = l.receive(span.clone(), 7).unwrap();
        assert_eq!(token.slot, oldest.slot);
        l.release(span.clone(), 7, token).unwrap();
    }
    assert!(!l.pending(span.clone(), 7));
    assert_eq!(l.receive(span, 7), Err(SsResult::Empty));
}
