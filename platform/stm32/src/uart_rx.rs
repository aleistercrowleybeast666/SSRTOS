//! A USART RX interrupt can coexist with the dedicated USART2 TX DMA
//! request. This adapter never touches TDR, DMAT or the TX DMA controller.
use super::{ip, Device, Kind, Registers};
use ss_core::{Ss, SsResult};
use ss_driver::uart::Input;

const RE: u32 = 1 << 2;
const RXNEIE: u32 = 1 << 5;
const RXNE: u32 = 1 << 5;
const ORE: u32 = 1 << 3;
const ERRORS: u32 = 0xf;
const REACK: u32 = 1 << 22;
const ACK_SAMPLES: usize = 16;
const ICPR1: u32 = 0xe000_e284;
const ISPR1: u32 = 0xe000_e204;

#[derive(Clone, Copy)]
pub enum Host {
    F103,
    F407,
    G474,
    H743,
}

pub struct Line<R> {
    io: R,
    base: u32,
    irq: u32,
    legacy: bool,
}

impl<R: Registers> Line<R> {
    pub fn new(host: Host, device: Device, io: R) -> Ss<Self> {
        let disconnected = matches!(host, Host::G474 | Host::H743)
            && device.kind == Kind::Usart2
            && device.dma
            && device.mask == 3;
        if !device.enabled || (device.mask != 1 && !disconnected) {
            return Err(SsResult::Unsupported);
        }
        let (base, irq) = match (host, device.kind) {
            (Host::F103, Kind::Usart1) => (0x4001_3800, 37),
            (Host::F407 | Host::H743, Kind::Usart1) => (0x4001_1000, 37),
            (_, Kind::Usart2) => (0x4000_4400, 38),
            _ => return Err(SsResult::Unsupported),
        };
        Ok(Self {
            io,
            base,
            irq,
            legacy: matches!(host, Host::F103 | Host::F407),
        })
    }

    pub fn irq(&self) -> u32 {
        self.irq
    }
    // Synchronize the local receiver gate on USART v2 only. Never wait
    // for a character, IDLE or an external line transition. A missed
    // acknowledgment is a failed gate operation, not permission to reuse.
    fn gate(&mut self, enabled: bool) -> Ss {
        if self.legacy {
            return Ok(());
        }
        for _ in 0..ACK_SAMPLES {
            if (self.io.read(self.status()) & REACK != 0) == enabled {
                return Ok(());
            }
        }
        Err(SsResult::Busy)
    }

    fn control(&self) -> u32 {
        self.base + if self.legacy { 12 } else { 0 }
    }
    fn status(&self) -> u32 {
        self.base + if self.legacy { 0 } else { 0x1c }
    }
    fn data(&self) -> u32 {
        self.base + if self.legacy { 4 } else { 0x24 }
    }
}

impl<R: Registers> Input for Line<R> {
    fn arm(&mut self) -> Ss {
        self.stop()?;
        let cr1 = self.control();
        let enabled = if self.legacy { 1 << 13 } else { 1 };
        if self.io.read(cr1) & enabled == 0 {
            return Err(SsResult::State);
        }
        self.io.update(cr1, 0, RE);
        self.io.fence();
        if let Err(e) = self.gate(true) {
            self.io.update(cr1, RE, 0);
            return Err(e);
        }
        ip::enable_irq(&mut self.io, self.irq);
        self.io.update(cr1, 0, RXNEIE);
        self.io.fence();
        if self.io.read(cr1) & (RE | RXNEIE) != RE | RXNEIE {
            return Err(SsResult::Fault);
        }
        Ok(())
    }

    fn stop(&mut self) -> Ss {
        let cr1 = self.control();
        self.io.update(cr1, RE | RXNEIE, 0);
        self.io.fence();
        if self.io.read(cr1) & (RE | RXNEIE) != 0 {
            return Err(SsResult::Busy);
        }
        self.gate(false)?;
        // SR then DR on F1/F4, ISR/RDR and W1C on G4/H7. Discard bytes
        // from the old reader before enabling the next one.
        let _ = self.receive();
        let bit = 1 << (self.irq - 32);
        self.io.write(ICPR1, bit);
        self.io.fence();
        if self.io.read(ISPR1) & bit != 0 {
            return Err(SsResult::Busy);
        }
        Ok(())
    }

    fn receive(&mut self) -> Ss<u8> {
        let status = self.io.read(self.status());
        if status & ERRORS != 0 {
            if self.legacy || status & RXNE != 0 {
                let _ = self.io.read(self.data());
            }
            if !self.legacy {
                self.io.write(self.base + 0x20, status & ERRORS);
            }
            return Err(if status & ORE != 0 {
                SsResult::Overflow
            } else {
                SsResult::Io
            });
        }
        if status & RXNE == 0 {
            return Err(SsResult::WouldBlock);
        }
        Ok(self.io.read(self.data()) as u8)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Model, D};

