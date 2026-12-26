//! Testable architecture operations. Only the target adapter performs MMIO.
#![no_std]
#![forbid(unsafe_code)]
pub mod budget_log;
pub mod cache;
pub mod cycles;
pub mod frame;
pub mod job_log;
pub mod pmsav6;
pub mod pmsav8;
pub mod regions;
pub mod schedule_log;

pub trait Registers {
    /// Optional APB1, APB2 and their timer rates supplied by the board adapter.
    const BUS_HZ: Option<[u32; 4]> = None;
    /// Legacy USART1, USART2 and QUADSPI kernel frequencies after source selection.
    const SERIAL_HZ: Option<[u32; 3]> = None;
    /// Clock selected for the static SDIO or SDMMC card host.
    const CARD_KERNEL_HZ: Option<u32> = None;
    /// Optional SDMMC transfer divider, valid only after card negotiation.
    const CARD_DATA_DIV: u16 = 0;
    /// SDMMC2 shares the kernel clock, not SDMMC1's negotiated bus speed.
    const CARD2_DATA_DIV: u16 = 0;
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
