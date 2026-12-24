//! One trigger accumulates a complete regular conversion. Each rank still
//! occupies one halfword. No extra words in the 40-byte route or DMA buffer.
use crate::silicon::Ip;

pub const ENABLED: u32 = 1 << 31;

/// Return only channels. Descriptor metadata must never reach PCSEL, SQR
/// length, an application grant or a DMA byte count.
pub fn channels(ip: Ip, words: &[u32; 6]) -> u32 {
    if words[5] & ENABLED == 0 {
        words[1]
    } else {
        words[1] & if ip == Ip::AdcH7 { 0xfffff } else { 0x7fffff }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Accumulation {
    pub ratio: u32,
    pub shift: u32,
}

impl Accumulation {
    /// Guard even a rounded sum at full scale. Never silently truncate a
    /// wider hardware result when using the common 16-bit C/Rust contract.
    pub fn fits(self, h7: bool, bits: u32) -> bool {
        (6..=16).contains(&bits)
            && if h7 {
                (2..=1024).contains(&self.ratio) && self.shift <= 11
            } else {
                (2..=256).contains(&self.ratio) && self.ratio.is_power_of_two() && self.shift <= 8
            }
            && ((1u32 << bits) - 1) * self.ratio <= (u16::MAX as u32) << self.shift
    }

    /// Word 5 bits 0..2 contain a redundant default sample code. Every
    /// actual sampling time, including implicit defaults, is in a rank byte.
    /// H7 uses two of those bits for the high bits of the right shift.
    pub fn try_pack(self, h7: bool, words: &mut [u32; 6]) -> bool {
        let mask = if h7 { 0xfffff } else { 0x7fffff };
        if words[1] & !mask != 0 || words[5] & ENABLED != 0 || !self.fits(h7, words[5] >> 6 & 31) {
            return false;
        }
        words[5] |= ENABLED;
        if h7 {
            words[1] |= ((self.ratio - 1) | (self.shift & 3) << 10) << 20;
            words[5] = (words[5] & !3) | (self.shift >> 2);
        } else {
            words[1] |= ((self.ratio.trailing_zeros() - 1) | self.shift << 3) << 23;
        }
        true
    }
}

/// Produce only documented CFGR2 bits. ROVSM and TROVS stay clear. The
/// compact IP shares this register with the clock and LFTRIG fields.
pub fn cfgr2(ip: Ip, words: &[u32; 6]) -> Option<u32> {
    if words[5] & ENABLED == 0 {
        return Some(0);
    }
    let h7 = ip == Ip::AdcH7;
    let (ratio, shift, encoded) = match ip {
        Ip::AdcH7 => {
            let raw = words[1] >> 20 & 1023;
            (raw + 1, (words[1] >> 30) | ((words[5] & 3) << 2), raw << 16)
        }
        Ip::AdcG4 | Ip::AdcCg => {
            let raw = words[1] >> 23 & 7;
            (2 << raw, words[1] >> 26, raw << 2)
        }
        _ => return None,
    };
    Accumulation { ratio, shift }
        .fits(h7, words[5] >> 6 & 31)
        .then_some(1 | encoded | shift << 5)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_ratio_shift_and_mask_for_every_supported_code() {
        for ip in [Ip::AdcCg, Ip::AdcG4, Ip::AdcH7] {
            let h7 = ip == Ip::AdcH7;
            let mask = if h7 { 0x81005 } else { 0x400005 };
            for bits in [6, 8, 10, 12, 14, 16] {
                for ratio in 2u32..=1024 {
                    for shift in 0..=11 {
                        let p = Accumulation { ratio, shift };
                        let limit = (1u64 << bits) - 1;
                        let result = (limit * u64::from(ratio)).div_ceil(1u64 << shift);
                        let valid = result <= 65535
                            && (h7 || ratio.is_power_of_two() && ratio <= 256 && shift <= 8);
                        assert_eq!(p.fits(h7, bits), valid);
                        if !valid {
                            continue;
                        }
                        let mut words = [0, mask, 0x89abcdef, 0, 0, bits << 6 | 0x7f00003f];
                        assert!(p.try_pack(h7, &mut words));
                        assert_eq!(channels(ip, &words), mask);
                        let raw = if h7 {
                            (ratio - 1) << 16
                        } else {
                            (ratio.ilog2() - 1) << 2
                        };
                        assert_eq!(cfgr2(ip, &words), Some(raw | (shift << 5) | 1));
                        assert_eq!(words[5] & 0x7fff_fffc, bits << 6 | 0x7f00003c);
                    }
                }
            }
        }
    }

    #[test]
    fn invalid_destination_or_encoding_is_rejected() {
        let mut words = [0, 5, 0, 0, 0, ENABLED | 12 << 6];
        assert_eq!(cfgr2(Ip::AdcF4, &words), None);
        assert_eq!(cfgr2(Ip::AdcH7, &words), None);
        words[1] |= 7 << 23;
        assert_eq!(cfgr2(Ip::AdcG4, &words), None);
        words[1] |= 1 << 31;
        assert_eq!(cfgr2(Ip::AdcCg, &words), None);
    }
}
