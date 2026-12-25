//! Application-owned full-speed CDC-ACM class. The trusted adapter handles
//! individual packets and typed controls. It never parses USB descriptors.
use core::sync::atomic::{AtomicBool, Ordering};
use ss_core::usb as wire;
pub use ss_core::usb::Command;
use usb_device::{
    bus::{PollResult, UsbBus, UsbBusAllocator},
    device::{UsbDevice, UsbDeviceBuilder, UsbDeviceState, UsbVidPid},
    endpoint::{EndpointAddress, EndpointType},
    UsbDirection,
};
pub use usb_device::{Result, UsbError};
use usbd_serial::CdcAcmClass;

/// Synchronous transport. No setup parser or application pointers belong
/// in the peripheral driver. A read may be shorter than the supplied slice.
pub trait Transport: Sync {
    fn control(&self, command: Command, arg: u32) -> Result<u32>;
    fn transmit(&self, endpoint: u8, packet: &[u8]) -> Result<()>;
    fn receive(&self, endpoint: u8, packet: &mut [u8]) -> Result<usize>;
}

struct Bus<T: Transport> {
    io: T,
    allocated: u8,
    attached: AtomicBool,
    failed: AtomicBool,
}

impl<T: Transport> Bus<T> {
    fn command(&self, cmd: Command, value: u32) -> u32 {
        // Several UsbBus callbacks have no error return. Preserve the first
        // transport failure until the application drops this session.
        if self.failed.load(Ordering::Relaxed) {
            return 0;
        }
        match self.io.control(cmd, value) {
            Ok(value) => value,
            Err(_) => {
                self.failed.store(true, Ordering::Relaxed);
                0
            }
        }
    }

    fn check(&self) -> Result<()> {
        if self.failed.load(Ordering::Relaxed) {
            Err(UsbError::InvalidState)
        } else {
            Ok(())
        }
    }

    fn reserved(&self, address: EndpointAddress) -> bool {
        let bit = address.index() + if address.is_in() { 4 } else { 0 };
        address.index() <= 2 && self.allocated & (1 << bit) != 0
    }
}

impl<T: Transport> Drop for Bus<T> {
    fn drop(&mut self) {
        if self.attached.load(Ordering::Relaxed) {
            let _ = self.io.control(Command::Detach, 0);
        }
    }
}

impl<T: Transport> UsbBus for Bus<T> {
    fn alloc_ep(
        &mut self,
        direction: UsbDirection,
        requested: Option<EndpointAddress>,
        kind: EndpointType,
        max_packet_size: u16,
        _interval: u8,
    ) -> Result<EndpointAddress> {
        let index = match (kind, direction, max_packet_size) {
            (EndpointType::Control, _, 64) => 0,
            (EndpointType::Interrupt, UsbDirection::In, 8) => 1,
            (EndpointType::Bulk, _, 64) => 2,
            _ => return Err(UsbError::Unsupported),
        };
        let ep = EndpointAddress::from_parts(index, direction);
        if requested.is_some_and(|r| r != ep) || self.reserved(ep) {
            return Err(UsbError::InvalidEndpoint);
        }
        self.allocated |= 1 << (index + if ep.is_in() { 4 } else { 0 });
        Ok(ep)
    }

    fn enable(&mut self) {
        if self.allocated != 0x75 || self.attached.load(Ordering::Relaxed) {
            self.failed.store(true, Ordering::Relaxed);
            return;
        }
        self.command(Command::Attach, 0);
        self.attached.store(self.check().is_ok(), Ordering::Relaxed);
    }

    fn reset(&self) {
        self.command(Command::BusReset, 0);
    }
    fn set_device_address(&self, addr: u8) {
        self.command(Command::SetAddress, u32::from(addr));
    }
    fn write(&self, ep: EndpointAddress, buf: &[u8]) -> Result<usize> {
        self.check()?;
        if !ep.is_in() || !self.reserved(ep) {
            return Err(UsbError::InvalidEndpoint);
        }
        if buf.len() > if ep.index() == 1 { 8 } else { 64 } {
            return Err(UsbError::BufferOverflow);
        }
        self.io.transmit(ep.into(), buf)?;
        Ok(buf.len())
    }

