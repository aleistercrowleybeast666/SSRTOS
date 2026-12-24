//! USART hardware flow, transceiver enable and LIN break framing.
use super::{uart, Device, Hardware};
use crate::Project;
pub(super) fn setting(k: &str) -> bool {
    matches!(
        k,
        "hw_flow" | "rs485" | "de_assert" | "de_release" | "lin" | "tx_complete" | "single_wire"
    )
}
const SIGNALS: [&str; 6] = [
    "swap",
    "rx_invert",
    "tx_invert",
    "data_invert",
    "msb_first",
    "one_bit",
];
pub(super) fn signal(k: &str) -> bool {
    SIGNALS.contains(&k)
}
impl Device {
    pub fn uart_signals(&self) -> bool {
        uart(&self.name) && SIGNALS.iter().any(|k| self.opt(k) != 0)
    }
    fn opt(&self, name: &str) -> u32 {
        self.settings.get(name).copied().unwrap_or(0)
    }
    pub fn single_wire(&self) -> bool {
        uart(&self.name) && self.opt("single_wire") == 1
    }
    pub fn split_uart(&self) -> bool {
        uart(&self.name)
            && self.settings.get("direction").copied().unwrap_or(3) == 3
            && (self.opt("dma_tx") == 1) != (self.opt("dma_rx") == 1)
    }
    pub fn line(&self) -> bool {
        self.split_uart()
            || uart(&self.name) && self.settings.iter().any(|(k, v)| setting(k) && *v != 0)
    }
    pub(crate) fn uart_pins(&self, hw: &Hardware) -> bool {
        if self.single_wire() {
            return self.has_signals(hw, &["TX"]);
        }
        let direction = self.settings.get("direction").copied().unwrap_or(3);
        let flow = self.opt("hw_flow");
        let swapped = self.opt("swap") == 1;
        let mut signals = Vec::new();
        if direction & 1 != 0 {
            signals.push(if swapped { "RX" } else { "TX" });
        }
        if direction & 2 != 0 {
            signals.push(if swapped { "TX" } else { "RX" });
        }
        if flow & 1 != 0 || self.opt("rs485") != 0 {
            signals.push("RTS");
        }
        if flow & 2 != 0 {
            signals.push("CTS");
        }
        self.has_signals(hw, &signals)
    }
}
impl Project {
    pub fn uart_line(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.line() && d.opt("init") == 1)
    }
    pub fn has_lin(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.line() && d.opt("init") == 1 && d.opt("lin") != 0)
    }
}
pub(super) fn configure_signals(
    d: &Device,
    driver: &str,
    cr1: u32,
) -> Result<(u32, u32), &'static str> {
    let values = SIGNALS.map(|key| d.opt(key));
    let [swap, rx, tx, data, msb, one] = values;
    if values.iter().any(|&v| v > 1) {
        return Err(
            "UART swap, rx_invert, tx_invert, data_invert, msb_first and one_bit use 0 or 1",
        );
    }
    let signals = (swap | (rx << 1) | (tx << 2) | (data << 3) | (msb << 4)) << 15;
    if signals != 0 && !matches!(driver, "c031" | "c071" | "g071" | "g474" | "h743") {
        return Err("UART swap, inversion and MSB-first require a v2 UART (C0/G0/G4/H7)");
    }
    if one != 0 && (driver == "f103" || d.name.starts_with("LPUART")) {
        return Err("UART one_bit sampling is unavailable on F1 and LPUART");
    }
    if (tx != 0 && cr1 & 8 == 0) || ((rx | one) != 0 && cr1 & 4 == 0) {
        return Err("UART pin inversion and one_bit sampling require the corresponding direction");
    }
    if (signals | one) != 0 && (d.opt("internal_test") != 0 || d.opt("lin") != 0) {
        return Err("UART signal options require routed pads and asynchronous mode without LIN");
    }
    Ok((signals, one << 11))
}

pub(super) fn apply(
    d: &Device,
    legacy: bool,
    mut words: [u32; 6],
) -> Result<[u32; 6], &'static str> {
    let flow = d.opt("hw_flow");
    let de = d.opt("rs485");
    let start = d.opt("de_assert");
    let end = d.opt("de_release");
    let lin = d.opt("lin");
    let [_, cr1, _, _, _, _] = words;
    if d.opt("single_wire") > 1 {
        return Err("single_wire must be 0 or 1");
    }
    if d.single_wire() {
        if (flow
            | de
            | lin
            | d.opt("swap")
            | d.opt("tx_invert")
            | d.opt("rx_invert")
            | d.opt("internal_test")
            | d.opt("no_pads"))
            != 0
            || d.split_uart()
            || (d.uart_rx_irq() || d.uart_ring()) && cr1 & 8 != 0
        {
            return Err("single_wire uses the open-drain TX pin. Disable LIN, DE, RTS/CTS, pad inversion, swap, split DMA and simultaneous background RX");
        }
        words[3] |= ss_stm32::native::HDSEL;
    }
    if d.opt("tx_complete") > 1 || d.opt("tx_complete") == 1 && cr1 & 8 == 0 {
        return Err("tx_complete=1 needs UART TX");
    }
    if de > 2
        || de != 0 && (legacy || cr1 & 8 == 0 || flow != 0)
        || start > 31
        || end > 31
        || de == 0 && (start | end) != 0
    {
        return Err("RS485 hardware DE needs G4/H7 TX, shared RTS/DE pad, rs485=1 high or 2 low, no flow control and delays 0..31");
    }
    if flow > 3
        || flow & 1 != 0 && cr1 & 4 == 0
        || flow & 2 != 0 && cr1 & 8 == 0
        || flow != 0 && legacy && d.name.starts_with("UART")
    {
        return Err("hw_flow=1 RTS requires RX, 2 CTS requires TX, 3 both. F1/F4 require a USART and routed pins");
    }
    if lin != 0 {
        if !matches!(lin, 10 | 11)
            || de | flow != 0
            || cr1 != 12
            || words[2] != 0
            || words[5] != 255
            || d.uart_rx_irq()
            || d.burst()
        {
            return Err("lin=10 or 11 requires 8N1, 16x polling TX+RX without flow control, RX interrupt or DMA");
        }
        words[2] |= (1 << 14) | (u32::from(lin == 11) << 5);
    }
    words[1] |= (start << 21) | (end << 16);
    words[3] |= (flow << 8) | (u32::from(de != 0) << 14) | (u32::from(de == 2) << 15);
    if d.split_uart() {
        // The bit identifies the non-DMA side. RX IRQ still owns the data
        // register when selected. The public read goes through its queue.
        words[5] |= if d.opt("dma_rx") == 1 {
            ss_stm32::native::CPU_TX
        } else {
            ss_stm32::native::CPU_RX
        };
    }
    if d.line() {
        words[5] |= ss_stm32::native::LINE
    }
    Ok(words)
}

