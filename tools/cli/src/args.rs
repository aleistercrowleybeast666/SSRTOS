//! Shared option parser. Reject unused flags and duplicate arguments; any
//! misspelling of --protected-dev or --execute must be a visible error.
use crate::Fallible;
use std::{collections::BTreeMap, path::Path};

pub(super) struct Args<'a> {
    pub words: Vec<&'a str>,
    fields: BTreeMap<&'a str, Option<&'a str>>,
}
impl<'a> Args<'a> {
    pub fn parse(
        list: &'a [String],
        flags: &[&str],
        options: &[&str],
        min: usize,
        max: usize,
    ) -> Fallible<Self> {
        let mut result = Self {
            words: vec![],
            fields: BTreeMap::new(),
        };
        let mut iter = list.iter().map(String::as_str);
        while let Some(key) = iter.next() {
            let value = if flags.contains(&key) {
                None
            } else if options.contains(&key) {
                Some(
                    iter.next()
                        .filter(|v| !v.is_empty() && !v.starts_with("--"))
                        .ok_or_else(|| format!("SS003 {key} requires a value"))?,
                )
            } else if key.starts_with('-') {
                return Err(format!("SS003 unknown option {key}").into());
            } else {
                result.words.push(key);
                continue;
            };
            if result.fields.insert(key, value).is_some() {
                return Err(format!("SS003 duplicate {key}").into());
            }
        }
        if !(min..=max).contains(&result.words.len()) {
            return Err(
                format!("SS003 expected {min}..{max} positional arguments, see ss help").into(),
            );
        }
        Ok(result)
    }
    pub fn dir(&self) -> &Path {
        Path::new(self.words.first().copied().unwrap_or("."))
    }
    pub fn has(&self, s: &str) -> bool {
        self.fields.contains_key(s)
    }
    pub fn value(&self, s: &str) -> Option<&str> {
        self.fields.get(s).copied().flatten()
    }
    pub fn forward(&self) -> Vec<&str> {
        self.fields
            .iter()
            .flat_map(|(&key, &v)| std::iter::once(key).chain(v))
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_missing_duplicate_and_unknown_controls() {
        for line in [
            "--apply --apply",
            "--enable --apply",
            "--enabled",
            "one two",
        ] {
            let args = line
                .split_whitespace()
                .map(str::to_owned)
                .collect::<Vec<_>>();
            assert!(Args::parse(&args, &["--apply"], &["--enable"], 0, 1).is_err());
        }
    }
}