    fn read(&self, ep: EndpointAddress, buf: &mut [u8]) -> Result<usize> {
        self.check()?;
        if ep.is_in() || !self.reserved(ep) {
            return Err(UsbError::InvalidEndpoint);
        }
        let size = buf.len().min(64);
        let n = self.io.receive(ep.into(), &mut buf[..size])?;
        if n > size {
            return Err(UsbError::BufferOverflow);
        }
        Ok(n)
    }

    fn set_stalled(&self, ep: EndpointAddress, stalled: bool) {
        if self.reserved(ep) {
            self.command(
                if stalled {
                    Command::Stall
                } else {
                    Command::Unstall
                },
                u32::from(u8::from(ep)),
            );
        }
    }

    fn is_stalled(&self, ep: EndpointAddress) -> bool {
        self.reserved(ep) && self.command(Command::Stalled, u32::from(u8::from(ep))) != 0
    }

    fn suspend(&self) {
        self.command(Command::Suspend, 0);
    }
    fn resume(&self) {
        self.command(Command::Resume, 0);
    }

    fn poll(&self) -> PollResult {
        match self.command(Command::Poll, 0) {
            0 => PollResult::None,
            wire::RESET => PollResult::Reset,
            wire::SUSPEND => PollResult::Suspend,
            wire::RESUME => PollResult::Resume,
            bits if bits & !(wire::DATA_OUT | wire::IN_COMPLETE | wire::SETUP) == 0 => {
                PollResult::Data {
                    ep_out: (bits & wire::DATA_OUT) as u16,
                    ep_in_complete: ((bits & wire::IN_COMPLETE) >> 8) as u16,
                    ep_setup: ((bits & wire::SETUP) >> 16) as u16,
                }
            }
            _ => {
                self.failed.store(true, Ordering::Relaxed);
                PollResult::None
            }
        }
    }
}

/// A single session borrows a stack-local endpoint allocator. USB setup,
/// descriptor replies and line coding run in the application thread.
pub struct Port<'a, T: Transport> {
    device: UsbDevice<'a, Bus<T>>,
    serial: CdcAcmClass<'a, Bus<T>>,
    configured: bool,
}

/// Create exactly one CDC function. VID and PID must be appropriate for the
/// intended use. Dropping the allocator disconnects even after a bus error.
pub fn with_port<T: Transport, R>(
    io: T,
    vid: u16,
    pid: u16,
    run: impl FnOnce(&mut Port<'_, T>) -> Result<R>,
) -> Result<R> {
    if matches!(vid, 0 | 0xffff) || matches!(pid, 0 | 0xffff) {
        return Err(UsbError::Unsupported);
    }
    let allocator = UsbBusAllocator::new(Bus {
        io,
        allocated: 0,
        attached: AtomicBool::new(false),
        failed: AtomicBool::new(false),
    });
    let serial = CdcAcmClass::new(&allocator, 64);
    let device = UsbDeviceBuilder::new(&allocator, UsbVidPid(vid, pid))
        .device_class(0x02)
        .max_packet_size_0(64)
        .map_err(|_| UsbError::Unsupported)?
        .build();
    device.bus().check()?;
    let mut port = Port {
        device,
        serial,
        configured: false,
    };
    let result = run(&mut port);
    // Drop is the fallback for construction errors. Surface a failed disconnect
    // to the caller even when the application chose to stop successfully.
    let bus = port.device.bus();
    bus.io.control(Command::Detach, 0)?;
    bus.attached.store(false, Ordering::Relaxed);
    result
}

impl<T: Transport> Port<'_, T> {
    /// Poll frequently enough for enumeration. Allow bulk traffic only
    /// after the host has selected the configuration. Suspend preserves it.
    pub fn poll(&mut self) -> Result<bool> {
        self.device.poll(&mut [&mut self.serial]);
        self.device.bus().check()?;
        if self.device.state() == UsbDeviceState::Suspend {
            return Ok(false);
        }
        let configured = self.device.state() == UsbDeviceState::Configured;
        if configured != self.configured {
            self.device
                .bus()
                .command(Command::Configure, u32::from(configured));
            self.device.bus().check()?;
            self.configured = configured;
        }
        Ok(configured)
    }

    pub fn dtr(&self) -> bool {
        self.serial.dtr()
    }
    pub fn baud_rate(&self) -> u32 {
        self.serial.line_coding().data_rate()
    }

    pub fn read(&mut self, buf: &mut [u8; 64]) -> Result<usize> {
        if self.device.state() != UsbDeviceState::Configured {
            return Err(UsbError::WouldBlock);
        }
        self.serial.read_packet(buf)
    }

    /// Send exactly one packet. The application must send a zero-length
    /// packet after a full packet if it terminates the current transfer.
    pub fn write(&mut self, buf: &[u8]) -> Result<usize> {
        if self.device.state() != UsbDeviceState::Configured {
            return Err(UsbError::WouldBlock);
        }
        self.serial.write_packet(buf)
    }
}

