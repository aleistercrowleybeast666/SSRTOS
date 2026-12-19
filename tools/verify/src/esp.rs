//! Independent check of the ROM-loaded two-segment ESP image. Addresses in
//! ELF/HEX are RAM addresses. The BIN contains headers and is stored at 0.
use super::*;
use std::ops::Range;

pub(super) fn inspect(
    image: &Image,
    bytes: &[u8],
    chip_id: u8,
    code: Range<u32>,
    data: Range<u32>,
) -> Result<u32> {
    check(
        bytes.len() >= 80 && bytes.len() <= 2 * 1024 * 1024 && image.spans.len() == 2,
        "ESP image size or load count",
    )?;
    // SPI mode DIO, 40 MHz, 2 MiB, no pin override, revisions 0..65535.
    check(
        bytes[..4] == [0xe9, 2, 2, 0x10]
            && word(bytes, 4) == image.entry
            && bytes[8..24]
                == [
                    0xee, 0, 0, 0, chip_id, 0, 0, 0, 0, 0xff, 0xff, 0, 0, 0, 0, 1,
                ],
        "ESP ROM header differs",
    )?;
    let mut pos = 24;
    let mut checksum = 0xef;
    let mut iram = 0;
    // esptool emits RAM segments in ascending order. Require exactly the
    // two non-overlapping banks selected by this port.
    for (bank, flags) in [(&data, 6), (&code, 5)] {
        let header = bytes.get(pos..pos + 8).ok_or("short ESP segment header")?;
        let start = word(header, 0);
        let length = word(header, 4);
        check(
            start == bank.start
                && length > 0
                && length.is_multiple_of(4)
                && length <= bank.end - bank.start,
            "ESP segment address or length",
        )?;
        let segment = image
            .spans
            .iter()
            .find(|r| r["vma"] == start)
            .ok_or("ESP segment absent in ELF")?;
        check(
            segment["flags"] == flags && segment["lma"] == start && segment["file_bytes"] == length,
            "ESP ROM load differs from ELF",
        )?;
        if flags == 5 {
            iram = length;
        }
        pos += 8;
        let end = pos + length as usize;
        let offset = (start - data.start) as usize;
        let payload = bytes.get(pos..end).ok_or("short ESP segment")?;
        check(
            image.expected.get(offset..offset + length as usize) == Some(payload),
            "ESP ROM payload differs from ELF",
        )?;
        checksum = payload.iter().fold(checksum, |x, b| x ^ b);
        pos = end;
    }
    let digest_at = (pos + 1).next_multiple_of(16);
    check(
        bytes.len() == digest_at + 32
            && bytes[pos..digest_at - 1].iter().all(|b| *b == 0)
            && bytes[digest_at - 1] == checksum
            && bytes[digest_at..] == Sha256::digest(&bytes[..digest_at])[..],
        "ESP ROM padding, checksum or SHA256",
    )?;
    Ok(iram)
}

pub(super) fn c3_vectors(image: &Image, trap: u32) -> Result<()> {
    let start = image.symbol("__vectors")?;
    let pos = start.checked_sub(image.entry).ok_or("ESP vector base")? as usize;
    let text = image.section(".text")?;
    check(
        start.is_multiple_of(256) && pos + 128 <= text.len(),
        "C3 vector bounds",
    )?;
    for i in (0..128).step_by(4) {
        // Decode an uncompressed JAL x0,trap at each vectored entry.
        let ins = word(text, pos + i);
        let delta = (((ins as i32) >> 31) as u32 & 0xfff0_0000)
            | (ins & 0xff000)
            | ((ins >> 9) & 0x800)
            | ((ins >> 20) & 0x7fe);
        check(
            ins & 0xfff == 0x6f && (start + i as u32).wrapping_add(delta) == trap,
            "C3 interrupt vector target",
        )?;
    }
    Ok(())
}

pub(super) fn s3_vectors(image: &Image, trap: u32) -> Result<()> {
    let start = image.symbol("__vectors")?;
    let text = image.section(".text")?;
    check(
        start == image.entry + 1024 && text.len() >= 2048,
        "S3 vector page",
    )?;
    for (i, name) in ["spill4", "fill4", "spill8", "fill8", "spill12", "fill12"]
        .iter()
        .enumerate()
    {
        let pos = i * 64;
        let ret = 1024 + pos + [12, 27, 39][i / 2];
        let op = if i % 2 == 0 { 0x34 } else { 0x35 };
        check(
            image.symbol(&format!("ss_window_{name}"))? == start + pos as u32
                && text[ret..ret + 3] == [0, op, 0],
            "S3 window vector or return opcode",
        )?;
    }
    for (off, name) in [
        (0x300, "ss_arch_kernel_vector"),
        (0x340, "ss_arch_user_vector"),
    ] {
        let addr = start + off;
        let op = word(text, 1024 + off as usize);
        let offset = ((op << 8) as i32) >> 14;
        check(
            image.symbol(name)? == addr
                && op & 0x3f == 6
                && (addr + 4).wrapping_add_signed(offset) == trap,
            "S3 exception vector target",
        )?;
    }
    let boot = image.symbol("__boot_word")?;
    let data = image.section(".data")?;
    check(
        boot == image.address(".data")? && data.starts_with(&[0; 4]),
        "S3 secondary boot gate",
    )?;
    Ok(())
}
