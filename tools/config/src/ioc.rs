//! Read CubeMX key/value data without executing generators or HAL code.
//! Only signals in the selected device database may become active routes.
mod adc;
mod lptim;
mod can;
mod clock;
mod dma;
mod gpio;
mod grants;
mod supervision;
mod serial;
mod spi;
mod i2c;
mod timer;
mod usb;
use crate::{chip, hardware, Device, Hardware};
pub use adc::Sequence;
pub use clock::{Board, ClockImport};
pub use dma::Assignment;
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Serialize, Debug)]
pub struct Note {
    key: String,
    line: usize,
    value: String,
    reason: String,
}
#[derive(Serialize, Debug)]
pub struct Import {
    pub hardware: Hardware,
    pub clock_review: ClockImport,
    pub requested_clocks: BTreeMap<String, String>,
    pub interrupts: BTreeMap<String, String>,
    pub dma: BTreeMap<String, String>,
    pub dma_routes: Vec<Assignment>,
    pub adc_sequences: Vec<Sequence>,
    pub parameters: BTreeMap<String, String>,
    pub unknown: Vec<Note>,
    pub conflicts: Vec<String>,
    pub warnings: Vec<String>,
    pub owner: &'static str,
}
impl Import {
    /// Keys that still need human review. Do not disclose raw values,
    /// comments, source paths or unrelated project properties.
    pub fn device_annotations<'a>(&'a self, name: &str) -> BTreeSet<&'a str> {
        let device = self.hardware.devices.iter().find(|d| d.name == name);
        self.unknown
            .iter()
            .filter_map(|n| n.key.split_once('.'))
            .filter_map(|(owner, key)| {
                (owner == name
                    && key != "IPParameters"
                    && !(crate::routing::timer(name)
                        && (timer::mapped(key)
                            || key == "Prescaler"
                                && (self.parameters.contains_key(&format!("{name}.Period"))
                                    || device
                                        .is_some_and(|d| d.settings.get("encoder") == Some(&1)))
                            || key == "DeadTime"
                                && device
                                    .is_some_and(|d| d.settings.contains_key("deadtime_ticks")))))
                .then_some(key)
            })
            .collect()
    }
    /// Only unresolved IP declarations, after chip-specific aliases and the
    /// system-owned IP filter. Keep unknown properties as separate annotations.
    pub fn unmapped_devices(&self) -> BTreeSet<String> {
        self.unknown.iter()
            .filter(|note| numbered(&note.key, "Mcu.IP"))
            .map(|note| note.value.clone())
            .collect()
    }
}
type Fields = BTreeMap<String, (usize, String)>;

fn fields(raw: &str) -> Result<Fields, String> {
    let mut fields = Fields::new();
    for (i, line) in raw.trim_start_matches('\u{feff}').lines().enumerate() {
        let line = line.trim();
        let n = i + 1;
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let (key, value) = line
            .split_once('=')
            .ok_or_else(|| format!("SS610 line {n}: expected key=value"))?;
        let key = key
            .trim()
            .replace("\\: ", ": ")
            .replace("\\:", ":")
            .replace("\\#", "#")
            .replace("\\ ", " ");
        if key.is_empty() || key.len() > 256 || value.len() > 65536 || fields.len() > 32768 {
            return Err(format!("SS610 invalid or oversized IOC entry at line {n}"));
        }
        if let Some((old, _)) = fields.insert(key.clone(), (n, value.trim().replace("\\:", ":"))) {
            return Err(format!("SS611 duplicate {key} at lines {old} and {n}"));
        }
    }
    Ok(fields)
}

// CubeMX uses lower-case x for an order-code wildcard. A package code X is literal.
fn identity_matches(pattern: &str, part: &str) -> bool {
    let matches = |p: &str| {
        p.len() == part.len()
            && p.bytes().zip(part.bytes()).all(|(a, b)| a == b'x' || a == b)
    };
    if let Some((prefix, rest)) = pattern.split_once('(') {
        let Some((codes, suffix)) = rest.split_once(')') else { return false };
        return codes.split('-').any(|code| {
            code.len() == 1 && matches(&format!("{prefix}{code}{suffix}"))
        });
    }
    matches(pattern)
}

fn part(data: &Fields, selected: Option<&str>) -> Result<&'static chip::Chip<'static>, String> {
    let mut chip = selected
        .map(|name| {
            chip::profile(name).ok_or_else(|| format!("SS612 unsupported selected part {name}"))
        })
        .transpose()?;
    for key in ["Mcu.CPN", "Mcu.UserName", "Mcu.Name"] {
        let Some((_, v)) = data.get(key) else {
            continue;
        };
        if !v.starts_with("STM32") {
            continue;
        }
        let matching = chip::PROFILES.iter().find(|c| {
            c.mcu == v
                || (v.ends_with('x')
                    && c.mcu.len() == v.len()
                    && c.mcu.starts_with(&v[..v.len() - 1]))
        });
        if let Some(known) = matching {
            if chip.is_some_and(|c| c.mcu != known.mcu) {
                return Err(format!("SS613 inconsistent model in {key}"));
            }
            chip = Some(known);
        } else if key == "Mcu.CPN" || !v.contains('(') && !v.contains('x') && !v.contains('X') {
            return Err(format!("SS612 unsupported part {v}"));
        }
    }
    let chip = chip.ok_or("SS612 no supported unambiguous order code, specify --mcu")?;
    for key in ["Mcu.Name", "Mcu.UserName"] {
        if let Some((_, v)) = data.get(key) {
            if v.starts_with("STM32") && !identity_matches(v, chip.mcu) {
                return Err(format!("SS613 {key} disagrees with the selected MCU"));
            }
        }
    }
    if let Some((_, family)) = data.get("Mcu.Family") {
        if chip.mcu.starts_with("STM32") && family != &chip.mcu[..7] {
            return Err(format!("SS613 family {family} does not match {}", chip.mcu));
        }
    }
    if let Some((_, v)) = data.get("Mcu.Package") {
        if v != chip.package {
            return Err(format!("SS613 package {v} does not match {}", chip.mcu));
        }
    }
    Ok(chip)
}

