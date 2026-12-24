//! C0/G0 share RCC offsets but not their PLL, reset clocks or backup writes.
use super::*;

fn target(name: &str) -> &'static Chip<'static> {
    crate::chip::profile(name).unwrap()
}
fn request(cpu_hz: u32, source: Source) -> Request {
    Request {
        cpu_hz,
        source,
        hse_hz: None,
        bypass: false,
        options: Options::default(),
        ahb_hz: None,
        apb1_hz: None,
        apb2_hz: None,
        peripheral_hz: BTreeMap::new(),
    }
}
#[test]
fn compact_internal_sources_and_transitions() {
    let c = target("STM32C071FBP6");
    assert_eq!(c.reference("r").clock_rates(c).unwrap().cpu_hz, 12_000_000);
    let mut q = request(48_000_000, Source::Hsi);
    q.options.hsiker_div = Some(3);
    q.apb1_hz = Some(24_000_000);
    q.peripheral_hz.insert("I2C1".into(), 16_000_000);
    let s = q.solve(c).unwrap();
    assert_eq!(s.rates.domains["HSIKER"], 16_000_000);
    assert_eq!(s.rates.selected["I2C1"], "HSIKER");
    assert_eq!(s.clock.apb2_div, 2);
    let steps = s.initialization.steps;
    let reg = |a, m| steps.iter().position(|v| v[0] == a && v[1] == m).unwrap();
    assert!(reg(0x40022000, 7) < reg(0x40021008, 0x7f00));
    let switch = reg(0x40021000, 0x38fc);
    assert!(reg(0x40021008, 0x7f00) < switch);
    assert_eq!(steps[switch][2], 2 << 5);
    assert!(steps.iter().all(|s| s[0] != 0x4002100c));
    q.apb2_hz = Some(12_000_000);
    assert!(q.solve(c).is_err());
    let q = request(16_000_000, Source::Hsi);
    assert_eq!(q.solve(c).unwrap().clock.options.sys_div, Some(3));
    let small = target("STM32C031F4P6");
    assert!(q.solve(small).is_err());
    assert!(request(48_000_000, Source::PllHsi).solve(c).is_err());
    assert_eq!(
        request(12_000_000, Source::Hsi)
            .solve(small)
            .unwrap()
            .clock
            .options
            .hsi_div,
        Some(4)
    );
}

#[test]
fn compact_pll_and_common_apb() {
    let g = target("STM32G071KBT6");
    let mut q = request(64_000_000, Source::PllHsi);
    q.options.outputs.insert("PLL1P".into(), 4);
    q.options.outputs.insert("PLL1Q".into(), 8);
    let s = q.solve(g).unwrap();
    assert_eq!(s.rates.domains["PLL1R"], 64_000_000);
    assert_eq!(s.rates.domains["PLL1Q"], 16_000_000);
    assert_eq!(s.rates.domains["PLL1P"], 32_000_000);
    assert_eq!(s.clock.flash_wait_states, 2);
    assert!(s
        .initialization
        .checks
        .contains(&[0x4002100c, 0xff3f7f73, 0x3f070802]));
    let mut w = s.clock;
    w.flash_wait_states = 1;
    assert!(check(g, w).is_err());
    q.options.hsi_div = Some(4);
    assert!(q.solve(g).is_err());
    let mut q = request(8_000_000, Source::Hse);
    q.hse_hz = Some(8_000_000);
    assert!(q.solve(g).is_err());
    let c = target("STM32C031F6P6");
    assert!(q.solve(c).is_ok());
    q.options.lse_hz = Some(32768);
    assert!(q.solve(c).is_err());
    let big = target("STM32C031C6T6");
    assert!(q
        .solve(big)
        .unwrap()
        .initialization
        .checks
        .contains(&[0x40022020, 1 << 21, 1 << 21]));
}

#[test]
fn compact_ioc_aliases_and_clock_crosscheck() {
    let raw="Mcu.CPN=STM32G071KBT6\nPA9\\ [PA11].Signal=USART1_TX\nPA10\\ [PA12].Signal=USART1_RX\nRCC.HSI_VALUE=16000000\nRCC.SYSCLKFreq_VALUE=16000000\n";
    let q = crate::ioc::parse(raw, None, &["USART1"]).unwrap();
    assert_eq!(q.clock_review.status, "derived");
    assert_eq!(
        q.hardware.pin_routing(target("STM32G071KBT6")).unwrap(),
        (24, 24)
    );
    let q = crate::ioc::parse(raw, None, &[]).unwrap();
    assert_eq!(
        q.hardware.pin_routing(target("STM32G071KBT6")).unwrap(),
        (0, 0)
    );
    let bad =
        crate::ioc::parse(&(raw.to_string() + "PA11.Signal=GPIO_Input\n"), None, &[]).unwrap();
    assert!(!bad.conflicts.is_empty());
    let raw="Mcu.CPN=STM32C071FBP6\nRCC.HSI_VALUE=48000000\nRCC.SYSCLKFreq_VALUE=48000000\nRCC.HSIDiv=RCC_HSI_DIV1\nRCC.HSISYSCLKDivider=RCC_HSI_DIV1\n";
    let q = crate::ioc::parse(raw, None, &[]).unwrap();
    assert_eq!(q.hardware.cpu_hz, 48_000_000);
    assert_eq!(q.clock_review.status, "derived");
    for extra in [
        "RCC.APBFreq_Value=24000000",
        "RCC.HSIKERCLKDivider=RCC_HSIKER_DIV0",
    ] {
        assert_eq!(
            crate::ioc::parse(&(raw.to_string() + extra), None, &[])
                .unwrap()
                .clock_review
                .status,
            "unsupported"
        );
    }
    let bad = crate::ioc::parse(
        &(raw.to_string() + "PB4.Signal=GPIO_Input\nPB3.Signal=GPIO_Output\n"),
        None,
        &[],
    )
    .unwrap();
    assert!(!bad.conflicts.is_empty());
}
