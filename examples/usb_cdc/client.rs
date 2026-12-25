#![no_std]
use ss::driver::Device;
use ss_cdc::{with_port, Action, UsbError};

// Set authorized identifiers before attaching to the host.
const VID: u16 = 0;
const PID: u16 = 0;

#[no_mangle]
pub extern "C" fn Client_Run() {
    // The sole configured device has index zero.
    let _ = with_port(Device(0), VID, PID, |port| {
        port.run(
            |e, out| {
                if let Some(data) = e.received {
                    out[..data.len()].copy_from_slice(data);
                    return Ok(Action::Send(data.len()));
                }
                Ok(Action::Continue)
            },
            || ss::sleep(1).map_err(|_| UsbError::InvalidState),
        )
    });
}
