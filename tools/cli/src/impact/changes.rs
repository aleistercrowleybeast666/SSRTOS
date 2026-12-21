//! Compare both versions. A disappearing permission, app or payload field
//! matters just as much as an addition. Never use array position as app ID.
use super::*;
use crate::inputs::Digests;
use ss_config::Application;

#[derive(Default)]
pub(super) struct Changes {
    pub direct: Names,
    pub added: Names,
    pub removed: Names,
    pub interface: Names,
    pub resources: Names,
    pub global: Names,
    pub stable: Names,
    pub modified: Names,
    pub elf_changed: Names,
    pub files: Names,
    pub sdk: Names,
    pub generated: Names,
    pub details: Vec<Value>,
    pub reasons: Names,
}

fn names(p: &Project) -> Names {
    p.system.apps.iter().map(|a| a.name.clone()).collect()
}

fn app<'a>(p: &'a Project, name: &str) -> Option<&'a Application> {
    p.system.apps.iter().find(|a| a.name == name)
}

fn owns(record: &Manifest, name: &str, file: &str) -> bool {
    let label = format!("project/{file}");
    record
        .dependencies
        .get(name)
        .is_some_and(|v| v.contains_key(&label))
        || app(&record.project, name)
            .is_some_and(|a| record.project.build_sources(a).any(|s| s == file))
}

fn generated(files: &Digests) -> Digests {
    files
        .iter()
        .filter(|(path, _)| {
            matches!(
                path.as_str(),
                "partitions.json" | "devices.json" | "timing.json" | "services.json"
            ) || matches!(
                path.rsplit('.').next(),
                Some("ld" | "rs" | "h" | "S" | "c" | "i")
            )
        })
        .map(|(name, value)| (name.clone(), value.clone()))
        .collect()
}

fn owner_index(file: &str) -> Option<usize> {
    let suffix = file
        .strip_prefix("app_")
        .or_else(|| file.strip_prefix("user_"))?;
    suffix.split(['/', '_']).next()?.parse().ok()
}

impl Changes {
    fn system(&mut self, old: &Project, new: &Project) {
        let previous = names(old);
        let current = names(new);
        self.added = current.difference(&previous).cloned().collect();
        self.removed = previous.difference(&current).cloned().collect();
        self.direct.extend(self.added.union(&self.removed).cloned());
        self.interface.extend(self.direct.iter().cloned());
        let ordered = |p: &Project| {
            p.system
                .apps
                .iter()
                .map(|a| a.name.clone())
                .collect::<Vec<_>>()
        };
        if ordered(old) != ordered(new) {
            self.global.insert("application membership or order".into());
            self.resources.extend(current.iter().cloned());
        }
        if json!(old.hardware) != json!(new.hardware) {
            self.global.insert("hardware, device map or clock".into());
            self.resources.extend(current.iter().cloned());
        }
        for key in changed_fields(&json!(old.system), &json!(new.system)) {
            if key == "apps" {
                continue;
            }
            self.global.insert(format!("system.{key}"));
            if matches!(
                key.as_str(),
                "connections" | "topics" | "commands" | "services"
            ) {
                for (a, b, why) in links(old).into_iter().chain(links(new)) {
                    if !resource_edge(&why) {
                        self.interface.extend([a, b]);
                    }
                }
            }
            if !matches!(key.as_str(), "name" | "version" | "self_test") {
                self.resources.extend(current.iter().cloned());
            }
        }
    }

    fn contract(&mut self, old: &Project, new: &Project, current: &Application) {
        let name = &current.name;
        let Some(prior) = app(old, name) else { return };
        for field in changed_fields(&json!(prior), &json!(current)) {
            self.details.push(json!({"app":name,"field":field}));
            self.direct.insert(name.clone());
            if matches!(
                field.as_str(),
                "ports"
                    | "inputs_require"
                    | "outputs_ensure"
                    | "supervises"
                    | "shell_control"
                    | "permissions"
                    | "drivers"
            ) {
                self.interface.insert(name.clone());
            }
            if !matches!(
                field.as_str(),
                "sources" | "inputs_require" | "outputs_ensure"
            ) {
                self.global
                    .insert(format!("integration contract {name}.{field}"));
                for a in old.system.apps.iter().chain(&new.system.apps) {
                    if a.cpu == current.cpu || a.cpu == prior.cpu {
                        self.resources.insert(a.name.clone());
                    }
                }
            }
        }
    }

