use super::*;
use crate::validate::error;
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Peripheral {
    pub irq: u16,
    pub pins: BTreeMap<String, String>,
    pub af: Option<u8>,
    #[serde(default)]
    pub pin_af: BTreeMap<String, u8>,
    /// Alternative functions on a pad already used by this same controller.
    /// Keep the primary pins/pin_af map stable for existing template callers.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub alternatives: BTreeMap<String, BTreeMap<String, u8>>,
    pub dma: Option<String>,
    #[serde(default, skip_serializing_if="Option::is_none")]
    pub adc: Option<crate::scan::Properties>,
}
impl Peripheral {
    pub fn alternate_function(&self, pad: &str, signal: &str) -> Option<u8> {
        if self.pins.get(pad).is_some_and(|primary| primary == signal) {
            Some(self.pin_af.get(pad).copied().or(self.af).unwrap_or(0))
        } else {
            self.alternatives.get(pad)?.get(signal).copied()
        }
    }
}

pub fn afio_groups() -> BTreeMap<&'static str, crate::instances::AfioGroups> {
    crate::instances::AFIO.iter().copied().collect()
}

/// Immutable, host-only views. Keys are indices into the compiled registry,
/// never arbitrary project input. No file or project state is cached.
pub fn installed(part: &str) -> &'static BTreeMap<String, Peripheral> {
    use std::sync::OnceLock;
    static EMPTY: BTreeMap<String, Peripheral> = BTreeMap::new();
    static SLOTS: [OnceLock<BTreeMap<String, Peripheral>>; chip::PROFILES.len()] =
        [const { OnceLock::new() }; chip::PROFILES.len()];
    let Some(index) = chip::PROFILES.iter().position(|entry| entry.mcu == part) else {
        return &EMPTY;
    };
    SLOTS[index].get_or_init(|| assemble_database(chip::PROFILES[index].mcu))
}

/// Callers that tailor a project get their own copy of the base tables.
pub fn database(part: &str) -> BTreeMap<String, Peripheral> {
    installed(part).clone()
}

fn assemble_database(part: &str) -> BTreeMap<String, Peripheral> {
    let Some(input) = crate::platform::database(part) else {
        return BTreeMap::new();
    };
    let mut db = toml::from_str(input).expect("SDK peripheral database");
    if let Some(c) = chip::profile(part) {
        crate::routing::extend(c, &mut db);
        if let Some(group)=chip::variant(part){
            for &name in group.omit{db.remove(name);}
        }
        if c.driver=="c071" {
            db.insert("USB".into(),Peripheral{
                irq:ss_stm32::silicon::c071::USB_IRQ as u16,
                pins:BTreeMap::from([("PA11".into(),"USB_DM".into()),("PA12".into(),"USB_DP".into())]),
                af:None,pin_af:BTreeMap::new(),alternatives:BTreeMap::new(),dma:None,adc:None,
            });
        }
        for peripheral in db.values_mut(){
            peripheral.pins.retain(|key,_|pin_id(key).is_some_and(|(b,i)|c.allows_pad(b,i)));
            peripheral.pin_af.retain(|key,_|peripheral.pins.contains_key(key));
            peripheral.alternatives.retain(|key,_|peripheral.pins.contains_key(key));
        }
        for (name, irq) in [("WWDG", 0), ("IWDG", u16::MAX), ("RTC",u16::MAX)] {
            db.insert(
                name.into(),
                Peripheral {
                    irq,
                    pins: BTreeMap::new(),
                    pin_af: BTreeMap::new(),
                    alternatives: BTreeMap::new(),
                    af: None,
                    dma: None,
                    adc: None,
                },
            );
        }
    }
    db
}

impl Hardware {
    /// Resolve before assigning ownership or comparing usage across apps.
    pub fn controller<'a>(&'a self, name: &'a str) -> &'a str {
        self.bindings.get(name).map_or(name, String::as_str)
    }

    pub fn bound_permission(&self, grant: &Permission) -> Permission {
        let mut resolved = grant.clone();
        resolved.device = self.controller(&grant.device).to_owned();
        resolved
    }

