use ss_app::{Mode, Policy, RecordFabric, RecordInfo, RecordLayout, Route};
use ss_core::SsResult;

const LATEST: Route = Route {
    writer: 0,
    source: 0,
    reader: 1,
    target: 0,
    offset: 0,
    capacity: 1,
    mode: Mode::State,
    policy: Policy::Reject,
    max_age: 2,
};
const TAG: RecordLayout = RecordLayout {
    offset: 0,
    width: 7,
    version: 3,
};
const SCALAR: RecordLayout = RecordLayout {
    offset: 0,
    width: 0,
    version: 0,
};
static ROUTES: [Route; 5] = [
    LATEST,
    Route {
        reader: 2,
        offset: 1,
        max_age: 8,
        ..LATEST
    },
    Route {
        reader: 3,
        offset: 2,
        capacity: 2,
        mode: Mode::Queue,
        ..LATEST
    },
    Route {
        source: 1,
        target: 1,
        offset: 4,
        mode: Mode::Queue,
        ..LATEST
    },
    Route {
        source: 2,
        target: 2,
        offset: 5,
        mode: Mode::Stream,
        ..LATEST
    },
];
static LAYOUT: [RecordLayout; 5] = [TAG, TAG, RecordLayout { offset: 7, ..TAG }, SCALAR, SCALAR];

fn mixed() -> RecordFabric<5, 6, 21> {
    RecordFabric::new(&ROUTES, &LAYOUT)
}

#[test]
fn stale_age_and_stop_are_local_to_each_reader() {
    let mut ports = mixed();
    let now = u64::from(u32::MAX) - 1;
    let result = ports
        .publish_bytes(0, 0, b"reading", now, 42, u32::MAX)
        .unwrap();
    assert_eq!(result.delivered, 7);
    let mut dst = [0xa5; 7];
    assert_eq!(
        ports.take_bytes(1, 0, now + 2, &mut dst),
        Ok(RecordInfo {
            sequence: 1,
            timestamp: now,
            generation: 42,
            schema_version: 3
        })
    );
    assert_eq!(&dst, b"reading");
    dst.fill(5);
    assert_eq!(
        ports.take_bytes(1, 0, now + 3, &mut dst),
        Err(SsResult::Expired)
    );
    assert_eq!(dst, [5; 7]);
    assert_eq!(ports.metadata(0).unwrap().lost, 1);
    assert_eq!(ports.reset_app(1), 1 | 8 | 16);
    assert!(!ports.pending(1));
    assert!(ports.pending(2));
    ports.take_bytes(2, 0, now + 8, &mut dst).unwrap();
    assert_eq!(&dst, b"reading");
    assert_eq!(ports.reset_app(0), 31);
    assert!(!ports.pending(2));
    assert_eq!(
        ports.take_bytes(2, 0, now + 9, &mut dst),
        Err(SsResult::Empty)
    );
    ports
        .publish_bytes(0, 0, b"restart", now + 9, 43, u32::MAX)
        .unwrap();
    let info = ports.take_bytes(2, 0, now + 9, &mut dst).unwrap();
    assert_eq!((info.sequence, info.generation), (2, 43));
    assert_eq!(&dst, b"restart");
}

#[test]
fn disabled_reader_cannot_pair_old_header_with_new_body() {
    let mut ports = mixed();
    ports.publish_bytes(0, 0, b"first!!", 0, 1, 14).unwrap();
    let result = ports.publish_bytes(0, 0, b"second!", 1, 1, 2).unwrap();
    assert_eq!((result.delivered, result.failed), (1, 6));
    assert_eq!(result.first_error, SsResult::State);
    assert_eq!(result.status(), Err(SsResult::Partial));
    let mut out = [0; 7];
    assert_eq!(ports.take_bytes(2, 0, 1, &mut out), Err(SsResult::Empty));
    ports.take_bytes(1, 0, 1, &mut out).unwrap();
    assert_eq!(&out, b"second!");
    // The disabled reader's independent queue was not overwritten.
    ports.take_bytes(3, 0, 1, &mut out).unwrap();
    assert_eq!(&out, b"first!!");
}

