//! STM32C0/G0 CHSELR encoding shared by the host and the freestanding driver.
//! Each byte is channel[4:0] | sample_code[7:5]. Never silently sort ranks.
#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub enum SequenceError {
    Channel,
    Order,
    Sampling,
}

#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub struct CompactSequence {
    pub cfgr1: u32,
    pub chselr: u32,
    pub smpr: u32,
}

/// For a software scan call this once per rank. DMA needs the complete
/// acquisition to fit in hardware before arming a single request.
pub fn sequence(ranks: &[u8]) -> Result<CompactSequence, SequenceError> {
    if !(1..=16).contains(&ranks.len()) {
        return Err(SequenceError::Channel);
    }
    let mut channels = 0;
    let mut packed = 0;
    let mut programmable = ranks.len() <= 8;
    let mut descending = true;
    let mut ascending = true;
    let mut previous = 0;
    let a = ranks[0] >> 5;
    let mut b = a;
    let mut select = 0;
    for (i, &rank) in ranks.iter().enumerate() {
        let ch = rank & 31;
        let time = rank >> 5;
        if ch > 22 || channels & (1u32 << ch) != 0 {
            return Err(SequenceError::Channel);
        }
        channels |= 1u32 << ch;
        if i != 0 {
            ascending &= previous < ch;
            descending &= previous > ch;
        }
        previous = ch;
        programmable &= ch < 15;
        if programmable {
            packed |= u32::from(ch) << (4 * i);
        }
        if time != a {
            if a != b && time != b {
                return Err(SequenceError::Sampling);
            }
            b = time;
            select |= 1u32 << ch;
        }
    }
    // Only IN0..18 have a reviewed SMPSEL bit. For high channels
    // program both common times identically and leave reserved bits clear.
    if channels >= 1 << 19 && a != b {
        return Err(SequenceError::Sampling);
    }
    let (cfgr1, chselr) = if ascending || descending {
        (if ascending { 0 } else { 1 << 2 }, channels)
    } else if programmable {
        if ranks.len() < 8 {
            packed |= 15 << (4 * ranks.len());
        }
        (1 << 21, packed)
    } else {
        return Err(SequenceError::Order);
    };
    Ok(CompactSequence {
        cfgr1,
        chselr,
        smpr: u32::from(a | b << 4) | select << 8,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn configurable_order_end_marker_and_per_channel_samples() {
        let plan = sequence(&[4 | 32, 1 | 224, 2 | 32]).unwrap();
        assert_eq!(
            plan,
            CompactSequence {
                cfgr1: 1 << 21,
                chselr: 0xf214,
                smpr: 0x271
            }
        );
        assert_eq!(
            sequence(&[1, 0, 2, 3, 4, 5, 6, 14]).unwrap().chselr,
            0xe6543201
        );
        assert_eq!(
            sequence(&[1, 0, 2, 3, 4, 5, 6, 8, 9]),
            Err(SequenceError::Order)
        );
        assert_eq!(sequence(&[1, 15, 2]), Err(SequenceError::Order));
        assert_eq!(sequence(&[1, 34, 67]), Err(SequenceError::Sampling));
        assert_eq!(sequence(&[1, 33]), Err(SequenceError::Channel));
        assert_eq!(sequence(&[]), Err(SequenceError::Channel));
        assert_eq!(sequence(&[23]), Err(SequenceError::Channel));
    }
    #[test]
    fn bitmap_uses_scandir_and_leaves_reserved_sample_bits_untouched() {
        assert_eq!(
            sequence(&[22, 17, 1]).unwrap(),
            CompactSequence {
                cfgr1: 4,
                chselr: 0x420002,
                smpr: 0
            }
        );
        assert_eq!(sequence(&[1, 18 | 224]).unwrap().smpr, (1 << 26) | 0x70);
        assert_eq!(sequence(&[19 | 224, 22 | 224]).unwrap().smpr, 0x77);
        assert_eq!(sequence(&[18, 19 | 224]), Err(SequenceError::Sampling));
    }
}
