use super::*;
use ss_driver::media::{Command as Op, Hardware};

const WIN: u32 = 0x2400_8000;
const CTRL: u32 = 0x50;
struct Dma(u32);
impl Window for Dma {
    fn base(&self) -> Option<u32> {
        Some(self.0)
    }
}

fn data<W: Window>(p: &mut Card<Model, 2048, W>, write: bool, bytes: usize) {
    let h = p.reader.host;
    let b = h.base();
    let dma = p._window.base().is_some();
    let window = p._window.base().unwrap_or(0);
    let input = [0xab; 2048];
    p.reader.phase = Phase::Complete;
    p.reader.last_lba = 99;
    p.reader.rca = 1 << 16;
    assert_eq!(
        p.begin(Op::Read, u32::MAX, 1024, None, 0, 1000),
        Err(SsResult::Invalid)
    );
    assert_eq!(
        p.begin(Op::Read, 99, 1024, None, 0, 1000),
        Err(SsResult::Invalid)
    );
    p.begin(
        if write { Op::Program } else { Op::Read },
        96,
        bytes,
        write.then_some(&input[..bytes]),
        0,
        1000,
    )
    .unwrap();
    p.io.map.insert(0xe000_ed14, 1 << 16);
    p.io.map.insert(b + STA, empty(h));
    assert_eq!(p.poll(2), Ok(None));
    assert_eq!(p.io.map[&(b + CMD)] & 63, 13);
    p.io.map.insert(b + RESPCMD, 13);
    p.io.map.insert(b + STA, CMDREND);
    p.io.map.insert(b + RESP1, 0x900);
    assert_eq!(p.poll(2), Ok(None));
    p.io.map.insert(b + STA, empty(h));
    if dma && write {
        for burst in 0..bytes / 32 {
            assert_eq!(p.io.map.get(&(b + CTRL)), None);
            assert_eq!(p.poll(3), Ok(None));
            assert_eq!(p.io.map[&(window + burst as u32 * 32 + 28)], 0xabab_abab);
        }
    }
    assert_eq!(p.poll(4), Ok(None));
    let index = if write { 24 } else { 17 } + u32::from(bytes > 512);
    assert_eq!(
        p.io.map[&(b + CMD)] & 0x7f,
        index | 64 // F407 WAITRESP[0] or H743 CMDTRANS
    );
    assert_eq!(p.io.map[&(b + ARG)], 96);
    assert_eq!(p.io.map[&(b + DLEN)], bytes as u32);
    if dma {
        assert_eq!(p.io.map[&(b + CTRL)], 1);
        assert_eq!(p.io.map[&(b + 0x58)], window);
        let dirty = if write { 0xe000_ef68 } else { 0xe000_ef70 };
        assert_eq!(
            p.io.trace
                .iter()
                .filter(|x| x.0 == dirty && (window..window + bytes as u32).contains(&x.1))
                .count(),
            bytes / 32
        );
        assert_eq!(p.io.map[&dirty], window + bytes as u32 - 32);
        let pos = |a| p.io.trace.iter().rposition(|x| x.0 == a).unwrap();
        assert!(pos(dirty) < pos(b + CTRL) && pos(b + CTRL) < pos(b + CMD));
    }
    p.io.map.insert(b + RESPCMD, index);
    p.io.map.insert(b + STA, CMDREND);
    assert_eq!(p.poll(4), Ok(None));
}

