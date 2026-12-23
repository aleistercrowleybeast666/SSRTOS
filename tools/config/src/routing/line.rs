//! USART hardware flow, transceiver enable and LIN break framing.
use super::{uart, Device, Hardware};
use crate::Project;
pub(super) fn setting(k: &str) -> bool {
    matches!(
        k,
        "hw_flow" | "rs485" | "de_assert" | "de_release" | "lin" | "tx_complete"
    )
}
impl Device {
    fn opt(&self, name: &str) -> u32 {
        self.settings.get(name).copied().unwrap_or(0)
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
        let direction = self.settings.get("direction").copied().unwrap_or(3);
        let flow = self.opt("hw_flow");
        let mut signals = Vec::new();
        if direction & 1 != 0 {
            signals.push("TX");
        }
        if direction & 2 != 0 {
            signals.push("RX");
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