fn peripheral(name: &str) -> Device {
    Device {
        name: name.into(),
        irq: None,
        dma: None,
        pins: vec![],
        settings: BTreeMap::from([("init".into(), 0)]),
    }
}
fn numbered(s: &str, prefix: &str) -> bool {
    s.strip_prefix(prefix)
        .is_some_and(|v| !v.is_empty() && v.bytes().all(|b| b.is_ascii_digit()))
}
fn gpio(chip: &chip::Chip, pad: &str) -> Option<String> {
    let (bank, index) = hardware::pin_id(pad)?;
    chip.allows_pad(bank, index)
        .then(|| format!("GPIO{}", char::from(b'A' + bank)))
}
// Normalize the instance and all of its pin and property labels before
// matching ownership. No aliases may silently replace another property.
fn rename_ip(raw:&mut Fields,long:&str,short:&str)->Result<(),String>{
        for (key, (_, v)) in raw.iter_mut() {
            if numbered(key, "Mcu.IP") && v == long {
                *v = short.to_owned()
            } else if key.ends_with(".Signal") {
                if let Some(suffix)=v.strip_prefix(long).filter(|tail|tail.starts_with('_')){
                    *v=format!("{short}{suffix}");
                }
            }
        }
        let prefix = format!("{long}.");
        for key in raw
            .keys()
            .filter(|k| k.starts_with(&prefix))
            .cloned()
            .collect::<Vec<_>>()
        {
            let val = raw.remove(&key).unwrap();
            let target = format!("{short}.{}", &key[prefix.len()..]);
            if raw.insert(target.clone(), val).is_some() {
                return Err(format!("SS611 duplicate {target} and {key}"));
            }
        }
    Ok(())
}
fn normalized(s: &str) -> &str {
    if let Some(signal) = timer::signal(s) {
        return signal;
    }
    match s {
        "S_TIM2_CH1" | "S_TIM2_CH1_ETR" => "TIM2_CH1",
        "S_TIM1_CH1" | "S_TIM1_CH1_ETR" => "TIM1_CH1",
        "SPI1_NSS" => "SPI1_CS",
        "SPI2_NSS" => "SPI2_CS",
        "SPI3_NSS" => "SPI3_CS",
        "SPI4_NSS" => "SPI4_CS",
        "SPI5_NSS" => "SPI5_CS",
        "SPI6_NSS" => "SPI6_CS",
        _ => s,
    }
}

