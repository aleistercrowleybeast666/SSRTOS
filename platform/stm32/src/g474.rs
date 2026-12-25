//! STM32G474RE, reset HSI16. Only peripherals explicitly selected in the
//! board description are initialized. DMA1 channel 1 owns DMAMUX1 channel 0.
use super::{fdcan::Controller, ip, Device, Kind, Pin, Registers};
use super::{selected, silicon::g474 as chip};
use ss_core::{Ss, SsResult};
use ss_driver::{Backend, Operation, Request};

const HSI: u32 = chip::HSI;
pub(super) const RCC: u32 = chip::RCC;
const AHB1: u32 = RCC + 0x48;
const AHB2: u32 = RCC + 0x4c;
pub(super) const APB1: u32 = RCC + 0x58;
const APB2: u32 = RCC + 0x60;
const GPIO: u32 = chip::GPIOA;
const UART: u32 = chip::USART2.base;
const DMA: u32 = chip::DMA1;
const CH1: u32 = DMA + 8;
const MUX: u32 = chip::DMAMUX1;
const TIM: u32 = chip::TIM1.base;
pub(super) const ADC: u32 = chip::ADC1.base;
const CAN: Controller = Controller {
    base: chip::FDCAN1.base,
    ram: 0x4000_a400,
    hz: HSI,
    configurable: false,
};

