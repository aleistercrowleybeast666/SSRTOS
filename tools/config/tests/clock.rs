use ss_config::{
    chip::profile,
    clock::{Clock, Pll, Source},
    platform, Project,
};

const PARTS: [&str; 3] = ["STM32F407VET6", "STM32G474RCT6", "STM32H743ZIT6"];

fn selected(i: usize) -> Project {
    let c = profile(PARTS[i]).unwrap();
    let mut hardware = c.reference("TEST");
    let (m, n, div, cpu, ahb_div, apb1_div, voltage_scale, flash_wait_states) = [
        (8, 192, 4, 96, 1, 4, 1, 4),
        (4, 40, 2, 80, 1, 4, 1, 3),
        (16, 64, 2, 128, 2, 2, 3, 1),
    ][i];
    hardware.cpu_hz = cpu * 1_000_000;
    hardware.platform = Some("stm32".into());
    hardware.clock = Some(Clock {
        options: Default::default(),
        source: Source::PllHsi,
        hse_hz: None,
        bypass: false,
        pll: Some(Pll { m, n, div }),
        ahb_div,
        apb1_div,
        apb2_div: 2,
        voltage_scale,
        flash_wait_states,
    });
    let system = toml::from_str(include_str!("../../../examples/minimal/system.toml")).unwrap();
    Project { hardware, system }
}

#[test]
fn f407_can_gate_uses_apb1_and_not_the_timer_clock() {
    let mut p = selected(0);
    p.hardware.pins.insert("PB8".into(), "CAN1_RX".into());
    p.hardware.pins.insert("PB9".into(), "CAN1_TX".into());
    p.hardware.devices.push(
        toml::from_str(
            r#"name = "CAN1"
pins = ["PB8", "PB9"]
settings = { init = 1, external = 1 }
"#,
        )
        .unwrap(),
    );
    p.validate().unwrap();
    assert_eq!(p.rates().unwrap().peripheral_hz["CAN1"], 24_000_000);
    p.hardware.clock.as_mut().unwrap().apb1_div = 8;
    assert_eq!(p.rates().unwrap().tim_apb1_hz, 24_000_000);
    assert_eq!(p.validate().unwrap_err().code, "SS221");
}

#[test]
fn cpu_bus_and_counter_are_distinct_and_startup_is_bounded() {
    for i in 0..PARTS.len() {
        let p = selected(i);
        p.validate().unwrap();
        let c = p.rates().unwrap();
        assert_eq!(c.cpu_hz, c.systick_hz);
        assert_eq!(c.cpu_hz, c.apb1_hz * 4);
        assert_eq!(c.tim_apb1_hz, c.apb1_hz * 2);
        assert_eq!(c.budget_hz, Some(c.cpu_hz / 2));
        assert_eq!(
            c.driver_hz("TIM1", p.chip().unwrap().driver),
            Some(c.ahb_hz)
        );
        let plan = p.clock_plan().unwrap();
        assert!((8..64).contains(&plan.steps.len()));
        for [a, m, v, q, r] in plan.steps {
            assert_eq!(a % 4, 0);
            assert_eq!(v & !m, 0);
            assert_eq!(r & !q, 0);
            assert_ne!(q, 0);
            if m != 0 {
                assert!(plan.checks.contains(&[a, m, v]));
                assert_ne!(a, 0x5802480c); // board supply is not configurable
            }
        }
        let desc = platform::describe(&p.chip().unwrap()).unwrap();
        assert_eq!(desc["board_evidence"], "UNKNOWN");
        assert_eq!(desc["firmware_loading"], "static");
        assert_eq!(desc["protection_available"], true);
    }
}

