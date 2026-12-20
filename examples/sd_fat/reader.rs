#![no_std]
#![deny(unsafe_code)]
include!(env!("SS_APP_CONFIG"));

use ss_extensions::fat::{readonly::ReadOnly, Error, Files, TimeSource, Timestamp};

const MAX_SECTORS: u32 = 1 << 20; // first 512 MiB
const MAX_IO: u32 = 48;

struct NoClock;
impl TimeSource for NoClock {
    fn get_timestamp(&self) -> Timestamp {
        // A read-only medium never stores this placeholder.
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

fn read_sector(lba: u32, dst: &mut [u8; 512]) -> Result<(), ss::Error> {
    for _ in 0..=2000 {
        match HANDLE_SDMMC1.sd_read_try(lba, dst) {
            Err(ss::Error::WOULD_BLOCK) => ss::sleep(1)?,
            other => return other,
        }
    }
    Err(ss::Error::TIMEOUT)
}

fn read_file() -> Result<u32, Error> {
    let card = ReadOnly::new(MAX_SECTORS, MAX_IO, read_sector);
    let files = Files::new(&card, NoClock, 4096);
    let mut prefix = [0; 64];
    let observed = files.read("STATUS.TXT", 0, &mut prefix)?;
    // Log only the number of bytes read and the IO count, never file contents.
    Ok((MAX_IO - card.remaining()) << 16 | observed as u32)
}

#[allow(unsafe_code)]
#[no_mangle]
pub extern "C" fn Reader_Run() -> ! {
    loop {
        let (code, value) = match read_file() {
            Ok(stat) => (0x5300, stat),
            Err(Error::Missing) => (0x5301, 0),
            Err(Error::Limit) => (0x5302, 0),
            Err(_) => (0x5303, 0),
        };
        let _ = ss::service::log(1, code, value);
        let _ = ss::sleep(5000);
    }
}