fn stop<W: Window>(p: &mut Card<Model, 2048, W>, write: bool) {
    let h = p.reader.host;
    let b = h.base();
    assert_eq!(p.reader.phase, Phase::Wait(Command::Stop));
    assert_eq!(
        p.io.map[&(b + CMD)] & 0xff,
        if h != Host::F407 { 0x8c } else { 0x4c }
    );
    assert_eq!(p.io.map[&(b + ARG)], 0);
    p.io.map.insert(b + STA, CMDREND);
    p.io.map.insert(b + RESPCMD, 12);
    p.io.map.insert(b + RESP1, 0x900);
    assert_eq!(p.poll(6), Ok(None));
    p.io.map
        .insert(b + STA, if h != Host::F407 { 1 << 20 } else { 1 << 12 });
    assert_eq!(p.poll(8), Ok(None));
    assert_eq!(p.io.map[&(b + CMD)] & 63, 12);
    for now in [8, 10] {
        p.io.map.insert(b + STA, empty(h));
        assert_eq!(p.poll(now), Ok(None));
        assert_eq!(p.io.map[&(b + CMD)] & 63, 13);
        p.io.map.insert(b + STA, CMDREND);
        p.io.map.insert(b + RESPCMD, 13);
        p.io.map
            .insert(b + RESP1, if now == 8 { 7 << 9 } else { 0x900 });
        let ready = now == 10 && (write || p._window.base().is_none());
        assert_eq!(p.poll(now).unwrap().is_some(), ready);
    }
    assert!(!p.reader.stopping)
}

#[test]
fn sdio_sdmmc_stop_and_confirm_stream_after_exact_bursts() {
    for h in HOSTS {
        let b = h.base();
        let mut p = Card::<_, 2048>::new(h, Model::default());
        for bytes in [1024, 1536, 2048] {
            for write in [false, true] {
                data(&mut p, write, bytes);
                p.io.map
                    .insert(b + STA, if write { 1 << 14 } else { word(h) });
                p.io.map.insert(b + FIFO, 0xccaa_7711);
                for offset in (0..bytes).step_by(32) {
                    assert_eq!(p.poll(5), Ok(None));
                    assert_eq!(p.reader.filled, offset + 32);
                }
                if !write {
                    assert_eq!(
                        &p.reader.buffer[bytes - 4..bytes],
                        &[0x11, 0x77, 0xaa, 0xcc]
                    );
                }
                p.io.map.insert(b + STA, DATAEND | DBCKEND);
                assert_eq!(p.poll(5), Ok(None));
                stop(&mut p, write);
                assert_eq!(p.reader.phase, Phase::Complete);
                assert_eq!(p.reader.write, WritePhase::None);
            }
        }
    }
}

#[test]
fn no_partial_read_or_rearm_on_stop_error_or_indeterminate_stream() {
    for h in HOSTS {
        let b = h.base();
        for failure in 0..4 {
            let mut p = Card::<_, 2048>::new(h, Model::default());
            data(&mut p, false, 1024);
            p.reader.filled = if failure == 0 { 512 } else { 1024 };
            p.io.map.insert(b + DCOUNT, u32::from(failure == 1));
            p.io.map.insert(b + STA, DATAEND | DBCKEND);
            if failure <= 1 {
                assert_eq!(p.poll(5), Err(SsResult::Io));
            } else {
                assert_eq!(p.poll(5), Ok(None));
                if failure == 2 {
                    p.io.map.insert(b + STA, CMDREND);
                    p.io.map.insert(b + RESPCMD, 12);
                    p.io.map.insert(b + RESP1, 1 << 31);
                    assert_eq!(p.poll(6), Err(SsResult::Io));
                }
            }
            p.io.map.insert(b + STA, empty(h));
            assert_eq!(p.abort(), Err(SsResult::Fault));
            assert_eq!(
                p.begin(Op::Read, 1, 512, None, 7, 1000),
                Err(SsResult::State)
            );
        }
    }
}

