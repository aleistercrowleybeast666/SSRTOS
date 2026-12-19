//! Resolve event wiring independently for each application. No names, heap,
//! callbacks or graph traversal are needed by the target at run time.
use super::{Application, IpcKind};
use std::collections::BTreeSet;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct EventHop {
    /// Local IPC indices, including non-event objects.
    pub source: usize,
    pub target: usize,
    pub source_rank: usize,
    pub target_rank: usize,
    pub mask: u32,
    pub bits: u32,
    pub all: bool,
}

#[derive(Debug, Clone)]
pub struct EventLinkError {
    pub field: String,
    pub reason: &'static str,
}

impl std::fmt::Display for EventLinkError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{} {}", self.field, self.reason)
    }
}
impl std::error::Error for EventLinkError {}

impl Application {
    /// Kahn's algorithm. Ties use declaration order. The ranks are a
    /// certificate independent of the object numbering in the firmware.
    pub fn event_links(&self) -> Result<Vec<EventHop>, EventLinkError> {
        let n = self.ipc.len();
        let mut incoming = vec![0usize; n];
        let mut by_source = vec![Vec::new(); n];
        let mut edges = 0;
        for (source, item) in self.ipc.iter().enumerate() {
            if item.links.is_empty() {
                continue;
            }
            if item.kind != IpcKind::Event {
                return Err(EventLinkError {
                    field: format!("ipc[{source}].links"),
                    reason: "only Event may have links",
                });
            }
            let mut unique = BTreeSet::new();
            for (i, link) in item.links.iter().enumerate() {
                let issue = |slot: &str, reason| EventLinkError {
                    field: format!("ipc[{source}].links[{i}].{slot}"),
                    reason,
                };
                edges += 1;
                if edges > 512 {
                    return Err(issue("target", "maximum 512 event links per image"));
                }
                let target = self
                    .ipc
                    .iter()
                    .position(|v| v.name == link.target && v.kind == IpcKind::Event)
                    .ok_or_else(|| issue("target", "link must point to a local Event"))?;
                if link.mask == 0 {
                    return Err(issue("mask", "mask must be nonzero"));
                }
                if link.bits == 0 {
                    return Err(issue("bits", "bits must be nonzero"));
                }
                if !unique.insert((target, link.mask, link.bits, link.all)) {
                    return Err(issue("target", "duplicate event link"));
                }
                incoming[target] += 1;
                by_source[source].push((target, link));
            }
        }
        if edges == 0 {
            return Ok(Vec::new());
        }
        let mut ready = (0..n)
            .filter(|&i| incoming[i] == 0)
            .collect::<BTreeSet<_>>();
        let mut ranks = vec![0usize; n];
        let mut order = Vec::with_capacity(n);
        while let Some(source) = ready.pop_first() {
            ranks[source] = order.len();
            order.push(source);
            for &(target, _) in &by_source[source] {
                incoming[target] -= 1;
                if incoming[target] == 0 {
                    ready.insert(target);
                }
            }
        }
        if order.len() != n {
            // Follow remaining incoming edges to a repeated vertex, even
            // when the first blocked vertex is merely downstream of a cycle.
            let mut current = incoming.iter().position(|d| *d > 0).unwrap_or(0);
            let mut seen = BTreeSet::new();
            while seen.insert(current) {
                let Some((source, index)) = by_source
                    .iter()
                    .enumerate()
                    .filter(|(k, _)| incoming[*k] != 0)
                    .find_map(|(src, links)| {
                        links
                            .iter()
                            .position(|(target, _)| *target == current)
                            .map(|i| (src, i))
                    })
                else {
                    break;
                };
                if seen.contains(&source) {
                    return Err(EventLinkError {
                        field: format!("ipc[{source}].links[{index}].target"),
                        reason: "cycle in event links",
                    });
                }
                current = source;
            }
            return Err(EventLinkError {
                field: "ipc".into(),
                reason: "cycle in event links",
            });
        }
        let mut sorted = Vec::with_capacity(edges);
        for source in order {
            for &(target, link) in &by_source[source] {
                sorted.push(EventHop {
                    source,
                    target,
                    source_rank: ranks[source],
                    target_rank: ranks[target],
                    mask: link.mask,
                    bits: link.bits,
                    all: link.all,
                });
            }
        }
        Ok(sorted)
    }
}
