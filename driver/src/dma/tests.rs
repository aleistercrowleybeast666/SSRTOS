use super::*;
use crate::{DMA, WRITE};
use core::cell::Cell;

const GRANTS: [Capability; 2] = [grant(0), grant(1)];
const fn grant(owner: Id) -> Capability {
    Capability {
        owner,
        device: 0,
        rights: WRITE | DMA,
        first: 0,
        last: 0,
        exclusive: false,
    }
}
const SEND: Send = Send {
    owner: 0,
    thread: 0,
    device: 0,
    bytes: 64,
    timeout: 5,
};
type Tx = Transmitter<u32, 2>;

fn started() -> (Tx, Manager<1>, Transaction) {
    let mut manager = Manager::new();
    let mut tx = Tx::new();
    tx.submit(
        &mut manager,
        &GRANTS,
        SEND,
        u32::MAX - 2,
        || true,
        || Ok(91),
    )
    .unwrap();
    let ticket = tx.active().unwrap();
    (tx, manager, ticket)
}

#[test]
fn staging_requires_a_grant_idle_hardware_and_an_available_slot() {
    let mut tx = Tx::new();
    let mut manager = Manager::<1>::new();
    for invalid in [
        Send { bytes: 0, ..SEND },
        Send { bytes: 65, ..SEND },
        Send { timeout: 0, ..SEND },
        Send { thread: 2, ..SEND },
    ] {
        assert_eq!(
            tx.submit(&mut manager, &GRANTS, invalid, 0, || panic!(), || panic!()),
            Err(SsResult::Invalid)
        );
    }
    assert_eq!(
        tx.submit(&mut manager, &[], SEND, 0, || panic!(), || panic!()),
        Err(SsResult::Denied)
    );
    assert_eq!(
        tx.submit(&mut manager, &GRANTS, SEND, 0, || false, || panic!()),
        Err(SsResult::Busy)
    );
    assert!(manager.active(0));
    assert!(tx.pending(&manager, 0, None, || false));
    assert_eq!(
        tx.submit(&mut manager, &GRANTS, SEND, 1, || panic!(), || panic!()),
        Err(SsResult::Busy)
    );
}

#[test]
fn receipt_rechecks_dma_rights_while_active_complete_and_empty() {
    let (mut tx, mut manager, active) = started();
    for phase in 0..3 {
        for rights in [0, WRITE, DMA] {
            let reduced = [Capability { rights, ..grant(0) }];
            assert_eq!(tx.take(&reduced, 0, 0, 0), Err(SsResult::Denied));
        }
        assert_eq!(tx.take(&GRANTS, 2, 1, 0), Err(SsResult::Denied));
        let expected = [
            Err(SsResult::Busy),
            Ok(SsResult::Timeout),
            Err(SsResult::Empty),
        ];
        assert_eq!(tx.take(&GRANTS, 0, 0, 0), expected[phase]);
        if phase == 0 {
            tx.complete(&mut manager, active, SsResult::Timeout, || Ok(()), |_| {})
                .unwrap();
        }
    }
}

#[test]
fn unauthorized_submit_cannot_observe_channel_occupancy() {
    let (mut tx, mut manager, active) = started();
    let peer = Send {
        owner: 2,
        thread: 1,
        ..SEND
    };
    for occupied in [true, false] {
        assert_eq!(
            tx.submit(&mut manager, &GRANTS, peer, 0, || panic!(), || panic!()),
            Err(SsResult::Denied)
        );
        if occupied {
            assert_eq!(tx.active(), Some(active));
            tx.cancel(&mut manager, 0, None, || Ok(()), |_| {}).unwrap();
        }
    }
}

#[test]
fn invalid_timeout_is_independent_of_activity_and_retained_receipts() {
    for (timeout, invalid) in [
        (0, true),
        (1, false),
        (ss_core::MAX_INTERVAL, false),
        (ss_core::MAX_INTERVAL + 1, true),
        (u32::MAX, true),
    ] {
        let (mut tx, mut manager, active) = started();
        for phase in 0..3 {
            for thread in [0, 1] {
                let request = Send {
                    owner: 2,
                    thread,
                    timeout,
                    ..SEND
                };
                assert_eq!(
                    tx.submit(&mut manager, &GRANTS, request, 0, || panic!(), || panic!()),
                    Err(if invalid {
                        SsResult::Invalid
                    } else {
                        SsResult::Denied
                    })
                );
            }
            if phase == 0 {
                tx.complete(&mut manager, active, SsResult::Ok, || Ok(()), |_| {})
                    .unwrap();
            } else if phase == 1 {
                assert_eq!(tx.take(&GRANTS, 0, 0, 0), Ok(SsResult::Ok));
            } else {
                assert_eq!(tx.take(&GRANTS, 0, 0, 0), Err(SsResult::Empty));
            }
        }
    }
}

#[test]
fn failed_start_confirms_release_or_leaves_the_device_quarantined() {
    for fault in [SsResult::Busy, SsResult::Io, SsResult::Fault] {
        for stopped in [false, true] {
            let mut tx = Tx::new();
            let mut manager = Manager::<1>::new();
            let mut first = true;
            let result = tx.submit(
                &mut manager,
                &GRANTS,
                SEND,
                0,
                || core::mem::take(&mut first) || stopped,
                || Err(fault),
            );
            let reusable = stopped && fault != SsResult::Busy;
            assert_eq!(result, Err(if reusable { fault } else { SsResult::Busy }));
            assert_eq!(manager.active(0), !reusable);
            assert!(tx.active().is_none());
        }
    }
}

