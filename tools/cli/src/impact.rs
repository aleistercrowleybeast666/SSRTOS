//! Conservative safety impact. A byte-stable component can still require
//! integration review. This code never suppresses a mandatory check.
mod audit;
mod changes;
#[cfg(test)]
mod regression;
mod reuse;
pub(super) use audit::{check_record, checked_files};
pub(super) use reuse::{post_link, replay, standalone};

use crate::{evidence::Manifest, inputs::Inputs, Project};
use serde_json::{json, Value};
use ss_config::Channel;
use std::collections::{BTreeMap, BTreeSet, VecDeque};

type Names = BTreeSet<String>;
fn changed(a: &BTreeMap<String, String>, b: &BTreeMap<String, String>) -> Names {
    a.keys()
        .chain(b.keys())
        .filter(|k| a.get(*k) != b.get(*k))
        .cloned()
        .collect()
}
fn changed_fields(before: &Value, after: &Value) -> Names {
    [before, after]
        .into_iter()
        .filter_map(Value::as_object)
        .flat_map(|map| map.keys())
        .filter(|key| before.get(*key) != after.get(*key))
        .cloned()
        .collect()
}

fn add_supervision_and_resources(p: &Project, mut add: impl FnMut(&str, &str, &str)) {
    for a in &p.system.apps {
        for b in &a.supervises {
            add(&a.name, b, "supervision");
            add(b, &a.name, "fault handling");
        }
        for b in &p.system.apps {
            if a.cpu == b.cpu && p.system.windows.is_empty() {
                add(&a.name, &b.name, "shared CPU without fixed windows");
            }
            for cap in &a.permissions {
                let controller = p.hardware.controller(&cap.device);
                if b.permissions
                    .iter()
                    .any(|v| p.hardware.controller(&v.device) == controller)
                {
                    add(&a.name, &b.name, &format!("shared device {controller}"));
                }
            }
        }
    }
}

fn links(p: &Project) -> BTreeSet<(String, String, String)> {
    let mut edges = BTreeSet::new();
    let mut add = |src: &str, dst: &str, why: &str| {
        if src != dst {
            edges.insert((src.into(), dst.into(), why.into()));
        }
    };
    for link in &p.system.connections {
        let src = &p.port(p.source(&link.from).unwrap()).unwrap().0.name;
        let dst = &p.port(&link.to).unwrap().0.name;
        add(
            src,
            dst,
            if link.shared {
                "shared state"
            } else if link.from.starts_with('@') {
                "topic"
            } else {
                "direct input"
            },
        );
        if link.channel == Channel::Rpc
            || matches!(
                link.channel,
                Channel::Queue | Channel::Buffer | Channel::Stream
            )
        {
            add(dst, src, "reply or backpressure");
        }
    }
    add_supervision_and_resources(p, &mut add);
    if let Some(console) = &p.system.services.shell {
        for cmd in &p.system.commands {
            add(console, &cmd.app, "command");
            add(&cmd.app, console, "reply");
        }
    }
    edges
}
fn close(direct: &Names, edges: &BTreeSet<(String, String, String)>) -> (Names, Vec<Value>) {
    let mut reached = direct.clone();
    let mut todo: VecDeque<_> = direct.iter().cloned().collect();
    let mut paths = Vec::new();
    while let Some(current) = todo.pop_front() {
        for (from, to, reason) in edges {
            if from == &current && reached.insert(to.clone()) {
                paths.push(json!({"from":from,"to":to,"reason":reason}));
                todo.push_back(to.clone());
            }
        }
    }
    (reached, paths)
}
pub(super) fn estimate(
    root: &std::path::Path,
    dir: &std::path::Path,
    out: &std::path::Path,
    p: &Project,
    inputs: &Inputs,
    baseline: Option<&Manifest>,
    why: Option<&str>,
) -> Value {
    let mut result = compare(p, inputs, baseline, None, why);
    if let Some(old) = baseline.filter(|_| result["review"] != "full") {
        let matches = crate::policy::inspect(root, dir, p, old.simulation)
            .is_ok_and(|now| audit::read(out, "toolchain.json").is_ok_and(|saved| now == saved));
        if !matches {
            let all: Names = p.system.apps.iter().map(|a| a.name.clone()).collect();
            result["review"] = "full".into();
            result["affected"] = json!(all);
            result["resource_time_affected"] = json!(all);
            result["outside_detected_scope"] = json!([]);
            result["global_reasons"] =
                json!(["toolchain or compiler policy unavailable or changed"]);
        }
    }
    result
}

