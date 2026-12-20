//! A read-only view of a bounded sector range. The callback must finish
//! a single sector or return an error. The implementation is independent
//! of the MCU, its syscall ABI and how the caller waits for completion.
use super::{Block, BlockCount, BlockDevice, BlockIdx};
use core::cell::{Cell, RefCell};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ReadError<E> {
    Range,
    ReadOnly,
    Busy,
    Limit,
    Device(E),
}

/// Physical LBA 0 maps to logical LBA 0, so a partition table and the
/// filesystem it describes must both fall inside the permitted prefix.
pub struct ReadOnly<F> {
    sectors: u32,
    remaining: Cell<u32>,
    reader: RefCell<F>,
}

impl<F> ReadOnly<F> {
    /// The budget applies to this handle across all opens and reads.
    /// Zero sectors or zero budget gives an inert device.
    pub fn new(sectors: u32, budget: u32, reader: F) -> Self {
        Self {
            sectors,
            remaining: Cell::new(budget),
            reader: RefCell::new(reader),
        }
    }

    pub fn remaining(&self) -> u32 {
        self.remaining.get()
    }
}

impl<F, E> BlockDevice for &ReadOnly<F>
where
    F: FnMut(u32, &mut [u8; 512]) -> Result<(), E>,
    E: core::fmt::Debug,
{
    type Error = ReadError<E>;

    fn num_blocks(&self) -> Result<BlockCount, Self::Error> {
        Ok(BlockCount(self.sectors))
    }

    fn write(&self, _: &[Block], _: BlockIdx) -> Result<(), Self::Error> {
        Err(ReadError::ReadOnly)
    }

    fn read(&self, dst: &mut [Block], first: BlockIdx) -> Result<(), Self::Error> {
        let count = u32::try_from(dst.len()).map_err(|_| ReadError::Range)?;
        let end = first
            .0
            .checked_add(count)
            .filter(|&end| end <= self.sectors)
            .ok_or(ReadError::Range)?;
        let remaining = self
            .remaining
            .get()
            .checked_sub(count)
            .ok_or(ReadError::Limit)?;
        let mut reader = self.reader.try_borrow_mut().map_err(|_| ReadError::Busy)?;
        // Charge the admitted span once, including failures. Do not expose
        // part of a failed multiblock read as usable filesystem contents.
        self.remaining.set(remaining);
        for (block, lba) in dst.iter_mut().zip(first.0..end) {
            if let Err(e) = reader(lba, &mut block.contents) {
                for b in dst.iter_mut() {
                    b.fill(0);
                }
                return Err(ReadError::Device(e));
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn check_range_and_quota_before_io() {
        let calls = Cell::new(0);
        let device = ReadOnly::new(8, 2, |lba: u32, buf: &mut [u8; 512]| {
            calls.set(calls.get() + 1);
            buf.fill(lba as u8);
            Ok::<_, ()>(())
        });
        let media = &device;
        let mut pair = [Block::new(), Block::new()];
        assert_eq!(media.write(&pair, BlockIdx(0)), Err(ReadError::ReadOnly));
        for start in [7, 8, u32::MAX - 1, u32::MAX] {
            assert_eq!(
                media.read(&mut pair, BlockIdx(start)),
                Err(ReadError::Range)
            );
        }
        {
            let _busy = device.reader.borrow_mut();
            assert_eq!(media.read(&mut pair, BlockIdx(6)), Err(ReadError::Busy));
        }
        assert_eq!(calls.get(), 0);
        assert_eq!(media.remaining(), 2);
        media.read(&mut pair, BlockIdx(6)).unwrap();
        assert_eq!(pair[0].contents, [6; 512]);
        assert_eq!(pair[1].contents, [7; 512]);
        assert_eq!(media.read(&mut pair, BlockIdx(0)), Err(ReadError::Limit));
        assert_eq!(calls.get(), 2);
        assert_eq!(media.remaining(), 0);
    }

    #[test]
    fn callback_error_discards_partial_result() {
        let device = ReadOnly::new(8, 4, |lba: u32, buf: &mut [u8; 512]| {
            buf.fill(0x5a);
            if lba == 2 {
                Err(42)
            } else {
                Ok(())
            }
        });
        let mut blocks = [Block::new(), Block::new(), Block::new()];
        blocks[2].fill(0xff);
        assert_eq!(
            (&device).read(&mut blocks, BlockIdx(1)),
            Err(ReadError::Device(42))
        );
        assert!(blocks.iter().all(|b| b.contents == [0; 512]));
        assert_eq!(device.remaining(), 1);
    }
}
