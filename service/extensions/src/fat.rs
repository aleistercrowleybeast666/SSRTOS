//! Application-owned block device and FAT volume. One volume, one open root
//! directory and one open file. No implicit peripheral or global file handles.
pub use embedded_sdmmc::{Block, BlockCount, BlockDevice, BlockIdx, TimeSource, Timestamp};
use embedded_sdmmc::{Mode, VolumeIdx, VolumeManager};

pub mod ram;
pub mod readonly;

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Error {
    Device,
    Missing,
    Range,
    InvalidName,
    Limit,
}

pub struct Files<D: BlockDevice, T: TimeSource> {
    manager: VolumeManager<D, T, 1, 1, 1>,
    maximum: u32,
}
fn check_name(name: &str) -> Result<(), Error> {
    let (base, ext) = name.split_once('.').unwrap_or((name, ""));
    if !(1..=8).contains(&base.len())
        || ext.len() > 3
        || name.ends_with('.')
        || !base
            .bytes()
            .chain(ext.bytes())
            .all(|c| c.is_ascii_alphanumeric() || c == b'_')
    {
        return Err(Error::InvalidName);
    }
    Ok(())
}

impl<D: BlockDevice, T: TimeSource> Files<D, T> {
    pub fn new(device: D, time: T, maximum: u32) -> Self {
        Self {
            manager: VolumeManager::new_with_limits(device, time, 1),
            maximum,
        }
    }
    pub fn read(&self, name: &str, offset: u32, out: &mut [u8]) -> Result<usize, Error> {
        check_name(name)?;
        let volume = self
            .manager
            .open_volume(VolumeIdx(0))
            .map_err(|_| Error::Device)?;
        let root = volume.open_root_dir().map_err(|_| Error::Device)?;
        let f = root
            .open_file_in_dir(name, Mode::ReadOnly)
            .map_err(|e| match e {
                embedded_sdmmc::Error::NotFound => Error::Missing,
                _ => Error::Device,
            })?;
        if f.length() > self.maximum {
            return Err(Error::Limit);
        }
        if offset > f.length() {
            return Err(Error::Range);
        }
        if offset == f.length() || out.is_empty() {
            return Ok(0);
        }
        f.seek_from_start(offset).map_err(|_| Error::Device)?;
        f.read(out).map_err(|_| Error::Device)
    }
    /// Append with an explicit close to propagate final metadata write errors.
    /// The caller serializes requests and owns power-loss recovery.
    pub fn append(&self, name: &str, body: &[u8]) -> Result<(), Error> {
        check_name(name)?;
        if body.len() > self.maximum as usize {
            return Err(Error::Limit);
        }
        let volume = self
            .manager
            .open_volume(VolumeIdx(0))
            .map_err(|_| Error::Device)?;
        let root = volume.open_root_dir().map_err(|_| Error::Device)?;
        let f = root
            .open_file_in_dir(name, Mode::ReadWriteCreateOrAppend)
            .map_err(|_| Error::Device)?;
        if f.length() > self.maximum - body.len() as u32 {
            return Err(Error::Limit);
        }
        f.write(body).map_err(|_| Error::Device)?;
        f.close().map_err(|_| Error::Device)
    }
}