#[test]
fn quarantine_keeps_the_lease_and_only_matching_cancel_can_release_it() {
    let (mut tx, mut manager, ticket) = started();
    let releases = Cell::new(0);
    assert_eq!(
        tx.cancel(
            &mut manager,
            0,
            None,
            || Err(SsResult::Timeout),
            |_| panic!()
        ),
        Err(SsResult::Busy)
    );
    assert_eq!(manager.expired(ticket, 3), Err(SsResult::Fault));
    assert_eq!(tx.active(), Some(ticket));
    assert!(tx.pending(&manager, 0, None, || true));
    assert_eq!(
        tx.complete(
            &mut manager,
            ticket,
            SsResult::Ok,
            || panic!(),
            |_| panic!()
        ),
        Err(SsResult::Stale)
    );
    tx.cancel(&mut manager, 1, None, || panic!(), |_| panic!())
        .unwrap();
    tx.cancel(&mut manager, 0, Some(1), || panic!(), |_| panic!())
        .unwrap();
    assert!(manager.active(0));
    tx.cancel(
        &mut manager,
        0,
        Some(0),
        || Ok(()),
        |lease| {
            assert_eq!(lease, 91);
            releases.set(releases.get() + 1);
        },
    )
    .unwrap();
    tx.cancel(&mut manager, 0, None, || panic!(), |_| panic!())
        .unwrap();
    assert_eq!(releases.get(), 1);
    assert!(!manager.active(0));
    assert!(!tx.pending(&manager, 0, None, || true));
    assert_eq!(tx.take(&GRANTS, 0, 0, 0), Err(SsResult::Empty));
}

#[test]
fn delayed_callback_cannot_close_the_next_generation() {
    let (mut tx, mut manager, old) = started();
    tx.cancel(
        &mut manager,
        0,
        None,
        || Ok(()),
        |lease| assert_eq!(lease, 91),
    )
    .unwrap();
    tx.submit(&mut manager, &GRANTS, SEND, 0, || true, || Ok(92))
        .unwrap();
    let new = tx.active().unwrap();
    assert_eq!(new.generation, old.generation + 1);
    assert_eq!(
        tx.complete(&mut manager, old, SsResult::Ok, || panic!(), |_| panic!()),
        Err(SsResult::Stale)
    );
    assert_eq!(tx.active(), Some(new));
    assert_eq!(tx.take(&GRANTS, 0, 0, 0), Err(SsResult::Busy));
    tx.complete(
        &mut manager,
        new,
        SsResult::Ok,
        || Ok(()),
        |lease| assert_eq!(lease, 92),
    )
    .unwrap();
    assert_eq!(tx.take(&GRANTS, 1, 0, 0), Err(SsResult::Denied));
    assert_eq!(tx.take(&GRANTS, 0, 0, 1), Err(SsResult::Denied));
    assert_eq!(tx.take(&GRANTS, 0, 0, 0), Ok(SsResult::Ok));
    assert_eq!(tx.take(&GRANTS, 0, 0, 0), Err(SsResult::Empty));
}

#[test]
fn timeout_results_belong_to_the_originator_and_do_not_survive_cancel() {
    let (mut tx, mut manager, first) = started();
    assert_eq!(manager.expired(first, 1), Ok(false));
    assert_eq!(manager.expired(first, 2), Ok(true));
    tx.complete(&mut manager, first, SsResult::Timeout, || Ok(()), |_| {})
        .unwrap();
    assert!(tx.pending(&manager, 0, None, || true));
    let other = Send {
        owner: 1,
        thread: 1,
        ..SEND
    };
    tx.submit(&mut manager, &GRANTS, other, 3, || true, || Ok(93))
        .unwrap();
    let second = tx.active().unwrap();
    tx.cancel(&mut manager, 0, None, || panic!(), |_| panic!())
        .unwrap();
    assert!(!tx.pending(&manager, 0, None, || panic!()));
    assert!(tx.pending(&manager, 1, None, || panic!()));
    assert_eq!(tx.take(&GRANTS, 0, 0, 0), Err(SsResult::Empty));
    tx.complete(&mut manager, second, SsResult::Ok, || Ok(()), |_| {})
        .unwrap();
    assert_eq!(tx.take(&GRANTS, 1, 1, 0), Ok(SsResult::Ok));
}

#[test]
fn run_all_orderings_of_irq_timeout_and_owner_cancellation() {
    for a in 0..3 {
        for b in 0..3 {
            for c in 0..3 {
                let (mut tx, mut manager, t) = started();
                let mut result = None;
                let mut cancelled = false;
                let mut stops = 0;
                let mut releases = 0;
                for op in [a, b, c] {
                    let stop = || {
                        stops += 1;
                        Ok(())
                    };
                    let release = |lease| {
                        assert_eq!(lease, 91);
                        releases += 1
                    };
                    if op == 2 {
                        tx.cancel(&mut manager, 0, None, stop, release).unwrap();
                        cancelled = true;
                        result = None;
                    } else {
                        let status = if op == 0 {
                            SsResult::Ok
                        } else {
                            SsResult::Timeout
                        };
                        let actual = tx.complete(&mut manager, t, status, stop, release);
                        if cancelled || result.is_some() {
                            assert_eq!(actual, Err(SsResult::Stale));
                        } else {
                            assert!(actual.is_ok());
                            result = Some(status);
                        }
                    }
                }
                assert_eq!((stops, releases), (1, 1));
                assert!(!manager.active(0));
                assert_eq!(tx.take(&GRANTS, 0, 0, 0), result.ok_or(SsResult::Empty));
            }
        }
    }
}