#[test]
fn invalid_operations_cannot_inject_or_consume_a_message() {
    let mut ports = mixed();
    assert_eq!(
        ports.publish(0, 0, 3, 1, 1, 14).status(),
        Err(SsResult::Denied)
    );
    for (app, port, size, err) in [
        (1, 0, 7, SsResult::Denied),
        (0, 1, 4, SsResult::Denied),
        (0, 2, 1, SsResult::Denied),
        (0, 0, 0, SsResult::Invalid),
        (0, 0, 6, SsResult::Invalid),
        (0, 0, 8, SsResult::Invalid),
    ] {
        assert_eq!(
            ports
                .publish_bytes(app, port, &[1; 8][..size], 0, 1, 14)
                .unwrap_err(),
            err
        );
    }
    assert!(!ports.pending(0));
    ports.publish_bytes(0, 0, b"private", 1, 1, 14).unwrap();
    assert_eq!(ports.take(3, 0, 1), Err(SsResult::Denied));
    let mut out = [15; 8];
    for (who, port, n, err) in [
        (0, 0, 7, SsResult::Denied),
        (1, 1, 4, SsResult::Denied),
        (1, 2, 1, SsResult::Denied),
        (3, 0, 0, SsResult::Invalid),
        (3, 0, 6, SsResult::Invalid),
        (3, 0, 8, SsResult::Invalid),
    ] {
        assert_eq!(ports.take_bytes(who, port, 1, &mut out[..n]), Err(err));
        assert_eq!(out, [15; 8]);
    }
    assert!(ports.ready(3, 0).unwrap());
    ports.take_bytes(3, 0, 1, &mut out[..7]).unwrap();
    assert_eq!(&out[..7], b"private");
    assert!(!ports.ready(3, 0).unwrap());
    assert_eq!(ports.publish(0, 1, 123, 1, 1, 14).delivered, 8);
    assert_eq!(ports.take(1, 1, 1).unwrap().value, 123);
    assert_eq!(
        ports.publish(0, 2, 256, 2, 1, 14).status(),
        Err(SsResult::Invalid)
    );
    assert_eq!(ports.publish(0, 2, 255, 2, 1, 14).delivered, 16);
    assert_eq!(ports.take(1, 2, 2).unwrap().value, 255);
}

#[test]
fn queue_full_and_wrap_do_not_change_unrelated_destinations() {
    let mut ports = mixed();
    for n in 0..14 {
        let status = ports.publish_bytes(0, 0, &[n; 7], 0, 1, 14).unwrap();
        if n >= 2 {
            assert_eq!(status.first_error, SsResult::Full);
            assert_eq!(status.failed, 4);
            assert_eq!(status.delivered, 3);
        }
    }
    let mut out = [0; 7];
    for n in 0..16 {
        let info = ports.take_bytes(3, 0, 0, &mut out).unwrap();
        assert_eq!((info.sequence, out), (n + 1, [n as u8; 7]));
        ports
            .publish_bytes(0, 0, &[n as u8 + 2; 7], 0, 1, 14)
            .unwrap();
    }
    let info = ports.take_bytes(2, 0, 0, &mut out).unwrap();
    assert_eq!((info.sequence, out), (30, [17; 7]));
}

#[test]
fn buffer_drops_complete_records_and_caps_an_exact_size_copy() {
    static ROUTES: [Route; 2] = [
        Route {
            mode: Mode::Buffer,
            policy: Policy::DropOldest,
            capacity: 2,
            ..LATEST
        },
        Route {
            reader: 2,
            offset: 2,
            ..LATEST
        },
    ];
    const LARGE: RecordLayout = RecordLayout {
        width: 512,
        version: 65535,
        ..TAG
    };
    static SIZES: [RecordLayout; 2] = [
        LARGE,
        RecordLayout {
            offset: 1024,
            ..LARGE
        },
    ];
    let mut f = RecordFabric::<2, 3, 1536>::new(&ROUTES, &SIZES);
    for n in 0..11 {
        let mut data = [n; 512];
        data[511] = !n;
        assert_eq!(f.publish_bytes(0, 0, &data, 0, 4, 6).unwrap().delivered, 3);
    }
    assert_eq!(f.metadata(0).unwrap().lost, 9);
    for (app, n) in [(1, 9u8), (1, 10), (2, 10)] {
        let mut out = [0; 512];
        let info = f.take_bytes(app, 0, 0, &mut out).unwrap();
        assert_eq!(info.schema_version, 65535);
        assert_eq!(info.sequence, u32::from(n) + 1);
        assert_eq!(out[..511], [n; 511]);
        assert_eq!(out[511], !n);
    }
}

#[test]
fn malformed_layouts_are_rejected_even_before_dispatch() {
    static SAME: [Route; 2] = [
        LATEST,
        Route {
            reader: 2,
            offset: 1,
            ..LATEST
        },
    ];
    static ALIEN: [Route; 2] = [
        LATEST,
        Route {
            writer: 2,
            target: 1,
            offset: 1,
            ..LATEST
        },
    ];
    static FIFO: [Route; 2] = [
        LATEST,
        Route {
            reader: 2,
            offset: 1,
            mode: Mode::Queue,
            ..LATEST
        },
    ];
    static ALIAS: [RecordLayout; 2] = [TAG, TAG];
    static PARTIAL: [RecordLayout; 2] = [TAG, RecordLayout { offset: 1, ..TAG }];
    static WRONG: [RecordLayout; 2] = [TAG, RecordLayout { version: 1, ..TAG }];
    static MISMATCH: [RecordLayout; 2] = [TAG, SCALAR];
    for (routes, layout) in [
        (&ALIEN, &ALIAS),
        (&FIFO, &ALIAS),
        (&SAME, &PARTIAL),
        (&SAME, &WRONG),
        (&SAME, &MISMATCH),
    ] {
        let result = std::panic::catch_unwind(|| RecordFabric::<2, 2, 7>::new(routes, layout));
        assert!(result.is_err());
    }
}
