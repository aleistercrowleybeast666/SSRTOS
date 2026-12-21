//! Platform register sequences. Applications cannot supply addresses, masks,
//! indirect callbacks or raw RCC values. A zero write mask means read only.
use super::{issue, Chip, Clock, Rates, Result, Source};
use serde::Serialize;

#[derive(Clone, Debug, Default, Serialize)]
pub struct Plan {
    // address, write mask, value, readback mask, expected bits
    pub steps: Vec<[u32; 5]>,
    // Final stable fields, checked again on entry to protected accounting.
    pub checks: Vec<[u32; 3]>,
}

impl Plan {
    fn test(&mut self, a: u32, m: u32, v: u32) {
        self.steps.push([a, 0, 0, m, v]);
    }
    fn keep(&mut self, a: u32, m: u32, v: u32) {
        self.test(a, m, v);
        self.checks.push([a, m, v]);
    }
    fn update(&mut self, a: u32, m: u32, v: u32) {
        debug_assert_eq!(m & v, v);
        self.steps.push([a, m, v, m, v]);
        self.checks.push([a, m, v]);
    }
    fn power(&mut self, driver: &str, rcc: u32, states: u32, hclk: u32) {
        match driver {
            "f407" => {
                self.update(rcc + 0x40, 1 << 28, 1 << 28);
                self.keep(0x4000_7000, 1 << 14, 1 << 14); // reset Scale 1
                self.update(0x4002_3c00, 7, states);
            }
            "g474" => {
                self.update(rcc + 0x58, 1 << 28, 1 << 28);
                self.keep(0x4000_7000, 3 << 9, 1 << 9);
                self.keep(0x4000_7014, 1 << 10, 0);
                self.update(0x4000_7080, 1 << 8, 1 << 8); // range 1 normal, still on HSI16
                self.update(0x4002_2000, 15, states);
            }
            _ => {
                // Preserve the board-selected supply path. Never program CR3.
                self.keep(0x5802_4818, 0xe000, 0x6000); // VOS3 and VOSRDY
                self.update(
                    0x5200_2000,
                    0x3f,
                    states | if hclk > 45_000_000 { 0x10 } else { 0 },
                );
            }
        }
    }
    fn pll(&mut self, driver: &str, rcc: u32, x: &Clock, r: &Rates) {
        let Some(p) = x.pll else { return };
        let ext = u32::from(x.source.external());
        match driver {
            "f407" => {
                let fields = p.m | (p.n << 6) | ((p.div / 2 - 1) << 16) | (ext << 22) | (10 << 24);
                self.update(rcc + 4, 0x0f43_7fff, fields);
            }
            "g474" => {
                let fields =
                    (2 + ext) | ((p.m - 1) << 4) | (p.n << 8) | (1 << 24) | ((p.div / 2 - 1) << 25);
                self.update(rcc + 0x0c, 0x0711_7ff3, fields);
            }
            _ => {
                let range = match r.input_hz / p.m {
                    0..4_000_000 => 1,
                    4_000_000..8_000_000 => 2,
                    _ => 3,
                };
                self.update(rcc + 0x28, 0x3f3, (ext * 2) | (p.m << 4));
                self.update(rcc + 0x2c, 0x0007_000f, range << 2 | 1 << 16);
                self.update(rcc + 0x30, 0xffff, (p.n - 1) | ((p.div - 1) << 9));
            }
        }
        self.update(rcc, 1 << 24, 1 << 24);
        self.keep(rcc, 1 << 25, 1 << 25);
    }
    fn prescale(&mut self, driver: &str, rcc: u32, x: &Clock) {
        let ppre = |d: u32| if d == 1 { 0 } else { 3 + d.ilog2() };
        let ahb = match x.ahb_div {
            1 => 0,
            2..=16 => 7 + x.ahb_div.ilog2(),
            _ => 6 + x.ahb_div.ilog2(),
        };
        let (p1, p2) = (ppre(x.apb1_div), ppre(x.apb2_div));
        match driver {
            "f407" => self.update(rcc + 8, 0xfcf0, (ahb << 4) | (p1 << 10) | (p2 << 13)),
            "g474" => self.update(rcc + 8, 0x3ff0, (ahb << 4) | (p1 << 8) | (p2 << 11)),
            _ => {
                self.update(rcc + 0x10, 1 << 15, 0); // TIMPRE=0
                self.update(rcc + 0x18, 0xf7f, ahb | (p1 << 4));
                self.update(rcc + 0x1c, 0x770, (p1 << 4) | (p2 << 8));
                self.update(rcc + 0x20, 0x70, p1 << 4);
            }
        }
    }
}

pub(super) fn make(c: &Chip, config: Option<&Clock>, r: &Rates) -> Result<Plan> {
    let mut plan = Plan::default();
    let Some(x) = config else { return Ok(plan) };
    let (rcc, cfgr, ready, hsi, hse, pll, mask, shift) = match c.driver {
        "f407" => (0x4002_3800, 8, 1 << 1, 0, 1, 2, 3, 2),
        "g474" => (0x4002_1000, 8, 1 << 10, 1, 2, 3, 3, 2),
        "h743" => (0x5802_4400, 16, 1 << 2, 0, 2, 3, 7, 3),
        _ => return Err(issue("source", "missing clock register plan")),
    };
    // These adapters take ownership after reset. Never edit a live PLL.
    plan.test(rcc, ready | 0x0303_0000, ready);
    plan.test(rcc + cfgr, (mask << shift) | mask, (hsi << shift) | hsi);
    if c.driver == "h743" {
        plan.keep(rcc, 0x1c, 4);
    }
    plan.power(c.driver, rcc, u32::from(x.flash_wait_states), r.ahb_hz);
    if x.source.external() {
        plan.update(rcc, 1 << 18, u32::from(x.bypass) << 18);
        plan.update(rcc, 1 << 16, 1 << 16);
        plan.keep(rcc, 1 << 17, 1 << 17);
    } else {
        plan.keep(rcc, ready, ready);
    }
    plan.pll(c.driver, rcc, x, r);
    plan.prescale(c.driver, rcc, x);
    let sw = match x.source {
        Source::Hsi => hsi,
        Source::Hse => hse,
        _ => pll,
    };
    plan.update(rcc + cfgr, mask, sw);
    plan.keep(rcc + cfgr, mask << shift, sw << shift);
    Ok(plan)
}
