//! Staging and acceptance only. This application has no device permissions.
#![no_std]
#![deny(unsafe_code)]
mod fixture;

#[cfg(not(ss_simulation))]
use core::sync::atomic::{AtomicU32, Ordering};
use fixture::{PACKET, PUBLIC_KEY};
use ss_extensions::update::{verify, Error, ReceiveError, Receiver};

const TARGET: u32 = u32::from_le_bytes(*b"DEMO");
const CURRENT: u32 = 3;
const MAX_IMAGE: usize = 16;

#[derive(Clone, Copy)]
#[repr(u32)]
enum CheckError {
    Reception = 1,
    Offset,
    Capacity,
    Cancellation,
    MissingData,
    WrongModel,
    OldVersion,
    Damaged,
    ExpectedImage,
}

fn begin(storage: &mut [u8]) -> Result<Receiver<'_>, CheckError> {
    Receiver::new(storage, PACKET.len()).map_err(|_| CheckError::Reception)
}

fn check() -> Result<(u32, u32), CheckError> {
    let mut slot = [0xa5; 128];
    let mut first = begin(&mut slot)?;
    if first.append(0, &PACKET[..8]) != Ok(8)
        || first.append(4, &PACKET[4..9]) != Err(ReceiveError::Offset)
        || first.append(9, &PACKET[9..12]) != Err(ReceiveError::Offset)
        || first.received() != 8
    {
        return Err(CheckError::Offset);
    }
    if first.append(8, &PACKET) != Err(ReceiveError::Size) || first.received() != 8 {
        return Err(CheckError::Capacity);
    }
    first.cancel();
    if slot[..8] != [0; 8] || slot[8..] != [0xa5; 120] {
        return Err(CheckError::Cancellation);
    }

    let mut short = begin(&mut slot)?;
    short
        .append(0, &PACKET[..95])
        .map_err(|_| CheckError::Reception)?;
    if short.finish(&PUBLIC_KEY, TARGET, CURRENT, MAX_IMAGE) != Err(ReceiveError::Incomplete) {
        return Err(CheckError::MissingData);
    }
    if verify(&PACKET, &PUBLIC_KEY, TARGET + 1, CURRENT, MAX_IMAGE) != Err(Error::Target) {
        return Err(CheckError::WrongModel);
    }
    if verify(&PACKET, &PUBLIC_KEY, TARGET, 4, MAX_IMAGE) != Err(Error::Rollback) {
        return Err(CheckError::OldVersion);
    }
    let mut damaged = PACKET;
    damaged[16] ^= 1;
    if verify(&damaged, &PUBLIC_KEY, TARGET, CURRENT, MAX_IMAGE) != Err(Error::Signature) {
        return Err(CheckError::Damaged);
    }

    // The signed test packet has 96 bytes. Uneven chunking crosses both the
    // header boundary and the signature boundary, including a final short chunk.
    let mut next = begin(&mut slot)?;
    for chunk in PACKET.chunks(13) {
        next.append(next.received(), chunk)
            .map_err(|_| CheckError::Reception)?;
    }
    let candidate = next
        .finish(&PUBLIC_KEY, TARGET, CURRENT, MAX_IMAGE)
        .map_err(|_| CheckError::ExpectedImage)?;
    if candidate.version() != 4 || candidate.image() != b"SSRTOS test data" {
        return Err(CheckError::ExpectedImage);
    }
    Ok((candidate.version(), candidate.image().len() as u32))
}

// Only version, byte count, status and progress are exposed in this snapshot.
#[cfg(not(ss_simulation))]
#[allow(unsafe_code)]
#[no_mangle]
static UPDATE_REPORT: [AtomicU32; 8] = [const { AtomicU32::new(0) }; 8];

#[allow(unsafe_code)]
#[no_mangle]
pub extern "C" fn Updater_Run() -> ! {
    #[cfg(ss_simulation)]
    ss::finish_test(check().map_or_else(|e| e as u32, |_| 0));
    #[cfg(not(ss_simulation))]
    {
        let start = ss::now();
        let (code, version, length) = match check() {
            Ok((version, length)) => (0, version, length),
            Err(e) => (e as u32, 0, 0),
        };
        UPDATE_REPORT[0].store(0x53535531, Ordering::Relaxed);
        UPDATE_REPORT[1].store(code, Ordering::Relaxed);
        UPDATE_REPORT[4].store(version, Ordering::Relaxed);
        UPDATE_REPORT[5].store(length, Ordering::Relaxed);
        // Use one clock sample for completion and the first heartbeat.
        // A second SVC between the two can cross a partition boundary.
        let mut sampled = ss::now();
        UPDATE_REPORT[6].store(sampled.wrapping_sub(start), Ordering::Relaxed);
        let mut heartbeat = 0u32;
        loop {
            heartbeat = heartbeat.wrapping_add(1);
            UPDATE_REPORT[2].store(heartbeat, Ordering::Relaxed);
            core::sync::atomic::fence(Ordering::Release);
            UPDATE_REPORT[3].store(sampled, Ordering::Relaxed);
            UPDATE_REPORT[7].store(heartbeat, Ordering::Release);
            if ss::sleep(250).is_err() {
                UPDATE_REPORT[1].store(10, Ordering::Release);
            }
            sampled = ss::now();
        }
    }
}
