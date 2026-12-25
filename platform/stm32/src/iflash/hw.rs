//! Internal data-flash IP. Normal program/erase only. Do not configure
//! option bytes, a mass erase, write protection or the boot mapping.
use super::*;
pub const F103: u8 = 1;
pub const F407: u8 = 2;
pub const G474: u8 = 3;
pub const H743: u8 = 4;
const ART_CACHE: u32 = (1 << 9) | (1 << 10);
const RESET_CACHE: u32 = ART_CACHE << 2;

impl<const IP: u8> Region<'_, IP> {
    fn base(&self) -> u32 {
        match IP {
            F407 => 0x4002_3c00,
            H743 => 0x5200_2000 + 0x100 * self.0[4],
            _ => 0x4002_2000,
        }
    }
    fn cr(&self) -> u32 {
        self.base()
            + match IP {
                G474 => 20,
                H743 => 12,
                _ => 16,
            }
    }
    fn sr(&self) -> u32 {
        self.base()
            + match IP {
                G474 | H743 => 16,
                _ => 12,
            }
    }
    fn lock() -> u32 {
        match IP {
            F103 => 1 << 7,
            H743 => 1,
            _ => 1 << 31,
        }
    }
    // On G4 LOCK and OPTLOCK share CR. Require OPTLOCK already set,
    // and keep this independent bit set in every controller write.
    fn keep() -> u32 {
        if IP == G474 {
            1 << 30
        } else {
            0
        }
    }
    fn closed() -> u32 {
        Self::lock() | Self::keep()
    }
    fn busy_mask() -> u32 {
        match IP {
            F103 => 1,
            H743 => 15,
            _ => 1 << 16,
        }
    }
    fn errors() -> u32 {
        match IP {
            F103 => (1 << 2) | (1 << 4),
            F407 => 0xf2,
            G474 => 0xc3fa,
            H743 => 0x17ee_0000,
            _ => u32::MAX,
        }
    }
    fn eop() -> u32 {
        match IP {
            F103 => 1 << 5,
            H743 => 1 << 16,
            _ => 1,
        }
    }
    fn clear(&self, io: &mut impl Registers, status: u32) {
        let flags = status & (Self::eop() | Self::errors());
        if flags != 0 {
            io.write(self.sr() + if IP == H743 { 4 } else { 0 }, flags);
            io.fence();
        }
    }
    fn mapped(&self, io: &mut impl FlashIo) -> bool {
        let (addr, max) = match IP {
            F103 => (0x1fff_f7e0, 128),
            F407 => (0x1fff_7a22, 1024),
            G474 => (0x1fff_75e0, 512),
            H743 => (0x1ff1_e880, 2048),
            _ => return false,
        };
        let actual = u32::from(io.read_half(addr));
        if actual < self.0[5] / 1024 || actual > max {
            return false;
        }
        match IP {
            F103 => io.read(0x4002_1000) & 3 == 3,
            G474 => {
                const APB2: u32 = 0x4002_1060;
                if io.read(self.base() + 32) & (1 << 22) == 0 {
                    return false;
                }
                let enable = io.read(APB2) & 1;
                if enable == 0 {
                    io.update(APB2, 0, 1);
                    io.fence();
                }
                let normal = io.read(APB2) & 1 == 1 && io.read(0x4001_0000) & (1 << 8) == 0;
                if enable == 0 {
                    io.update(APB2, 1, 0);
                    io.fence();
                }
                normal
            }
            H743 => {
                (io.read(0x5200_2018) | io.read(0x5200_201c)) & (1 << 31) == 0
                    && io.read(0xe000_ed14) & (1 << 16) == 0
            }
            _ => true,
        }
    }
    /// Do not clear an unexplained fault or interrupt left by another user.
    pub(super) fn idle(&self, io: &mut impl FlashIo) -> Ss {
        if !self.mapped(io) {
            return Err(SsResult::Unsupported);
        }
        let sr = io.read(self.sr());
        if sr & Self::busy_mask() != 0 {
            return Err(SsResult::Busy);
        }
        let width = match IP {
            F407 => 3 << 8,
            H743 => 3 << 4,
            _ => 0,
        };
        if io.read(self.cr()) & !width != Self::closed() {
            return Err(SsResult::State);
        }
        if sr & Self::errors() != 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    fn art(&self, io: &mut impl Registers, restore: Option<u32>) -> u32 {
        if !matches!(IP, F407 | G474) {
            return 0;
        }
        let acr = self.base();
        let cache = io.read(acr) & ART_CACHE;
        if cache != 0 {
            io.update(acr, ART_CACHE, 0);
            io.fence();
        }
        // No data from the target can be consumed by a concurrent caller.
        // Reset only while disabled; preserve latency and prefetch settings.
        if let Some(saved) = restore {
            io.update(acr, 0, RESET_CACHE);
            io.fence();
            io.update(acr, RESET_CACHE, saved);
            io.fence();
        }
        cache
    }
    pub(super) fn open(&self, io: &mut impl Registers) -> Ss<u32> {
        self.clear(io, Self::eop());
        let keys = self.base() + if IP == G474 { 8 } else { 4 };
        io.write(keys, 0x4567_0123);
        io.write(keys, 0xcdef_89ab);
        io.fence();
        if io.read(self.cr()) & Self::lock() != 0 {
            return Err(SsResult::Denied);
        }
        let cache = self.art(io, None);
        if matches!(IP, F407 | G474) && io.read(self.base()) & (ART_CACHE | RESET_CACHE) != 0 {
            io.write(self.cr(), Self::closed());
            self.art(io, Some(cache));
            return Err(SsResult::Io);
        }
        Ok(cache)
    }
    pub(super) fn erase(&self, io: &mut impl Registers, address: u32) {
        let offset = address - BASE;
        let bank = self.0[4];
        let (mode, start) = match IP {
            F103 => (2, 1 << 6),
            F407 => {
                let sector = match offset {
                    0..=0xffff => offset >> 14,
                    0x10000..=0x1ffff => 4,
                    _ => 4 + (offset >> 17),
                };
                (2 | (sector << 3) | (2 << 8), 1 << 16)
            }
            G474 => (2 | (((offset >> 11) & 127) << 3) | (bank << 11), 1 << 16),
            H743 => (4 | (((offset >> 17) & 7) << 8) | (2 << 4), 1 << 7),
            _ => return,
        };
        io.write(self.cr(), Self::keep() | mode);
        if IP == F103 {
            io.write(self.base() + 20, address);
        }
        io.write(self.cr(), Self::keep() | mode | start);
        io.fence();
    }
    pub(super) fn program(&self, io: &mut impl FlashIo, address: u32, data: &[u32; 8]) {
        let mode = match IP {
            F407 => 1 | (2 << 8),
            H743 => 2 | (2 << 4),
            _ => 1,
        };
        io.write(self.cr(), Self::keep() | mode);
        io.fence();
        match IP {
            F103 => io.write_half(address, data[0] as u16),
            F407 => io.write(address, data[0]),
            G474 => {
                io.write(address, data[0]);
                io.instruction_barrier();
                io.write(address + 4, data[1]);
            }
            H743 => {
                for (idx, &word) in data.iter().enumerate() {
                    io.write(address + idx as u32 * 4, word);
                }
            }
            _ => {}
        }
        io.fence();
    }
    /// No spinning and no control-register updates in the busy state.
    pub(super) fn finish(&self, io: &mut impl Registers, cache: u32) -> Ss {
        let status = io.read(self.sr());
        if status & Self::busy_mask() != 0 {
            return Err(SsResult::WouldBlock);
        }
        io.write(self.cr(), Self::keep());
        io.write(self.cr(), Self::closed());
        io.fence();
        self.art(io, Some(cache));
        self.clear(io, status);
        if status & Self::errors() != 0
            || io.read(self.cr()) != Self::closed()
            || matches!(IP, F407 | G474)
                && io.read(self.base()) & (ART_CACHE | RESET_CACHE) != cache
        {
            return Err(SsResult::Io);
        }
        Ok(())
    }
}
