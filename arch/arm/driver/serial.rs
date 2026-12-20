//! Copy-only SVC adapters. The exception path is serialized by PRIMASK.
//! The caller's identity always comes from the active thread definition.
use super::*;

const PACKET_BYTES: usize = 4 + 64;

struct Output(usize);

impl Output {
    fn check(rt: &Runtime, frame: usize, address: u32) -> Ss<Self> {
        let address = address as usize;
        rt.output_word(rt.actual, frame, address)?;
        if !rt.saved[rt.actual].contains(address, PACKET_BYTES) {
            return Err(SsResult::Denied);
        }
        Ok(Self(address))
    }
    fn deliver(self, bytes: &[u8]) {
        // SAFETY: Output is constructed only after checking the entire
        // aligned stack record above the exception frame. The publisher
        // supplies at most 64 initialized, disjoint kernel-owned bytes.
        unsafe {
            core::ptr::copy_nonoverlapping(bytes.as_ptr(), (self.0 + 4) as *mut u8, bytes.len());
        }
        write(self.0, bytes.len() as u32);
    }
}

#[cfg(ss_bus)]
pub(super) type BusService = ss_driver::bus::Service<ss_stm32::bus::Controller<'static, Io>>;

#[cfg(ss_bus)]
pub(super) const fn service() -> BusService {
    #[cfg(ss_f103)]
    let host = ss_stm32::bus::Host::F103;
    #[cfg(ss_f407)]
    let host = ss_stm32::bus::Host::F407;
    BusService::new(
        ss_stm32::bus::Controller::new(host, Io, &DEVICES),
        BUS_MAX_TICKS,
    )
}

#[cfg(ss_bus)]
impl Runtime {
    pub(crate) fn bus_tick(&mut self) {
        for service in &mut self.driver.buses {
            service.tick(&mut self.driver.manager, self.core.now());
        }
    }

    pub(super) fn bus_call(&mut self, frame: usize, op: u32, device: u16, arg: u32) -> Ss<u32> {
        let index = BUS_IDS
            .iter()
            .position(|&id| id == device)
            .ok_or(SsResult::Unsupported)?;
        let ptr = read(frame + 8);
        let thread = self.actual as u8;
        let owner = u16::from(THREADS[self.actual].app);
        let now = self.core.now();
        let token = ss_driver::Transaction {
            owner,
            thread,
            device,
            generation: arg,
        };
        match op {
            150 | 151 => {
                let request = ss_driver::bus::Transfer {
                    bus: if op == 150 {
                        ss_driver::bus::Bus::Spi
                    } else {
                        ss_driver::bus::Bus::I2c
                    },
                    owner,
                    thread,
                    device,
                    endpoint: arg,
                    receive: 0,
                    timeout: read(frame + 12),
                };
                self.start_bus(frame, index, ptr as usize, request)?;
            }
            152 => {
                let out = Output::check(self, frame, ptr)?;
                self.driver.buses[index].poll(&mut self.driver.manager, token, now, |data| {
                    out.deliver(data)
                })?;
            }
            153 => self.driver.buses[index].cancel(&mut self.driver.manager, token)?,
            _ => return Err(SsResult::Invalid),
        }
        Ok(0)
    }

    fn start_bus(
        &mut self,
        frame: usize,
        index: usize,
        ptr: usize,
        mut request: ss_driver::bus::Transfer,
    ) -> Ss {
        const HEADER: usize = 12;
        self.output_word(self.actual, frame, ptr)?;
        if !self.saved[self.actual].contains(ptr, HEADER + ss_driver::bus::CAPACITY) {
            return Err(SsResult::Denied);
        }
        let n = read(ptr) as usize;
        request.receive = read(ptr + 4) as usize;
        if n > ss_driver::bus::CAPACITY {
            return Err(SsResult::Invalid);
        }
        let mut tx = [0u8; ss_driver::bus::CAPACITY];
        // SAFETY: the validated range includes both lengths, the result
        // field and the entire byte array. Copy only the declared prefix.
        unsafe {
            core::ptr::copy_nonoverlapping((ptr + HEADER) as *const u8, tx.as_mut_ptr(), n);
        }
        let generation = self.driver.buses[index].start(
            &mut self.driver.manager,
            &GRANTS,
            request,
            &tx[..n],
            self.core.now(),
        )?;
        write(ptr + 8, generation);
        Ok(())
    }
}

#[cfg(ss_uart_rx)]
fn line() -> Ss<ss_stm32::uart_rx::Line<Io>> {
    use ss_stm32::uart_rx::{Host, Line};
    #[cfg(ss_f103)]
    let host = Host::F103;
    #[cfg(ss_f407)]
    let host = Host::F407;
    #[cfg(ss_g474)]
    let host = Host::G474;
    #[cfg(ss_h743)]
    let host = Host::H743;
    Line::new(host, DEVICES[RX_DEVICE as usize], Io)
}

#[cfg(ss_uart_rx)]
pub(super) fn rx_owner(owner: u8) -> bool {
    GRANTS.iter().any(|g| {
        g.exclusive
            && g.check(owner.into(), RX_DEVICE, ss_kernel::protection::READ, 0, 0)
                .is_ok()
    })
}

#[cfg(ss_uart_rx)]
impl Devices {
    pub(crate) fn start_rx(&mut self) -> Ss {
        self.rx.start(&mut line()?)
    }

    #[cfg(ss_lifecycle)]
    pub(crate) fn restore_rx(&mut self, owner: u8) -> Ss {
        if rx_owner(owner) {
            self.start_rx()?;
        }
        Ok(())
    }

    pub(super) fn stop_rx(&mut self) -> Ss {
        self.rx.stop(&mut line()?)
    }

    pub(super) fn rx_irq(&mut self, irq: u32) -> Ss {
        let mut line = line()?;
        if line.irq() != irq {
            return Err(SsResult::Invalid);
        }
        self.rx.irq(&mut line)
    }
}

#[cfg(ss_uart_rx)]
impl Runtime {
    pub(super) fn receive_uart(&mut self, frame: usize, op: u32, ptr: u32) -> Ss<u32> {
        if !rx_owner(THREADS[self.actual].app) {
            return Err(SsResult::Denied);
        }
        // RX has independent storage and never changes TX state, even while
        // the same USART has an outstanding transmit DMA transaction.
        if op == 83 {
            self.output_word(self.actual, frame, ptr as usize)?;
            let mut byte = [0u8; 1];
            self.driver.rx.read(&mut line()?, &mut byte)?;
            write(ptr as usize, byte[0] as u32);
        } else {
            let out = Output::check(self, frame, ptr)?;
            let mut bytes = [0u8; ss_driver::uart::CAPACITY];
            let n = self.driver.rx.read(&mut line()?, &mut bytes)?;
            out.deliver(&bytes[..n]);
        }
        Ok(0)
    }
}
