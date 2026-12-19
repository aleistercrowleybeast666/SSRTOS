//! Decode the QEMU memory dump independently of the kernel's structures.
//! This validates the captured prefix. It does not infer elapsed hardware time.
use super::{check, hash, word, Project, Result};
use serde_json::{json, Value};

const CAPACITY: usize = 1024;
const HEADER: usize = 32;
const ROW: usize = 28;
const IDLE: u8 = 255;

pub fn simulated_schedule(p: &Project, data: &[u8]) -> Result<Value> {
    let slots = p
        .system
        .apps
        .iter()
        .map(|a| a.threads.len() + a.dynamic.as_ref().map_or(0, |d| usize::from(d.threads)))
        .sum();
    let k = &p.system.kernel;
    check(
        k.schedule_trace && k.tick_hz > 0,
        "unexpected simulation trace",
    )?;
    let hz = p.hardware.cpu_hz;
    decode(data, slots, hz, hz / k.tick_hz)
}

fn decode(data: &[u8], slots: usize, hz: u32, period: u32) -> Result<Value> {
    check(data.len() == HEADER + ROW * CAPACITY, "SSP1 trace length")?;
    let n = word(data, 24) as usize;
    let pending = word(data, 28);
    check(
        &data[..4] == b"SSP1"
            && word(data, 4) == 1
            && word(data, 8) == 4
            && word(data, 12) == hz
            && word(data, 16) == period
            && (1..=0x1000000).contains(&period)
            && (1..=32).contains(&slots)
            && word(data, 20) as usize == slots
            && (1..=CAPACITY).contains(&n)
            && (pending == 0 || pending == 1 && n < CAPACITY),
        "SSP1 header, clock or commit state",
    )?;
    let tail = HEADER + ROW * (n + pending as usize);
    check(
        data[tail..].iter().all(|b| *b == 0),
        "SSP1 records after end",
    )?;
    let mut charges = vec![0u32; slots];
    let mut unavailable = 0;
    let mut deadlines = 0;
    let mut released = 0;
    let mut exhausted = 0;
    let mut switches = 0;
    let mut timeline = Vec::with_capacity(n);
    let mask = u32::MAX >> (32 - slots);
    for (i, row) in data[HEADER..].chunks_exact(ROW).take(n).enumerate() {
        let (interrupted, charged, next, flags) = (row[4], row[5], row[6], row[7]);
        let due = word(row, 8);
        let jobs = word(row, 12);
        check(
            word(row, 0) as usize == i + 1
                && [interrupted, charged, next]
                    .iter()
                    .all(|&t| t == IDLE || usize::from(t) < slots)
                && (charged == interrupted || charged == IDLE)
                && flags <= 3
                && (flags == 0 || charged != IDLE)
                && (due | jobs) & !mask == 0
                && word(row, 16) == 0
                && word(row, 20) == 0
                && word(row, 24) < period,
            "SSP1 invalid event",
        )?;
        if charged == IDLE {
            unavailable += 1;
        } else {
            charges[usize::from(charged)] += 1;
        }
        switches += u32::from(interrupted != next);
        deadlines += due.count_ones();
        released += jobs.count_ones();
        exhausted += u32::from(flags != 0);
        timeline.push([
            u32::from(interrupted),
            u32::from(charged),
            u32::from(next),
            u32::from(flags),
            due,
            jobs,
        ]);
    }
    Ok(
        json!({"format":"SSP1","simulation":true,"count":n,"capacity":CAPACITY,
        "pending":pending==1,"complete":n==CAPACITY,"thread_charges":charges,
        "idle_or_uncharged":unavailable,"deadline_events":deadlines,"released_jobs":released,
        "exhaustion_events":exhausted,"tick_switches":switches,"raw_sha256":hash(data),
        "timeline":timeline,"proves_wcet":false}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample() -> Vec<u8> {
        let mut data = vec![0; HEADER + CAPACITY * ROW];
        data[..4].copy_from_slice(b"SSP1");
        for (i, value) in [1_u32, 4, 16_000_000, 32_000, 32, 1, 0, 1]
            .iter()
            .enumerate()
        {
            data[4 + i * 4..8 + i * 4].copy_from_slice(&value.to_le_bytes());
        }
        data[36..40].copy_from_slice(&[31, 31, 255, 2]);
        data[43] = 128;
        data[47] = 128;
        data
    }
    #[test]
    fn independent_decoder_accepts_bit_31_and_reports_pending_prefix() {
        let mut data = sample();
        data[28] = 1;
        data[60] = 2;
        let report = decode(&data, 32, 16_000_000, 32_000).unwrap();
        assert_eq!(report["thread_charges"][31], 1);
        assert_eq!(report["deadline_events"], 1);
        assert_eq!(report["released_jobs"], 1);
        assert_eq!(report["tick_switches"], 1);
        assert_eq!(report["count"], 1);
        assert_eq!(
            report["timeline"],
            json!([[31, 31, 255, 2, 0x80000000u32, 0x80000000u32]])
        );
        assert_eq!(report["pending"], true);
        assert_eq!(report["complete"], false);
        assert_eq!(report["proves_wcet"], false);
    }
    #[test]
    fn no_impossible_actor_stamp_or_partial_suffix_is_accepted() {
        for (off, v) in [
            (0, 0),
            (4, 0),
            (8, 1),
            (12, 9),
            (16, 1),
            (20, 31),
            (24, 0),
            (28, 2),
            (32, 0),
            (36, 32),
            (37, 1),
            (37, 255),
            (38, 32),
            (39, 4),
            (48, 1),
            (52, 1),
            (57, 128),
            (60, 1),
        ] {
            let mut data = sample();
            data[off] = v;
            assert!(
                decode(&data, 32, 16_000_000, 32_000).is_err(),
                "offset {off}"
            );
        }
        let mut data = sample();
        data[20] = 31;
        data[36] = 0;
        data[37] = 0;
        assert!(decode(&data, 31, 16_000_000, 32_000).is_err());
        assert!(decode(&data[..60], 32, 16_000_000, 32_000).is_err());
    }
}
