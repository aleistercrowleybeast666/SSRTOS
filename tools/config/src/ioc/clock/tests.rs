//! All examples are synthetic key/value pairs, not vendor files.
use super::super::{parse_board, Import};
use super::*;
fn check(part: &str, raw: &str, b: Board) -> Import {
    parse_board(&format!("Mcu.CPN={part}\n{raw}"), None, &[], b).unwrap()
}
fn valid(report: Import) -> crate::clock::Rates {
    assert_eq!(
        report.clock_review.status, "derived",
        "{:?}",
        report.clock_review
    );
    let hw = report.hardware;
    hw.clock_rates(crate::chip::profile(&hw.mcu).unwrap())
        .unwrap()
}
fn bad(report: Import, reason: &str) {
    assert_eq!(report.clock_review.status, "unsupported");
    assert!(report.hardware.clock.is_none());
    assert!(
        report.clock_review.message.contains(reason),
        "{:?}",
        report.clock_review
    )
}

#[test]
fn f1_mul_and_explicit_clock_facts() {
    let m = "STM32F103C8T6";
    let raw = "PD0-OSC_IN.Signal=RCC_OSC_IN
PD1-OSC_OUT.Signal=RCC_OSC_OUT
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_PLLCLK
RCC.PLLMUL=RCC_PLL_MUL9
RCC.PLLSourceVirtual=RCC_PLLSOURCE_HSE
RCC.APB1CLKDivider=RCC_HCLK_DIV2
RCC.SYSCLKFreq_VALUE=72000000
RCC.USBCLKSource=RCC_USBCLKSOURCE_PLL_DIV1_5";
    bad(
        check(m, raw, Board::default()),
        "external oscillator frequency",
    );
    let b = Board {
        hse_hz: Some(8_000_000),
        ..Board::default()
    };
    let r = valid(check(m, raw, b.clone()));
    assert_eq!(
        (
            r.sys_hz,
            r.tim_apb1_hz,
            r.flash_wait_states,
            r.selected["USB"].as_str()
        ),
        (72_000_000, 72_000_000, Some(2), "PLL1_1P5")
    );
    bad(
        check(
            m,
            raw,
            Board {
                hse_mode: Some("bypass".into()),
                ..b.clone()
            },
        ),
        "bypass conflicts",
    );
    bad(
        check(m, &format!("{raw}\nRCC.HSE_VALUE=16000000"), b),
        "disagree",
    );
    let hsi = raw
        .replace("_HSE", "_HSI_DIV2")
        .replace("72000000", "36000000")
        .replace("RCC.USBCLKSource=RCC_USBCLKSOURCE_PLL_DIV1_5", "");
    assert_eq!(valid(check(m, &hsi, Board::default())).cpu_hz, 36_000_000);
}

#[test]
fn f4_omitted_factors_and_vdd_must_be_unambiguous() {
    let m = "STM32F407VET6";
    let raw = "RCC.SYSCLKSource=RCC_SYSCLKSOURCE_PLLCLK
RCC.APB1CLKDivider=RCC_HCLK_DIV4
RCC.APB2CLKDivider=RCC_HCLK_DIV2
RCC.SYSCLKFreq_VALUE=168000000
RCC.HSE_VALUE=25000000
RCC.PLLM=8
RCC.PLLN=168
RCC.PLLQ=7
RCC.PLLQCLKFreq_Value=48000000
RCC.VCOInputFreq_Value=2000000
RCC.VCOOutputFreq_Value=336000000";
    let b = Board {
        vdd_min_mv: Some(2700),
        ..Board::default()
    };
    bad(check(m, raw, Board::default()), "vdd_min_mv");
    let p = check(m, raw, b.clone());
    assert!(p
        .clock_review
        .assumptions
        .iter()
        .any(|s| s.contains("PLL_HSI")));
    let r = valid(p);
    assert_eq!(
        (r.sys_hz, r.domains["PLL1Q"], r.flash_wait_states),
        (168_000_000, 48_000_000, Some(5))
    );
    bad(
        check(m, &raw.replace("25000000", "16000000"), b.clone()),
        "ambiguous",
    );
    bad(
        check(m, &raw.replace("168000000", "167000000"), b.clone()),
        "no PLL",
    );
    bad(check(m, &raw.replace("48000000", "47000000"), b), "PLLQCLK");
}

