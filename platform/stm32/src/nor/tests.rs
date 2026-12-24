use super::*;
use crate::model::Model;
use Write::*;
fn port() -> Port<Model> {
    let mut io = Model::default();
    io.map.insert(CR, (63 << 24) | 1);
    io.map.insert(DCR, (22 << 16) | (7 << 8));
    io.w1c.insert(FCR, SR);
    Port::new(io)
}
fn complete(p: &mut Port<Model>, s: Step, response: &[u8]) -> bool {
    assert_eq!(p.phase, Phase::Issue(s));
    assert_eq!(p.poll(0), Ok(None));
    assert_eq!(p.phase, Phase::Wait(s));
    assert_eq!(p.poll(0), Ok(None)); // no tight loop when not ready
    assert_eq!(p.phase, Phase::Wait(s));
    p.io.map.insert(SR, 2 | ((response.len() as u32) << 8));
    p.io.sequence
        .insert(DR, response.iter().copied().map(u32::from).collect());
    assert_eq!(p.poll(0), Ok(None));
    p.io.map.insert(SR, 2);
    p.poll(0).unwrap().is_some()
}
fn identity(p: &mut Port<Model>) {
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
        let mut p = Port::new(b.io);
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