    fn sources(&mut self, p: &Project, inputs: &Inputs, old: &Manifest, new: Option<&Manifest>) {
        self.sdk = changed(&old.inputs.sdk, &inputs.sdk);
        for file in &self.sdk {
            self.global
                .insert(format!("SDK/{}", file.split('/').next().unwrap_or(file)));
        }
        if !self.sdk.is_empty() {
            self.resources.extend(names(p));
        }
        self.files = changed(&old.inputs.project, &inputs.project);
        let both: Names = names(p).union(&names(&old.project)).cloned().collect();
        for file in &self.files {
            let mut attributed = false;
            for name in &both {
                if owns(old, name, file)
                    || new.is_some_and(|n| owns(n, name, file))
                    || app(p, name).is_some_and(|a| a.sources.contains(file))
                {
                    self.direct.insert(name.clone());
                    attributed = true;
                }
            }
            if !attributed && !matches!(file.as_str(), "hardware.toml" | "system.toml") {
                self.global.insert(format!("unattributed input {file}"));
            }
        }
    }

    fn generated_inputs(&mut self, old: &Manifest, new: &Manifest) {
        self.generated = changed(&generated(&old.files), &generated(&new.files));
        for path in &self.generated {
            if let Some(i) = owner_index(path) {
                for p in [&old.project, &new.project] {
                    if let Some(a) = p.system.apps.get(i) {
                        self.direct.insert(a.name.clone());
                    }
                }
            } else {
                self.global
                    .insert(format!("generated table or link input {path}"));
            }
        }
    }

    fn components(&mut self, old: &Manifest, new: &Manifest) {
        for (i, a) in new.project.system.apps.iter().enumerate() {
            let name = &a.name;
            if new.dependencies.get(name) != old.dependencies.get(name) {
                self.direct.insert(name.clone());
                self.reasons
                    .insert(format!("{name}: source or generated dependency"));
            }
            let (Some(before), Some(after)) = (old.images.get(name), new.images.get(name)) else {
                continue;
            };
            let previous = old
                .project
                .system
                .apps
                .iter()
                .position(|prior| prior.name == *name);
            let prior_elf =
                previous.and_then(|index| old.files.get(&format!("app_{index}/app.elf")));
            let different_elf = prior_elf != new.files.get(&format!("app_{i}/app.elf"));
            if different_elf {
                self.elf_changed.insert(name.clone());
            }
            if before == after {
                self.stable.insert(name.clone());
            } else {
                self.modified.insert(name.clone());
            }
            if (different_elf || before != after) && self.direct.insert(name.clone()) {
                self.global
                    .insert(format!("unexplained component binary change: {name}"));
            }
        }
    }

    fn outputs(&mut self, old: &Manifest, new: &Manifest) {
        self.generated_inputs(old, new);
        self.components(old, new);
        for (different, reason) in [
            (
                new.toolchain != old.toolchain,
                "toolchain, flags or runtime libraries",
            ),
            (
                new.command_digest != old.command_digest,
                "compiler, linker or dependency invocation",
            ),
            (new.kernel != old.kernel, "privileged load image changed"),
            (new.simulation != old.simulation, "simulation boundary"),
        ] {
            if different {
                self.global.insert(reason.into());
                self.resources.extend(names(&new.project));
            }
        }
    }

    pub fn compare(p: &Project, inputs: &Inputs, old: &Manifest, new: Option<&Manifest>) -> Self {
        let mut delta = Self::default();
        let previous = &old.project;
        delta.system(previous, p);
        let sim = new.map_or(old.simulation, |n| n.simulation);
        if json!(previous.partitions_for(old.simulation).unwrap_or_default())
            != json!(p.partitions_for(sim).unwrap_or_default())
        {
            delta.global.insert("partition or stack address".into());
            delta.resources.extend(names(p));
        }
        for current in &p.system.apps {
            delta.contract(previous, p, current);
        }
        delta.sources(p, inputs, old, new);
        if let Some(next) = new {
            delta.outputs(old, next);
        }
        if !p.system.kernel.mpu && !delta.direct.is_empty() {
            delta
                .global
                .insert("single link unit without independent MPU boundaries".into());
        }
        delta
    }
}
