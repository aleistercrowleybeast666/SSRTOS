#![no_std]

use ss::{app, Error};
include!(env!("SS_APP_CONFIG"));

#[repr(C)]
struct Telemetry {
    round: u32,
    inverse: u32,
    channels: [u16; 28],
}
const _: () = assert!(core::mem::size_of::<Telemetry>() == 64);
const _: () = assert!(core::mem::offset_of!(Telemetry, channels) == 8);
const _: () = assert!(RECORD_BYTES_COPY == 64 && RECORD_VERSION_COPY == 3);
const _: () = assert!(RECORD_BYTES_ECHO == 64 && RECORD_VERSION_ECHO == 3);

fn check(data: &[u8; 64], round: u32) -> bool {
    // Read protocol bytes explicitly, with no alignment or padding assumptions.
    if u32::from_le_bytes([data[0], data[1], data[2], data[3]]) != round
        || u32::from_le_bytes([data[4], data[5], data[6], data[7]]) != !round
    {
        return false;
    }
    for i in 0..28 {
        let off = 8 + 2 * i;
        let value = u16::from_le_bytes([data[off], data[off + 1]]);
        if value != (round * 257 + i as u32 * 133) as u16 {
            return false;
        }
    }
    true
}

#[no_mangle]
pub extern "C" fn Candidate_Run() {
    let mut data = [0u8; 64];
    for round in 1..=5 {
        if app::read_bytes(PORT_COPY, &mut data[..63]) != Err(Error::INVALID)
            || app::read_bytes(PORT_ECHO, &mut data) != Err(Error::DENIED)
        {
            return;
        }
        let Ok(snapshot) = app::read_bytes(PORT_COPY, &mut data) else {
            return;
        };
        if snapshot.sequence != round
            || snapshot.generation != 1
            || snapshot.schema_version != 3
            || !check(&data, round)
            || app::write_bytes(PORT_ECHO, &data).is_err()
        {
            return;
        }
        if round == 5 {
            // SAFETY: deliberate, test-only UsageFault in the isolated
            // candidate. Its queued echo must be invalidated on stop.
            unsafe { core::arch::asm!("udf #0", options(noreturn)) };
        }
        if ss::complete().is_err() {
            return;
        }
    }
}
