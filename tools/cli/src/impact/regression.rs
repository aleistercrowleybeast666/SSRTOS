//! These synthetic ledgers exercise classification only. Black-box tests
//! build actual images and challenge the eligibility and replay checks.
use super::*;

fn record() -> Manifest {
    let project = Project::parse(
        include_str!("../../../../examples/protected_records/hardware.toml"),
        include_str!("../../../../examples/protected_records/system.toml"),
    )
    .unwrap();
    serde_json::from_value(json!({
        "schema":2, "project":project, "inputs":{"sdk":{},"project":{}},
        "dependencies":{},"toolchain":"one","command_digest":"same","images":{},
        "kernel":"kernel","simulation":false,"files":{}
    }))
    .unwrap()
}

fn delta(new: &Manifest) -> Value {
    let old = record();
    compare(&new.project, &new.inputs, Some(&old), Some(new), None)
}

#[test]
fn same_names_do_not_hide_changed_width_or_version() {
    for width in [true, false] {
        let mut new = record();
        for app in &mut new.project.system.apps {
            for port in &mut app.ports {
                assert_eq!(port.data_type, "Telemetry");
                if width {
                    port.message_bytes += 4;
                } else {
                    port.schema_version += 1;
                }
            }
        }
        new.project.validate().unwrap();
        let impact = delta(&new);
        assert_eq!(impact["review"], "full");
        assert_eq!(
            impact["direct"],
            json!(["candidate", "publisher", "supervisor"])
        );
        assert_eq!(impact["interface_affected"], impact["direct"]);
        assert_eq!(impact["resource_time_affected"], impact["direct"]);
        assert_eq!(impact["evidence_reused"], false);
    }
}

#[test]
fn removed_edges_and_unreviewed_input_changes_do_not_disappear() {
    let mut new = record();
    new.project.system.connections.retain(|edge| !edge.shared);
    let impact = delta(&new);
    assert!(impact["graph"]
        .as_array()
        .unwrap()
        .iter()
        .any(|e| e[2] == "shared state"));
    assert!(impact["interface_affected"]
        .as_array()
        .unwrap()
        .contains(&json!("candidate")));
    for path in ["bindings.rs", "devices.json", "partitions.json", "link.ld"] {
        let mut changed = record();
        changed.files.insert(path.into(), "updated".into());
        let impact = delta(&changed);
        assert_eq!(impact["review"], "full");
        assert_eq!(impact["changed_generated_inputs"], json!([path]));
    }
    let mut local = record();
    local
        .files
        .insert("app_0/config.rs".into(), "updated".into());
    assert_eq!(delta(&local)["direct"], json!(["publisher"]));
}

#[test]
fn global_inputs_never_authorize_local_evidence() {
    let mut sdk = record();
    sdk.inputs
        .sdk
        .insert("arch/arm/entry.S".into(), "updated".into());
    let mut tools = record();
    tools.toolchain = "two".into();
    let mut command = record();
    command.command_digest = "new compiler flags".into();
    let mut kernel = record();
    kernel.kernel = "new image".into();
    let mut target = record();
    target.simulation = true;
    for project in [sdk, tools, command, kernel, target] {
        let impact = delta(&project);
        assert_eq!(impact["review"], "full");
        assert_eq!(impact["outside_detected_scope"], json!([]));
        assert_eq!(impact["reuse"]["candidates"], json!([]));
        assert_eq!(impact["evidence_reused"], false);
    }
}