#[test]
fn external_source_and_bypass_require_wiring_and_pll_consistency() {
    for i in 0..PARTS.len() {
        let mut p = selected(i);
        let x = p.hardware.clock.as_mut().unwrap();
        x.source = Source::PllHse;
        x.hse_hz = Some(16_000_000);
        if i == 2 {
            x.pll.as_mut().unwrap().m = 4;
        }
        x.bypass = true;
        p.validate().unwrap();
        let plan = p.clock_plan().unwrap();
        assert!(plan
            .checks
            .iter()
            .any(|[_, m, v]| *m == 1 << 18 && *m == *v));
        let x = p.hardware.clock.as_mut().unwrap();
        x.source = Source::Hse;
        x.pll = None;
        p.hardware.cpu_hz = 16_000_000;
        p.validate().unwrap();
        p.hardware
            .pins
            .insert(if i == 1 { "PF0" } else { "PH0" }.into(), "GPIO".into());
        assert_eq!(p.validate().unwrap_err().field, "clock.hse_hz");
        p.hardware.pins.clear();
        let x = p.hardware.clock.as_mut().unwrap();
        x.source = Source::Hsi;
        x.hse_hz = None;
        assert_eq!(p.validate().unwrap_err().field, "clock.hse_hz");
    }
}

#[test]
fn rejects_inconsistent_clock_power_device_and_plugin_claims() {
    for i in 0..PARTS.len() {
        for mutate in [
            (|c: &mut Clock| c.flash_wait_states = 0) as fn(&mut Clock),
            |c| c.voltage_scale = 0,
            |c| c.apb1_div = 3,
            |c| c.ahb_div = 32,
            |c| c.pll.as_mut().unwrap().m = 0,
            |c| c.pll.as_mut().unwrap().n = u32::MAX,
            |c| c.pll.as_mut().unwrap().div = 0,
            |c| c.pll = None,
            |c| c.source = Source::Hsi,
            |c| c.hse_hz = Some(8_000_000),
        ] {
            let mut p = selected(i);
            mutate(p.hardware.clock.as_mut().unwrap());
            let e = p.validate().unwrap_err();
            assert_eq!((e.file, e.code), ("hardware.toml", "SS221"));
            assert!(p.clock_plan().is_err());
        }
        let mut p = selected(i);
        p.hardware.cpu_hz += 1;
        assert_eq!(p.validate().unwrap_err().field, "cpu_hz");
        p.hardware.platform = Some("other".into());
        assert_eq!(p.validate().unwrap_err().code, "SS220");
    }
    let mut p = selected(1);
    p.hardware.clock.as_mut().unwrap().apb1_div = 1;
    assert_eq!(p.rates().unwrap().tim_apb1_hz, 80_000_000);
    p.hardware.clock.as_mut().unwrap().apb1_div = 2;
    assert_eq!(p.rates().unwrap().tim_apb1_hz, 80_000_000);
    p.hardware = profile("STM32F103C8T6").unwrap().reference("CPU");
    p.validate().unwrap();
    p.hardware.clock = selected(0).hardware.clock;
    // The F1 now has an adapter, but an F4 PLL is not a legal F1 PLL.
    assert_eq!(p.validate().unwrap_err().code, "SS221");
}

fn solve(i: usize, hz: u32, args: &str) -> ss_config::clock::Solution {
    let mcu = ["STM32F103C8T6", PARTS[0], PARTS[1], PARTS[2]][i];
    let r: ss_config::clock::Request = toml::from_str(&format!("cpu_hz={hz}\n{args}")).unwrap();
    let s = r.solve(profile(mcu).unwrap()).unwrap();
    assert_eq!(s.cpu_hz, hz);
    for [addr, write, val, read, expected] in &s.initialization.steps {
        assert_eq!(addr % 4, 0);
        assert_eq!(val & !write, 0);
        assert_eq!(expected & !read, 0);
    }
    s
}

#[test]
fn pll_solver_is_exact_for_f1_hsi_div2_and_hse_direct() {
    let a = solve(0, 64_000_000, "source='PLL_HSI'");
    assert_eq!(a.clock.pll.unwrap().m, 2);
    assert_eq!(a.clock.pll.unwrap().n, 16);
    assert!(a
        .initialization
        .checks
        .contains(&[0x40021004, 0x3f0000, 14 << 18]));
    let b = solve(0, 72_000_000, "source='PLL_HSE'\nhse_hz=8000000");
    assert_eq!(b.rates.apb1_hz, 36_000_000);
    assert_eq!(b.rates.apb2_hz, 72_000_000);
    assert_eq!(b.rates.tim_apb1_hz, 72_000_000);
    assert!(b
        .initialization
        .checks
        .contains(&[0x40021004, 0x3f0000, (7 << 18) | (1 << 16)]));
    assert!(b.initialization.checks.contains(&[0x40022000, 0x17, 0x12]));
    assert_eq!(solve(0, 1_000_000, "source='HSI'").clock.ahb_div, 8);
}