/// A former edge still matters after removal. Distinguish information
/// flow from competition for a device or a CPU without fixed windows.
fn resource_edge(reason: &str) -> bool {
    reason.starts_with("shared device ") || reason == "shared CPU without fixed windows"
}

pub(super) fn compare(
    p: &Project,
    inputs: &Inputs,
    baseline: Option<&Manifest>,
    next: Option<&Manifest>,
    why: Option<&str>,
) -> Value {
    let all: Names = p.system.apps.iter().map(|a| a.name.clone()).collect();
    let mut edges = links(p);
    let mut delta = if let Some(old) = baseline {
        edges.extend(links(&old.project));
        changes::Changes::compare(p, inputs, old, next)
    } else {
        let mut delta = changes::Changes::default();
        delta
            .global
            .insert(why.unwrap_or("no intact baseline").to_owned());
        delta
    };
    let roots = delta.direct.union(&delta.interface).cloned().collect();
    let (closure, paths) = close(&roots, &edges);
    for (from, to, reason) in &edges {
        if closure.contains(from) {
            if resource_edge(reason) {
                delta.resources.extend([from.clone(), to.clone()]);
            } else if !delta.direct.contains(to) {
                delta.interface.insert(to.clone());
            }
        }
    }
    delta.resources.retain(|n| all.contains(n));
    delta.interface.retain(|n| all.contains(n));
    let full = !delta.global.is_empty();
    let scope = if full {
        all.clone()
    } else {
        closure.intersection(&all).cloned().collect()
    };
    let unaffected: Names = all.difference(&scope).cloned().collect();
    let candidates = reuse::eligible(baseline, next, &unaffected);
    let mut mandatory = vec![
        "resources",
        "permissions",
        "memory layout",
        "timing",
        "integration",
        "post-link integrity",
    ];
    if p.system.mode == ss_config::Mode::Protected || p.system.build.lean {
        mandatory.push("Lean model and configuration");
    }
    if p.system.mode == ss_config::Mode::Protected {
        mandatory.push("Protected toolchain and command policy");
    }
    json!({
        "kind":if next.is_some(){"post_link"}else{"pre_build_estimate"},
        "review":if full{"full"}else if delta.direct.is_empty(){"global_checks_only"}else{"dependency_closure"},
        "baseline_intact":baseline.is_some(),"baseline_manifest":baseline.map(reuse::identity),
        "global_reasons":delta.global,"direct":delta.direct,"affected":scope,
        "added":delta.added,"removed":delta.removed,"interface_affected":delta.interface,
        "resource_time_affected":delta.resources,"outside_detected_scope":unaffected,
        "app_changes":delta.details,"changed_project_inputs":delta.files,
        "changed_sdk_inputs":delta.sdk,"changed_generated_inputs":delta.generated,
        "paths":paths,"graph":edges,"reasons":delta.reasons,
        "unchanged_component_images":delta.stable,"changed_component_images":delta.modified,
        "changed_component_elfs":delta.elf_changed,
        "mandatory_checks":mandatory,"all_components_rebuilt":next.is_some(),
        "evidence_reused":false,"reuse":reuse::plan(candidates, next.is_some())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn omitted_fields_including_removed_drivers_are_symmetric() {
        let old = json!({"drivers":["package"], "name":"monitor"});
        let new = json!({"name":"monitor", "optional_future_field":null});
        let expected = Names::from(["drivers".into(), "optional_future_field".into()]);
        assert_eq!(changed_fields(&old, &new), expected);
        assert_eq!(changed_fields(&new, &old), expected);
        assert!(changed_fields(&new, &new).is_empty());
    }

    #[test]
    fn closure_includes_transitive_consumers_and_terminates_on_cycles() {
        let roots = Names::from(["a".into()]);
        let edges = [("a", "b"), ("b", "c"), ("c", "b"), ("x", "a")]
            .into_iter()
            .map(|(a, b)| (a.into(), b.into(), "test".into()))
            .collect();
        let (reached, why) = close(&roots, &edges);
        assert_eq!(reached, Names::from(["a".into(), "b".into(), "c".into()]));
        assert_eq!(why.len(), 2);
    }
}