#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;
    use core::cell::RefCell;
    use std::{vec, vec::Vec};
    struct Clock;
    impl TimeSource for Clock {
        fn get_timestamp(&self) -> Timestamp {
            Timestamp::from_calendar(2026, 1, 1, 0, 0, 0).unwrap()
        }
    }
    struct Memory(RefCell<Vec<Block>>);
    impl BlockDevice for &Memory {
        type Error = ();
        fn num_blocks(&self) -> Result<BlockCount, ()> {
            Ok(BlockCount(self.0.borrow().len() as u32))
        }
        fn read(&self, dst: &mut [Block], start: BlockIdx) -> Result<(), ()> {
            let src = self.0.borrow();
            let addr = start.0 as usize;
            dst.clone_from_slice(src.get(addr..addr + dst.len()).ok_or(())?);
            Ok(())
        }
        fn write(&self, src: &[Block], start: BlockIdx) -> Result<(), ()> {
            let mut dst = self.0.borrow_mut();
            let addr = start.0 as usize;
            dst.get_mut(addr..addr + src.len())
                .ok_or(())?
                .clone_from_slice(src);
            Ok(())
        }
    }
    fn format_disk() -> Memory {
        let mut blocks = vec![Block::new(); 8193];
        let m = &mut blocks[0];
        m[450] = 6;
        m[454] = 1;
        m[458..462].copy_from_slice(&8192u32.to_le_bytes());
        m[510..].copy_from_slice(&[0x55, 0xaa]);
        let b = &mut blocks[1];
        b[..3].copy_from_slice(&[0xeb, 0x3c, 0x90]);
        b[3..11].copy_from_slice(b"SSRTOS  ");
        b[11..13].copy_from_slice(&512u16.to_le_bytes());
        b[13] = 1;
        b[14] = 1;
        b[16] = 2;
        b[17..19].copy_from_slice(&512u16.to_le_bytes());
        b[19..21].copy_from_slice(&8192u16.to_le_bytes());
        b[21] = 0xf8;
        b[22] = 32;
        b[24] = 32;
        b[26] = 2;
        b[28] = 1;
        b[36] = 0x80;
        b[38] = 0x29;
        b[43..54].copy_from_slice(b"SSRTOS     ");
        b[54..62].copy_from_slice(b"FAT16   ");
        b[510..].copy_from_slice(&[0x55, 0xaa]);
        for i in [2, 34] {
            blocks[i][..4].copy_from_slice(&[0xf8, 0xff, 0xff, 0xff]);
        }
        Memory(RefCell::new(blocks))
    }
    #[test]
    fn readonly_sectors_mount_fat_and_bound_io() {
        let disk = ram::RamDisk::<8>::formatted().unwrap();
        let mut expected = [0; 1280];
        for (i, b) in expected.iter_mut().enumerate() {
            *b = (i % 251) as u8;
        }
        Files::new(&disk, Clock, 1280)
            .append("STATUS.TXT", &expected)
            .unwrap();
        let read = |lba: u32, out: &mut [u8; 512]| {
            let mut b = Block::new();
            (&disk).read(core::slice::from_mut(&mut b), BlockIdx(lba))?;
            *out = b.contents;
            Ok::<_, ram::DiskError>(())
        };
        let view = readonly::ReadOnly::new(8193, 48, read);
        let files = Files::new(&view, Clock, 1280);
        let mut out = [0; 550];
        assert_eq!(files.read("STATUS.TXT", 500, &mut out), Ok(550));
        assert_eq!(out[..], expected[500..1050]);
        assert!(view.remaining() < 48 && view.remaining() > 0);
        assert_eq!(files.append("OTHER.TXT", b"no"), Err(Error::Device));
        assert_eq!(
            Files::new(&disk, Clock, 1280).read("OTHER.TXT", 0, &mut out),
            Err(Error::Missing)
        );
        for (n, quota) in [(1, 48), (8193, 1)] {
            let limited = readonly::ReadOnly::new(n, quota, read);
            let files = Files::new(&limited, Clock, 1280);
            assert_eq!(files.read("STATUS.TXT", 0, &mut out), Err(Error::Device));
        }
    }

    #[test]
    fn sparse_fat16_remount_after_three_clusters() {
        let disk = ram::RamDisk::<8>::formatted().unwrap();
        for i in 0..40u8 {
            Files::new(&disk, Clock, 1280)
                .append("DATA.BIN", &[i; 32])
                .unwrap();
        }
        let files = Files::new(&disk, Clock, 1280);
        assert_eq!(disk.used_slots(), Ok(8));
        assert_eq!(files.append("DATA.BIN", &[0]), Err(Error::Limit));
        let mut data = [0; 66];
        assert_eq!(files.read("DATA.BIN", 991, &mut data), Ok(66));
        assert_eq!(data[0], 30);
        assert_eq!(data[1..33], [31; 32]);
        assert_eq!(data[33..65], [32; 32]);
        assert_eq!(data[65], 33);
        let mut block = [Block::new()];
        for first in [2, 34] {
            (&disk).read(&mut block, BlockIdx(first)).unwrap();
            assert_eq!(block[0][4..8], [3, 0, 4, 0]);
        }
    }

    #[test]
    fn real_fat16_remount_and_cross_cluster_read() {
        let disk = format_disk();
        let mut buf = [0u8; 8];
        {
            let files = Files::new(&disk, Clock, 600);
            assert_eq!(files.read("MISSING.TXT", 0, &mut buf), Err(Error::Missing));
            files.append("LOG.BIN", &[1; 511]).unwrap();
            files.append("LOG.BIN", &[2; 80]).unwrap();
            assert_eq!(files.append("LOG.BIN", &[3; 10]), Err(Error::Limit));
            assert_eq!(files.append("../X", b"x"), Err(Error::InvalidName));
        }
        let files = Files::new(&disk, Clock, 600);
        assert_eq!(files.read("LOG.BIN", 508, &mut buf), Ok(8));
        assert_eq!(buf, [1, 1, 1, 2, 2, 2, 2, 2]);
        assert_eq!(files.read("LOG.BIN", 590, &mut buf), Ok(1));
        assert_eq!(files.read("LOG.BIN", 592, &mut buf), Err(Error::Range));
    }
}
