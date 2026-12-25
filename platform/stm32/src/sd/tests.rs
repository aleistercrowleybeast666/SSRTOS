use super::*;
use crate::model::{req, Model, D};
use crate::{Device, Kind};
use ss_driver::{Backend, Operation};

const HOSTS: [Host; 3] = [Host::F407, Host::H743, Host::H743Second];

fn empty(h: Host) -> u32 {
    if h == Host::F407 {
        0
    } else {
        1 << 19
    }
}
fn word(h: Host) -> u32 {
    if h == Host::F407 {
        1 << 21
    } else {
        1 << 15
    }
}

fn step(r: &mut Reader, m: &mut Model, now: Tick) {
    assert_eq!(r.poll(m, now), Ok(None));
}
fn transaction(r: &mut Reader, m: &mut Model, now: &mut Tick, cmd: Command, arg: u32, resp: u32) {
    let b = r.host.base();
    let old = m.writes;
    m.map.insert(b + STA, empty(r.host));
    *now = now.wrapping_add(3);
    step(r, m, *now);
    assert_eq!(r.phase, Phase::Wait(cmd));
    assert_eq!(m.map[&(b + ARG)], arg);
    let response = match cmd {
        Command::Idle => 0,
        Command::Cid | Command::Csd => 3,
        Command::Power if r.host != Host::F407 => 2,
        _ => 1,
    };
    let flags = match r.host {
        Host::F407 => 0x400 | response << 6,
        Host::H743 | Host::H743Second => {
            0x1000
                | response << 8
                | if matches!(cmd, Command::Read | Command::Program | Command::Scr) {
                    64
                } else {
                    0
                }
        }
    };
    assert_eq!(m.map[&(b + CMD)], cmd as u32 | flags);
    if cmd == Command::Select && r.host == Host::F407 && cfg!(feature = "sd-media") {
        assert_eq!(m.trace[old], (b + 4, 510));
        assert_eq!(m.trace[old + 1].0, b + ICR);
    } else {
        assert_eq!(m.trace[old].0, b + ICR);
    }
    step(r, m, *now);
    assert_eq!(r.phase, Phase::Wait(cmd));
    let flags = match cmd {
        Command::Power if r.host == Host::F407 => CCRCFAIL,
        Command::Idle => CMDSENT,
        _ => CMDREND,
    };
    m.map.insert(b + STA, flags | empty(r.host));
    m.map.insert(b + RESPCMD, cmd as u32);
    m.map.insert(b + RESP1, resp);
    step(r, m, *now);
}