#[cfg(test)]
mod tests {
    use crate::routing::uart_words;
    fn frame(key: &str, driver: &str) -> Result<[u32; 6], &'static str> {
        let d = toml::from_str(&format!(
            "name='USART1'\nsettings={{init=1,baud=19200,{key}}}"
        ))
        .unwrap();
        uart_words(&d, driver, 16_000_000)
    }
    #[test]
    fn signal_controls_are_configuration_only() {
        for family in ["g474", "h743", "c031", "c071", "g071"] {
            for mask in 0..64 {
                let key = super::SIGNALS
                    .iter()
                    .enumerate()
                    .map(|(i, k)| format!("{k}={}", mask >> i & 1))
                    .collect::<Vec<_>>()
                    .join(",");
                let w = frame(&key, family).unwrap();
                assert_eq!(
                    w,
                    [
                        16_000_000,
                        12,
                        (mask & 31) << 15,
                        (mask >> 5) << 11,
                        833,
                        255
                    ]
                );
            }
        }
        for name in super::SIGNALS {
            assert!(frame(&format!("{name}=2"), "g474").is_err());
            assert!(frame(&format!("{name}=1"), "f103").is_err());
            assert_eq!(
                frame(&format!("{name}=1"), "f407").is_ok(),
                name == "one_bit"
            );
        }
        for key in [
            "swap=1,lin=11",
            "one_bit=1,lin=10",
            "tx_invert=1,direction=2",
            "one_bit=1,direction=1",
            "rx_invert=1,direction=1",
            "swap=1,internal_test=1",
        ] {
            assert!(frame(key, "h743").is_err(), "{key}");
        }
        let w = frame("rs485=1,swap=1,msb_first=1,stop_bits=2,one_bit=1", "g474").unwrap();
        assert_eq!((w[2], w[3]), (17 << 15 | 2 << 12, 1 << 14 | 1 << 11));
    }

    #[test]
    fn single_wire_uses_only_one_pad_with_bounded_turnaround() {
        for driver in ["f103", "f407", "g474", "h743", "c031", "c071", "g071"] {
            for (direction, cr1) in [(1, 8), (2, 4), (3, 12)] {
                let w = frame(&format!("single_wire=1,direction={direction}"), driver).unwrap();
                assert_eq!(
                    (w[1] & 12, w[3], w[5] & ss_stm32::native::LINE),
                    (cr1, 8, 1 << 18)
                );
            }
            for flag in [
                "lin=10",
                "rs485=1",
                "hw_flow=1",
                "swap=1",
                "rx_invert=1",
                "tx_invert=1",
                "dma_tx=1",
                "dma_rx=1",
                "no_pads=1",
                "internal_test=1",
            ] {
                assert!(
                    frame(&format!("single_wire=1,{flag}"), driver).is_err(),
                    "{driver} {flag}"
                );
            }
            assert!(frame("single_wire=2", driver).is_err());
        }
    }
    #[test]
    fn modem_conflicts_and_sample_units() {
        let w = frame("rs485=2,de_assert=31,de_release=3", "g474").unwrap();
        assert_eq!((w[1], w[3]), (12 | 31 << 21 | 3 << 16, 3 << 14));
        assert_eq!(frame("hw_flow=3", "f103").unwrap()[3], 3 << 8);
        assert_eq!(frame("lin=11", "f407").unwrap()[2], 1 << 14 | 1 << 5);
        for key in [
            "de_assert=2",
            "rs485=2,de_release=32",
            "rs485=1,hw_flow=1",
            "hw_flow=1,direction=1",
            "hw_flow=2,direction=2",
            "rs485=1,direction=2",
            "lin=10,oversampling=8",
            "lin=10,parity=1",
            "lin=10,hw_flow=1",
            "lin=9",
            "lin=11,stop_bits=2",
            "tx_complete=2",
        ] {
            assert!(frame(key, "h743").is_err(), "{key}");
        }
        assert!(frame("rs485=1", "f407").is_err());
    }
}
