//! A static board plan in read-only Flash. Each step has a finite polling
//! budget; no fallback to a guessed frequency if an oscillator fails.
use super::Registers;

const POLLS: u32 = 250_000;

pub fn start(io: &mut impl Registers, steps: &[[u32; 5]], checks: &[[u32; 3]]) -> Result<(), u32> {
    for (index, &[address, mask, value, read, expected]) in steps.iter().enumerate() {
        if mask != 0 {
            io.update(address, mask, value);
            io.fence();
        }
        let mut remaining = POLLS;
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