#[test]
fn both_hosts_address_sector_not_bytes_and_reuse_selection() {
    for h in HOSTS {
        let mut m = Model::default();
        let b = h.base();
        let mut r = Reader::new(h);
        let mut t = u32::MAX - 1;
        let size = 0x1_2345;
        let last = size * 1024 + 1023;
        r.begin(last, t, 1000).unwrap();
        assert_eq!(r.begin(0, t, 1000), Err(SsResult::Busy));
        step(&mut r, &mut m, 0);
        assert_eq!(m.writes, 0);
        m.map.insert(b + RESP2, (9 << 16) | 1);
        m.map.insert(b + RESP3, 0x2345_ffff);
        use Command::*;
        const RCA: u32 = 0x42_0000;
        for (cmd, arg, resp) in [
            (Idle, 0, 0),
            (Interface, 0x1aa, 0x1aa),
            (App, 0, 32),
            (Power, 0x4030_0000, 0xff8000),
            (App, 0, 32),
            (Power, 0x4030_0000, 0xc0ff_8000),
            (Cid, 0, 0x32),
            (Address, 0, RCA | 0x700),
            (Csd, RCA, 0x4000_0000),
            (Select, RCA, 0x700),
            (Status, RCA, 7 << 9),
            (Status, RCA, 0x900),
            (Read, last, 0x900),
        ] {
            transaction(&mut r, &mut m, &mut t, cmd, arg, resp);
        }
        assert_eq!(r.last_lba, last);
        let named = h == Host::F407 && cfg!(feature = "sd-media");
        assert_eq!(m.map[&(b + DTIMER)], if named { 10_000 } else { 40_000 });
        if named {
            assert_eq!(m.map[&(b + 4)], (1 << 8) | 254);
        }
        assert_eq!(m.map[&(b + DLEN)], 512);
        assert_eq!(m.map[&(b + DCTRL)], if h == Host::F407 { 147 } else { 146 });
        m.sequence.insert(
            b + FIFO,
            (0u32..128).map(|v| (v * 0x01010101) ^ 0x12345678).collect(),
        );
        m.map.insert(b + STA, word(h));
        for expected in 1..=16 {
            let n = m.reads;
            step(&mut r, &mut m, t);
            assert_eq!(r.filled, expected * 32);
            assert_eq!(m.reads - n, 17);
        }
        m.map.insert(b + STA, empty(h));
        step(&mut r, &mut m, t); // wait even if all words arrived
        m.map.insert(b + STA, empty(h) | DBCKEND | DATAEND);
        let payload = r.poll(&mut m, t).unwrap().unwrap();
        for (index, w) in payload.chunks_exact(4).enumerate() {
            assert_eq!(w, ((index as u32 * 0x01010101) ^ 0x12345678).to_le_bytes());
        }
        assert_eq!(r.begin(last + 1, t, 1000), Err(SsResult::Invalid));
        r.begin(0, t, 1000).unwrap();
        transaction(&mut r, &mut m, &mut t, Status, RCA, 0x900);
        transaction(&mut r, &mut m, &mut t, Read, 0, 0x900);
        assert_eq!(r.filled, 0);
        assert_eq!(r.phase, Phase::Data);
    }
}

#[test]
fn card_and_response_failures_require_reinitialization() {
    use Command::*;
    use SsResult::*;
    for h in HOSTS {
        let b = h.base();
        for (cmd, sr, index, resp, error) in [
            (Idle, 4, 0, 0, Timeout),
            (Interface, CMDREND, 8, 0xaa, Unsupported),
            (Interface, CMDREND, 0, 0x1aa, Io),
            (App, CMDREND, 55, 0, Io),
            (Power, CMDREND, 63, 0x80ff8000, Unsupported),
            (Power, CMDREND, 63, 0xc0000000, Unsupported),
            (Power, CMDREND, 63, 0xc1ff8000, Unsupported),
            (Cid, CCRCFAIL, 63, 0, Io),
            (Address, CMDREND, 3, 0x10000 | 0x8000, Io),
            (Address, CMDREND, 3, 0, Io),
            (Csd, CMDREND, 63, 0, Unsupported),
            (Csd, CMDREND, 63, 0x40000000, Unsupported),
            (Select, CMDREND, 7, 1 << 25, Io),
            (Status, CMDREND, 13, 3 << 9, Io),
            (Read, CMDREND, 17, 1 << 31, Io),
            (Read, CMDREND, 17, 1 << 19, Io),
            (Read, CMDREND, 17, 8, Io),
        ] {
            let mut m = Model::default();
            let mut r = Reader::new(h);
            r.phase = Phase::Wait(cmd);
            m.map.insert(b + STA, sr);
            m.map.insert(b + RESPCMD, index);
            m.map.insert(b + RESP1, resp);
            assert_eq!(r.poll(&mut m, 0), Err(error), "{h:?} {cmd:?}");
            assert_eq!(r.begin(0, 0, 1000), Err(State));
            assert_eq!(m.writes, 0);
            r.abort(&mut m).unwrap();
            assert_eq!(r.phase, Phase::Cold);
            let (addr, bit) = match h {
                Host::F407 => (f407::RCC + 0x24, 11),
                Host::H743 => (h743::RCC + 0x7c, 16),
                Host::H743Second => (h743::RCC + 0x84, 9),
            };
            assert_eq!(m.trace[..2], [(addr, 1 << bit), (addr, 0)]);
            let expected = match h {
                Host::F407 if cfg!(feature = "sd-media") => 0x17e,
                Host::F407 => 0x1ee,
                Host::H743 | Host::H743Second => 0x20050,
            };
            assert_eq!(m.map[&(b + 4)], expected);
            assert_eq!(m.map[&b], 3);
            r.begin(0, 0, 1000).unwrap();
        }
    }
}

