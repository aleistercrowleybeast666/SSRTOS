//! Per-image routes. An application sees a capability index, never an address.
use crate::{
    ip,
    silicon::{Instance, Ip},
    Registers,
};
use ss_core::{Ss, SsResult};
use ss_driver::{Operation, Request};

pub mod compact_adc;
pub mod oversample;

// Upper bits of ADC word 5 follow the nine-bit startup clock. The trigger
// flags, rank mask and channel grants remain local even for a shared CCR.
pub const ADC_TEMP: u32 = 1 << 27;
pub const ADC_VBAT: u32 = 1 << 28;
pub const ADC_SHARED: u32 = 1 << 29;
pub const ADC_GROUP_REF: u32 = 1 << 30;

/// Static 10-bit addressing for an I2C controller, independent of the address value.
pub const I2C_TEN: u32 = 1 << 26;
/// Armv6-M C0/G0 devices use a shared I2C vector and a distinct GPIO base.
pub const I2C_COMPACT: u32 = 1 << 27;
/// I2C route word 4 only. Bits 24..28 hold DNF and inverted ANF enabled.
pub const I2C_FILTER: u32 = 1 << 29;
/// I2C route word 4. Low seven bits encode the unshifted individual address.
pub const I2C_TARGET: u32 = 1 << 31;
/// SPI word 5. Target NSS pin index is in bits 8..11, GPIO IDR in word 4.
pub const SPI_TARGET: u32 = 1 << 7;

/// Fixed 40-byte table checked independently in the linked ARM ELF.
#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct Route {
    pub hw: Instance,
    /// Six protocol-specific words. ADC packs the startup delay with its flags.
    pub words: [u32; 6],
}
const _: () = assert!(core::mem::size_of::<Route>() == 40);

pub const IDLE: u32 = 1 << 16;
pub const CIRCULAR: u32 = 1 << 17;
pub const LINE: u32 = 1 << 18;
// One direction uses a CPU data register while the other owns a DMA lane.
// Bits 20..23 hold PRESC and 0..8 hold the payload mask.
pub const CPU_TX: u32 = 1 << 24;
pub const CPU_RX: u32 = 1 << 25;
#[cfg(any(test, feature = "ip-uart"))]
mod line;
#[cfg(any(test, feature = "ip-uart-wire"))]
mod wire;
pub const HDSEL: u32 = 1 << 3;
impl Route {
    #[cfg(any(test, feature = "ip-burst", feature = "uart-split"))]
    #[inline(always)]
    pub(crate) fn split_uart(&self) -> bool {
        cfg!(any(test, feature = "uart-split"))
            && matches!(self.hw.ip, Ip::Uart1 | Ip::Uart2)
            && self.words[1] & 12 == 12
            && self.words[5] & LINE != 0
            && matches!(self.words[5] & (CPU_TX | CPU_RX), CPU_TX | CPU_RX)
    }
    #[cfg(any(test, feature = "uart-split"))]
    pub fn cpu_direction(&self, op: Operation) -> bool {
        self.split_uart()
            && match op {
                Operation::UartTx => self.words[5] & CPU_TX != 0,
                Operation::UartRx => self.words[5] & CPU_RX != 0,
                _ => false,
            }
    }
    pub fn uart_ring(&self) -> bool {
        matches!(self.hw.ip, Ip::Uart1 | Ip::Uart2) && self.words[5] & CIRCULAR != 0
    }
}
impl Route {
    pub(crate) fn reset(&self, io: &mut impl Registers) -> Ss {
        // ADC reset lines can target multiple converters with different owners.
        if matches!(
            self.hw.ip,
            Ip::AdcF1 | Ip::AdcF4 | Ip::AdcG4 | Ip::AdcH7 | Ip::AdcCg
        ) {
            return Err(SsResult::Unsupported);
        }
        let hw = self.hw;
        let bit = 1u32 << hw.bit;
        ip::clock(io, hw.enable, hw.bit);
        if io.read(hw.enable) & bit == 0 {
            return Err(SsResult::Io);
        }
        io.update(hw.reset, 0, bit);
        io.fence();
        if io.read(hw.reset) & bit == 0 {
            return Err(SsResult::State);
        }
        io.update(hw.reset, bit, 0);
        io.fence();
        if io.read(hw.reset) & bit != 0 {
            return Err(SsResult::State);
        }
        Ok(())
    }
    pub fn init(&self, io: &mut impl Registers) -> Ss {
        match self.hw.ip {
            #[cfg(any(test, feature = "ip-dac"))]
            Ip::DacF4 | Ip::DacG4 | Ip::DacH7 => self.dac_init(io),
            #[cfg(any(test, feature = "ip-scan"))]
            Ip::AdcF1 | Ip::AdcF4 | Ip::AdcG4 | Ip::AdcH7 | Ip::AdcCg => self.scan_init(io),
            #[cfg(any(test, feature = "ip-lptim"))]
            Ip::Lptim => self.park(io),
            Ip::Tim if crate::selected::TIMER => self.timer_init(io),
            Ip::Uart1 | Ip::Uart2 if crate::selected::UART => self.uart_init(io),
            #[cfg(any(test, feature = "stepped-bus"))]
            Ip::Spi1 | Ip::Spi2 | Ip::Spi3 if crate::selected::STEP_SPI => self.spi_init(io),
            #[cfg(any(test, feature = "stepped-bus"))]
            Ip::I2C1 | Ip::I2C2 if crate::selected::STEP_I2C => self.i2c_init(io),
            _ => Err(SsResult::Unsupported),
        }
    }