#[test]
fn g4_boost_and_peripheral_fields() {
    let m = "STM32G474RET6";
    let raw = "RCC.SYSCLKSource=RCC_SYSCLKSOURCE_PLLCLK
RCC.PLLSourceVirtual=RCC_PLLSOURCE_HSI
RCC.PLLM=RCC_PLLM_DIV4
RCC.PLLN=85
RCC.PLLR=RCC_PLLR_DIV2
RCC.PLLQ=RCC_PLLQ_DIV4
RCC.USART1ClockSelection=RCC_USART1CLKSOURCE_HSI
RCC.FDCANClockSelection=RCC_FDCANCLKSOURCE_PLL
RCC.RTCClockSelection=RCC_RTCCLKSOURCE_LSI
RCC.USBCLOCKSelection=RCC_USBCLKSOURCE_HSI48";
    let r = valid(check(m, raw, Board::default()));
    assert_eq!(r.operating_point, Some("range1_boost"));
    assert_eq!(
        (
            r.cpu_hz,
            r.domains["LSI"],
            r.domains["PLL1Q"],
            r.domains["HSI48"]
        ),
        (170_000_000, 32_000, 85_000_000, 48_000_000)
    );
    bad(
        check(
            m,
            &format!("{raw}\nRCC.HSI48State=RCC_HSI48_OFF"),
            Board::default(),
        ),
        "disabled",
    );
    bad(
        check(m, &raw.replace("_HSI48", "_HSI"), Board::default()),
        "cannot supply USB",
    );
}

#[test]
fn h7_direct_hsi_explains_bus_overflow_without_assuming_wiring() {
    let m = "STM32H743BIT6";
    let raw = "RCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI";
    let review = check(m, raw, Board::default());
    for reason in ["apb1_div", "APB1", "64000000", "45000000", "divider", "--ldo"] {
        assert!(review.clock_review.message.contains(reason));
    }
    bad(review, "vos3");
    let div = format!("{raw}\nRCC.AHBCLKDivider=RCC_HCLK_DIV2");
    assert_eq!(valid(check(m, &div, Board::default())).ahb_hz, 32_000_000);
    let board = Board { confirm_ldo: true, ..Board::default() };
    assert_eq!(valid(check(m, raw, board)).ahb_hz, 64_000_000);
}

#[test]
fn h7_aux_shared_clocks_and_disallowed_features() {
    let m = "STM32H743ZIT6";
    let raw = "RCC.SYSCLKSource=RCC_SYSCLKSOURCE_PLLCLK
RCC.HSIDiv=RCC_PLLSAIDIVR_1
RCC.PLL1Source=RCC_PLLSOURCE_CSI
RCC.PLLM1=1
RCC.PLLN1=200
RCC.PLLP1=2
RCC.PLL2M=1
RCC.PLL2N=100
RCC.PLL2P=4
RCC.PLL3M=1
RCC.PLL3N=100
RCC.PLL3R=8
RCC.I2C123ClockSelection=RCC_I2C123CLKSOURCE_PLL3
RCC.SPI123ClockSelection=RCC_SPI123CLKSOURCE_PLL2
RCC.AHBCLKDivider=RCC_HCLK_DIV2
RCC.APB1CLKDivider=RCC_HCLK_DIV2
RCC.APB2CLKDivider=RCC_HCLK_DIV2
RCC.D1PPRE=RCC_HCLK_DIV2
RCC.D3PPRE=RCC_HCLK_DIV2";
    let b = Board {
        confirm_ldo: true,
        ..Board::default()
    };
    bad(check(m, raw, Board::default()), "LDO");
    let r = valid(check(m, raw, b.clone()));
    assert_eq!(
        (r.cpu_hz, r.ahb_hz, r.domains["PLL2P"], r.domains["PLL3R"]),
        (400_000_000, 200_000_000, 100_000_000, 50_000_000)
    );
    bad(
        check(m, &format!("{raw}\nRCC.PLL2FRACN=1"), b.clone()),
        "fractional",
    );
    bad(
        check(
            m,
            &format!("{raw}\nRCC.SPI1ClockSelection=RCC_SPI123CLKSOURCE_CLKP"),
            b,
        ),
        "conflicting SPI123",
    );
}

#[test]
fn inactive_f1_output_pull_is_reported_input_pull_is_real() {
    let r=check("STM32F103C8T6","PA4.Signal=GPIO_Output\nPA4.GPIO_PuPd=GPIO_PULLUP\nPA1.Signal=GPIO_Input\nPA1.GPIO_PuPd=GPIO_PULLUP",Board::default());
    assert_eq!(r.hardware.devices[0].settings["pull_up"], 2);
    assert_eq!(r.parameters["PA4.GPIO_PuPd"], "GPIO_PULLUP");
    assert!(r
        .warnings
        .iter()
        .any(|s| s.contains("PA4") && s.contains("cannot provide")));
}
