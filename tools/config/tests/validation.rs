use ss_config::*;
const H: &str = include_str!("../../../examples/minimal/hardware.toml");
const S: &str = include_str!("../../../examples/minimal/system.toml");
#[test]
fn round_trip() {
    let p = Project::parse(H, S).unwrap();
    let h = toml::to_string_pretty(&p.hardware).unwrap();
    let s = toml::to_string_pretty(&p.system).unwrap();
    let q = Project::parse(&h, &s).unwrap();
    assert_eq!(
        serde_json::to_value(p).unwrap(),
        serde_json::to_value(q).unwrap()
    );
}
#[test]
fn rejects_downgrades() {
    for (key, val, code) in [
        ("Standard", "Protected", "SS401"),
        ("priority = 8", "priority = 32", "SS312"),
        ("stack_bytes = 768", "stack_bytes = 257", "SS312"),
        ("tick_hz = 1000", "tick_hz = 0", "SS303"),
        ("blink.c", "../evil.c", "SS309"),
        ("Standard", "Assured", "SS101"),
        ("priority", "priorty", "SS101"),
    ] {
        assert_eq!(
            Project::parse(H, &S.replace(key, val)).unwrap_err().code,
            code
        );
    }
    assert!(Project::parse(H, "version = 'v1'")
        .unwrap_err()
        .line
        .is_some());
}
#[test]
fn windows_and_quotas() {
    let mut p = Project::parse(H, S).unwrap();
    p.system.kernel.frame_ticks = 10;
    p.system.windows = vec![
        Window {
            app: "blink".into(),
            start_ticks: 0,
            length_ticks: 6
        };
        2
    ];
    assert_eq!(p.validate().unwrap_err().code, "SS307");
    p.system.windows.pop();
    p.system.apps[0].dynamic = Some(Dynamic {
        heap_bytes: u32::MAX,
        allocations: 1,
        entries: vec![],
        threads: 1,
        stack_bytes: 1000,
        objects: 0,
        total_bytes: 1000,
    });
    assert_eq!(p.validate().unwrap_err().code, "SS311");
}
