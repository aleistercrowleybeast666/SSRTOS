use super::{check, Result};

/// Check the exact programmed byte set. Gaps in sparse HEX files are *not*
/// treated as programmed zeroes. Also check every record checksum, entry
/// point, terminal record, address progression and overlapping writes.
pub(super) fn verify(
    text: &str,
    base: u32,
    expected: &[u8],
    present: &[bool],
    entry: u32,
) -> Result<()> {
    let mut upper = 0u32;
    let mut seen = vec![false; expected.len()];
    let mut ended = false;
    let mut start = false;
    for line in text.lines() {
        check(
            !ended
                && line.is_ascii()
                && line.starts_with(':')
                && (11..=521).contains(&line.len())
                && line.len() % 2 == 1,
            "invalid HEX record",
        )?;
        let raw = (1..line.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(&line[i..i + 2], 16))
            .collect::<std::result::Result<Vec<_>, _>>()?;
        check(
            raw.len() == raw[0] as usize + 5
                && raw.iter().copied().fold(0u8, u8::wrapping_add) == 0,
            "HEX length or checksum mismatch",
        )?;
        let local = u16::from_be_bytes([raw[1], raw[2]]);
        let data = &raw[4..raw.len() - 1];
        match raw[3] {
            0 => {
                let offset = upper
                    .checked_add(u32::from(local))
                    .and_then(|v| v.checked_sub(base))
                    .ok_or("HEX address out of flash")? as usize;
                let end = offset
                    .checked_add(data.len())
                    .ok_or("HEX length overflow")?;
                check(
                    !data.is_empty() && expected.get(offset..end) == Some(data),
                    "HEX differs from ELF",
                )?;
                for index in offset..end {
                    check(
                        present[index] && !seen[index],
                        "HEX duplicate or extra byte",
                    )?;
                    seen[index] = true;
                }
            }
            1 if local == 0 && data.is_empty() => ended = true,
            2 | 4 if local == 0 && data.len() == 2 => {
                upper = u32::from(u16::from_be_bytes([data[0], data[1]]))
                    << if raw[3] == 4 { 16 } else { 4 };
            }
            3 if local == 0 && data.len() == 4 => {
                let cs = u32::from(u16::from_be_bytes([data[0], data[1]]));
                let ip = u32::from(u16::from_be_bytes([data[2], data[3]]));
                check(
                    !start && (cs << 4) + ip == entry,
                    "bad HEX segment entry address",
                )?;
                start = true;
            }
            5 if local == 0 && data.len() == 4 => {
                check(
                    !start && u32::from_be_bytes(data.try_into()?) == entry,
                    "bad HEX entry address",
                )?;
                start = true;
            }
            _ => return Err("unknown HEX record type".into()),
        }
    }
    check(ended && start && seen == present, "incomplete HEX image")
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn accepts_segment_entry_only_when_it_agrees_with_the_elf() {
        let text = ":0100000000FF\n:0400000300010001F7\n:00000001FF\n";
        verify(text, 0, &[0], &[true], 17).unwrap();
        assert!(verify(text, 0, &[0], &[true], 1).is_err());
        let two = text.replace(":00000001FF", ":0400000500000011E6\n:00000001FF");
        assert!(verify(&two, 0, &[0], &[true], 17).is_err());
    }

    #[test]
    fn validates_programmed_zeroes_record_termination_and_duplicate_data() {
        let good = ":020000040800F2\n:0100000000FF\n:0400000508000001EE\n:00000001FF\n";
        let valid = |s: &str| verify(s, 0x08000000, &[0], &[true], 0x08000001);
        valid(good).unwrap();
        assert!(valid(&good.replace("00FF", "00FE")).is_err());
        assert!(valid(&good.replace(":0100000000FF\n", "")).is_err());
        assert!(valid(&good.replace(":0100000000FF", ":0100000000FF\n:0100000000FF")).is_err());
        assert!(valid(&good.replace(":00000001FF", "")).is_err());
    }
}
