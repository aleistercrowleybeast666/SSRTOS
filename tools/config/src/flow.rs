//! Static controller-to-DMA matching. Explicit reservations are hard constraints.
//! A slot is one physical channel/stream, not a request selector.
use crate::{routing, validate::error, Device, Diagnostic, Project, RamBank, Right};
use serde::Deserialize;
use std::collections::BTreeMap;
use std::sync::OnceLock;

#[derive(Deserialize)]
#[serde(untagged)]
enum Entry {
    Fixed(String),
    Mux(u8),
    Basic { bdma: u8 },
}
type Map = BTreeMap<String, BTreeMap<String, Entry>>;
type OptionPair = (u8, u8);
fn all_routes() -> &'static Map {
    static ROUTES: OnceLock<Map> = OnceLock::new();
    ROUTES.get_or_init(|| {
        toml::from_str(include_str!("../../../platform/stm32/streams.toml"))
            .expect("SDK DMA schema")
    })
}
fn dma_base(driver: &str) -> &str {
    if driver == "g431" { "g474" } else { crate::instances::base_driver(driver) }
}
/// Host inventory uses the allocator's exact (physical slot, selector) pairs.
/// This is capability data, not a grant or a claim that a slot is free.
pub fn catalog(driver: &str) -> BTreeMap<&'static str, Vec<(u8, u8)>> {
    let base = dma_base(driver);
    all_routes()
        .get(base)
        .into_iter()
        .chain(all_routes().get(driver).filter(|_| base!=driver))
        .flat_map(|m| m.keys())
        .map(|k| (k.as_str(), choices(driver, k)))
        .collect()
}

pub(crate) fn channel_count(driver:&str)->u8 {
    use ss_stm32::silicon::{c031,c071,g071};
    match driver {
        "c031"=>c031::DMA_CHANNELS,
        "c071"=>c071::DMA_CHANNELS,
        "g071"=>g071::DMA_CHANNELS,
        "f103"=>7,
        "g474"|"h743"|"f407"=>16,
        _=>0,
    }
}
pub(crate) fn choices(driver: &str, request: &str) -> Vec<OptionPair> {
    let base = dma_base(driver);
    let find = |key:&str| all_routes().get(key).and_then(|r|r.get(request));
    match find(driver).or_else(||find(base)) {
        None => vec![],
        Some(Entry::Basic { bdma }) if base=="h743" && (9..=14).contains(bdma) =>
            (17..=24).map(|n| (n, *bdma)).collect(),
        Some(Entry::Basic { .. }) => vec![],
        Some(Entry::Mux(id)) => (1..=channel_count(base))
            // Preserve the eight-slot address namespace of each controller.
            .filter(|&n| driver != "g431" || matches!(n, 1..=6 | 9..=14))
            .map(|n| (n, *id)).collect(),
        Some(Entry::Fixed(spec)) => spec
            .split_whitespace()
            .map(|s| {
                let (slot, request) = s.split_once('@').unwrap_or((s, "0"));
                (slot.parse().unwrap(), request.parse().unwrap())
            })
            .collect(),
    }
}

