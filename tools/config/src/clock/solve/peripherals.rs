//! Bounded search over bus dividers, shared kernel fields and unused PLL taps.
//! Requirements are exact kernel inputs, before peripheral-local prescalers.
use super::*;

#[derive(Clone)]
struct Candidate {
    clock: Clock,
    extra: BTreeMap<String, u32>,
}

fn auxiliary(input: u32, group: &str, extra: &BTreeMap<String, u32>) -> Option<AuxPll> {
    let rates = ["P", "Q", "R"].map(|k| extra.get(&format!("{group}{k}")).copied());
    let max = rates.iter().flatten().copied().max()?;
    for div in 1..=128 {
        let vco = u64::from(max) * div;
        if !(192_000_000..=800_000_000).contains(&vco) {
            continue;
        }
        let d = |hz: u32| vco / u64::from(hz);
        if rates
            .iter()
            .flatten()
            .any(|&hz| !vco.is_multiple_of(hz.into()) || !(1..=128).contains(&d(hz)))
        {
            continue;
        }
        for m in 1..=63u32 {
            if !(2_000_000 * m..=16_000_000 * m).contains(&input) {
                continue;
            }
            let n = vco * u64::from(m);
            if !n.is_multiple_of(input.into()) {
                continue;
            }
            let n = n / u64::from(input);
            if !(4..=512).contains(&n) {
                continue;
            }
            let [p, q, r] = rates.map(|v| v.map(|hz| d(hz) as u32));
            return Some(AuxPll {
                m,
                n: n as u32,
                p,
                q,
                r,
            });
        }
    }
    None
}

struct Search<'a, 'c> {
    c: &'a Chip<'c>,
    base: &'a Rates,
    keys: &'a [(String, u32)],
    remaining: &'a mut usize,
}
impl Search<'_, '_> {
    fn source(&self, new: &mut Candidate, s: &str, hz: u32) -> bool {
        if let Some(&v) = self.base.domains.get(s) {
            return v == hz;
        }
        if let Some(&v) = new.extra.get(s) {
            return v == hz;
        }
        if matches!(s, "CSI" | "LSI" | "HSI48" | "HSIUSB48") {
            return profile(self.c.clock_key())
                .and_then(|a| a.oscillators.get(s))
                .copied()
                == Some(hz);
        }
        if s == "PER" {
            let source = new
                .clock
                .options
                .kernels
                .entry("PER".to_string())
                .or_insert_with(|| "HSI".into());
            return self.base.domains.get(source) == Some(&hz);
        }
        if s.starts_with("PLL1") {
            let Some(vco) = self.base.pll_vco_hz else {
                return false;
            };
            if !vco.is_multiple_of(hz)
                || !outputs::legal_output(self.c.driver, s, vco / hz, hz, &new.clock, self.base)
            {
                return false;
            }
            new.clock.options.outputs.insert(s.into(), vco / hz);
            new.extra.insert(s.into(), hz);
            return true;
        }
        if self.c.driver != "h743" {
            return false;
        }
        let group = if s.starts_with("PLL2") {
            "PLL2"
        } else if s.starts_with("PLL3") {
            "PLL3"
        } else {
            return false;
        };
        let slot = if group == "PLL2" {
            &mut new.clock.options.pll2
        } else {
            &mut new.clock.options.pll3
        };
        if slot.is_some() && !new.extra.keys().any(|s| s.starts_with(group)) {
            return false;
        }
        new.extra.insert(s.into(), hz);
        *slot = auxiliary(self.base.input_hz, group, &new.extra);
        slot.is_some()
    }
    fn visit(&mut self, cur: Candidate, idx: usize) -> Option<Solution> {
        if *self.remaining == 0 {
            return None;
        }
        *self.remaining -= 1;
        let Some((name, hz)) = self.keys.get(idx) else {
            let solved = check(self.c, cur.clock).ok()?;
            return self
                .keys
                .iter()
                .all(|(k, n)| {
                    mux::frequency(
                        &solved.rates.selected,
                        &solved.rates.domains,
                        self.c.driver,
                        k,
                    )
                    .or_else(|| solved.rates.driver_hz(k, self.c.driver))
                        == Some(*n)
                })
                .then_some(solved);
        };
        let d = self.c.driver;
        let candidates: Vec<&str> = if d == "f407" && matches!(name.as_str(), "USB" | "SDIO") {
            vec!["PLL1Q"]
        } else if name == "RTC" {
            vec!["LSE", "LSI"]
        } else if let Some(m) = selectors(d)?.get(name) {
            if m.max > 0 && *hz > m.max {
                return None;
            }
            m.sources
                .iter()
                .map(String::as_str)
                .filter(|s| !s.is_empty())
                .collect()
        } else {
            if self.base.driver_hz(name, d)? != *hz {
                return None;
            }
            return self.visit(cur, idx + 1);
        };
        let pinned = cur
            .clock
            .options
            .kernels
            .iter()
            .find(|(k, _)| mux::group(d, k).unwrap_or(k) == name)
            .map(|(_, v)| v);
        for s in candidates {
            if *self.remaining == 0 {
                return None;
            }
            if pinned.is_some_and(|fixed| fixed != s) {
                continue;
            }
            let mut tmp = cur.clone();
            if !self.source(&mut tmp, s, *hz) {
                continue;
            }
            tmp.clock.options.kernels.insert(name.clone(), s.into());
            if let Some(ok) = self.visit(tmp, idx + 1) {
                return Some(ok);
            }
        }
        None
    }
}

