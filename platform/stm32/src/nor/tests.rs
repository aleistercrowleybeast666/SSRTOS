use super::*;
use crate::model::Model;
use Write::*;

const CR: u32 = Q::<false>::CR;
const DCR: u32 = CR + 4;
const SR: u32 = CR + 8;
const FCR: u32 = CR + 12;
const DLR: u32 = CR + 16;
const CCR: u32 = CR + 20;
const AR: u32 = CR + 24;
const DR: u32 = CR + 32;
fn port() -> Port<Model> {
    let mut io = Model::default();
    io.map.insert(CR, (63 << 24) | 1);
    io.map.insert(DCR, (22 << 16) | (7 << 8));
    io.w1c.insert(FCR, SR);
    Port::new(io)
}
fn complete<const G4: bool>(p: &mut Port<Model, G4>, s: Step, response: &[u8]) -> bool {
    reply(p, s, response).unwrap()
}
fn reply<const G4: bool>(p: &mut Port<Model, G4>, s: Step, response: &[u8]) -> Ss<bool> {
    assert!(response.len() <= Q::<G4>::FIFO as usize);
    assert_eq!(p.phase, Phase::Issue(s));
    assert_eq!(p.poll(0), Ok(None));
    assert_eq!(p.phase, Phase::Wait(s));
    assert_eq!(p.poll(0), Ok(None)); // no tight loop when not ready
    assert_eq!(p.phase, Phase::Wait(s));
    p.io.map
        .insert(Q::<G4>::SR, 2 | ((response.len() as u32) << 8));
    p.io.sequence.insert(
        Q::<G4>::DR,
        response.iter().copied().map(u32::from).collect(),
    );
    assert_eq!(p.poll(0), Ok(None));
    p.io.map.insert(Q::<G4>::SR, 2);
    Ok(p.poll(0)?.is_some())
}
fn identity<const G4: bool>(p: &mut Port<Model, G4>) {
    assert!(!complete(p, Step::Status, &[0]));
    assert!(!complete(p, Step::Identity, &[0xef, 0x40, 0x17]));
}

#[test]
fn read_restores_idle_and_never_changes_flash() {
    let mut p = port();
    p.start(Command::Read, 0x7000, None, 0, 1000).unwrap();
    identity(&mut p);
    assert!(complete(&mut p, Step::Data, &[0xaa; 32]));
    assert_eq!(p.data, [0xaa; 32]);
    assert_eq!(p.io.map[&AR], 0x7000);
    assert_eq!(p.io.map[&DLR], 31);
    assert_eq!(p.io.map[&CCR], 0x0500_2503);
    assert!(p
        .io
        .trace
        .iter()
        .all(|&(a, v)| a != DR && (a != CCR || matches!(v & 255, 5 | 0x9f | 3))));
    assert_eq!(
        p.start(Command::Read, 0x7001, None, 0, 1000),
        Err(SsResult::Invalid)
    );
    assert_eq!(
        p.start(Command::Erase, 0x7020, None, 0, 1000),
        Err(SsResult::Invalid)
    );
}
#[test]
fn program_and_erase_validate_data_before_success() {
    for cmd in [Command::Program, Command::Erase] {
        let mut p = port();
        let data = [0x43; 32];
        p.start(
            cmd,
            0x7000,
            (cmd == Command::Program).then_some(&data),
            0,
            1000,
        )
        .unwrap();
        identity(&mut p);
        complete(&mut p, Step::Modify(Protection), &[0]);
        if cmd == Command::Program {
            complete(&mut p, Step::Modify(Blank), &[255; 32]);
        }
        complete(&mut p, Step::Modify(Enable), &[]);
        assert!(p.uncertain);
        complete(&mut p, Step::Modify(Check), &[2]);
        complete(&mut p, Step::Modify(Submit), &[]);
        assert_eq!(p.io.map[&AR], 0x7000);
        assert_eq!(
            p.io.map[&CCR] & 255,
            if cmd == Command::Program { 2 } else { 0x20 }
        );
        complete(&mut p, Step::Modify(Busy), &[1]);
        assert!(p.uncertain);
        complete(&mut p, Step::Modify(Busy), &[0]);
        if cmd == Command::Program {
            assert!(complete(&mut p, Step::Modify(Verify), &data));
            assert_eq!(
                p.io.trace
                    .iter()
                    .filter(|&&(a, v)| a == DR && v == 0x43)
                    .count(),
                32
            );
        } else {
            for i in 0..128 {
                assert_eq!(complete(&mut p, Step::Modify(Verify), &[255; 32]), i == 127);
                assert_eq!(p.io.map[&AR], 0x7000 + i * 32);
            }
        }
        assert_eq!(p.phase, Phase::Idle);
        assert!(!p.uncertain);
    }
}
#[test]
fn never_reissue_unknown_operation_or_publish_short_reads() {
    let mut p = port();
    p.start(Command::Erase, 0x7000, None, 0, 1000).unwrap();
    identity(&mut p);
    complete(&mut p, Step::Modify(Protection), &[0]);
    p.poll(0).unwrap();
    assert_eq!(p.abort(), Err(SsResult::Fault));
    assert_eq!(
        p.start(Command::Read, 0x7000, None, 0, 1000),
        Err(SsResult::Busy)
    );
    let mut p = port();
    p.start(Command::Read, 0x7000, None, 0, 1000).unwrap();
    identity(&mut p);
    p.poll(0).unwrap();
    p.io.map.insert(SR, 2 | (31 << 8));
    assert_eq!(p.poll(0), Err(SsResult::Io));
    assert_eq!(p.abort(), Err(SsResult::Fault));
}

