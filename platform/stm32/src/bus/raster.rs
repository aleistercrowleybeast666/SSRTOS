//! H743 Chrom-ART. A single static AXI surface, RGB565 only. Hardware
//! descriptors are derived from checked rectangles, never app addresses.
use super::*;
use crate::silicon::h743::{DMA2D as B, RCC};
use ss_arm::cache::{self, Direction, Transfer as Lease};

const ISR: u32 = B + 4;
const CLEAR: u32 = B + 8;
const IF_ALL: u32 = 0x3f;
const ERRORS: u32 = 0x29;
const DONE: u32 = 2;
const SIZE: u32 = B + 0x44;
const START: u32 = 1;
const ABORT: u32 = 4;
const RGB565: u32 = 2;
const FILL: u32 = 0;
const COPY: u32 = 1;
const UPLOAD: u32 = 2;
const READ: u32 = 3;
const RUN: u32 = RCC + 0xd4;
const SLEEP: u32 = RCC + 0xfc;
const RESET: u32 = RCC + 0x7c;

pub fn initialize(io: &mut impl Registers) -> Ss {
    for reg in [RUN, SLEEP] {
        io.update(reg, 0, 16);
        io.fence();
        if io.read(reg) & 16 == 0 {
            return Err(SsResult::Fault);
        }
    }
    // No transfers inherited from another owner may be reset out from
    // under that owner. A clean start is a platform precondition.
    if io.read(B) & START != 0 {
        return Err(SsResult::Busy);
    }
    io.update(RESET, 0, 16);
    io.fence();
    let reset = io.read(RESET) & 16 != 0;
    io.update(RESET, 16, 0);
    io.fence();
    if !reset || io.read(RESET) & 16 != 0 || io.read(B) != 0 {
        return Err(SsResult::Fault);
    }
    io.write(CLEAR, IF_ALL);
    io.fence();
    if io.read(ISR) & IF_ALL != 0 {
        return Err(SsResult::Fault);
    }
    Ok(())
}

#[derive(Clone, Copy)]
struct Area {
    x: u32,
    y: u32,
    w: u32,
    h: u32,
}
impl Area {
    fn fits(self, stride: u32, rows: u32) -> bool {
        self.w > 0 && self.h > 0 && self.x + self.w <= stride && self.y + self.h <= rows
    }
    fn overlaps(self, b: Area) -> bool {
        self.x < b.x + b.w && b.x < self.x + self.w && self.y < b.y + b.h && b.y < self.y + self.h
    }
    fn address(self, base: u32, stride: u32) -> u32 {
        base + 2 * (self.y * stride + self.x)
    }
}