#[test]
fn h7_idma_never_accesses_fifo_and_releases_rx_cache_only_after_handoff() {
    let b = Host::H743.base();
    for bytes in [512, 1024, 2048] {
        for write in [false, true] {
            let mut p = Card::<_, 2048, _>::with_window(Model::default(), Dma(WIN));
            data(&mut p, write, bytes);
            p.io.map.insert(b + STA, DATAEND | (1 << 12) | (1 << 14));
            assert_eq!(p.poll(5), Ok(None));
            assert!(!p.io.map.contains_key(&0xe000_ef5c));
            assert_eq!(p.io.map[&(b + CTRL)], 1);
            for index in (0..bytes as u32).step_by(4) {
                let a = WIN + index;
                if write {
                    assert_eq!(p.io.map[&a], 0xabab_abab);
                } else {
                    p.io.map.insert(a, index);
                }
            }
            p.io.map.insert(b + STA, DATAEND);
            assert_eq!(p.poll(6), Ok(None));
            assert_eq!(p.io.map[&(b + CTRL)], 0);
            assert_eq!(
                p.io.trace.iter().filter(|x| x.0 == 0xe000_ef5c).count(),
                if write { 0 } else { bytes / 32 }
            );
            assert!(!p.io.map.contains_key(&(b + FIFO)));
            if bytes > 512 {
                stop(&mut p, write);
            } else if write {
                p.io.map.insert(b + STA, empty(Host::H743));
                assert_eq!(p.poll(8), Ok(None));
                p.io.map.insert(b + STA, CMDREND);
                p.io.map.insert(b + RESPCMD, 13);
                p.io.map.insert(b + RESP1, 0x900);
                assert!(p.poll(8).unwrap().is_some());
            }
            if !write {
                for burst in 1..=bytes / 32 {
                    assert_eq!(p.poll(11).unwrap().is_some(), burst == bytes / 32);
                }
                for index in (0..bytes).step_by(4) {
                    assert_eq!(
                        &p.reader.buffer[index..index + 4],
                        &(index as u32).to_le_bytes()
                    );
                }
            }
            assert_eq!(p.reader.phase, Phase::Complete);
            assert_eq!(p.abort(), Ok(()));
        }
    }
}

#[test]
fn h7_idma_bad_addresses_incomplete_stop_and_inflight_abort_stay_isolated() {
    let b = Host::H743.base();
    for a in [0x2000_0000, WIN + 4, 0x2407_fe00] {
        let mut p = Card::<_, 2048, _>::with_window(Model::default(), Dma(a));
        assert_eq!(
            p.begin(Op::Read, 1, 512, None, 7, 1000),
            Err(SsResult::Invalid)
        );
        assert_eq!(p.io.writes, 0);
    }
    for stage in 0..7 {
        let mut p = Card::<_, 2048, _>::with_window(Model::default(), Dma(WIN));
        if stage == 0 {
            p.io.map.insert(b + CTRL, 1);
            assert_eq!(
                p.begin(Op::Read, 1, 512, None, 7, 1000),
                Err(SsResult::Fault)
            );
        } else {
            data(&mut p, false, 512);
            p.io.map.insert(b + STA, DATAEND);
            match stage {
                2 => {
                    p.io.map.insert(b + STA, DATAEND | (1 << 27));
                }
                3 => {
                    p.io.map.insert(b + DCOUNT, 1);
                }
                4 => {
                    p.io.sequence.insert(b + CTRL, [1].into());
                }
                5 => {
                    p.io.map.insert(b + 0x58, WIN + 32);
                }
                6 => {
                    p.io.sequence.insert(b + STA, [DATAEND, DATAEND | 2].into());
                }
                _ => {}
            }
            if stage > 1 {
                assert!(matches!(p.poll(7), Err(SsResult::Io | SsResult::Fault)));
            }
        }
        assert_eq!(p.abort(), Err(SsResult::Fault));
        assert!(!p.io.map.contains_key(&0xe000_ef5c));
        assert!(p.reader.dma.as_ref().unwrap().owned());
    }
}