// A non-reset static clock is part of the physical port contract. Share
// the same model between platform setup and the first storage transaction.
use crate::model::Clocked as Board;

#[test]
fn static_kernel_clock_matches_storage_and_abort() {
    fn check<const HZ: u32>(divider: u32) {
        let devices = [crate::Device {
            kind: crate::Kind::QuadSpi,
            parameter: 1,
            ..crate::model::D
        }];
        let mut b = crate::h743::H743 {
            io: Board::<HZ>::default(),
            devices: &devices,
        };
        b.init(devices[0]).unwrap();
        let expected = (divider << 24) | 1;
        assert_eq!(b.io.read(CR), expected);
        let mut p = Port::<_>::new(b.io);
        p.start(Command::Read, 0, None, 0, 1000).unwrap();
        assert_eq!(p.poll(1), Ok(None));
        assert_eq!(p.io.read(CCR), SINGLE | READ | 5);
        p.abort().unwrap();
        p.io.write(CR, expected ^ (1 << 24));
        p.start(Command::Read, 0, None, 2, 1000).unwrap();
        assert_eq!(p.poll(3), Err(SsResult::Busy));
        assert_eq!(p.abort(), Err(SsResult::Fault));
    }
    check::<64_000_000>(63);
    check::<48_000_000>(47);
    check::<97_500_000>(97);
    check::<200_000_000>(199);
}

type G = Q<true>;
type Split = Port<Model, true>;
fn split_port() -> Split {
    let mut io = Model::default();
    io.w1c.insert(G::FCR, G::SR);
    G::init(&mut io).unwrap();
    Port::new(io)
}
const LAST: u32 = 0x7f_ffe0;

#[test]
fn g4_id_uses_ahb3_16mhz_or_static_selector_and_only_bank_one() {
    use ss_driver::{Backend, Operation};
    let device = crate::Device {
        kind: crate::Kind::QuadSpi,
        parameter: 0,
        ..crate::model::D
    };
    let list = [device];
    let mut b = crate::g474::G474 {
        io: Model::default(),
        devices: &list,
    };
    b.io.map.insert(0x4002_109c, u32::MAX);
    b.init(device).unwrap();
    assert_eq!(b.io.map[&0x4002_109c], !(3 << 20));
    assert_eq!(b.io.map[&0x4002_1050], 256);
    assert_eq!(b.io.map[&0xa000_1000], (15 << 24) | 1);
    assert!(!b.io.map.contains_key(&CR));
    assert_eq!(G::LEVEL, 0x1f00);
    assert_eq!(G::FIFO, 16);
    let read = |i| crate::model::req(Operation::QspiIdentify, i, 0);
    b.io.sequence.insert(G::SR, [0, 0x302, 0].into());
    b.io.sequence.insert(G::DR, [0xef, 0x40, 0x17].into());
    assert_eq!(b.transfer(read(0)), Ok(0xef4017));
    assert_eq!(b.io.map[&G::CCR], 0x0500_019f);
    b.io.sequence.insert(G::SR, [0, 0x402, 0].into());
    b.io.sequence.insert(G::DR, [1, 2, 3, 4].into());
    assert_eq!(b.transfer(read(64)), Ok(0x04030201));
    assert_eq!(b.io.map[&G::AR], 252);
    assert_eq!(b.transfer(read(65)), Err(SsResult::Invalid));
    b.io.map.insert(G::SR, 16 << 8);
    assert_eq!(b.transfer(read(0)), Err(SsResult::Busy));
    assert_eq!(b.init(device), Err(SsResult::Busy));

    let mut io = Board::<170000000>::default();
    G::init(&mut io).unwrap();
    assert_eq!(io.read(G::CR), (169 << 24) | 1);
    assert!(!io.0.map.contains_key(&0x4002_109c));
    let mut port = Port::<_, true>::new(io);
    port.start(Command::Read, LAST, None, 0, 1000).unwrap();
    assert!(port.poll(0).unwrap().is_none());
    assert!(port.abort().is_ok());
}
#[test]
fn g4_split_read_requires_both_halves_and_restarts_at_zero() {
    let mut p = split_port();
    for cancel in [true, false] {
        p.start(Command::Read, LAST, None, 0, 1000).unwrap();
        identity(&mut p);
        assert!(!complete(&mut p, Step::Data, &[1; 16]));
        assert_eq!(p.io.map[&G::AR], LAST);
        assert_eq!(p.io.map[&G::DLR], 15);
        if cancel {
            p.abort().unwrap();
            continue;
        }
        assert!(complete(&mut p, Step::Data, &[2; 16]));
        assert_eq!(p.io.map[&G::AR], LAST + 16);
        assert_eq!(&p.data[..16], &[1; 16]);
        assert_eq!(&p.data[16..], &[2; 16]);
    }
    p.start(Command::Read, LAST, None, 0, 1000).unwrap();
    identity(&mut p);
    assert!(!complete(&mut p, Step::Data, &[1; 16]));
    p.poll(0).unwrap();
    p.io.map.insert(G::SR, 2 | (15 << 8));
    assert_eq!(p.poll(0), Err(SsResult::Io));
    assert_eq!(p.abort(), Err(SsResult::Fault));
}