pub struct G474<'a, R: Registers> {
    pub io: R,
    pub devices: &'a [Device],
}
impl<R: Registers> G474<'_, R> {
    // Constants are specialized per compiled board. The model uses reset rates.
    const RATES: [u32; 4] = match R::BUS_HZ {
        Some(rates) => rates,
        None => [HSI; 4],
    };
    pub const DMA_IRQ: u32 = 11;
    const TX: super::dma::TxRoute = super::dma::TxRoute {
        request: UART + 8,
        control: CH1,
        status: DMA,
        clear: DMA + 4,
        flags: 15,
        interrupts: 0x0e,
        irq: Self::DMA_IRQ,
    };
    pub fn dma_idle(&mut self) -> bool {
        Self::TX.idle(&mut self.io)
    }
    pub fn configure_pin(&mut self, p: Pin) -> Ss {
        if p.bank > 6 || (p.bank == 6 && p.index >= 10) {
            return Err(SsResult::Invalid);
        }
        ip::pin_v2(&mut self.io, AHB2, GPIO, p)
    }
    #[cfg(any(test, feature = "timer-control"))]
    /// Only internal compare mode can be reconfigured dynamically.
    pub fn timer_command(&mut self, id: u16, command: ss_driver::TimerCommand) -> Ss<u32> {
        let d = *self.devices.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Tim1 || d.mask != 1 || d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        super::timer::command(&mut self.io, TIM, d.parameter, true, command)
    }
    pub fn can_source(&mut self) -> Ss {
        self.io.update(RCC + 0x88, 3 << 24, 2 << 24);
        Ok(())
    }
    pub fn init(&mut self, d: Device) -> Ss {
        if !d.enabled {
            return Ok(());
        }
        let io = &mut self.io;
        match d.kind {
            Kind::Gpio(bank) if selected::GPIO && bank <= 6 => ip::clock(io, AHB2, bank),
            Kind::Usart2 if selected::UART => {
                ip::clock(io, APB1, 17);
                ip::uart_v2_init(
                    io,
                    UART,
                    R::SERIAL_HZ.map_or(Self::RATES[0], |v| v[1]),
                    d.parameter,
                    d.mask == 3 && d.dma,
                )?;
                if d.dma {
                    ip::clock(io, AHB1, 0);
                    ip::clock(io, AHB1, 2);
                    if io.read(CH1) & 1 != 0 {
                        return Err(SsResult::Busy);
                    }
                    io.write(MUX, 27); // USART2_TX
                    io.write(DMA + 4, 15);
                    ip::enable_irq(io, Self::DMA_IRQ);
                }
            }
            Kind::Tim1 if selected::TIMER && (1..=65535).contains(&d.parameter) => {
                ip::clock(io, APB2, 11);
                ip::timer_init(io, TIM, Self::RATES[3], d, true)?;
            }
            #[cfg(any(test, feature = "usb-fs"))]
            Kind::Usb if selected::USB && d.parameter == 0 && !d.dma => super::usb::clocks(io)?,
            Kind::Fdcan1 if selected::CAN => {
                io.update(RCC + 0x88, 3 << 24, 2 << 24); // PCLK1
                ip::clock(io, APB1, 25);
                CAN.init(io, d.parameter >> 1, d.parameter & 1 != 0)?;
            }
            Kind::Adc1 if selected::ADC => {
                ip::clock(io, AHB2, 13);
                if io.read(ADC + 8) & 1 != 0 {
                    return Err(SsResult::Busy);
                }
                // HCLK/2. Exit deep power-down before enabling the regulator.
                let reference = if d.parameter == 18 { 1 << 22 } else { 0 };
                io.update(ADC + 0x308, (3 << 16) | (1 << 22), (2 << 16) | reference);
                io.update(ADC + 8, 1 << 29, 0);
                io.update(ADC + 8, 0, 1 << 28);
                // 512 ordered MMIO reads exceed the required 20 us at HSI16.
                for _ in 0..512 {
                    let _ = io.read(ADC);
                }
                io.update(ADC + 8, 1 << 30, 1 << 31);
                ip::wait(io, ADC + 8, 1 << 31, 0)?;
                // Additional delay after calibration, at least 4 ADC clocks.
                for _ in 0..32 {
                    let _ = io.read(ADC);
                }
                io.write(ADC + 0x14, (6 << 3) | (6 << 6)); // channels 1,2
                if d.parameter == 18 {
                    io.update(ADC + 0x18, 7 << 24, 7 << 24); // 640.5 cycles for VREFINT
                }
                io.write(ADC, 1);
                io.update(ADC + 8, 0, 1);
                ip::wait(io, ADC, 1, 1)?;
            }
            Kind::QuadSpi if selected::QSPI => super::quad::Block::<true>::init(io)?,
            Kind::Flash if selected::FLASH => {}
            _ => return Err(SsResult::Unsupported),
        }
        Ok(())
    }
    pub fn dma_start(&mut self, source: u32, len: u32) -> Ss {
        let end = if cfg!(feature = "g4-32k") { 0x2000_8000 } else { 0x2001_8000 };
        if !(1..=64).contains(&len) || source < 0x2000_0000 || source > end - len {
            return Err(SsResult::Invalid);
        }
        let io = &mut self.io;
        if !Self::TX.idle(io) {
            return Err(SsResult::Busy);
        }
        if io.read(MUX) != 27 {
            return Err(SsResult::Fault);
        }
        io.write(DMA + 4, 15);
        io.write(CH1 + 4, len);
        io.write(CH1 + 8, UART + 0x28);
        io.write(CH1 + 12, source);
        let config = (1 << 7) | (1 << 4) | (1 << 3) | (1 << 1);
        io.write(CH1, config);
        io.fence();
        io.write(CH1, config | 1);
        io.update(UART + 8, 0, 1 << 7);
        Ok(())
    }
    pub fn dma_irq(&mut self) -> Option<Ss> {
        let flags = self.io.read(DMA) & 0xf;
        if flags & 10 == 0 {
            return None;
        }
        self.io.write(DMA + 4, 15);
        Some(if flags & 8 != 0 || self.io.read(CH1 + 4) != 0 {
            Err(SsResult::Io)
        } else {
            Ok(())
        })
    }
    pub fn dma_stop(&mut self) -> Ss {
        Self::TX.stop(&mut self.io)
    }
    pub fn fd_send(&mut self, id: u32, payload: &[u8]) -> Ss {
        CAN.send(&mut self.io, id, payload, true)
    }
    pub fn fd_receive(&mut self, id: u32, bytes: &mut [u8; 64]) -> Ss<usize> {
        CAN.receive(&mut self.io, id, true, bytes)
    }
}

