//! Explicit storage instances. Each runs as one ordinary, budgeted user application.
use super::*;
use crate::validate::error;
use std::collections::BTreeSet;

#[derive(Debug, Clone, Copy, Eq, PartialEq, Serialize, Deserialize, JsonSchema, Default)]
pub enum FileSystem {
    #[default]
    Raw,
    FatFs,
    LittleFs,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct StorageRoute {
    pub source: String,
    pub kind: StreamKind,
    /// Lower numeric values are serviced first. One bounded record per call.
    pub priority: u8,
    pub file: u32,
    pub slots: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct StorageInstance {
    pub name: String,
    pub owner: String,
    pub backend: StorageBackend,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub device: Option<String>,
    #[serde(default)]
    pub filesystem: FileSystem,
    pub buffer_bytes: u32,
    pub timeout_ticks: u32,
    #[serde(default)]
    pub clients: Vec<StorageClient>,
    #[serde(default)]
    pub routes: Vec<StorageRoute>,
}

fn issue(why: &str) -> Diagnostic {
    error("SS328", "services.storage_instances", why)
}

impl StorageInstance {
    pub fn participant(&self, app: &str) -> bool {
        self.owner == app || self.clients.iter().any(|c| c.app == app)
    }

    pub fn records(&self, app: &str) -> bool {
        self.routes.iter().any(|r| {
            r.source
                .split_once('.')
                .is_some_and(|(from, _)| from == app)
        })
    }

    pub fn writable(&self) -> bool {
        !self.routes.is_empty() || self.clients.iter().any(|c| c.write)
    }

    fn owner<'a>(&self, p: &'a Project) -> Result<&'a Application, Diagnostic> {
        let a = p
            .system
            .apps
            .iter()
            .find(|a| a.name == self.owner)
            .ok_or_else(|| issue("use a dedicated owner application"))?;
        let [t] = a.threads.as_slice() else {
            return Err(issue(
                "each storage owner requires exactly one worker thread",
            ));
        };
        if t.rt_class.or(a.rt_class) != Some(RtClass::SoftRt)
            || a.dynamic.is_some()
            || t.budget_ticks == 0
            || a.budget_ticks == 0
            || !matches!(a.recovery, Recovery::StopApp | Recovery::RestartApp)
        {
            return Err(issue("use a static SoftRt worker, nonzero application and thread budgets and stop_app or restart_app"));
        }
        let min = if self.backend == StorageBackend::Device || self.filesystem != FileSystem::Raw {
            512
        } else {
            64
        };
        let stacks = t.stack_bytes;
        if self.buffer_bytes < min
            || !self.buffer_bytes.is_multiple_of(4)
            || self.buffer_bytes > a.ram_bytes.saturating_sub(stacks)
        {
            return Err(issue("storage buffer must fit owner RAM after stack, be word aligned and hold at least one block"));
        }
        Ok(a)
    }

    fn check_backend(&self, p: &Project, owner: &Application) -> Result<(), Diagnostic> {
        let adapter = match self.filesystem {
            FileSystem::Raw => None,
            FileSystem::FatFs => Some("ss_fatfs.c"),
            FileSystem::LittleFs => Some("ss_littlefs.c"),
        };
        if adapter.is_some_and(|name| {
            !owner
                .sources
                .iter()
                .any(|s| Path::new(s).file_name().is_some_and(|n| n == name))
        }) {
            return Err(issue("add the selected file system adapter and its upstream sources to the storage owner"));
        }
        if self.backend == StorageBackend::Rom && self.writable() {
            return Err(issue("ROM cannot be used for recording or writes"));
        }
        let old = Storage {
            owner: self.owner.clone(),
            backend: self.backend,
            device: self.device.clone(),
            timeout_ticks: self.timeout_ticks,
            clients: self.clients.clone(),
        };
        if self.clients.is_empty() {
            old.validate_owner(p)?;
        } else {
            p.check_storage(&old)?;
        }
        if let Some(device) = &self.device {
            let controller = p.hardware.controller(device);
            let hw = p
                .hardware
                .devices
                .iter()
                .find(|d| d.name == controller)
                .ok_or_else(|| issue("missing physical controller"))?;
            if hw.settings.get("init") != Some(&1)
                || hw.dma.is_some()
                || (!crate::routing::bus(controller)
                    && !matches!(controller, "SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI"))
            {
                return Err(issue(
                    "select an enabled storage controller without user DMA channels",
                ));
            }
            if matches!(controller, "SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI") && !p.stepped_media(controller) {
                return Err(issue(
                    "select read_blocks=1 for native cards or nor_blocks=1 for serial NOR",
                ));
            }
            if matches!(controller, "SDIO" | "SDMMC1" | "SDMMC2" | "QUADSPI")
                && self.writable() != p.writable_media(controller)
            {
                return Err(issue(
                    "enable write_blocks=1 only for an instance with recording or writable clients",
                ));
            }
            if self.writable()
                && !owner.permissions.iter().any(|g| {
                    p.hardware.controller(&g.device) == controller
                        && g.rights.contains(&Right::Write)
                })
            {
                return Err(issue("recording requires a writable device grant"));
            }
        }
        Ok(())
    }
}

