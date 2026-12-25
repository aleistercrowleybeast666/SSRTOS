//! Optional per-instance scratch areas for native bus transactions. Each
//! direction is disjoint and aligned, including the padding of its last line.
//! Small ABI packets and regular DMA slots retain their existing layout.
use crate::{routing, validate::error, Device, Diagnostic, Project};

pub const ABSENT: u32 = u32::MAX;
pub const D3: u32 = 1 << 31;
#[derive(Default, Debug, serde::Serialize)]
pub struct FramePlan {
    /// [device, requested bytes, TX offset, RX offset]. Offsets are relative
    /// to each pool. The high bit denotes the SRAM4 extension, after BDMA.
    pub windows: Vec<[u32; 4]>,
    pub main_bytes: u32,
    pub d3_bytes: u32,
}

impl Device {
    pub(crate) fn check_frame(&self) -> Result<(), &'static str> {
        let Some(&n) = self.settings.get("frame_bytes") else {
            return Ok(());
        };
        if !(65..=4096).contains(&n) {
            return Err("frame_bytes must be 65..4096; omit for ordinary 64-byte packets");
        }
        if self.settings.get("init") != Some(&1)
            || self.dma.is_some()
            || self.settings.get("internal_test") == Some(&1)
        {
            return Err("frame_bytes requires init=1 and a native controller without legacy dma or internal_test");
        }
        if routing::uart(&self.name) {
            if !self.event_bus()
                && (!self.burst() || self.uart_ring() && self.settings.get("dma_tx") != Some(&1))
            {
                return Err("UART frame_bytes requires event_irq, DMA TX or non-circular DMA RX");
            }
        } else if !routing::bus(&self.name) {
            return Err("frame_bytes is only available for native SPI, I2C or UART");
        }
        Ok(())
    }
    fn directions(&self, driver: &str) -> [bool; 2] {
        let on = |k: &str| self.settings.get(k) == Some(&1);
        if self.burst() {
            [on("dma_tx"), on("dma_rx") && !self.uart_ring()]
        } else if routing::uart(&self.name) {
            let bits = self.settings.get("direction").copied().unwrap_or(3);
            [bits & 1 != 0, bits & 2 != 0]
        } else {
            [
                true,
                !(routing::spi(&self.name) && on("half_duplex") && driver != "h743"),
            ]
        }
    }
}

impl FramePlan {
    fn allocate(&mut self, d3: bool, limit: u32) -> u32 {
        let (top, tag) = if d3 {
            (&mut self.d3_bytes, D3)
        } else {
            (&mut self.main_bytes, 0)
        };
        let offset = *top;
        *top += limit.next_multiple_of(32);
        tag | offset
    }
}
impl Project {
    pub fn has_frames(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.settings.contains_key("frame_bytes"))
    }
    pub fn frame_plan(&self) -> Result<FramePlan, Diagnostic> {
        let mut layout = FramePlan::default();
        if !self.has_frames() {
            return Ok(layout);
        }
        let dma = self.dma_plan()?;
        let chip = self.chip()?;
        for (i, d) in self.hardware.devices.iter().enumerate() {
            let Some(&n) = d.settings.get("frame_bytes") else {
                continue;
            };
            let issue = |s: &str| error("SS208", format!("devices[{i}].frame_bytes"), s);
            d.check_frame().map_err(issue)?;
            if i > u16::MAX as usize || !d.routed(chip.driver) {
                return Err(issue("frame_bytes requires a routed controller"));
            }
            let lanes = dma.iter().find(|r| usize::from(r[0]) == i);
            let mut row = [i as u32, n, ABSENT, ABSENT];
            for (dir, on) in d.directions(chip.driver).into_iter().enumerate() {
                if !on {
                    continue;
                }
                let mut d3 = false;
                if d.burst() {
                    let line = lanes.map_or(0, |r| r[2 + dir * 2]);
                    if line == 0 {
                        return Err(issue("missing DMA frame direction"));
                    }
                    d3 = line > 16;
                }
                row[2 + dir] = layout.allocate(d3, n);
            }
            if row[2..] == [ABSENT, ABSENT] {
                return Err(issue("no frame transfer direction available"));
            }
            if layout.main_bytes > self.hardware.ram_bytes || layout.d3_bytes > 8 * 4096 {
                return Err(issue("frame buffers exceed available RAM"));
            }
            layout.windows.push(row)
        }
        Ok(layout)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn device(name: &str, flags: &str) -> Device {
        toml::from_str(&format!(
            "name='{name}'\nsettings={{init=1,frame_bytes=511,{flags}}}"
        ))
        .unwrap()
    }
    #[test]
    fn half_duplex_and_uart_only_reserve_live_directions() {
        let spi = device("SPI1", "half_duplex=1");
        assert_eq!(spi.directions("g474"), [true, false]);
        assert_eq!(spi.directions("h743"), [true, true]);
        for (name, flags, wanted) in [
            ("I2C2", "event_irq=1", [true, true]),
            ("I2C2", "dma_rx=1", [false, true]),
            ("USART2", "dma_rx=1,dma_tx=1,dma_circular=1", [true, false]),
            ("UART4", "event_irq=1,direction=2", [false, true]),
        ] {
            let d = device(name, flags);
            assert_eq!(d.check_frame(), Ok(()));
            assert_eq!(d.directions("f407"), wanted);
        }
        assert!(device("USART2", "dma_rx=1,dma_circular=1")
            .check_frame()
            .is_err());
        assert!(device("UART4", "rx_irq=1").check_frame().is_err());
        assert!(device("ADC2", "dma_rx=1").check_frame().is_err());
    }
    #[test]
    fn distinct_line_aligned_buffers_even_for_odd_lengths() {
        let mut f = FramePlan::default();
        assert_eq!(f.allocate(false, 65), 0);
        assert_eq!(f.allocate(true, 511), D3);
        assert_eq!(f.allocate(false, 66), 96);
        assert_eq!(f.allocate(true, 4096), D3 + 512);
        assert_eq!((f.main_bytes, f.d3_bytes), (192, 4608));
    }
}