    #[test]
    fn selected_routes_clear_only_their_own_pending_bit_and_preserve_tx() {
        for host in [Host::F103, Host::F407, Host::G474, Host::H743] {
            for kind in [Kind::Usart1, Kind::Usart2] {
                let line = Line::new(host, Device { kind, ..D }, Model::default());
                if matches!(host, Host::G474) && kind == Kind::Usart1 {
                    assert!(line.is_err());
                    continue;
                }
                let mut l = line.unwrap();
                assert_eq!(l.irq(), if kind == Kind::Usart1 { 37 } else { 38 });
                let cr = l.control();
                let base = l.base;
                let tx = (1 << 3) | if l.legacy { 1 << 13 } else { 1 };
                let request = base + if l.legacy { 0x14 } else { 8 };
                l.io.map.insert(cr, tx | RE);
                l.io.map.insert(request, 1 << 7);
                l.io.map.insert(ISPR1, (1 << (l.irq - 32)) | 0x8000_0000);
                l.io.w1c.insert(ICPR1, ISPR1);
                if !l.legacy {
                    l.io.sequence.insert(l.status(), [0, 0, 0, REACK].into());
                }
                l.arm().unwrap();
                assert_eq!(l.io.map[&ISPR1], 0x8000_0000);
                assert_eq!(l.io.map[&cr], tx | RE | RXNEIE);
                assert_eq!(l.io.map[&request], 1 << 7);
                let sr = l.status();
                let dr = l.data();
                assert_eq!(l.receive(), Err(SsResult::WouldBlock));
                l.io.map.insert(sr, RXNE);
                l.io.map.insert(dr, 0x1a5);
                assert_eq!(l.receive(), Ok(0xa5));
                l.io.map.insert(sr, RXNE | ORE);
                assert_eq!(l.receive(), Err(SsResult::Overflow));
                if !l.legacy {
                    assert_eq!(l.io.map[&(base + 0x20)], ORE);
                }
                l.io.map.insert(sr, RXNE | 2);
                assert_eq!(l.receive(), Err(SsResult::Io));
                l.io.map.insert(sr, 0);
                l.stop().unwrap();
                assert_eq!(l.io.map[&cr], tx);
                assert_eq!(l.io.map[&request], 1 << 7);
            }
        }
    }

    #[test]
    fn disconnected_rx_polarity_only_changes_before_enabling_v2_uart() {
        let base = 0x4000_4400;
        let mut io = Model::default();
        io.map.insert(base + 0x1c, 3 << 21);
        ip::uart_v2_init(&mut io, base, 16_000_000, 115200, true).unwrap();
        assert_eq!(
            io.trace[..4],
            [(base, 0), (base + 4, 1 << 16), (base + 12, 139), (base, 13)]
        );
        io.trace.clear();
        io.map.insert(base + 4, 0);
        ip::uart_v2_init(&mut io, base, 16_000_000, 115200, false).unwrap();
        assert!(!io.trace.iter().any(|(r, _)| *r == base + 4));
        io.sequence.insert(base + 4, [0, 0].into());
        assert_eq!(
            ip::uart_v2_init(&mut io, base, 16_000_000, 115200, true),
            Err(SsResult::Fault)
        );
        assert_eq!(io.map[&base], 0);
        let d = Device {
            dma: true,
            mask: 3,
            ..D
        };
        for host in [Host::G474, Host::H743] {
            assert!(Line::new(host, d, Model::default()).is_ok());
            assert!(Line::new(host, Device { dma: false, ..d }, Model::default()).is_err());
        }
        assert!(Line::new(Host::F407, d, Model::default()).is_err());
    }

    #[test]
    fn v2_receiver_acknowledgment_is_bounded_and_mandatory() {
        let mut l = Line::new(Host::G474, D, Model::default()).unwrap();
        l.io.map.insert(l.control(), 1 | (1 << 3));
        l.io.map.insert(l.status(), REACK);
        assert_eq!(l.stop(), Err(SsResult::Busy));
        assert_eq!(l.io.reads, 2 + ACK_SAMPLES);
        l.io.map.insert(l.status(), 0);
        assert_eq!(l.arm(), Err(SsResult::Busy));
        assert_eq!(l.io.map[&l.control()], 1 | (1 << 3));
        assert!(!l.io.map.contains_key(&0xe000_e104));
    }

    #[test]
    fn refuse_non_uart_and_failed_mask_acknowledgment() {
        for d in [
            Device {
                kind: Kind::Spi1,
                ..D
            },
            Device {
                enabled: false,
                ..D
            },
            Device { mask: 0, ..D },
        ] {
            assert!(Line::new(Host::F407, d, Model::default()).is_err());
        }
        let mut line = Line::new(Host::F407, D, Model::default()).unwrap();
        line.io.map.insert(ISPR1, 1 << 6);
        assert_eq!(line.stop(), Err(SsResult::Busy));
        line.io.map.insert(ISPR1, 0);
        assert_eq!(line.arm(), Err(SsResult::State));
    }
}

#[cfg(test)]
mod dma_tests;
