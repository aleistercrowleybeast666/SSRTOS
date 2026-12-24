//! Copy-only SVC adapters. The exception path is serialized by PRIMASK.
//! The caller's identity always comes from the active thread definition.
use super::*;

#[cfg(ss_uart_ring)]
mod rx;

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
    #[cfg(any(ss_g474, ss_h743, ss_compact_stm32))]
    let host = ss_stm32::bus::Host::Routed;
    let controller = ss_stm32::bus::Controller::new(host, Io, &DEVICES);
    #[cfg(ss_routes)]
    let controller = controller.with_routes(&IP_ROUTES);
    #[cfg(ss_burst)]
    let controller = controller.with_dma(DMA_MAP, &BURST_PLAN);
    BusService::new(controller, BUS_MAX_TICKS)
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
            #[cfg(ss_frame)]
            191..=193 => {
                // Each ABI record must fit the active thread's live stack
                // above the exception frame. No user pointer survives this SVC.
                let addr=ptr as usize;
                let extent=match op {191=>12,192=>72,_=>76};
                self.output_word(self.actual,frame,addr)?;
                if !self.saved[self.actual].contains(addr,extent) {
                    return Err(SsResult::Denied);
                }
                let driver=&mut self.driver;
                let service=&mut driver.buses[index];
                match op {
                    191=>{
                        use ss_driver::bus::{Bus,Transfer};
                        use ss_stm32::silicon::Ip;
                        let d=DEVICES.get(usize::from(device)).ok_or(SsResult::Invalid)?;
                        let Kind::Route(i)=d.kind else {return Err(SsResult::Unsupported)};
                        let bus=match IP_ROUTES.get(i as usize).ok_or(SsResult::State)?.hw.ip {
                            Ip::I2C1|Ip::I2C2=>Bus::I2c,
                            Ip::Spi1|Ip::Spi2|Ip::Spi3=>Bus::Spi,
                            Ip::Uart1|Ip::Uart2 if d.dma=>Bus::Uart,
                            Ip::Uart1|Ip::Uart2=>Bus::UartIrq,
                            _=>return Err(SsResult::Unsupported)
                        };
                        let request=Transfer{device,bus,thread,owner,endpoint:arg,
                            receive:read(addr+4) as usize,timeout:read(frame+12)};
                        let ticket=service.start_frame(&mut driver.manager,&GRANTS,request,read(addr) as usize,now)?;
                        write(addr+8,ticket);
                    }
                    192=>{
                        let offset=read(addr) as usize;
                        let n=read(addr+4) as usize;
                        let mut data=[0u8;ss_driver::bus::CAPACITY];
                        if n>data.len(){return Err(SsResult::Invalid)}
                        // SAFETY: the checked 72-byte record contains both
                        // words and the complete initialized prefix of length n.
                        unsafe {core::ptr::copy_nonoverlapping((addr+8) as *const u8,data.as_mut_ptr(),n);}
                        service.write_frame(&mut driver.manager,token,now,offset,&data[..n])?;
                    }
                    _=>{
                        service.read_frame(&mut driver.manager,token,now,|part|{
                            let n=part.size();
                            // SAFETY: the checked 76-byte stack reply contains
                            // three words and 64 bytes. Fragment::size never
                            // exceeds 64. The source is private to this call.
                            unsafe { core::ptr::copy_nonoverlapping(part.bytes.as_ptr(),(addr+12) as *mut u8,n); }
                            write(addr,part.offset as u32);
                            write(addr+4,part.total as u32);
                            write(addr+8,n as u32);
                        })?;
                    }
                }
            }
            #[cfg(ss_bus_recover)]
            166 => {
                self.output_word(self.actual, frame, ptr as usize)?;
                let request = ss_driver::bus::Transfer {
                    bus: ss_driver::bus::Bus::Recover,
                    owner,
                    thread,
                    device,
                    endpoint: 0,
                    receive: 0,
                    timeout: arg,
                };
                let ticket = self.driver.buses[index].start(
                    &mut self.driver.manager,
                    &GRANTS,
                    request,
                    &[],
                    now,
                )?;
                write(ptr as usize, ticket);
            }
            #[cfg(ss_adc_scan)]
            165 => {
                self.output_word(self.actual, frame, ptr as usize)?;
                let Kind::Route(i) = DEVICES[device as usize].kind else {
                    return Err(SsResult::Unsupported);
                };
                let route = IP_ROUTES.get(i as usize).ok_or(SsResult::State)?;
                let count = route
                    .adc_channels()
                    .ok_or(SsResult::Unsupported)?
                    .count_ones();
                let request = ss_driver::bus::Transfer {
                    bus: ss_driver::bus::Bus::Adc,
                    owner,
                    thread,
                    device,
                    endpoint: 0,
                    receive: count as usize * 2,
                    timeout: arg,
                };
                let ticket = self.driver.buses[index].start(
                    &mut self.driver.manager,
                    &GRANTS,
                    request,
                    &[],
                    now,
                )?;
                write(ptr as usize, ticket);
            }
            #[cfg(ss_dma2d)]
            190 => {
                let ptr = ptr as usize;
                self.output_word(self.actual, frame, ptr)?;
                if !self.saved[self.actual].contains(ptr, 68) {
                    return Err(SsResult::Denied);
                }
                let mut tx = [0u8; ss_driver::bus::CAPACITY];
                // SAFETY: validated 68-byte stack record, descriptor starts
                // after the output word. No pointer survives this call.
                unsafe {
                    core::ptr::copy_nonoverlapping((ptr + 4) as *const u8, tx.as_mut_ptr(), 16);
                }
                let width = u16::from_le_bytes([tx[4], tx[5]]) as usize;
                let (len, receive) = match arg {
                    0 | 1 => (16, 0),
                    2 if (1..=24).contains(&width) => {
                        // SAFETY: at most 48 bytes follow the descriptor.
                        unsafe {
                            core::ptr::copy_nonoverlapping(
                                (ptr + 20) as *const u8,
                                tx[16..].as_mut_ptr(),
                                2 * width,
                            );
                        }
                        (16 + 2 * width, 0)
                    }
                    3 if (1..=32).contains(&width) => (16, 2 * width),
                    _ => return Err(SsResult::Invalid),
                };
                let request = ss_driver::bus::Transfer {
                    bus: ss_driver::bus::Bus::Raster,
                    owner,
                    thread,
                    device,
                    endpoint: arg,
                    receive,
                    timeout: read(frame + 12),
                };
                let ticket = self.driver.buses[index].start(
                    &mut self.driver.manager,
                    &GRANTS,
                    request,
                    &tx[..len],
                    now,
                )?;
                write(ptr, ticket);
            }
            150 | 151 | 164 | 189 => {
                let request = ss_driver::bus::Transfer {
                    bus: if op == 189 {
                        ss_driver::bus::Bus::UartIrq
                    } else if op == 164 {
                        ss_driver::bus::Bus::Uart
                    } else if op == 150 {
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

#[cfg(ss_rx_irq)]
fn line(device: u16) -> Ss<ss_stm32::uart_rx::Line<Io>> {
    #[cfg(not(ss_compact_stm32))]
    use ss_stm32::uart_rx::Host;
    use ss_stm32::uart_rx::Line;
    let d = *DEVICES.get(device as usize).ok_or(SsResult::State)?;
    #[cfg(ss_routes)]
    if let Kind::Route(index) = d.kind {
        return Line::routed(IP_ROUTES.get(index as usize).ok_or(SsResult::State)?, Io);
    }
    #[cfg(ss_f103)]
    let host = Host::F103;
    #[cfg(ss_f407)]
    let host = Host::F407;
    #[cfg(ss_g474)]
    let host = Host::G474;
    #[cfg(ss_h743)]
    let host = Host::H743;
    #[cfg(not(ss_compact_stm32))]
    return Line::new(host, d, Io);
    #[cfg(ss_compact_stm32)]
    Err(SsResult::Unsupported)
}

#[cfg(ss_uart_rx)]
fn rx_owner(owner: u8, device: u16) -> bool {
    GRANTS.iter().any(|g| {
        g.exclusive
            && g.check(owner.into(), device, ss_kernel::protection::READ, 0, 0)
                .is_ok()
    })
}

#[cfg(ss_rx_irq)]
impl Devices {
    pub(crate) fn start_rx(&mut self) -> Ss {
        for (i, &device) in RX_IDS.iter().enumerate() {
            self.rx[i].start(&mut line(device)?)?;
        }
        Ok(())
    }

    #[cfg(ss_lifecycle)]
    pub(crate) fn restore_rx(&mut self, owner: u8) -> Ss {
        for (i, &device) in RX_IDS.iter().enumerate() {
            if rx_owner(owner, device) {
                self.rx[i].start(&mut line(device)?)?;
            }
        }
        Ok(())
    }
    pub(super) fn rx_pending(&self, owner: u8) -> bool {
        RX_IDS
            .iter()
            .enumerate()
            .any(|(i, &device)| rx_owner(owner, device) && self.rx[i].active())
    }
    pub(super) fn stop_rx(&mut self, owner: u8) -> Ss {
        let mut result = Ok(());
        for (i, &device) in RX_IDS.iter().enumerate() {
            if rx_owner(owner, device) {
                result = result.and(line(device).and_then(|mut port| self.rx[i].stop(&mut port)));
            }
        }
        result
    }

    pub(super) fn rx_irq(&mut self, irq: u32) -> Ss {
        for (i, &device) in RX_IDS.iter().enumerate() {
            let mut port = line(device)?;
            if port.irq() == irq {
                return self.rx[i].irq(&mut port);
            }
        }
        Err(SsResult::Invalid)
    }
}

#[cfg(ss_rx_irq)]
impl Runtime {
    pub(super) fn receive_uart(&mut self, frame: usize, op: u32, ptr: u32, device: u16) -> Ss<u32> {
        if !rx_owner(THREADS[self.actual].app, device) {
            return Err(SsResult::Denied);
        }
        let index = RX_IDS
            .iter()
            .position(|&id| id == device)
            .ok_or(SsResult::Invalid)?;
        let mut port = line(device)?;
        // RX has independent storage. It never changes a TX lease.
        if op == 83 {
            self.output_word(self.actual, frame, ptr as usize)?;
            let mut byte = [0u8; 1];
            self.driver.rx[index].read(&mut port, &mut byte)?;
            write(ptr as usize, byte[0] as u32);
        } else {
            let out = Output::check(self, frame, ptr)?;
            let mut bytes = [0u8; ss_driver::uart::CAPACITY];
            let n = self.driver.rx[index].read(&mut port, &mut bytes)?;
            out.deliver(&bytes[..n]);
        }
        Ok(0)
    }
}