#[test]
fn data_errors_never_publish_the_staging_block() {
    for h in HOSTS {
        let b = h.base();
        for (filled, sr, count, error) in [
            (0, 2, 0, SsResult::Io),
            (512, 8, 0, SsResult::Timeout),
            (128, 32, 0, SsResult::Io),
            (4, 512, 0, SsResult::Io),
            (512, DATAEND | 2, 0, SsResult::Io),
            (508, DATAEND | DBCKEND, 0, SsResult::Io),
            (512, DATAEND | DBCKEND, 4, SsResult::Io),
        ] {
            let mut r = Reader::new(h);
            let mut m = Model::default();
            r.phase = Phase::Data;
            r.filled = filled;
            m.map.insert(b + STA, empty(h) | sr);
            m.map.insert(b + DCOUNT, count);
            assert_eq!(r.poll(&mut m, 0), Err(error));
            assert_eq!(r.phase, Phase::Failed);
        }
        let mut r = Reader::new(h);
        let mut m = Model::default();
        r.phase = Phase::Data;
        r.filled = 508;
        m.map.insert(b + STA, word(h));
        assert_eq!(r.poll(&mut m, 0), Err(SsResult::Overflow));
        r.phase = Phase::Data;
        r.filled = 508;
        m.sequence
            .insert(b + STA, [word(h), empty(h) | DBCKEND | DATAEND | 2].into());
        assert_eq!(r.poll(&mut m, 0), Err(SsResult::Io));
    }
}

#[test]
fn long_response_capacity_and_stuck_controller() {
    for h in HOSTS {
        let mut m = Model::default();
        let b = h.base();
        let mut r = Reader::new(h);
        assert_eq!(r.begin(0, 0, 99), Err(SsResult::Invalid));
        assert_eq!(r.begin(0, 0, 10_001), Err(SsResult::Invalid));
        r.begin(u32::MAX, 0, 1000).unwrap();
        m.map.insert(b + STA, 1 << 12);
        step(&mut r, &mut m, 100);
        assert_eq!(m.writes, 0);
        assert_eq!(r.abort(&mut m), Err(SsResult::Busy));
        assert_eq!(r.phase, Phase::Failed);
        m.map.insert(b + STA, CMDREND);
        m.map.insert(b + RESP1, 0x40000000);
        m.map.insert(b + RESP2, 9 << 16 | 63);
        m.map.insert(b + RESP3, 0xffff0000);
        r.phase = Phase::Wait(Command::Csd);
        step(&mut r, &mut m, 17);
        assert_eq!(r.last_lba, u32::MAX);
        m.map.insert(b + RESP3, 0xfffe0000);
        r.phase = Phase::Wait(Command::Csd);
        assert_eq!(r.poll(&mut m, 0), Err(SsResult::Invalid));
    }
}

#[test]
fn read_mode_never_forwards_raw_commands() {
    let devices = [Device {
        kind: Kind::Sdio,
        parameter: 1,
        ..D
    }];
    let mut f4 = f407::F407 {
        io: Model::default(),
        devices: &devices,
    };
    let devices = [Device {
        kind: Kind::Sdmmc1,
        parameter: 1,
        ..D
    }];
    let mut h7 = h743::H743 {
        io: Model::default(),
        devices: &devices,
    };
    for cmd in [0, 8, 13, 17, 24, 41, 55] {
        assert!(f4.transfer(req(Operation::SdCommand, cmd, 0)).is_err());
        assert!(h7.transfer(req(Operation::SdCommand, cmd, 0)).is_err());
    }
    assert_eq!(f4.io.writes + h7.io.writes, 0);
}