impl<R: Registers> Backend for G474<'_, R> {
    fn transfer(&mut self, r: Request) -> Ss<u32> {
        let d = *self
            .devices
            .get(r.device as usize)
            .ok_or(SsResult::Invalid)?;
        if !d.enabled {
            return Err(SsResult::State);
        }
        let x = r.endpoint;
        let v = r.value;
        if matches!(d.kind, Kind::Adc1 | Kind::Adc3) && d.outputs != 0 {
            return Err(SsResult::Unsupported);
        }
        use Operation::*;
        match (d.kind, r.op) {
            (Kind::Gpio(b), PinRead | PinWrite) if selected::GPIO && b <= 6 => {
                ip::gpio(&mut self.io, GPIO + 0x400 * u32::from(b), 0x10, 0x18, d, r)
            }
            (Kind::Usart2, UartTx | UartRx) if selected::UART => ip::uart_v2(&mut self.io, UART, r),
            (Kind::Tim1, Timer) if selected::TIMER => Ok(self.io.read(TIM + 0x24) & 0xffff),
            #[cfg(any(test, feature = "timer-control"))]
            (Kind::Tim1, Pwm) if selected::TIMER && x == 1 && d.mask == 1 && d.outputs == 0 => {
                super::timer::write_pulse(&mut self.io, TIM, d.parameter, true, v)
            }
            (Kind::Tim1, Pwm)
                if selected::TIMER && x == 1 && d.outputs & 1 != 0 && v <= d.parameter =>
            {
                self.io.write(TIM + 0x34, v);
                Ok(0)
            }
            (Kind::Adc1, Adc)
                if selected::SCALAR_ADC
                    && (((1..=2).contains(&x) && d.mask & (1 << x) != 0)
                        || (x == 18 && d.parameter == 18)) =>
            {
                ip::adc_single(&mut self.io, ADC, x)
            }
            (Kind::Fdcan1, CanSend) if selected::CAN => {
                CAN.send(&mut self.io, x, &v.to_le_bytes(), false)?;
                Ok(0)
            }
            (Kind::Fdcan1, CanReceive) if selected::CAN => {
                let mut data = [0; 64];
                if CAN.receive(&mut self.io, x, false, &mut data)? != 4 {
                    return Err(SsResult::Io);
                }
                Ok(u32::from_le_bytes([data[0], data[1], data[2], data[3]]))
            }
            (Kind::QuadSpi,QspiIdentify) if selected::QSPI_IDENTIFY && d.parameter==0 => {
                super::quad::Block::<true>::identify(&mut self.io, x)
            }
            (Kind::Flash, FlashRead)
                if selected::FLASH && ip::flash_word(x,d.parameter,512*1024) =>
            {
                // A read-only descriptor can name a range that is contiguous
                // only in single-bank mode. Never issue a load into the gap.
                if d.outputs == 0 && d.mask != 0
                    && x >= 0x0800_0000 + u32::from(d.mask) * 1024
                    && self.io.read(0x4002_2020) & (1 << 22) != 0
                {
                    return Err(SsResult::Unsupported);
                }
                Ok(self.io.read(x))
            }
            _ => Err(SsResult::Invalid),
        }
    }
}

