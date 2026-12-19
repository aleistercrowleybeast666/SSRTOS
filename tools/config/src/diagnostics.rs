//! Map semantic validation paths back to source positions, including inline
//! arrays and arrays of tables. For absent fields report the closest parent.
use crate::Diagnostic;
use toml_edit::ImDocument;

impl Diagnostic {
    pub(crate) fn locate(mut self, hardware: &str, system: &str) -> Self {
        if self.line.is_some() {
            return self;
        }
        let text = if self.file == "hardware.toml" {
            hardware
        } else {
            system
        };
        let Ok(doc) = ImDocument::parse(text) else {
            return self;
        };
        let mut item = doc.as_item();
        let mut offset = None;
        for step in self
            .field
            .split(['.', '[', ']', '/'])
            .filter(|s| !s.is_empty())
        {
            let next = match step.parse::<usize>() {
                Ok(i) => item.get(i),
                Err(_) => item.get(step),
            };
            let Some(node) = next else { break };
            item = node;
            if let Some(range) = item.span() {
                offset = Some(range.start);
            }
        }
        let prefix = &text[..offset.unwrap_or(0)];
        self.line = Some(prefix.matches('\n').count() + 1);
        self.column = Some(prefix.rsplit('\n').next().unwrap_or("").chars().count() + 1);
        self
    }
}

#[cfg(test)]
mod tests {
    use crate::Project;
    #[test]
    fn reports_positions_in_value_and_table_arrays() {
        let hw = include_str!("../../../examples/minimal/hardware.toml");
        for form in [
            "threads = [{entry=\"A\",priority=32,stack_bytes=512}]",
            "[[apps.threads]]\nentry=\"A\"\npriority=32\nstack_bytes=512",
        ] {
            let txt=format!("version=1\nname=\"test\"\nmode=\"Standard\"\nkernel={{tick_hz=1000}}\nbuild={{opt=\"s\"}}\n[[apps]]\nname=\"a\"\nsources=[\"a.c\"]\n{form}");
            let d = Project::parse(hw, &txt).unwrap_err();
            let value = txt.find("32").unwrap();
            assert_eq!(d.field, "apps[0].threads[0].priority");
            assert_eq!(d.line, Some(txt[..value].matches('\n').count() + 1));
            assert_eq!(
                d.column,
                Some(txt[..value].rsplit('\n').next().unwrap().len() + 1)
            );
        }
    }
}
