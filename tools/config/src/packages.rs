//! Importable application drivers. The system file holds the resolved recipe.
//! A build never executes a package script or follows a manifest reference.
use super::{chip, hardware::ResolvedDevice, validate::error, *};
use std::collections::BTreeSet;

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct DriverPackage {
    pub format: u8,
    pub name: String,
    pub version: String,
    pub license: String,
    pub sources: Vec<String>,
    pub targets: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub init: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tick_hz: Option<u32>,
    #[serde(default)]
    pub dependencies: BTreeMap<String, String>,
    pub conditions: Vec<String>,
    pub requires: Vec<DriverUse>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct DriverUse {
    pub device: String,
    pub interface: DriverInterface,
    pub first: u32,
    pub last: u32,
    #[serde(default)]
    pub exclusive: bool,
    /// Key/value settings that must appear explicitly on the hardware instance.
    #[serde(default)]
    pub settings: BTreeMap<String, u32>,
}

/// Names match C API suffixes after ss_driver_. Both SDKs use the same SVC.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum DriverInterface {
    GpioRead,
    GpioEdgeTry,
    GpioWrite,
    UartSendTry,
    UartReceiveTry,
    UartReadTry,
    UartTransmitAsync,
    UartDmaStart,
    UartCompletionTry,
    SpiStart,
    I2cStart,
    I2cRecoverStart,
    SpiTransfer,
    SpiTransferWord,
    I2cRead,
    I2cWrite,
    CanSend,
    CanReceiveTry,
    FdcanSendTry,
    FdcanReceiveTry,
    PwmWrite,
    TimerRead,
    TimerCaptureTry,
    TimerConfigure,
    TimerRun,
    TimerReset,
    TimerQuery,
    AdcRead,
    AdcScanStart,
    DacWrite,
    FlashRead,
    FlashLayout,
    FlashDataRead,
    FlashEraseStart,
    FlashProgramStart,
    FlashCompleteTry,
    QspiIdentify,
    SdramWindow,
    SdramReadWord,
    SdramWriteWord,
    LptimStart,
    LptimSample,
    LptimTake,
    LptimCancel,
    UsbControl,
    UsbWriteTry,
    UsbReadTry,
    RtcReadTry,
    RtcSetStart,
    RtcSetStatus,
    WatchdogStatus,
    WatchdogRefreshTry,
    SdioCommand,
    SdReadTry,
}

impl DriverUse {
    pub fn permission(&self) -> Permission {
        use DriverInterface::*;
        use Right::*;
        let rights = match self.interface {
            GpioRead | GpioEdgeTry | UartReceiveTry | UartReadTry | I2cRead | CanReceiveTry
            | FdcanReceiveTry | TimerRead | TimerQuery | TimerCaptureTry | AdcRead
            | AdcScanStart | FlashRead | SdramReadWord | QspiIdentify | RtcReadTry | WatchdogStatus | SdReadTry => vec![Read],
            TimerConfigure => vec![Configure],
            TimerRun | I2cRecoverStart => vec![Manage],
            TimerReset => vec![Reset],
            GpioWrite | SdramWriteWord | UartSendTry | I2cWrite | CanSend | FdcanSendTry | PwmWrite | DacWrite | RtcSetStart | RtcSetStatus | WatchdogRefreshTry => {
                vec![Write]
            }
            LptimStart | LptimSample | LptimTake | LptimCancel |
            FlashLayout | FlashDataRead | FlashEraseStart | FlashProgramStart | FlashCompleteTry |
            SpiStart | I2cStart | SpiTransfer | SpiTransferWord | SdioCommand | SdramWindow | UsbControl | UsbWriteTry | UsbReadTry => vec![Read, Write],
            UartTransmitAsync | UartCompletionTry => vec![Write, Dma],
            UartDmaStart => vec![Read, Write, Dma],
        };
        Permission {
            device: self.device.clone(),
            rights,
            first: self.first,
            last: self.last,
            exclusive: self.exclusive,
        }
    }
    fn compatible(&self, d: &ResolvedDevice, device: &Device) -> bool {
        use DriverInterface::*;
        if d.mask != 0
            && matches!(
                self.interface,
                SpiTransfer | SpiTransferWord | I2cRead | I2cWrite
            )
        {
            return false;
        }
        (self.exclusive
            || !matches!(
                self.interface,
                GpioEdgeTry | TimerConfigure | TimerRun | TimerReset | SdReadTry | UartReadTry
            ))
            && self
                .interface
                .supports(&device.name, d, self.first, self.last)
            && self
                .settings
                .iter()
                .all(|(k, v)| device.settings.get(k) == Some(v))
    }
}

