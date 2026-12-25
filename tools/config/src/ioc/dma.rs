//! Convert the physical channel, stream and selector together. Preserve
//! options which do not map to native transfers as review annotations.
use super::{chip::Chip, Device, Fields, Import, Note};
use crate::{flow::choices, routing, scan};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Debug, Serialize)]
pub struct Assignment {
    pub request: String,
    pub endpoint: String,
    pub slot: u8,
    pub selector: u8,
    pub circular: bool,
    pub activated: bool,
    pub legacy: Option<String>,
}
pub(super) fn suffix(name:&str) -> Option<(bool,&str)> {
    let (unit, key) = name.split_once('.')?;
    match unit {
        "Dma" | "DMA" => Some((false,key)),
        "Bdma" | "BDma" | "BDMA" => Some((true,key)),
        _ => None
    }
}

pub(super) fn slot(driver: &str, name: &str) -> Option<u8> {
    let (unit, label) = name.split_once('_')?;
    if unit == "BDMA" && driver=="h743" {
        let ch=label.strip_prefix("Channel")?;
        let n=ch.parse::<u8>().ok()?;
        return (ch.len()==1 && n<8).then(||17+n);
    }
    let base = match unit {
        "DMA1" => 0,
        "DMA2" if crate::flow::channel_count(driver)>8 => 8,
        _ => return None,
    };
    let stream = matches!(driver, "f407" | "h743");
    let number = label.strip_prefix(if stream { "Stream" } else { "Channel" })?;
    if number.len() != 1 {
        return None;
    }
    let n = number.parse::<u8>().ok()?.checked_add(u8::from(stream))?;
    (1..=crate::flow::channel_count(driver).min(8))
        .contains(&n)
        .then_some(n + base)
}
fn target(request: &str) -> Option<(&str, bool)> {
    if scan::adc(request) {
        return Some((request, false));
    }
    let (name, dir) = request.rsplit_once('_')?;
    match dir {
        "TX" => Some((name, true)),
        "RX" => Some((name, false)),
        _ => None,
    }
}
fn verify_attr(
    driver: &str,
    key: &str,
    v: &str,
    req: &str,
    selector: u8,
    tx: bool,
    width: &str,
) -> Option<bool> {
    let result = match key {
        "Channel" if driver == "f407" => {
            v.strip_prefix("DMA_CHANNEL_").unwrap_or(v).parse::<u8>() == Ok(selector)
        }
        "Request" | "RequestID" if matches!(driver, "g474" | "h743" | "c031" | "c071" | "g071") => {
            {
                let bdma = driver=="h743" && matches!(target(req).map(|(d,_)| d),Some("SPI6"|"LPUART1"|"I2C4"));
                let unit = if bdma {"BDMA"} else {"DMA"};
                v == format!("{unit}_REQUEST_{req}") || v.parse::<u8>() == Ok(selector)
            }
        }
        "Direction" => {
            v == if tx {
                "DMA_MEMORY_TO_PERIPH"
            } else {
                "DMA_PERIPH_TO_MEMORY"
            }
        }
        "MemInc" => v == "DMA_MINC_ENABLE",
        "PeriphInc" => v == "DMA_PINC_DISABLE",
        "MemDataAlignment" => v == format!("DMA_MDATAALIGN_{width}"),
        "PeriphDataAlignment" => v == format!("DMA_PDATAALIGN_{width}"),
        "FIFOMode" => v == "DMA_FIFOMODE_DISABLE",
        "MemBurst" => v == "DMA_MBURST_SINGLE",
        "PeriphBurst" => v == "DMA_PBURST_SINGLE",
        "SyncEnable" | "RequestGeneratorSignalID" | "EventEnable" => {
            matches!(v, "DISABLE" | "0" | "false")
        }
        "Mode" => {
            v == "DMA_NORMAL"
                || v == "DMA_CIRCULAR" && !tx && target(req).is_some_and(|(n, _)| routing::uart(n))
        }
        "RequestParameters" | "Instance" => true,
        _ => return None,
    };
    Some(result)
}
fn issue(out: &mut Import, k: &str, n: usize, value: &str, reason: &str, active: bool) {
    let why = format!("{k} = {value}: {reason}");
    if active {
        out.conflicts.push(why)
    } else {
        out.warnings.push(why)
    }
    out.unknown.push(Note {
        key: k.into(),
        line: n,
        value: value.into(),
        reason: reason.into(),
    })
}
pub(super) fn apply(
    fields: &Fields,
    out: &mut Import,
    devices: &mut BTreeMap<String, Device>,
    part: &Chip,
) {
    let driver = part.driver;
    let mut requests = BTreeSet::new();
    let mut channels = BTreeMap::new();
    let mut groups = BTreeMap::<(bool,&str), Vec<(&str, usize, &str)>>::new();
    let mut expected = BTreeMap::new();
    for (key, (line, v)) in fields {
        let Some((basic,rest))=suffix(key) else {
            continue;
        };
        if super::numbered(rest, "Request") {
            if expected.insert((basic,&rest[7..]), v.as_str()).is_some(){
                out.conflicts.push(format!("duplicate DMA declaration {key}"));
            }
        } else if let Some((prefix, _)) = rest.rsplit_once('.') {
            groups.entry((basic,prefix)).or_default().push((key, *line, v));
        } else if rest != "RequestsNb" {
            issue(out, key, *line, v, "unrecognized DMA property", false)
        }
    }
    let legacy_candidate = groups.keys().filter(|(_,p)| p.starts_with("USART2_")).count() == 1;
    for ((basic,prefix), entries) in groups {
        let (req, n) = prefix.split_once('.').unwrap_or((prefix, ""));
        let Some((key, line, name)) = entries
            .iter()
            .copied()
            .find(|(k, _, _)| k.ends_with(".Instance"))
        else {
            let active = target(req)
                .and_then(|(id, _)| devices.get(id))
                .is_some_and(|d| d.settings.get("init") == Some(&1));
            issue(
                out,
                prefix,
                entries[0].1,
                req,
                "DMA instance missing",
                active,
            );
            continue;
        };
        if let Some(old) = channels.insert(name, req) {
            out.conflicts
                .push(format!("DMA {name} requested by {old} and {req}"))
        }
        if !requests.insert(req)
            || expected.get(&(basic,n)).is_some_and(|s| *s != req)
            || basic && !name.starts_with("BDMA_")
            || entries
                .iter()
                .filter(|(k, _, _)| k.ends_with(".Instance"))
                .count()
                != 1
        {
            out.conflicts
                .push(format!("conflicting or duplicate DMA request {req}"));
            continue;
        }
        let Some((id, tx)) = target(req) else {
            issue(out, key, line, name, "unmapped DMA endpoint", false);
            continue;
        };
        let Some(d) = devices.get_mut(id) else {
            issue(
                out,
                key,
                line,
                name,
                "no associated controller in IOC",
                false,
            );
            continue;
        };
        let active = d.settings.get("init") == Some(&1);
        let pin = slot(driver, name);
        let Some((index, selector)) = choices(part.dma_key(), req)
            .into_iter()
            .find(|(s, _)| Some(*s) == pin)
        else {
            issue(
                out,
                key,
                line,
                name,
                "no such DMA route in the installed chip profile",
                active,
            );
            continue;
        };
        let width = if scan::adc(id) || routing::uart(id) && d.settings.get("data_bits")==Some(&9) {
            "HALFWORD"
        } else if routing::spi(id) {
            match d.settings.get("data_bits").copied().unwrap_or(8) {
                0..=8 => "BYTE",
                9..=16 => "HALFWORD",
                _ => "WORD",
            }
        } else {
            "BYTE"
        };
        let mut circular = false;
        let mut valid = true;
        for (k, l, v) in entries {
            let attr = k.rsplit('.').next().unwrap();
            match verify_attr(driver, attr, v, req, selector, tx, width) {
                Some(false) => {
                    valid = false;
                    issue(
                        out,
                        k,
                        l,
                        v,
                        "incompatible DMA channel, transfer format, direction or mode",
                        active,
                    )
                }
                Some(true) => {
                    if attr == "Mode" && v == "DMA_CIRCULAR" {
                        circular = true
                    }
                }
                None => out.unknown.push(Note {
                    key: k.into(),
                    line: l,
                    value: v.into(),
                    reason: "DMA property retained only, native priority and IRQ policy apply"
                        .into(),
                }),
            }
        }
        if !valid {
            continue;
        }
        let legacy = if legacy_candidate && req == "USART2_TX" && !d.uses_route(driver) {
            match (driver, index) {
                ("f407", 7) => Some("DMA1_Stream6_Channel4"),
                ("g474", 1) => Some("DMA1_Channel1_DMAMUX1_Request27"),
                ("h743", 1) => Some("DMA1_Stream0_DMAMUX1_Request44"),
                _ => None,
            }
        } else {
            None
        };
        if active {
            if let Some(route) = legacy {
                d.dma = Some(route.into())
            } else {
                let dir = if tx { "dma_tx" } else { "dma_rx" };
                d.settings.insert(dir.into(), 1);
                d.settings.insert(format!("{dir}_slot"), index.into());
                if circular {
                    d.settings.insert("dma_circular".into(), 1);
                }
            }
        } else if let Some(route) = legacy {
            out.hardware
                .external
                .insert(format!("ioc.dma.{id}"), route.into());
            out.warnings.push(format!(
                "{route} preserved as inactive until {id} is explicitly enabled"
            ));
        }
        out.dma_routes.push(Assignment {
            request: req.into(),
            endpoint: name.into(),
            slot: index,
            selector,
            circular,
            activated: active,
            legacy: legacy.map(str::to_owned),
        });
    }
    for (_, req) in expected {
        if !requests.contains(req) {
            let active = target(req)
                .and_then(|(id, _)| devices.get(id))
                .is_some_and(|d| d.settings.get("init") == Some(&1));
            issue(out, "Dma.Request", 0, req, "missing assignment", active)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ioc::parse;
    #[test]
    fn compact_mux_range_and_request_are_both_checked(){
        for (part,n) in [("C031C6T6",3),("C071KBT6",5),("G071KBT6",7)]{
            let raw=format!("Mcu.CPN=STM32{part}\nPA2.Signal=USART2_TX\nPA3.Signal=USART2_RX\nDma.Request0=USART2_RX\nDma.USART2_RX.0.Instance=DMA1_Channel{n}\nDma.USART2_RX.0.Request=DMA_REQUEST_USART2_RX\nDma.USART2_RX.0.Mode=DMA_CIRCULAR");
            let on=parse(&raw,None,&["USART2"]).unwrap();
            assert!(on.conflicts.is_empty(),"{:?}",on.conflicts);
            let d=&on.hardware.devices[0];
            assert!(d.uart_ring() && d.settings["dma_rx_slot"]==n);
            for bad in [raw.replace("DMA1_Channel","DMA2_Channel"),raw.replace(&format!("Channel{n}"),&format!("Channel{}",n+1)),raw.replace("DMA_REQUEST_USART2_RX","53")]{
                assert!(!parse(&bad,None,&["USART2"]).unwrap().conflicts.is_empty());
            }
        }
    }
    #[test]
    fn uart_dma_uses_payload_width_after_parity_conversion() {
        let raw="Mcu.CPN=STM32F407VET6\nPA2.Signal=USART2_TX\nPA3.Signal=USART2_RX\nUSART2.WordLength=UART_WORDLENGTH_9B\nDma.Request0=USART2_RX\nDma.USART2_RX.0.Instance=DMA1_Stream5\nDma.USART2_RX.0.MemDataAlignment=DMA_MDATAALIGN_HALFWORD\nDma.USART2_RX.0.PeriphDataAlignment=DMA_PDATAALIGN_HALFWORD\n";
        let parsed=|s:&str|parse(s,None,&["USART2"]).unwrap();
        let p=parsed(raw);
        assert!(p.conflicts.is_empty(),"{:?}",p.conflicts);
        assert_eq!(p.hardware.devices[0].settings["data_bits"],9);
        for bad in [raw.replace("MDATAALIGN_HALFWORD","MDATAALIGN_BYTE"),raw.replace("PDATAALIGN_HALFWORD","PDATAALIGN_BYTE")]{
            assert!(!parsed(&bad).conflicts.is_empty());
        }
        let parity=format!("{raw}USART2.Parity=UART_PARITY_EVEN\n");
        assert!(!parsed(&parity).conflicts.is_empty());
        let byte=parsed(&parity.replace("HALFWORD","BYTE"));
        assert!(byte.conflicts.is_empty());
        assert_eq!(byte.hardware.devices[0].settings["data_bits"],8);
    }
    #[test]
    fn complete_pairs_never_downgrade_to_legacy() {
        let raw="Mcu.CPN=STM32F407VET6\nMcu.IP0=USART2\nPA2.Signal=USART2_TX\nPA3.Signal=USART2_RX\nDma.Request0=USART2_RX\nDma.Request1=USART2_TX\nDma.USART2_RX.0.Instance=DMA1_Stream5\nDma.USART2_RX.0.Mode=DMA_CIRCULAR\nDma.USART2_TX.1.Instance=DMA1_Stream6\nDma.USART2_TX.1.Channel=DMA_CHANNEL_4";
        let off = parse(raw, None, &[]).unwrap();
        assert_eq!(off.dma_routes.len(), 2);
        assert!(!off.hardware.devices[0].burst());
        let on = parse(raw, None, &["USART2"]).unwrap();
        let d = &on.hardware.devices[0];
        assert!(d.uart_ring() && d.dma.is_none());
        assert_eq!(d.settings["dma_tx_slot"], 7);
        assert_eq!(d.settings["dma_rx_slot"], 6);
        assert!(on.conflicts.is_empty());
        for (a, b) in [
            ("CHANNEL_4", "CHANNEL_5"),
            ("Stream5", "Stream6"),
            ("DMA_CIRCULAR", "DMA_DOUBLE"),
            ("Request0=USART2_RX", "Request0=USART2_TX"),
        ] {
            assert!(!parse(&raw.replace(a, b), None, &["USART2"])
                .unwrap()
                .conflicts
                .is_empty())
        }
    }
    #[test]
    fn category_two_uses_physical_slots_without_phantom_channels() {
        let raw="Mcu.CPN=STM32G431RBT6\nMcu.IP0=SPI2\nDma.SPI2_RX.1.Instance=DMA2_Channel6\nDma.SPI2_TX.2.Instance=DMA1_Channel1";
        let ok = parse(raw, None, &["SPI2"]).unwrap();
        assert!(ok.conflicts.is_empty());
        assert_eq!(ok.dma_routes[0].slot, 14);
        assert_eq!(ok.dma_routes[0].selector, 12);
        assert_eq!(ok.hardware.devices[0].settings["dma_rx_slot"], 14);
        for invalid in ["DMA2_Channel8","DMA1_Channel7","DMA1_Channel8","DMA2_Channel7"] {
            assert!(!parse(&raw.replace("DMA2_Channel6", invalid), None, &["SPI2"])
                .unwrap().conflicts.is_empty());
        }
        let choices=crate::flow::catalog("g431");
        let valid:Vec<_>=(1..=6).chain(9..=14).collect();
        assert_eq!(choices["SPI2_RX"],valid.iter().map(|&n|(n,12)).collect::<Vec<_>>());
        assert_eq!(crate::flow::catalog("g474")["SPI2_RX"].len(),16);
    }
    #[test]
    fn adc_and_spi_directions_and_widths() {
        let raw="Mcu.CPN=STM32G474RET6\nMcu.IP0=ADC1\nMcu.IP1=SPI2\nDma.ADC1.0.Instance=DMA2_Channel8\nDma.ADC1.0.MemDataAlignment=DMA_MDATAALIGN_HALFWORD\nDma.ADC1.0.Request=DMA_REQUEST_ADC1\nDma.SPI2_RX.1.Instance=DMA1_Channel2\nDma.SPI2_RX.1.Direction=DMA_PERIPH_TO_MEMORY\nDma.SPI2_TX.2.Instance=DMA1_Channel4";
        let on = parse(raw, None, &["SPI2"]).unwrap();
        assert!(on.conflicts.is_empty());
        assert_eq!(on.dma_routes.len(), 3);
        assert_eq!(on.dma_routes[0].slot, 16);
        assert_eq!(on.dma_routes[0].selector, 5);
        assert!(on.dma_routes[1].activated && !on.dma_routes[0].activated);
        assert_eq!(on.hardware.devices[1].settings["dma_rx_slot"], 2);
        for (a, b) in [
            ("DMA_PERIPH_TO_MEMORY", "DMA_MEMORY_TO_PERIPH"),
            ("Channel2", "Channel9"),
            ("Channel2", "Stream1"),
        ] {
            assert!(!parse(&raw.replace(a, b), None, &["SPI2"])
                .unwrap()
                .conflicts
                .is_empty());
        }
    }
    #[test]
    fn every_installed_dma_binding_decodes_to_the_physical_slot() {
        let rows = include_str!("../../../../platform/stm32/streams.toml")
            .parse::<toml::Table>()
            .unwrap();
        let mut count = 0;
        for (family, names) in rows {
            for name in names.as_table().unwrap().keys() {
                let adapter = crate::instances::base_driver(&family);
                let options = choices(&family, name);
                assert!(!options.is_empty());
                for (n, _id) in options {
                    if n>16 {
                        assert_eq!(slot(adapter,&format!("BDMA_Channel{}",n-17)),Some(n));
                        continue;
                    }
                    let suffix = if matches!(adapter, "f407" | "h743") {
                        format!("Stream{}", (n - 1) % 8)
                    } else {
                        format!("Channel{}", 1 + (n - 1) % 8)
                    };
                    let instance = format!("DMA{}_{}", 1 + (n - 1) / 8, suffix);
                    assert_eq!(slot(adapter, &instance), Some(n));
                }
                count += 1;
            }
        }
        assert!(count >= 106);
    }
}
