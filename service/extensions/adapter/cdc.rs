//! Compiled into the selected application only, with the same SDK veneers
//! used by direct packet owners. No class callbacks run in exception context.
#![no_std]

use ss::driver::{Device, UsbCommand};
use ss_extensions::usb::{self, Command, Transport};
pub use ss_extensions::usb::{Action, Event, Result, UsbError};

pub struct Controller(Device);
pub type Port<'a> = usb::Port<'a, Controller>;

fn fault(error: ss::Error) -> UsbError {
    match error {
        ss::Error::WOULD_BLOCK => UsbError::WouldBlock,
        ss::Error::OVERFLOW => UsbError::BufferOverflow,
        ss::Error::INVALID => UsbError::InvalidEndpoint,
        ss::Error::UNSUPPORTED => UsbError::Unsupported,
        _ => UsbError::InvalidState,
    }
}

impl Transport for Controller {
    fn control(&self, command: Command, arg: u32) -> Result<u32> {
        // Cargo and the bare application may have separate ss-core crate
        // identities. Validate the shared numeric ABI instead of transmuting.
        let command = UsbCommand::try_from(command as u32).map_err(|_| UsbError::Unsupported)?;
        self.0.usb_control(command, arg).map_err(fault)
    }
    fn transmit(&self, ep: u8, packet: &[u8]) -> Result<()> {
        self.0.usb_write_try(ep, packet).map_err(fault)
    }
    fn receive(&self, ep: u8, packet: &mut [u8]) -> Result<usize> {
        let cap = u8::try_from(packet.len()).map_err(|_| UsbError::BufferOverflow)?;
        let p = self.0.usb_read_try(ep, cap).map_err(fault)?;
        packet[..p.bytes().len()].copy_from_slice(p.bytes());
        Ok(p.bytes().len())
    }
}

pub fn with_port<R>(
    device: Device,
    vid: u16,
    pid: u16,
    run: impl FnOnce(&mut Port<'_>) -> Result<R>,
) -> Result<R> {
    usb::with_port(Controller(device), vid, pid, run)
}

#[repr(C)]
pub struct Packet {
    length: u32,
    data: [u8; 64],
}
#[repr(C)]
pub struct Frame {
    flags: u32,
    baud: u32,
    rx: Packet,
    tx: Packet,
}
type Work = unsafe extern "C" fn(*mut Frame, *mut core::ffi::c_void) -> u32;

/// # Safety
/// The C caller supplies a valid callback and context, both live until
/// return. A callback must not retain the pointer to the per-turn frame.
#[no_mangle]
pub unsafe extern "C" fn ss_service_usb_cdc_run(
    device: u16,
    vid: u16,
    pid: u16,
    work: Option<Work>,
    user: *mut core::ffi::c_void,
) -> ss::SsResult {
    use ss::SsResult as Status;
    let Some(work) = work else {
        return Status::Invalid;
    };
    if matches!(vid, 0 | 0xffff) || matches!(pid, 0 | 0xffff) {
        return Status::Invalid;
    }
    let outcome = with_port(Device(device), vid, pid, |port| {
        port.run(
            |e, output| {
                let mut frame = Frame {
                    flags: u32::from(e.ready)
                        | (u32::from(e.dtr) << 1)
                        | (u32::from(e.received.is_some()) << 2)
                        | (u32::from(e.tx_ready) << 3),
                    baud: e.baud,
                    rx: Packet {
                        length: 0,
                        data: [0; 64],
                    },
                    tx: Packet {
                        length: 0,
                        data: [0; 64],
                    },
                };
                if let Some(bytes) = e.received {
                    frame.rx.length = bytes.len() as u32;
                    frame.rx.data[..bytes.len()].copy_from_slice(bytes);
                }
                // SAFETY: frame is initialized for this call and is never lent to
                // the bus. user is passed through unchanged under the C contract.
                match unsafe { work(&mut frame, user) } {
                    0 => Ok(Action::Continue),
                    1 => {
                        *output = frame.tx.data;
                        Ok(Action::Send(frame.tx.length as usize))
                    }
                    2 => Ok(Action::Stop),
                    _ => Err(UsbError::Unsupported),
                }
            },
            || ss::sleep(1).map_err(fault),
        )
    });
    match outcome {
        Ok(()) => Status::Ok,
        Err(UsbError::WouldBlock) => Status::WouldBlock,
        Err(UsbError::BufferOverflow) => Status::Overflow,
        Err(UsbError::Unsupported) => Status::Invalid,
        Err(_) => Status::Io,
    }
}
