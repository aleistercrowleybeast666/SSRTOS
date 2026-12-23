// External connector only. Device mode, no host or VBUS drive.
// uint32 device parameter = turnaround | regulator<<4 | clock_mux<<8.
use super::Rates;
use crate::Device;

fn turnaround(hz: u32) -> Option<u32> {
    let limits = [
        14_200_000, 15_000_000, 16_000_000, 17_200_000, 18_500_000, 20_000_000, 21_800_000,
        24_000_000, 27_700_000, 32_000_000,
    ];
    limits.iter().rposition(|&h| hz >= h).map(|i| 15 - i as u32)
}
impl Rates {
    pub(crate) fn otg_word(&self, d: &Device, driver: &str) -> Result<u32, &'static str> {
        let trdt = turnaround(self.ahb_hz).ok_or("USB FS requires HCLK >= 14.2 MHz")?;
        let source = self.selected.get("USB").map(String::as_str);
        let mux = match (driver, source) {
            ("f407", Some("PLL1Q")) => 0,
            ("h743", Some("PLL1Q")) => 1,
            ("h743", Some("PLL3Q")) => 2,
            _ => return Err("USB FS requires PLL1Q or supported PLL3Q at 48 MHz"),
        };
        if self.source != "PLL_HSE" || self.driver_hz("USB", driver) != Some(48_000_000) {
            return Err("USB FS requires an explicit PLL_HSE clock plan with a 48 MHz USB output");
        }
        let power =
            match (driver, d.settings.get("usb_regulator").copied()) {
                ("f407", None) => 0,
                ("h743", Some(v @ 0..=1)) => v,
                _ => return Err(
                    "confirm H743 usb_regulator=0 (external 3.3 V) or 1 (internal USB regulator)",
                ),
            };
        Ok(trdt | power << 4 | mux << 8 | self.cpu_hz.div_ceil(1_000_000) << 12)
    }
}
#[test]
fn usb_full_speed_turnaround_limits() {
    assert_eq!(turnaround(14_199_999), None);
    for (index, hz) in [
        14_200_000, 15_000_000, 16_000_000, 17_200_000, 18_500_000, 20_000_000, 21_800_000,
        24_000_000, 27_700_000, 32_000_000,
    ]
    .into_iter()
    .enumerate()
    {
        assert_eq!(turnaround(hz), Some(15 - index as u32));
        if index > 0 {
            assert_eq!(turnaround(hz - 1), Some(16 - index as u32))
        }
    }
    assert_eq!(turnaround(240_000_000), Some(6))
}