fn program_ready() -> Split {
    let mut p = split_port();
    let mut data = [0x17; 32];
    data[16..].fill(0x48);
    p.start(Command::Program, LAST, Some(&data), 0, 1000)
        .unwrap();
    identity(&mut p);
    complete(&mut p, Step::Modify(Protection), &[0]);
    complete(&mut p, Step::Modify(Blank), &[255; 16]);
    p
}
fn submit(p: &mut Split, addr: u32) {
    complete(p, Step::Modify(Enable), &[]);
    assert!(p.uncertain);
    complete(p, Step::Modify(Check), &[2]);
    complete(p, Step::Modify(Submit), &[]);
    assert_eq!(p.io.map[&G::AR], addr);
    assert_eq!(p.io.map[&G::DLR], 15);
    complete(p, Step::Modify(Busy), &[1]);
    complete(p, Step::Modify(Busy), &[0]);
    assert!(p.uncertain);
}
#[test]
fn g4_precheck_entire_page_before_write_enable() {
    let mut p = program_ready();
    assert_eq!(
        reply(&mut p, Step::Modify(Blank), &[0; 16]),
        Err(SsResult::Full)
    );
    assert!(!p
        .io
        .trace
        .iter()
        .any(|&(a, v)| a == G::DR || (a == G::CCR && v & 255 == 6)));
    assert!(p.abort().is_ok());
}

#[test]
fn g4_partial_program_is_quarantined_until_both_halves_verify() {
    for fault in 0..=4 {
        let mut p = program_ready();
        complete(&mut p, Step::Modify(Blank), &[255; 16]);
        submit(&mut p, LAST);
        if fault == 1 {
            assert_eq!(
                reply(&mut p, Step::Modify(Verify), &[0; 16]),
                Err(SsResult::Io)
            );
        } else {
            assert!(!complete(&mut p, Step::Modify(Verify), &[0x17; 16]));
            if fault == 3 {
                complete(&mut p, Step::Modify(Enable), &[]);
                assert_eq!(reply(&mut p, Step::Modify(Check), &[0]), Err(SsResult::Io));
            } else if fault != 2 {
                submit(&mut p, LAST + 16);
                if fault == 0 {
                    assert!(complete(&mut p, Step::Modify(Verify), &[0x48; 16]));
                    assert!(!p.uncertain);
                    let mut writes =
                        p.io.trace
                            .iter()
                            .filter(|&&(a, _)| a == G::DR)
                            .map(|&(_, v)| v);
                    for i in 0..32 {
                        assert_eq!(writes.next(), Some(if i < 16 { 0x17 } else { 0x48 }));
                    }
                    assert_eq!(writes.next(), None);
                    p.start(Command::Read, LAST, None, 0, 1000).unwrap();
                    continue;
                }
                assert_eq!(
                    reply(&mut p, Step::Modify(Verify), &[0; 16]),
                    Err(SsResult::Io)
                );
            }
        }
        assert_eq!(p.abort(), Err(SsResult::Fault));
        assert_eq!(
            p.start(Command::Read, LAST, None, 0, 1000),
            Err(SsResult::Busy)
        );
    }
}

#[test]
fn g4_erase_verifies_all_256_fifo_windows() {
    let mut p = split_port();
    p.start(Command::Erase, 0x7ff000, None, 0, 1000).unwrap();
    identity(&mut p);
    for (w, bytes) in [
        (Protection, &[0][..]),
        (Enable, &[]),
        (Check, &[2]),
        (Submit, &[]),
        (Busy, &[0]),
    ] {
        complete(&mut p, Step::Modify(w), bytes);
    }
    for i in 0..256 {
        assert_eq!(complete(&mut p, Step::Modify(Verify), &[255; 16]), i == 255);
        assert_eq!(p.io.map[&G::AR], 0x7ff000 + i * 16);
    }
}