#[test]
fn one_sector_program_bounds_status_and_abort() {
    use ss_driver::media::{Command as Op, Hardware};
    for h in HOSTS {
        let b = h.base();
        let mut p = Port::new(h, Model::default());
        p.reader.phase = Phase::Complete;
        p.reader.last_lba = 512;
        p.reader.rca = 1 << 16;
        let mut input = [0xab; 512];
        assert_eq!(
            p.start(Op::Program, 513, Some(&input), 0, 1000),
            Err(SsResult::Invalid)
        );
        p.start(Op::Program, 512, Some(&input), 0, 1000).unwrap();
        input.fill(0);
        let mut t = 0;
        transaction(
            &mut p.reader,
            &mut p.io,
            &mut t,
            Command::Status,
            1 << 16,
            0x900,
        );
        transaction(
            &mut p.reader,
            &mut p.io,
            &mut t,
            Command::Program,
            512,
            0x900,
        );
        assert_eq!(
            p.io.map[&(b + DCTRL)],
            if h == Host::F407 { 145 } else { 144 }
        );
        p.io.map.insert(b + STA, 1 << 14);
        for i in 1..=16 {
            assert_eq!(p.poll(t), Ok(None));
            assert_eq!(p.reader.filled, i * 32);
        }
        assert_eq!(
            p.io.trace
                .iter()
                .filter(|&&(a, v)| a == b + FIFO && v == 0xabab_abab)
                .count(),
            128
        );
        p.io.map.insert(b + STA, DATAEND | DBCKEND);
        assert_eq!(p.poll(t), Ok(None));
        transaction(
            &mut p.reader,
            &mut p.io,
            &mut t,
            Command::Status,
            1 << 16,
            7 << 9,
        );
        p.io.map.insert(b + STA, empty(h));
        t += 3;
        assert_eq!(p.poll(t), Ok(None));
        p.io.map.insert(b + RESP1, 0x900);
        p.io.map.insert(b + STA, CMDREND);
        assert!(p.poll(t).unwrap().is_some());
        assert_eq!(p.reader.write, WritePhase::None);
        p.start(Op::Program, 512, Some(&input), t, 1000).unwrap();
        transaction(
            &mut p.reader,
            &mut p.io,
            &mut t,
            Command::Status,
            1 << 16,
            0x900,
        );
        transaction(
            &mut p.reader,
            &mut p.io,
            &mut t,
            Command::Program,
            512,
            0x900,
        );
        p.io.map.insert(b + STA, 1 << 4);
        assert_eq!(p.poll(t), Err(SsResult::Io));
        assert_eq!(p.abort(), Err(SsResult::Fault));
        assert_eq!(p.start(Op::Read, 0, None, t, 1000), Err(SsResult::State));
    }
}

#[test]
fn single_block_completes_only_with_host_specific_end_conditions() {
    for h in HOSTS {
        let mut io = Model::default();
        let b = h.base();
        let mut reader = Reader::new(h);
        reader.phase = Phase::Data;
        reader.filled = 512;
        // Physical H743: CMDREND | DATAEND, no DBCKEND or RXFIFOE.
        io.map.insert(b + STA, 0x140);
        if h != Host::F407 {
            assert!(reader.poll(&mut io, 1).unwrap().is_some());
        } else {
            assert_eq!(reader.poll(&mut io, 1), Err(SsResult::Io));
        }
        for flags in [DATAEND | 2, DATAEND | (1 << 5), DATAEND | (1 << 11)] {
            if h == Host::F407 && flags & (1 << 11) != 0 {
                continue;
            }
            reader.phase = Phase::Data;
            io.map.insert(b + STA, flags);
            assert_eq!(reader.poll(&mut io, 2), Err(SsResult::Io));
        }
        io.map.insert(b + STA, 0);
        reader.abort(&mut io).unwrap();
        let value = match h {
            Host::F407 if cfg!(feature = "sd-media") => 0x17e,
            Host::F407 => 0x1ee,
            Host::H743 | Host::H743Second => 0x20050,
        };
        assert_eq!(io.map[&(b + 4)], value);
    }
}

