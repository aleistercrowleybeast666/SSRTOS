//! A private, volatile FAT16 demonstration medium with a fixed sector budget.
//! Untouched sectors read as zero. The BPB describes logical size only. The
//! number of distinct sectors that can ever be written is exactly SLOTS.
//! Dropping this value discards all data. No peripheral or allocator is used.
use super::{Block, BlockCount, BlockDevice, BlockIdx};
use core::cell::RefCell;

const UNALLOCATED: u32 = u32::MAX;
const PARTITION_SECTORS: u32 = 8192;
const SECTORS: u32 = PARTITION_SECTORS + 1;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum DiskError {
    Range,
    Full,
    Busy,
}

struct Page {
    index: u32,
    data: Block,
}

/// Owns an 8,192-sector partition with 512-byte sectors. Only provisioned
/// pages occupy RAM. The partition table, boot record and two FAT heads
/// consume four slots on creation. Additional slots back all file changes.
pub struct RamDisk<const SLOTS: usize> {
    pages: RefCell<[Page; SLOTS]>,
}

impl<const SLOTS: usize> RamDisk<SLOTS> {
    pub fn formatted() -> Result<Self, DiskError> {
        if SLOTS < 4 {
            return Err(DiskError::Full);
        }
        if SLOTS > SECTORS as usize {
            return Err(DiskError::Range);
        }
        let mut pages = core::array::from_fn(|_| Page {
            index: UNALLOCATED,
            data: Block::new(),
        });
        pages[0].index = 0;
        let mbr = &mut pages[0].data;
        mbr[450] = 0x06;
        mbr[454..458].copy_from_slice(&1u32.to_le_bytes());
        mbr[458..462].copy_from_slice(&PARTITION_SECTORS.to_le_bytes());
        mbr[510..].copy_from_slice(&[0x55, 0xaa]);

        pages[1].index = 1;
        let boot = &mut pages[1].data;
        boot[..3].copy_from_slice(&[0xeb, 0x3c, 0x90]);
        boot[3..11].copy_from_slice(b"SSRTOS  ");
        boot[11..13].copy_from_slice(&512u16.to_le_bytes());
        boot[13] = 1; // One sector per cluster
        boot[14] = 1; // One reserved sector
        boot[16] = 2;
        boot[17..19].copy_from_slice(&512u16.to_le_bytes());
        boot[19..21].copy_from_slice(&(PARTITION_SECTORS as u16).to_le_bytes());
        boot[21] = 0xf8;
        boot[22] = 32; // 32 sectors per FAT
        boot[24] = 32;
        boot[26] = 2;
        boot[28] = 1;
        boot[36] = 0x80;
        boot[38] = 0x29;
        boot[43..54].copy_from_slice(b"SSRTOS     ");
        boot[54..62].copy_from_slice(b"FAT16   ");
        boot[510..].copy_from_slice(&[0x55, 0xaa]);
        for (page, index) in pages[2..4].iter_mut().zip([2, 34]) {
            page.index = index;
            page.data[..4].copy_from_slice(&[0xf8, 0xff, 0xff, 0xff]);
        }
        Ok(Self {
            pages: RefCell::new(pages),
        })
    }

    pub fn used_slots(&self) -> Result<usize, DiskError> {
        let pages = self.pages.try_borrow().map_err(|_| DiskError::Busy)?;
        Ok(pages.iter().filter(|p| p.index != UNALLOCATED).count())
    }
}

fn span(first: BlockIdx, len: usize) -> Result<core::ops::Range<u32>, DiskError> {
    let end = first
        .0
        .checked_add(u32::try_from(len).map_err(|_| DiskError::Range)?)
        .filter(|n| *n <= SECTORS)
        .ok_or(DiskError::Range)?;
    Ok(first.0..end)
}

impl<const SLOTS: usize> BlockDevice for &RamDisk<SLOTS> {
    type Error = DiskError;

    fn num_blocks(&self) -> Result<BlockCount, DiskError> {
        Ok(BlockCount(SECTORS))
    }

    fn read(&self, dst: &mut [Block], start: BlockIdx) -> Result<(), DiskError> {
        let indices = span(start, dst.len())?;
        let pages = self.pages.try_borrow().map_err(|_| DiskError::Busy)?;
        for (block, i) in dst.iter_mut().zip(indices) {
            if let Some(page) = pages.iter().find(|p| p.index == i) {
                block.clone_from(&page.data);
            } else {
                block.fill(0);
            }
        }
        Ok(())
    }

    fn write(&self, src: &[Block], start: BlockIdx) -> Result<(), DiskError> {
        let indices = span(start, src.len())?;
        let mut pages = self.pages.try_borrow_mut().map_err(|_| DiskError::Busy)?;
        // Check the entire range before changing any old or new sector.
        // This covers this single call, not multi-step FAT transactions.
        let free = pages.iter().filter(|p| p.index == UNALLOCATED).count();
        let existing = pages.iter().filter(|p| indices.contains(&p.index)).count();
        if src.len() > free + existing {
            return Err(DiskError::Full);
        }
        for (block, i) in src.iter().zip(indices) {
            let index = pages
                .iter()
                .position(|p| p.index == i)
                .or_else(|| pages.iter().position(|p| p.index == UNALLOCATED))
                .ok_or(DiskError::Full)?;
            pages[index].index = i;
            pages[index].data.clone_from(block);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_partial_overwrite_at_slot_limit() {
        assert!(matches!(RamDisk::<3>::formatted(), Err(DiskError::Full)));
        let disk = RamDisk::<5>::formatted().unwrap();
        let media = &disk;
        assert_eq!(disk.used_slots(), Ok(4));
        let mut a = Block::new();
        a[1] = 231;
        media
            .write(core::slice::from_ref(&a), BlockIdx(89))
            .unwrap();
        assert_eq!(disk.used_slots(), Ok(5));
        let mut pair = [Block::new(), Block::new()];
        assert_eq!(media.write(&pair, BlockIdx(89)), Err(DiskError::Full));
        media.read(&mut pair, BlockIdx(89)).unwrap();
        assert_eq!(pair[0][1], 231);
        assert_eq!(pair[1][1], 0);
        media.write(&pair[..1], BlockIdx(89)).unwrap();
        assert_eq!(media.read(&mut pair, BlockIdx(8192)), Err(DiskError::Range));
        assert_eq!(
            media.write(&pair, BlockIdx(u32::MAX)),
            Err(DiskError::Range)
        );
        assert_eq!(pair[0][1], 231);
        let _lease = disk.pages.borrow_mut();
        assert_eq!(media.read(&mut pair, BlockIdx(0)), Err(DiskError::Busy));
        assert_eq!(media.write(&pair, BlockIdx(0)), Err(DiskError::Busy));
    }
}
