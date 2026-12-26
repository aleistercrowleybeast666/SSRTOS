//! Static clock tree. All arithmetic is exact and checked before code generation.
//! Only the host compiles the frequency solver and register tables.
use crate::{chip::Chip, validate::error, Diagnostic, Hardware, Mode, Project};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
#[cfg(test)]
mod compact;
mod mux;
mod usb;
mod outputs;
mod plan;
mod sleep;
pub use sleep::{sleep_controllers, SleepClocks, SleepPlan};
pub use mux::{selectors, AdcClock, Selector};
pub use outputs::AuxPll;
pub(crate) mod profile;
mod solve;
pub use plan::Plan;
pub use profile::{profile, Options, Point, Profile};
pub use solve::{check, Request, Solution};

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Source {
    Hsi,
    Hse,
    PllHsi,
    PllHse,
    Csi,
    PllCsi,
}

impl Source {
    pub fn name(self) -> &'static str {
        match self {
            Self::Hsi => "HSI",
            Self::Hse => "HSE",
            Self::PllHsi => "PLL_HSI",
            Self::PllHse => "PLL_HSE",
            Self::Csi => "CSI",
            Self::PllCsi => "PLL_CSI",
        }
    }
    fn external(self) -> bool {
        matches!(self, Self::Hse | Self::PllHse)
    }
    fn multiplied(self) -> bool {
        matches!(self, Self::PllHsi | Self::PllHse | Self::PllCsi)
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Pll {
    pub m: u32,
    pub n: u32,
    /// PLLP on F4/H7, PLLR on G4, constant 1 on F103.
    pub div: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Clock {
    pub source: Source,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hse_hz: Option<u32>,
    #[serde(default)]
    pub bypass: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pll: Option<Pll>,
    pub ahb_div: u32,
    pub apb1_div: u32,
    pub apb2_div: u32,
    pub voltage_scale: u8,
    pub flash_wait_states: u8,
    #[serde(default, skip_serializing_if = "Options::empty")]
    pub options: Options,
}

#[derive(Debug, Clone, Serialize)]
pub struct Rates {
    pub source: &'static str,
    pub input_hz: u32,
    pub sys_hz: u32,
    pub pll_vco_hz: Option<u32>,
    pub operating_point: Option<&'static str>,
    pub assumed_cpu_hz: Option<[u32; 2]>,
    pub cpu_hz: u32,
    pub systick_hz: u32,
    pub ahb_hz: u32,
    pub apb1_hz: u32,
    pub apb2_hz: u32,
    pub tim_apb1_hz: u32,
    pub tim_apb2_hz: u32,
    pub budget_hz: Option<u32>,
    pub peripheral_hz: BTreeMap<String, u32>,
    /// Adapter output frequencies, rounded up to the next whole Hz.
    #[serde(skip_serializing_if="BTreeMap::is_empty")]
    pub storage_hz: BTreeMap<String,u32>,
    /// Present only when a named SDMMC service requests a data rate.
    #[serde(skip_serializing_if="Option::is_none")]
    pub sdmmc_data_div: Option<u16>,
    #[serde(skip_serializing_if="Option::is_none")]
    pub sdmmc2_data_div: Option<u16>,
    /// Source rates, selected kernel inputs and shared fields before per-IP dividers.
    pub domains: BTreeMap<String, u32>,
    pub selected: BTreeMap<String, String>,
    pub adc: BTreeMap<String, AdcClock>,
    pub flash_wait_states: Option<u8>,
    pub voltage_scale: Option<u8>,
}

type Result<T> = std::result::Result<T, Diagnostic>;

fn issue(field: &str, msg: &str) -> Diagnostic {
    error("SS221", format!("clock.{field}"), msg)
}

fn divide(value: u32, divisor: u32, field: &str) -> Result<u32> {
    if divisor == 0 || !value.is_multiple_of(divisor) || value == 0 {
        Err(issue(
            field,
            "requires positive, integral frequencies in Hz",
        ))
    } else {
        Ok(value / divisor)
    }
}
fn apb(hclk: u32, prescaler: u32, key: &str) -> Result<(u32, u32)> {
    if !matches!(prescaler, 1 | 2 | 4 | 8 | 16) {
        return Err(issue(key, "expected divisor 1, 2, 4, 8 or 16"));
    }
    let pclk = divide(hclk, prescaler, key)?;
    Ok((pclk, if prescaler == 1 { pclk } else { pclk * 2 }))
}

impl Clock {
    fn input(&self, h: &Hardware, c: &Chip<'_>) -> Result<u32> {
        if self.source.external() != self.hse_hz.is_some()
            || (self.bypass && !self.source.external())
        {
            return Err(issue(
                "hse_hz",
                "declare an external source only when using HSE",
            ));
        }
        if self.source.multiplied() != self.pll.is_some() {
            return Err(issue(
                "pll",
                "PLL parameters must agree with the clock source",
            ));
        }
        let spec =
            profile(c.clock_key()).ok_or_else(|| issue("source", "no static clock description"))?;
        if self.options.hsi_div.is_some() && self.source!=Source::Hsi {
            return Err(issue("options.hsi_div","only direct HSI uses the HSI system prescaler"));
        }
        if let Some(hz) = self.hse_hz {
            if !profile::contains(
                if self.bypass {
                    spec.bypass
                } else {
                    spec.crystal
                },
                hz,
            ) {
                return Err(issue("hse_hz", "outside oscillator/bypass range"));
            }
            if spec.pads.iter().any(|p| h.pins.contains_key(p)) {
                return Err(issue(
                    "hse_hz",
                    "oscillator pins cannot be assigned to GPIO",
                ));
            }
            return Ok(hz);
        }
        if matches!(self.source, Source::Csi | Source::PllCsi) {
            return spec
                .oscillators
                .get("CSI")
                .copied()
                .ok_or_else(|| issue("source", "CSI is unavailable"));
        }
        divide(spec.oscillators["HSI"],self.options.hsi_div.unwrap_or(1),"options.hsi_div")
    }
    fn limits(&self, c: &Chip<'_>, sys: u32, hclk: u32, p1: u32, p2: u32) -> Result<&'static Point> {
        let p = self.options.point(c.clock_key(), sys)?;
        if c.compact_stm32() && p1!=p2 {
            return Err(issue("apb2_div","there is one APB prescaler. Use the same divider for both views"));
        }
        let hint = if c.driver == "h743" && !self.options.confirm_ldo {
            " For the higher LDO profile, verify internal LDO wiring before setting clock.options.confirm_ldo or using --ldo."
        } else {
            ""
        };
        if self.voltage_scale != p.scale {
            return Err(issue(
                "voltage_scale",
                &format!("{} requires voltage scale {}.{hint}", p.id, p.scale),
            ));
        }
        for (name, field, hz, max) in [
            ("AHB", "ahb_div", hclk, p.ahb),
            ("APB1", "apb1_div", p1, p.apb[0]),
            ("APB2", "apb2_div", p2, p.apb[1]),
        ] {
            if hz > max {
                return Err(issue(
                    field,
                    &format!(
                        "{name} at {hz} Hz exceeds the {} limit of {max} Hz. Increase the divider or reduce the input frequency.{hint}",
                        p.id
                    ),
                ));
            }
        }
        let flash = if matches!(c.driver,"f103"|"c031"|"c071") { sys } else { hclk };
        if self.flash_wait_states > p.max_ws
            || flash.max(c.clock_hz).div_ceil(p.flash_step) > u32::from(self.flash_wait_states) + 1
        {
            return Err(issue(
                "flash_wait_states",
                "insufficient or unsupported flash latency, including reset-clock transition",
            ));
        }
        Ok(p)
    }
}

impl Hardware {
    /// Validate every reservation including disabled devices and GPIO aliases.
    /// Only active owners may cause a SYSCFG register update.
    pub(crate) fn pin_routing(&self, c: &Chip<'_>) -> Result<(u32, u32)> {
        let bad=|s:String|error("SS211","remap",s);
        if !c.compact_stm32(){
            return if self.remap.is_empty(){Ok((0,0))}else{Err(bad("pin remap unavailable for this platform".into()))};
        }
        if let Some(v)=crate::chip::variant(c.mcu) {
            for group in v.tied {
                if group.iter().filter(|&&p|self.pins.contains_key(p)).count()>1 {
                    return Err(bad(format!("{} share one package pin",group.join("/"))));
                }
            }
        }
        let small=c.package.starts_with("TSSOP20")||c.package.starts_with("UFQFPN28");
        let mut count=0;
        let (mut mask,mut value)=(0,0);
        let active=|name:&str|self.devices.iter().any(|d|d.settings.get("init")==Some(&1)&&d.pins.iter().any(|p|p==name));
        for (a,b,bit) in [("PA9","PA11",8),("PA10","PA12",16)]{
            let explicit=self.remap.iter().any(|p|p==a);
            if explicit {count+=1;}
            let mapping=explicit || small && self.pins.contains_key(a);
            if mapping && (!self.pins.contains_key(a) || self.pins.contains_key(b)){
                return Err(bad(format!("remapping {a} to {b} requires {a} and excludes {b}")));
            }
            if active(b) || mapping && active(a) {
                mask|=bit;
                if mapping {value|=bit;}
            }
        }
        if count!=self.remap.len() {return Err(bad("use PA9 and/or PA10 once each".into()));}
        Ok((mask,value))
    }

    pub fn clock_rates(&self, c: &Chip<'_>) -> Result<Rates> {
        self.pin_routing(c)?;
        let (source, input, sys, ahb, apb1, apb2, pll_vco_hz) = match &self.clock {
            None => (c.reset_source(), c.clock_hz, c.clock_hz, 1, 1, 1, None),
            Some(x) => {
                let input = x.input(self, c)?;
                let (pll_vco_hz, sys) = if let Some(p) = x.pll {
                    let (vco, sys) = profile(c.clock_key())
                        .ok_or_else(|| issue("pll", "no adapter"))?
                        .pll(c.driver, x.source, input, p)?;
                    (Some(vco), sys)
                } else {
                    (None, divide(input,x.options.sys_div.unwrap_or(1),"options.sys_div")?)
                };
                (
                    x.source.name(),
                    input,
                    sys,
                    x.ahb_div,
                    x.apb1_div,
                    x.apb2_div,
                    pll_vco_hz,
                )
            }
        };
        if !matches!(ahb, 1 | 2 | 4 | 8 | 16 | 64 | 128 | 256 | 512) {
            return Err(issue("ahb_div", "invalid AHB divider"));
        }
        let ahb_hz = divide(sys, ahb, "ahb_div")?;
        // H7 D1CPRE is fixed at one. The CPU and AXI clocks are distinct.
        let cpu_hz = if c.driver == "h743" { sys } else { ahb_hz };
        let (p1, t1) = apb(ahb_hz, apb1, "apb1_div")?;
        let (p2, t2) = apb(ahb_hz, apb2, "apb2_div")?;
        let operating_point = self
            .clock
            .as_ref()
            .map(|x| x.limits(c, sys, ahb_hz, p1, p2).map(|p| p.id.as_str()))
            .transpose()?;
        let mut rates = Rates {
            source,
            pll_vco_hz,
            operating_point,
            assumed_cpu_hz: self
                .clock
                .as_ref()
                .and_then(|x| x.options.tolerance_ppm)
                .map(|ppm| profile::interval(cpu_hz, ppm)),
            input_hz: input,
            sys_hz: sys,
            cpu_hz,
            systick_hz: cpu_hz,
            ahb_hz,
            apb1_hz: p1,
            apb2_hz: p2,
            tim_apb1_hz: t1,
            tim_apb2_hz: t2,
            budget_hz: c.budget_timer().map(|_| t1),
            peripheral_hz: BTreeMap::new(),
            storage_hz: BTreeMap::new(),
            sdmmc_data_div: None,
            sdmmc2_data_div: None,
            domains: BTreeMap::new(),
            selected: BTreeMap::new(),
            adc: BTreeMap::new(),
            flash_wait_states: self.clock.as_ref().map(|x| x.flash_wait_states),
            voltage_scale: self.clock.as_ref().map(|x| x.voltage_scale),
        };
        if let Some(x) = &self.clock {
            outputs::synthesize(c, self, x, &mut rates)?;
            mux::resolve(c, self, x, &mut rates)?;
        }
        for d in &self.devices {
            if let Some(hz) = rates.driver_hz(&d.name, c.driver) {
                rates.peripheral_hz.insert(d.name.clone(), hz);
            }
        }
        Ok(rates)
    }
}

impl Rates {
    pub fn driver_hz(&self, name: &str, driver: &str) -> Option<u32> {
        if let Some(clock) = self.adc.get(name) {
            return Some(clock.hz);
        }
        if let Some(hz) = mux::frequency(&self.selected, &self.domains, driver, name) {
            return Some(hz);
        }
        Some(match name {
            "TIM1" | "TIM8" | "TIM9" | "TIM10" | "TIM11" | "TIM15" | "TIM16" | "TIM17" | "TIM20" => self.tim_apb2_hz,
            n if crate::routing::timer(n) => self.tim_apb1_hz,
            "SPI1" | "SPI2" | "SPI3" if driver == "h743" => 32_000_000,
            "SPI2" | "SPI3" => self.apb1_hz,
            "SPI6" | "LPUART1" if driver=="h743" => self.domains.get("PCLK4").copied().unwrap_or(self.apb1_hz),
            "SPI4" | "SPI5" | "USART1" | "USART6" | "SPI1" => self.apb2_hz,
            n if crate::routing::uart(n) => self.apb1_hz,
            "I2C1" | "I2C2" | "I2C3" | "I2C4" | "CAN1" | "CAN2" => self.apb1_hz,
            n if crate::dac::instance(n) => if driver=="g474"{self.ahb_hz}else{self.apb1_hz},
            n if crate::can::fd(n) && driver == "g474" => self.apb1_hz,
            n if crate::can::fd(n) && driver == "h743" => 32_000_000,
            "IWDG" => *profile(driver)?.oscillators.get("LSI")?,
            "WWDG" => self.apb1_hz,
            "LPTIM1" => self.apb1_hz,
            n if crate::lptim::instance(n) => self.domains.get("PCLK4").copied().unwrap_or(self.apb1_hz),
            "QUADSPI" | "FMC" => self.ahb_hz,
            n if crate::scan::adc(n) && matches!(driver, "f103" | "f407") => self.apb2_hz / 2,
            "ADC1" if matches!(driver, "c031" | "c071" | "g071") => self.apb1_hz / 2,
            n if crate::scan::adc(n) && driver == "g474" => self.ahb_hz / 2,
            n if crate::scan::adc(n) && driver == "h743" => self.ahb_hz / 4,
            n if n.starts_with("GPIO") && driver == "f103" => self.apb2_hz,
            n if n.starts_with("GPIO") => self.ahb_hz,
            _ => return None,
        })
    }
    pub fn bus(&self) -> [u32; 4] {
        [
            self.apb1_hz,
            self.apb2_hz,
            self.tim_apb1_hz,
            self.tim_apb2_hz,
        ]
    }
}

impl Project {
    pub fn rates(&self) -> Result<Rates> {
        use ss_stm32::media_clock::{qspi,Card};
        let chip = self.chip()?;
        let mut r = self.hardware.clock_rates(&chip)?;
        let named=self.native_card();
        for d in self.hardware.devices.iter().filter(|d| d.settings.get("init")==Some(&1)) {
            let n=d.name.as_str();
            let raw=d.settings.get("read_blocks")!=Some(&1);
            let fallback=match n {
                "SDIO" if chip.driver=="f407"=>if named {12_800_000} else {48_000_000},
                "SDMMC1"|"SDMMC2" if chip.driver=="h743"=>32_000_000,
                "QUADSPI" if chip.driver=="h743"=>64_000_000,
                "QUADSPI" if chip.driver=="g474"=>16_000_000,
                _=>continue,
            };
            let hz=if self.hardware.clock.is_some() {
                *r.peripheral_hz.get(n).ok_or_else(||issue(n,"card or serial NOR kernel clock missing"))?
            } else {
                r.peripheral_hz.insert(n.to_owned(),fallback);
                fallback
            };
            let card=match n {
                "SDIO"=>{
                    if hz>48_000_000 && matches!(chip.clock_key(),"f401"|"f411") {
                        return Err(issue(n,"use an SDIO kernel clock no higher than 48 MHz on this adapter"));
                    }
                    let p=Card::sdio(hz,named,raw).ok_or_else(||issue(n,"SDIO kernel must be 200 kHz to 50 MHz"))?;
                    if u64::from(r.apb2_hz)*8 < u64::from(p.startup_hz.max(p.data_hz))*3 {
                        return Err(issue(n,"PCLK2 must be at least 3/8 of the card clock"));
                    }
                    p
                },
                "SDMMC1"|"SDMMC2" if d.settings.contains_key("card_hz")=>{
                    let ppm=self.hardware.clock.as_ref().and_then(|c|c.options.tolerance_ppm).unwrap_or(0);
                    let card=Card::sdmmc_rate(hz,d.settings["card_hz"],ppm).ok_or_else(||issue(n,
                        "card_hz must be 400000..25000000 and permit a faster SDR divider than identification"))?;
                    let div=Some((card.data&1023) as u16);
                    if n=="SDMMC2" { r.sdmmc2_data_div=div; } else { r.sdmmc_data_div=div; }
                    card
                },
                "SDMMC1"|"SDMMC2"=>Card::sdmmc(hz,raw).ok_or_else(||issue(n,"SDMMC kernel must be 400 kHz to 200 MHz"))?,
                _=>{
                    let word=qspi(hz).ok_or_else(||issue(n,"QUADSPI input must be nonzero and at most 200 MHz"))?;
                    r.storage_hz.insert(format!("{n}.SCK"),hz.div_ceil(1+(word>>24)));
                    continue;
                }
            };
            r.storage_hz.insert(format!("{n}.ID"),card.startup_hz);
            r.storage_hz.insert(format!("{n}.DATA"),card.data_hz);
        }
        Ok(r)
    }
    pub fn supplementary_setup(&self)->bool{
        self.hardware.sleep_clocks.is_some() || self.vendor_clocks() || self.chip().is_ok_and(|c|self.hardware.pin_routing(&c).is_ok_and(|(m,_)|m!=0))
    }
    pub fn clock_plan(&self) -> Result<Plan> {
        let rates = self.rates()?;
        let chip = self.chip()?;
        let mut plan = plan::make(&chip, self.hardware.clock.as_ref(), &rates)?;
        for [addr,mask,value] in self.sleep_plan()?.steps {
            plan.steps.push([addr,mask,value,mask,value]);
            plan.checks.push([addr,mask,value]);
        }
        let (mask,value)=self.hardware.pin_routing(&chip)?;
        if mask!=0 {
            for (reg,m,v) in [(0x40021040,1,1),(0x40010000,mask,value)] {
                plan.steps.push([reg,m,v,m,v]);
                plan.checks.push([reg,m,v]);
            }
        }
        if let Some(v)=&self.hardware.vendor{
            let extensions=crate::vendor::extensions_for(&chip);
            for n in v.backends.keys(){
                if let Some(&[reg,bit,_])=extensions.get(n){
                    let mask=1u32<<bit;
                    plan.steps.push([reg,mask,mask,mask,mask]);
                    plan.checks.push([reg,mask,mask]);
                }
            }
        }
        Ok(plan)
    }

    pub(crate) fn validate_clocks(&self, c: &Chip<'_>) -> Result<Rates> {
        let hw = &self.hardware;
        crate::platform::validate(hw, c)?;
        self.sleep_plan()?;
        let r = self.rates()?;
        let k = &self.system.kernel;
        if let (Some([floor, _]), Some(latency)) = (r.assumed_cpu_hz, k.latency.as_ref()) {
            if latency.min_cpu_hz > floor {
                return Err(issue(
                    "options.tolerance_ppm",
                    "latency.min_cpu_hz exceeds declared CPU lower bound",
                ));
            }
        }
        if let Some(rate) = r.budget_hz {
            if self.system.mode == Mode::Protected
                && (k.tick_hz == 0
                    || !rate.is_multiple_of(k.tick_hz)
                    || !(2..=0x1000000).contains(&(rate / k.tick_hz)))
            {
                return Err(issue(
                    "apb1_div",
                    "budget timer cannot represent this tick period exactly",
                ));
            }
        }
        if hw.clock.is_none() {
            return Ok(r);
        }
        for d in hw
            .devices
            .iter()
            .filter(|d| d.settings.get("init") == Some(&1))
        {
            let ok = match d.name.as_str() {
                n if crate::routing::uart(n) => true,
                n if crate::routing::spi(n) => true,
                n if crate::routing::i2c(n) && d.route_bus(c.driver) => true,
                n if crate::dac::instance(n) => true,
                n if crate::lptim::instance(n) => true,
                "IWDG" | "WWDG" | "RTC" => true,
                // A normal internal flash read uses the already checked HCLK and latency.
                // Programming has a separate supply/geometry/maintenance contract.
                "FLASH" if !hw.flash_writable() => true,
                n if crate::can::classic(n) && d.ticketed_can() => matches!(c.driver,"f407"|"f103"),
                n if crate::can::fd(n) && d.ticketed_can() => {
                    matches!(c.driver, "g474" | "h743")
                        && r.peripheral_hz.get(&d.name).is_some_and(|&hz| {
                            hz <= if c.driver == "g474" {
                                170_000_000
                            } else {
                                80_000_000
                            }
                        })
                }
                "CAN1" => c.driver == "f407" && matches!(r.apb1_hz, 16_000_000 | 24_000_000),
                n if crate::routing::timer(n) && d.route_timer(c.driver) => true,
                "TIM1" | "TIM2" => r.peripheral_hz[&d.name].is_multiple_of(1_000_000),
                "I2C1" | "I2C2" => {
                    matches!(c.driver, "f103" | "f407")
                        && (2_000_000..=42_000_000).contains(&r.apb1_hz)
                        && r.apb1_hz.is_multiple_of(1_000_000)
                }
                "FMC" => c.driver=="h743" && r.peripheral_hz.contains_key("FMC"),
                "QUADSPI" => matches!(c.driver,"h743"|"g474") && r.storage_hz.contains_key("QUADSPI.SCK"),
                "SDMMC1"|"SDMMC2" => c.driver=="h743" && r.storage_hz.contains_key(&format!("{}.DATA",d.name)),
                "SDIO" => c.driver=="f407" && r.storage_hz.contains_key("SDIO.DATA"),
                "USB" if c.driver=="c071"=>r.peripheral_hz.get("USB")==Some(&48_000_000),
                "USB" if c.driver=="g474"=>r.selected.get("USB").is_some_and(|s|s=="HSI48"),
                "USB"=>{r.otg_word(d,c.driver).map_err(|e|issue("USB",e))?;true},
                _ if d.scan() => true,
                "ADC1" => {
                    c.driver == "f103"
                        || c.driver == "f407" && r.adc.get("ADC1").is_some_and(|a| a.divisor == 2)
                }
                s => s.starts_with("GPIO"),
            };
            if !ok {
                return Err(issue(
                    "source",
                    &format!("{} has no compatible clock adapter for this plan", d.name),
                ));
            }
        }
        Ok(r)
    }
}
