//! Application services are static plans over existing records. They never
//! create an implicit thread, kernel queue or exception handler.
use super::*;
use crate::validate::error;
use std::collections::BTreeSet;

#[derive(Debug, Copy, Clone, Eq, PartialEq, Serialize, Deserialize, JsonSchema)]
pub enum RtClass {
    HardRt,
    SoftRt,
    BestEffort,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Storage {
    pub owner: String,
    pub backend: StorageBackend,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub device: Option<String>,
    pub timeout_ticks: u32,
    pub clients: Vec<StorageClient>,
}

#[derive(Debug, Copy, Clone, Eq, PartialEq, Serialize, Deserialize, JsonSchema)]
pub enum StorageBackend {
    Ram,
    Rom,
    Device,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct StorageClient {
    pub app: String,
    /// Fully-qualified output ports, one dedicated pair per client.
    pub request: String,
    pub response: String,
    #[serde(default)]
    pub write: bool,
}

#[derive(Debug, Copy, Clone, Eq, PartialEq, Serialize, Deserialize, JsonSchema)]
pub enum StreamKind {
    Log,
    Binary,
    Fault,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct DiagnosticStream {
    pub source: String,
    pub kind: StreamKind,
}

fn issue(reason: &str) -> Diagnostic {
    error("SS328", "services.storage", reason)
}

impl Thread {
    pub fn best_effort_without_deadline(&self, owner: &Application) -> bool {
        self.rt_class.or(owner.rt_class) == Some(RtClass::BestEffort) && self.deadline_ticks == 0
    }
}

impl Storage {
    pub fn participant(&self, app: &str) -> bool {
        self.owner == app || self.clients.iter().any(|c| c.app == app)
    }

    pub(super) fn validate_owner(&self, p: &Project) -> Result<(), Diagnostic> {
        let writable = self.clients.iter().any(|c| c.write);
        if self.backend == StorageBackend::Rom && writable {
            return Err(issue("ROM storage is read-only"));
        }
        if self.backend != StorageBackend::Device {
            return if self.device.is_none() {
                Ok(())
            } else {
                Err(issue("only a Device backend can claim a controller"))
            };
        }
        let hw = &p.hardware;
        let device = self
            .device
            .as_deref()
            .ok_or_else(|| issue("missing storage device"))?;
        let controller = hw.controller(device);
        if !crate::routing::bus(controller)
            && !matches!(controller, "QUADSPI" | "SDIO" | "SDMMC1" | "SDMMC2" | "FLASH")
        {
            return Err(issue("unsupported storage controller"));
        }
        if hw
            .vendor
            .as_ref()
            .is_some_and(|v| v.devices.iter().any(|d| hw.controller(d) == controller))
        {
            return Err(issue(
                "a storage controller cannot also be reserved by vendor code",
            ));
        }
        let (mut read, mut write) = (false, false);
        for a in &p.system.apps {
            for grant in &a.permissions {
                if hw.controller(&grant.device) != controller {
                    continue;
                }
                if a.name != self.owner || !grant.exclusive {
                    return Err(issue("all storage ranges require the same exclusive owner"));
                }
                read |= grant.rights.contains(&Right::Read);
                write |= grant.rights.contains(&Right::Write);
            }
        }
        if !read
            || (writable
                && (!write
                    || controller == "FLASH"
                    || (matches!(controller, "SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI")
                        && !p.writable_media(controller))))
        {
            return Err(issue(
                "missing I/O grant or no writable storage interface for this controller",
            ));
        }
        Ok(())
    }
}

impl Project {
    /// Exactly one destination and no topic alias, including aliases in
    /// otherwise unrelated routes. The port is the authority for the caller.
    pub fn service_lane(&self, source: &str) -> Option<&Connection> {
        self.record_queue(source)
            .filter(|c| c.overflow == Overflow::Reject)
    }

