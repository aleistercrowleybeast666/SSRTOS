use ss_app::*;
use ss_core::SsResult;
#[test]
fn recovery_requires_quiescence_and_reinit() {
    let mut life = Life::running();
    life.begin(Action::Pause, Hazards::default()).unwrap();
    assert!(!life.permits(Action::Start));
    life.begin(Action::Resume, Hazards::default()).unwrap();
    assert_eq!(
        life.begin(
            Action::Restart,
            Hazards {
                dma_active: true,
                ..Hazards::default()
            }
        ),
        Err(SsResult::Busy)
    );
    assert_eq!(life.phase(), Phase::Faulted);
    assert_eq!(life.generation(), 1);
    life.begin(Action::Restart, Hazards::default()).unwrap();
    assert_eq!(life.initialized(), Err(SsResult::State));
    life.cleaned(true, Hazards::default()).unwrap();
    life.initialized().unwrap();
    assert_eq!(life.generation(), 2);
    assert!(life.fault(1));
    assert!(!life.fault(1));
}
const BASE: Route = Route {
    writer: 0,
    source: 0,
    reader: 1,
    target: 0,
    offset: 0,
    capacity: 1,
    mode: Mode::State,
    policy: Policy::Reject,
    max_age: 10,
};
static ROUTES: [Route; 3] = [
    BASE,
    Route {
        reader: 2,
        mode: Mode::Queue,
        offset: 1,
        ..BASE
    },
    Route {
        reader: 3,
        mode: Mode::Event,
        offset: 2,
        ..BASE
    },
];
#[test]
fn state_and_queue_independent_fanout() {
    let mut f = Fabric::<3, 3>::new(&ROUTES);
    let recipients = u32::MAX;
    assert_eq!(f.publish(0, 0, 1, 5, 2, recipients).delivered, 7);
    let r = f.publish(0, 0, 4, 6, 2, recipients);
    assert_eq!(r.status(), Err(SsResult::Partial));
    assert_eq!(r.delivered, 5);
    assert_eq!(r.failed, 2);
    assert_eq!(r.first_error, SsResult::Full);
    assert_eq!(f.take(1, 0, 6).unwrap().value, 4);
    assert_eq!(f.take(1, 0, 7).unwrap().generation, 2);
    assert_eq!(f.take(2, 0, 7).unwrap().value, 1);
    assert_eq!(f.take(3, 0, 7).unwrap().value, 5);
    assert_eq!(f.take(1, 0, 17), Err(SsResult::Expired));
    assert_eq!(
        f.publish(2, 0, 6, 18, 2, recipients).status(),
        Err(SsResult::Denied)
    );
    assert_eq!(f.publish(0, 0, 6, 18, 2, 2).failed, 6);
    assert_eq!(f.reset_app(0), 7);
    assert_eq!(f.take(1, 0, 18), Err(SsResult::Empty));
    assert_eq!(f.metadata(1).unwrap().invalidations, 1);
}
static RPC: [Route; 1] = [Route {
    mode: Mode::Rpc,
    ..BASE
}];
#[test]
fn server_cannot_complete_old_request() {
    let mut f = Fabric::<1, 1>::new(&RPC);
    f.publish(0, 0, 42, 10, 1, 2).status().unwrap();
    let old = f.take(1, 0, 11).unwrap();
    assert_eq!(f.collect(0, 0, 21), Err(SsResult::Expired));
    f.publish(0, 0, 99, 21, 1, 2).status().unwrap();
    let new = f.take(1, 0, 22).unwrap();
    assert_eq!(f.reply(1, 0, old.sequence, 5, 23), Err(SsResult::Stale));
    f.reply(1, 0, new.sequence, 7, 23).unwrap();
    assert_eq!(f.collect(0, 0, 24).unwrap().value, 7);
}
#[test]
fn stream_order_and_fixed_buffers() {
    static STREAMS: [Route; 2] = [
        Route {
            mode: Mode::Stream,
            capacity: 2,
            policy: Policy::DropOldest,
            ..BASE
        },
        Route {
            mode: Mode::Buffer,
            source: 1,
            target: 1,
            offset: 2,
            ..BASE
        },
    ];
    let mut f = Fabric::<2, 3>::new(&STREAMS);
    for x in 1..4 {
        f.publish(0, 0, x, 1, 0, 2).status().unwrap();
    }
    assert_eq!(f.take(1, 0, 2).unwrap().value, 2);
    assert_eq!(f.metadata(0).unwrap().lost, 1);
    assert_eq!(
        f.publish(0, 0, 999, 2, 0, 2).status(),
        Err(SsResult::Invalid)
    );
    f.publish(0, 1, u32::from_le_bytes(*b"abcd"), 2, 0, 2)
        .status()
        .unwrap();
    assert_eq!(f.take(1, 1, 2).unwrap().value.to_le_bytes(), *b"abcd");
}

#[test]
fn final_sample_controls_both_cleanup_and_later_start() {
    for bits in 0..16 {
        let hazards = Hazards {
            dma_active: bits & 1 != 0,
            transaction_open: bits & 2 != 0,
            shared_commit: bits & 4 != 0,
            foreign_lock: bits & 8 != 0,
        };
        for restart in [false, true] {
            let mut life = Life::running();
            let action = if restart {
                Action::Restart
            } else {
                Action::Stop
            };
            assert_eq!(life.cleaned(restart, hazards), Err(SsResult::State));
            life.begin_managed(action).unwrap();
            assert_eq!(life.phase(), Phase::Stopping);
            assert_eq!(life.initialized(), Err(SsResult::State));
            let result = life.cleaned(restart, hazards);
            if bits != 0 {
                assert_eq!(result, Err(SsResult::Busy));
                assert_eq!(life.phase(), Phase::Faulted);
                assert_eq!(life.initialized(), Err(SsResult::State));
                assert_eq!(life.generation(), 1);
            } else {
                result.unwrap();
                if !restart {
                    assert_eq!(life.phase(), Phase::Stopped);
                    assert_eq!(life.begin_managed(Action::Start), Err(SsResult::State));
                    life.begin(Action::Start, hazards).unwrap();
                }
                life.initialized().unwrap();
                assert_eq!(life.generation(), 2);
            }
        }
        let mut life = Life::running();
        life.begin_managed(Action::Pause).unwrap();
        life.begin_managed(Action::Resume).unwrap();
        life.begin_managed(Action::Stop).unwrap();
        life.cleaned(false, Hazards::default()).unwrap();
        let started = life.begin(Action::Start, hazards);
        assert_eq!(started.is_ok(), bits == 0);
        assert_eq!(life.generation(), 1);
    }
}

#[test]
fn dispatched_rpc_has_no_queue_entry_but_still_prevents_reuse() {
    for app in [0, 1] {
        let mut f = Fabric::<1, 1>::new(&RPC);
        assert!(!f.pending(app));
        f.publish(0, 0, 42, 10, 1, 2).status().unwrap();
        assert!(f.pending(app));
        let call = f.take(1, 0, 11).unwrap();
        assert!(f.pending(app));
        assert!(!f.pending(2));
        assert_eq!(f.reset_app(app), 1);
        assert!(!f.pending(app));
        assert_eq!(f.reply(1, 0, call.sequence, 9, 12), Err(SsResult::Stale));
    }
}
