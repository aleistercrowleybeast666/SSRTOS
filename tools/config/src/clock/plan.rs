//! Platform register sequences. Applications cannot supply addresses, masks,
//! indirect callbacks or raw RCC values. A zero write mask means read only.
use super::{issue, Chip, Clock, Rates, Result, Source};
use serde::Serialize;
mod selectors;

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
    fn power(&mut self, driver: &str, rcc: u32, states: u32, hclk: u32, x: &Clock, r: &Rates) {
        match driver {
            "c031"|"c071"|"g071"=>{
                if driver=="g071" {
                    // VOS range 1 before raising HCLK, bounded wait on VOSF.
                    self.update(rcc+0x3c,1<<28,1<<28);
                    self.update(0x4000_7000,3<<9,1<<9);
                    self.test(0x4000_7014,1<<10,0);
                }
                self.update(0x4002_2000,7,states);
            }
            "f103" => self.update(0x4002_2000, 0x17, 0x10 | states),
            "f401" | "f411" => {
                self.update(rcc + 0x40, 1 << 28, 1 << 28);
                // RM0368/RM0383. Program VOS before PLLON, check VOSRDY after lock.
                let vos = if driver == "f401" { 2 } else { 3 };
                self.update(0x4000_7000, 3 << 14, vos << 14);
                self.update(0x4002_3c00, 7, states);
            }
            "f407" => {
                self.update(rcc + 0x40, 1 << 28, 1 << 28);
                self.keep(0x4000_7000, 1 << 14, 1 << 14); // reset Scale 1
                self.update(0x4002_3c00, 7, states);
            }
            "g474" => {
                self.update(rcc + 0x58, 1 << 28, 1 << 28);
                self.keep(0x4000_7000, 3 << 9, 1 << 9);
                self.keep(0x4000_7014, 1 << 10, 0);
                self.update(0x4000_7080, 1 << 8, u32::from(!boost(r)) << 8); // range 1, still on HSI16
                self.update(0x4002_2000, 15, states);
            }
            _ => {
                // Never select LDO over bypass. The opt-in board already uses LDO.
                let wr = if x.options.confirm_ldo {
                    self.keep(0x5802_480c, 3, 2);
                    self.update(0x5802_480c, 4, 0); // finish SCUEN without changing supply path
                    self.keep(0x5802_4804, 1 << 13, 1 << 13);
                    self.update(0x5802_4818, 0xc000, 0xc000);
                    self.keep(0x5802_4818, 0xe000, 0xe000);
                    self.keep(0x5802_4804, 0xe000, 0xe000);
                    match hclk {
                        0..=70_000_000 => 0,
                        70_000_001..=185_000_000 => 1,
                        _ => 2,
                    }
                } else {
                    self.keep(0x5802_4818, 0xe000, 0x6000);
                    u32::from(hclk > 45_000_000)
                };
                self.update(0x5200_2000, 0x3f, states | (wr << 4));
            }
        }
    }
    fn prescale(&mut self, driver: &str, rcc: u32, x: &Clock, r: &Rates) {
        let ppre = |d: u32| if d == 1 { 0 } else { 3 + d.ilog2() };
        let ahb = match x.ahb_div {
            1 => 0,
            2..=16 => 7 + x.ahb_div.ilog2(),
            _ => 6 + x.ahb_div.ilog2(),
        };
        let (p1, p2) = (ppre(x.apb1_div), ppre(x.apb2_div));
        match driver {
            "c031"|"c071"|"g071"=>{
                self.update(rcc+8,0x7f00,(ahb<<8)|(p1<<12));
                // HPRE and latency must be in force before HSISYS accelerates.
                let mut mask=7<<11;
                let reset=if driver=="g071"{1u32}else{4};
                let mut value=x.options.hsi_div.unwrap_or(if x.source==Source::Hsi {1}else{reset}).ilog2()<<11;
                if driver!="g071"{
                    mask|=7<<5;
                    value|=(x.options.hsiker_div.unwrap_or(1)-1)<<5;
                    if driver=="c071"{
                        mask|=7<<2;
                        value|=(x.options.sys_div.unwrap_or(1)-1)<<2;
                    }
                }
                self.update(rcc,mask,value);
            }
            "f407" => self.update(rcc + 8, 0xfcf0, (ahb << 4) | (p1 << 10) | (p2 << 13)),
            "f103" => self.update(rcc + 4, 0x3ff0, (ahb << 4) | (p1 << 8) | (p2 << 11)),
            "g474" if intermediate(driver, r) => {
                self.update(rcc + 8, 0x3f00, (p1 << 8) | (p2 << 11));
                self.steps.push([rcc + 8, 0xf0, 0x80, 0xf0, 0x80]);
            }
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

fn boost(r: &Rates) -> bool {
    r.operating_point == Some("range1_boost")
}
fn intermediate(driver: &str, r: &Rates) -> bool {
    driver == "g474" && r.ahb_hz > 80_000_000 && r.ahb_hz == r.sys_hz
}
pub(super) fn make(c: &Chip<'_>, config: Option<&Clock>, r: &Rates) -> Result<Plan> {
    let mut plan = Plan::default();
    let Some(x) = config else { return Ok(plan) };
    let (rcc, cfgr, ready, hsi, hse, pll, mask, shift) = match c.driver {
        "c031"|"c071"|"g071" => (0x4002_1000, 8, 1<<10, 0, 1, 2, 7, 3),
        "f103" => (0x4002_1000, 4, 1 << 1, 0, 1, 2, 3, 2),
        "f407" => (0x4002_3800, 8, 1 << 1, 0, 1, 2, 3, 2),
        "g474" => (0x4002_1000, 8, 1 << 10, 1, 2, 3, 3, 2),
        "h743" => (0x5802_4400, 16, 1 << 2, 0, 2, 3, 7, 3),
        _ => return Err(issue("source", "missing clock register plan")),
    };
    // These adapters take ownership after reset. Never edit a live PLL.
    let aux = match c.driver {
        "h743" => 0x3c000000,
        "f407" => 0x0c000000,
        _ => 0,
    };
    if c.compact_stm32() {
        let (expected,off)=if c.driver=="g071"{(0,0x0303_0000)}else{(2<<11,0x0003_0000)};
        plan.test(rcc, ready | off | (7<<11), ready|expected);
        if c.driver=="c071" {plan.test(rcc,7<<2,0);}
        if c.driver!="g071" && r.domains.contains_key("HSE") && !c.small_package(){
            // PF0/1. Read option bits without writing or unlocking flash.
            plan.keep(0x4002_2020,1<<21,1<<21);
        }
    } else {
        plan.test(rcc, ready | 0x0303_0000 | aux, ready);
    }
    plan.test(rcc + cfgr, (mask << shift) | mask, (hsi << shift) | hsi);
    if c.driver == "h743" {
        plan.keep(rcc, 0x1c, 4);
    }
    plan.power(
        c.clock_key(),
        rcc,
        u32::from(x.flash_wait_states),
        r.ahb_hz,
        x,
        r,
    );
    if r.domains.contains_key("CSI") {
        plan.update(rcc, 1 << 7, 1 << 7);
        plan.keep(rcc, 1 << 8, 1 << 8);
    }
    if r.domains.contains_key("HSE") {
        plan.update(
            rcc,
            1 << 18,
            u32::from(x.bypass || x.options.aux_bypass) << 18,
        );
        plan.update(rcc, 1 << 16, 1 << 16);
        plan.keep(rcc, 1 << 17, 1 << 17);
    }
    plan.keep(rcc, ready, ready);
    plan.secondary(c.driver, rcc, r, x);
    plan.pll(c.clock_key(), rcc, x, r);
    if matches!(c.clock_key(), "f401" | "f411") && x.pll.is_some() {
        plan.keep(0x4000_7004, 1 << 14, 1 << 14);
    }
    plan.prescale(c.driver, rcc, x, r);
    let sw = match x.source {
        Source::Hsi => hsi,
        Source::Hse => hse,
        Source::Csi => 1,
        _ => pll,
    };
    plan.update(rcc + cfgr, mask, sw);
    plan.keep(rcc + cfgr, mask << shift, sw << shift);
    if intermediate(c.driver, r) {
        // Keep HPRE=2 for at least the recommended 16 cycles after switching.
        for _ in 0..16 {
            plan.test(rcc + cfgr, 0xfc, 0x8c);
        }
        plan.update(rcc + cfgr, 0xf0, 0);
    }
    plan.mux(c.driver, rcc, r)?;
    Ok(plan)
}