pub fn parse(raw: &str, selected: Option<&str>, activate: &[&str]) -> Result<Import, String> {
    parse_board(raw, selected, activate, Board::default())
}
pub fn parse_board(
    raw: &str,
    selected: Option<&str>,
    activate: &[&str],
    board: Board,
) -> Result<Import, String> {
    let mut data = fields(raw)?;
    let chip = part(&data, selected)?;
    if chip.driver=="g474" && !chip.excludes("QUADSPI"){
        rename_ip(&mut data,"QUADSPI1","QUADSPI")?;
    }
    supervision::aliases(&mut data, chip)?;
    can::aliases(&mut data, chip)?;
    usb::aliases(&mut data,chip.driver);
    let db = hardware::database(chip.mcu);
    let mut de_signals=BTreeSet::new();
    if matches!(chip.driver,"g474"|"h743"){
        for (key,(_,v)) in &mut data{
            if !key.ends_with(".Signal"){continue;}
            if let Some(id)=v.strip_suffix("_DE").filter(|n|crate::routing::uart(n)){
                de_signals.insert(id.to_string());
                *v=format!("{id}_RTS");
            }
        }
    }
    let mut import = Import {
        hardware:chip.reference("IOC-review"),clock_review:ClockImport{board,..ClockImport::default()},requested_clocks:BTreeMap::new(),interrupts:BTreeMap::new(),
        dma:BTreeMap::new(),dma_routes:vec![],adc_sequences:vec![],parameters:BTreeMap::new(),unknown:vec![],conflicts:vec![],
        warnings:vec!["Review the exact part, PCB, clock plan and debugger before use. No HAL code imported.".into()],
        owner:"Kernel owns SysTick, PendSV, SVC and vectors. SSRTOS initializes only devices with settings.init = 1.",
    };
    let mut devices = BTreeMap::new();
    let mut used_irq = BTreeSet::new();
    let mut pins = BTreeSet::new();
    for (k, (line, v)) in &data {
        let mut unknown = |reason: &str| {
            import.unknown.push(Note {
                key: k.clone(),
                line: *line,
                value: v.clone(),
                reason: reason.into(),
            })
        };
        if numbered(k, "Mcu.IP") {
            if db.contains_key(v) {
                devices.entry(v.clone()).or_insert_with(|| peripheral(v));
            } else if !(v == "BDMA" && chip.driver == "h743") && !matches!(
                v.as_str(),
                "SYS"
                    | "RCC"
                    | "NVIC"
                    | "GPIO"
                    | "DMA"
                    | "DEBUG"
                    | "CORTEX_M0"
                    | "CORTEX_M0PLUS"
                    | "CORTEX_M0+"
                    | "CORTEX_M4"
                    | "CORTEX_M3"
                    | "CORTEX_M7"
            ) {
                unknown("no IP driver for this part");
            }
            continue;
        }
        if matches!(
            k.as_str(),
            "Mcu.CPN"
                | "Mcu.Name"
                | "Mcu.UserName"
                | "Mcu.Package"
                | "Mcu.Family"
                | "Mcu.PinsNb"
                | "Mcu.IPNb"
                | "File.Version"
                | "MxCube.Version"
                | "MxDb.Version"
        ) || numbered(k, "Mcu.Pin")
        {
            continue;
        }
        if k.starts_with("RCC.") || matches!(k.as_str(), "PWR.VoltageScaling" | "FLASH.Latency") {
            import.requested_clocks.insert(k.clone(), v.clone());
            if !clock::known(chip, k) {
                unknown("not applied by the static clock adapter");
            }
            continue;
        }
        if let Some(irq) = k
            .strip_prefix("NVIC.")
            .and_then(|key| key.strip_suffix("_IRQn"))
        {
            import.interrupts.insert(irq.into(), v.clone());
            if v.split(':').next() != Some("true") {
                continue;
            }
            match irq {
                "SysTick" | "PendSV" | "SVCall" | "SVC" => {
                    import.warnings.push(format!("Reserved {irq} conflicts with HAL ownership, ignoring CubeMX handler and priority"));
                }
                "MemoryManagement" | "HardFault" | "UsageFault" | "BusFault" | "NonMaskableInt"
                | "DebugMonitor" => (),
                _ => {
                    let name = match irq {
                        "CAN1_RX0" | "USB_LP_CAN1_RX0" => "CAN1",
                        "CAN2_RX0" => "CAN2",
                        "USB_DRD_FS" if chip.driver=="c071"=>{
                            import.warnings.push("C071 USB uses polling. NVIC settings retained as annotation only".into());
                            continue
                        }
                        "USB_LP" if chip.driver=="g474" => "USB",
                        "OTG_FS"|"USB2_OTG_FS" if matches!(chip.driver,"h743"|"f407")=>{
                            import.warnings.push("USB FS uses polling. CubeMX IRQ retained as annotation only".into());
                            continue
                        }
                        "TIM6_DAC"|"TIM7_DAC"=>{
                            import.warnings.push(format!("Shared {irq} retained as annotation. Synchronous DAC does not take the IRQ"));
                            continue;
                        }
                        "TIM6_DAC_LPTIM1"|"TIM7_LPTIM2" if chip.driver=="g071"=>{
                            import.warnings.push(format!("Shared {irq} retained as annotation. Synchronous DAC does not take the IRQ and LPTIM binds its wake vector explicitly"));
                            continue;
                        }
                        "ADC" | "ADC1_2" => "ADC1",
                        "TIM1_UP_TIM16" | "TIM1_UP" => "TIM1",
                        "FDCAN1_IT0" => "FDCAN1",
                        "FDCAN2_IT0" => "FDCAN2",
                        "FDCAN3_IT0" => "FDCAN3",
                        other => other,
                    };
                    if let Some(profile) = db.get(name) {
                        if !used_irq.insert(profile.irq) {
                            import
                                .conflicts
                                .push(format!("IRQ {} has multiple owners", profile.irq));
                        }
                        devices
                            .entry(name.to_owned())
                            .or_insert_with(|| peripheral(name))
                            .irq = Some(profile.irq);
                        import.warnings.push(format!(
                            "IRQ {} mapped for {name}, no CubeMX ISR or NVIC priority installed",
                            profile.irq
                        ));
                    } else if dma::slot(chip.driver, irq).is_none() {
                        unknown("IRQ not in driver database");
                    }
                }
            }
            continue;
        }
        if dma::suffix(k).is_some() {
            import.dma.insert(k.clone(), v.clone());
            continue;
        }
        if gpio::property(k) {
            if let Some((pin, _)) = k.split_once('.') {
                if data.get(&format!("{pin}.Signal")).is_some_and(|(_, v)| {
                    matches!(v.as_str(), "GPIO_Input" | "GPIO_Output") || gpio::is_exti(v)
                }) {
                    continue;
                }
            }
        }
        if let Some(label) = k.strip_suffix(".GPIO_Label") {
            import
                .hardware
                .external
                .insert(format!("label.{label}"), v.clone());
            continue;
        }
        if serial::wire_mode(v) && k.strip_suffix(".Mode").and_then(|name|data.get(&format!("{name}.Signal")))
            .is_some_and(|(_,signal)|signal.strip_suffix("_TX").is_some_and(crate::routing::uart)){
            continue;
        }
        if let Some(name) = k.strip_suffix(".Signal") {
            if name.starts_with("VP_SYS") && v.to_ascii_lowercase().contains("systick") {
                import.warnings.push("CubeMX SYS timebase conflicts with the kernel SysTick. Exclude the vendor timebase when using the SSRTOS HAL bridge.".into());
                continue;
            }
            if chip.compact_stm32() {
                if matches!((name,v.as_str()),("VP_SYS_VS_PINREMAP","SYS_VS_PINREMAP")|("VP_SYS_VS_PINREMAP_10_12","SYS_VS_PINREMAP_10_12")){continue;}
                match name {
                    "PA9 [PA11]"=>import.hardware.remap.push("PA9".into()),
                    "PA10 [PA12]"=>import.hardware.remap.push("PA10".into()),
                    "PA11 [PA9]"|"PA12 [PA10]"=>(),
                    _ if name.contains(" [PA")=>{import.conflicts.push(format!("unrecognized package remap {name}"));continue;}
                    _=>(),
                }
            }
            let pad = name.split(['-', ' ', '(']).next().unwrap_or("");
            if !pins.insert(pad.to_owned()) {
                import.conflicts.push(format!("duplicate pin {pad}"));
                continue;
            }
            if matches!(pad, "PA13" | "PA14") {
                if !matches!(
                    (pad, v.as_str()),
                    (
                        "PA13",
                        "SYS_JTMS-SWDIO" | "SYS_SWDIO" | "DEBUG_JTMS-SWDIO" | "DEBUG_SWDIO"
                    ) | (
                        "PA14",
                        "SYS_JTCK-SWCLK" | "SYS_SWCLK" | "DEBUG_JTCK-SWCLK" | "DEBUG_SWCLK"
                    )
                ) {
                    import.conflicts.push(format!("reserved SWD pad {pad}"));
                }
                continue;
            }
            let signal = if gpio::is_exti(v) {
                "GPIO_Input"
            } else {
                match adc::resolve(&db, &data, pad, v) {
                    Ok(Some(sig)) => sig,
                    Ok(None) => normalized(v),
                    Err(s) => {
                        import.conflicts.push(s);
                        v.as_str()
                    }
                }
            };
            let owner = if matches!(signal, "GPIO_Input" | "GPIO_Output") {
                gpio(chip, pad)
            } else {
                db.iter()
                    .find(|(_, d)| d.alternate_function(pad, signal).is_some())
                    .map(|(name, _)| name.clone())
            };
            if let Some(owner) = owner {
                import.hardware.pins.insert(pad.into(), signal.into());
                devices
                    .entry(owner.clone())
                    .or_insert_with(|| peripheral(&owner))
                    .pins
                    .push(pad.into());
                if crate::routing::uart(&owner) && data.get(&format!("{name}.Mode")).is_some_and(|(_,s)|serial::wire_mode(s)) {
                    devices.get_mut(&owner).unwrap().settings.insert("single_wire".into(),1);
                }
                if owner.starts_with("GPIO") {
                    gpio::apply(
                        &data,
                        name,
                        pad,
                        v,
                        devices.get_mut(&owner).unwrap(),
                        &mut import,
                        activate.contains(&owner.as_str()),
                    );
                }
                if v.ends_with("_NSS") && crate::routing::spi(&owner) {
                    import.warnings.push(format!(
                        "{v} mapped to {owner}_CS. Review hw_cs before enabling."
                    ));
                }
            } else {
                unknown("unavailable pin/alternate function, retained as annotation only");
                import
                    .hardware
                    .external
                    .insert(format!("ioc.{pad}"), signal.into());
            }
            continue;
        }
        let instance = k.split('.').next().unwrap_or_default();
        if db.contains_key(instance) {
            let dev = devices
                .entry(instance.into())
                .or_insert_with(|| peripheral(instance));
            import.parameters.insert(k.clone(), v.clone());
            match k.as_str() {
                _ if crate::routing::uart(instance) => {
                    let Some((_, key)) = k.split_once('.') else {
                        continue;
                    };
                    let name = match key {
                        "BaudRate" | "BaudRate_Value" => "baud",
                        "Mode" => "direction",
                        "HwFlowCtl"|"HwFlowControl"|"HardwareFlowControl" => "hw_flow",
                        "DEPolarity" | "DriverEnablePolarity" => "rs485",
                        "DEAssertionTime" | "DriverEnableAssertionTime" => "de_assert",
                        "DEDeassertionTime" | "DriverEnableDeassertionTime" => "de_release",
                        "BreakDetectLength" | "LINBreakDetectLength"=>"lin",
                        "VirtualMode" if serial::wire_mode(v)=>{
                            dev.settings.insert("single_wire".into(),1);
                            continue;
                        }
                        "VirtualMode" if matches!(v.as_str(),"VM_ASYNC"|"VM_LIN"|"VM_RS485")=>continue,
                        "StopBits" => "stop_bits",
                        "ClockPrescaler" if matches!(chip.driver, "g474"|"h743") => "prescaler",
                        "OverSampling" => "oversampling",
                        "Parity" => "parity",
                        "WordLength" => "word_length",
                        _ => match serial::setting(key) {
                            Some(field) => field,
                            None => {
                                unknown("peripheral property requires explicit driver review");
                                continue;
                            }
                        }
                    };
                    let normalized=if instance=="LPUART1" && v.starts_with("LPUART_") {&v[2..]}else{v.as_str()};
                    let value = match (name, normalized) {
                        ("prescaler",s)=>s.strip_prefix("UART_PRESCALER_DIV").or_else(||s.strip_prefix("USART_PRESCALER_DIV")).unwrap_or(s).parse().ok().filter(|n|matches!(n,1|2|4|6|8|10|12|16|32|64|128|256)),
                        ("baud", s) => s.parse::<u32>().ok().filter(|n| *n != 0),
                        ("hw_flow","UART_HWCONTROL_NONE")=>Some(0),
                        ("hw_flow","UART_HWCONTROL_RTS")=>Some(1),
                        ("hw_flow","UART_HWCONTROL_CTS")=>Some(2),
                        ("hw_flow","UART_HWCONTROL_RTS_CTS")=>Some(3),
                        ("rs485","UART_DE_POLARITY_HIGH")=>Some(1),
                        ("rs485","UART_DE_POLARITY_LOW")=>Some(2),
                        ("de_assert"|"de_release",s)=>s.parse::<u32>().ok().filter(|n|*n<=31),
                        ("lin","UART_LINBREAKDETECTLENGTH_10B"|"10")=>Some(10),
                        ("lin","UART_LINBREAKDETECTLENGTH_11B"|"11")=>Some(11),
                        ("direction", "UART_MODE_TX_RX" | "USART_MODE_TX_RX") => Some(3),
                        ("direction", "UART_MODE_TX" | "USART_MODE_TX") => Some(1),
                        ("direction", "UART_MODE_RX" | "USART_MODE_RX") => Some(2),
                        ("stop_bits", "UART_STOPBITS_1" | "USART_STOPBITS_1") => Some(1),
                        ("stop_bits", "UART_STOPBITS_2" | "USART_STOPBITS_2") => Some(2),
                        ("oversampling", "UART_OVERSAMPLING_8") => Some(8),
                        ("oversampling", "UART_OVERSAMPLING_16") => Some(16),
                        ("parity", "UART_PARITY_NONE" | "USART_PARITY_NONE") => Some(0),
                        ("parity", "UART_PARITY_EVEN" | "USART_PARITY_EVEN") => Some(1),
                        ("parity", "UART_PARITY_ODD" | "USART_PARITY_ODD") => Some(2),
                        ("word_length", "UART_WORDLENGTH_7B" | "USART_WORDLENGTH_7B") => Some(7),
                        ("word_length", "UART_WORDLENGTH_8B" | "USART_WORDLENGTH_8B") => Some(8),
                        ("word_length", "UART_WORDLENGTH_9B" | "USART_WORDLENGTH_9B") => Some(9),
                        (k,s) => serial::value(k,s),
                    };
                    if let Some(value) = value {
                        if dev
                            .settings
                            .insert(name.into(), value)
                            .is_some_and(|n| n != value)
                        {
                            import
                                .conflicts
                                .push(format!("conflicting {instance} {name} at line {line}"));
                        }
                    } else {
                        import
                            .conflicts
                            .push(format!("invalid {instance} {name} at line {line}"));
                    }
                }
                _ if crate::routing::spi(instance)
                    && k.split_once('.')
                        .is_some_and(|(_, key)| matches!(key, "CLKPolarity" | "CLKPhase")) =>
                {
                    let mode = dev.settings.entry("mode".into()).or_default();
                    match v.as_str() {
                        "SPI_POLARITY_HIGH" => *mode |= 2,
                        "SPI_PHASE_2EDGE" => *mode |= 1,
                        "SPI_POLARITY_LOW" | "SPI_PHASE_1EDGE" => (),
                        _ if activate.contains(&instance)=>import.conflicts.push(format!("{instance}: invalid SPI clock mode at line {line}")),
                        _ => unknown("not a supported SPI mode"),
                    }
                }
                _ if crate::routing::bus(instance) => {
                    let active = activate.contains(&instance);
                    let Some((_, key)) = k.split_once('.') else {
                        continue;
                    };
                    let parameter = match (crate::routing::spi(instance), key, v.as_str()) {
                        (true,"CRCCalculation","SPI_CRCCALCULATION_DISABLE")=>continue,
                        (true,"CRCCalculation",_) if active=>{
                            import.conflicts.push(format!("{instance}: native SPI CRC insertion/checking is unavailable at line {line}"));
                            continue;
                        }
                        (true, "BaudRatePrescaler", _) if data.get(&format!("{instance}.Mode")).is_some_and(|(_,v)|v=="SPI_MODE_SLAVE") => {
                            import.warnings.push(format!("{instance}: external SCK, ignored slave baud prescaler"));
                            continue
                        }
                        (true, "BaudRatePrescaler", s) => Some((
                            "divider",
                            s.trim_start_matches("SPI_BAUDRATEPRESCALER_").parse().ok(),
                        )),
                        (true, "DataSize", s) => Some((
                            "data_bits",
                            s.trim_start_matches("SPI_DATASIZE_")
                                .trim_end_matches("BIT")
                                .parse()
                                .ok(),
                        )),
                        (true, "FirstBit", "SPI_FIRSTBIT_LSB" | "SPI_FIRSTBIT_MSB") => {
                            Some(("lsb_first", Some(u32::from(v.ends_with("_LSB")))))
                        }
                        (true, "Direction", "SPI_DIRECTION_1LINE" | "SPI_DIRECTION_2LINES") => {
                            Some(("half_duplex", Some(u32::from(v.ends_with("_1LINE")))))
                        }
                        (true, "NSS", "SPI_NSS_HARD_OUTPUT" | "SPI_NSS_SOFT") => {
                            Some(("hw_cs", Some(u32::from(v.ends_with("_HARD_OUTPUT")))))
                        }
                        (true, "NSS", "SPI_NSS_HARD_INPUT") => Some(("hw_cs",Some(1))),
                        (true, "Mode", "SPI_MODE_SLAVE") => Some(("slave",Some(1))),
                        (true, "Mode", "SPI_MODE_MASTER") => continue,
                        (false, "AddressingMode", "I2C_ADDRESSINGMODE_10BIT") => Some(("address_bits",Some(10))),
                        (false, "AddressingMode", "I2C_ADDRESSINGMODE_7BIT") => Some(("address_bits",Some(7))),
                        (false, k, _) if i2c::address_field(k) => continue,
                        (false, "Timing", _) => {
                            unknown("TIMINGR is clock-specific and is recomputed from speed_hz, rise_ns and fall_ns");
                            continue;
                        }
                        (true, "Mode" | "Direction" | "NSS" | "FirstBit", _)
                        | (false, "AddressingMode", _)
                            if active =>
                        {
                            import
                                .conflicts
                                .push(format!("unsupported {k} at line {line}"));
                            continue;
                        }
                        (false, k, value) => i2c::convert(&data, instance, k, value),
                        (true, k, value) => spi::framing(k,value),
                    };
                    match parameter {
                        Some((name, Some(n))) => {
                            if dev
                                .settings
                                .insert(name.into(), n)
                                .is_some_and(|old| old != n)
                            {
                                import
                                    .conflicts
                                    .push(format!("conflicting {instance} {name} at line {line}"));
                            }
                        }
                        Some((name, None)) => import
                            .conflicts
                            .push(format!("invalid {instance} {name} at line {line}")),
                        None => unknown("bus property requires explicit driver review"),
                    }
                }
                _ if crate::scan::adc(instance) && adc::known(k) => (),
                _ if crate::lptim::instance(instance) => (),
                _ if supervision::known(k) => (),
                _ if crate::dac::instance(instance) => (),
                _ if can::convert(dev, k, v, &mut import.conflicts) => (),
                _ => unknown("peripheral property requires explicit driver review"),
            }
        } else {
            unknown("unmapped CubeMX property");
        }
    }
    for &name in activate {
        let name=if chip.driver=="g474" && name=="QUADSPI1" {"QUADSPI"} else {name};
        if name=="QUADSPI" {
            import.warnings.push("QUADSPI uses Bank 1, indirect 1-1-1 SDR. Review chip select, pin routing, clock and media type separately. No automatic NOR writes.".into());
        }
        if let Some(dev) = devices.get_mut(name) {
            dev.settings.insert("init".into(), 1);
        } else {
            import
                .conflicts
                .push(format!("cannot enable unrecognized or absent {name}"));
        }
    }
    for d in devices
        .values_mut()
        .filter(|d| crate::routing::uart(&d.name))
    {
        let mode=data.get(&format!("{}.VirtualMode",d.name)).map(|(_,v)|v.as_str());
        if d.single_wire() {
            let bad=d.pins.len()!=1||!d.uart_pins(&import.hardware)
                ||mode.is_some_and(|v|!serial::wire_mode(v)&&v!="VM_ASYNC");
            if bad{
                let note=format!("{}: single_wire requires only the TX pin and no other UART protocol",d.name);
                if activate.contains(&d.name.as_str()){import.conflicts.push(note)}else{import.warnings.push(note)}
            }
            import.warnings.push(format!("{}: single-wire half-duplex uses open-drain TX. Verify an external pull-up and peer turnaround.",d.name));
        }
        if mode==Some("VM_LIN") && !d.settings.contains_key("lin") {
            d.settings.insert("lin".into(),10);
            import.warnings.push(format!("{}: confirm LIN 10-bit break detection and baud",d.name));
        }
        if (de_signals.contains(&d.name)||mode==Some("VM_RS485"))&&!d.settings.contains_key("rs485"){
            d.settings.insert("rs485".into(),1);
            import.warnings.push(format!("{}: DE uses the RTS pad, confirm active-high polarity and sample delays",d.name));
        }
        if !d.settings.contains_key("hw_flow") && !d.settings.contains_key("rs485") {
            let mut flow=0;
            for pad in &d.pins {
                let role=&import.hardware.pins[pad];
                if role.ends_with("_RTS"){flow|=1;}
                if role.ends_with("_CTS"){flow|=2;}
            }
            if flow!=0{d.settings.insert("hw_flow".into(),flow);}
        }
        let parity = u32::from(d.settings.get("parity").copied().unwrap_or(0) != 0);
        let length = d.settings.remove("word_length");
        if length.is_some() || parity != 0 {
            let bits = length.unwrap_or(8) - parity;
            if !(7..=9).contains(&bits) {
                import
                    .conflicts
                    .push(format!("{}: unsupported payload width", d.name));
            }
            d.settings.insert("data_bits".into(), bits);
        }
    }
    for d in devices.values_mut().filter(|d|crate::routing::i2c(&d.name)) {
        match i2c::address(&data,d) {
            Ok(Some(addr)) => {
                d.settings.insert("slave_address".into(),addr);
                import.warnings.push(format!("{}: nonzero OwnAddress maps to an experimental I2C slave at {addr:#04x}. Review the role before arming. Clear slave_address to use master transfers.",d.name));
            }
            Ok(None)=>(),
            Err(reason)=>{
                let note=format!("{}: {reason}",d.name);
                if activate.contains(&d.name.as_str()){import.conflicts.push(note)}else{import.warnings.push(note)}
            }
        }
    }
    // Cube software NSS alone does not identify a CS GPIO. Leave external
    // selects untouched. Enabling requires explicit --enable and review.
    for d in devices.values_mut().filter(|d|crate::routing::spi(&d.name)) {
        spi::normalize(d,chip.driver,&mut import.warnings);
        let prop=|s:&str|data.get(&format!("{}.{s}",d.name)).map(|(_,v)|v.as_str());
        if d.spi_target() || prop("NSS")==Some("SPI_NSS_HARD_INPUT"){
            if d.spi_target() && prop("NSS")==Some("SPI_NSS_HARD_INPUT") && d.select_count(&import.hardware)==1{
                import.warnings.push(format!("{}: experimental full-duplex SPI slave. Pre-arm before the external master asserts NSS. One fixed-length request per selection.",d.name));
            }else{
                let reason=format!("{}: SPI slave needs SPI_MODE_SLAVE, SPI_NSS_HARD_INPUT and one mapped NSS input",d.name);
                if activate.contains(&d.name.as_str()){import.conflicts.push(reason)}else{import.warnings.push(reason)}
            }
        }
        if prop("Mode")==Some("SPI_MODE_MASTER") && matches!(prop("NSS"),Some("SPI_NSS_SOFT")|None)
            && !d.pins.is_empty() && d.select_count(&import.hardware)==0{
            import.warnings.push(format!("{}: no NSS pin. Standard uses no_cs=1 and never drives a select. Assign a managed CS for automatic release or Protected.",d.name));
            d.settings.insert("no_cs".into(),1);
        }
    }
    // DAC channel routing depends on pads sorted after DAC*. in the IOC map.
    for (k,(line,v)) in &data {
        if let Some((name,_))=k.split_once('.') {
            if let Some(d)=devices.get_mut(name).filter(|_|crate::dac::instance(name)){
                if !crate::dac::convert(d,k,v,activate.contains(&name),&mut import.conflicts){
                    import.unknown.push(Note{key:k.clone(),line:*line,value:v.clone(),reason:"DAC property needs explicit driver review".into()})
                }
            }
        }
    }
    usb::apply(&data,&mut import,&mut devices,chip.driver);
    lptim::apply(&data,&mut import,&mut devices,&db);
    dma::apply(&data, &mut import, &mut devices, chip);
    adc::apply(&data, &mut import, &mut devices, chip);
    if chip.driver == "f103" || devices.values().any(|d| crate::can::additional(&d.name) && d.ticketed_can()) {
        for d in devices.values_mut().filter(|d| crate::can::instance(&d.name) && d.settings.get("init") == Some(&1)) {
            d.settings.entry("tx_mode".into()).or_insert(0);
        }
    }
    for d in devices.values_mut().filter(|d| crate::can::fd(&d.name)) {
        if d.settings.get("brs") != Some(&1) && d.settings.keys().any(|s| s.starts_with("data_")) {
            d.settings.retain(|key, _| !key.starts_with("data_"));
            import
                .warnings
                .push("FDCAN data timing kept as annotations until BRS is selected".into());
        }
    }
    import.hardware.devices = devices.into_values().collect();
    if import
        .hardware
        .devices
        .iter()
        .any(|d| d.settings["init"] != 1)
    {
        import.warnings.push("Inactive devices retain pins but do not initialize hardware. Review settings before enabling.".into());
    }
    if let Err(e)=import.hardware.pin_routing(chip){import.conflicts.push(e.to_string());}
    clock::classify(&mut import, chip, &data);
    timer::apply(&data, &mut import, chip);
    adc::crosscheck(&data, &mut import, chip);
    usb::crosscheck(&data,&mut import,chip);
    supervision::apply(&data, &mut import, chip);
    Ok(import)
}