impl Request {
    fn fields(&self, c: &Chip) -> Result<Vec<(String, u32)>> {
        let mut result = BTreeMap::new();
        for (name, &hz) in &self.peripheral_hz {
            let shared = mux::group(c.driver, name);
            if c.excludes(name)
                || hz == 0
                || shared.is_none()
                    && name != "RTC"
                    && !(c.driver == "f407" && matches!(name.as_str(), "SDIO" | "USB"))
                    && crate::routing::instance(c.clock_key(), name).is_none()
            {
                return Err(issue(
                    "peripheral_hz",
                    &format!("{name} needs an installed field and positive Hz"),
                ));
            }
            if result
                .insert(shared.unwrap_or(name).to_owned(), hz)
                .is_some_and(|v| v != hz)
            {
                return Err(issue(
                    "peripheral_hz",
                    &format!("{name} conflicts with another member of this shared clock field"),
                ));
            }
        }
        if result.len() > 32 {
            return Err(issue("peripheral_hz", "too many kernel fields"));
        }
        Ok(result.into_iter().collect())
    }

    pub(super) fn realize(&self, c: &Chip, x: Clock, remaining: &mut usize) -> Result<Solution> {
        if self.peripheral_hz.is_empty() {
            return check(c, x);
        }
        let fields = self.fields(c)?;
        for d1 in APB {
            for d2 in APB {
                if *remaining == 0 {
                    return Err(issue(
                        "peripheral_hz",
                        "solver search limit reached. Pin the bus dividers or kernel sources",
                    ));
                }
                let mut clean = x.clone();
                clean.apb1_div = d1;
                clean.apb2_div = d2;
                clean.options.kernels.clear();
                clean.options.adc_div = None;
                let Ok(base) = check(c, clean) else { continue };
                if self.apb1_hz.is_some_and(|hz| hz != base.rates.apb1_hz)
                    || self.apb2_hz.is_some_and(|hz| hz != base.rates.apb2_hz)
                {
                    continue;
                }
                let mut clock = x.clone();
                clock.apb1_div = d1;
                clock.apb2_div = d2;
                let mut search = Search {
                    c,
                    base: &base.rates,
                    keys: &fields,
                    remaining,
                };
                if let Some(s) = search.visit(
                    Candidate {
                        clock,
                        extra: BTreeMap::new(),
                    },
                    0,
                ) {
                    return Ok(s);
                }
            }
        }
        Err(issue(
            "peripheral_hz",
            "no exact shared field, bus or PLL output for requested peripheral frequencies",
        ))
    }
}