#[test]
fn h743_half_full_guarantees_one_burst_even_as_the_flag_clears() {
    let mut io = Model::default();
    let b = Host::H743.base();
    let mut reader = Reader::new(Host::H743);
    reader.phase = Phase::Data;
    io.map.insert(b + STA, CMDREND);
    step(&mut reader, &mut io, 1);
    assert_eq!(reader.filled, 0);
    io.sequence.insert(b + STA, [1 << 15].into());
    step(&mut reader, &mut io, 2);
    assert_eq!(reader.filled, 32);
    io.map.insert(b + STA, 0x140);
    assert_eq!(reader.poll(&mut io, 3), Err(SsResult::Io));
}

#[test]
fn program_ack_must_precede_f407_transmit_enable() {
    let mut io = Model::default();
    let mut reader = Reader::new(Host::F407);
    let b = reader.host.base();
    reader.phase = Phase::Issue(Command::Program, 0);
    reader.write = WritePhase::Staged;
    step(&mut reader, &mut io, 1);
    assert_eq!(io.map[&(b + DCTRL)], 0);
    io.map.insert(b + STA, CMDREND | (1 << 14));
    io.map.insert(b + RESPCMD, 24);
    io.map.insert(b + RESP1, 0x900);
    step(&mut reader, &mut io, 2);
    assert_eq!(io.map[&(b + DCTRL)], 145);
    assert_eq!(reader.filled, 32);
    io.map.insert(b + STA, 0x50);
    assert_eq!(reader.poll(&mut io, 3), Err(SsResult::Io));
    assert_eq!(reader.abort(&mut io), Err(SsResult::Fault));
}
mod ranges;

#[test]
fn clocked_card_host_recovers_its_startup_divider_after_reset() {
    use crate::model::Clocked;
    fn check<const HZ: u32>(host: Host, initial: u32, data: u32, cycles: u32) {
        let b = host.base();
        let devices = [Device {
            kind: if host == Host::F407 {
                Kind::Sdio
            } else if host == Host::H743Second {
                Kind::Sdmmc2
            } else {
                Kind::Sdmmc1
            },
            parameter: 1,
            ..D
        }];
        let mut io = Clocked::<HZ>::default();
        let mut io = match host {
            Host::F407 => {
                io.write(f407::RCC, 3 << 24);
                let mut d = f407::F407 {
                    io,
                    devices: &devices,
                };
                d.init(devices[0]).unwrap();
                d.io
            }
            Host::H743 | Host::H743Second => {
                let mut d = h743::H743 {
                    io,
                    devices: &devices,
                };
                d.init(devices[0]).unwrap();
                d.io
            }
        };
        assert_eq!(io.read(b + 4), initial);
        let mut reader = Reader::new(host);
        reader.phase = Phase::Issue(Command::Select, 0);
        reader.poll(&mut io, 1).unwrap();
        assert_eq!(io.read(b + 4), data);
        host.prepare(&mut io, Command::Read, 1024).unwrap();
        assert_eq!(io.read(b + DTIMER), cycles * 2);
        reader.abort(&mut io).unwrap();
        assert_eq!(io.read(b + 4), initial);
        io.0.sequence.insert(b + 4, [0].into());
        assert_eq!(reader.abort(&mut io), Err(SsResult::Io));
    }
    check::<48_000_000>(Host::H743Second, 120 | (1 << 17), 120 | (1 << 17), 40_000);
    check::<48_000_000>(Host::H743, 120 | (1 << 17), 120 | (1 << 17), 40_000);
    check::<200_000_000>(Host::H743, 500 | (1 << 17), 500 | (1 << 17), 40_000);
    if f407::SD_NAMED {
        check::<48_000_000>(Host::F407, 510, 510, 37_500);
        check::<20_000_000>(Host::F407, 454, 510, 15_625);
    } else {
        check::<48_000_000>(Host::F407, 494, 494, 40_000);
    }
}