#[cfg(test)]
mod tests {
    use super::*;
    const INPUT:&str="Mcu.CPN=STM32F407VGT6\nMcu.UserName=STM32F407VGTx\nMcu.Name=STM32F407V(E-G)Tx\nMcu.Package=LQFP100\nMcu.IP0=USART2\nPA2.Signal=USART2_TX\nPA3.Signal=USART2_RX\nUSART2.BaudRate=57600\nNVIC.USART2_IRQn=true\\:3\\:0\nDma.USART2_TX.0.Instance=DMA1_Stream6\nNVIC.SysTick_IRQn=true\\:0\\:0\n";
    #[test]
    fn bus_parameters_are_instance_specific_and_no_blind_timing_replay() {
        let input="Mcu.CPN=STM32H743ZIT6\nPB12.Signal=SPI2_NSS\nSPI2.NSS=SPI_NSS_HARD_OUTPUT\nSPI2.CLKPolarity=SPI_POLARITY_HIGH\nSPI2.CLKPhase=SPI_PHASE_2EDGE\nSPI2.DataSize=SPI_DATASIZE_16BIT\nSPI2.BaudRatePrescaler=SPI_BAUDRATEPRESCALER_8\nI2C4.Timing=0xDEADBEEF\nI2C4.I2C_Speed_Mode=I2C_Fast";
        let p = parse(input, None, &[]).unwrap();
        assert!(p.conflicts.is_empty());
        assert_eq!(p.hardware.pins["PB12"], "SPI2_CS");
        let get = |name| {
            &p.hardware
                .devices
                .iter()
                .find(|d| d.name == name)
                .unwrap()
                .settings
        };
        for (k, v) in [("data_bits", 16), ("divider", 8), ("hw_cs", 1), ("mode", 3)] {
            assert_eq!(get("SPI2")[k], v)
        }
        assert_eq!(get("I2C4")["speed_hz"], 400000);
        assert!(!get("I2C4").contains_key("timing"));
        let plus = parse(&input.replace("I2C_Fast","I2C_Fast_Plus"),None,&[]).unwrap();
        let bus = plus.hardware.devices.iter().find(|d|d.name=="I2C4").unwrap();
        assert_eq!(bus.settings["speed_hz"],1_000_000);
        let p = parse(
            &(input.to_owned() + "\nSPI2.Mode=SPI_MODE_SLAVE"),
            None,
            &["SPI2"],
        )
        .unwrap();
        assert!(!p.conflicts.is_empty());
    }
    #[test]
    fn slave_spi_requires_an_external_hardware_selection(){
        let body="Mcu.CPN=STM32G474RET6\nPA4.Signal=SPI1_NSS\nPA5.Signal=SPI1_SCK\nPA6.Signal=SPI1_MISO\nPA7.Signal=SPI1_MOSI\nSPI1.NSS=SPI_NSS_HARD_INPUT\nSPI1.Mode=SPI_MODE_SLAVE\nSPI1.BaudRatePrescaler=SPI_BAUDRATEPRESCALER_32\n";
        let p=parse(body,None,&["SPI1"]).unwrap();
        assert!(p.conflicts.is_empty());
        let d=&p.hardware.devices[0];
        assert_eq!(d.settings["slave"],1);
        assert_eq!(d.settings["hw_cs"],1);
        assert!(!d.settings.contains_key("divider"));
        for bad in [body.replace("HARD_INPUT","HARD_OUTPUT"),body.replace("HARD_INPUT","SOFT"),body.replace("SPI_MODE_SLAVE","SPI_MODE_MASTER"),body.replace("PA4.Signal=SPI1_NSS\n","")]{
            assert!(!parse(&bad,None,&["SPI1"]).unwrap().conflicts.is_empty());
        }
    }
    #[test]
    fn quadspi_alias_keeps_one_controller_without_activating_media_writes() {
        let ioc="Mcu.CPN=STM32G474RET6\nMcu.IP0=QUADSPI1\nPB10.Signal=QUADSPI1_CLK\nPB11.Signal=QUADSPI1_BK1_NCS\nPB1.Signal=QUADSPI1_BK1_IO0\nPB0.Signal=QUADSPI1_BK1_IO1\nPA7.Signal=QUADSPI1_BK1_IO2\nPA6.Signal=QUADSPI1_BK1_IO3\n";
        for enabled in ["QUADSPI","QUADSPI1"] {
            let p=parse(ioc,None,&[enabled]).unwrap();
            assert!(p.unknown.is_empty() && p.conflicts.is_empty());
            assert_eq!(p.hardware.devices.len(),1);
            let d=&p.hardware.devices[0];
            assert_eq!(d.name,"QUADSPI");
            assert_eq!(d.settings.len(),1);
            assert_eq!(d.settings["init"],1);
            assert!(d.has_signals(&p.hardware,&["CLK","BK1_NCS","BK1_IO0","BK1_IO1","BK1_IO2","BK1_IO3"]));
        }
        assert!(parse(&(ioc.to_string()+"QUADSPI1.ClockPrescaler=8\nQUADSPI.ClockPrescaler=2"),None,&[]).is_err());
        for part in ["G431KBT6","G491KCU6","G4A1KEU6"] {
            let p=parse(&ioc.replace("G474RET6",part),None,&["QUADSPI"]).unwrap();
            assert!(!p.conflicts.is_empty());
            assert!(p.hardware.devices.iter().all(|d| d.name!="QUADSPI"));
        }
    }
    #[test]
    fn shared_de_and_rts_aliases_do_not_force_flow_control() {
        let input="Mcu.CPN=STM32G474RET6\nPA1.Signal=USART2_DE\nPA2.Signal=USART2_TX\nPA3.Signal=USART2_RX\nUSART2.DEPolarity=UART_DE_POLARITY_LOW\nUSART2.DEAssertionTime=4\nUSART2.DEDeassertionTime=5\n";
        let d=parse(input,None,&["USART2"]).unwrap();
        assert!(d.conflicts.is_empty());
        assert_eq!(d.hardware.pins["PA1"],"USART2_RTS");
        let dev=&d.hardware.devices[0];
        assert_eq!(dev.settings["rs485"],2);
        assert!(!dev.settings.contains_key("hw_flow"));
        assert!(dev.uart_pins(&d.hardware));
        let d=parse("Mcu.CPN=STM32F103C8T6\nPA0.Signal=USART2_CTS\nPA1.Signal=USART2_RTS\nPA2.Signal=USART2_TX\nPA3.Signal=USART2_RX\n",None,&["USART2"]).unwrap();
        assert_eq!(d.hardware.devices[0].settings["hw_flow"],3);
        let d=parse("Mcu.CPN=STM32H743ZIT6\nUART4.VirtualMode=VM_LIN\nUART4.BreakDetectLength=UART_LINBREAKDETECTLENGTH_11B\n",None,&[]).unwrap();
        assert_eq!(d.hardware.devices[0].settings["lin"],11);
    }
    #[test]
    fn multiple_uarts_keep_parity_out_of_payload_width() {
        let p=parse("Mcu.CPN=STM32G474RET6\nUSART3.BaudRate=57600\nUSART3.WordLength=UART_WORDLENGTH_9B\nUSART3.Parity=UART_PARITY_ODD\nPB10.Signal=USART3_TX\nPB11.Signal=USART3_RX\nNVIC.USART3_IRQn=true:2:0\nUART4.Mode=UART_MODE_RX\nPC11.Signal=UART4_RX",None,&[]).unwrap();
        assert!(p.conflicts.is_empty());
        let u = p
            .hardware
            .devices
            .iter()
            .find(|d| d.name == "USART3")
            .unwrap();
        assert_eq!(u.settings["data_bits"], 8);
        assert_eq!(u.settings["parity"], 2);
        assert_eq!(u.irq, Some(39));
        assert_eq!(u.pins.len(), 2);
        assert_eq!(p.hardware.devices.len(), 2);
    }
    #[test]
    fn no_automatic_init_or_dma() {
        let p = parse(INPUT, None, &[]).unwrap();
        assert_eq!(p.hardware.devices[0].settings["init"], 0);
        assert_eq!(p.hardware.devices[0].dma, None);
        assert_eq!(p.hardware.devices[0].irq, Some(38));
        assert_eq!(p.hardware.devices[0].settings["baud"], 57600);
        assert!(p.warnings.iter().any(|s| s.contains("SysTick")));
        let p = parse(INPUT, None, &["USART2"]).unwrap();
        assert_eq!(
            p.hardware.devices[0].dma.as_deref(),
            Some("DMA1_Stream6_Channel4")
        );
    }
    #[test]
    fn swd_aliases_require_matching_pads() {
        let raw="Mcu.CPN=STM32H743ZGT6\nMcu.IP0=DEBUG\nPA13\\ (JTMS/SWDIO).Signal=DEBUG_JTMS-SWDIO\nPA14\\ (JTCK/SWCLK).Signal=DEBUG_JTCK-SWCLK\nRCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI\nRCC.APB3Freq_Value=64000000";
        let parse_part = |raw: &str| {
            parse_board(
                raw,
                None,
                &[],
                Board {
                    confirm_ldo: true,
                    ..Board::default()
                },
            )
            .unwrap()
        };
        let imported = parse_part(raw);
        assert!(imported.conflicts.is_empty());
        assert_eq!(imported.clock_review.status, "derived");
        assert_eq!(
            parse_part(&raw.replace("64000000", "32000000"))
                .clock_review
                .status,
            "unsupported"
        );
        assert_eq!(
            parse(raw, None, &[]).unwrap().clock_review.status,
            "unsupported"
        );
        for wrong in ["SYS_SWCLK", "DEBUG_JTCK-SWCLK", "GPIO_Input"] {
            assert_eq!(
                parse_part(&raw.replace("DEBUG_JTMS-SWDIO", wrong))
                    .conflicts
                    .len(),
                1
            );
        }
        assert_eq!(
            parse_part(&raw.replace("DEBUG_JTCK-SWCLK", "SYS_SWDIO"))
                .conflicts
                .len(),
            1
        );
    }
    #[test]
    fn native_identity_checks_family_and_group_even_with_cpn() {
        assert!(parse(&format!("{INPUT}Mcu.Family=STM32F4\n"), None, &[]).is_ok());
        for text in [
            format!("{INPUT}Mcu.Family=STM32F1\n"),
            INPUT.replace("(E-G)Tx", "(C-E)Tx"),
            INPUT.replace("(E-G)Tx", "(E-G)Ux"),
        ] {
            assert!(parse(&text, None, &[]).unwrap_err().starts_with("SS613"));
        }
        assert!(identity_matches("STM32H747XIHx", "STM32H747XIH6"));
        assert!(!identity_matches("STM32H747XIHx", "STM32H747VIH6"));
    }

