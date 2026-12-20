//! Nonblocking regular ADC conversions at the platform's boot clock.
//! Single-shot only. The platform never enables ADC DMA, interrupts,
//! continuous triggering or a conversion with an application destination.
use super::{f103, f407, g474, h743, Device, Kind, Registers};
use ss_core::{Ss, SsResult};
use ss_driver::adc::{Completion, Converter};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Host {
    F103,
    F407,
    G474,
    H743,
}

pub struct Port<R> {
    host: Host,
    base: u32,
    mask: u16,
    reference: u32,
    io: R,
}

impl<R: Registers> Port<R> {
    pub fn new(host: Host, device: Device, io: R) -> Ss<Self> {
        if !device.enabled || device.dma || device.outputs != 1 {
            return Err(SsResult::Unsupported);
        }
        let base = match (host, device.kind) {
            (Host::F103, Kind::Adc1) => f103::ADC,
            (Host::F407, Kind::Adc1) => f407::ADC,
            (Host::G474, Kind::Adc1) => g474::ADC,
            (Host::H743, Kind::Adc3) if device.mask == 0 => h743::ADC3,
            _ => return Err(SsResult::Unsupported),
        };
        Ok(Self {
            host,
            base,
            mask: device.mask,
            reference: device.parameter,
            io,
        })
    }

    fn channel(&self, channel: u32) -> bool {
        let reference = match self.host {
            Host::F103 | Host::F407 => 17,
            Host::G474 => 18,
            Host::H743 => 19,
        };
        if channel == reference {
            return self.reference == channel;
        }
        let external = match self.host {
            Host::F103 | Host::F407 => channel < 10,
            Host::G474 => (1..=2).contains(&channel),
            Host::H743 => false,
        };
        external && self.mask & (1 << channel) != 0
    }

    fn legacy(&self) -> bool {
        matches!(self.host, Host::F103 | Host::F407)
    }

    fn begin_legacy(&mut self, channel: u32, control: u32) -> Ss {
        let (start, busy) = if self.host == Host::F103 {
            (1 << 22, (1 << 22) | 12)
        } else {
            (1 << 30, 1 << 30)
        };
        if control & busy != 0 || self.io.read(self.base) & 0x12 == 0x10 {
            return Err(SsResult::Busy);
        }
        self.io.write(self.base + 0x34, channel);
        self.io.write(self.base, 0);
        self.io.write(self.base + 8, control | start);
        Ok(())
    }
}

impl<R: Registers> Converter for Port<R> {
    fn begin(&mut self, channel: u32) -> Ss {
        if !self.channel(channel) {
            return Err(SsResult::Invalid);
        }
        let control = self.io.read(self.base + 8);
        if control & 1 == 0 {
            return Err(SsResult::State);
        }
        if self.legacy() {
            return self.begin_legacy(channel, control);
        }
        if control & ((1 << 31) | (1 << 4) | (1 << 2) | (1 << 1)) != 0 {
            return Err(SsResult::Busy);
        }
        self.io.write(self.base + 0x30, channel << 6);
        self.io.write(self.base, 0x1c); // W1C EOC, EOS and OVR
        self.io.write(self.base + 8, control | 4);
        Ok(())
    }

    fn inspect(&mut self) -> Completion {
        let (eoc, overrun, data, clear) = match self.host {
            Host::F103 => (2, 0, 0x4c, 0),
            Host::F407 => (2, 1 << 5, 0x4c, 0),
            Host::G474 | Host::H743 => (4, 1 << 4, 0x40, 0x1c),
        };
        let status = self.io.read(self.base);
        if status & eoc == 0 {
            return Completion::Pending;
        }
        let sample = self.io.read(self.base + data) & 0xfff;
        self.io.write(self.base, clear);
        if status & overrun == 0 {
            Completion::Ready(sample as u16)
        } else {
            Completion::Overrun
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{Model, D};

    const PROFILES: [(Host, Kind, u32, u32); 4] = [
        (Host::F103, Kind::Adc1, 0x4001_2400, 17),
        (Host::F407, Kind::Adc1, 0x4001_2000, 17),
        (Host::G474, Kind::Adc1, 0x5000_0000, 18),
        (Host::H743, Kind::Adc3, 0x5802_6000, 19),
    ];

    #[test]
    fn regular_single_shot_one_status_per_unready_call() {
        for (host, kind, base, reference) in PROFILES {
            let d = Device {
                kind,
                mask: 0,
                outputs: 1,
                parameter: reference,
                ..D
            };
            let mut adc = Port::new(host, d, Model::default()).unwrap();
            let ctrl = base + 8;
            let (start, eoc, overrun, data) = match host {
                Host::F103 => (1 << 22, 2, 0, 0x4c),
                Host::F407 => (1 << 30, 2, 1 << 5, 0x4c),
                Host::G474 | Host::H743 => (4, 4, 1 << 4, 0x40),
            };
            if !adc.legacy() {
                adc.io.w1c.insert(base, base);
            }
            assert_eq!(adc.begin(reference + 1), Err(SsResult::Invalid));
            assert_eq!(adc.begin(u32::MAX), Err(SsResult::Invalid));
            assert_eq!(adc.begin(reference), Err(SsResult::State));
            adc.io.map.insert(ctrl, 1 | start);
            assert_eq!(adc.begin(reference), Err(SsResult::Busy));
            assert!(adc.io.trace.is_empty());
            adc.io.map.insert(ctrl, 1);
            adc.begin(reference).unwrap();
            assert_eq!(adc.io.map[&ctrl], 1 | start);
            let channel = if adc.legacy() {
                (base + 0x34, reference)
            } else {
                (base + 0x30, reference << 6)
            };
            assert_eq!(adc.io.trace[0], channel);
            let reads = adc.io.reads;
            for _ in 0..4 {
                assert_eq!(adc.inspect(), Completion::Pending);
            }
            assert_eq!(adc.io.reads - reads, 4);
            adc.io.map.insert(base, eoc);
            adc.io.map.insert(base + data, 0xf36c);
            assert_eq!(adc.inspect(), Completion::Ready(0x36c));
            assert_eq!(adc.inspect(), Completion::Pending);
            if overrun != 0 {
                adc.io.map.insert(base, eoc | overrun);
                assert_eq!(adc.inspect(), Completion::Overrun);
                assert_eq!(adc.inspect(), Completion::Pending);
            }
        }
    }

    #[test]
    fn channel_route_and_disabled_device_checks_are_local() {
        for (host, kind, base, _) in PROFILES {
            let d = Device {
                kind,
                mask: 0,
                outputs: 1,
                parameter: 0,
                ..D
            };
            for bad in [
                Device {
                    enabled: false,
                    ..d
                },
                Device { dma: true, ..d },
                Device {
                    kind: Kind::Usart2,
                    ..d
                },
                Device { outputs: 0, ..d },
            ] {
                assert!(Port::new(host, bad, Model::default()).is_err());
            }
            let mut adc = Port::new(host, d, Model::default()).unwrap();
            for ch in 0..=19 {
                assert_eq!(adc.begin(ch), Err(SsResult::Invalid));
            }
            assert_eq!(adc.io.reads, 0);
            let external = Device { mask: 1 << 1, ..d };
            let p = Port::new(host, external, Model::default());
            if host == Host::H743 {
                assert!(p.is_err());
            } else {
                let mut p = p.unwrap();
                p.io.map.insert(base + 8, 1);
                assert_eq!(p.begin(0), Err(SsResult::Invalid));
                p.begin(1).unwrap();
            }
        }
    }
}