impl DriverInterface {
    pub(super) fn supports(self, name: &str, d: &ResolvedDevice, a: u32, b: u32) -> bool {
        use DriverInterface::*;
        if !d.enabled || a > b {
            return false;
        }
        let channels = |mask: u16| b < 16 && (a..=b).all(|n| mask & (1 << n) != 0);
        match (self, name) {
            (GpioEdgeTry, dev) if dev.starts_with("GPIO") => channels(d.parameter as u16),
            (GpioRead, dev) if dev.starts_with("GPIO") => channels(d.mask),
            (GpioWrite, dev) if dev.starts_with("GPIO") => channels(d.outputs),
            (UartDmaStart, key) if crate::routing::uart(key) => {
                b == 0 && d.dma && d.route.is_some()
            }
            (UartSendTry | UartReceiveTry, key)
                if crate::routing::uart(key) =>
            {
                b == 0
                    && d.route.as_ref().is_none_or(|route| {
                        let tx=self==UartSendTry;
                        let peer=if tx{ss_stm32::native::CPU_TX}else{ss_stm32::native::CPU_RX};
                        route.words[1] & if tx { 8 } else { 4 } != 0 && (!d.dma || route.words[5] & peer != 0)
                    })
            }
            (UartReadTry, key) if crate::routing::uart(key) => b==0 && (d.mask&1!=0 && (!d.dma || d.route.as_ref().is_some_and(|r|r.words[5]&ss_stm32::native::CPU_RX!=0))
                || d.dma && d.route.as_ref().is_some_and(|r|r.words[5]&ss_stm32::native::CIRCULAR!=0)),
            (SpiStart, n) if crate::routing::spi(n) => b <= d.selects.len() as u32 && d.mask == 1,
            (I2cRecoverStart, n) if crate::routing::i2c(n) => {
                b == 0
                    && d.route
                        .as_ref()
                        .is_some_and(|p| p.words[5] & (1 << 23) != 0)
            }
            (I2cStart, n) if crate::routing::i2c(n) => d.mask==1 && if let Some(r)=d.route.as_ref().filter(|r|r.words[4]&ss_stm32::native::I2C_TARGET!=0){
                a==b && a==(r.words[4]&127)
            }else if d.route.as_ref().is_some_and(|r|r.words[5]&ss_stm32::native::I2C_TEN!=0){
                b<=1023
            }else{a>=8 && b<=119},
            (UartTransmitAsync | UartCompletionTry, "USART2") => {
                b == 0 && d.dma && d.route.is_none()
            }
            (SpiTransfer | SpiTransferWord, "SPI1") => d.mask == 0 && b == 0,
            (I2cRead | I2cWrite, "I2C1" | "I2C2") => d.mask == 0 && a >= 8 && b <= 119,
            (CanReceiveTry | FdcanReceiveTry, n) if crate::can::fd(n)&&d.can.is_some() => {
                a == b
                    && b <= 0x7ff
                    && d.can.as_ref().is_some_and(|can| {
                        can.words[10] == 0
                            && can.ranges().next() == Some((a, b))
                            && (self != FdcanReceiveTry || can.words[2] & ss_stm32::can::FLEX != 0)
                    })
            }
            (FdcanSendTry, n) if crate::can::fd(n)&&d.can.is_some() => {
                b <= 0x7ff
                    && d.can
                        .as_ref()
                        .is_some_and(|can| can.words[2] & ss_stm32::can::FLEX != 0)
            }
            (CanSend | CanReceiveTry, "CAN1"|"CAN2") => b <= 0x7ff,
            (CanSend | FdcanSendTry, "FDCAN1"|"FDCAN2"|"FDCAN3") => b <= 0x7ff,
            (CanReceiveTry | FdcanReceiveTry, "FDCAN1") => a == b && a == d.parameter >> 1,
            (TimerRead, n) if crate::routing::timer(n) => b == 0,
            (TimerRun | TimerReset | TimerQuery, n)
                if crate::routing::timer(n) && d.route.is_some() =>
            {
                b == 0
            }
            (TimerCaptureTry, n) if crate::routing::timer(n) && d.route.is_some() => {
                a >= 1 && b <= 4 && (a..=b).all(|ch| d.mask & (1 << (ch - 1)) != 0)
            }
            (PwmWrite, n) if crate::routing::timer(n) && d.route.is_some() => {
                a >= 1 && b <= 4 && (a..=b).all(|ch| d.outputs & (1 << (ch - 1)) != 0)
            }
            (TimerConfigure | TimerRun | TimerReset | TimerQuery, "TIM1" | "TIM2") => {
                b == 0 && d.mask == 1 && d.outputs == 0
            }
            (PwmWrite, "TIM1" | "TIM2") => a == 1 && b == 1 && (d.outputs | d.mask) & 1 != 0,
            (DacWrite,n) if crate::dac::instance(n)=>a>=1&&a<=b&&b<=2&&(a..=b).all(|ch|d.outputs&(1<<(ch-1))!=0),
            (AdcScanStart, n) if crate::scan::adc(n) => {
                b < 23
                    && d.route
                        .as_ref()
                        .is_some_and(|p| (a..=b).all(|n| p.words[1] & (1 << n) != 0))
            }
            (AdcRead, "ADC1" | "ADC3") if d.route.is_none() => {
                channels(d.mask) || (a == b && a >= 17 && a == d.parameter)
            }
            (FlashRead, "FLASH") => a.is_multiple_of(4) && b % 4 == 3 && a>=0x0800_0000 && b<0x0800_0000+d.parameter,
            (FlashLayout|FlashDataRead|FlashEraseStart|FlashProgramStart|FlashCompleteTry, "FLASH")=>
                d.outputs>0 && a==0x0800_0000+u32::from(d.mask)*1024 && b==a+u32::from(d.outputs)*1024-1,
            (SdramWindow|SdramReadWord|SdramWriteWord,"FMC")=>a%4==0&&b%4==3&&b<d.parameter,
            (LptimStart|LptimSample|LptimTake|LptimCancel,n) if crate::lptim::instance(n)=>a==0&&b==0&&d.route.is_some(),
            (UsbControl|UsbWriteTry|UsbReadTry,"USB")=>a==0&&b==0,
            (RtcReadTry,"RTC")=>a==0&&b==0,
            (RtcSetStart|RtcSetStatus,"RTC")=>a==0&&b==0&&d.parameter>>31==1,
            (WatchdogStatus,"IWDG"|"WWDG")=>a==0&&b==0,
            (WatchdogRefreshTry,"IWDG"|"WWDG")=>a==0&&b==0&&d.parameter&ss_stm32::watchdog::APPLICATION!=0,
            (QspiIdentify, "QUADSPI") => d.parameter == 0 && b <= 64,
            (SdReadTry, "SDIO" | "SDMMC1" | "SDMMC2") => d.parameter == 1,
            (SdioCommand, "SDIO" | "SDMMC1" | "SDMMC2") => {
                d.parameter == 0 && a == b && matches!(a, 0 | 8 | 13 | 41 | 55)
            }
            _ => false,
        }
    }
}