    #[test]
    fn catches_ambiguity_and_resource_conflicts() {
        assert!(parse("Mcu.Name=STM32F407V(E-G)Tx", None, &[]).is_err());
        assert!(parse(&(INPUT.to_owned() + "PA2.Signal=GPIO_Output\n"), None, &[]).is_err());
        let p = parse(
            &(INPUT.to_owned()
                + "PA13.Signal=GPIO_Output\nDma.SPI1_TX.0.Instance=DMA1_Stream6\nTool.X=Y"),
            None,
            &[],
        )
        .unwrap();
        assert_eq!(p.conflicts.len(), 2);
        assert!(p.unknown.iter().any(|n| n.key == "Tool.X"));
    }
    #[test]
    fn device_annotations_skip_mapped_timer_and_ip_parameters_only() {
        let raw = r#"Mcu.CPN=STM32F407VET6
RCC.SYSCLKSource=RCC_SYSCLKSOURCE_HSI
PA2.Signal=USART2_TX
PA3.Signal=USART2_RX
USART2.IPParameters=BaudRate,FIFOMode
USART2.BaudRate=115200
USART2.FIFOMode=UART_FIFOMODE_DISABLE
PA6.Signal=S_TIM3_CH1
PB1.Signal=S_TIM3_CH4
SH.S_TIM3_CH1.0=TIM3_CH1,Input_Capture1_from_TI1
SH.S_TIM3_CH4.0=TIM3_CH4,PWM Generation4 CH4
TIM3.IPParameters=Prescaler,Period,AutoReloadPreload
TIM3.Prescaler=15
TIM3.Period=999
TIM3.AutoReloadPreload=TIM_AUTORELOAD_PRELOAD_ENABLE
TIM3.Pulse=500
TIM3.DeadTime=10
TIM3.Channel-Input_Capture1_from_TI1=TIM_CHANNEL_1
TIM3.ICFilter-Input_Capture1_from_TI1=2
TIM3.OCMode_PWM-PWM\ Generation4\ CH4=TIM_OCMODE_PWM2
"#;
        let imported = parse(raw, None, &[]).unwrap();
        assert_eq!(
            imported.device_annotations("USART2"),
            BTreeSet::from(["FIFOMode"])
        );
        assert_eq!(
            imported.device_annotations("TIM3"),
            BTreeSet::from(["AutoReloadPreload", "DeadTime", "Pulse"])
        );
        let encoder = "Mcu.CPN=STM32G474RET6\nPA6.Signal=S_TIM3_CH1\nPA7.Signal=S_TIM3_CH2\nTIM3.EncoderMode=TIM_ENCODERMODE_TI12\nTIM3.Prescaler=0\nTIM3.CustomFlag=1";
        let enc_imported = parse(encoder, None, &[]).unwrap();
        assert_eq!(
            enc_imported.device_annotations("TIM3"),
            BTreeSet::from(["CustomFlag"])
        );
    }
}