    pub fn record_queue(&self, source: &str) -> Option<&Connection> {
        let mut routes = self
            .system
            .connections
            .iter()
            .filter(|c| self.source(&c.from) == Some(source));
        let c = routes.next()?;
        (c.from == source
            && routes.next().is_none()
            && !self.system.topics.iter().any(|t| t.source == source)
            && c.channel == Channel::Queue
            && matches!(c.overflow, Overflow::Reject | Overflow::DropOldest)
            && !c.shared
            && self
                .system
                .connections
                .iter()
                .filter(|r| r.to == c.to)
                .count()
                == 1)
            .then_some(c)
    }

    pub(super) fn service_wire(&self, c: &Connection, ty: &str) -> bool {
        [&c.from, &c.to].into_iter().all(|path| {
            self.port(path).is_some_and(|(_, port)| {
                port.data_type == ty
                    && port.message_bytes == 64
                    && port.schema_version == 1
                    && port.accepts == [Channel::Queue]
            })
        })
    }

    pub(super) fn check_storage(&self, plan: &Storage) -> Result<(), Diagnostic> {
        if plan.clients.is_empty()
            || plan.timeout_ticks == 0
            || plan.timeout_ticks > ss_core::MAX_INTERVAL
        {
            return Err(issue("storage needs clients and a finite positive timeout"));
        }
        plan.validate_owner(self)?;
        let mut clients = BTreeSet::new();
        for client in &plan.clients {
            if client.app == plan.owner || !clients.insert(client.app.to_ascii_uppercase()) {
                return Err(issue(
                    "storage clients must be distinct from the owner and each other",
                ));
            }
            for (path, from, to, tag) in [
                (&client.request, &client.app, &plan.owner, "StorageRequest"),
                (
                    &client.response,
                    &plan.owner,
                    &client.app,
                    "StorageResponse",
                ),
            ] {
                let Some(c) = self.service_lane(path) else {
                    return Err(issue(
                        "each request and response needs one private direct reject-on-full queue",
                    ));
                };
                if self.port(&c.from).map(|(a, _)| &a.name) != Some(from)
                    || self.port(&c.to).map(|(a, _)| &a.name) != Some(to)
                    || !self.service_wire(c, tag)
                    || c.max_age_ticks != plan.timeout_ticks
                {
                    return Err(issue("check storage endpoint owners, 64-byte v1 records and queue expiry against timeout_ticks"));
                }
            }
        }
        Ok(())
    }

    pub(super) fn check_lanes(&self) -> Result<(), Diagnostic> {
        let s = &self.system.services;
        if let Some(plan) = &s.storage {
            self.check_storage(plan)?;
        }
        self.validate_instances()?;
        let mut outputs = BTreeSet::new();
        for spec in &s.diagnostic_streams {
            let tag = match spec.kind {
                StreamKind::Log => "LogRecord",
                StreamKind::Binary => "BinaryRecord",
                StreamKind::Fault => "FaultRecord",
            };
            if !outputs.insert(&spec.source)
                || !self
                    .service_lane(&spec.source)
                    .is_some_and(|c| self.service_wire(c, tag))
            {
                return Err(error("SS328","services.diagnostic_streams",
                    "each log, binary and fault stream needs its own direct 64-byte v1 reject-on-full queue"));
            }
        }
        Ok(())
    }

    pub fn diagnostics_participant(&self, name: &str) -> bool {
        self.system.services.storage_instances.iter().any(|s| {
            s.routes.iter().any(|r| {
                r.source
                    .split_once('.')
                    .is_some_and(|(from, _)| from == name)
                    || s.owner == name
            })
        }) || self.system.services.diagnostic_streams.iter().any(|spec| {
            self.service_lane(&spec.source).is_some_and(|c| {
                [&c.from, &c.to]
                    .into_iter()
                    .any(|path| self.port(path).is_some_and(|(app, _)| app.name == name))
            })
        })
    }
}