impl Project {
    pub fn storage_owner(&self, controller: &str) -> Option<&StorageInstance> {
        self.system.services.storage_instances.iter().find(|s| {
            s.backend == StorageBackend::Device
                && s.device
                    .as_ref()
                    .is_some_and(|name| self.hardware.controller(name) == controller)
        })
    }

    // The second physical host is identified by name. Configuration order must
    // never exchange the DMA windows or route a request to the other card.
    pub fn block_card(&self, second: bool) -> Option<&Device> {
        self.hardware.devices.iter().find(|d| {
            let matches = if second { d.name == "SDMMC2" }
                else { matches!(d.name.as_str(), "SDIO"|"SDMMC1") };
            matches && d.settings.get("init") == Some(&1) && d.settings.get("read_blocks") == Some(&1)
        })
    }
    pub fn named_card(&self, second: bool) -> bool {
        self.block_card(second).is_some_and(|d| self.storage_owner(&d.name).is_some())
    }
    pub fn native_card(&self) -> bool {
        self.named_card(false) || self.named_card(true)
    }
    /// Per-call upper bound, also determines kernel staging and the ARM copy bound.
    pub fn card_blocks(&self, second: bool) -> u32 {
        self.block_card(second).and_then(|d| d.settings.get("max_blocks")).copied().unwrap_or(1)
    }
    pub fn card_wide(&self, second: bool) -> bool {
        self.block_card(second).is_some_and(|d| d.settings.get("bus_width") == Some(&4))
    }
    pub fn card_idma(&self, second: bool) -> bool {
        self.block_card(second).is_some_and(|d| d.settings.get("idma") == Some(&1))
    }
    pub fn native_nor(&self) -> bool {
        self.storage_owner("QUADSPI").is_some() && self.stepped_media("QUADSPI")
    }

    pub fn native_storage(&self) -> bool {
        self.native_card() || self.native_nor()
    }

