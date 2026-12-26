//! STM32 Cortex-M0+ PMSAv6 (PM0223). A region is at least 256 B.
//! Use one whole region for the guard. No disabled subregions or TEX.
//! The supported parts have no data cache. C/B=1/0 selects Normal memory.
use ss_core::{Region, Ss, SsResult};

const XN: u32 = 1 << 28;
const NORMAL: u32 = 1 << 17;
pub const GUARD_BYTES: u32 = 256;
const fn valid(r: Region) -> bool {
    r.valid() && r.size >= GUARD_BYTES && r.size.is_power_of_two() && r.base & (r.size - 1) == 0
}
const fn rasr(size: u32, access: u32) -> u32 {
    access | NORMAL | ((size.trailing_zeros() - 1) << 1) | 1
}

/// RBAR and RASR for slots 0 (RO), 1 (RW XN), 2 (privileged RW XN).
pub const fn encode(code: Region, data: Region, guard: u32) -> Ss<[u32; 6]> {
    if !valid(code)
        || !valid(data)
        || code.overlaps(data)
        || guard & (GUARD_BYTES - 1) != 0
        || guard <= data.base
        || !data.contains(guard, 512)
    {
        return Err(SsResult::Invalid);
    }
    Ok([
        code.base,
        rasr(code.size, 6 << 24),
        data.base,
        rasr(data.size, XN | (3 << 24)),
        guard,
        rasr(GUARD_BYTES, XN | (1 << 24)),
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

    fn lookup(map: [u32; 6], address: u32) -> Option<u32> {
        for pair in map.chunks_exact(2).rev() {
            let attr = pair[1];
            assert_eq!(attr & 0xe0fc_ffc0, 0);
            assert_eq!((attr >> 16) & 3, 2);
            let bytes = 2u32 << ((attr >> 1) & 31);
            assert!(bytes >= 256 && pair[0] % bytes == 0);
            if address.wrapping_sub(pair[0]) < bytes {
                return Some(attr >> 24);
            }
        }
        None
    }
    #[test]
    fn every_aligned_guard_shadows_one_complete_region() {
        for shift in (256..=4096 - 512).step_by(256) {
            let guard = RAM.base + shift;
            let table = encode(ROM, RAM, guard).unwrap();
            assert_eq!(lookup(table, ROM.base), Some(6));
            assert_eq!(lookup(table, ROM.base + 4095), Some(6));
            assert_eq!(lookup(table, ROM.base + 4096), None);
            assert_eq!(lookup(table, RAM.base - 1), None);
            assert_eq!(lookup(table, RAM.base + 4096), None);
            assert_eq!(lookup(table, 0x4000_0000), None);
            for offset in 0..4096 {
                let expected = if (shift..shift + 256).contains(&offset) {
                    0x11
                } else {
                    0x13
                };
                assert_eq!(lookup(table, RAM.base + offset), Some(expected));
            }
        }
    }

    #[test]
    fn reject_short_stacks_misalignment_and_aliases() {
        for code in [
            RAM,
            Region { base: 0, size: 128 },
            Region {
                base: 32,
                size: 256,
            },
            Region { base: 0, size: 768 },
            Region {
                base: u32::MAX - 127,
                size: 256,
            },
        ] {
            assert!(encode(code, RAM, RAM.base + 256).is_err());
        }
        for bad in [u32::MAX, RAM.base, RAM.base + 32, RAM.base + 4096 - 256] {
            assert!(encode(ROM, RAM, bad).is_err());
        }
    }
}