impl Permission {
    pub fn covers(&self, need: &Self) -> bool {
        self.device == need.device
            && self.first <= need.first
            && self.last >= need.last
            && (!need.exclusive || self.exclusive)
            && need.rights.iter().all(|r| self.rights.contains(r))
    }
}

pub fn portable_source(s: &str) -> bool {
    (s.ends_with(".c") || s.ends_with(".rs"))
        && s.split('/').all(|c| {
            portable_component(c)
                && c.bytes()
                    .all(|v| v.is_ascii_alphanumeric() || b"._-".contains(&v))
        })
}

pub fn driver_path(s: &str) -> bool {
    s.len() <= 256
        && s.split('/').all(|c| {
            portable_component(c)
                && !c.starts_with('.')
                && !matches!(
                    c.to_ascii_lowercase().as_str(),
                    "target" | "dist" | "node_modules" | "__pycache__"
                )
                && c.bytes()
                    .all(|v| v.is_ascii_alphanumeric() || b"._-".contains(&v))
        })
}

fn version(s: &str) -> bool {
    s.split('.').count() == 3
        && s.split('.')
            .all(|n| n.parse::<u32>().is_ok_and(|v| v.to_string() == n))
}
fn title(s: &str) -> bool {
    !s.trim().is_empty() && s.len() <= 512 && !s.chars().any(char::is_control)
}
fn distinct(v: &[String]) -> bool {
    v.iter()
        .map(|s| s.to_ascii_uppercase())
        .collect::<BTreeSet<_>>()
        .len()
        == v.len()
}