#[cfg(any(test, feature = "ip-can"))]
impl<R: Registers> G474<'_, R> {
    pub fn retire_loopback(&mut self, id: u16) -> Ss {
        let d = self.devices.get(id as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Fdcan1 || d.parameter & 1 != 0 {
            return Err(SsResult::Unsupported);
        }
        CAN.retire_loopback(&mut self.io)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::*;
    #[test]
    fn short_density_dual_bank_gap_is_not_read() {
        for first in [64u16, 128] {
            let d = Device {
                kind: Kind::Flash,
                parameter: u32::from(first) * 2048,
                mask: first,
                outputs: 0,
                ..D
            };
            let end = 0x0800_0000 + u32::from(first) * 1024;
            let mut b = G474 { io: Model::default(), devices: &[d] };
            b.io.map.insert(0x4002_2020, 1 << 22);
            b.io.map.insert(end - 4, 1);
            b.io.map.insert(end, 2);
            assert_eq!(b.transfer(req(Operation::FlashRead, end - 4, 0)), Ok(1));
            let before = b.io.reads;
            assert_eq!(b.transfer(req(Operation::FlashRead, end, 0)), Err(SsResult::Unsupported));
            assert_eq!(b.io.reads, before + 1); // OPTR only
            b.io.map.insert(0x4002_2020, 0);
            assert_eq!(b.transfer(req(Operation::FlashRead, end, 0)), Ok(2));
            assert_eq!(b.transfer(req(Operation::FlashRead, 0x0800_0000 + d.parameter, 0)), Err(SsResult::Invalid));
        }
    }
    #[test]
    fn uart_dmamux_route_limits_completion_and_error() {
        let d = Device { dma: true, ..D };
        let mut b = G474 {
            io: Model::default(),
            devices: &[d],
        };
        assert_eq!(b.init(d), Err(SsResult::Timeout));
        b.io.map.insert(UART + 0x1c, 3 << 21);
        b.init(d).unwrap();
        assert_eq!(b.io.map[&MUX], 27);
        assert_eq!(b.io.map[&(UART + 12)], 139);
        assert_eq!(b.io.map[&0xe000_e100], 1 << 11);
        let last = if cfg!(feature = "g4-32k") { 0x2000_7fc0 } else { 0x2001_7fc0 };
        for (start, n) in [
            (0x10000000, 4),
            (last + 1, 64),
            (0x20000000, 0),
            (0x20000000, 65),
        ] {
            assert_eq!(b.dma_start(start, n), Err(SsResult::Invalid))
        }
        b.dma_start(last, 64).unwrap();
        assert_eq!(b.io.map[&(CH1 + 8)], UART + 0x28);
        assert_eq!(b.io.map[&CH1], 0x9b);
        assert_eq!(b.dma_start(0x20000000, 1), Err(SsResult::Busy));
        assert_eq!(b.dma_irq(), None);
        b.io.map.insert(DMA, 2);
        assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        b.io.map.insert(CH1 + 4, 0);
        b.io.map.insert(DMA, 2);
        assert_eq!(b.dma_irq(), Some(Ok(())));
        b.io.w1c.insert(DMA + 4, DMA);
        b.dma_stop().unwrap();
        assert!(b.dma_idle());
        b.io.map.insert(DMA, 10);
        assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
        b.io.map.insert(MUX, 26);
        assert_eq!(b.dma_start(0x20000000, 2), Err(SsResult::Fault));
    }
    #[test]
    fn adc_calibration_deadline_and_single_conversion() {
        let d = Device {
            kind: Kind::Adc1,
            mask: 2,
            outputs: 0,
            ..D
        };
        let mut b = G474 {
            io: Model::default(),
            devices: &[d],
        };
        assert_eq!(b.init(d), Err(SsResult::Timeout));
        b.io.sequence
            .insert(ADC + 8, [0, 0, 0, 1 << 28, 1 << 28, 1 << 28].into());
        b.init(d).unwrap();
        assert_eq!(
            b.transfer(req(Operation::Adc, 0, 0)),
            Err(SsResult::Invalid)
        );
        b.io.map.insert(ADC + 0x40, 0xabcd);
        b.io.sequence.insert(ADC, [0, 4, 4].into());
        assert_eq!(b.transfer(req(Operation::Adc, 1, 0)), Ok(0xbcd));
        assert_eq!(b.io.map[&(ADC + 0x30)], 1 << 6);
        assert_eq!(b.transfer(req(Operation::Adc, 1, 0)), Err(SsResult::Busy));
    }
    #[test]
    fn reference_is_opt_in_and_uses_channel_eighteen() {
        let d = Device {
            kind: Kind::Adc1,
            parameter: 18,
            mask: 0,
            outputs: 0,
            ..D
        };
        let mut b = G474 {
            io: Model::default(),
            devices: &[d],
        };
        b.io.sequence
            .insert(ADC + 8, [0, 0, 0, 1 << 28, 1 << 28, 1 << 28].into());
        b.init(d).unwrap();
        assert_eq!(b.io.map[&(ADC + 0x308)], (2 << 16) | (1 << 22));
        assert_eq!(b.io.map[&(ADC + 0x18)], 7 << 24);
        assert_eq!(
            b.transfer(req(Operation::Adc, 1, 0)),
            Err(SsResult::Invalid)
        );
        b.io.map.insert(ADC + 0x40, 0xa586);
        b.io.sequence.insert(ADC, [4, 4].into());
        assert_eq!(b.transfer(req(Operation::Adc, 18, 0)), Ok(0x586));
        assert_eq!(b.io.map[&(ADC + 0x30)], 18 << 6);
        let disabled = [Device { parameter: 0, ..d }];
        b.devices = &disabled;
        assert_eq!(
            b.transfer(req(Operation::Adc, 18, 0)),
            Err(SsResult::Invalid)
        );
    }
    #[test]
    fn advanced_timer_and_fdcan_clock() {
        let d = Device {
            kind: Kind::Tim1,
            parameter: 20000,
            ..D
        };
        let mut b = G474 {
            io: Model::default(),
            devices: &[d],
        };
        b.init(d).unwrap();
        assert_eq!(b.io.map[&(TIM + 0x44)], 1 << 15);
        assert_eq!(b.io.map[&(TIM + 0x28)], 15);
        assert!(b.transfer(req(Operation::Pwm, 1, 20001)).is_err());
        assert_eq!(b.transfer(req(Operation::Pwm, 1, 1000)), Ok(0));
        b.init(Device {
            kind: Kind::Fdcan1,
            parameter: 0x321 << 1,
            ..D
        })
        .unwrap();
        assert_eq!(b.io.map[&(RCC + 0x88)], 2 << 24);
        b.fd_send(0x321, &[0x67; 64]).unwrap();
    }
}
