//! UTC seconds 2000-01-01 through 2099-12-31. No century or timezone is
//! inferred from external data. Reject invalid BCD nibbles and weekday drift.
use ss_core::{Ss, SsResult};

pub const FIRST: u32 = 946_684_800;
pub const LAST: u32 = 4_102_444_799;
fn month_days(year: u32, month: u32) -> u32 {
    match month {
        2 => 28 + u32::from(year % 4 == 0),
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    }
}
fn packed(n: u32) -> u32 {
    ((n / 10) << 4) | (n % 10)
}
fn decode(b: u32) -> Ss<u32> {
    if b & 15 > 9 || b >> 4 > 9 {
        return Err(SsResult::State);
    }
    Ok((b >> 4) * 10 + (b & 15))
}
fn weekday(days: u32) -> u32 {
    (days + 5) % 7 + 1
}

pub(super) fn encode(seconds: u32) -> Ss<[u32; 2]> {
    if !(FIRST..=LAST).contains(&seconds) {
        return Err(SsResult::Invalid);
    }
    let seconds = seconds - FIRST;
    let days = seconds / 86400;
    let rem = days % 1461;
    let delta = if rem == 0 { 0 } else { (rem - 1) / 365 };
    let y = 4 * (days / 1461) + delta;
    let mut d = rem - (delta * 365 + u32::from(delta != 0));
    let mut m = 1;
    while m < 12 && d >= month_days(y, m) {
        d -= month_days(y, m);
        m += 1
    }
    let time = packed(seconds % 60)
        | (packed(seconds / 60 % 60) << 8)
        | (packed(seconds / 3600 % 24) << 16);
    let date = packed(d + 1) | (packed(m) << 8) | (weekday(days) << 13) | (packed(y) << 16);
    Ok([time, date])
}
pub(super) fn parse(tr: u32, dr: u32) -> Ss<u32> {
    if tr & !0x003f7f7f != 0 || dr & !0x00ffff3f != 0 {
        return Err(SsResult::State);
    }
    let hour = decode(tr >> 16)?;
    let minute = decode(tr >> 8 & 127)?;
    let second = decode(tr & 127)?;
    let year = decode(dr >> 16)?;
    let month = decode(dr >> 8 & 31)?;
    let day = decode(dr & 63)?;
    if hour >= 24
        || minute >= 60
        || second >= 60
        || !(1..=12).contains(&month)
        || !(1..=month_days(year, month)).contains(&day)
    {
        return Err(SsResult::State);
    }
    let mut days = 365 * year + (year + 3) / 4 + day - 1;
    for i in 1..month {
        days += month_days(year, i)
    }
    if weekday(days) != (dr >> 13 & 7) {
        return Err(SsResult::State);
    }
    Ok(FIRST + days * 86400 + hour * 3600 + minute * 60 + second)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn every_day_of_supported_century_and_bcd_boundaries() {
        assert_eq!(encode(FIRST), Ok([0, 0xc101]));
        assert_eq!(encode(LAST), Ok([0x235959, 0x999231]));
        assert!(encode(FIRST - 1).is_err());
        assert!(encode(LAST + 1).is_err());
        for day in 0..36525 {
            for t in [0, 45296, 86399] {
                let now = FIRST + 86400 * day + t;
                let [tr, dr] = encode(now).unwrap();
                assert_eq!(parse(tr, dr), Ok(now));
            }
        }
        for tr in [0x006000, 0x240000, 0x00005a, 0x400000, 0x000060, 0x0a0000] {
            assert!(parse(tr, 0xc101).is_err())
        }
        for dr in [
            0,
            0x2101,
            0x010229,
            0xc132,
            0xc000,
            0xc101 | 0x80000000,
            0x00d001,
        ] {
            assert!(parse(0, dr).is_err())
        }
    }
}
