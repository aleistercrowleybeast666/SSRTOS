//! Conservative safety impact. A byte-stable component can still require
//! integration review. This code never suppresses a mandatory check.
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
    for a in &p.system.apps {
        for b in &a.supervises {
            add(&a.name, b, "supervision");
            add(b, &a.name, "fault handling");
        }
        for b in &p.system.apps {
            for cap in &a.permissions {
                if b.permissions.iter().any(|v| v.device == cap.device) {
                    add(&a.name, &b.name, &format!("shared device {}", cap.device));
                }
            }
        }
    }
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
pub(super) fn compare(
    p: &Project,
    inputs: &Inputs,
    baseline: Option<&Manifest>,
    next: Option<&Manifest>,
    why: Option<&str>,
) -> Value {
    let all: Names = p.system.apps.iter().map(|a| a.name.clone()).collect();
    let mut direct = Names::new();
    let mut global = Names::new();
    let mut changes = Vec::new();
    let mut stable = Names::new();
    let mut modified = Names::new();
    let mut files = Names::new();
    let mut sdk = Names::new();
    let mut reasons = Vec::new();
    if let Some(old) = baseline {
        let previous = &old.project;
        let before = serde_json::to_value(&previous.system).unwrap();
        let after = serde_json::to_value(&p.system).unwrap();
        // Include fields omitted by serde defaults, in both directions.
        for k in changed_fields(&before, &after) {
            if k != "apps" {
                global.insert(format!("system.{k}"));
            }
        }
        if json!(previous.hardware) != json!(p.hardware) {
            global.insert("hardware, device map or clock".into());
        }
        if previous
            .system
            .apps
            .iter()
            .map(|a| &a.name)
            .ne(p.system.apps.iter().map(|a| &a.name))
        {
            global.insert("application membership or order".into());
        }
        if json!(previous.partitions().unwrap_or_default())
            != json!(p.partitions().unwrap_or_default())
        {
            global.insert("partition or stack address".into());
        }
        sdk = changed(&old.inputs.sdk, &inputs.sdk);
        for path in &sdk {
            global.insert(format!("SDK/{}", path.split('/').next().unwrap_or(path)));
        }
        files = changed(&old.inputs.project, &inputs.project);
        let mut owned = Names::new();
        for app in &p.system.apps {
            let name = &app.name;
            let prior = previous.system.apps.iter().find(|a| a.name == *name);
            let old_app = json!(prior);
            let new_app = json!(app);
            for field in changed_fields(&old_app, &new_app) {
                changes.push(json!({"app":name,"field":field}));
                direct.insert(name.clone());
                if !matches!(
                    field.as_str(),
                    "sources" | "inputs_require" | "outputs_ensure"
                ) {
                    global.insert(format!("integration contract {name}.{field}"));
                }
            }
            let dependencies = old.dependencies.get(name);
            for file in &files {
                let label = format!("project/{file}");
                if app.sources.contains(file)
                    || dependencies.is_some_and(|v| v.contains_key(&label))
                    || next
                        .and_then(|n| n.dependencies.get(name))
                        .is_some_and(|v| v.contains_key(&label))
                {
                    direct.insert(name.clone());
                    owned.insert(file.clone());
                }
            }
            if let Some(new) = next {
                if new.dependencies.get(name) != dependencies {
                    direct.insert(name.clone());
                    reasons.push(format!("{name}: source or generated dependency"));
                }
                if let (Some(a), Some(b)) = (old.images.get(name), new.images.get(name)) {
                    if a == b {
                        stable.insert(name.clone());
                    } else {
                        modified.insert(name.clone());
                        if !direct.contains(name) {
                            global.insert(format!("unexplained component binary change: {name}"));
                        }
                        direct.insert(name.clone());
                    }
                }
            }
        }
        for f in files.difference(&owned) {
            if !matches!(f.as_str(), "hardware.toml" | "system.toml") {
                global.insert(format!("unattributed input {f}"));
            }
        }
        if let Some(n) = next {
            if n.toolchain != old.toolchain {
                global.insert("toolchain, flags or runtime libraries".into());
            }
            if n.command_digest != old.command_digest {
                global.insert("compiler, linker or dependency invocation".into());
            }
            if n.kernel != old.kernel {
                global.insert("privileged load image changed".into());
            }
            if n.simulation != old.simulation {
                global.insert("simulation boundary".into());
            }
        }
        if !p.system.kernel.mpu && !direct.is_empty() {
            global.insert("single link unit without independent MPU boundaries".into());
        }
    } else {
        global.insert(why.unwrap_or("no intact baseline").to_owned());
    }
    let edges = links(p);
    let (closure, paths) = close(&direct, &edges);
    let full = !global.is_empty();
    let scope = if full { &all } else { &closure };
    let unaffected: Names = all.difference(scope).cloned().collect();
    json!({
        "kind":if next.is_some(){"post_link"}else{"pre_build_estimate"},
        "review":if full{"full"}else if direct.is_empty(){"global_checks_only"}else{"dependency_closure"},
        "baseline_intact":baseline.is_some(),"global_reasons":global,"direct":direct,"affected":scope,
        "outside_detected_scope":unaffected,"app_changes":changes,"changed_project_inputs":files,
        "changed_sdk_inputs":sdk,"paths":paths,"graph":edges,"reasons":reasons,
        "unchanged_component_images":stable,"changed_component_images":modified,
        "mandatory_checks":["resources","permissions","memory layout","timing","integration","post-link integrity"],
        "all_components_rebuilt":next.is_some(),"evidence_reused":false,"verified_protected":false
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