    // Parameter zero belongs to the legacy identification API. 1 selects
    // read-only blocks, 2 permits writes only inside an explicit RW grant.
    pub(super) fn media_parameter(&self, d: &Device, enabled: bool) -> Result<u32, &'static str> {
        let nor = d.name == "QUADSPI";
        let mode = if nor { "nor_blocks" } else { "read_blocks" };
        let read = d.settings.get(mode).copied().unwrap_or(0);
        let write = d.settings.get("write_blocks").copied().unwrap_or(0);
        let named = self.storage_owner(&d.name).is_some();
        if let Some(&width) = d.settings.get("bus_width") {
            if nor || !matches!(width, 1 | 4) || width == 4 && (!named || read != 1 || !enabled) {
                return Err(
                    "bus_width=4 requires an enabled SD card with a named owner and block access",
                );
            }
        }
        if let Some(&rate)=d.settings.get("card_hz") {
            if !matches!(d.name.as_str(),"SDMMC1"|"SDMMC2") || !enabled || !named || read!=1 || d.settings.get("idma")!=Some(&1)
                || !(400_000..=25_000_000).contains(&rate) {
                return Err("card_hz requires SDMMC1 or SDMMC2, named block access, idma=1 and 400000..25000000 Hz");
            }
        }
        if d.settings.contains_key("max_blocks") || d.settings.contains_key("idma") {
            let count = d.settings.get("max_blocks").copied().unwrap_or(1);
            if nor || !named || read != 1 || !enabled || !(1..=4).contains(&count) {
                return Err(
                    "max_blocks in 1..4 and idma require an enabled SD card with a named owner",
                );
            }
            if let Some(&idma) = d.settings.get("idma") {
                if !matches!(d.name.as_str(), "SDMMC1" | "SDMMC2")
                    || idma > 1
                    || (idma == 1 && self.hardware.ram_bank != RamBank::Main)
                {
                    return Err(
                        "idma=0/1 requires SDMMC1 or SDMMC2 and enabled IDMA requires AXI SRAM (Main)",
                    );
                }
            }
        }
        if read > 1 || write > read {
            return Err("use block mode 0/1 and require block reads before enabling writes");
        }
        if read == 0 {
            if enabled && (self.system.mode == Mode::Protected || named) {
                return Err("Protected or named storage requires a stepped owner. Raw SD commands and QSPI identification are unavailable");
            }
            return Ok(0);
        }
        let k = &self.system.kernel;
        if !enabled
            || !k.enforce_permissions
            || k.tickless
            || !(100..=10_000).contains(&k.tick_hz)
            || d.dma.is_some()
            || ((self.system.mode == Mode::Protected || nor || write != 0) && !named)
        {
            return Err("enable a block device without user DMA channels with enforced permissions and periodic tick_hz in 100..10000. Protected, NOR and writes require a named storage owner");
        }
        Ok(1 + write)
    }

    pub fn stepped_media(&self, controller: &str) -> bool {
        let key = match controller {
            "SDIO" | "SDMMC1" | "SDMMC2" => "read_blocks",
            "QUADSPI" => "nor_blocks",
            _ => return false,
        };
        self.hardware
            .devices
            .iter()
            .any(|d| d.name == controller && d.settings.get(key) == Some(&1))
    }

    pub fn writable_media(&self, controller: &str) -> bool {
        self.stepped_media(controller)
            && self
                .hardware
                .devices
                .iter()
                .any(|d| d.name == controller && d.settings.get("write_blocks") == Some(&1))
    }

    fn check_routes(
        &self,
        s: &StorageInstance,
        taken: &mut BTreeSet<String>,
    ) -> Result<(), Diagnostic> {
        let mut files = BTreeSet::new();
        for route in &s.routes {
            let tag = match route.kind {
                StreamKind::Log => "LogRecord",
                StreamKind::Binary => "BinaryRecord",
                StreamKind::Fault => "FaultRecord",
            };
            let c = self.record_queue(&route.source).ok_or_else(|| {
                issue("each recording route requires a private queue with reject or drop_oldest")
            })?;
            if !taken.insert(route.source.clone())
                || !files.insert(route.file)
                || self.port(&c.to).is_none_or(|(a, _)| a.name != s.owner)
                || self.port(&c.from).is_none_or(|(a, _)| a.name == s.owner)
                || !self.service_wire(c, tag)
                || c.max_age_ticks != s.timeout_ticks
                || route.slots == 0
                || route.slots > u32::MAX / 64
            {
                return Err(issue("use distinct sources, owner inputs and file IDs, 64-byte v1 records, finite expiry and valid slots"));
            }
        }
        Ok(())
    }

    pub(super) fn validate_instances(&self) -> Result<(), Diagnostic> {
        let svc = &self.system.services;
        if svc.storage_instances.is_empty() {
            return Ok(());
        }
        let k = &self.system.kernel;
        if svc.storage.is_some() || !k.enforce_permissions || !k.mpu || !k.recovery || k.tickless {
            return Err(issue("use either storage or storage_instances; instances require MPU, recovery, permissions and periodic ticks"));
        }
        let mut names = BTreeSet::new();
        let mut owners = BTreeSet::new();
        let mut controllers = BTreeSet::new();
        let mut streams = svc
            .diagnostic_streams
            .iter()
            .map(|d| d.source.clone())
            .collect();
        for s in &svc.storage_instances {
            if !identifier(&s.name)
                || !names.insert(s.name.to_ascii_uppercase())
                || !owners.insert(s.owner.clone())
                || s.device
                    .as_ref()
                    .is_some_and(|n| !controllers.insert(self.hardware.controller(n)))
                || s.timeout_ticks == 0
                || s.timeout_ticks > ss_core::MAX_INTERVAL
                || (s.clients.is_empty() && s.routes.is_empty())
                || s.routes.len() > 16
            {
                return Err(issue("require unique names, independent owners, a single owner per physical bus, finite timeouts and at least one client or recording route"));
            }
            let owner = s.owner(self)?;
            s.check_backend(self, owner)?;
            self.check_routes(s, &mut streams)?;
        }
        for s in &svc.storage_instances {
            if s.clients.iter().any(|c| owners.contains(&c.app))
                || s.routes.iter().any(|r| {
                    r.source
                        .split_once('.')
                        .is_some_and(|(from, _)| owners.contains(from))
                })
            {
                return Err(issue(
                    "storage owners cannot form dependencies on another instance",
                ));
            }
        }
        Ok(())
    }
}
