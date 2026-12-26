//! Armv8-M mainline, one security domain. No access to live registers.
//! Each pair is RBAR/RLAR, 32-byte granularity, MAIR index 0. PMSAv8
//! forbids overlapping enabled regions, so split RAM around the guard.
use ss_core::{Region, Ss, SsResult};

pub const MAIR: u32 = 0x44; // Normal, inner/outer non-cacheable.
pub const SLOTS: u32 = 4;
const CODE: u32 = 0b110; // AP=11: privileged/user RO, executable
const DATA: u32 = 0b011; // AP=01: privileged/user RW, XN
const GUARD: u32 = 0b001; // AP=00: privileged RW, XN

const fn limit(last: u32) -> u32 {
    (last & !31) | 1
}

/// Encoding is evaluated at link-input generation (a Rust const initializer).
/// Layout, application membership and stack ordering are checked separately
/// before the first user dispatch. Keep all nonempty spans exact.
pub const fn encode(code: Region, data: Region, guard: u32) -> Ss<[u32; 8]> {
    if !code.valid()
        || !data.valid()
        || (code.base | code.size | data.base | data.size | guard) & 31 != 0
        || code.overlaps(data)
        || guard <= data.base
        || !data.contains(guard, 64)
    {
        return Err(SsResult::Invalid);
    }
    Ok([
        code.base | CODE,
        limit(code.base + (code.size - 1)),
        data.base | DATA,
        limit(guard - 1),
        guard | GUARD,
        limit(guard),
        (guard + 32) | DATA,
        limit(data.base + (data.size - 1)),
    ])
}

#[cfg(test)]
mod tests {
    use super::*;
    const ROM: Region = Region {
        base: 0x0801_0000,
        size: 4096,
    };
    const RAM: Region = Region {
        base: 0x2000_4000,
        size: 4096,
    };

    fn permission(row: [u32; 8], addr: u32) -> Option<u32> {
        let mut seen = None;
        for pair in row.chunks_exact(2) {
            assert_eq!(pair[1] & 31, 1);
            let range = (pair[0] & !31)..=(pair[1] | 31);
            assert!(!range.is_empty());
            if range.contains(&addr) {
                assert!(seen.is_none(), "overlapping regions");
                seen = Some(pair[0] & 31);
            }
        }
        seen
    }

    #[test]
    fn all_guard_offsets_preserve_permissions_and_privileged_background() {
        for g in (RAM.base + 32..=RAM.base + RAM.size - 64).step_by(32) {
            let row = encode(ROM, RAM, g).unwrap();
            for r in [ROM, RAM] {
                assert_eq!(permission(row, r.base - 1), None);
                assert_eq!(permission(row, r.base + r.size), None);
                for addr in (r.base..r.base + r.size).step_by(32) {
                    let ap = if r == ROM {
                        6
                    } else if addr == g {
                        1
                    } else {
                        3
                    };
                    assert_eq!(permission(row, addr), Some(ap));
                    assert_eq!(permission(row, addr + 31), Some(ap));
                }
            }
            assert_eq!(permission(row, 0x4000_0000), None);
        }
    }

    #[test]
    fn reject_aliases_holes_misalignment_and_wrap() {
        for g in [RAM.base, RAM.base + 33, RAM.base + RAM.size - 32, u32::MAX] {
            assert!(encode(ROM, RAM, g).is_err());
        }
        for code in [
            RAM,
            Region {
                base: RAM.base - 32,
                size: 64,
            },
            Region {
                base: 0xffff_ffe0,
                size: 64,
            },
            Region { base: 1, size: 64 },
            Region { base: 0, size: 33 },
            Region::default(),
        ] {
            assert!(encode(code, RAM, RAM.base + 32).is_err());
        }
        let top = Region {
            base: 0xffff_f000,
            size: 4096,
        };
        let row = encode(ROM, top, 0xffff_ffc0).unwrap();
        assert_eq!(permission(row, u32::MAX), Some(3));
    }
}
