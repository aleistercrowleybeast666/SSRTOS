extern crate std;
use super::*;
use ss_driver::{Operation, Request};
use std::collections::BTreeMap;

#[derive(Default)]
pub struct Clocked<const HZ: u32,const DIV:u16=0,const SECOND:u16=0>(pub Model);
impl<const HZ: u32,const DIV:u16,const SECOND:u16> Registers for Clocked<HZ,DIV,SECOND> {
    const CARD2_DATA_DIV:u16=SECOND;
    const CARD_DATA_DIV:u16=DIV;
    const BUS_HZ: Option<[u32;4]> = Some([24_000_000;4]);
    const CARD_KERNEL_HZ: Option<u32> = Some(HZ);
    const SERIAL_HZ: Option<[u32; 3]> = Some([0, 0, HZ]);
    fn read(&mut self, a: u32) -> u32 {
        self.0.read(a)
    }
    fn write(&mut self, a: u32, v: u32) {
        self.0.write(a, v)
    }
    fn read_byte(&mut self, a: u32) -> u8 {
        self.0.read_byte(a)
    }
    fn write_byte(&mut self, a: u32, v: u8) {
        self.0.write_byte(a, v)
    }
    fn fence(&mut self) {
        self.0.fence()
    }
}

#[derive(Default)]
pub struct Model {
    pub map: BTreeMap<u32, u32>,
    pub writes: usize,
    pub dma_base: Option<u32>,
    pub frame_area:Option<crate::bus::frame::Window>,
    /// Explicit fixture mapping from a write-one-to-clear address to its status register.
    pub w1c: BTreeMap<u32, u32>,
    /// Bits cleared when zero is written. Other bits in status are read-only.
    pub rc_w0: BTreeMap<u32, u32>,
    /// Optional GPIO BSRR-to-ODR mapping for latch readback tests.
    pub bsrr: BTreeMap<u32, u32>,
    /// A read of this register consumes pending bits at a distinct status address.
    pub read_clear: BTreeMap<u32, (u32, u32)>,
    pub trace: std::vec::Vec<(u32, u32)>,
    pub reads: usize,
    pub sequence: BTreeMap<u32, std::collections::VecDeque<u32>>,
}
impl Registers for Model {
    fn read(&mut self, a: u32) -> u32 {
        self.reads += 1;
        if let Some(&(status, bits)) = self.read_clear.get(&a) {
            *self.map.entry(status).or_default() &= !bits;
        }
        if let Some(v) = self.sequence.get_mut(&a).and_then(|q| q.pop_front()) {
            return v;
        }
        *self.map.get(&a).unwrap_or(&0)
    }
    fn write(&mut self, a: u32, v: u32) {
        self.writes += 1;
        self.trace.push((a, v));
        if let Some(status) = self.w1c.get(&a) {
            *self.map.entry(*status).or_default() &= !v;
        } else if let Some(&mask) = self.rc_w0.get(&a) {
            *self.map.entry(a).or_default() &= v | !mask;
        } else if let Some(odr) = self.bsrr.get(&a) {
            let latch = self.map.entry(*odr).or_default();
            *latch = (*latch & !(v >> 16)) | (v & 0xffff);
        } else {
            self.map.insert(a, v);
        }
    }
    fn read_byte(&mut self, a: u32) -> u8 {
        self.read(a) as u8
    }
    fn write_byte(&mut self, a: u32, v: u8) {
        self.write(a, u32::from(v))
    }
    fn fence(&mut self) {}
}
pub const D: Device = Device {
    kind: Kind::Usart2,
    enabled: true,
    parameter: 115200,
    mask: 1,
    outputs: 1,
    dma: false,
};
pub fn req(op: Operation, x: u32, v: u32) -> Request {
    Request {
        device: 0,
        op,
        endpoint: x,
        value: v,
    }
}

impl crate::bus::FrameIo for Model {
    fn raster_surface(&self) -> Option<(u32, u32)> {
        Some((
            self.map.get(&0x2000_0000).copied().unwrap_or(0x2401_0000),
            64 * 16 * 2,
        ))
    }
    fn frame_window(&self,_:u16)->Option<crate::bus::frame::Window>{self.frame_area}
    fn dma_buffer(&self, index: u8) -> Option<u32> {
        let base = self.dma_base.unwrap_or(0x2400_0000);
        (index < 24).then_some(base + 64 * u32::from(index))
    }
    fn read_half(&mut self, a: u32) -> u16 {
        self.read(a) as u16
    }
    fn write_half(&mut self, a: u32, v: u16) {
        self.write(a, u32::from(v))
    }
}