impl<R: FrameIo> Controller<'_, R> {
    pub(super) fn begin_raster(&mut self, op: Transfer, tx: &[u8]) -> Ss {
        let d = self
            .devices
            .get(op.device as usize)
            .ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Dma2d || d.mask != 1 || !d.dma {
            return Err(SsResult::Unsupported);
        }
        let (base, size) = self.io.raster_surface().ok_or(SsResult::State)?;
        let stride = d.parameter & 65535;
        let rows = d.parameter >> 16;
        if !(1..=1024).contains(&stride)
            || !(1..=1024).contains(&rows)
            || size != stride * rows * 2
            || !size.is_multiple_of(cache::LINE)
            || !base.is_multiple_of(cache::LINE)
            || base < 0x2400_0000
            || base.checked_add(size).is_none_or(|end| end > 0x2408_0000)
        {
            return Err(SsResult::State);
        }
        if !(16..=CAPACITY).contains(&tx.len()) {
            return Err(SsResult::Invalid);
        }
        let word = |i: usize| u32::from(u16::from_le_bytes([tx[2 * i], tx[2 * i + 1]]));
        let dst = Area {
            x: word(0),
            y: word(1),
            w: word(2),
            h: word(3),
        };
        let src = Area {
            x: word(4),
            y: word(5),
            ..dst
        };
        let color = word(6);
        let cmd = op.endpoint;
        if word(7) != 0
            || !dst.fits(stride, rows)
            || cmd != COPY && (src.x | src.y) != 0
            || cmd != FILL && color != 0
        {
            return Err(SsResult::Invalid);
        }
        let bytes = dst.w as usize * 2;
        match cmd {
            FILL if tx.len() == 16 && op.receive == 0 => {}
            COPY if tx.len() == 16
                && op.receive == 0
                && src.fits(stride, rows)
                && !src.overlaps(dst) => {}
            UPLOAD if dst.h == 1 && bytes <= 48 && tx.len() == 16 + bytes && op.receive == 0 => {}
            READ if dst.h == 1 && bytes <= 64 && tx.len() == 16 && op.receive == bytes => {}
            _ => return Err(SsResult::Invalid),
        }
        // Re-authorizing the same numeric app ID must never reveal a
        // previous generation's pixels. Initialization is a full HW fill.
        if self.surface_owner != Some(op.owner)
            && !(cmd == FILL && dst.w == stride && dst.h == rows)
        {
            return Err(SsResult::State);
        }
        self.phase = Phase::Raster;
        self.address = cmd;
        self.received = 0;
        if self.io.read(B) & START != 0 {
            return Err(SsResult::Busy);
        }
        let out = dst.address(base, stride);
        if cmd == READ || cmd == UPLOAD {
            let first = out & !(cache::LINE - 1);
            let end = (out + bytes as u32).next_multiple_of(cache::LINE);
            cache::refresh_clean_lines(&mut self.io, first, end - first)?;
            if cmd == UPLOAD {
                for (i, pixel) in tx[16..].chunks_exact(2).enumerate() {
                    self.io
                        .write_half(out + i as u32 * 2, u16::from_le_bytes([pixel[0], pixel[1]]));
                }
                // The CPU never leaves dirty lines for a DMA write to race.
                Lease::begin(&mut self.io, first, end - first, Direction::ToDevice)?
                    .complete(&mut self.io);
            } else {
                for i in (0..bytes).step_by(2) {
                    self.data[i..i + 2]
                        .copy_from_slice(&self.io.read_half(out + i as u32).to_le_bytes());
                }
                self.received = bytes;
            }
            return Ok(());
        }

        let mode = if cmd == FILL { 3 << 16 } else { 0 };
        self.io.write(CLEAR, IF_ALL);
        self.io.write(B, mode);
        if cmd == COPY {
            self.io.write(B + 0x0c, src.address(base, stride));
            self.io.write(B + 0x10, stride - src.w);
            self.io.write(B + 0x1c, RGB565);
        } else {
            self.io.write(B + 0x38, color);
        }
        self.io.write(B + 0x34, RGB565);
        self.io.write(B + 0x3c, out);
        self.io.write(B + 0x40, stride - dst.w);
        let dimensions = (dst.w << 16) | dst.h;
        self.io.write(SIZE, dimensions);
        self.io.fence();
        if self.io.read(ISR) & IF_ALL != 0
            || self.io.read(B) != mode
            || self.io.read(B + 0x3c) != out
            || self.io.read(SIZE) != dimensions
            || self.io.read(B + 0x34) != RGB565
            || self.io.read(B + 0x40) != stride - dst.w
            || cmd == COPY
                && (self.io.read(B + 0x0c) != src.address(base, stride)
                    || self.io.read(B + 0x10) != stride - src.w
                    || self.io.read(B + 0x1c) != RGB565)
        {
            return Err(SsResult::Fault);
        }
        self.surface_owner = Some(op.owner);
        self.io.write(B, mode | START);
        self.io.fence();
        Ok(())
    }
    pub(super) fn poll_raster(&mut self) -> Ss<Option<&[u8]>> {
        if self.address < UPLOAD {
            let busy = self.io.read(B) & START != 0;
            let flags = self.io.read(ISR);
            if flags & ERRORS != 0 {
                return Err(SsResult::Io);
            }
            if busy || flags & DONE == 0 {
                return Ok(None);
            }
            self.io.write(CLEAR, IF_ALL);
            self.io.fence();
            if self.io.read(ISR) & IF_ALL != 0 {
                return Err(SsResult::Fault);
            }
        }
        self.phase = Phase::Idle;
        Ok(Some(&self.data[..self.received]))
    }

    pub(super) fn abort_raster(&mut self) -> Ss {
        self.surface_owner = None;
        let cr = self.io.read(B);
        if cr & START != 0 {
            self.io.write(B, (cr & !START) | ABORT);
            self.io.fence();
        }
        // Never wait for the AXI bus in the exception path. An unconfirmed
        // abort quarantines the device together with its dedicated surface.
        if self.io.read(B) & (START | ABORT) != 0 {
            return Err(SsResult::Busy);
        }
        self.io.write(CLEAR, IF_ALL);
        self.io.fence();
        if self.io.read(ISR) & IF_ALL != 0 {
            return Err(SsResult::Fault);
        }
        self.phase = Phase::Idle;
        Ok(())
    }
}

#[cfg(test)]
mod tests;