pub fn setting(s: &str) -> bool {
    matches!(
        s,
        "dma_tx" | "dma_rx" | "dma_tx_slot" | "dma_rx_slot" | "dma_circular"
    )
}
impl Device {
    pub fn uart_ring(&self) -> bool {
        routing::uart(&self.name)
            && self.settings.get("init") == Some(&1)
            && self.settings.get("dma_circular") == Some(&1)
    }
    pub fn burst(&self) -> bool {
        self.settings.keys().any(|k| setting(k))
    }
    fn check_burst(&self, driver: &str) -> Result<(), &'static str> {
        let get = |key: &str| self.settings.get(key).copied().unwrap_or(0);
        let limit = if driver=="h743" {24} else {16};
        let tx = get("dma_tx");
        let rx = get("dma_rx");
        if self.dma.is_some()
            || self.settings.get("init") != Some(&1)
            || tx > 1
            || rx > 1
            || tx | rx == 0
            || (tx == 0 && get("dma_tx_slot") != 0)
            || (rx == 0 && get("dma_rx_slot") != 0)
            || get("dma_tx_slot") > limit
            || get("dma_rx_slot") > limit
            || self.settings.get("dma_tx_slot") == Some(&0)
            || self.settings.get("dma_rx_slot") == Some(&0)
        {
            return Err("DMA burst needs init=1 and dma_tx or dma_rx=1 with optional matching physical slots. Do not mix legacy dma");
        }
        if get("dma_circular") > 1 || get("dma_circular") == 1 && (!self.uart_ring() || rx != 1) {
            return Err("dma_circular=1 requires UART DMA RX without an IRQ-owned buffer");
        }
        if routing::uart(&self.name) {
            let direction = self.settings.get("direction").copied().unwrap_or(3);
            if (tx | rx << 1) & !direction != 0
                || rx != 0 && get("rx_irq") != 0
                || get("data_bits") > 9
                || get("idle") > (rx | get("rx_irq"))
            {
                return Err("UART DMA needs matching TX/RX pins, <=9 payload bits and a single receiver. IDLE requires DMA RX or RX interrupt");
            }
        } else if self.scan() {
            if tx != 0 || rx != 1 {
                return Err("ADC only supports DMA reception");
            }
        } else if routing::spi(&self.name) {
            if get("half_duplex") == 1 {
                if rx == 1 && driver != "h743" {
                    return Err("SPI single-line master DMA receive requires a bounded TSIZE on H743. Enable TX only");
                }
            } else if rx != 1 || tx != 1 {
                return Err("full-duplex SPI DMA requires both directions");
            }
        } else if routing::i2c(&self.name) {
            if !matches!(driver, "f103" | "f407" | "g474" | "h743" | "c031" | "c071" | "g071") {
                return Err("I2C DMA needs a mapped channel and request");
            }
        } else {
            return Err("selected peripheral has no DMA transfer adapter");
        }
        Ok(())
    }
}

struct Flow {
    index: usize,
    tx: bool,
    name: String,
    channels: Vec<OptionPair>,
}
/// An augmenting path may move an unpinned previous request. No
/// exponential enumeration of possible DMAMUX assignments.
fn place(
    i: usize,
    flows: &[Flow],
    busy: u32,
    seen: &mut u32,
    slots: &mut [Option<usize>; 25],
) -> bool {
    for &(slot, _) in &flows[i].channels {
        let bit = 1 << slot;
        if (busy | *seen) & bit != 0 {
            continue;
        }
        *seen |= bit;
        let pos = usize::from(slot);
        if slots[pos].is_none_or(|j| place(j, flows, busy, seen, slots)) {
            slots[pos] = Some(i);
            return true;
        }
    }
    false
}
fn assign(flows: &[Flow], busy: u32) -> Result<Vec<OptionPair>, String> {
    let mut slots = [None; 25];
    for i in 0..flows.len() {
        if !place(i, flows, busy, &mut 0, &mut slots) {
            let blockers = flows[i]
                .channels
                .iter()
                .filter_map(|(n, _)| slots[usize::from(*n)].map(|i| flows[i].name.as_str()))
                .collect::<Vec<_>>();
            return Err(format!("no available DMA resource for {}. Candidates {:?}, reserved bitmask {busy:#x}, conflict with {blockers:?}",flows[i].name,flows[i].channels));
        }
    }
    Ok(flows
        .iter()
        .enumerate()
        .map(|(i, f)| {
            *f.channels
                .iter()
                .find(|(slot, _)| slots[usize::from(*slot)] == Some(i))
                .unwrap()
        })
        .collect())
}

