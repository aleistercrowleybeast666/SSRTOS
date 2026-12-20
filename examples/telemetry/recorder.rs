#![no_std]
#![deny(unsafe_code)]
#[cfg(not(ss_simulation))]
use core::sync::atomic::{AtomicU32, Ordering};
use ss_extensions::fat::{
    ram::{DiskError, RamDisk},
    readonly::ReadOnly,
    Block, BlockDevice, BlockIdx, Error as FileError, Files, TimeSource, Timestamp,
};
use ss_extensions::udp::Endpoint;

const LENGTH: usize = 32;
const BATCH: u32 = 40;
const MAXIMUM: u32 = LENGTH as u32 * BATCH;
const NAME: &str = "TELEM.BIN";

struct DemoClock;

impl TimeSource for DemoClock {
    fn get_timestamp(&self) -> Timestamp {
        // Stable file metadata for a demo without a real-time clock.
        Timestamp {
            year_since_1970: 56,
            zero_indexed_month: 0,
            zero_indexed_day: 0,
            hours: 0,
            minutes: 0,
            seconds: 0,
        }
    }
}

#[derive(Clone, Copy)]
#[repr(u32)]
enum RecorderError {
    Medium = 1,
    Packet,
    Integrity,
    Storage,
    Content,
    Policy,
    Sleep,
}

fn sample(sequence: u32, tick: u32) -> [u8; LENGTH] {
    let mut bytes = [0; LENGTH];
    bytes[..4].copy_from_slice(b"LOG1");
    bytes[4..8].copy_from_slice(&sequence.to_le_bytes());
    bytes[8..12].copy_from_slice(&tick.to_le_bytes());
    for (i, word) in bytes[12..].chunks_exact_mut(2).enumerate() {
        let reading = ((sequence * 101 + 17 * i as u32) & 4095) as u16;
        word.copy_from_slice(&reading.to_le_bytes());
    }
    bytes
}

fn run_batch() -> Result<u32, RecorderError> {
    use RecorderError::*;
    let disk = RamDisk::<8>::formatted().map_err(|_| Medium)?;
    let sampler = [192, 0, 2, 1];
    let logger = [192, 0, 2, 2];
    let tx = Endpoint::new(sampler, 8000, logger, 8100).map_err(|_| Packet)?;
    let rx = Endpoint::new(logger, 8100, sampler, 8000).map_err(|_| Packet)?;
    let mut ticks = [0; BATCH as usize];
    {
        let files = Files::new(&disk, DemoClock, MAXIMUM);
        let mut packet = [0; 28 + LENGTH];
        for (i, tick) in ticks.iter_mut().enumerate() {
            *tick = ss::now();
            let body = sample(i as u32, *tick);
            let n = tx.send(&body, &mut packet).map_err(|_| Packet)?;
            if n != packet.len() {
                return Err(Packet);
            }
            // Exercise error handling without involving a MAC or a radio.
            packet[n - 1] ^= 1;
            if rx.receive(&packet).is_ok() {
                return Err(Integrity);
            }
            packet[n - 1] ^= 1;
            let incoming = rx.receive(&packet).map_err(|_| Packet)?;
            if incoming != body {
                return Err(Integrity);
            }
            files.append(NAME, incoming).map_err(|_| Storage)?;
            ss::sleep(2).map_err(|_| Sleep)?;
        }
        if files.append(NAME, &[0]) != Err(FileError::Limit) || disk.used_slots() != Ok(8) {
            return Err(Policy);
        }
    }
    // Drop the original volume manager first. Re-read from the backing sectors.
    let media = ReadOnly::new(8193, 1024, |lba: u32, out: &mut [u8; 512]| {
        let mut block = Block::new();
        (&disk).read(core::slice::from_mut(&mut block), BlockIdx(lba))?;
        *out = block.contents;
        Ok::<_, DiskError>(())
    });
    let remount = Files::new(&media, DemoClock, MAXIMUM);
    let mut read = [0; LENGTH];
    for (i, tick) in ticks.iter().enumerate() {
        let offset = (i * LENGTH) as u32;
        if remount.read(NAME, offset, &mut read) != Ok(LENGTH) || read != sample(i as u32, *tick) {
            return Err(Content);
        }
    }
    if media.remaining() == 1024
        || remount.read(NAME, MAXIMUM, &mut read) != Ok(0)
        || remount.read(NAME, MAXIMUM + 1, &mut read) != Err(FileError::Range)
    {
        return Err(Policy);
    }
    Ok(1024 - media.remaining())
}

// Snapshot for a debugger. One writer, no external pointers or callbacks.
// The publication counter at the tail must match the counter at the head.
#[cfg(not(ss_simulation))]
#[allow(unsafe_code)]
#[no_mangle]
static TELEMETRY_REPORT: [AtomicU32; 10] = [const { AtomicU32::new(0) }; 10];

#[cfg(not(ss_simulation))]
fn monitor() -> ! {
    let mut batch = 0u32;
    let mut packets = 0u32;
    let mut reads = 0u32;
    let mut file_bytes = 0u32;
    let mut failed = None;
    loop {
        if failed.is_none() {
            let start = ss::now();
            match run_batch() {
                Ok(sectors) => {
                    batch = batch.wrapping_add(1);
                    packets = packets.wrapping_add(BATCH);
                    reads = reads.wrapping_add(sectors);
                    file_bytes = file_bytes.wrapping_add(MAXIMUM);
                    let now = ss::now();
                    let fields = [
                        0x53535431,
                        0,
                        batch,
                        now,
                        packets,
                        file_bytes,
                        reads,
                        sectors,
                        now.wrapping_sub(start),
                    ];
                    TELEMETRY_REPORT[2].store(batch, Ordering::Relaxed);
                    core::sync::atomic::fence(Ordering::Release);
                    for (slot, value) in TELEMETRY_REPORT.iter().zip(fields) {
                        slot.store(value, Ordering::Relaxed);
                    }
                    TELEMETRY_REPORT[9].store(batch, Ordering::Release);
                }
                Err(e) => failed = Some(e),
            }
        }
        if let Some(e) = failed {
            TELEMETRY_REPORT[1].store(e as u32, Ordering::Release);
        }
        if ss::sleep(500).is_err() {
            failed.get_or_insert(RecorderError::Sleep);
        }
    }
}

// The builder resolves this single C ABI thread entry by name.
#[allow(unsafe_code)]
#[no_mangle]
pub extern "C" fn Recorder_Run() -> ! {
    #[cfg(ss_simulation)]
    ss::finish_test(run_batch().map_or_else(|e| e as u32, |_| 0));
    #[cfg(not(ss_simulation))]
    monitor()
}
