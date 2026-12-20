//! Keep an artifact's checked properties, a board observation and a user's
//! mission assumptions separate. Only applicable checks in the selected
//! scope contribute to its verdict. Missing required observations stay unknown.
use crate::{analysis, Project};
use serde::Serialize;
use serde_json::{json, Value};
use ss_config::Mode;

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "UPPERCASE")]
enum Status {
    Pass,
    Fail,
    Unknown,
    #[serde(rename = "N/A")]
    Na,
}

#[derive(Serialize)]
struct Check<'a> {
    id: &'a str,
    scope: &'a str,
    status: Status,
    detail: &'a str,
}

fn aggregate(items: impl IntoIterator<Item = Status>) -> Status {
    use Status::*;
    items
        .into_iter()
        .fold(Na, |prior, next| match (prior, next) {
            (Fail, _) | (_, Fail) => Fail,
            (Unknown, _) | (_, Unknown) => Unknown,
            (Pass, _) | (_, Pass) => Pass,
            (Na, Na) => Na,
        })
}

fn required(applies: bool, observed: Option<bool>) -> Status {
    match (applies, observed) {
        (false, _) => Status::Na,
        (_, None) => Status::Unknown,
        (_, Some(true)) => Status::Pass,
        (_, Some(false)) => Status::Fail,
    }
}

fn supply(p: &Project) -> Status {
    let timing = analysis::timing(p);
    let Some(rows) = timing["rows"].as_array() else {
        return Status::Unknown;
    };
    aggregate(rows.iter().map(|row| {
        if row["deadline_ticks"] == 0 {
            return Status::Na;
        }
        match row["status"].as_str() {
            Some("conditional") => Status::Pass,
            Some("insufficient") => Status::Fail,
            _ => Status::Unknown,
        }
    }))
}

pub(super) fn error(code: &str, detail: &str) -> Value {
    let status = if (code == "SS452"
        && (detail.contains("no build baseline") || detail.contains("no build evidence")))
        || code == "SS458"
    {
        Status::Unknown
    } else {
        Status::Fail
    };
    json!({"scope":"operation","status":status,"checks":[
        Check{id:code,scope:"operation",status,detail}
    ]})
}

/// Called after Project::read, command policy checks and independent
/// ss_verify inspection. Never used as an alternative to those checks.
pub(super) struct Evidence<'a> {
    pub image: &'a Value,
    pub tools: &'a Value,
    pub proof: &'a Value,
    pub impact: &'a Value,
    pub simulation: bool,
    pub simulation_log: Option<&'a str>,
}

