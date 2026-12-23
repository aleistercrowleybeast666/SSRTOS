//! Only translate explicit CubeMX options. Keep unknown timing fields annotated.
use crate::Device;

pub(super) fn aliases(fields: &mut super::Fields, chip: &crate::chip::Chip) -> Result<(), String> {
    if chip.driver != "f103" {
        return Ok(());
    }
    for (mut key, (line, mut value)) in core::mem::take(fields) {
        if let Some(field) = key.strip_prefix("CAN.") {
            key = format!("CAN1.{field}");
        } else if key.starts_with("Mcu.IP") && value == "CAN" {
            value = "CAN1".into();
        } else if key.ends_with(".Signal") && matches!(value.as_str(), "CAN_TX" | "CAN_RX") {
            value.insert(3, '1');
        }
        if let Some((previous, _)) = fields.insert(key.clone(), (line, value)) {
            return Err(format!(
                "SS611 duplicate CAN alias {key} at lines {previous} and {line}"
            ));
        }
    }
    Ok(())
}

fn enabled(s: &str) -> Option<u32> {
    match s {
        "ENABLE" | "CAN_ENABLE" | "1" | "true" => Some(1),
        "DISABLE" | "CAN_DISABLE" | "0" | "false" => Some(0),
        _ => None,
    }
}
fn quanta(s: &str, tag: &str) -> Option<u32> {
    s.parse()
        .ok()
        .or_else(|| s.strip_prefix(tag)?.strip_suffix("TQ")?.parse().ok())
}