#[test]
fn faster_profiles_and_transition_guards() {
    let f = solve(
        1,
        168_000_000,
        "source='PLL_HSE'\nhse_hz=25000000\n[options]\nvdd_min_mv=3000\ntolerance_ppm=25",
    );
    assert_eq!(f.rates.assumed_cpu_hz, Some([167995800, 168004200]));
    assert_eq!(
        (
            f.clock.flash_wait_states,
            f.clock.apb1_div,
            f.clock.apb2_div
        ),
        (5, 4, 2)
    );
    let g = solve(2, 170_000_000, "source='PLL_HSI'");
    assert_eq!(g.rates.pll_vco_hz, Some(340_000_000));
    assert_eq!(g.clock.flash_wait_states, 4);
    assert!(g.initialization.checks.contains(&[0x40007080, 256, 0]));
    assert_eq!(
        g.initialization
            .steps
            .iter()
            .filter(|s| s[0] == 0x40021008 && s[4] == 0x8c)
            .count(),
        16
    );
    assert!(g
        .initialization
        .steps
        .ends_with(&[[0x40021008, 0xf0, 0, 0xf0, 0]]));
    let h = solve(
        3,
        400_000_000,
        "source='PLL_HSI'\n[options]\nconfirm_ldo=true",
    );
    assert_eq!(
        (h.rates.ahb_hz, h.rates.apb1_hz, h.rates.apb2_hz),
        (200000000, 100000000, 100000000)
    );
    assert!(h.initialization.checks.contains(&[0x52002000, 0x3f, 0x22]));
    let pre = h
        .initialization
        .steps
        .iter()
        .position(|s| s == &[0x5802480c, 0, 0, 3, 2])
        .unwrap();
    let lock = h
        .initialization
        .steps
        .iter()
        .position(|s| s == &[0x5802480c, 4, 0, 4, 0])
        .unwrap();
    assert!(pre < lock);
    assert!(h
        .initialization
        .steps
        .iter()
        .all(|s| s[0] != 0x5802480c || s[1] & 3 == 0));
    let c = solve(3, 128_000_000, "source='PLL_CSI'\napb1_hz=16000000");
    assert_eq!(c.rates.apb1_hz, 16_000_000);
    assert!(c
        .initialization
        .checks
        .contains(&[0x58024400, 1 << 8, 1 << 8]));
    assert_eq!(solve(3, 4000000, "source='CSI'").rates.sys_hz, 4000000);
    assert_eq!(
        solve(1, 50000000, "source='HSE'\nhse_hz=50000000\nbypass=true")
            .rates
            .input_hz,
        50000000
    );
}

#[test]
fn no_silent_rounding_or_supply_assumptions() {
    for (part, hz, args) in [
        ("STM32F103C8T6", 72000000u32, "source='PLL_HSI'"),
        (PARTS[0], 168000000, "source='PLL_HSI'"),
        (
            PARTS[0],
            96000000,
            "source='PLL_HSI'\n[options]\nvdd_min_mv=1500",
        ),
        (PARTS[0], 50000000, "source='HSE'\nhse_hz=50000000"),
        (PARTS[1], 170000001, "source='PLL_HSI'"),
        (PARTS[1], 170000000, "source='PLL_HSI'\napb1_hz=1234"),
        (PARTS[1], 4000000, "source='CSI'"),
        (PARTS[2], 400000000, "source='PLL_HSI'"),
        (
            PARTS[2],
            400000000,
            "source='PLL_HSI'\n[options]\nconfirm_ldo=true\ntolerance_ppm=1000000",
        ),
        (PARTS[2], 4294967295, "source='PLL_HSI'"),
        (PARTS[1], 0, "source='PLL_HSE'\nhse_hz=0"),
    ] {
        let r: ss_config::clock::Request = toml::from_str(&format!("cpu_hz={hz}\n{args}")).unwrap();
        assert!(
            r.solve(profile(part).unwrap()).is_err(),
            "{part}: {hz} {args}"
        )
    }
}
