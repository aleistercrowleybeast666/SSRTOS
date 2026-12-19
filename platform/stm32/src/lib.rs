//! STM32 peripheral IP is separated from the MMIO mechanism so the same
//! transaction sequences can be checked on a host register model.
#![no_std]
#![forbid(unsafe_code)]
pub mod f103;
pub mod f407;
mod fdcan;
pub mod g474;
mod ip;
pub use ip::baud_divisor;
#[cfg(test)]
mod model;
pub trait Registers {
    fn read(&mut self, address: u32) -> u32;
    fn write(&mut self, address: u32, value: u32);
    fn write_byte(&mut self, address: u32, value: u8);
    fn read_byte(&mut self, address: u32) -> u8;
    fn fence(&mut self);
    fn update(&mut self, address: u32, clear: u32, set: u32) {
        let old = self.read(address);
        self.write(address, (old & !clear) | set);
    }
}

// Stable discriminants and field layout are checked in the linked image.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Kind {
    Gpio(u8),
    Usart2,
    Spi1,
    I2c1,
    Can1,
    Tim2,
    Adc1,
    Dac,
    Flash,
    Sdio,
    Tim1,
    Fdcan1,
}
#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct Device {
    pub kind: Kind,
    pub enabled: bool,
    pub parameter: u32,
    pub mask: u16,
    pub outputs: u16,
    pub dma: bool,
}
#[derive(Clone, Copy, Debug)]
#[repr(C)]
pub struct Pin {
    pub bank: u8,
    pub index: u8,
    pub mode: u8,
    pub af: u8,
    pub open_drain: bool,
    pub high: bool,
}
