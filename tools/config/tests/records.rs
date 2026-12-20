use ss_config::{Channel, Project};

const H: &str = include_str!("../../../examples/protected_records/hardware.toml");
const S: &str = include_str!("../../../examples/protected_records/system.toml");

#[test]
fn layout_tracks_canonical_sources_not_topic_aliases() {
    let mut p = Project::parse(H, S).unwrap();
    let plan = p.record_plan().unwrap();
    assert!(p.uses_records());
    assert_eq!((plan.bytes, plan.max_fanout_bytes), (256, 192));
    let offsets = |p: &Project| {
        p.record_plan()
            .unwrap()
            .lanes
            .iter()
            .map(|r| r.offset)
            .collect::<Vec<_>>()
    };
    assert_eq!(offsets(&p), [0, 128, 128, 192]);
    p.system.connections[1].from = "publisher.sample".into();
    p.validate().unwrap();
    assert_eq!(offsets(&p), [0, 128, 128, 192]);
    p.system.connections[1].shared = false;
    p.validate().unwrap();
    assert_eq!(offsets(&p), [0, 128, 192, 256]);
    assert_eq!(p.record_plan().unwrap().bytes, 320);
}

#[test]
fn legacy_ports_keep_the_scalar_abi_and_no_record_arena() {
    let h = include_str!("../../../examples/bus/hardware.toml");
    let s = include_str!("../../../examples/bus/system.toml");
    let p = Project::parse(h, s).unwrap();
    assert!(!p.uses_records());
    assert_eq!(p.record_plan().unwrap().bytes, 0);
    let encoded = toml::to_string(&p.system).unwrap();
    assert!(!encoded.contains("schema_version"));
    assert!(!encoded.contains("message_bytes"));
    let scalar = s.replacen(
        "data_type = \"u32\"",
        "data_type = \"u32\", message_bytes = 4, schema_version = 1",
        1,
    );
    assert_eq!(Project::parse(h, &scalar).unwrap_err().code, "SS315");
}

#[test]
fn contracts_are_compared_before_allocating_message_storage() {
    for (a, b, code) in [
        ("message_bytes = 64", "message_bytes = 65", "SS320"),
        ("schema_version = 3", "schema_version = 4", "SS320"),
        ("Telemetry", "telemetry", "SS320"),
        ("message_bytes = 64", "message_bytes = 0", "SS315"),
        ("schema_version = 3", "schema_version = 0", "SS315"),
        ("message_bytes = 64", "message_bytes = 513", "SS315"),
        ("[\"Queue\", \"State\"]", "[\"Queue\", \"Stream\"]", "SS315"),
        ("capacity = 2", "capacity = 65535", "SS326"),
        ("capacity = 2", "capacity = 2\nshared = true", "SS320"),
        (
            "to = \"candidate.copy\"",
            "to = \"supervisor.snapshot\"",
            "SS320",
        ),
    ] {
        let text = S.replacen(a, b, 1);
        assert_ne!(text, S);
        assert_eq!(
            Project::parse(H, &text).unwrap_err().code,
            code,
            "{a} -> {b}"
        );
    }
    // At the 512-byte limit the two direct copies would fit, but the
    // direct link and two subscribers all share a single publication cost.
    let text = S.replace("message_bytes = 64", "message_bytes = 512");
    let err = Project::parse(H, &text).unwrap_err();
    assert_eq!(err.code, "SS326");
    assert!(err.message.contains("fanout"));
}

#[test]
fn max_copy_and_exact_version_both_round_trip() {
    let mut p = Project::parse(H, S).unwrap();
    p.system.connections.remove(2);
    for port in p.system.apps.iter_mut().flat_map(|a| &mut a.ports) {
        port.message_bytes = 512;
        port.schema_version = 65535;
    }
    p.system.connections[0].channel = Channel::Buffer;
    p.system.apps[0].ports[0].accepts.push(Channel::Buffer);
    p.system.apps[2].ports[0].accepts.push(Channel::Buffer);
    p.validate().unwrap();
    assert_eq!(p.record_plan().unwrap().max_fanout_bytes, 1024);
    let saved = toml::to_string(&p.system).unwrap();
    let restored = Project::parse(H, &saved).unwrap();
    assert_eq!(
        p.record_plan().unwrap().lanes,
        restored.record_plan().unwrap().lanes
    );
}
