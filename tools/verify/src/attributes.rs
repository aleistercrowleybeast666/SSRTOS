//! File-level AEABI attributes of the GNU ARM images emitted by this SDK.
//! This deliberately recognizes one aeabi File scope. An unfamiliar layout
//! requires review before it can be admitted to the same verification path.
use super::{check, Result};
use ss_config::chip::Chip;
use std::collections::BTreeMap;

fn number(cursor: &mut &[u8]) -> Option<u32> {
    let mut value = 0u32;
    for shift in (0..=28).step_by(7) {
        let (&byte, rest) = cursor.split_first()?;
        *cursor = rest;
        if shift == 28 && byte > 15 {
            return None;
        }
        value |= u32::from(byte & 127) << shift;
        if byte & 128 == 0 {
            return Some(value);
        }
    }
    None
}

fn string(cursor: &mut &[u8]) -> Option<()> {
    let end = cursor.iter().position(|&b| b == 0)?;
    *cursor = cursor.get(end + 1..)?;
    Some(())
}

fn decode(data: &[u8]) -> Option<BTreeMap<u32, u32>> {
    if !(16..=65536).contains(&data.len())
        || data[0] != b'A'
        || &data[5..12] != b"aeabi\0\x01"
        || super::word(data, 1) as usize != data.len() - 1
        || super::word(data, 12) as usize != data.len() - 11
    {
        return None;
    }
    let mut fields = BTreeMap::new();
    let mut rest = &data[16..];
    while !rest.is_empty() {
        let key = number(&mut rest)?;
        let value = match key {
            0..=3 | 64 => return None, // no nested scopes or default overrides
            4 | 5 => {
                string(&mut rest)?;
                0
            }
            32 => {
                let v = number(&mut rest)?;
                string(&mut rest)?;
                v
            }
            k if k > 32 && k % 2 == 1 => {
                string(&mut rest)?;
                0
            }
            _ => number(&mut rest)?,
        };
        if fields.insert(key, value).is_some() {
            return None;
        }
    }
    Some(fields)
}

pub(super) fn verify(data: &[u8], chip: &Chip) -> Result<()> {
    let tags = decode(data).ok_or("SS430 unrecognized ARM attribute layout")?;
    let value = |n| tags.get(&n).copied().unwrap_or_default();
    let (cpu, thumb) = match chip.cpu {
        "cortex-m0" | "cortex-m0plus" | "cortex-m1" => (12, 1),
        "cortex-m3" => (10, 2),
        "cortex-m4" | "cortex-m7" => (13, 2),
        "cortex-m23" => (16, 3),
        "cortex-m33" | "cortex-m35p" => (17, 3),
        "cortex-m52" | "cortex-m55" | "cortex-m85" => (21, 3),
        _ => return Err("SS430 unknown ARM build profile".into()),
    };
    check(
        value(6) == cpu && value(7) == u32::from(b'M') && value(8) == 0 && value(9) == thumb,
        "ARM CPU profile or instruction set mismatch",
    )?;
    let fp = match chip.fpu {
        None => 0,
        Some("fpv4-sp-d16") => 6,
        Some("fpv5-d16" | "fpv5-sp-d16") => 8,
        _ => return Err("SS430 unknown ARM floating-point profile".into()),
    };
    check(
        value(10) == fp
            && value(28) == u32::from(fp != 0)
            && (chip.fpu == Some("fpv5-d16")
                || (fp == 0 && value(27) == 0)
                || (fp != 0 && value(27) == 1)),
        "ARM FP instructions or VFP argument convention mismatch",
    )?;
    check(
        value(12) == 0 && value(48) == 0,
        "unmodeled SIMD or MVE register state",
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn section(entries: &[u8]) -> Vec<u8> {
        let mut data = b"A\x00\x00\x00\x00aeabi\0\x01\x00\x00\x00\x00".to_vec();
        data.extend_from_slice(entries);
        let n = data.len() as u32;
        data[1..5].copy_from_slice(&(n - 1).to_le_bytes());
        data[12..16].copy_from_slice(&(n - 11).to_le_bytes());
        data
    }
    #[test]
    fn complete_unique_attributes_and_bounded_lengths() {
        let entries = [5, b'C', 0, 6, 13, 7, b'M', 9, 2, 10, 6, 27, 1, 28, 1, 48, 0];
        let data = section(&entries);
        let chip = ss_config::chip::profile("STM32F407VET6").unwrap();
        verify(&data, chip).unwrap();
        for n in 0..data.len() {
            assert!(verify(&data[..n], chip).is_err());
        }
        for index in [
            0,
            1,
            5,
            11,
            12,
            16 + 4,
            16 + 6,
            16 + 8,
            16 + 10,
            16 + 12,
            16 + 14,
            16 + 16,
        ] {
            let mut bad = data.clone();
            bad[index] ^= 1;
            assert!(verify(&bad, chip).is_err(), "{index}");
        }
        for bad in [
            &[5, 1][..],
            &[6, 1, 6, 1],
            &[6, 128],
            &[6, 255, 255, 255, 255, 16],
            &[32, 1, 1],
            &[64, 0],
        ] {
            assert!(decode(&section(bad)).is_none());
        }
    }
    #[test]
    fn scalar_and_vector_distinguished() {
        let chip = ss_config::chip::profile("QEMU_AN547").unwrap();
        let mut attrs = [6, 21, 7, b'M', 9, 3, 10, 8, 27, 1, 28, 1, 48, 0];
        verify(&section(&attrs), chip).unwrap();
        attrs[13] = 1;
        assert!(verify(&section(&attrs), chip).is_err());
    }
}
