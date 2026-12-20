#![no_std]
include!(env!("SS_APP_CONFIG"));

use ss::{comm, driver::Device, Error, Result};

fn sensor(bus: Device) -> Result<u32> {
    // Register pointer 0, then a repeated START and a big-endian word.
    let ticket = bus.i2c_start(0x48, &[0], 2, 20)?;
    loop {
        match bus.bus_poll_try(ticket) {
            Ok(packet) => {
                let [hi, lo] = packet.bytes() else {
                    return Err(Error::IO);
                };
                return Ok(u32::from(u16::from_be_bytes([*hi, *lo])));
            }
            Err(Error::WOULD_BLOCK) => {
                if let Err(e) = ss::yield_now() {
                    bus.bus_cancel(ticket)?;
                    return Err(e);
                }
            }
            Err(e) => return Err(e),
        }
    }
}

fn request(key: u8) -> Result<u32> {
    match key {
        b'1' => sensor(HANDLE_I2C1),
        b'2' => sensor(HANDLE_I2C2),
        b'S' => {
            // Exactly one outstanding request. The C responder returns
            // either a 24-bit ID or the original 32-bit error bit pattern.
            comm::send(IPC_REQUEST, u32::from(key), 0)?;
            comm::receive(IPC_REPLY, ss::FOREVER)
        }
        _ => Err(Error::INVALID),
    }
}

fn reply(key: u8, value: Result<u32>) -> Result {
    const HEX: &[u8; 16] = b"0123456789ABCDEF";
    let bits = value.unwrap_or_else(|e| e.0 as u32);
    let mut line = *b"?=00000000\r\n";
    line[0] = key;
    for (i, digit) in line[2..10].iter_mut().enumerate() {
        *digit = HEX[((bits >> (28 - i * 4)) & 15) as usize];
    }
    HANDLE_USART2.transmit_async(&line, 20)?;
    loop {
        match HANDLE_USART2.completion_try() {
            Err(Error::EMPTY) => ss::sleep(1)?,
            status => return status,
        }
    }
}

fn serve() -> Result {
    loop {
        match HANDLE_USART2.uart_read_try() {
            Ok(packet) => {
                for &key in packet.bytes() {
                    match key {
                        b'S' | b'1' | b'2' => reply(key, request(key))?,
                        b'\r' | b'\n' => {}
                        _ => reply(b'?', Err(Error::INVALID))?,
                    }
                }
            }
            Err(Error::WOULD_BLOCK) => ss::sleep(1)?,
            Err(e @ (Error::OVERFLOW | Error::IO)) => reply(b'!', Err(e))?,
            Err(e) => return Err(e),
        }
    }
}

#[no_mangle]
pub extern "C" fn Console_Run() {
    // A terminal UART failure ends this thread. No command is replayed.
    let _ = serve();
}
