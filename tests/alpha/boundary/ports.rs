use super::*;

const CHANNEL: Route = Route {
    writer: 0,
    source: 2,
    reader: 1,
    target: 3,
    offset: 0,
    capacity: 3,
    mode: Mode::Queue,
    policy: Policy::DropOldest,
    max_age: 0,
};

#[test]
fn alpha_non_power_of_two_queue_seq_wrap_and_stats_saturate() {
    let mut f = Fabric::<1, 3>::new(&[CHANNEL]);
    f.state[0].seq = u32::MAX - 2;
    f.state[0].meta = Metadata {
        published: u32::MAX - 1,
        lost: u32::MAX - 1,
        invalidations: u32::MAX - 1,
        consumed: u32::MAX - 1,
    };
    for i in 0..5u32 {
        f.publish(0, 2, i, 0, 4, 2).status().unwrap();
    }
    for expected in 0..3u32 {
        let m = f.take(1, 3, 0).unwrap();
        assert_eq!(
            (m.sequence, m.value, m.generation),
            (expected, expected + 2, 4)
        );
    }
    for g in 5..65541 {
        for i in 0..3 {
            f.publish(0, 2, g + i, 1, g, 2).status().unwrap();
        }
        let m = f.take(1, 3, 1).unwrap();
        assert_eq!((m.value, m.generation), (g, g));
        assert_eq!(f.reset_app((g & 1) as u8), 1);
        assert_eq!(f.take(1, 3, 1), Err(SsResult::Empty));
        assert!(!f.ready(1, 3).unwrap());
    }
    let m = f.metadata(0).unwrap();
    assert_eq!(
        [m.lost, m.consumed, m.published, m.invalidations],
        [u32::MAX; 4]
    );
}

#[test]
fn alpha_rpc_reset_and_exhaustion_never_reissue_a_sequence() {
    const R: Route = Route {
        capacity: 1,
        policy: Policy::Reject,
        mode: Mode::Rpc,
        max_age: 4,
        ..CHANNEL
    };
    for who in [0, 1] {
        let mut f = Fabric::<1, 1>::new(&[R]);
        f.state[0].seq = u32::MAX - 2;
        f.publish(0, 2, 42, 1, 11, 2).status().unwrap();
        let old = f.take(1, 3, 1).unwrap();
        assert_eq!(f.reset_app(who), 1);
        assert_eq!(f.reply(1, 3, old.sequence, 0, 1), Err(SsResult::Stale));
        assert_eq!(f.collect(0, 2, 1), Err(SsResult::Empty));
        f.publish(0, 2, 43, 2, 12, 2).status().unwrap();
        let new = f.take(1, 3, 2).unwrap();
        assert_eq!(new.sequence, u32::MAX);
        assert_eq!(f.reply(1, 3, old.sequence, 7, 2), Err(SsResult::Stale));
        f.reply(1, 3, new.sequence, 10, 3).unwrap();
        let value = f.collect(0, 2, 3).unwrap();
        assert_eq!((value.value, value.generation), (10, 12));
        for _ in 0..4 {
            assert_eq!(f.reset_app(who), 1);
            assert_eq!(
                f.publish(0, 2, 44, 4, 13, 2).status(),
                Err(SsResult::Exhausted)
            );
            assert_eq!(f.take(1, 3, 4), Err(SsResult::Empty));
            assert_eq!(f.reply(1, 3, 0, 9, 4), Err(SsResult::Stale));
        }
    }
}