impl Evidence<'_> {
    fn proof_status(&self, requested: bool) -> Status {
        required(
            requested,
            self.proof["status"].as_str().map(|s| {
                s == "MODEL_AND_NUMERIC_CHECKS_PASSED"
                    && self.proof["transitive_axioms"]
                        .as_object()
                        .is_some_and(|a| !a.is_empty())
            }),
        )
    }

    fn impact_status(&self, p: &Project) -> Status {
        let item = self.impact;
        let names = |key: &str| -> Option<std::collections::BTreeSet<&str>> {
            item[key].as_array()?.iter().map(Value::as_str).collect()
        };
        let Some((affected, others)) = names("affected").zip(names("outside_detected_scope"))
        else {
            return Status::Unknown;
        };
        let all = p.system.apps.iter().map(|a| a.name.as_str()).collect();
        let full = item["review"] == "full";
        let intact = item["baseline_intact"] == true;
        let ok = item["kind"] == "post_link"
            && item["all_components_rebuilt"] == true
            && (full || intact)
            && (!full || others.is_empty())
            && affected.is_disjoint(&others)
            && affected
                .union(&others)
                .copied()
                .collect::<std::collections::BTreeSet<_>>()
                == all;
        required(true, Some(ok))
    }

    pub(super) fn check(&self, p: &Project) -> Value {
        let protected = p.system.mode == Mode::Protected;
        let mut checks = Vec::new();
        let mut push = |scope, id, status, detail| {
            checks.push(Check {
                scope,
                id,
                status,
                detail,
            })
        };
        push(
            "artifact",
            "configuration",
            Status::Pass,
            "Validated target capabilities, static resources, permissions and topology",
        );
        push(
            "artifact",
            "image",
            required(
                true,
                self.image["outcome"].as_str().map(|v| {
                    v == "IMAGE_CONSISTENT"
                        && self.image["simulation"] == self.simulation
                        && self.image["mode"] == json!(p.system.mode)
                }),
            ),
            "Independent ELF and load image inspection for this configuration",
        );
        let partitions = self.image["applications"].as_array().map(|a| {
            a.len() == p.system.apps.len() && a.iter().all(|x| x["bin_sha256"].is_string())
        });
        push(
            "artifact",
            "partitions",
            required(p.system.kernel.mpu, partitions),
            "Application flash, RAM, stack and independently linked binary boundaries",
        );
        push(
            "artifact",
            "protected_policy",
            required(
                protected,
                self.tools["policy"]
                    .as_str()
                    .map(|v| v == "protected-v1" && self.tools["direct_rustc"] == true),
            ),
            "Compiler, O0, no LTO, invocation audit and pinned runtime library identities",
        );
        push(
            "artifact",
            "lean",
            self.proof_status(protected || p.system.build.lean),
            "Lean model, configuration and transitive axiom checks",
        );
        push(
            "artifact",
            "impact",
            self.impact_status(p),
            "Dependency scope and global checks, full review without a usable baseline",
        );
        push(
            "artifact",
            "simulation",
            required(
                self.simulation,
                self.simulation_log.map(|s| !s.trim().is_empty()),
            ),
            "Configured simulator run and expected termination",
        );
        push(
            "platform",
            "hardware",
            required(!self.simulation, None),
            "Match a separate hardware record by MCU, configuration and ELF digest",
        );
        push(
            "platform",
            "budget_overrun_bound",
            required(
                !self.simulation
                    && p.system.apps.iter().any(|a| {
                        a.budget_ticks != 0 || a.threads.iter().any(|t| t.budget_ticks != 0)
                    }),
                None,
            ),
            "Physical delay bound needs timing assumptions for the selected board",
        );
        push(
            "project",
            "declared_supply",
            supply(p),
            "Demand vs supply under the project's stated bounds only",
        );
        push(
            "project",
            "job_deadlines",
            required(
                p.system
                    .apps
                    .iter()
                    .any(|a| a.threads.iter().any(|t| t.deadline_ticks != 0)),
                None,
            ),
            "Actual WCET, arrivals, devices and interference belong to system integration",
        );
        let scope = |name| aggregate(checks.iter().filter(|c| c.scope == name).map(|c| c.status));
        json!({"schema":1, "scope":"artifact", "status":scope("artifact"),
               "scopes":{"artifact":scope("artifact"),"platform":scope("platform"),"project":scope("project")},
               "checks":checks})
    }

    pub(super) fn require(&self, p: &Project) -> crate::Fallible<Value> {
        let value = self.check(p);
        if value["status"] != "PASS" {
            let family = value["checks"].as_array().and_then(|rows| {
                rows.iter().find(|r| {
                    r["scope"] == "artifact" && (r["status"] == "FAIL" || r["status"] == "UNKNOWN")
                })
            });
            let code = if value["status"] == "UNKNOWN" {
                "SS458"
            } else {
                "SS457"
            };
            let id = family
                .and_then(|v| v["id"].as_str())
                .unwrap_or("assessment");
            return Err(format!(
                "{code} required artifact check {id} returned {}",
                value["status"]
            )
            .into());
        }
        Ok(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use Status::*;

    #[test]
    fn required_unknown_does_not_pass_and_na_does_not_mask_findings() {
        assert_eq!(aggregate([]), Na);
        assert_eq!(aggregate([Na, Na]), Na);
        assert_eq!(aggregate([Na, Pass, Na]), Pass);
        assert_eq!(aggregate([Na, Unknown, Pass]), Unknown);
        assert_eq!(aggregate([Pass, Unknown, Fail, Na]), Fail);
        assert_eq!(required(false, None), Na);
        assert_eq!(required(true, None), Unknown);
        assert_eq!(required(true, Some(false)), Fail);
        assert_eq!(error("SS452", "no build baseline")["status"], "UNKNOWN");
        assert_eq!(error("SS452", "altered evidence")["status"], "FAIL");
        assert_eq!(
            error("SS458", "missing required check")["status"],
            "UNKNOWN"
        );
    }
}