#[test]
fn abort_of_either_active_idma_leaves_peer_session_and_buffer_intact() {
    for (a, b) in [
        (Host::H743, Host::H743Second),
        (Host::H743Second, Host::H743),
    ] {
        let mut good = Card::<_, 2048, _>::with_host_window(a, Model::default(), Dma(WIN));
        let mut bad = Card::<_, 2048, _>::with_host_window(b, Model::default(), Dma(WIN + 2048));
        data(&mut good, false, 512);
        // Both adapters see the same memory and MMIO state on the CM7.
        core::mem::swap(&mut bad.io, &mut good.io);
        let peer = a.base();
        assert_eq!(bad.io.map[&(peer + CTRL)], 1);
        for i in (0..512).step_by(4) {
            bad.io.map.insert(WIN + i, 0xcafe_0000 + i);
        }
        let before = bad.io.writes;
        data(&mut bad, true, 512);
        assert_eq!(bad.io.map[&(b.base() + CTRL)], 1);
        assert_eq!(bad.abort(), Err(SsResult::Fault));
        assert!(bad.reader.dma.as_ref().unwrap().owned());
        assert!(bad.io.trace[before..bad.io.writes]
            .iter()
            .all(|&(addr, _)| !(peer..peer + 0x400).contains(&addr)
                && !(WIN..WIN + 2048).contains(&addr)));
        core::mem::swap(&mut bad.io, &mut good.io);
        assert_eq!(good.io.map[&(peer + CTRL)], 1);
        assert_eq!(good.io.map[&(peer + 0x58)], WIN);
        good.io.map.insert(peer + STA, DATAEND);
        assert_eq!(good.poll(6), Ok(None));
        for index in 1..=16 {
            assert_eq!(good.poll(7).unwrap().is_some(), index == 16);
        }
        for (i, w) in good.reader.buffer[..512].chunks_exact(4).enumerate() {
            assert_eq!(w, (0xcafe_0000 + 4 * i as u32).to_le_bytes());
        }
        assert_eq!(good.abort(), Ok(()));
    }
}

#[test]
fn hosts_share_one_kernel_clock_but_keep_individual_rates() {
    let io = crate::model::Clocked::<48_000_000, 0, 3>::default();
    let primary = Host::H743.clock(&io);
    let second = Host::H743Second.clock(&io);
    assert_eq!((primary.startup, second.startup), (SLOW, SLOW));
    assert_eq!((primary.data, second.data), (SLOW, (1 << 17) | 3));
    assert_eq!((primary.timeout, second.timeout), (40_000, 1_600_000));
    type Rates = crate::model::Clocked<48_000_000, 0, 3>;
    assert!(!Host::H743.accelerated::<Rates>());
    assert!(Host::H743Second.accelerated::<Rates>());
}

type Clocked = crate::model::Clocked<48_000_000, 1>;
type Accelerated = Card<Clocked, 2048, Dma>;
const SLOW: u32 = 1 << 17 | 120;
const FAST: u32 = 1 << 17 | 1;

fn staged(command: Op, bytes: usize) -> Accelerated {
    let mut p = Accelerated::with_window(Clocked::default(), Dma(WIN));
    let buf = [0x7a; 2048];
    p.begin(
        command,
        0,
        bytes,
        (command == Op::Program).then_some(&buf[..bytes]),
        0,
        1000,
    )
    .unwrap();
    let b = Host::H743.base();
    p.io.write(b + 4, SLOW);
    p.reader.rca = 1 << 16;
    p.reader.phase = Phase::Wait(Command::Csd);
    p.io.write(b + STA, CMDREND);
    p.io.write(b + RESP1, 0x4000_0032);
    p.io.write(b + RESP2, 9 << 16);
    p.io.write(b + RESP3, 0x1100 << 16);
    p
}
fn select_card(p: &mut Accelerated) {
    let b = Host::H743.base();
    assert_eq!(p.poll(0), Ok(None));
    assert_eq!(p.reader.phase, Phase::Issue(Command::Select, 2));
    for (tick, cmd) in [(2, 7), (4, 13)] {
        p.io.write(b + STA, empty(Host::H743));
        assert_eq!(p.poll(tick), Ok(None));
        assert_eq!(p.io.read(b + 4), SLOW);
        assert_eq!(p.io.read(b + CMD) & 63, cmd);
        p.io.write(b + STA, CMDREND);
        p.io.write(b + RESPCMD, cmd);
        p.io.write(b + RESP1, 0x900);
        assert_eq!(p.poll(tick), Ok(None));
    }
    assert!(!p.reader.data_clock);
    assert_eq!(p.io.read(b + 4), SLOW);
    p.io.write(b + STA, empty(Host::H743));
}