#[test]
fn wide_negotiates_only_with_card_support_and_after_tran() {
    use Command::*;
    for host in HOSTS {
        let b = host.base();
        let clock = if host == Host::F407 {
            510
        } else {
            80 | (1 << 17)
        };
        let bit = if host == Host::F407 { 1 << 11 } else { 1 << 14 };
        for scr in [0x105, 0x505] {
            let mut r = Card::<Model, 512>::new(host, Model::default())
                .four_bit()
                .reader;
            let mut m = Model::default();
            let mut now = 5;
            let rca = 0x2_0000;
            r.begin(4, now, 1000).unwrap();
            r.rca = rca;
            r.phase = Phase::Issue(Status, now);
            m.map.insert(b + 4, clock);
            for (cmd, arg, resp) in [
                (Status, rca, 0xe00),
                (Status, rca, 0x900),
                (App, rca, 0x920),
                (Scr, 0, 0x920),
            ] {
                transaction(&mut r, &mut m, &mut now, cmd, arg, resp);
            }
            assert_eq!(m.map[&(b + DLEN)], 8);
            assert_eq!(
                m.map[&(b + DCTRL)],
                if host == Host::F407 { 51 } else { 50 }
            );
            m.sequence.insert(b + FIFO, [scr, 0].into());
            m.map.insert(b + STA, word(host));
            step(&mut r, &mut m, now);
            assert_eq!(m.sequence[&(b + FIFO)].len(), 2);
            assert_eq!(m.map[&(b + 4)], clock);
            m.map.insert(
                b + STA,
                DATAEND | DBCKEND | if host == Host::F407 { 1 << 21 } else { 0 },
            );
            if scr == 0x105 {
                assert_eq!(r.poll(&mut m, now), Err(SsResult::Unsupported));
                assert_eq!(m.map[&(b + 4)], clock);
            } else {
                step(&mut r, &mut m, now);
                transaction(&mut r, &mut m, &mut now, App, rca, 0x920);
                transaction(&mut r, &mut m, &mut now, Width, 2, 0x920);
                m.map.insert(b + STA, 1 << 12);
                step(&mut r, &mut m, now);
                assert_eq!(m.map[&(b + 4)], clock);
                m.map.insert(b + STA, empty(host));
                step(&mut r, &mut m, now);
                assert_eq!(m.map[&(b + 4)], clock | bit);
                transaction(&mut r, &mut m, &mut now, Status, rca, 0x900);
                transaction(&mut r, &mut m, &mut now, Read, 4, 0x900);
                assert_eq!(m.map[&(b + DLEN)], 512);
            }
            r.abort(&mut m).unwrap();
            assert_eq!(r.width, wide::Width::Requested);
            assert_eq!(m.map[&(b + 4)] & bit, 0);
        }
    }
}

#[test]
fn wide_refuses_locked_card_wrong_ack_and_truncated_scr() {
    for host in HOSTS {
        let b = host.base();
        for (phase, resp) in [
            (Phase::Wait(Command::Status), 0x0200_0900),
            (Phase::Wait(Command::Width), 0x900),
            (Phase::Wait(Command::Width), 0x0040_0920),
            (Phase::Capabilities, 0x920),
        ] {
            let mut r = Reader::new(host);
            r.width = wide::Width::Requested;
            r.phase = phase;
            let mut m = Model::default();
            m.map.insert(
                b + RESPCMD,
                if phase == Phase::Wait(Command::Status) {
                    13
                } else {
                    6
                },
            );
            m.map.insert(b + RESP1, resp);
            m.map.insert(b + DCOUNT, 4);
            m.map.insert(b + STA, DATAEND | CMDREND | DBCKEND);
            assert_eq!(r.poll(&mut m, 1), Err(SsResult::Io));
            assert_eq!(m.writes, 0);
        }
    }
}
