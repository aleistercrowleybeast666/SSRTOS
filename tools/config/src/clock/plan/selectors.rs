//! Clock plan composition. All PLL divider fields precede enabling any shared PLL.
use super::*;
use crate::clock::{selectors, AuxPll};

fn h7_ref(hz: u32) -> u32 {
    match hz {
        0..4_000_000 => 1,
        4_000_000..8_000_000 => 2,
        _ => 3,
    }
}
impl Plan {
    fn h7_pll(&mut self, rcc: u32, input: u32, index: u32, pll: &AuxPll) {
        let m_shift = 4 + 8 * index;
        self.update(rcc + 0x28, 0x3f << m_shift, pll.m << m_shift);
        let mut enable = h7_ref(input / pll.m) << (2 + index * 4);
        let mut div = pll.n - 1;
        let mut mask = 0x1ff;
        for (i, (_, d)) in pll.taps().into_iter().enumerate() {
            if let Some(d) = d {
                let shift = [9, 16, 24][i];
                mask |= 127 << shift;
                div |= (d - 1) << shift;
                enable |= 1 << (16 + index * 3 + i as u32);
            }
        }
        self.update(
            rcc + 0x2c,
            (15 << (index * 4)) | (7 << (16 + index * 3)),
            enable,
        );
        self.update(rcc + 0x30 + 8 * index, mask, div);
    }
    fn h7_plls(&mut self, rcc: u32, x: &Clock, r: &Rates) {
        let o = &x.options;
        if x.pll.is_none() && o.pll2.is_none() && o.pll3.is_none() {
            return;
        }
        self.update(
            rcc + 0x28,
            3,
            if x.source.external() {
                2
            } else {
                u32::from(matches!(x.source, Source::Csi | Source::PllCsi))
            },
        );
        let main = x.pll.map(|p| AuxPll {
            m: p.m,
            n: p.n,
            p: Some(p.div),
            q: o.outputs.get("PLL1Q").copied(),
            r: o.outputs.get("PLL1R").copied(),
        });
        let mut mask = 0;
        for (i, pll) in [main.as_ref(), o.pll2.as_ref(), o.pll3.as_ref()]
            .into_iter()
            .enumerate()
        {
            if let Some(pll) = pll {
                self.h7_pll(rcc, r.input_hz, i as u32, pll);
                mask |= 1 << (24 + 2 * i)
            }
        }
        self.update(rcc, mask, mask);
        self.keep(rcc, mask << 1, mask << 1)
    }
    pub(super) fn pll(&mut self, driver: &str, rcc: u32, x: &Clock, r: &Rates) {
        if driver == "h743" {
            return self.h7_plls(rcc, x, r);
        }
        let Some(p) = x.pll else { return };
        let ext = u32::from(x.source.external());
        let out = &x.options.outputs;
        match driver {
            "f103" => {
                let pre = ext & (p.m - 1);
                self.update(
                    rcc + 4,
                    0x3f0000,
                    (ext << 16) | (pre << 17) | ((p.n - 2) << 18),
                )
            }
            "f407" | "f401" | "f411" => {
                let q = out.get("PLL1Q").copied().unwrap_or(10);
                let fields = p.m | (p.n << 6) | ((p.div / 2 - 1) << 16) | (ext << 22) | (q << 24);
                self.update(rcc + 4, 0x0f43_7fff, fields);
                if let Some(i2s) = &x.options.i2s {
                    self.update(
                        rcc + 0x84,
                        if driver == "f411" {
                            0x7000_7fff
                        } else {
                            0x7000_7fc0
                        },
                        (if driver == "f411" { i2s.m } else { 0 })
                            | (i2s.n << 6)
                            | (i2s.r.unwrap() << 28),
                    );
                    self.update(rcc, 1 << 26, 1 << 26);
                    self.keep(rcc, 1 << 27, 1 << 27);
                }
            }
            "g071"=>{
                let mut fields=(2+ext)|((p.m-1)<<4)|(p.n<<8)|(1<<28)|((p.div-1)<<29);
                let mut mask=0xf101_7f73;
                if let Some(&d)=out.get("PLL1P"){
                    fields|=(1<<16)|((d-1)<<17);
                    mask|=31<<17;
                }
                if let Some(&d)=out.get("PLL1Q"){
                    fields|=(1<<24)|((d-1)<<25);
                    mask|=7<<25;
                }
                self.update(rcc+0xc,mask,fields);
            }
            "g474" => {
                let mut fields =
                    (2 + ext) | ((p.m - 1) << 4) | (p.n << 8) | (1 << 24) | ((p.div / 2 - 1) << 25);
                let mut mask = 0x0711_7ff3;
                if let Some(&d) = out.get("PLL1P") {
                    mask |= 31 << 27;
                    fields |= (1 << 16) | (d << 27);
                }
                if let Some(&d) = out.get("PLL1Q") {
                    mask |= 3 << 21;
                    fields |= (1 << 20) | ((d / 2 - 1) << 21);
                }
                self.update(rcc + 0x0c, mask, fields);
            }
            _ => unreachable!(),
        }
        self.update(rcc, 1 << 24, 1 << 24);
        self.keep(rcc, 1 << 25, 1 << 25);
    }
    pub(super) fn secondary(&mut self, driver: &str, rcc: u32, r: &Rates, x: &Clock) {
        if r.domains.contains_key("HSIUSB48"){
            self.update(rcc,1<<22,1<<22);
            self.keep(rcc,1<<23,1<<23);
        }
        if r.domains.contains_key("HSI48") {
            let (reg, bit) = if driver == "g474" {
                (rcc + 0x98, 0)
            } else {
                (rcc, 12)
            };
            self.update(reg, 1 << bit, 1 << bit);
            self.keep(reg, 2 << bit, 2 << bit);
        }
        if r.domains.contains_key("LSI") {
            let reg = rcc
                + match driver {
                    "c031"|"c071"|"g071"=>0x60,
                    "f103" => 0x24,
                    "g474" => 0x94,
                    _ => 0x74,
                };
            self.update(reg, 1, 1);
            self.keep(reg, 2, 2);
        }
        if r.domains.contains_key("LSE") || r.selected.contains_key("RTC") {
            match driver {
                "c031"|"c071"|"g071" if r.selected.contains_key("RTC")=>self.update(rcc+0x3c,1<<10,1<<10),
                "f103" => self.update(rcc + 0x1c, 3 << 27, 3 << 27),
                "g474" if r.selected.contains_key("RTC") => {
                    self.update(rcc + 0x58, 1 << 10, 1 << 10)
                }
                "h743" if r.selected.contains_key("RTC") => {
                    self.update(rcc + 0xf4, 1 << 16, 1 << 16)
                }
                _ => {}
            }
            let bdcr = rcc
                + match driver {
                    "c031"|"c071"|"g071"=>0x5c,
                    "f103" => 0x20,
                    "g474" => 0x90,
                    _ => 0x70,
                };
            if r.domains.contains_key("LSE") {
                self.update(bdcr, 5, 1 | u32::from(x.options.lse_bypass) << 2);
                self.keep(bdcr, 2, 2);
            }
            if let Some(source) = r.selected.get("RTC") {
                self.update(bdcr, 0x8300, if source == "LSE" { 0x8100 } else { 0x8200 });
            }
        }
        if driver == "f103" {
            if let Some(clk) = r.adc.values().next() {
                self.update(rcc + 4, 3 << 14, clk.control << 14)
            }
        }
    }
    pub(super) fn mux(&mut self, driver: &str, rcc: u32, r: &Rates) -> Result<()> {
        let all = selectors(driver).ok_or_else(|| issue("source", "unknown clock selector map"))?;
        // If CKPER is shared it has to be configured before any peripheral selects it.
        for (name, s) in r
            .selected
            .iter()
            .filter(|(g, _)| *g == "PER")
            .chain(r.selected.iter().filter(|(g, _)| *g != "PER"))
        {
            if name == "RTC" || (driver == "f407" && matches!(name.as_str(), "SDIO" | "USB")) {
                continue;
            }
            let m = all
                .get(name)
                .ok_or_else(|| issue("options.kernels", "unmapped selector field"))?;
            let idx = m
                .sources
                .iter()
                .position(|key| key == s)
                .ok_or_else(|| issue("options.kernels", "unmapped clock source"))?;
            self.update(
                rcc + m.reg,
                ((1 << m.bits) - 1) << m.shift,
                (idx as u32) << m.shift,
            );
        }
        Ok(())
    }
}
