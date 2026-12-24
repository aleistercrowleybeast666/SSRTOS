//! STM32 peripheral IP is separated from the MMIO mechanism so the same
//! transaction sequences can be checked on a host register model.
#![no_std]
#![forbid(unsafe_code)]
#[cfg(any(test, feature = "stepped-adc"))]
pub mod adc;
pub mod budget;
#[cfg(any(test, feature = "stepped-bus"))]
pub mod bus;
mod bus_v1;
pub mod can;
pub mod clock;
pub mod compact;
#[cfg(any(test,feature="ip-dac"))]
mod dac;
mod dma;
pub mod exti;
pub mod f103;
pub mod f407;
mod fdcan;
pub mod g474;
pub mod h743;
pub mod h7_memory;
#[cfg(any(test,feature="flash-write"))]
pub mod iflash;
mod ip;
mod quad;
pub mod media_clock;
pub mod native;
#[cfg(any(test, feature="ip-lptim"))]
pub mod lptim;
pub mod wave;
pub mod watchdog;
#[cfg(any(test,feature="ip-rtc"))]
pub mod rtc;
#[cfg(any(test, feature = "nor-media"))]
pub mod nor;
#[cfg(any(test, feature = "sd-read"))]
pub mod sd;
pub mod sdram;
mod selected;
pub mod silicon;
#[cfg(any(test, feature = "timer-control"))]
mod timer;
#[cfg(any(test, feature = "uart-rx"))]
pub mod uart_rx;
#[cfg(any(test, feature = "usb-fs"))]
pub mod usb;
pub use ip::baud_divisor;
#[cfg(test)]
mod model;
pub use ss_arm::Registers;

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
    Sdmmc1,
    I2c2,
    QuadSpi,
    Usart1,
    Adc3,
    Usb,
    Route(u8),
    Iwdg,
    Wwdg,
    Rtc,
    Fmc,
    Dma2d,
    Sdmmc2,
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
    pub pull:u8,
    pub speed:u8,
}
