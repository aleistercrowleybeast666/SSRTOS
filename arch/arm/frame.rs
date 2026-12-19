//! Checked ARMv7-M thread exception frames. No dereference is permitted before
//! the basic address range check, even for corrupted PSP values.
use ss_core::Region;

pub const BASIC: u32 = 0xffff_fffd;
pub const EXTENDED: u32 = 0xffff_ffed;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Layout {
    pub software: usize,
    pub hardware: usize,
}

impl Layout {
    pub const fn decode(exc: u32) -> Option<Self> {
        match exc {
            BASIC => Some(Self {
                software: 36,
                hardware: 32,
            }),
            EXTENDED => Some(Self {
                software: 100,
                hardware: 104,
            }),
            _ => None,
        }
    }

    /// The bottom 32 bytes are the stack guard. STKALIGN is enabled at boot.
    pub fn contains(self, low: usize, high: usize, psp: usize) -> bool {
        psp & 7 == 0
            && psp
                .checked_sub(self.software)
                .and_then(|start| start.checked_sub(low))
                .is_some_and(|n| n >= 32)
            && high.checked_sub(psp).is_some_and(|n| n >= self.hardware)
    }

    /// Called only after checking the frame address. The stacked xPSR alignment
    /// bit describes one padding word above the hardware frame.
    pub fn valid_thread(self, high: usize, psp: usize, xpsr: u32, pc: u32, code: Region) -> bool {
        let padding = ((xpsr >> 9) & 1) as usize * 4;
        xpsr & 0x0100_01ff == 0x0100_0000
            && pc & 1 == 0
            && code.contains(pc, 2)
            && high
                .checked_sub(psp)
                .is_some_and(|n| n >= self.hardware + padding)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const CODE: Region = Region {
        base: 0x0804_0000,
        size: 0x4000,
    };

    #[test]
    fn only_thread_mode_psp_frames_fit_above_guard() {
        for low in 0..=255 {
            let exc = 0xffff_ff00 | low;
            assert_eq!(
                Layout::decode(exc).is_some(),
                exc == BASIC || exc == EXTENDED
            );
        }
        assert_eq!(Layout::decode(0), None);
        for (exc, before, after) in [(BASIC, 36, 32), (EXTENDED, 100, 104)] {
            let l = Layout::decode(exc).unwrap();
            assert_eq!((l.software, l.hardware), (before, after));
            for psp in 0..=4096 {
                let ok = psp % 8 == 0 && psp >= 512 + 32 + before && psp + after <= 3072;
                assert_eq!(l.contains(512, 3072, psp), ok);
            }
            assert!(!l.contains(usize::MAX - 5, usize::MAX, 0));
            assert!(!l.contains(0, usize::MAX, usize::MAX - 7));
        }
    }

    #[test]
    fn alignment_thumb_mode_and_executable_range_checked() {
        let thumb = 1 << 24;
        let pc = CODE.base;
        for exc in [BASIC, EXTENDED] {
            let l = Layout::decode(exc).unwrap();
            let psp = 2048 - l.hardware;
            assert!(l.valid_thread(2048, psp, thumb, pc, CODE));
            assert!(!l.valid_thread(2048, psp, thumb | (1 << 9), pc, CODE));
            assert!(l.valid_thread(2048, psp - 8, thumb | (1 << 9), pc + CODE.size - 2, CODE));
            for bad in [pc - 2, pc + 1, pc + CODE.size, u32::MAX] {
                assert!(!l.valid_thread(2048, psp, thumb, bad, CODE));
            }
            for bad in [0, thumb | 1, thumb | 0x100, u32::MAX] {
                assert!(!l.valid_thread(2048, psp, bad, pc, CODE));
            }
        }
    }
}