pub(super) fn convert(dev: &mut Device, key: &str, s: &str, conflicts: &mut Vec<String>) -> bool {
    let Some((id, field)) = key.split_once('.') else {
        return false;
    };
    if id != dev.name {
        return false;
    }
    let id = if crate::can::classic(id) {
        "CAN1"
    } else if crate::can::fd(id) {
        "FDCAN1"
    } else {
        return false;
    };
    let (k, value) = match (id, field) {
        ("CAN1", "Mode") => (
            "external",
            match s {
                "CAN_MODE_NORMAL" => Some(1),
                "CAN_MODE_LOOPBACK" | "CAN_MODE_SILENT_LOOPBACK" => Some(0),
                _ => None,
            },
        ),
        ("FDCAN1", "Mode") => (
            "external",
            match s {
                "FDCAN_MODE_NORMAL" => Some(1),
                "FDCAN_MODE_INTERNAL_LOOPBACK" => Some(0),
                _ => None,
            },
        ),
        ("CAN1" | "FDCAN1", "AutoRetransmission" | "AutoRetransmissionMode") => {
            ("tx_mode", enabled(s))
        }
        ("CAN1", "NART") => ("tx_mode", enabled(s).map(|v| 1 - v)),
        ("CAN1", "TransmitFifoPriority") => ("tx_priority", enabled(s).map(|v| 1 - v)),
        ("FDCAN1", "TxFifoQueueMode") => (
            "tx_priority",
            match s {
                "FDCAN_TX_FIFO_OPERATION" => Some(0),
                "FDCAN_TX_QUEUE_OPERATION" => Some(1),
                _ => None,
            },
        ),
        ("FDCAN1", "FrameFormat") => {
            let (fd, brs) = match s {
                "FDCAN_FRAME_CLASSIC" => (0, 0),
                "FDCAN_FRAME_FD_NO_BRS" => (1, 0),
                "FDCAN_FRAME_FD_BRS" => (1, 1),
                _ => return false,
            };
            dev.settings.insert("fd".into(), fd);
            ("brs", Some(brs))
        }
        ("CAN1", "Prescaler") | ("FDCAN1", "NominalPrescaler") => ("prescaler", s.parse().ok()),
        ("CAN1", "BS1" | "TimeSeg1") | ("FDCAN1", "NominalTimeSeg1") => {
            ("seg1", quanta(s, "CAN_BS1_"))
        }
        ("CAN1", "BS2" | "TimeSeg2") | ("FDCAN1", "NominalTimeSeg2") => {
            ("seg2", quanta(s, "CAN_BS2_"))
        }
        ("CAN1", "SJW" | "SyncJumpWidth") | ("FDCAN1", "NominalSyncJumpWidth") => {
            ("sjw", quanta(s, "CAN_SJW_"))
        }
        ("FDCAN1", "DataPrescaler") => ("data_prescaler", s.parse().ok()),
        ("FDCAN1", "DataTimeSeg1") => ("data_seg1", s.parse().ok()),
        ("FDCAN1", "DataTimeSeg2") => ("data_seg2", s.parse().ok()),
        ("FDCAN1", "DataSyncJumpWidth") => ("data_sjw", s.parse().ok()),
        ("FDCAN1", "CalculateDataBaudRate") => ("data_bitrate", s.parse().ok()),
        ("CAN1", "CalculateBaudRate") | ("FDCAN1", "CalculateNominalBaudRate") => {
            ("bitrate", s.parse().ok())
        }
        _ => return false,
    };
    if let Some(value) = value {
        if dev.settings.get(k).is_some_and(|old| *old != value) {
            conflicts.push(format!("conflicting {} {k} via {key}", dev.name));
            return true;
        }
        dev.settings.insert(k.into(), value);
        return true;
    }
    if matches!(k, "external" | "tx_mode" | "tx_priority") {
        conflicts.push(format!("unsupported controller policy {key}={s}"));
        return true;
    }
    false
}
#[cfg(test)]
mod tests {
    use super::super::parse;
    #[test]
    fn bxcan_timing_and_nart_have_inverted_polarity() {
        let input="Mcu.CPN=STM32F407VET6\nCAN1.Prescaler=2\nCAN1.BS1=CAN_BS1_12TQ\nCAN1.BS2=CAN_BS2_3TQ\nCAN1.NART=DISABLE\n";
        let proposal = parse(input, None, &[]).unwrap();
        let d = &proposal.hardware.devices[0];
        assert_eq!(d.settings["init"], 0);
        assert_eq!(d.settings["tx_mode"], 1);
        assert_eq!(
            crate::can::Settings::resolve(d, 0, "f407", 16_000_000)
                .unwrap()
                .arbitration
                .bitrate,
            500_000
        );
    }
    #[test]
    fn f1_aliases_and_secondary_modes_are_local() {
        let p=parse("Mcu.CPN=STM32F103C8T6\nMcu.IP0=CAN\nPA11.Signal=CAN_RX\nPA12.Signal=CAN_TX\nCAN.Mode=CAN_MODE_NORMAL\nNVIC.USB_LP_CAN1_RX0_IRQn=true:0:0\n",None,&["CAN1"]).unwrap();
        let d = &p.hardware.devices[0];
        assert_eq!(d.name, "CAN1");
        assert_eq!(d.pins, ["PA11", "PA12"]);
        assert_eq!(d.irq, Some(20));
        assert_eq!((d.settings["external"], d.settings["tx_mode"]), (1, 0));
        assert!(parse("Mcu.CPN=STM32F103C8T6\nCAN.Mode=x\nCAN1.Mode=y", None, &[]).is_err());
        let q = parse(
            "Mcu.CPN=STM32F407VET6\nCAN2.AutoRetransmission=ENABLE\nCAN2.NART=ENABLE\n",
            None,
            &[],
        )
        .unwrap();
        assert!(q.conflicts.iter().any(|s| s.contains("CAN2 tx_mode")));
        let m=parse("Mcu.CPN=STM32G474RET6\nFDCAN3.Mode=FDCAN_MODE_NORMAL\nFDCAN3.AutoRetransmission=ENABLE\nFDCAN2.FrameFormat=FDCAN_FRAME_CLASSIC\nFDCAN1.Mode=FDCAN_MODE_INTERNAL_LOOPBACK\n",None,&["FDCAN1","FDCAN3"]).unwrap();
        let devices = &m.hardware.devices;
        assert_eq!(devices[0].settings["tx_mode"], 0);
        assert_eq!(devices[1].settings["init"], 0);
        assert_eq!(devices[2].settings["tx_mode"], 1);
        assert_eq!(devices[2].settings["external"], 1);
    }
    #[test]
    fn inactive_fd_timing_is_kept_as_input_without_enabling_brs() {
        let input="Mcu.CPN=STM32G474RET6\nFDCAN1.AutoRetransmission=ENABLE\nFDCAN1.FrameFormat=FDCAN_FRAME_CLASSIC\nFDCAN1.DataPrescaler=2\n";
        let proposal = parse(input, None, &[]).unwrap();
        let d = &proposal.hardware.devices[0];
        assert_eq!(d.settings["fd"], 0);
        assert!(!d.settings.contains_key("data_prescaler"));
        assert!(proposal.parameters.contains_key("FDCAN1.DataPrescaler"));
    }
}
