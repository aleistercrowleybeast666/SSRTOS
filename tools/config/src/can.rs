//! Host-only clock solver and static authority for the ticketed CAN interface.
use crate::Device;
use serde::Serialize;
use ss_stm32::can::{Plan, AUTO, BX, EXTERNAL, FAST, FIXED, FLEX, PRIORITY, RAM};

const EXT: u32 = 1 << 31;
#[derive(Clone, Copy, Debug, Serialize, PartialEq, Eq)]
pub struct BitTime {
    pub bitrate: u32,
    pub sample_point: u32,
    pub prescaler: u32,
    pub seg1: u32,
    pub seg2: u32,
    pub sjw: u32,
}
impl BitTime {
    fn word(self, variant: u8, data: bool) -> u32 {
        let (p, a, b, w) = (
            self.prescaler - 1,
            self.seg1 - 1,
            self.seg2 - 1,
            self.sjw - 1,
        );
        if variant == BX {
            p | (a << 16) | (b << 20) | (w << 24)
        } else if data {
            w | (b << 4) | (a << 8) | (p << 16)
        } else {
            b | (a << 8) | (p << 16) | (w << 25)
        }
    }
}
#[derive(Clone, Debug, Serialize)]
pub struct Settings {
    pub words: Plan,
    pub arbitration: BitTime,
    pub data: Option<BitTime>,
}

fn solve(d: &Device, ip: u8, hz: u32, data: bool) -> Result<BitTime, &'static str> {
    let settings = &d.settings;
    let prefix = if data { "data_" } else { "" };
    let setting = |key: &str| settings.get(&format!("{prefix}{key}")).copied();
    let implicit = match (setting("prescaler"), setting("seg1"), setting("seg2")) {
        (Some(pre), Some(a), Some(b)) => {
            let denom = a
                .checked_add(b)
                .and_then(|v| v.checked_add(1))
                .and_then(|v| v.checked_mul(pre))
                .filter(|v| *v > 0 && hz.is_multiple_of(*v))
                .ok_or("manual timing must divide CAN clock exactly")?;
            hz / denom
        }
        _ if data => 2_000_000,
        _ => 500_000,
    };
    let rate = setting("bitrate").unwrap_or(implicit);
    let point = setting("sample_point").unwrap_or(if data { 750 } else { 812 });
    let sjw = setting("sjw").unwrap_or(1);
    let (maxp, maxa, maxb, maxw, mintq) = match (ip, data) {
        (BX, _) => (1024, 16, 8, 4, 8),
        (_, true) => (32, 32, 16, 16, 4),
        _ => (512, 256, 128, 128, 8),
    };
    if rate == 0
        || rate > if data { 8_000_000 } else { 1_000_000 }
        || !(500..=950).contains(&point)
        || !(1..=maxw).contains(&sjw)
        || hz == 0
        || !hz.is_multiple_of(rate)
    {
        return Err("CAN bitrate must divide the kernel clock exactly. Check sample_point (500..950 per mille) and SJW");
    }
    let ticks = hz / rate;
    let a = setting("seg1");
    let b = setting("seg2");
    let p = setting("prescaler");
    if (a.is_some() || b.is_some() || p.is_some()) && !(a.is_some() && b.is_some() && p.is_some()) {
        return Err("manual CAN timing requires prescaler, seg1 and seg2 together");
    }
    let mut best = None;
    let mut err = u32::MAX;
    for prescaler in 1..=maxp {
        if !ticks.is_multiple_of(prescaler) || p.is_some_and(|v| v != prescaler) {
            continue;
        }
        let total = ticks / prescaler;
        if !(mintq..=1 + maxa + maxb).contains(&total) {
            continue;
        }
        for seg2 in 1..=maxb.min(total - 2) {
            let seg1 = total - 1 - seg2;
            if sjw > seg1
                || sjw > seg2
                || seg1 > maxa
                || a.is_some_and(|v| v != seg1)
                || b.is_some_and(|v| v != seg2)
            {
                continue;
            }
            let actual = ((1 + seg1) * 1000 + total / 2) / total;
            let dist = actual.abs_diff(point);
            if dist < err {
                err = dist;
                best = Some(BitTime {
                    bitrate: rate,
                    sample_point: actual,
                    prescaler,
                    seg1,
                    seg2,
                    sjw,
                });
            }
        }
    }
    if err > 50 && (a.is_none() || setting("sample_point").is_some()) {
        return Err("no exact CAN rate with sample point within 50 per mille. Adjust the clock or explicit timing");
    }
    best.ok_or("CAN timing out of range or conflicts with bitrate")
}