/// One scheduling turn of the optional CDC worker. No buffer survives
/// a reset or a deconfiguration. The caller may stop even under backpressure.
#[derive(Default)]
struct Pump {
    pending: Option<([u8; 64], usize)>,
}

pub struct Event<'a> {
    pub ready: bool,
    pub tx_ready: bool,
    pub dtr: bool,
    pub baud: u32,
    pub received: Option<&'a [u8]>,
}

pub enum Action {
    Continue,
    Send(usize),
    Stop,
}

impl Pump {
    /// Poll once, service at most one received packet and one queued
    /// transmission. If send is busy keep the exact old bytes for retry.
    fn step<T: Transport>(
        &mut self,
        port: &mut Port<'_, T>,
        work: impl FnOnce(Event<'_>, &mut [u8; 64]) -> Result<Action>,
    ) -> Result<bool> {
        let ready = port.poll()?;
        if !port.configured {
            self.pending = None;
        }
        let mut input = [0; 64];
        let tx_ready = ready && self.pending.is_none();
        let received = if tx_ready {
            match port.read(&mut input) {
                Ok(n) => Some(&input[..n]),
                Err(UsbError::WouldBlock) => None,
                Err(e) => return Err(e),
            }
        } else {
            None
        };
        let event = Event {
            ready,
            tx_ready,
            dtr: ready && port.dtr(),
            baud: port.baud_rate(),
            received,
        };
        let mut output = [0; 64];
        match work(event, &mut output)? {
            Action::Stop => return Ok(false),
            Action::Continue => {}
            Action::Send(n) if n > 64 => return Err(UsbError::BufferOverflow),
            Action::Send(_) if !tx_ready => return Err(UsbError::WouldBlock),
            Action::Send(n) => self.pending = Some((output, n)),
        }
        if ready {
            if let Some((ref bytes, n)) = self.pending {
                match port.write(&bytes[..n]) {
                    Ok(m) if m == n => self.pending = None,
                    Ok(_) => return Err(UsbError::InvalidState),
                    Err(UsbError::WouldBlock) => {}
                    Err(e) => return Err(e),
                }
            }
        }
        Ok(true)
    }
}

impl<T: Transport> Port<'_, T> {
    /// Run until the callback stops the thread's session or a transport
    /// error occurs. The pause callback must actually yield (for example,
    /// one scheduler tick). Lower-level direct polling remains available.
    pub fn run(
        &mut self,
        mut work: impl FnMut(Event<'_>, &mut [u8; 64]) -> Result<Action>,
        mut pause: impl FnMut() -> Result<()>,
    ) -> Result<()> {
        let mut p = Pump::default();
        while p.step(self, &mut work)? {
            pause()?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests;