impl DriverPackage {
    /// When one physical endpoint is used in both directions it needs only
    /// one exclusive grant. Never coalesce disjoint address intervals.
    pub fn permissions(&self) -> Vec<Permission> {
        let mut result: Vec<Permission> = Vec::new();
        for need in &self.requires {
            let request = need.permission();
            if let Some(current) = result.iter_mut().find(|old| {
                old.device == request.device
                    && old.first == request.first
                    && old.last == request.last
            }) {
                current.exclusive |= request.exclusive;
                for r in request.rights {
                    if !current.rights.contains(&r) {
                        current.rights.push(r);
                    }
                }
            } else {
                result.push(request);
            }
        }
        result
    }

    fn valid(&self) -> bool {
        self.format == 1
            && identifier(&self.name)
            && !self.name.eq_ignore_ascii_case("ss")
            && version(&self.version)
            && title(&self.license)
            && (1..=64).contains(&self.sources.len())
            && distinct(&self.sources)
            && self
                .sources
                .iter()
                .all(|s| portable_source(s) && driver_path(s))
            && !self.targets.is_empty()
            && distinct(&self.targets)
            && self.targets.iter().all(|s| identifier(s))
            && self.init.as_ref().is_none_or(|name| {
                identifier(name)
                    && name.as_bytes()[0].is_ascii_uppercase()
                    && !name.ends_with("_Handler")
                    && name
                        .to_ascii_lowercase()
                        .starts_with(&(self.name.to_ascii_lowercase() + "_"))
            })
            && self
                .dependencies
                .iter()
                .all(|(k, v)| identifier(k) && version(v))
            && (1..=16).contains(&self.conditions.len())
            && self.conditions.iter().all(|s| title(s))
            && self.requires.len() <= 64
    }
}

impl Application {
    /// Topological order, stable for independent nodes in declaration order.
    pub fn driver_order(&self) -> Result<Vec<usize>, Diagnostic> {
        let issue = |msg: String| error("SS337", format!("{}.drivers", self.name), msg);
        let n = self.drivers.len();
        if n > 32 {
            return Err(issue("at most 32 packages per application".into()));
        }
        let mut pending = vec![0usize; n];
        let mut dependents = vec![Vec::new(); n];
        let mut ready = BTreeSet::new();
        for (i, d) in self.drivers.iter().enumerate() {
            for (name, pin) in &d.dependencies {
                let from = self
                    .drivers
                    .iter()
                    .position(|p| p.name == *name && p.version == *pin)
                    .ok_or_else(|| {
                        issue(format!(
                            "{} needs {name} {pin} in the same application",
                            d.name
                        ))
                    })?;
                pending[i] += 1;
                dependents[from].push(i);
            }
            if pending[i] == 0 {
                ready.insert(i);
            }
        }
        let mut order = Vec::with_capacity(n);
        while let Some(i) = ready.pop_first() {
            order.push(i);
            for &next in &dependents[i] {
                pending[next] -= 1;
                if pending[next] == 0 {
                    ready.insert(next);
                }
            }
        }
        if order.len() != n {
            return Err(issue("cycle in driver dependencies".into()));
        }
        Ok(order)
    }
}