    pub fn transfer(&self, io: &mut impl Registers, r: Request) -> Ss<u32> {
        match self.hw.ip {
            #[cfg(any(test, feature = "ip-dac"))]
            Ip::DacF4 | Ip::DacG4 | Ip::DacH7 => self.dac_transfer(io, r),
            Ip::Tim if crate::selected::TIMER => self.timer_transfer(io, r),
            Ip::Uart1 | Ip::Uart2 if crate::selected::UART => self.uart(io, r),
            _ => Err(SsResult::Unsupported),
        }
    }
    #[inline(always)]
    fn slow_uart(&self) -> bool {
        cfg!(any(test, feature = "ip-uart-prescale"))
            && self.hw.ip == Ip::Uart2
            && (self.low_power() || self.words[5] >> 20 & 15 != 0 || self.words[0] < 1_000_000)
    }
    #[inline(always)]
    fn low_power(&self) -> bool {
        cfg!(any(test, feature = "ip-uart-prescale"))
            && (self.hw.base == crate::silicon::h743::LPUART1.base
                || self.hw.base == crate::silicon::g474::LPUART1.base)
    }
    #[inline(always)]
    fn enabled_cr1(&self) -> u32 {
        let cr1 = self.words[1];
        if cfg!(any(test, feature = "ip-uart-wire")) && self.words[3] & HDSEL != 0 && cr1 & 4 != 0 {
            cr1 & !8
        } else {
            cr1
        }
    }
    #[inline(always)]
    fn enable_ack(&self) -> u32 {
        let cr1 = self.enabled_cr1();
        ((cr1 & 8) << 18) | ((cr1 & 4) << 20)
    }
    /// Only before the scheduler starts. Do not wait for the slow clock in
    /// the DMA abort, line restore or any other runtime path.
    #[inline(always)]
    pub fn initial_setup(&self, io: &mut impl Registers, _clock_plan: bool) -> Ss {
        #[cfg(any(test, feature = "ip-uart-prescale"))]
        if !_clock_plan && self.low_power() {
            use crate::silicon::{g474, h743};
            let (reg, mask) = if self.hw.base == g474::LPUART1.base {
                (g474::RCC + 0x88, 3 << 10)
            } else {
                (h743::RCC + 0x58, 7)
            };
            if io.read(reg) & mask != 0 {
                return Err(SsResult::State);
            }
        }
        self.init(io)?;
        #[cfg(any(test, feature = "ip-uart-prescale"))]
        if self.slow_uart() {
            let ack = self.enable_ack();
            ip::wait_samples::<262144>(io, self.hw.base + 0x1c, ack, ack)?;
        }
        Ok(())
    }
    #[inline(always)]
    pub(crate) fn line_ready(&self, io: &mut impl Registers) -> Ss {
        #[cfg(any(test, feature = "ip-uart-wire"))]
        if self.single_wire() {
            return self.wire_ready(io);
        }
        if self.slow_uart() {
            let ack = self.enable_ack();
            if io.read(self.hw.base + 0x1c) & ack != ack {
                return Err(SsResult::WouldBlock);
            }
        }
        Ok(())
    }
    #[cfg(any(test, feature = "ip-uart-signals"))]
    fn check_signals(&self, io: &mut impl Registers, cr2_addr: u32) -> Ss {
        let [_, _, cr2, cr3, _, _] = self.words;
        let mask = 31 << 15;
        // These two control registers are readable without clearing status or consuming RDR.
        // Check while UE remains clear, before starting the transmitter.
        if cr2 & mask != 0 && (self.hw.ip != Ip::Uart2 || (io.read(cr2_addr) ^ cr2) & mask != 0) {
            return Err(SsResult::Io);
        }
        if cr3 & (1 << 11) != 0 && io.read(cr2_addr + 4) & (1 << 11) == 0 {
            return Err(SsResult::Io);
        }
        Ok(())
    }
    fn uart_init(&self, io: &mut impl Registers) -> Ss {
        let [_, _, cr2, cr3, brr, word] = self.words;
        let cr1 = self.enabled_cr1();
        let valid_baud = if self.low_power() {
            (0x300..=0xfffff).contains(&brr) && cr1 & (1 << 15) == 0 && cr2 & (1 << 14) == 0
        } else {
            brr != 0 && brr <= 65535
        };
        if !valid_baud || cr1 & 12 == 0 || !matches!(word & 511, 127 | 255 | 511) {
            return Err(SsResult::Invalid);
        }
        self.reset(io)?;
        let b = self.hw.base;
        if self.hw.ip == Ip::Uart1 {
            io.write(b + 12, 0);
            io.write(b + 16, cr2);
            io.write(b + 20, cr3);
            #[cfg(any(test, feature = "ip-uart-wire"))]
            self.check_wire(io, b + 20)?;
            #[cfg(any(test, feature = "ip-uart-signals"))]
            self.check_signals(io, b + 16)?;
            io.write(b + 8, brr);
            io.write(b + 12, cr1 | (1 << 13));
        } else {
            io.write(b, 0);
            io.write(b + 4, cr2);
            io.write(b + 8, cr3);
            #[cfg(any(test, feature = "ip-uart-wire"))]
            self.check_wire(io, b + 8)?;
            #[cfg(any(test, feature = "ip-uart-signals"))]
            self.check_signals(io, b + 4)?;
            #[cfg(any(test, feature = "ip-uart-prescale"))]
            if self.slow_uart() {
                let presc = (word >> 20) & 15;
                if presc > 11 {
                    return Err(SsResult::Invalid);
                }
                let register = b + crate::silicon::layout::uart2::PRESC;
                io.write(register, presc);
                if io.read(register) & 15 != presc {
                    return Err(SsResult::Io);
                }
            }
            io.write(b + 12, brr);
            io.write(b, cr1 | 1);
            if self.slow_uart() {
                io.fence();
                if io.read(b + 12) != brr || io.read(b) & 13 != (cr1 | 1) & 13 {
                    return Err(SsResult::Io);
                }
            } else {
                let ack = self.enable_ack();
                ip::wait_samples::<128>(io, b + 0x1c, ack, ack)?;
            }
        }
        Ok(())
    }
    fn uart(&self, io: &mut impl Registers, r: Request) -> Ss<u32> {
        self.line_ready(io)?;
        let b = self.hw.base;
        let legacy = self.hw.ip == Ip::Uart1;
        let rx = b + if legacy { 4 } else { 0x24 };
        let mask = self.words[5] & 511;
        match r.op {
            Operation::UartTx if self.words[1] & 8 != 0 && r.endpoint == 0 && r.value <= mask => {
                #[cfg(any(test, feature = "ip-uart-wire"))]
                if self.single_wire() {
                    self.wire_select(io, true)?;
                    self.wire_ready(io)?;
                }
                if io.read(b + if legacy { 0 } else { 0x1c }) & (1 << 7) == 0 {
                    return Err(SsResult::WouldBlock);
                }
                io.write(b + if legacy { 4 } else { 0x28 }, r.value);
                Ok(0)
            }
            Operation::UartRx if self.words[1] & 4 != 0 && r.endpoint == 0 => {
                #[cfg(any(test, feature = "ip-uart-wire"))]
                if self.single_wire() {
                    self.wire_select(io, false)?;
                    self.wire_ready(io)?;
                }
                let status = io.read(b + if legacy { 0 } else { 0x1c });
                if status & 15 != 0 {
                    if legacy || status & 32 != 0 {
                        let _ = io.read(rx);
                    }
                    if !legacy {
                        io.write(b + 0x20, status & 15)
                    }
                    return Err(if status & 8 != 0 {
                        SsResult::Overflow
                    } else {
                        SsResult::Io
                    });
                }
                if status & 32 == 0 {
                    return Err(SsResult::WouldBlock);
                }
                Ok(io.read(rx) & mask)
            }
            _ => Err(SsResult::Invalid),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        model::{req, Model},
        silicon,
    };
    #[test]
    fn lpuart_uses_full_brr_and_defers_runtime_io_until_ack() {
        for (hw, reg, mask) in [
            (silicon::g474::LPUART1, silicon::g474::RCC + 0x88, 3 << 10),
            (silicon::h743::LPUART1, silicon::h743::RCC + 0x58, 7),
        ] {
            let b = hw.base;
            let mut io = Model::default();
            let mut cfg = Route {
                hw,
                words: [64000000, 12, 0, 0, 853333, 0x1000ff],
            };
            io.map.insert(reg, mask);
            assert_eq!(cfg.initial_setup(&mut io, false), Err(SsResult::State));
            io.map.insert(reg, 0);
            io.map.insert(b + 0x1c, 3 << 21);
            cfg.initial_setup(&mut io, false).unwrap();
            assert_eq!(io.map[&(b + 0x2c)], 1);
            assert_eq!(io.map[&(b + 12)], 853333);
            io.map.insert(b + 0x1c, 128);
            cfg.init(&mut io).unwrap();
            assert_eq!(
                cfg.transfer(&mut io, req(Operation::UartTx, 0, 1)),
                Err(SsResult::WouldBlock)
            );
            assert!(!io.map.contains_key(&(b + 0x28)));
            io.map.insert(b + 0x1c, 128 | (3 << 21));
            cfg.transfer(&mut io, req(Operation::UartTx, 0, 1)).unwrap();
            assert_eq!(io.map[&(b + 0x28)], 1);
            for invalid in [767, 0x100000] {
                cfg.words[4] = invalid;
                assert_eq!(cfg.init(&mut io), Err(SsResult::Invalid));
            }
        }
    }
    #[test]
    fn swapped_inverted_uart_reads_back_before_enable_and_keeps_payload_order() {
        for hw in [
            silicon::f407::USART1,
            silicon::g474::USART1,
            silicon::h743::UART8,
        ] {
            let legacy = hw.ip == Ip::Uart1;
            let b = hw.base;
            let cr1 = if legacy { b + 12 } else { b };
            let status = if legacy { b } else { b + 0x1c };
            let cr2 = if legacy { 0 } else { 31 << 15 };
            let route = Route {
                hw,
                words: [16_000_000, 12, cr2, 1 << 11, 139, 255],
            };
            for reg in [cr1 + 4, cr1 + 8] {
                if reg == cr1 + 4 && legacy {
                    continue;
                }
                let mut io = Model::default();
                io.map.insert(status, 3 << 21);
                io.sequence.insert(reg, [0].into());
                assert_eq!(route.init(&mut io), Err(SsResult::Io));
                assert_eq!(io.map[&cr1], 0);
                route.init(&mut io).unwrap();
                assert_eq!((io.map[&(cr1 + 4)], io.map[&(cr1 + 8)]), (cr2, 1 << 11));
                io.map.insert(status, 0x80);
                route
                    .transfer(&mut io, req(Operation::UartTx, 0, 0x47))
                    .unwrap();
                assert_eq!(io.map[&(b + if legacy { 4 } else { 0x28 })], 0x47);
            }
        }
    }
    #[test]
    fn mapped_uart_versions_enable_only_selected_gate_and_honor_ninth_bit() {
        for hw in [
            silicon::f103::USART3,
            silicon::f407::UART4,
            silicon::g474::USART1,
            silicon::h743::UART8,
        ] {
            let mut io = Model::default();
            let b = hw.base;
            let status = if hw.ip == Ip::Uart1 { b } else { b + 0x1c };
            let data = if hw.ip == Ip::Uart1 { b + 4 } else { b + 0x24 };
            let tx = if hw.ip == Ip::Uart1 { b + 4 } else { b + 0x28 };
            let cfg = Route {
                hw,
                words: [16_000_000, 12 | (1 << 12), 2 << 12, 0, 139, 511],
            };
            io.map.insert(status, 3 << 21);
            cfg.init(&mut io).unwrap();
            assert_eq!(io.map[&hw.enable], 1 << hw.bit);
            assert_eq!(io.map[&hw.reset], 0);
            assert_eq!(
                cfg.transfer(&mut io, req(Operation::UartTx, 0, 0)),
                Err(SsResult::WouldBlock)
            );
            io.map.insert(status, 0xa0);
            cfg.transfer(&mut io, req(Operation::UartTx, 0, 511))
                .unwrap();
            assert_eq!(io.map[&tx], 511);
            io.map.insert(data, 0x7b2);
            assert_eq!(
                cfg.transfer(&mut io, req(Operation::UartRx, 0, 0)),
                Ok(0x1b2)
            );
            assert_eq!(
                cfg.transfer(&mut io, req(Operation::UartTx, 0, 512)),
                Err(SsResult::Invalid)
            );
            assert_eq!(
                cfg.transfer(&mut io, req(Operation::UartTx, 1, 1)),
                Err(SsResult::Invalid)
            );
            assert_eq!(
                cfg.transfer(&mut io, req(Operation::UartRx, 1, 0)),
                Err(SsResult::Invalid)
            );
            io.map.insert(status, 8);
            assert_eq!(
                cfg.transfer(&mut io, req(Operation::UartRx, 0, 0)),
                Err(SsResult::Overflow)
            );
            if hw.ip == Ip::Uart2 {
                assert_eq!(io.map[&(b + 0x20)], 8);
            }
        }
    }
}
