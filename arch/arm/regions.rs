//! Cortex-M MPU encoding. No register access in this module.
use ss_core::{Region, Ss, SsResult};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Access {
    Code,
    Data,
    Guard,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MpuRegion {
    pub base: u32,
    pub rasr: u32,
}
impl MpuRegion {
    /// Mirror the Cortex-M7 default Code (WT) and SRAM (WBWA) attributes.
    /// A privileged access with the MPU disabled must not switch cache type.
    pub fn encode_m7(region: Region, access: Access) -> Ss<Self> {
        let mut config = Self::encode(region, access)?;
        let last = region
            .base
            .checked_add(region.size - 1)
            .ok_or(SsResult::Invalid)?;
        let policy = match access {
            Access::Code if last < 0x2000_0000 => 1 << 17,
            Access::Data | Access::Guard if region.base >= 0x2000_0000 && last < 0x4000_0000 => {
                (1 << 19) | (1 << 17) | (1 << 16)
            }
            _ => return Err(SsResult::Invalid),
        };
        config.rasr = (config.rasr & !(0x3f << 16)) | policy;
        Ok(config)
    }
    /// ARMv7-M normal, non-cacheable memory. The guard is privileged RW only.
    pub fn encode(region: Region, access: Access) -> Ss<Self> {
        if !region.valid()
            || region.size < 32
            || !region.size.is_power_of_two()
            || region.base & (region.size - 1) != 0
        {
            return Err(SsResult::Invalid);
        }
        let attributes = match access {
            Access::Code => 6 << 24,
            Access::Data => (1 << 28) | (3 << 24),
            Access::Guard => (1 << 28) | (1 << 24),
        };
        let size = (region.size.trailing_zeros() - 1) << 1;
        Ok(Self {
            base: region.base,
            rasr: attributes | (1 << 19) | size | 1,
        })
    }
}

/// RASR words are computed on the boot path only. RBAR comes from the
/// independently checked REGIONS and STACK_BASE tables on every dispatch.
#[derive(Clone, Copy)]
pub struct Attributes {
    pub code: u32,
    pub data: u32,
    pub guard: u32,
}

impl Attributes {
    pub const EMPTY: Self = Self {
        code: 0,
        data: 0,
        guard: 0,
    };

    pub fn prepare(code: Region, data: Region, m7: bool) -> Ss<Self> {
        let encode = |r, a| {
            if m7 {
                MpuRegion::encode_m7(r, a)
            } else {
                MpuRegion::encode(r, a)
            }
        };
        let code_slot = encode(code, Access::Code)?;
        let data_slot = encode(data, Access::Data)?;
        if code.overlaps(data) {
            return Err(SsResult::Invalid);
        }
        let guard = encode(
            Region {
                base: data.base,
                size: 32,
            },
            Access::Guard,
        )?;
        Ok(Self {
            code: code_slot.rasr,
            data: data_slot.rasr,
            guard: guard.rasr,
        })
    }

    /// Each active thread guard must fit its owner's RAM and must encode
    /// identically to that application's template, also for M7 cache policy.
    pub fn check_guard(&self, data: Region, base: u32, m7: bool) -> Ss {
        let range = Region { base, size: 32 };
        let slot = if m7 {
            MpuRegion::encode_m7(range, Access::Guard)
        } else {
            MpuRegion::encode(range, Access::Guard)
        }?;
        if !data.contains(base, 32) || self.guard != slot.rasr {
            return Err(SsResult::Invalid);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn m7_access_controls_survive_cache_attribute_selection() {
        for (base, access, attributes) in [
            (0x08000000, Access::Code, 2),
            (0x24000000, Access::Data, 11),
            (0x24000000, Access::Guard, 11),
        ] {
            let region = Region { base, size: 4096 };
            let base_spec = MpuRegion::encode(region, access).unwrap();
            let cached = MpuRegion::encode_m7(region, access).unwrap();
            assert_eq!((cached.rasr >> 16) & 63, attributes);
            assert_eq!((base_spec.rasr ^ cached.rasr) & !(63 << 16), 0);
            assert!(MpuRegion::encode_m7(
                Region {
                    base: 0x40000000,
                    size: 32
                },
                access
            )
            .is_err());
        }
    }
    #[test]
    fn region_size_alignment_and_xn() {
        let r = Region {
            base: 0x2000_0000,
            size: 0x4000,
        };
        let guard = MpuRegion::encode(r, Access::Guard).unwrap();
        assert_eq!(guard.rasr >> 24, 17);
        assert_eq!(MpuRegion::encode(r, Access::Data).unwrap().rasr >> 24, 19);
        assert_eq!(MpuRegion::encode(r, Access::Code).unwrap().rasr >> 24, 6);
        for (base, size) in [(0, 16), (0x2000_1000, 0x4000), (0x2000_0000, 3072)] {
            assert_eq!(
                MpuRegion::encode(Region { base, size }, Access::Data),
                Err(SsResult::Invalid)
            );
        }
    }

    #[test]
    fn boot_attributes_match_every_runtime_range() {
        for m7 in [false, true] {
            for log_size in 5..=19 {
                let size = 1_u32 << log_size;
                let code = Region {
                    base: 0x0800_0000,
                    size,
                };
                let data = Region {
                    base: if m7 { 0x2400_0000 } else { 0x2000_0000 },
                    size,
                };
                let attrs = Attributes::prepare(code, data, m7).unwrap();
                let encode = if m7 {
                    MpuRegion::encode_m7
                } else {
                    MpuRegion::encode
                };
                assert_eq!(attrs.code, encode(code, Access::Code).unwrap().rasr);
                assert_eq!(attrs.data, encode(data, Access::Data).unwrap().rasr);
                for offset in [0, size - 32] {
                    let base = data.base + offset;
                    attrs.check_guard(data, base, m7).unwrap();
                    assert_eq!(
                        attrs.guard,
                        encode(Region { base, size: 32 }, Access::Guard)
                            .unwrap()
                            .rasr
                    );
                }
                for bad in [data.base - 32, data.base + 1, data.base + size, 0xffff_fff0] {
                    assert!(attrs.check_guard(data, bad, m7).is_err());
                }
                assert!(Attributes::prepare(code, code, m7).is_err());
                assert!(Attributes::prepare(
                    Region {
                        base: code.base + 8,
                        size
                    },
                    data,
                    m7
                )
                .is_err());
                assert!(Attributes::prepare(
                    code,
                    Region {
                        base: data.base + 8,
                        size
                    },
                    m7
                )
                .is_err());
            }
        }
    }
}
