//! Convert explicit protocol controls without assuming a GPIO chip select.
//! Cube templates may retain NSSP even when the output is inactive.
use crate::Device;

fn cycles(value: &str, prefix: &str) -> Option<u32> {
    let value = value.strip_prefix(prefix)?.strip_suffix("CYCLE")?;
    if value.len() != 2 || !value.bytes().all(|v| v.is_ascii_digit()) {
        return None;
    }
    value.parse().ok().filter(|&n| n <= 15)
}
pub(super) fn framing(k: &str, v: &str) -> Option<(&'static str, Option<u32>)> {
    let (name, stem) = match k {
        "TIMode" => ("ti_mode", "SPI_TIMODE_"),
        "NSSPMode" => ("nss_pulse", "SPI_NSS_PULSE_"),
        "IOSwap" => ("io_swap", "SPI_IO_SWAP_"),
        "MasterKeepIOState" => ("keep_io", "SPI_MASTER_KEEP_IO_STATE_"),
        "MasterSSIdleness" => return Some(("ss_idle", cycles(v, "SPI_MASTER_SS_IDLENESS_"))),
        "MasterInterDataIdleness" => {
            return Some(("data_idle", cycles(v, "SPI_MASTER_INTERDATA_IDLENESS_")))
        }
        "NSSPolarity" => {
            return Some((
                "nss_high",
                match v {
                    "SPI_NSS_POLARITY_HIGH" => Some(1),
                    "SPI_NSS_POLARITY_LOW" => Some(0),
                    _ => None,
                },
            ))
        }
        _ => return None,
    };
    Some((
        name,
        match v.strip_prefix(stem) {
            Some("ENABLE") => Some(1),
            Some("DISABLE") => Some(0),
            _ => None,
        },
    ))
}

pub(super) fn normalize(d: &mut Device, driver: &str, warnings: &mut Vec<String>) {
    let ti = d.settings.get("ti_mode") == Some(&1);
    let v3 = driver == "h743";
    let slave = d.spi_target();
    if ti && d.settings.get("mode").is_some_and(|v| *v != 0) {
        d.settings.remove("mode");
        warnings.push(format!(
            "{}: TI controls SPI polarity and phase. Motorola mode was inactive in the source",
            d.name
        ))
    }
    let soft = d.settings.get("hw_cs") != Some(&1);
    let no_pulse = if v3 {
        d.settings.get("data_idle").copied().unwrap_or(0) < 2
    } else {
        d.settings.get("mode").is_some_and(|v| v & 1 != 0)
    };
    if d.settings.get("nss_pulse") == Some(&1) && (ti || soft || slave || no_pulse) {
        d.settings.remove("nss_pulse");
        warnings.push(format!("{}: source NSSP setting has no ordinary pulse here. Check hardware NSS, protocol, CPHA and H7 inter-data interval",d.name))
    }
    if slave && d.settings.get("keep_io") == Some(&0) {
        d.settings.remove("keep_io");
    }
    for k in [
        "ti_mode",
        "nss_pulse",
        "io_swap",
        "ss_idle",
        "data_idle",
        "nss_high",
    ] {
        if d.settings.get(k) == Some(&0) {
            d.settings.remove(k);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::super::parse;
    #[test]
    fn cube_pulse_defaults_and_incompatible_protocol_requests() {
        let src="Mcu.CPN=STM32H743ZIT6\nSPI1.NSSPMode=SPI_NSS_PULSE_ENABLE\nSPI1.NSS=SPI_NSS_HARD_OUTPUT\nSPI1.MasterSSIdleness=SPI_MASTER_SS_IDLENESS_07CYCLE\nSPI1.MasterInterDataIdleness=SPI_MASTER_INTERDATA_IDLENESS_03CYCLE\nSPI1.NSSPolarity=SPI_NSS_POLARITY_HIGH\nSPI1.IOSwap=SPI_IO_SWAP_ENABLE\nSPI1.MasterKeepIOState=SPI_MASTER_KEEP_IO_STATE_DISABLE\n";
        let m = parse(src, None, &["SPI1"]).unwrap();
        let plan = &m.hardware.devices[0].settings;
        for (k, v) in [
            ("nss_pulse", 1),
            ("hw_cs", 1),
            ("ss_idle", 7),
            ("data_idle", 3),
            ("nss_high", 1),
            ("io_swap", 1),
            ("keep_io", 0),
        ] {
            assert_eq!(plan[k], v)
        }
        for bad in [
            src.replace("_07CYCLE", "_16CYCLE"),
            src.replace("SPI_IO_SWAP_ENABLE", "SPI_IO_SWAP_YES"),
            src.replace("SPI_NSS_PULSE_ENABLE", "unknown"),
            format!("{src}SPI1.CRCCalculation=SPI_CRCCALCULATION_ENABLE"),
        ] {
            assert!(!parse(&bad, None, &["SPI1"]).unwrap().conflicts.is_empty())
        }
        for inactive in [
            src.replace("03CYCLE", "01CYCLE"),
            src.replace("HARD_OUTPUT", "SOFT"),
            format!("{src}SPI1.TIMode=SPI_TIMODE_ENABLE"),
        ] {
            let m = parse(&inactive, None, &["SPI1"]).unwrap();
            assert!(!m.hardware.devices[0].settings.contains_key("nss_pulse"));
            assert!(m.warnings.iter().any(|s| s.contains("source NSSP")));
        }
    }
}
