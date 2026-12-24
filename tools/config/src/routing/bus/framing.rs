//! Protocol fields in the master's CR2 (v1/v2) or CFG2 (v3).
//! All format decisions are host-side. Firmware writes and reads back
//! exactly one static register pair, including on reset after cancellation.
use super::{Device, Ip};
pub(super) fn bits(d: &Device, driver: &str, ip: Ip) -> Result<u32, &'static str> {
    let get = |k: &str| d.settings.get(k).copied().unwrap_or(0);
    let ti = get("ti_mode");
    let pulse = get("nss_pulse");
    let high = get("nss_high");
    let ss = get("ss_idle");
    let gap = get("data_idle");
    let swap = get("io_swap");
    let hold = d.settings.get("keep_io").copied();
    let v3 = ip == Ip::Spi3;
    if (ti | pulse | high | swap | hold.unwrap_or(0)) > 1 || (ss | gap) > 15 {
        return Err("SPI protocol flags use 0/1. ss_idle and data_idle use 0..15 SCK periods");
    }
    if d.spi_target() && ((ti | pulse | high | ss | gap) != 0 || hold.is_some()) {
        return Err("SPI slave does not generate hardware pulses or master idleness and requires active-low NSS");
    }
    if (!v3 && ((high | ss | gap | swap) != 0 || hold.is_some()))
        || swap != 0 && get("half_duplex") != 0
    {
        return Err(
            "SPI NSS polarity, idle cycles, keep_io and full-duplex I/O swap require H7 SPI v3",
        );
    }
    if (pulse | high | ti | ss) != 0 && get("hw_cs") != 1 {
        return Err("SPI pulse, TI, NSS polarity and SS setup require hw_cs=1");
    }
    if ti != 0
        && (driver == "f103"
            || (get("half_duplex") | get("lsb_first") | get("mode") | pulse | high | gap | ss) != 0)
    {
        return Err("SPI TI master requires FRF or SP, full duplex, MSB, mode=0 and protocol-controlled SCK and NSS");
    }
    if pulse != 0 && (ip == Ip::Spi1 || ip == Ip::Spi2 && get("mode") & 1 != 0 || v3 && gap < 2) {
        return Err("SPI NSS pulses require v2 with CPHA=0 or H7 with data_idle=2..15");
    }
    Ok(if v3 {
        let default = u32::from(!d.spi_target());
        hold.unwrap_or(default) << 31
            | pulse << 30
            | high << 28
            | ti << 19
            | swap << 15
            | gap << 4
            | ss
    } else {
        ti << 4 | pulse << 3
    })
}

#[cfg(test)]
mod tests {
    use super::super::{spi_words, tests::dev};
    use super::*;
    fn build(driver: &str, ip: Ip, opts: &str) -> Result<u32, &'static str> {
        let d = dev("SPI2", &format!("hw_cs=1,{opts}"));
        Ok(spi_words(&d, driver, ip, &[], 16_000_000, 32_000_000)?[2])
    }
    #[test]
    fn v1_v2_and_v3_framing_comes_from_the_ip_and_is_never_soft_nss() {
        for (driver, ip, ti) in [
            ("f103", Ip::Spi1, None),
            ("f407", Ip::Spi1, Some(16)),
            ("c031", Ip::Spi2, Some(16)),
            ("g071", Ip::Spi2, Some(16)),
            ("g474", Ip::Spi2, Some(16)),
            ("h743", Ip::Spi3, Some(1 << 19)),
        ] {
            let base = build(driver, ip, "mode=0").unwrap();
            assert_eq!(build(driver, ip, "ti_mode=1").ok().map(|x| x ^ base), ti);
            for key in ["ti_mode", "nss_pulse", "nss_high", "ss_idle"] {
                let d = dev("SPI2", &format!("no_cs=1,{key}=1"));
                assert!(spi_words(&d, driver, ip, &[], 1, 1).is_err());
            }
            for bad in [
                "ti_mode=1,lsb_first=1",
                "ti_mode=1,nss_pulse=1",
                "ti_mode=1,mode=1",
                "ti_mode=1,half_duplex=1",
                "ti_mode=2",
                "data_idle=16",
                "nss_high=2",
                "ss_idle=256",
                "io_swap=1,half_duplex=1",
                "keep_io=2",
            ] {
                assert!(build(driver, ip, bad).is_err(), "{driver} {bad}");
            }
            for mode in 0..=3 {
                let pulse = build(driver, ip, &format!("nss_pulse=1,mode={mode}"));
                assert_eq!(
                    pulse.ok().map(|x| x ^ base),
                    (ip == Ip::Spi2 && mode % 2 == 0).then_some(8)
                );
            }
        }
    }
    #[test]
    fn h7_independent_intervals_and_alternate_function_polarity() {
        let base = (1 << 22) | (1 << 29);
        for ss in 0..=15 {
            for gap in 0..=15 {
                for pulse in 0..=1 {
                    let cfg=format!("mode=0,ss_idle={ss},data_idle={gap},nss_pulse={pulse},nss_high=1,io_swap=1,keep_io=0");
                    let plan = build("h743", Ip::Spi3, &cfg).ok();
                    let bits = base | 1 << 28 | 1 << 15 | pulse << 30 | ss | gap << 4;
                    assert_eq!(plan, (pulse == 0 || gap > 1).then_some(bits));
                }
            }
        }
    }
}
