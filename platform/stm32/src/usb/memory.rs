//! Two layouts of STM32 packet RAM. Endpoint software owns TX while
//! NAKed, and RX until its completion bit is acknowledged. No descriptor
//! or data word is shared across directions. In particular, never use a
//! halfword or a read/modify/write for a DRD packet tail.
use super::*;
use crate::silicon::c071;

const _: () = {
    assert!(c071::USB_BASE == BASE);
    assert!(c071::USB_BYTES >= 0x180);
    assert!(CONTROL.tx % 4 == 0 && NOTIFY.tx % 4 == 0 && BULK.tx % 4 == 0);
    assert!(CONTROL.rx % 4 == 0 && BULK.rx % 4 == 0);
};

pub(super) trait PacketIo: Access {
    #[inline(always)]
    fn get_reg(&mut self, a: u32) -> u16 {
        if Self::WORD_PMA {
            self.read(a) as u16
        } else {
            self.read_half(a)
        }
    }
    #[inline(always)]
    fn put_reg(&mut self, a: u32, v: u16) {
        if Self::WORD_PMA {
            self.write(a, u32::from(v))
        } else {
            self.write_half(a, v)
        }
    }
    fn describe(&mut self, ep: Endpoint, rx: bool, count: u16, init: bool) {
        let address = if rx { ep.rx } else { ep.tx };
        let offset = u32::from(ep.index) * 8 + if rx { 4 } else { 0 };
        if Self::WORD_PMA {
            self.write(
                c071::USB_PMA + offset,
                u32::from(address) | (u32::from(count) << 16),
            );
        } else {
            if init {
                self.write_half(PMA + offset, address)
            }
            self.write_half(PMA + offset + 2, count);
        }
    }
    fn received(&mut self, ep: Endpoint) -> usize {
        let n = if Self::WORD_PMA {
            (self.read(c071::USB_PMA + 8 * u32::from(ep.index) + 4) >> 16) as u16
        } else {
            self.read_half(ep.table() + 6)
        };
        usize::from(n & 0x3ff)
    }
    fn transmit(&mut self, ep: Endpoint, data: &[u8]) {
        if Self::WORD_PMA {
            for (i, bytes) in data.chunks(4).enumerate() {
                let mut word = [0u8; 4];
                word[..bytes.len()].copy_from_slice(bytes);
                self.write(
                    c071::USB_PMA + u32::from(ep.tx) + i as u32 * 4,
                    u32::from_le_bytes(word),
                );
            }
        } else {
            for (i, bytes) in data.chunks(2).enumerate() {
                let pair = [bytes[0], bytes.get(1).copied().unwrap_or(0)];
                self.write_half(
                    PMA + u32::from(ep.tx) + i as u32 * 2,
                    u16::from_le_bytes(pair),
                );
            }
        }
        self.describe(ep, false, data.len() as u16, false);
    }
    fn receive(&mut self, ep: Endpoint, data: &mut [u8]) {
        if Self::WORD_PMA {
            for (i, chunk) in data.chunks_mut(4).enumerate() {
                let bytes = self
                    .read(c071::USB_PMA + u32::from(ep.rx) + i as u32 * 4)
                    .to_le_bytes();
                chunk.copy_from_slice(&bytes[..chunk.len()]);
            }
        } else {
            for (i, chunk) in data.chunks_mut(2).enumerate() {
                let bytes = self
                    .read_half(PMA + u32::from(ep.rx) + i as u32 * 2)
                    .to_le_bytes();
                chunk.copy_from_slice(&bytes[..chunk.len()]);
            }
        }
    }
    fn select_table(&mut self) {
        // The word-addressed DRD has no BTABLE register.
        if !Self::WORD_PMA {
            self.write_half(BTABLE, 0);
        }
    }
}
impl<T: Access> PacketIo for T {}