pub type Plan = [u8; 8];
impl Project {
    pub fn burst_slots(&self) -> Result<usize, Diagnostic> {
        Ok(self
            .dma_plan()?
            .iter()
            .map(|r| usize::from(r[2] != 0) + usize::from(r[4] != 0))
            .sum())
    }
    /// The SRAM4 pool follows the AXI pool in logical slot order.
    pub fn bdma_slots(&self) -> Result<usize, Diagnostic> {
        Ok(self.dma_plan()?.iter()
            .map(|r| usize::from(r[2] > 16) + usize::from(r[4] > 16)).sum())
    }
    pub fn has_burst(&self) -> bool {
        self.hardware.devices.iter().any(Device::burst)
    }
    pub fn ring_idle(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.uart_ring() && d.settings.get("idle") == Some(&1))
    }
    pub fn ring_uart(&self) -> bool {
        self.hardware.devices.iter().any(Device::uart_ring)
    }
    pub fn split_uart(&self) -> bool {
        self.hardware.devices.iter().any(Device::split_uart)
    }
    pub fn burst_uart(&self) -> bool {
        self.hardware
            .devices
            .iter()
            .any(|d| d.burst() && routing::uart(&d.name))
    }
    /// Each row holds device, owner, TX slot/request, RX slot/request and
    /// two compact indexes into disjoint aligned 64-byte kernel buffers.
    pub fn dma_plan(&self) -> Result<Vec<Plan>, Diagnostic> {
        if !self.has_burst() {
            return Ok(vec![]);
        }
        let hw = &self.hardware;
        let chip = self.chip()?;
        let driver = chip.driver;
        let mut busy = 0u32;
        let mut flows = vec![];
        let mut plan = vec![];
        for (id, d) in hw.devices.iter().enumerate() {
            let issue = |s: &str| error("SS208", format!("devices[{id}]"), s);
            if d.dma.is_some() {
                busy |= 1 << if driver == "f407" { 7 } else { 1 };
            }
            if !d.burst() {
                continue;
            }
            if hw.ram_bank == RamBank::Dtcm
                || !self.system.kernel.enforce_permissions
                || self.system.kernel.tickless
            {
                return Err(issue("DMA burst requires reachable main SRAM, enforced permissions and a periodic deadline clock"));
            }
            d.check_burst(driver).map_err(issue)?;
            let mut owner = None;
            let mut rights = 0;
            for (i, a) in self.system.apps.iter().enumerate() {
                for g in a
                    .permissions
                    .iter()
                    .filter(|g| hw.controller(&g.device) == d.name)
                {
                    if d.clearable()
                        && g.rights == [Right::Manage]
                        && g.exclusive
                        && g.first == 0
                        && g.last == 0
                        && owner.is_none_or(|old| old == i)
                    {
                        owner = Some(i);
                        continue;
                    }
                    if !g.exclusive
                        || !g.rights.contains(&Right::Dma)
                        || owner.is_some_and(|old| old != i)
                        || g.rights
                            .iter()
                            .any(|r| !matches!(r, Right::Read | Right::Write | Right::Dma))
                    {
                        return Err(issue("DMA needs one exclusive application, DMA on every grant and no administrative rights"));
                    }
                    owner = Some(i);
                    rights |= u32::from(g.rights.contains(&Right::Write))
                        | u32::from(g.rights.contains(&Right::Read)) << 1;
                }
            }
            let app = owner.ok_or_else(|| issue("DMA owner missing"))?;
            let dma_mask = d.settings.get("dma_tx").copied().unwrap_or(0)
                | d.settings.get("dma_rx").copied().unwrap_or(0) << 1;
            // A capability to poll the opposite UART direction does not
            // allocate a stream, a request or a staging buffer for it.
            let available = if d.split_uart() { 3 } else { dma_mask };
            if rights & dma_mask != dma_mask || rights & !available != 0 {
                return Err(issue(
                    "DMA write/TX and read/RX grants must match selected directions",
                ));
            }
            let row = [
                u8::try_from(id).map_err(|_| issue("DMA device index"))?,
                u8::try_from(app).map_err(|_| issue("DMA owner index"))?,
                0,
                0,
                0,
                0,
                255,
                255,
            ];
            for (i, dir) in ["TX", "RX"].into_iter().enumerate() {
                if dma_mask & (1 << i) == 0 {
                    continue;
                }
                let key = format!("dma_{}_slot", dir.to_lowercase());
                let pin = d.settings.get(&key).copied().unwrap_or(0);
                let name = if d.scan() {
                    d.name.clone()
                } else {
                    format!("{}_{dir}", d.name)
                };
                let mut channels = choices(chip.dma_key(), &name);
                channels.retain(|(slot, _)| pin == 0 || u32::from(*slot) == pin);
                if channels.is_empty() {
                    return Err(issue(&format!("unsupported DMA route {name} slot {pin}")));
                }
                flows.push(Flow {
                    index: plan.len(),
                    tx: i == 0,
                    name,
                    channels,
                });
            }
            plan.push(row)
        }
        let slots = assign(&flows, busy).map_err(|s| error("SS205", "devices", s))?;
        // Index only the selected directions. Keep AXI and SRAM4 disjoint
        // even when their devices are interleaved in hardware.toml.
        let mut next = [0u8, slots.iter().filter(|(slot,_)| *slot<=16).count() as u8];
        for (flow, (slot, sel)) in flows.iter().zip(slots) {
            let idx = if flow.tx { 2 } else { 4 };
            plan[flow.index][idx] = slot;
            plan[flow.index][idx + 1] = sel;
            let counter = &mut next[usize::from(slot > 16)];
            plan[flow.index][if flow.tx {6} else {7}] = *counter;
            *counter += 1;
        }
        Ok(plan)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn requests(driver: &str, names: &[&str]) -> Vec<Flow> {
        names
            .iter()
            .enumerate()
            .map(|(index, s)| Flow {
                index,
                tx: s.ends_with("_TX"),
                name: s.to_string(),
                channels: choices(driver, s),
            })
            .collect()
    }
    #[test]
    fn unique_streams_backtrack_to_an_alternate_hard_route() {
        let mut f = requests("f407", &["I2C1_RX", "UART5_RX", "USART2_TX"]);
        assert_eq!(assign(&f, 0).unwrap(), [(6, 1), (1, 4), (7, 4)]);
        assert!(assign(&f, 1 << 7).is_err());
        f[0].channels.truncate(1);
        assert!(assign(&f, 0).is_err());
        assert!(assign(&requests("f103", &["USART2_RX", "I2C1_TX"]), 0).is_err());
        assert_eq!(choices("h743", "I2C4_RX"),(17..=24).map(|s|(s,13)).collect::<Vec<_>>());
        assert!(choices("h743","I2C1_RX").iter().all(|r|r.0<=16));
    }
    #[test]
    fn d3_channels_never_borrow_an_axi_slot() {
        let mut f=requests("h743",&["SPI6_RX","SPI6_TX","I2C4_RX","I2C4_TX","LPUART1_RX","LPUART1_TX"]);
        assert!(assign(&f,0x1_fffe).unwrap().iter().all(|r| r.0>16));
        assert!(assign(&f,0x1fe_0000).is_err());
        f[0].channels.truncate(1);
        f[1].channels.truncate(1);
        assert!(assign(&f,0).is_err());
    }
    #[test]
    fn mux_slots_are_distinct_including_reserved_legacy_tx() {
        for family in ["g474", "h743"] {
            let mut routes = requests(family, &["SPI2_RX"; 16]);
            let assignment = assign(&routes, 0).unwrap();
            assert_eq!(
                assignment
                    .iter()
                    .map(|r| r.0)
                    .collect::<std::collections::BTreeSet<_>>()
                    .len(),
                16
            );
            assert!(assign(&routes, 2).is_err());
            routes.pop();
            assert!(assign(&routes, 2).unwrap().iter().all(|p| p.0 != 1));
        }
    }
}
