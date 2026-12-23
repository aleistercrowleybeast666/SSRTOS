//! Common STM32C0/G0 GPIO and memory access. USART, timers and serial
//! buses enter the same typed routes used by other chips with that IP.
use super::{
    ip, selected,
    silicon::{c031, c071, g071},
    Device, Kind, Pin, Registers,
};
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};

const GPIO: u32 = c031::GPIOA;
const ENABLE: u32 = c031::RCC + 0x34;
const _: () = {
    assert!(GPIO == c071::GPIOA && GPIO == g071::GPIOA);
    assert!(c031::RCC == c071::RCC && c031::RCC == g071::RCC);
};
pub struct Compact<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> Compact<'_, R> {
    pub fn configure_pin(&mut self, p: Pin) -> Ss {
        if p.bank > 3 || p.index > 15 || p.bank == 0 && matches!(p.index, 13 | 14) {
            return Err(SsResult::Invalid);
        }
        ip::pin_v2(&mut self.io, ENABLE, GPIO, p)?;
        if self.io.read(ENABLE) & (1 << p.bank) == 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    pub fn init(&mut self, d: Device) -> Ss {
        if !d.enabled {
            return Ok(());
        }
        match d.kind {
            Kind::Gpio(b) if selected::GPIO && b <= 3 => {
                if self.io.read(ENABLE) & (1 << b) == 0 {
                    return Err(SsResult::Io);
                }
            }
            #[cfg(any(test,feature="usb-drd"))]
            Kind::Usb if selected::USB && !d.dma => super::usb::drd::clocks(&mut self.io,d.parameter)?,
            Kind::Flash if selected::FLASH && d.parameter > 0 && d.parameter <= 128 * 1024 => (),
            _ => return Err(SsResult::Unsupported),
        }
        Ok(())
    }
}
impl<R: Registers> Backend for Compact<'_, R> {
    fn transfer(&mut self, r: Request) -> Ss<u32> {
        let d = *self
            .devices
            .get(r.device as usize)
            .ok_or(SsResult::Invalid)?;
        if !d.enabled {
            return Err(SsResult::State);
        }
        match (d.kind, r.op) {
            (Kind::Gpio(b), Operation::PinRead | Operation::PinWrite)
                if selected::GPIO && b <= 3 =>
            {
                ip::gpio(&mut self.io, GPIO + 0x400 * u32::from(b), 0x10, 0x18, d, r)
            }
            (Kind::Flash, Operation::FlashRead)
                if selected::FLASH && ip::flash_word(r.endpoint, d.parameter, 128 * 1024) =>
            {
                Ok(self.io.read(r.endpoint))
            }
            _ => Err(SsResult::Invalid),
        }
    }
}
