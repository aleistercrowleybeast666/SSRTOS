//! Single source of truth for the CLI, desktop editor and VS Code.
#![forbid(unsafe_code)]

use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::path::Path;

mod bare;
pub mod can;
pub mod dac;
pub mod chip;
pub mod clock;
pub mod watchdog;
pub mod iflash;
pub mod lptim;
mod rtc;
mod diagnostics;
mod events;
mod packages;
mod permissions;
pub mod platform;
mod records;
pub mod vendor;
pub use events::{EventHop, EventLinkError};
pub use packages::{driver_path, portable_source, DriverInterface, DriverPackage, DriverUse};
pub use records::{RecordLane, RecordPlan};
mod gpio;
pub mod hardware;
pub mod scan;
pub mod flow;
pub mod frames;
mod instances;
pub mod ioc;
mod lanes;
pub mod routing;
mod storage;
pub use lanes::{DiagnosticStream, RtClass, Storage, StorageBackend, StorageClient, StreamKind};
pub use storage::{FileSystem, StorageInstance, StorageRoute};
mod sdram;
mod services;
pub use sdram::Sdram;
mod validate;
pub use validate::*;

/// One schema source for live editors, the published SDK and offline IDEs.
pub fn schemas() -> BTreeMap<&'static str, schemars::schema::RootSchema> {
    BTreeMap::from([
        ("hardware", schemars::schema_for!(Hardware)),
        ("system", schemars::schema_for!(System)),
        ("driver", schemars::schema_for!(DriverPackage)),
    ])
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Default, Serialize, Deserialize, JsonSchema)]
pub enum RamBank {
    #[default]
    Main,
    #[serde(rename = "DTCM")]
    Dtcm,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Hardware {
    pub version: u16,
    pub mcu: String,
    pub package: String,
    pub board: String,
    pub cpu_hz: u32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub target: Option<chip::TargetProfile>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub platform: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub clock: Option<clock::Clock>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sleep_clocks: Option<clock::SleepClocks>,
    /// Reserved resident-loader prefix. flash_bytes limits the application only.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub flash_offset_bytes: Option<u32>,
    pub flash_bytes: u32,
    pub ram_bytes: u32,
    #[serde(default)]
    pub ram_bank: RamBank,
    #[serde(default)]
    pub icache: bool,
    #[serde(default)]
    pub dcache: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sdram: Option<Sdram>,
    /// Logical PA9/PA10 routed to PA11/PA12 on packages with SYSCFG remap.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub remap: Vec<String>,
    #[serde(default)]
    pub pins: BTreeMap<String, String>,
    #[serde(default)]
    pub devices: Vec<Device>,
    /// Application-facing name to physical controller. Never a chain.
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub bindings: BTreeMap<String, String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub vendor: Option<vendor::Vendor>,
    #[serde(default)]
    pub external: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Device {
    pub name: String,
    #[serde(default)]
    pub irq: Option<u16>,
    #[serde(default)]
    pub dma: Option<String>,
    #[serde(default)]
    pub pins: Vec<String>,
    #[serde(default)]
    pub settings: BTreeMap<String, u32>,
}

#[derive(Debug, Copy, Clone, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub enum Mode {
    Standard,
    Protected,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct System {
    pub version: u16,
    pub name: String,
    pub mode: Mode,
    pub kernel: Kernel,
    pub build: Build,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub self_test: Option<SelfTest>,
    pub apps: Vec<Application>,
    #[serde(default)]
    pub connections: Vec<Connection>,
    #[serde(default)]
    pub topics: Vec<Topic>,
    #[serde(default)]
    pub windows: Vec<Window>,
    #[serde(default)]
    pub services: Services,
    #[serde(default)]
    pub commands: Vec<ShellCommand>,
}

/// Opt into a terminal result via the simulation-only SVC. Omitting the
/// table keeps the default boot and scheduler smoke test.
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct SelfTest {
    pub expected_faults: u8,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Kernel {
    pub tick_hz: u32,
    /// Prefer a smaller exception stack on audited, simple ARM profiles.
    /// Expansion of the workload restores the normal reservation.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub compact_stack: bool,
    #[serde(default)]
    pub quantum_ticks: u32,
    #[serde(default)]
    pub frame_ticks: u32,
    #[serde(default)]
    pub tickless: bool,
    #[serde(default)]
    pub cycle_trace: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub budget_trace: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub schedule_trace: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub job_trace: bool,
    #[serde(default)]
    pub mpu: bool,
    #[serde(default)]
    pub enforce_permissions: bool,
    #[serde(default)]
    pub recovery: bool,
    #[serde(default)]
    pub irq_bound_ticks: Option<u32>,
    #[serde(default)]
    pub overhead_ticks: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub latency: Option<Latency>,
}

/// Explicit assumptions for the physical response model. CPU cycles, except
/// for the named rate, interval count and nanosecond limit. No implicit costs.
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Latency {
    pub min_cpu_hz: u32,
    pub stop_limit_ns: u32,
    pub max_intervals_per_budget: u32,
    pub delivery_cycles: u32,
    pub masked_cycles: u32,
    pub higher_irq_cycles: u32,
    pub exception_cycles: u32,
    pub tick_body_cycles: u32,
    pub dispatch_cycles: u32,
    pub fpu_cycles: u32,
    pub mpu_cycles: u32,
    pub memory_cycles: u32,
    pub contention_cycles: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Build {
    pub opt: String,
    /// Opt in to the matching Arm GNU Newlib math archive for static, flat applications.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub libm: bool,
    #[serde(default)]
    pub lto: bool,
    #[serde(default)]
    pub lean: bool,
    #[serde(default)]
    pub impact: bool,
}

#[derive(Default, Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields, default)]
pub struct Services {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub storage: Option<Storage>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub storage_instances: Vec<StorageInstance>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub diagnostic_streams: Vec<DiagnosticStream>,
    pub shell: Option<String>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub debug_snapshot: bool,
    pub log: bool,
    pub work_queue: u16,
    pub filesystem: bool,
    pub watchdog_ticks: u32,
    pub trace: bool,
    pub shell_admin: bool,
    pub watchdog_apps: Vec<String>,
    pub parameters: Vec<Parameter>,
    pub files: BTreeMap<String, String>,
}
#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Parameter {
    pub owner: String,
    pub name: String,
    pub minimum: u32,
    pub maximum: u32,
    pub initial: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct ShellCommand {
    pub app: String,
    pub command: String,
    pub handler: String,
    pub help: String,
    #[serde(default)]
    pub admin: bool,
    #[serde(default)]
    pub argument: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Application {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rt_class: Option<RtClass>,
    pub name: String,
    pub sources: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub drivers: Vec<DriverPackage>,
    #[serde(default)]
    pub libraries: Vec<Library>,
    #[serde(default)]
    pub cpu: u8,
    #[serde(default)]
    pub threads: Vec<Thread>,
    #[serde(default)]
    pub ports: Vec<Port>,
    #[serde(default)]
    pub ipc: Vec<Ipc>,
    #[serde(default)]
    pub permissions: Vec<Permission>,
    #[serde(default)]
    pub dynamic: Option<Dynamic>,
    #[serde(default)]
    pub budget_ticks: u32,
    #[serde(default)]
    pub replenish_ticks: u32,
    #[serde(default)]
    pub flash_bytes: u32,
    #[serde(default)]
    pub ram_bytes: u32,
    #[serde(default)]
    pub max_block_ticks: Option<u32>,
    #[serde(default)]
    pub recovery: Recovery,
    #[serde(default)]
    pub shell_control: bool,
    #[serde(default)]
    pub supervises: Vec<String>,
    #[serde(default)]
    pub inputs_require: String,
    #[serde(default)]
    pub outputs_ensure: String,
    #[serde(default)]
    pub restart_safe: bool,
}

#[derive(
    Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize, JsonSchema,
)]
#[serde(rename_all = "lowercase")]
pub enum Library {
    Fat,
    Udp,
    Usb,
    Update,
}
impl Library {
    pub fn name(&self) -> &'static str {
        match self {
            Self::Fat => "fat",
            Self::Udp => "udp",
            Self::Usb => "usb",
            Self::Update => "update",
        }
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum Recovery {
    #[default]
    Resume,
    RestartJob,
    RestartApp,
    StopApp,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Ipc {
    pub name: String,
    pub kind: IpcKind,
    #[serde(default)]
    pub capacity: u16,
    #[serde(default)]
    pub initial: u16,
    #[serde(default)]
    pub recursive: bool,
    #[serde(default)]
    pub ceiling: Option<u8>,
    #[serde(default)]
    pub overflow: Overflow,
    /// Ordered, app-local readiness sources. Position i maps to bit i.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub members: Vec<String>,
    /// App-private block payload in bytes. Required only for Pool.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub block_bytes: Option<u16>,
    /// Static, acyclic app-local routes. Allowed only on Event objects.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub links: Vec<EventLink>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct EventLink {
    pub target: String,
    pub mask: u32,
    pub bits: u32,
    #[serde(default)]
    pub all: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub enum IpcKind {
    Semaphore,
    Mutex,
    Queue,
    Event,
    Stream,
    Message,
    WaitSet,
    Pool,
}

impl Application {
    /// Excludes kernel records. Each block is a multiple of four bytes.
    pub fn pool_bytes(&self) -> u64 {
        self.ipc
            .iter()
            .filter(|o| o.kind == IpcKind::Pool)
            .map(|o| u64::from(o.capacity) * u64::from(o.block_bytes.unwrap_or(0)))
            .sum()
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Permission {
    pub device: String,
    pub rights: Vec<Right>,
    #[serde(default)]
    pub first: u32,
    #[serde(default)]
    pub last: u32,
    #[serde(default)]
    pub exclusive: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum Right {
    Read,
    Write,
    Configure,
    Manage,
    Reset,
    Dma,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Dynamic {
    pub heap_bytes: u32,
    #[serde(default)]
    pub allocations: u16,
    #[serde(default)]
    pub entries: Vec<String>,
    pub threads: u16,
    pub stack_bytes: u32,
    pub objects: u16,
    pub total_bytes: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Thread {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rt_class: Option<RtClass>,
    pub entry: String,
    pub priority: u8,
    pub stack_bytes: u32,
    #[serde(default)]
    pub threshold: Option<u8>,
    #[serde(default)]
    pub period_ticks: u32,
    #[serde(default)]
    pub budget_ticks: u32,
    #[serde(default)]
    pub replenish_ticks: u32,
    #[serde(default)]
    pub deadline_ticks: u32,
    #[serde(default)]
    pub notify: bool,
    #[serde(default)]
    pub wcet_ticks: Option<u32>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Window {
    pub app: String,
    pub start_ticks: u32,
    pub length_ticks: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub enum Direction {
    Input,
    Output,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub enum Channel {
    State,
    Queue,
    Event,
    Stream,
    Rpc,
    Buffer,
}
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum Overflow {
    #[default]
    Reject,
    DropOldest,
    Block,
    Fault,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Port {
    pub name: String,
    pub direction: Direction,
    pub data_type: String,
    /// Total wire size. Zero selects the existing scalar ABI.
    #[serde(default, skip_serializing_if = "records::zero")]
    pub message_bytes: u16,
    /// Zero is reserved for the existing scalar ABI.
    #[serde(default, skip_serializing_if = "records::zero")]
    pub schema_version: u16,
    pub accepts: Vec<Channel>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Topic {
    pub name: String,
    pub source: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Connection {
    pub from: String,
    pub to: String,
    pub channel: Channel,
    pub capacity: u16,
    #[serde(default)]
    pub overflow: Overflow,
    #[serde(default)]
    pub max_age_ticks: u32,
    #[serde(default)]
    pub shared: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Project {
    pub hardware: Hardware,
    pub system: System,
}

#[derive(Debug, Clone, Serialize)]
pub struct Diagnostic {
    pub code: &'static str,
    pub file: &'static str,
    pub field: String,
    pub message: String,
    pub line: Option<usize>,
    pub column: Option<usize>,
}
impl std::fmt::Display for Diagnostic {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{} {}", self.code, self.file)?;
        if let (Some(line), Some(column)) = (self.line, self.column) {
            write!(f, ":{line}:{column}")?;
        }
        write!(f, " [{}] {}", self.field, self.message)
    }
}
impl std::error::Error for Diagnostic {}

fn parse<T: serde::de::DeserializeOwned>(file: &'static str, s: &str) -> Result<T, Diagnostic> {
    toml::from_str(s).map_err(|e| {
        let loc = e.span().and_then(|r| s.get(..r.start));
        Diagnostic {
            code: "SS101",
            file,
            field: "TOML".into(),
            message: e.message().into(),
            line: loc.map(|p| p.matches('\n').count() + 1),
            column: loc.map(|p| p.rsplit('\n').next().unwrap_or("").chars().count() + 1),
        }
    })
}

impl Project {
    pub fn read(dir: &Path) -> Result<Self, Diagnostic> {
        let read = |file: &'static str| {
            std::fs::read_to_string(dir.join(file)).map_err(|e| Diagnostic {
                code: "SS100",
                file,
                field: "path".into(),
                message: e.to_string(),
                line: None,
                column: None,
            })
        };
        Self::parse(&read("hardware.toml")?, &read("system.toml")?)
    }

    pub fn parse(hardware: &str, system: &str) -> Result<Self, Diagnostic> {
        let (hw_text, sys_text) = (hardware, system);
        let hardware = parse("hardware.toml", hardware)?;
        let mut system: System = parse("system.toml", system)?;
        for app in &mut system.apps {
            if app.threads.is_empty() {
                app.threads.push(Thread {
                    rt_class: None,
                    entry: format!("{}_main", app.name),
                    priority: 16,
                    stack_bytes: 1024,
                    threshold: None,
                    period_ticks: 0,
                    budget_ticks: 0,
                    replenish_ticks: 0,
                    deadline_ticks: 0,
                    notify: false,
                    wcet_ticks: None,
                });
            }
        }
        let p = Self { hardware, system };
        p.validate().map_err(|d| d.locate(hw_text, sys_text))?;
        Ok(p)
    }
}
