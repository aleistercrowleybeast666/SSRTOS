//! STM32F103C8 reference. Reset HSI and undivided APB1/2.
//! GPIO uses CRL/CRH, not the MODER/AFR layout of newer STM32 parts.
use super::{ip, Device, Kind, Pin, Registers};
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};

const HSI: u32 = 8_000_000;
const APB1: u32 = 0x4002_101c;
const APB2: u32 = 0x4002_1018;
const GPIO: u32 = 0x4001_0800;
const UART: u32 = 0x4000_4400;
const TIM: u32 = 0x4000_0000;

pub struct F103<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> F103<'_, R> {
    pub fn configure_pin(&mut self, p: Pin) -> Ss {
        if p.index >= 16
            || p.bank > 2
            || p.af != 0
            || p.open_drain
            || [0x1fffu16, 0xffe3, 0x2000][p.bank as usize] & (1 << p.index) == 0
        {
            return Err(SsResult::Invalid);
        }
        let bits = match (p.mode, p.bank, p.index) {
            (0, _, _) | (2, 0, 3) => 0b0100, // floating input or USART2 RX
            (1, _, _) => 0b0010,             // push-pull 2 MHz
            (2, 0, 0 | 2) => 0b1010,         // default, no AFIO remapping
            _ => return Err(SsResult::Invalid),
        };
        let base = GPIO + 0x400 * u32::from(p.bank);
        ip::clock(&mut self.io, APB2, p.bank + 2);
        if p.mode == 1 {
            self.io.write(
                base + 0x10,
                1 << (if p.high { p.index } else { p.index + 16 }),
            );
        }
        let shift = (p.index % 8) * 4;
        self.io.update(
            base + 4 * u32::from(p.index / 8),
            15 << shift,
            bits << shift,
        );
        Ok(())
    }
    #[cfg(any(test, feature = "timer-control"))]
    /// Only internal compare mode can be reconfigured dynamically.
    pub fn timer_command(&mut self, id: u16, command: ss_driver::TimerCommand) -> Ss<u32> {
        let d = *self.devices.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Tim2 || d.mask != 1 || d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        super::timer::command(&mut self.io, TIM, d.parameter, false, command)
    }
    pub fn init(&mut self, d: Device) -> Ss {
        if !d.enabled {
            return Ok(());
        }
        if d.dma {
            return Err(SsResult::Unsupported);
        }
        match d.kind {
            Kind::Gpio(b) if b <= 2 => ip::clock(&mut self.io, APB2, b + 2),
            Kind::Usart2 => {
                ip::clock(&mut self.io, APB1, 17);
                ip::uart_v1_init(&mut self.io, UART, HSI, d.parameter)?;
            }
            Kind::Tim2 if (1..=65535).contains(&d.parameter) => {
                ip::clock(&mut self.io, APB1, 0);
                ip::timer_init(&mut self.io, TIM, HSI, d, false)?;
            }
            Kind::Flash => {}
            _ => return Err(SsResult::Unsupported),
        }
        Ok(())
    }
}
impl<R: Registers> Backend for F103<'_, R> {
    fn transfer(&mut self, r: Request) -> Ss<u32> {
        let d = *self
            .devices
            .get(r.device as usize)
            .ok_or(SsResult::Invalid)?;
        if !d.enabled {
            return Err(SsResult::State);
        }
        use Operation::*;
        match (d.kind, r.op) {
            (Kind::Gpio(b), PinRead | PinWrite) if b <= 2 => {
                ip::gpio(&mut self.io, GPIO + 0x400 * u32::from(b), 8, 0x10, d, r)
            }
            (Kind::Usart2, UartTx | UartRx) => ip::uart_v1(&mut self.io, UART, r),
            (Kind::Tim2, Timer) => Ok(self.io.read(TIM + 0x24) & 0xffff),
            #[cfg(any(test, feature = "timer-control"))]
            (Kind::Tim2, Pwm) if r.endpoint == 1 && d.mask == 1 && d.outputs == 0 => {
                super::timer::write_pulse(&mut self.io, TIM, d.parameter, false, r.value)
            }
            (Kind::Tim2, Pwm)
                if r.endpoint == 1 && d.outputs & 1 != 0 && r.value <= d.parameter =>
            {
                self.io.write(TIM + 0x34, r.value);
                Ok(0)
            }
            (Kind::Flash, FlashRead)
                if (0x0800_0000..=0x0800_fffc).contains(&r.endpoint) && r.endpoint & 3 == 0 =>
            {
                Ok(self.io.read(r.endpoint))
            }
            _ => Err(SsResult::Invalid),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::*;
    const PIN: Pin = Pin {
        bank: 0,
        index: 2,
        mode: 2,
        af: 0,
        open_drain: false,
        high: false,
    };
    #[test]
    fn gpio_nibbles_default_mux_and_reserved_pads() {
        let d = Device {
            kind: Kind::Gpio(2),
            mask: 1 << 13,
            outputs: 1 << 13,
            ..D
        };
        let mut b = F103 {
            io: Model::default(),
            devices: &[d],
        };
        b.io.map.insert(GPIO, 0x44444444);
        b.configure_pin(PIN).unwrap();
        b.configure_pin(Pin { index: 3, ..PIN }).unwrap();
        assert_eq!(b.io.map[&GPIO], 0x44444a44);
        b.configure_pin(Pin {
            bank: 2,
            index: 13,
            mode: 1,
            ..PIN
        })
        .unwrap();
        assert_eq!(b.io.map[&(GPIO + 0x804)], 2 << 20);
        assert_eq!(b.io.map[&(GPIO + 0x810)], 1 << 29);
        assert_eq!(b.transfer(req(Operation::PinWrite, 13, 1)), Ok(0));
        assert_eq!(b.io.map[&(GPIO + 0x810)], 1 << 13);
        let writes = b.io.writes;
        for (bank, index) in [(0, 13), (0, 14), (1, 3), (2, 14), (2, 12), (3, 0), (0, 16)] {
            assert!(b
                .configure_pin(Pin {
                    bank,
                    index,
                    mode: 1,
                    ..PIN
                })
                .is_err());
        }
        assert_eq!(writes, b.io.writes);
    }
    #[test]
    fn reset_clock_uart_timer_and_flash_limits() {
        let mut b = F103 {
            io: Model::default(),
            devices: &[D],
        };
        b.init(Device {
            enabled: false,
            ..D
        })
        .unwrap();
        assert_eq!(b.io.writes, 0);
        b.init(D).unwrap();
        assert_eq!(b.io.map[&(UART + 8)], 69);
        assert_eq!(
            b.transfer(req(Operation::UartRx, 0, 0)),
            Err(SsResult::WouldBlock)
        );
        b.io.map.insert(UART, 1 << 7);
        b.transfer(req(Operation::UartTx, 0, 0x43)).unwrap();
        assert_eq!(b.io.map[&(UART + 4)], 0x43);
        assert_eq!(
            b.init(Device {
                parameter: 1_000_000,
                ..D
            }),
            Err(SsResult::Invalid)
        );
        let timer = Device {
            kind: Kind::Tim2,
            parameter: 20000,
            ..D
        };
        b.init(timer).unwrap();
        assert_eq!(b.io.map[&(TIM + 0x28)], 7);
        assert_eq!(b.io.map[&(TIM + 0x2c)], 19999);
        assert!(b
            .init(Device {
                parameter: 65536,
                ..timer
            })
            .is_err());
        let mut b = F103 {
            io: Model::default(),
            devices: &[Device {
                kind: Kind::Flash,
                ..D
            }],
        };
        assert!(b
            .transfer(req(Operation::FlashRead, 0x0800_fffc, 0))
            .is_ok());
        assert!(b
            .transfer(req(Operation::FlashRead, 0x0801_0000, 0))
            .is_err());
    }
}