    pub(crate) fn validate_bindings(&self) -> Result<(), Diagnostic> {
        if self.bindings.is_empty() {
            return Ok(());
        }
        let mut names = std::collections::BTreeSet::new();
        static RESERVED: std::sync::OnceLock<std::collections::BTreeSet<String>> =
            std::sync::OnceLock::new();
        let reserved = RESERVED.get_or_init(|| {
            chip::PROFILES
                .iter()
                .flat_map(|c| {
                    installed(c.mcu)
                        .keys().cloned()
                        .chain(crate::vendor::extensions(c.driver).keys().cloned())
                        .chain(c.budget_timer().map(|(name, _)| name.to_owned()))
                })
                .map(|key| key.to_ascii_uppercase())
                .collect()
        });
        for (logical, target) in &self.bindings {
            let upper = logical.to_ascii_uppercase();
            if !crate::validate::identifier(logical)
                || !names.insert(upper.clone())
                || matches!(upper.as_str(), "SYSTICK" | "PENDSV" | "SVC")
                || reserved.contains(&upper)
                || self
                    .devices
                    .iter()
                    .any(|d| d.name.eq_ignore_ascii_case(logical))
                || !self.devices.iter().any(|d| d.name == *target)
            {
                return Err(error("SS222", format!("bindings.{logical}"),
                    "use a unique logical identifier distinct from physical and kernel names, mapped to a declared device"));
            }
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, Serialize)]
pub struct ResolvedPin {
    pub bank: u8,
    pub index: u8,
    pub mode: u8,
    pub af: u8,
    pub open_drain: bool,
    pub high: bool,
    pub pull: u8,
    pub speed: u8,
}
#[derive(Clone, Debug, Serialize)]
pub struct ResolvedDevice {
    pub kind: String,
    pub enabled: bool,
    pub parameter: u32,
    pub pins: Vec<ResolvedPin>,
    pub mask: u16,
    pub outputs: u16,
    pub dma: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub can: Option<crate::can::Settings>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub route: Option<crate::routing::Route>,
    #[serde(skip_serializing_if="Vec::is_empty")]
    pub selects: Vec<crate::routing::Route>,
}
pub(crate) fn pin_id(s: &str) -> Option<(u8, u8)> {
    let bytes = s.as_bytes();
    if !(3..=4).contains(&s.len()) || bytes[0] != b'P' || !(b'A'..=b'K').contains(&bytes[1]) {
        return None;
    }
    let number = s.get(2..)?.parse::<u8>().ok()?;
    if number > 15 || s[2..] != number.to_string() {
        return None;
    }
    Some((bytes[1] - b'A', number))
}

impl Device {
    pub fn stepped_bus(&self, mode: Mode, driver: &str) -> bool {
        self.name=="DMA2D" && self.settings.get("init")==Some(&1)
            || self.scan()
            || self.event_bus()
            || self.burst()
            || crate::routing::bus(&self.name)
                && self.settings.get("init") == Some(&1)
                && (mode == Mode::Protected
                    || self.settings.get("stepped") == Some(&1)
                    || self.route_bus(driver))
    }

    pub fn stepped_adc(&self, mode: Mode) -> bool {
        !self.scan()
            && matches!(self.name.as_str(), "ADC1" | "ADC3")
            && self.settings.get("init") == Some(&1)
            && (mode == Mode::Protected || self.settings.get("stepped") == Some(&1))
    }