impl Project {
    pub(super) fn validate_drivers(
        &self,
        chip: &chip::Chip<'_>,
        devices: &[ResolvedDevice],
    ) -> Result<(), Diagnostic> {
        let hw = &self.hardware;
        let mut symbols: BTreeSet<&str> = self
            .system
            .apps
            .iter()
            .flat_map(|a| a.threads.iter().map(|t| t.entry.as_str()))
            .collect();
        symbols.extend(self.system.commands.iter().map(|c| c.handler.as_str()));
        for (i, a) in self
            .system
            .apps
            .iter()
            .enumerate()
            .filter(|(_, a)| !a.drivers.is_empty())
        {
            // A device grant restricts calls through the broker only. A package
            // linked into privileged Thread mode could access MMIO directly.
            if chip.bare()
                || chip.cpu_reference()
                || !self.system.kernel.enforce_permissions
                || !self.system.kernel.mpu
            {
                return Err(error(
                    "SS336",
                    format!("apps[{i}].drivers"),
                    "driver packages require an MCU profile with MPU isolation and device permission checks",
                ));
            }
            let mut names = BTreeSet::new();
            let mut files = BTreeSet::new();
            a.driver_order().map_err(|mut d| {
                d.field = format!("apps[{i}].drivers");
                d
            })?;
            for (j, d) in a.drivers.iter().enumerate() {
                let field = format!("apps[{i}].drivers[{j}]");
                if !d.valid()
                    || !names.insert(d.name.to_ascii_lowercase())
                    || d.init.as_deref().is_some_and(|init| !symbols.insert(init))
                    || d.sources.iter().any(|s| {
                        !files.insert(s.to_ascii_lowercase())
                            || a.sources
                                .iter()
                                .filter(|f| f.eq_ignore_ascii_case(s))
                                .count()
                                != 1
                            || !a.sources.contains(s)
                    })
                {
                    return Err(error("SS336",field,"invalid driver metadata, duplicate initializer, or package source missing or shared"));
                }
                if d.tick_hz.is_some_and(|hz| hz != self.system.kernel.tick_hz) {
                    return Err(error(
                        "SS338",
                        &field,
                        format!("{} requires a matching kernel tick frequency", d.name),
                    ));
                }
                if !d.targets.contains(&hw.mcu) {
                    return Err(error(
                        "SS338",
                        field,
                        format!("{} does not declare support for {}", d.name, hw.mcu),
                    ));
                }
                for r in &d.requires {
                    let compatible = hw.devices.iter().zip(devices).any(|(device, resolved)| {
                        device.name == hw.controller(&r.device) && r.compatible(resolved, device)
                    });
                    if !compatible {
                        return Err(error("SS338",&field,format!("{} requires {:?} on enabled {} endpoints {}..{} with matching settings",d.name,r.interface,r.device,r.first,r.last)));
                    }
                    let grant = r.permission();
                    if !a.permissions.iter().any(|p| p.covers(&grant)) {
                        return Err(error(
                            "SS339",
                            &field,
                            format!(
                                "{} requires {} {:?} {}..{} exclusive={}",
                                d.name,
                                grant.device,
                                grant.rights,
                                grant.first,
                                grant.last,
                                grant.exclusive
                            ),
                        ));
                    }
                }
            }
        }
        Ok(())
    }
}
