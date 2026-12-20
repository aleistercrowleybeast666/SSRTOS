//! Compute only payload bytes here. Existing cursors and Message headers are
//! sized by the scalar port planner. No user-supplied offsets are accepted.
use super::{validate::error, Channel, Diagnostic, Port, Project};
use ss_core::{PORT_FANOUT_MAX_BYTES, PORT_MESSAGE_MAX_BYTES};
use std::collections::BTreeMap;

pub(super) fn zero(n: &u16) -> bool {
    *n == 0
}

impl Port {
    pub(super) fn valid_record(&self, bare: bool) -> bool {
        if matches!(self.data_type.as_str(), "u32" | "u8" | "bytes4") {
            return self.message_bytes == 0 && self.schema_version == 0;
        }
        !bare
            && (1..=PORT_MESSAGE_MAX_BYTES).contains(&usize::from(self.message_bytes))
            && self.schema_version > 0
            && self
                .accepts
                .iter()
                .all(|c| matches!(c, Channel::State | Channel::Queue | Channel::Buffer))
    }
}

#[derive(Debug, Default, Copy, Clone, PartialEq, Eq)]
pub struct RecordLane {
    pub offset: u32,
    pub width: u16,
    pub version: u16,
}
#[derive(Debug, Default)]
pub struct RecordPlan {
    pub lanes: Vec<RecordLane>,
    pub bytes: u32,
    pub max_fanout_bytes: u32,
}

impl Project {
    pub fn uses_records(&self) -> bool {
        self.system.connections.iter().any(|c| {
            self.source(&c.from)
                .and_then(|path| self.port(path))
                .is_some_and(|(_, p)| p.message_bytes != 0)
        })
    }

    /// For a validated project, allocate all queue slots and one body for
    /// each shared latest-value source. A topic and its direct name identify
    /// the same writer. Readers always keep independent cursors and expiry.
    pub fn record_plan(&self) -> Result<RecordPlan, Diagnostic> {
        let mut plan = RecordPlan::default();
        let mut shared = BTreeMap::new();
        let mut costs = BTreeMap::new();
        for (index, c) in self.system.connections.iter().enumerate() {
            let issue = |reason| error("SS326", format!("connections[{index}]"), reason);
            let source = self.source(&c.from).ok_or_else(|| issue("unknown topic"))?;
            let (_, port) = self.port(source).ok_or_else(|| issue("unknown output"))?;
            if port.message_bytes == 0 {
                plan.lanes.push(RecordLane::default());
                continue;
            }
            let width = u32::from(port.message_bytes);
            let sum = costs.entry(source).or_insert(0u32);
            *sum = sum
                .checked_add(width)
                .ok_or_else(|| issue("message copy cost overflow"))?;
            if *sum > PORT_FANOUT_MAX_BYTES as u32 {
                return Err(issue(
                    "fixed message fanout exceeds 1024 bytes per publication",
                ));
            }
            plan.max_fanout_bytes = plan.max_fanout_bytes.max(*sum);
            let old = shared.get(source).copied().filter(|_| c.shared);
            let offset = match old {
                Some(base) => base,
                None => {
                    let base = plan.bytes;
                    plan.bytes = base
                        .checked_add(width * u32::from(c.capacity))
                        .ok_or_else(|| issue("message storage overflow"))?;
                    if c.shared {
                        shared.insert(source, base);
                    }
                    base
                }
            };
            plan.lanes.push(RecordLane {
                offset,
                width: port.message_bytes,
                version: port.schema_version,
            });
        }
        Ok(plan)
    }
}