    pub fn uart_rx_irq(&self) -> bool {
        crate::routing::uart(&self.name)
            && self.settings.get("init") == Some(&1)
            && self.settings.get("rx_irq") == Some(&1)
    }
}

impl Project {
    pub fn has_dma2d(&self) -> bool {
        self.hardware.devices.iter().any(|d| d.name == "DMA2D" && d.settings.get("init") == Some(&1))
    }
    pub fn raster_bytes(&self) -> Option<u32> {
        let settings=&self.hardware.devices.iter().find(|d|d.name=="DMA2D"&&d.settings.get("init")==Some(&1))?.settings;
        let width=*settings.get("width")?;
        let height=*settings.get("height")?;
        if !(1..=1024).contains(&width)||!(1..=1024).contains(&height){return None}
        let size=width*height*2;
        (size<=262144 && size.is_multiple_of(32)).then_some(size)
    }
    pub fn usb_enabled(&self) -> bool {
        self.hardware.devices.iter().any(|d| d.name == "USB" && d.settings.get("init") == Some(&1))
    }
    pub fn resolve_devices(&self) -> Result<Vec<ResolvedDevice>, Diagnostic> {
        let result=self.device_requirements()?;
        if !result.is_empty() {
            self.check_scans(&result)?;
            self.exti_routes()?;
            self.dma_plan()?;
            self.frame_plan()?;
        }
        Ok(result)
    }
    // Compute the physical channels before assigning the first IOC owner.
    // No public caller can receive this projection as a validated project.
    pub(crate) fn device_requirements(&self) -> Result<Vec<ResolvedDevice>, Diagnostic> {
        if self.hardware.devices.is_empty() {
            return Ok(vec![]);
        }
        let chip = self.chip()?;
        let db = installed(&self.hardware.mcu);
        let rates = self.rates()?;
        if db.is_empty() {
            return Err(error("SS207", "devices", "no device profile for this part"));
        }
        if self.block_card(false).is_some() && self.block_card(true).is_some()
            && !(self.named_card(false) && self.named_card(true)) {
            return Err(error("SS208","devices","two block controllers need two named SDMMC storage owners. The legacy reader supports one card"));
        }
        // bxCAN shares filter initialization. FDCAN instances share the
        // clock and SRAM. Never run a legacy or vendor reset beside a plan.
        let live_can=|d:&Device|crate::can::instance(&d.name)&&d.settings.get("init")==Some(&1);
        let needs_plan=chip.driver=="f103"||self.hardware.devices.iter().any(Device::ticketed_can);
        if needs_plan&&self.hardware.devices.iter().any(|d|live_can(d)&&!d.ticketed_can()){
            return Err(error("SS208","devices","F103 and multi-controller CAN need ticketed configuration on each enabled port. Set tx_mode=0 (once), 1 (automatic) or 2 (bounded)"));
        }
        if self.hardware.devices.iter().any(live_can)&&self.hardware.vendor.as_ref().is_some_and(|v|
            v.devices.iter().any(|n|crate::can::instance(self.hardware.controller(n)))){
            return Err(error("SS208","devices","do not mix direct vendor CAN access with native controllers sharing filters, clocks or RAM"));
        }
        let mut result = Vec::new();
        let mut route_count = 0;
        for (i, d) in self.hardware.devices.iter().enumerate() {
            let issue = |s: &str| error("SS208", format!("devices[{i}]"), s);
            let init = d.settings.get("init").copied().unwrap_or(0);
            if init > 1 {
                return Err(issue("init must be 0 or 1"));
            }
            let enabled = init == 1;
            d.check_adc(chip.clock_key()).map_err(issue)?;
            let mut param = 0;
            let gpio = match d.name.as_bytes() {
                [b'G', b'P', b'I', b'O', bank @ b'A'..=b'K'] => Some(bank - b'A'),
                _ => None,
            };
            if gpio.is_some_and(|b| chip.gpio.get(b as usize).copied().unwrap_or(0) == 0) {
                return Err(issue("GPIO bank unavailable on this package"));
            }
            let desc = db.get(&d.name);
            if desc.is_none() && gpio.is_none() {
                return Err(issue("unsupported peripheral instance"));
            }
            if d.irq.is_some_and(|irq| desc.is_none_or(|v| v.irq != irq)) {
                return Err(issue("IRQ does not match the selected instance"));
            }
            if d.name=="DMA2D" && (chip.driver!="h743" || !d.pins.is_empty() ||
                d.irq.is_some() || d.dma.is_some() ||
                d.settings.keys().any(|k|!matches!(k.as_str(),"init"|"width"|"height")) ||
                enabled && (self.hardware.ram_bank!=RamBank::Main || self.raster_bytes().is_none())){
                return Err(issue("DMA2D requires H743 AXI SRAM, no pins, IRQ or DMA stream, and RGB565 width/height of 1..1024 with 32-byte aligned size up to 256 KiB"));
            }
            if let Some(s) = &d.dma {
                if !enabled
                    || self.hardware.ram_bank == RamBank::Dtcm
                    || desc.and_then(|v| v.dma.as_ref()) != Some(s)
                    || self.system.kernel.tickless
                {
                    return Err(issue(
                        "unsupported DMA mapping, inactive device, DTCM or tickless with DMA",
                    ));
                }
            }
            let mut pins = vec![];
            let mut outputs = 0;
            let mut mask = 0;
            for name in &d.pins {
                let (bank, index) = pin_id(name).ok_or_else(|| issue("unsupported pad"))?;
                let signal = self
                    .hardware
                    .pins
                    .get(name)
                    .ok_or_else(|| issue("unassigned pin"))?;
                if matches!(name.as_str(), "PA13" | "PA14") {
                    return Err(issue("SWD pads reserved"));
                }
                if !chip.allows_pad(bank, index) {
                    return Err(issue(
                        "pad is reserved or unavailable in this package profile",
                    ));
                }
                let mut pin = ResolvedPin {
                    bank,
                    index,
                    mode: 2,
                    af: 0,
                    open_drain: false,
                    high: false,
                    pull: 0,
                    speed: if chip.driver == "f103" { 0 } else { 2 },
                };
                if let Some(port) = gpio {
                    if port != bank {
                        return Err(issue("GPIO bank mismatch"));
                    }
                    pin.mode = match signal.as_str() {
                        "GPIO_Input" => 0,
                        "GPIO_Output" => {
                            outputs |= 1 << index;
                            1
                        }
                        _ => return Err(issue("GPIO requires explicit GPIO_Input or GPIO_Output")),
                    };
                    mask |= 1 << index;
                } else {
                    let spec = desc.unwrap();
                    let cs = d.select_index(signal).is_some();
                    let software = cs && d.settings.get("hw_cs") != Some(&1);
                    if software {
                        pin.mode = 1;
                        pin.high = true;
                    } else {
                        pin.af = spec.alternate_function(name, signal)
                            .ok_or_else(|| issue("pin/alternate-function mismatch"))?;
                    }
                    if crate::routing::i2c(&d.name) {
                        pin.open_drain = true;
                    }
                    if matches!(d.name.as_str(), "TIM1" | "TIM2") {
                        outputs = 1;
                    }
                    if d.scan()|| !enabled&&crate::scan::adc(&d.name) {
                        pin.mode = 3;
                        pin.af = 0;
                    } else if d.name == "ADC1" {
                        pin.mode = 3;
                        let channel = signal
                            .strip_prefix("ADC1_IN")
                            .and_then(|s| s.parse::<u8>().ok())
                            .filter(|n| *n < 16)
                            .ok_or_else(|| issue("ADC channel unavailable"))?;
                        if channel >= 10 || chip.driver == "g474" && !(1..=2).contains(&channel) {
                            return Err(issue("extended ADC channels require scan=1"));
                        }
                        mask |= 1 << channel;
                    }
                    if chip.driver=="f103" && d.spi_target() {
                        // On F1 only MISO is an alternate function output in slave mode.
                        pin.mode=if signal.ends_with("_MISO"){4}else{0};
                    }
                    if chip.driver=="f103" && crate::routing::uart(&d.name) {
                        if signal.ends_with("_CTS"){pin.mode=0}
                        if signal.ends_with("_RTS"){pin.mode=4}
                        if matches!(bank,2|3) || bank==1 && d.name=="USART1" {
                            pin.mode=if signal.ends_with("_RX")||signal.ends_with("_CTS"){0}else{4};
                        }
                    }
                    if d.single_wire() && signal.ends_with("_TX") {
                        pin.open_drain=true;
                        if chip.driver=="f103" {pin.mode=4;}
                    }
                    if chip.driver=="f103" && d.name=="CAN1" {
                        pin.mode=if signal=="CAN1_RX"{0}else{4};
                    }
                    if d.name=="FMC" {pin.speed=3;}
                    if d.name=="USB"&&matches!(chip.driver,"h743"|"f407"){pin.speed=3;}
                    if (d.name=="USB" && matches!(chip.driver,"g474"|"c071")) || crate::dac::instance(&d.name) {
                        // G4 and C071 route USB directly. Keep ordinary GPIO drivers disconnected.
                        pin.mode = 3;
                    }
                }
                pins.push(pin);
            }
            if gpio.is_some() {
                param = d.edge_mask();
                d.resolve_gpio(chip.driver, &mut pins, mask, outputs)
                    .map_err(issue)?;
            }
            // External channels occupy the 16-bit pad mask. Reserve the
            // parameter for the selected internal reference channel (or 0).
            let reference = d.settings.get("vrefint").copied().unwrap_or(0);
            if reference > 1 {
                return Err(issue("vrefint must be 0 or 1"));
            }
            if reference == 1 {
                param = crate::scan::vref(chip.clock_key(), &d.name)
                    .ok_or_else(|| issue("internal ADC reference unavailable on this device"))?;
            }
            if enabled && d.settings.get("no_cs")==Some(&1) && self.system.mode==crate::Mode::Protected {
                return Err(issue("external chip select lifecycle is not supervised. Choose a managed CS in Protected"));
            }
            let no_pads = d.settings.get("internal_test").copied().unwrap_or(0);
            let internal = match d.name.as_str() {
                "USART2" => d.dma.is_some(),
                "SPI1" => chip.driver == "f407" && d.stepped_bus(self.system.mode, chip.driver),
                _ => false,
            };
            if no_pads > 1 || (no_pads == 1 && (!pins.is_empty() || !internal)) {
                return Err(issue(
                    "internal_test=1 needs USART2 DMA or stepped F407 SPI1 with no pads",
                ));
            }
            if crate::can::instance(&d.name)
                && d.settings.get("external").is_some_and(|n| *n > 1)
            {
                return Err(issue("CAN external must be 0 or 1"));
            }
            if enabled {
                let required = match d.name.as_str() {
                    _ if d.scan() => !pins.is_empty() || reference == 1 || d.settings.get("temperature")==Some(&1) || d.settings.get("vbat")==Some(&1),
                    "ADC1" => !pins.is_empty() || reference == 1,
                    "ADC3" => pins.is_empty() && reference == 1,
                    n if crate::routing::timer(n) && d.uses_route(chip.driver) => {
                        if !self.system.kernel.enforce_permissions {
                            return Err(issue("routed timers require device permissions"));
                        }
                        d.timer_pads(&self.hardware, chip.driver, &mut pins)
                            .map_err(issue)?;
                        true
                    }
                    n if crate::dac::instance(n) => {
                        if d.settings.get("reset_on_stop")==Some(&1)&&!self.system.kernel.enforce_permissions {
                            return Err(issue("DAC reset_on_stop needs permission checks"));
                        }
                        true
                    }
                    "FMC" => {
                        if self.system.kernel.mpu || !self.system.kernel.enforce_permissions || self.system.mode==Mode::Protected {
                            return Err(issue("FMC mapped SDRAM needs Standard flat mode and declared permissions. No MPU mapping is installed"));
                        }
                        self.hardware.fmc_words()?.is_some()
                    }
                    "USB" => {
                        if !self.system.kernel.enforce_permissions {
                            return Err(issue("USB needs checked exclusive ownership"));
                        }
                        matches!(chip.driver,"g474"|"h743"|"f407"|"c071") && d.has_signals(&self.hardware,&["DM","DP"])
                    }
                    "QUADSPI" => d.has_signals(&self.hardware,&["CLK","BK1_NCS","BK1_IO0","BK1_IO1","BK1_IO2","BK1_IO3"]),
                    "SDIO" | "SDMMC1" | "SDMMC2" => match d.settings.get("bus_width").copied().unwrap_or(1) {
                        1 => d.has_signals(&self.hardware, &["D0","CK","CMD"]),
                        4 => d.has_signals(&self.hardware, &["D0","D1","D2","D3","CK","CMD"]),
                        _ => return Err(issue("bus_width must be 1 or 4 for an SD card")),
                    },
                    "TIM1" | "TIM2" | "FLASH" | "DMA2D" => true,
                    "USART2" | "SPI1" if no_pads == 1 => true,
                    name if crate::routing::uart(name) => d.uart_pins(&self.hardware),
                    name if crate::routing::bus(name) => d.bus_pins(&self.hardware),
                    n if crate::can::instance(n) => {
                        if d.settings.get("external")==Some(&1) {
                            d.has_signals(&self.hardware,&["TX","RX"])
                        }else if crate::can::classic(n) {
                            // bxCAN still samples RX in loopback, TX can be absent.
                            d.has_signals(&self.hardware,&["RX"])||d.has_signals(&self.hardware,&["TX","RX"])
                        }else{
                            pins.is_empty()
                        }
                    }
                    _ => desc.map_or(!pins.is_empty(), |p| p.pins.len() == pins.len()),
                };
                if !required {
                    return Err(issue("enabled instance is missing its pin set"));
                }
            }
            let k = &self.system.kernel;
            let stepped = d.settings.get("stepped").copied();
            if stepped.is_some_and(|v| v > 1 || (v == 1 && !enabled)) {
                return Err(issue(
                    "stepped requires 0 or an enabled SPI/I2C/ADC controller with value 1",
                ));
            }
            if d.clearable() {
                if !enabled
                    || !(64..=100000).contains(&k.tick_hz)
                    || !self
                        .system
                        .apps
                        .iter()
                        .flat_map(|a| &a.permissions)
                        .any(|g| {
                            self.hardware.controller(&g.device) == d.name
                                && g.exclusive
                                && g.first == 0
                                && g.last == 0
                                && g.rights == [Right::Manage]
                        })
                {
                    return Err(issue("I2C recovery requires an enabled single-master bus, 64..100000 Hz kernel ticks and a separate exclusive manage grant on 0"));
                }
            }
            d.check_frame().map_err(issue)?;
            let staged_bus = d.stepped_bus(self.system.mode, chip.driver);
            let staged_adc = d.stepped_adc(self.system.mode);
            if (staged_bus || staged_adc)
                && (stepped == Some(0) || k.tickless || !k.enforce_permissions)
            {
                return Err(issue("stepped UART/SPI/I2C/ADC/DMA2D needs periodic ticks and device permissions. Protected cannot select synchronous polling"));
            }
            if staged_adc {
                // An ADC has no output pins. Bit 0 selects the staged
                // single-shot API in the independently checked device row.
                outputs = 1;
            }
            if staged_bus {
                if d.settings.get("bus_clear") == Some(&1) && !d.clearable() {
                    return Err(issue(
                        "stepped I2C cannot pulse GPIO for bus_clear without single_master=1 and explicit recovery",
                    ));
                }
                // Bit 0 selects the staged API. Bit 1 suppresses *all* GPIO
                // accesses for the pin-free SPI register bench.
                mask = if no_pads == 1 { 3 } else { 1 };
            }
            let can = if d.ticketed_can() {
                if !enabled || !k.enforce_permissions || k.tickless {
                    return Err(issue(
                        "CAN tickets require init = 1, permission checks and periodic ticks",
                    ));
                }
                let hz = rates
                    .peripheral_hz
                    .get(&d.name)
                    .copied()
                    .ok_or_else(|| issue("CAN kernel clock unavailable"))?;
                mask = 0x8000;
                Some(crate::can::Settings::resolve(d, i, chip.driver, hz).map_err(issue)?)
            } else {
                None
            };
            let mut selects = Vec::new();
            let route = if d.routed(chip.driver) {
                let hz = rates
                    .peripheral_hz
                    .get(&d.name)
                    .copied()
                    .ok_or_else(|| issue("peripheral clock unavailable"))?;
                if d.dma.is_some() || no_pads != 0 {
                    return Err(issue("dedicated TX DMA bench mapping cannot be combined with a routed serial format"));
                }
                let mut selected = if crate::routing::spi(&d.name) {
                    selects=d.select_plans(&self.hardware,&pins,chip.clock_key(),hz,rates.cpu_hz).map_err(issue)?;
                    selects.remove(0)
                } else {
                    crate::routing::Route::resolve(d, chip.clock_key(), hz, rates.cpu_hz, &pins, &self.hardware).map_err(issue)?
                };
                if crate::lptim::instance(&d.name) {
                    if !k.enforce_permissions || k.tick_hz==0 {
                        return Err(issue("LPTIM requires ticks and exclusive device permissions"));
                    }
                    // Cap the nominal rate of periodic wakeups, separately from
                    // the single-shot start limit in the controller session.
                    selected.words[3]=hz.div_ceil(selected.words[1].saturating_mul(k.tick_hz)).max(2);
                    selected.words[5]=u32::from(!k.tickless);
                }
                if let Some(clk) = rates.adc.get(&d.name) {
                    selected.words[5] |= (1 << 17) | (clk.control << 11);
                }
                Some(selected)
            } else {
                None
            };
            let route_index = if route.is_some() {
                route_count += 1;
                route_count - 1
            } else {
                255
            };
            let kind = match d.name.as_str() {
                name if crate::routing::uart(name) => {
                    if enabled&&d.line()&&!k.enforce_permissions {
                        return Err(issue("UART line modes need permission checks and exclusive ownership"));
                    }
                    let rx = d.settings.get("rx_irq").copied().unwrap_or(0);
                    if rx > 1
                        || (rx == 1
                            && (!d.uart_rx_irq() || d.irq.is_none() || !k.enforce_permissions))
                    {
                        return Err(issue("rx_irq=1 requires an enabled USART with explicit IRQ and permission checks"));
                    }
                    if rx == 1 {
                        // USART2 bit 1 identifies a pin-free v2 receiver.
                        // Its idle polarity must not affect any routed pad.
                        mask = if no_pads == 1 && matches!(chip.driver, "g474" | "h743") {
                            3
                        } else {
                            1
                        };
                    }
                    param = *d.settings.get("baud").unwrap_or(&115200);
                    if !d.uses_route(chip.driver)
                        && ss_stm32::baud_divisor(rates.peripheral_hz[&d.name], param).is_err()
                    {
                        return Err(issue("baud outside supported divisor or tolerance"));
                    }
                    if d.uses_route(chip.driver) {
                        format!("Route({route_index})")
                    } else if d.name == "USART1" {
                        "Usart1".into()
                    } else {
                        "Usart2".into()
                    }
                }
                name if crate::routing::bus(name) && d.uses_route(chip.driver) => {
                    format!("Route({route_index})")
                }
                "SPI1" => {
                    param = *d.settings.get("mode").unwrap_or(&0);
                    if param > 3 {
                        return Err(issue("SPI mode must be 0..3"));
                    }
                    "Spi1".to_string()
                }
                "I2C1" | "I2C2" => {
                    param = *d.settings.get("bus_clear").unwrap_or(&0);
                    if param > 1 {
                        return Err(issue("bus_clear must be 0 or 1"));
                    }
                    if d.name == "I2C1" {
                        "I2c1".into()
                    } else {
                        "I2c2".into()
                    }
                }
                "CAN1" | "CAN2" => {
                    param = *d.settings.get("external").unwrap_or(&0);
                    if param > 1 {
                        return Err(issue("invalid CAN mode"));
                    }
                    "Can1".into()
                }
                n if crate::routing::timer(n) && d.uses_route(chip.driver) => {
                    if let Some(r) = &route {
                        param = r.words[2];
                        let channels = r.words[3];
                        mask = ((channels >> 8) & 15) as u16;
                        outputs = ((channels | channels >> 4) & 15) as u16;
                    }
                    format!("Route({route_index})")
                }
                "TIM1" | "TIM2" => {
                    param = *d.settings.get("period_us").unwrap_or(&1000);
                    if param == 0 || ((chip.driver == "f103" || d.name == "TIM1") && param > 65535)
                    {
                        return Err(issue("unsupported timer period"));
                    }
                    // Bit 0 in the timer mask denotes internal CH1 only.
                    // Routed channels use outputs and must never be combined.
                    let internal = d.settings.get("internal_pwm").copied().unwrap_or(0);
                    if internal > 1
                        || (internal == 1
                            && (!enabled || !pins.is_empty() || !(2..=65535).contains(&param)))
                    {
                        return Err(issue("internal_pwm=1 requires an enabled pinless timer and period_us in 2..65535"));
                    }
                    if internal == 1 {
                        mask = 1;
                    }
                    if d.name == "TIM1" {
                        "Tim1".into()
                    } else {
                        "Tim2".into()
                    }
                }
                n if crate::can::fd(n) && (can.is_some()||!enabled&&crate::can::additional(n)) => {
                    param = d.settings.get("external").copied().unwrap_or(0);
                    "Fdcan1".into()
                }
                "FDCAN1" => {
                    let rx = *d.settings.get("rx_id").unwrap_or(&0x123);
                    let external = *d.settings.get("external").unwrap_or(&0);
                    if rx > 0x7ff || external > 1 {
                        return Err(issue("FDCAN requires an 11-bit ID and external = 0 or 1"));
                    }
                    param = rx << 1 | external;
                    "Fdcan1".into()
                }
                _ if d.scan()||!enabled&&crate::scan::adc(&d.name)&&!matches!(d.name.as_str(),"ADC1"|"ADC3") => format!("Route({route_index})"),
                "ADC1" => "Adc1".into(),
                "ADC3" => "Adc3".into(),
                n if crate::dac::instance(n) => {
                    if let Some(r)=&route {
                        outputs=r.words[1] as u16;
                        param=r.words[5];
                    }
                    format!("Route({route_index})")
                }
                n if crate::lptim::instance(n) => {
                    if let Some(r)=&route {
                        param=r.words[0];
                        mask=r.words[1] as u16;
                    }
                    format!("Route({route_index})")
                }
                "FLASH" => {
                    param=self.hardware.flash_bytes;
                    if self.hardware.flash_writable(){
                        let plan=self.flash_range(d,&chip).map_err(issue)?;
                        mask=((plan.start-chip.flash)/1024) as u16;
                        outputs=(plan.bytes/1024) as u16;
                    } else if chip.g4_category()==3 && chip.flash_bytes<512*1024 && param>chip.flash_bytes/2 {
                        // On category 3 the second bank always starts at +256 KiB.
                        // A flat read above this first-bank limit needs DBANK=0.
                        mask=(chip.flash_bytes/2048) as u16;
                    }
                    "Flash".into()
                },
                "SDIO" | "SDMMC1" | "SDMMC2" => {
                    param = self.media_parameter(d, enabled).map_err(issue)?;
                    // The old single-block PIO profile is encoded as zero.
                    let second=d.name=="SDMMC2";
                    if param!=0 {
                        mask=((self.card_blocks(second)-1) as u16)
                            | (u16::from(self.card_idma(second))<<8) | (u16::from(self.card_wide(second))<<9);
                        outputs=if second {rates.sdmmc2_data_div} else {rates.sdmmc_data_div}.unwrap_or(0);
                    }
                    match d.name.as_str() {
                        "SDIO"=>"Sdio",
                        "SDMMC2"=>"Sdmmc2",
                        _=>"Sdmmc1",
                    }.into()
                }
                "DMA2D"=>{
                    if enabled{param=d.settings["width"] | d.settings["height"]<<16;}
                    "Dma2d".into()
                }
                "FMC"=>{
                    if enabled{param=self.hardware.fmc_words()?.ok_or_else(||issue("missing FMC timing"))?[1];}
                    "Fmc".into()
                }
                "USB"=>{
                    if enabled {
                        match chip.driver {
                            "g474"=>(),
                            "c071"=>param=match rates.selected.get("USB").map(String::as_str) {
                                Some("HSIUSB48")=>0,
                                Some("HSE")=>1,
                                _=>return Err(issue("select a C071 USB clock with the static clock solver")),
                            },
                            _=>param=rates.otg_word(d,chip.driver).map_err(issue)?,
                        }
                    }
                    "Usb".into()
                }
                "RTC"=>{
                    if enabled{param=self.rtc_word(d,&rates,chip.driver).map_err(issue)?;}
                    "Rtc".into()
                }
                "IWDG" | "WWDG" => {
                    if enabled {
                        param = self.watchdog_word(d, &rates, chip.driver).map_err(issue)?;
                    }
                    if d.name == "IWDG" {
                        "Iwdg".into()
                    } else {
                        "Wwdg".into()
                    }
                }
                "QUADSPI" => {
                    param = self.media_parameter(d, enabled).map_err(issue)?;
                    "QuadSpi".into()
                }
                _ => format!(
                    "Gpio({})",
                    gpio.ok_or_else(|| issue("missing peripheral implementation"))?
                ),
            };
            for k in d.settings.keys() {
                if k != "init"
                    && !(gpio.is_some() && crate::gpio::setting(k))
                    && !(crate::routing::uart(&d.name) && crate::routing::uart_setting(k))
                    && !(crate::routing::timer(&d.name) && crate::routing::timer_setting(k))
                    && !(d.scan() && crate::scan::setting(k))
                    && !(d.name=="DMA2D" && matches!(k.as_str(),"width"|"height"))
                    && !(d.name=="FLASH" && crate::iflash::setting(k))
                    && !(crate::lptim::instance(&d.name) && matches!(k.as_str(),"prescaler"|"counts"))
                    && !(chip.driver=="h743" && d.name=="USB" && k=="usb_regulator")
                    && !(d.name=="RTC"&&k=="allow_set")
                    && !(crate::dac::instance(&d.name)&&crate::dac::setting(k))
                    && !crate::watchdog::setting(&d.name, k)
                    && !crate::flow::setting(k)
                    && !crate::routing::bus_setting(&d.name, k)
                    && !(d.can_options() && crate::can::option(k))
                    && !(crate::can::instance(&d.name) && k=="external")
                    && !matches!(
                        (d.name.as_str(), k.as_str()),
                        ("USART1" | "USART2", "baud" | "rx_irq")
                            | ("USART2" | "SPI1", "internal_test")
                            | ("ADC1" | "ADC3", "vrefint")
                            | ("SPI1" | "I2C1" | "I2C2" | "ADC1" | "ADC3", "stepped")
                            | ("SPI1", "mode")
                            | ("I2C1" | "I2C2", "bus_clear")
                            | ("TIM1" | "TIM2", "period_us" | "internal_pwm")
                            | ("FDCAN1", "external" | "rx_id")
                            | ("SDIO" | "SDMMC1" | "SDMMC2", "read_blocks" | "max_blocks" | "idma" | "bus_width" | "card_hz")
                            | ("QUADSPI", "nor_blocks")
                            | ("SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI", "write_blocks")
                            | ("CAN1", "external")
                    )
                {
                    return Err(issue("unsupported peripheral setting"));
                }
            }
            result.push(ResolvedDevice {
                kind,
                enabled,
                parameter: param,
                pins,
                mask,
                outputs,
                dma: d.dma.is_some() || d.burst() || enabled && d.name=="DMA2D",
                can,
                route,
                selects,
            });
        }
        self.afio_map()?;
        // Primary routes retain the same ordinal for IRQs and DMA. Append
        // extra SPI formats and index them directly by (controller, CS).
        let mut next=route_count as u32;
        for d in &mut result {
            if d.selects.is_empty() {continue}
            d.parameter=(next<<8)|d.selects.len() as u32;
            next+=d.selects.len() as u32;
        }
        if chip.driver=="g474" {crate::scan::prime_common(&mut result);}
        Ok(result)
    }
}

impl Project {
    /// F103 MAPR selects a group, not an independent AF for each pad.
    /// Prefer the default projection when the active subset is ambiguous.
    pub fn afio_map(&self) -> Result<u32, Diagnostic> {
        if self.chip()?.driver != "f103" {
            return Ok(0);
        }
        let mut bits = 0;
        for (index, d) in self.hardware.devices.iter().enumerate() {
            if d.settings.get("init") != Some(&1) || d.pins.is_empty() {
                continue;
            }
            let Some((_, groups)) = crate::instances::AFIO.iter().find(|(name, _)| *name == d.name) else {
                continue;
            };
            let selection = groups.iter().find(|(_, pads)| {
                d.pins.iter().all(|pad| pads.contains(&pad.as_str()))
            }).ok_or_else(|| error("SS208", format!("devices[{index}].pins"),
                &format!("{} needs one F103 AFIO group. Choose a subset of {}",
                    d.name, groups.iter().map(|(_, pads)| pads.join("/")).collect::<Vec<_>>().join(" or "))))?;
            bits |= selection.0;
        }
        Ok(bits)
    }

    pub fn uses_bus(&self, d: &Device) -> bool {
        self.chip()
            .is_ok_and(|c| d.stepped_bus(self.system.mode, c.driver))
    }
}

#[cfg(test)]
mod installed_profiles {
    use super::*;

    #[test]
    fn cache_matches_fresh_profiles_and_project_edits_are_private() {
        for part in chip::PROFILES {
            let view = installed(part.mcu);
            assert!(std::ptr::eq(view, installed(part.mcu)));
            assert_eq!(
                serde_json::to_vec(view).unwrap(),
                serde_json::to_vec(&assemble_database(part.mcu)).unwrap(),
                "{}",
                part.mcu
            );
        }
        let mut edited = database("STM32F411RET6");
        edited.get_mut("USART1").unwrap().pins.clear();
        assert!(installed("STM32F411RET6")["USART1"].pins.contains_key("PA9"));
        assert!(!installed("STM32F401RET6")["USART1"].pins.contains_key("PA15"));
        assert!(installed("not-a-device").is_empty());
    }
}
