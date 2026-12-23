use ss_config::{
    chip::profile,
    clock::{check, Clock, Request, Solution},
};

fn solve(part: &str, text: &str) -> Solution {
    let request: Request = toml::from_str(text).unwrap();
    let c = profile(part).unwrap();
    let v = request.solve(c).unwrap();
    let again = check(
        c,
        toml::from_str::<Clock>(&toml::to_string(&v.clock).unwrap()).unwrap(),
    )
    .unwrap();
    assert_eq!(again.initialization.steps, v.initialization.steps);
    for &[a, w, val, q, r] in &v.initialization.steps {
        assert_eq!((a & 3, w & val, q & r), (0, val, r));
        assert!(q != 0);
    }
    v
}
const H: &str = "STM32H743ZIT6";
const G: &str = "STM32G474RET6";
const F: &str = "STM32F407VET6";
#[test]
fn shared_selectors_h7_automatic_secondary_pll() {
    let a = solve(
        H,
        r#"
source="PLL_HSI"
cpu_hz=400000000
[options]
confirm_ldo=true
lse_hz=32768
[peripheral_hz]
SPI2=60000000
SPI1=60000000
FDCAN1=40000000
SDMMC1=32000000
I2C3=16000000
USART2=64000000
USB=48000000
RTC=32768
"#,
    );
    let r = a.rates;
    assert_eq!(r.driver_hz("SPI3", "h743"), Some(60_000_000));
    assert_eq!(r.driver_hz("I2C1", "h743"), Some(16_000_000));
    assert_eq!(r.driver_hz("UART8", "h743"), Some(64_000_000));
    assert_eq!(r.driver_hz("RTC", "h743"), Some(32768));
    assert_eq!(r.driver_hz("SDMMC1", "h743"), Some(32_000_000));
    assert_eq!(r.driver_hz("USB", "h743"), Some(48_000_000));
    assert_eq!(r.driver_hz("FDCAN1", "h743"), Some(40_000_000));
    assert!(a.clock.options.pll2.is_some());
    let fields = &a.initialization.checks;
    assert!(fields.contains(&[0x58024470, 0x8300, 0x8100]));
    assert!(fields
        .iter()
        .all(|[a, m, _]| *a != 0x58024470 || m & (1 << 16) == 0));
    assert!(a
        .initialization
        .steps
        .iter()
        .any(|[a, m, ..]| *a == 0x58024400 && m & (1 << 26) != 0));
}

#[test]
fn request_independent_oscillators_and_real_usb_divisors() {
    let f1 = solve(
        "STM32F103C8T6",
        r#"
source="PLL_HSE"
hse_hz=8000000
cpu_hz=72000000
[peripheral_hz]
USB=48000000
RTC=40000
"#,
    );
    assert_eq!(f1.rates.selected["USB"], "PLL1_1P5");
    assert!(f1.initialization.checks.contains(&[0x40021024, 1, 1]));
    let f4 = solve(
        F,
        r#"
source="PLL_HSI"
cpu_hz=96000000
[peripheral_hz]
USB=48000000
SDIO=48000000
"#,
    );
    assert_eq!(f4.clock.options.outputs["PLL1Q"], 4);
    assert_eq!(f4.rates.driver_hz("SDIO", "f407"), Some(48_000_000));
    let g = solve(
        G,
        r#"
source="PLL_HSI"
cpu_hz=170000000
[peripheral_hz]
USB=48000000
I2C2=16000000
USART2=85000000
LPTIM1=32000
FDCAN1=85000000
"#,
    );
    assert_eq!(g.clock.apb1_div, 2);
    assert_eq!(g.rates.selected["I2C2"], "HSI");
    assert_eq!(g.rates.selected["LPTIM1"], "LSI");
    assert!(g.initialization.checks.contains(&[0x40021098, 2, 2]));
    assert!(g.initialization.checks.contains(&[0x40021094, 2, 2]));
}

#[test]
fn auxiliary_pll_outputs_match_ccipr_and_analog_configuration() {
    let h = solve(
        H,
        r#"
source="PLL_HSI"
cpu_hz=128000000
[options]
pll2={m=8,n=48,p=12,q=6,r=12}
pll3={m=16,n=60,p=10,q=5,r=15}
outputs={PLL1Q=8,PLL1R=4}
kernels={SPI123="PLL2P", SPI45="PLL2Q", I2C1="PLL3R", USB="PLL3Q",ADC="PLL2P"}
"#,
    );
    for (name, value) in [("PLL2P", 32), ("PLL2Q", 64), ("PLL3Q", 48), ("PLL3R", 16)] {
        assert_eq!(h.rates.domains[name], value * 1_000_000);
    }
    let adc = &h.rates.adc["ADC1"];
    assert_eq!((adc.hz, adc.divisor, adc.control), (16_000_000, 2, 4));
    assert!(h.initialization.checks.contains(&[
        0x58024438,
        0x7f7fffff,
        47 | (11 << 9) | (5 << 16) | (11 << 24)
    ]));
    let g = solve(
        G,
        r#"
source="PLL_HSI"
cpu_hz=120000000
[options]
outputs={PLL1Q=6,PLL1P=8}
kernels={ADC12="PLL1P",FDCAN1="PLL1Q"}
"#,
    );
    assert_eq!(g.rates.adc["ADC1"].hz, 30_000_000);
    assert_eq!(g.rates.driver_hz("FDCAN1", "g474"), Some(40_000_000));
    let f = solve(
        F,
        r#"
source="PLL_HSE"
hse_hz=8000000
cpu_hz=96000000
[options]
i2s={m=8,n=192,r=4}
kernels={I2S="I2SR"}
"#,
    );
    assert_eq!(f.rates.domains["I2SR"], 48_000_000);
    assert!(f
        .initialization
        .checks
        .contains(&[0x40023884, 0x70007fc0, 0x40003000]));
}

#[test]
fn bad_muxes_secondary_clocks_and_impossible_rates_fail() {
    for (part, body) in [
        (H, "[options]\nkernels={SPI2='PER',SPI3='PLL2P'}"),
        (G, "[options]\nkernels={RTC='LSE'}"),
        (H, "[options]\npll2={m=0,n=48,p=2}"),
        (H, "[options]\npll2={m=8,n=48,p=1}"),
        (G, "[options]\nenable=['MSI']"),
        (G, "[options]\noutputs={PLL1Q=3}"),
        (F, "[options]\nkernels={USB='HSI48'}"),
        (H, "[options]\nkernels={RTC='HSI'}"),
        (H, "[peripheral_hz]\nSPI1=20000000\nSPI2=40000000"),
        (H, "[peripheral_hz]\nUSB=12345"),
        (H, "[peripheral_hz]\nUSART989=4000000"),
        (H, "[peripheral_hz]\nSPI3=0"),
    ] {
        let r: Request =
            toml::from_str(&format!("cpu_hz=96000000\nsource='PLL_HSI'\n{body}")).unwrap();
        assert!(r.solve(profile(part).unwrap()).is_err(), "{part} {body}")
    }
}
