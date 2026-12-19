//! STM32 peripheral IP is separated from the MMIO mechanism so the same
//! transaction sequences can be checked on a host register model.
#![no_std]
#![forbid(unsafe_code)]
pub mod f407;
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
