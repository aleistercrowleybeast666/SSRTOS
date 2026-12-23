//! A static board plan in read-only Flash. Each step has a finite polling
//! budget; no fallback to a guessed frequency if an oscillator fails.
use super::Registers;

const POLLS: u32 = 250_000;

// A previously selected RTC clock may only be changed through backup reset.
// Reject any such request without touching the backup registers or BDRST.
#[cfg(any(test, feature = "backup-clock"))]
fn backup(address: u32) -> Option<u32> {
    match address {
        0x40021020 | 0x40023870 | 0x40021090 => Some(0x40007000),
        0x58024470 => Some(0x58024800),
        _ => None,
    }
}
#[cfg(any(test, feature = "backup-clock"))]
fn update_backup(
    io: &mut impl Registers,
    a: u32,
    pwr: u32,
    m: u32,
    v: u32,
    plan: &[[u32; 5]],
) -> bool {
    let current = io.read(a);
    if !matches!(m, 5 | 0x8300) || v & !m != 0 || current & (1 << 16) != 0 {
        return false;
    }
    let old_rtc = current & 0x300;
    if let Some(s) = plan.iter().find(|s| s[0] == a && s[1] == 0x8300) {
        if old_rtc != 0 && old_rtc != s[2] & 0x300 {
            return false;
        }
    }
    if m == 5 && current & 3 != 0 && (current ^ v) & 4 != 0 {
        return false;
    }
    if current & m == v {
        return true;
    }
    let dbp = 1 << 8;
    let reopen = io.read(pwr) & dbp == 0;
    if reopen {
        io.update(pwr, 0, dbp);
        io.fence();
    }
    let mut granted = false;
    for _ in 0..1024 {
        if io.read(pwr) & dbp != 0 {
            granted = true;
            break;
        }
    }
    if granted {
        if m == 5 && (current ^ v) & 4 != 0 {
            // LSEBYP may change only while LSE is off.
            io.update(a, 4, v & 4);
            io.fence();
            granted = io.read(a) & 7 == v & 4;
        }
        if granted {
            io.update(a, m, v);
            io.fence();
            granted = io.read(a) & m == v;
        }
    }
    if reopen {
        io.update(pwr, dbp, 0);
        io.fence();
        for _ in 0..1024 {
            if io.read(pwr) & dbp == 0 {
                return granted;
            }
        }
        return false;
    }
    granted
}

pub fn start(io: &mut impl Registers, steps: &[[u32; 5]], checks: &[[u32; 3]]) -> Result<(), u32> {
    for (index, &[address, mask, value, read, expected]) in steps.iter().enumerate() {
        #[cfg(any(test, feature = "backup-clock"))]
        let protected = backup(address);
        if mask != 0 {
            #[cfg(any(test, feature = "backup-clock"))]
            if let Some(pwr) = protected {
                if !update_backup(io, address, pwr, mask, value, steps) {
                    return Err(0x980 + index as u32);
                }
                continue;
            }
            io.update(address, mask, value);
            io.fence();
        }
        #[cfg(any(test, feature = "backup-clock"))]
        let slow = protected.is_some() && read == 2;
        #[cfg(not(any(test, feature = "backup-clock")))]
        let slow = false;
        let mut remaining = if slow && !cfg!(test) {
            64_000_000
        } else {
            POLLS
        };
        while io.read(address) & read != expected {
            remaining -= 1;
            if remaining == 0 {
                return Err(0x900 + index as u32);
            }
        }
    }
    io.fence();
    if matches(io, checks) {
        Ok(())
    } else {
        Err(0x940)
    }
}

#[inline]
pub fn matches(io: &mut impl Registers, checks: &[[u32; 3]]) -> bool {
    for &[address, mask, value] in checks {
        if io.read(address) & mask != value {
            return false;
        }
    }
    !checks.is_empty()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::Model;
    #[test]
    fn retained_backup_and_read_only_conflicts() {
        for a in [0x40021020, 0x40023870, 0x40021090, 0x58024470] {
            let pwr = backup(a).unwrap();
            let mut io = Model::default();
            let steps = [[a, 5, 5, 5, 5], [a, 0x8300, 0x8100, 0x8300, 0x8100]];
            let checks = [[a, 0x8305, 0x8105]];
            for old in [0x8200, 0x0200, 0x10000, 1, 3] {
                io.map.insert(a, old);
                assert!(start(&mut io, &steps, &checks).is_err());
                assert!(io.trace.is_empty());
            }
            io.map.insert(a, 1 << 11);
            io.map.insert(pwr, 17);
            start(&mut io, &steps, &checks).unwrap();
            assert_eq!(io.map[&a], 0x8905);
            assert_eq!(io.map[&pwr], 17);
            assert!(io
                .trace
                .iter()
                .all(|&(reg, value)| reg != a || value & 0x10000 == 0));
            io.trace.clear();
            start(&mut io, &steps, &checks).unwrap();
            assert!(io.trace.is_empty());
            io.map.insert(a, 0);
            io.map.insert(pwr, 17 | 256);
            start(&mut io, &steps, &checks).unwrap();
            assert_eq!(io.map[&pwr], 17 | 256);
            assert!(io.trace.iter().all(|(reg, _)| *reg == a));
        }
    }

    #[test]
    fn lock_then_switch_and_detect_drift() {
        let mut io = Model::default();
        io.map.insert(4, 0x100);
        io.sequence.insert(8, [0, 0, 2].into());
        io.map.insert(8, 2);
        let steps = [[8, 0, 0, 2, 2], [4, 3, 2, 3, 2]];
        let checks = [[8, 2, 2], [4, 3, 2]];
        start(&mut io, &steps, &checks).unwrap();
        assert_eq!(io.map[&4], 0x102);
        io.map.insert(8, 0);
        assert!(!matches(&mut io, &checks));
        assert_eq!(start(&mut io, &steps, &checks), Err(0x900));
        assert_eq!(io.writes, 1);
        assert!(!matches(&mut io, &[]));
    }
}
