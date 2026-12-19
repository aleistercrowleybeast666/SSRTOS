//! Address, capability and DMA checks. No MMIO in the policy layer.
use ss_core::{Id, Region, Ss, SsResult};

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
#[derive(Debug, Clone, Copy)]
#[repr(C)]
pub struct Capability {
    pub owner: Id,
    pub device: Id,
    pub rights: u8,
    pub first: u32,
    pub last: u32,
    pub exclusive: bool,
}
pub const READ: u8 = 1;
pub const WRITE: u8 = 2;
pub const CONFIGURE: u8 = 4;
pub const MANAGE: u8 = 8;
pub const RESET: u8 = 16;
pub const DMA: u8 = 32;
impl Capability {
    pub fn check(&self, caller: Id, device: Id, rights: u8, first: u32, last: u32) -> Ss {
        if rights == 0 || first > last || rights & !63 != 0 {
            return Err(SsResult::Invalid);
        }
        if self.device != device
            || self.owner != caller
            || self.rights & rights != rights
            || first < self.first
            || last > self.last
            || (!self.exclusive && rights & (CONFIGURE | MANAGE | RESET) != 0)
        {
            return Err(SsResult::Denied);
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Copy)]
pub struct DmaRequest {
    pub owner: Id,
    pub device: Id,
    pub endpoint: u32,
    pub address: u32,
    pub length: u32,
    pub device_writes_memory: bool,
}
#[derive(Debug, Clone, Copy)]
pub struct DmaWindow {
    pub private: Region,
    pub reachable: Region,
    pub cache_line: u32,
    pub coherent: bool,
}
impl DmaWindow {
    pub fn check(&self, cap: &Capability, r: DmaRequest) -> Ss {
        cap.check(
            r.owner,
            r.device,
            DMA | if r.device_writes_memory { READ } else { WRITE },
            r.endpoint,
            r.endpoint,
        )?;
        if !(self.private.contains(r.address, r.length)
            && self.reachable.contains(r.address, r.length))
        {
            return Err(SsResult::Denied);
        }
        if !self.coherent
            && (!self.cache_line.is_power_of_two()
                || !r.address.is_multiple_of(self.cache_line)
                || !r.length.is_multiple_of(self.cache_line))
        {
            return Err(SsResult::Invalid);
        }
        Ok(())
    }
}
/// Reservations are not removed on timeout until hardware is confirmed idle.
pub struct DmaLeases<const N: usize> {
    active: [Option<DmaRequest>; N],
}
impl<const N: usize> DmaLeases<N> {
    pub const fn new() -> Self {
        Self { active: [None; N] }
    }
    pub fn start(
        &mut self,
        stream: usize,
        policy: &DmaWindow,
        cap: &Capability,
        r: DmaRequest,
    ) -> Ss {
        policy.check(cap, r)?;
        let region = Region {
            base: r.address,
            size: r.length,
        };
        if self.active.iter().flatten().any(|x| {
            region.overlaps(Region {
                base: x.address,
                size: x.length,
            })
        }) {
            return Err(SsResult::Busy);
        }
        let slot = self.active.get_mut(stream).ok_or(SsResult::Invalid)?;
        if slot.is_some() {
            return Err(SsResult::Busy);
        }
        *slot = Some(r);
        Ok(())
    }
    pub fn finish(&mut self, stream: usize, owner: Id, hardware_idle: bool) -> Ss {
        let slot = self.active.get_mut(stream).ok_or(SsResult::Invalid)?;
        if slot.ok_or(SsResult::State)?.owner != owner {
            return Err(SsResult::Denied);
        }
        if !hardware_idle {
            return Err(SsResult::Busy);
        }
        *slot = None;
        Ok(())
    }
    pub fn busy(&self, owner: Id) -> bool {
        self.active.iter().flatten().any(|r| r.owner == owner)
    }
}
impl<const N: usize> Default for DmaLeases<N> {
    fn default() -> Self {
        Self::new()
    }
}

#[repr(C)]
#[derive(Default, Debug, Clone, Copy)]
pub struct Fault {
    pub kind: u32,
    pub app: u32,
    pub thread: u32,
    pub generation: u32,
    pub tick: u32,
    pub pc: u32,
    pub sp: u32,
    pub status: u32,
    pub address: u32,
    pub exception_return: u32,
}
pub struct FaultLog<const N: usize> {
    slots: [Option<Fault>; N],
    next: usize,
}
impl<const N: usize> FaultLog<N> {
    pub const fn new() -> Self {
        assert!(N > 0);
        Self {
            slots: [None; N],
            next: 0,
        }
    }
    pub fn push(&mut self, record: Fault) {
        self.slots[self.next] = Some(record);
        self.next = (self.next + 1) % N;
    }
    pub fn get(&self, age: usize) -> Ss<Fault> {
        if age >= N {
            return Err(SsResult::Invalid);
        }
        self.slots[(self.next + N - 1 - age) % N].ok_or(SsResult::Empty)
    }
}
impl<const N: usize> Default for FaultLog<N> {
    fn default() -> Self {
        Self::new()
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
}