pub fn classic(n: &str) -> bool {
    matches!(n, "CAN1" | "CAN2")
}
pub fn fd(n: &str) -> bool {
    matches!(n, "FDCAN1" | "FDCAN2" | "FDCAN3")
}
pub fn instance(n: &str) -> bool {
    classic(n) || fd(n)
}
pub fn additional(n: &str) -> bool {
    matches!(n, "CAN2" | "FDCAN2" | "FDCAN3")
}

pub fn interval(first: u32, last: u32) -> bool {
    first <= last && (last <= 0x7ff || first >= EXT && last <= EXT + 0x1fff_ffff)
}
pub fn option(k: &str) -> bool {
    matches!(
        k,
        "tx_mode"
            | "retry_limit"
            | "timeout_ticks"
            | "tx_priority"
            | "rx_id"
            | "rx_mask"
            | "rx_fifo"
            | "rx2_id"
            | "rx2_mask"
            | "rx2_fifo"
            | "bitrate"
            | "sample_point"
            | "prescaler"
            | "seg1"
            | "seg2"
            | "sjw"
            | "fd"
            | "brs"
            | "data_bitrate"
            | "data_sample_point"
            | "data_prescaler"
            | "data_seg1"
            | "data_seg2"
            | "data_sjw"
            | "tdc_offset"
            | "tdc_filter"
    )
}
impl Device {
    pub fn ticketed_can(&self) -> bool {
        self.settings.get("init") == Some(&1) && self.can_options()
    }
    pub fn can_options(&self) -> bool {
        additional(&self.name)
            || instance(&self.name)
                && self
                    .settings
                    .keys()
                    .any(|k| option(k) && !(self.name == "FDCAN1" && k == "rx_id"))
    }
}
fn filters(d: &Device, words: &mut Plan) -> Result<(), &'static str> {
    let mut count = 0;
    for (k, key) in [(8, "rx"), (11, "rx2")] {
        let get = |suffix: &str| d.settings.get(&format!("{key}_{suffix}")).copied();
        if k == 11 && get("id").is_none() {
            if get("mask").is_some() || get("fifo").is_some() {
                return Err("second CAN filter requires rx2_id");
            }
            continue;
        }
        let id = get("id").unwrap_or(0x123);
        let max = if id & EXT == 0 { 0x7ff } else { 0x1fff_ffff };
        let mask = get("mask").unwrap_or(max);
        let fifo = get("fifo").unwrap_or(if k == 8 { 0 } else { 1 });
        if !interval(id, id) || mask > max || fifo > 1 {
            return Err(
                "use standard IDs or bit 31 plus a 29-bit ID, a matching mask and FIFO 0 or 1",
            );
        }
        let base = id & (mask | EXT);
        if k == 11 && (words[8] ^ base) & (words[9] & mask | EXT) == 0 {
            return Err("CAN filters overlap, choose distinct filters");
        }
        words[k] = base;
        words[k + 1] = mask;
        words[k + 2] = fifo;
        count += 1;
    }
    words[14] = count;
    Ok(())
}
impl Settings {
    pub fn resolve(d: &Device, index: usize, driver: &str, hz: u32) -> Result<Self, &'static str> {
        let (ip, port) = match (driver, d.name.as_str()) {
            ("f103" | "f407", "CAN1") => (BX, 0u32),
            ("f407", "CAN2") => (BX, 1),
            ("g474", "FDCAN1") => (FIXED, 0),
            ("g474", "FDCAN2") => (FIXED, 1),
            ("g474", "FDCAN3") => (FIXED, 2),
            ("h743", "FDCAN1") => (RAM, 0),
            ("h743", "FDCAN2") => (RAM, 1),
            _ => return Err("CAN controller has no reviewed clock and register layout"),
        };
        let get = |k: &str, default: u32| d.settings.get(k).copied().unwrap_or(default);
        let mode = get("tx_mode", 0);
        let attempts = get("retry_limit", 0);
        let timeout = get("timeout_ticks", 100);
        if mode > 2
            || attempts > 15
            || (mode == 2) != (attempts > 0)
            || !(1..=i32::MAX as u32).contains(&timeout)
        {
            return Err("CAN tx_mode=0 once, 1 hardware auto, 2 bounded (retry_limit=1..15). timeout_ticks must be finite and positive");
        }
        let mut flags = if mode == 1 { AUTO } else { 0 };
        for (k, bit, default) in [
            ("external", EXTERNAL, 0),
            ("fd", FLEX, u32::from(ip != BX)),
            ("brs", FAST, 0),
            ("tx_priority", PRIORITY, 0),
        ] {
            match get(k, default) {
                0 => {}
                1 => flags |= bit,
                _ => return Err("CAN external, fd, brs and tx_priority are boolean (0/1)"),
            }
        }
        if (flags & FLEX != 0 && ip == BX)
            || (flags & FAST != 0 && flags & FLEX == 0)
            || (flags & FAST == 0
                && d.settings
                    .keys()
                    .any(|k| k.starts_with("data_") || k.starts_with("tdc_")))
        {
            return Err(
                "CAN FD requires FDCAN. BRS requires fd=1. Data timing and TDC require brs=1",
            );
        }
        let arbitration = solve(d, ip, hz, false)?;
        let mut words = [0; 16];
        words[0] = index as u32;
        let model = if driver == "f103" {
            ss_stm32::can::BX_F1
        } else {
            ip
        };
        words[1] = u32::from(model) | (port << 8);
        words[2] = flags;
        words[3] = arbitration.word(ip, false);
        let data = if flags & FAST != 0 {
            let phase = solve(d, ip, hz, true)?;
            if phase.bitrate < arbitration.bitrate {
                return Err("BRS data rate must not be below nominal");
            }
            let offset = get("tdc_offset", 0);
            let filter = get("tdc_filter", 0);
            if offset > 127
                || filter > 127
                || filter > 0 && offset == 0
                || offset != 0 && phase.prescaler > 2
            {
                return Err("TDC requires offset 1..127, filter 0..127 and data prescaler 1 or 2");
            }
            words[4] = phase.word(ip, true) | (u32::from(offset != 0) << 23);
            words[5] = (offset << 8) | filter;
            Some(phase)
        } else {
            None
        };
        words[6] = timeout;
        words[7] = attempts;
        filters(d, &mut words)?;
        words[15] = hz;
        Ok(Self {
            arbitration,
            data,
            words,
        })
    }
    pub fn ranges(&self) -> impl Iterator<Item = (u32, u32)> + '_ {
        (0..self.words[14] as usize).map(|n| {
            let i = 8 + 3 * n;
            let lo = self.words[i];
            let valid = if lo & EXT == 0 { 0x7ff } else { 0x1fff_ffff };
            (lo, lo | (valid & !self.words[i + 1]))
        })
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn can(name: &str, pairs: &[(&str, u32)]) -> Device {
        Device {
            name: name.into(),
            irq: None,
            dma: None,
            pins: vec![],
            settings: pairs.iter().map(|&(k, v)| (k.into(), v)).collect(),
        }
    }
    #[test]
    fn exact_timing_at_multiple_clocks_and_manual_roundtrip() {
        for hz in [16_000_000, 24_000_000, 36_000_000, 42_000_000] {
            for rate in [125_000, 250_000, 500_000, 1_000_000] {
                let d = can("CAN1", &[("bitrate", rate)]);
                let t = Settings::resolve(&d, 0, "f407", hz).unwrap().arbitration;
                assert_eq!(hz, rate * t.prescaler * (1 + t.seg1 + t.seg2));
                assert!(t.sample_point.abs_diff(812) <= 50);
                let word = t.word(BX, false);
                let manual = can(
                    "CAN1",
                    &[
                        ("bitrate", rate),
                        ("seg1", 1 + (word >> 16 & 15)),
                        ("seg2", 1 + (word >> 20 & 7)),
                        ("prescaler", 1 + (word & 1023)),
                    ],
                );
                assert_eq!(
                    Settings::resolve(&manual, 0, "f407", hz)
                        .unwrap()
                        .arbitration,
                    t
                );
            }
        }
    }
    #[test]
    fn fd_brs_extended_filters_and_realizable_sampling() {
        let d = can(
            "FDCAN1",
            &[
                ("tx_mode", 1),
                ("rx_mask", 0x7f0),
                ("rx2_id", EXT | 5),
                ("brs", 1),
                ("data_bitrate", 2_000_000),
            ],
        );
        let p = Settings::resolve(&d, 0, "h743", 32_000_000).unwrap();
        assert_eq!(
            p.ranges().collect::<Vec<_>>(),
            [(0x120, 0x12f), (EXT | 5, EXT | 5)]
        );
        assert_eq!(p.words[2], AUTO | FLEX | FAST);
        assert_eq!(p.data.unwrap().sample_point, 750);
    }
    #[test]
    fn reject_unsound_timings_and_inconsistent_modes() {
        for (name, value) in [
            ("tx_mode", 3),
            ("retry_limit", 1),
            ("tx_mode", 2),
            ("timeout_ticks", 0),
            ("rx_id", 0x800),
            ("rx_mask", 0x800),
            ("rx2_id", 0x123),
            ("seg1", 6),
            ("bitrate", 333_333),
            ("bitrate", 0),
            ("sjw", 0),
            ("brs", 1),
            ("fd", 1),
            ("rx_fifo", 2),
            ("tdc_offset", 1),
        ] {
            assert!(
                Settings::resolve(&can("CAN1", &[(name, value)]), 0, "f407", 16_000_000).is_err(),
                "{name} {value}"
            );
        }
        assert!(!interval(0x7ff, EXT));
    }
}
