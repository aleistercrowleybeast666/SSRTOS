#![no_std]

use ss::comm::{self, MessageReceiveResult};
include!(env!("SS_APP_CONFIG"));

fn fail(code: u32) -> ! {
    #[cfg(ss_simulation)]
    ss::finish_test(code);
    #[cfg(not(ss_simulation))]
    loop {
        core::hint::black_box(code);
        let _ = ss::sleep(1000);
    }
}

#[no_mangle]
pub extern "C" fn Responder_Run() -> ! {
    let mut round: u32 = 0;
    loop {
        if comm::take(IPC_GO, ss::FOREVER).is_err() || comm::wait_set(IPC_REQUEST, 0) != Ok(3) {
            fail(20);
        }
        let mut data = [0u8; 5];
        let mut bytes = [0u8; 7];
        if comm::receive_message(IPC_REQUEST_PACKET, &mut data[..4])
            != (MessageReceiveResult::TooSmall { required: 5 })
            || comm::receive_message(IPC_REQUEST_PACKET, &mut data)
                != MessageReceiveResult::Received(5)
            || data[..4] != round.to_le_bytes()
            || data[4] != 0x33
            || comm::wait_set(IPC_REQUEST, 0) != Ok(2)
            || comm::read_stream(IPC_REQUEST_BYTES, &mut bytes) != Ok(5)
            || bytes[..5] != data
            || comm::wait_set(IPC_REQUEST, 0) != Err(ss::Error::WOULD_BLOCK)
        {
            fail(21);
        }
        data[4] = 0x55;
        let ok = match round % 5 {
            0 => comm::send_message(IPC_PACKET, &data).is_ok(),
            1 => comm::write_stream(IPC_BYTES, b"ack") == Ok(3),
            2 => comm::send(IPC_MAIL, !round, 0).is_ok(),
            3 => comm::give(IPC_TOKEN).is_ok(),
            _ => comm::post(IPC_FLAGS, 3).is_ok(),
        };
        if !ok {
            fail(22);
        }
        round = round.wrapping_add(1);
    }
}
