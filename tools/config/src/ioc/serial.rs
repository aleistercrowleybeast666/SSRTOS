//! CubeMX asynchronous UART controls. Init bitmasks alone are not pin settings.
pub(super) fn wire_mode(mode: &str) -> bool {
    matches!(
        mode,
        "Half_duplex(single_wire_mode)" | "VM_HALF_DUPLEX" | "VM_HALFDUPLEX"
    )
}
pub(super) fn setting(key: &str) -> Option<&'static str> {
    Some(match key.strip_suffix("Param").unwrap_or(key) {
        "Swap" => "swap",
        "RxPinLevelInvert" => "rx_invert",
        "TxPinLevelInvert" => "tx_invert",
        "DataInvert" => "data_invert",
        "MSBFirst" => "msb_first",
        "OneBitSampling" => "one_bit",
        _ => return None,
    })
}
pub(super) fn value(name: &str, raw: &str) -> Option<u32> {
    let tag = match name {
        "swap" => "ADVFEATURE_SWAP_",
        "rx_invert" => "ADVFEATURE_RXINV_",
        "tx_invert" => "ADVFEATURE_TXINV_",
        "data_invert" => "ADVFEATURE_DATAINV_",
        "msb_first" => "ADVFEATURE_MSBFIRST_",
        "one_bit" => "ONE_BIT_SAMPLE_",
        _ => return None,
    };
    match raw.strip_prefix("UART_").unwrap_or(raw).strip_prefix(tag)? {
        "ENABLE" => Some(1),
        "DISABLE" => Some(0),
        _ => None,
    }
}
#[cfg(test)]
mod tests {
    use crate::ioc::parse;
    #[test]
    fn cube_single_wire_needs_explicit_mode_and_exactly_one_tx_pad() {
        let s =
            "Mcu.CPN=STM32F103CBT6\nPA2.Signal=USART2_TX\nPA2.Mode=Half_duplex(single_wire_mode)\n";
        let d = parse(s, None, &["USART2"]).unwrap();
        let dev = &d.hardware.devices[0];
        assert!(d.conflicts.is_empty() && dev.single_wire() && dev.uart_pins(&d.hardware));
        assert!(d.warnings.iter().any(|s| s.contains("pull-up")));
        for bad in [
            s.replace("2_TX", "2_RX"),
            format!("{s}PA3.Signal=USART2_RX\n"),
            format!("{s}USART2.VirtualMode=VM_LIN\n"),
        ] {
            assert!(!parse(&bad, None, &["USART2"]).unwrap().conflicts.is_empty());
        }
        let d = parse(
            &s.replace("Half_duplex(single_wire_mode)", "Asynchronous"),
            None,
            &["USART2"],
        )
        .unwrap();
        assert!(!d.hardware.devices[0].single_wire());
    }
    #[test]
    fn cube_signal_arguments_and_physical_pads() {
        let base = "Mcu.CPN=STM32G474RET6\nUSART2.SwapParam=ADVFEATURE_SWAP_ENABLE\n";
        for (mode, pad, wrong) in [
            ("TX", "PA3.Signal=USART2_RX", "PA2.Signal=USART2_TX"),
            ("RX", "PA2.Signal=USART2_TX", "PA3.Signal=USART2_RX"),
        ] {
            for (good, pin) in [(true, pad), (false, wrong)] {
                let file = format!("{base}USART2.Mode=UART_MODE_{mode}\n{pin}\n");
                let d = parse(&file, None, &["USART2"]).unwrap();
                let dev = &d.hardware.devices[0];
                assert_eq!(dev.settings["swap"], 1);
                assert_eq!(dev.uart_pins(&d.hardware), good);
            }
        }
        for extra in [
            "USART2.Swap=UART_ADVFEATURE_SWAP_DISABLE",
            "USART2.MSBFirstParam=ADVFEATURE_SWAP_ENABLE",
            "USART2.Swap=UART_ADVFEATURE_SWAP_INIT",
            "USART2.RxPinLevelInvert=1",
        ] {
            let d = parse(&format!("{base}{extra}\n"), None, &["USART2"]).unwrap();
            assert!(!d.conflicts.is_empty(), "{extra}");
        }
        let d=parse(&format!("{base}PA2.Signal=USART2_TX\nPA3.Signal=USART2_RX\nUSART2.TxPinLevelInvert=UART_ADVFEATURE_TXINV_ENABLE\nUSART2.RxPinLevelInvertParam=ADVFEATURE_RXINV_ENABLE\nUSART2.DataInvert=UART_ADVFEATURE_DATAINV_DISABLE\nUSART2.MSBFirstParam=ADVFEATURE_MSBFIRST_ENABLE\nUSART2.OneBitSampling=UART_ONE_BIT_SAMPLE_ENABLE\n"),None,&["USART2"]).unwrap();
        assert!(d.conflicts.is_empty());
        let dev = &d.hardware.devices[0];
        let w = crate::routing::uart_words(dev, "g474", 16_000_000).unwrap();
        assert_eq!((w[2], w[3]), (23 << 15, 1 << 11));
        assert!(dev.uart_pins(&d.hardware));
        let d=parse("Mcu.CPN=STM32H743ZIT6\nLPUART1.Swap=LPUART_ADVFEATURE_SWAP_ENABLE\nLPUART1.OneBitSampling=UART_ONE_BIT_SAMPLE_ENABLE\n",None,&[]).unwrap();
        assert_eq!(d.hardware.devices[0].settings["swap"], 1);
        assert!(crate::routing::uart_words(&d.hardware.devices[0], "h743", 16_000_000).is_err());
    }
}
