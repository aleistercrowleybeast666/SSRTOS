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
fn portable_input_files() {
    for name in [
        "aux.c",
        "PRN.rs",
        "driver/NuL.bin.c",
        "con/module.c",
        "test/COM5.rs",
        "Lpt9.c",
        "dotted./init.c",
    ] {
        let error = Project::parse(H, &S.replace("blink.c", name)).unwrap_err();
        assert_eq!(error.code, "SS309");
        assert_eq!(error.field, "apps[0].sources");
    }
    for name in [
        "auxiliary.c",
        "Com10.rs",
        "driver/serial.c",
        "lpt10/module.rs",
        "app.nul.c",
    ] {
        Project::parse(H, &S.replace("blink.c", name)).unwrap();
    }
}

#[test]
fn exported_schemas_are_current() {
    for (name, schema) in schemas() {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../sdk/schema")
            .join(format!("{name}.schema.json"));
        let saved = std::fs::read_to_string(path).unwrap();
        assert_eq!(
            serde_json::from_str::<serde_json::Value>(&saved).unwrap(),
            serde_json::to_value(schema).unwrap(),
            "run cargo run -p ss-config --bin ss-schema to update {name}"
        );
    }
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

#[test]
fn device_routes_require_matching_pads_irqs_and_dma_channels() {
    const HW: &str = include_str!("../../../tests/hardware/f407/hardware.toml");
    const SYS: &str = include_str!("../../../tests/hardware/f407/system.toml");
    let p = Project::parse(HW, SYS).unwrap();
    let uart = p.resolve_devices().unwrap().remove(0);
    assert_eq!(uart.pins[0].af, 7);
    assert!(uart.dma);
    for (source, bad) in [
        ("USART2_TX", "USART2_RX"),
        ("DMA1_Stream6_Channel4", "DMA1_Stream6_Channel5"),
        ("irq = 38", "irq = 17"),
        ("init=1", "init=0"),
        ("baud=115200", "freq=115200"),
    ] {
        assert_eq!(
            Project::parse(&HW.replace(source, bad), SYS)
                .unwrap_err()
                .code,
            "SS208"
        );
    }
    assert_eq!(
        Project::parse(HW, &SYS.replace("\"write\",", ""))
            .unwrap_err()
            .code,
        "SS316"
    );
}

#[test]
fn shell_registry_and_optional_services_obey_policy() {
    const HW: &str = include_str!("../../../tests/simulation/shell/hardware.toml");
    const SYS: &str = include_str!("../../../tests/simulation/shell/system.toml");
    let p = Project::parse(HW, SYS).unwrap();
    assert_eq!(p.shell_owner(), Some(0));
    for (from, to, code) in [
        ("shell_admin = true", "shell_admin = false", "SS321"),
        ("shell = \"console\"", "shell = \"missing\"", "SS328"),
        ("work_queue = 4", "work_queue = 65535", "SS328"),
        ("welcome.txt", "../flash", "SS328"),
        ("initial=2", "initial=20", "SS328"),
        ("argument = \"u32\"", "argument = \"pointer\"", "SS321"),
        ("Sensor_SetScale", "ss_arch_fault", "SS321"),
        (
            "watchdog_apps = [\"sensor\"]",
            "watchdog_apps = []",
            "SS328",
        ),
        (
            "sources = [\"sensor.c\"]",
            "sources = [\"sensor.rs\"]\nlibraries=[\"udp\"]",
            "SS329",
        ),
    ] {
        assert_eq!(
            Project::parse(HW, &SYS.replace(from, to)).unwrap_err().code,
            code,
            "{from}"
        );
    }
}

#[test]
fn qspi_pin_map_is_per_pad_and_read_only() {
    let hardware = format!(
        r#"version = 1
mcu = "STM32H743ZIT6"
package = "LQFP144"
board = "LXB743ZI-P1"
cpu_hz = 64000000
flash_bytes = 2097152
ram_bytes = 524288
{}"#,
        include_str!("../../../tests/hardware/stand/qspi.hw.toml")
    );
    let system = include_str!("../../../tests/hardware/stand/qspi.toml");
    let project = Project::parse(&hardware, system).unwrap();
    let qspi = &project.resolve_devices().unwrap()[0];
    assert_eq!(qspi.kind, "QuadSpi");
    let pins = qspi
        .pins
        .iter()
        .map(|p| (p.bank, p.index, p.af))
        .collect::<Vec<_>>();
    assert_eq!(
        pins,
        [
            (6, 6, 10),
            (5, 6, 9),
            (5, 7, 9),
            (5, 8, 10),
            (5, 9, 10),
            (5, 10, 9)
        ]
    );
    for bad in [
        system.replace("read\"", "write\""),
        system.replace("last = 64", "last = 65"),
    ] {
        assert!(Project::parse(&hardware, &bad).is_err());
    }
    assert!(Project::parse(&hardware.replace("PF10", "PG10"), system).is_err());
    assert!(Project::parse(
        &hardware.replace("PF9 = \"QUADSPI_BK1_IO1\"", "PF9 = \"QUADSPI_BK1_IO0\""),
        system
    )
    .is_err());
}

#[test]
fn internal_reference_requires_exact_configured_read_channels() {
    let hardware = r#"version=1
mcu="STM32G474RCT6"
package="LQFP64"
board="stand"
cpu_hz=16000000
flash_bytes=131072
ram_bytes=98304
[pins]
PA0="ADC1_IN1"
[[devices]]
name="ADC1"
irq=18
pins=["PA0"]
settings={init=1,vrefint=1}
"#;
    let system = r#"version=1
name="sampling"
mode="Standard"
[kernel]
tick_hz=1000
enforce_permissions=true
[build]
opt="s"
lto=false
lean=false
[[apps]]
name="sensor"
sources=["adc.c"]
flash_bytes=8192
ram_bytes=8192
threads=[{entry="Reference_Run",priority=2,stack_bytes=2048}]
permissions=[
{device="ADC1",rights=["read"],first=1,last=1},
{device="ADC1",rights=["read"],first=18,last=18}]
"#;
    let p = Project::parse(hardware, system).unwrap();
    let d = p.resolve_devices().unwrap();
    assert_eq!((d[0].parameter, d[0].mask, d[0].pins[0].mode), (18, 2, 3));
    for bad in [
        system.replace("first=1,last=1", "first=2,last=2"),
        system.replace("first=18", "first=1"),
        system.replace("last=18", "last=19"),
        system.replace(r#""read""#, r#""write""#),
    ] {
        assert_eq!(Project::parse(hardware, &bad).unwrap_err().code, "SS316");
    }
    for (bad, code) in [
        (hardware.replace("vrefint=1", "vrefint=2"), "SS208"),
        (hardware.replace("vrefint=1", "vrefint=0"), "SS316"),
        (hardware.replace("init=1", "init=0"), "SS316"),
    ] {
        assert_eq!(Project::parse(&bad, system).unwrap_err().code, code);
    }
}