#[test]
fn transfer_clock_requires_csd_and_tran_and_follows_width_before_dma() {
    let b = Host::H743.base();
    for bad in [0, 0x31, 0x5a, 255] {
        let mut p = staged(Op::Read, 512);
        p.io.write(b + RESP1, 0x4000_0000 | bad);
        assert_eq!(p.poll(0), Err(SsResult::Unsupported));
        assert_eq!(p.io.read(b + 4), SLOW);
        assert!(p.abort().is_ok());
    }
    for (bytes, width) in [(512, 0), (2048, 1 << 14)] {
        let mut p = staged(Op::Read, bytes);
        select_card(&mut p);
        if width != 0 {
            // Continue at the point after SCR, ACMD6 and status confirmation.
            p.reader.width = wide::Width::Active;
            p.io.write(b + 4, SLOW | width);
        }
        for busy in [1 << 12, 1 << 13, 1 << 20] {
            p.io.write(b + STA, busy);
            assert_eq!(p.poll(6), Ok(None));
            assert_eq!(p.io.read(b + 4), SLOW | width);
            assert_eq!(p.io.read(b + CTRL), 0);
        }
        p.io.write(b + STA, empty(Host::H743));
        assert_eq!(p.poll(6), Ok(None));
        assert_eq!(p.io.read(b + 4), FAST | width);
        assert_eq!(p.io.read(b + DTIMER), 4_800_000 * (bytes as u32 / 512));
        let pos = |a| p.io.0.trace.iter().rposition(|x| x.0 == a).unwrap();
        assert!(pos(b + 4) < pos(b + CTRL) && pos(b + CTRL) < pos(b + CMD));
        assert_eq!(p.io.read(b + CMD) & 63, if width == 0 { 17 } else { 18 });
        assert_eq!(p.abort(), Err(SsResult::Fault));
        assert_eq!(p.io.read(b + 4), SLOW);
    }
}
#[test]
fn transfer_clock_failures_do_not_arm_dma_or_publish_a_write() {
    let b = Host::H743.base();
    for failure in 0..4 {
        let mut p = staged(Op::Program, 512);
        select_card(&mut p);
        for _ in 0..16 {
            assert_eq!(p.poll(6), Ok(None));
        }
        assert_eq!(p.reader.phase, Phase::Issue(Command::Program, 6));
        match failure {
            0 => p.io.write(b + 4, SLOW | 1 << 14),
            1 => {
                p.io.0.sequence.insert(b + 4, [SLOW, SLOW].into());
            }
            2 => p.reader.width = wide::Width::Offered,
            _ => p.reader.dma = None,
        }
        let expected = if failure < 2 {
            SsResult::Io
        } else {
            SsResult::State
        };
        assert_eq!(p.poll(6), Err(expected));
        assert_eq!(p.io.read(b + CTRL), 0);
        assert_eq!(p.io.read(b + CMD) & 63, 13);
        assert_eq!(p.reader.write, WritePhase::Staged);
        assert!(p.abort().is_ok());
        assert_eq!(p.io.read(b + 4), SLOW);
    }
}
#[test]
fn transfer_clock_drift_rejects_next_command_until_reset() {
    let b = Host::H743.base();
    let mut p = staged(Op::Read, 512);
    select_card(&mut p);
    assert_eq!(p.poll(6), Ok(None));
    p.io.write(b + STA, CMDREND);
    p.io.write(b + RESPCMD, 17);
    assert_eq!(p.poll(6), Ok(None));
    p.io.write(b + STA, DATAEND);
    assert_eq!(p.poll(7), Ok(None));
    for n in 0..16 {
        assert_eq!(p.poll(7).unwrap().is_some(), n == 15);
    }
    assert_eq!(p.reader.phase, Phase::Complete);
    assert_eq!(p.io.read(b + 4), FAST);
    p.begin(Op::Read, 1, 512, None, 8, 1000).unwrap();
    p.io.write(b + STA, empty(Host::H743));
    assert_eq!(p.poll(10), Ok(None));
    p.io.write(b + STA, CMDREND);
    p.io.write(b + RESPCMD, 13);
    assert_eq!(p.poll(10), Ok(None));
    p.io.write(b + 4, SLOW);
    p.io.write(b + STA, empty(Host::H743));
    assert_eq!(p.poll(12), Err(SsResult::Io));
    assert_eq!(p.io.read(b + CTRL), 0);
    assert_eq!(p.abort(), Ok(()));
    assert!(!p.reader.data_clock);
    assert_eq!(p.io.read(b + 4), SLOW);
}
