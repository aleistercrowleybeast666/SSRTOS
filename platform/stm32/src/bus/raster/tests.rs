use super::*;
use crate::model::{Model, D};

static D2: [Device; 1] = [Device {
    kind: Kind::Dma2d,
    parameter: (16 << 16) | 64,
    dma: true,
    outputs: 0,
    ..D
}];
const BASE: u32 = 0x2401_0000;
type PortModel = Controller<'static, Model>;
fn ready() -> PortModel {
    let mut io = Model::default();
    io.w1c.insert(CLEAR, ISR);
    io.map.insert(ISR, 0x3f);
    initialize(&mut io).unwrap();
    assert_eq!(io.read(ISR), 0);
    Controller::new(Host::Routed, io, &D2)
}
fn request(command: u32, rx: usize) -> Transfer {
    Transfer {
        owner: 3,
        thread: 2,
        device: 0,
        bus: Bus::Raster,
        endpoint: command,
        receive: rx,
        timeout: 10,
    }
}
fn area(rect: [u16; 8]) -> [u8; 16] {
    let mut data = [0; 16];
    for (chunk, field) in data.chunks_exact_mut(2).zip(rect) {
        chunk.copy_from_slice(&field.to_le_bytes());
    }
    data
}
fn begin(p: &mut PortModel) {
    p.start(request(FILL, 0), &area([0, 0, 64, 16, 0, 0, 0xf81f, 0]))
        .unwrap();
    assert_eq!(p.io.read(B), 3 << 16 | START);
    assert_eq!(p.io.read(B + 0x38), 0xf81f);
    assert_eq!(p.io.read(B + 0x3c), BASE);
    assert_eq!(p.io.read(SIZE), 64 << 16 | 16);
    assert_eq!(p.step(), Ok(None));
}
fn done(p: &mut PortModel) {
    p.io.map.insert(ISR, DONE);
    assert_eq!(p.step(), Ok(None));
    p.io.map.insert(B, 0);
    assert_eq!(p.step(), Ok(Some(&[][..])));
    assert_eq!(p.io.read(ISR), 0);
}

#[test]
fn fill_copy_range_and_readback_reauthorization() {
    let mut p = ready();
    let read = area([0, 0, 1, 1, 0, 0, 0, 0]);
    assert_eq!(p.start(request(READ, 2), &read), Err(SsResult::State));
    begin(&mut p);
    done(&mut p);
    let before = p.io.writes;
    for rect in [
        [0, 0, 1, 1, 0, 0, 0, 0],
        [1, 0, 2, 2, 0, 0, 0, 0],
        [63, 15, 2, 1, 0, 0, 0, 0],
        [63, 15, 1, 1, 64, 0, 0, 0],
        [0, 0, 1, 1, 16, u16::MAX, 0, 0],
        [0, 0, 1, 0, 2, 0, 0, 0],
        [0, 0, 1, 1, 2, 0, 42, 0],
        [0, 0, 1, 1, 2, 0, 0, 1],
    ] {
        assert_eq!(
            p.start(request(COPY, 0), &area(rect)),
            Err(SsResult::Invalid)
        );
        assert!(!p.armed());
    }
    assert_eq!(before, p.io.writes);
    p.start(request(COPY, 0), &area([32, 8, 32, 8, 0, 1, 0, 0]))
        .unwrap();
    assert_eq!(p.io.read(B + 12), BASE + 128);
    assert_eq!(p.io.read(B + 60), BASE + 1088);
    assert_eq!(p.io.read(B + 16), 32);
    assert_eq!(p.io.read(B + 64), 32);
    done(&mut p);
    p.forget_owner(4);
    p.start(request(READ, 2), &read).unwrap();
    assert_eq!(p.step(), Ok(Some(&[0, 0][..])));
    p.forget_owner(3);
    assert_eq!(p.start(request(READ, 2), &read), Err(SsResult::State));
    let partial = area([0, 0, 64, 15, 0, 0, 0, 0]);
    assert_eq!(p.start(request(FILL, 0), &partial), Err(SsResult::State));
}

#[test]
fn partial_cpu_access_retakes_whole_lines_and_preserves_neighbors() {
    let mut p = ready();
    begin(&mut p);
    done(&mut p);
    p.io.map.insert(0xe000_ed14, 1 << 16);
    p.io.trace.clear();
    let mut upload = [0xab; 64];
    upload[..16].copy_from_slice(&area([15, 0, 24, 1, 0, 0, 0, 0]));
    p.start(request(UPLOAD, 0), &upload).unwrap();
    assert_eq!(p.step(), Ok(Some(&[][..])));
    assert_eq!(
        &p.io.trace[..3],
        &[
            (0xe000_ef5c, BASE),
            (0xe000_ef5c, BASE + 32),
            (0xe000_ef5c, BASE + 64)
        ]
    );
    assert_eq!(
        &p.io.trace[27..],
        &[
            (0xe000_ef68, BASE),
            (0xe000_ef68, BASE + 32),
            (0xe000_ef68, BASE + 64)
        ]
    );
    let read = area([14, 0, 32, 1, 0, 0, 0, 0]);
    p.start(request(READ, 64), &read).unwrap();
    let data = p.step().unwrap().unwrap();
    assert_eq!(&data[..2], &[0; 2]);
    assert_eq!(&data[2..50], &[0xab; 48]);
    assert_eq!(&data[50..], &[0; 14]);
    assert_eq!(
        p.start(request(READ, 64), &area([0, 0, 33, 1, 0, 0, 0, 0])),
        Err(SsResult::Invalid)
    );
    assert_eq!(
        p.start(request(UPLOAD, 0), &upload[..63]),
        Err(SsResult::Invalid)
    );
}

#[test]
fn rejects_bad_surface_and_wrong_address_latch_before_start() {
    for bad in [0x2000_0000, BASE + 2, 0x2407_ffe0, 0xffff_ffe0] {
        let mut p = ready();
        p.io.map.insert(0x2000_0000, bad);
        assert_eq!(
            p.start(request(FILL, 0), &area([0, 0, 64, 16, 0, 0, 0, 0])),
            Err(SsResult::State)
        );
        assert!(!p.armed());
    }
    let mut p = ready();
    p.io.sequence.insert(B + 0x3c, [BASE + 32].into());
    assert_eq!(
        p.start(request(FILL, 0), &area([0, 0, 64, 16, 0, 0, 0, 0])),
        Err(SsResult::Fault)
    );
    assert_eq!(p.io.read(B) & START, 0);
    p.abort().unwrap();
    p.io.map.insert(B, START);
    assert_eq!(initialize(&mut p.io), Err(SsResult::Busy));
}

#[test]
fn hardware_error_and_abort_keep_window_locked_until_stop() {
    let mut p = ready();
    begin(&mut p);
    p.io.map.insert(ISR, DONE | 1);
    assert_eq!(p.step(), Err(SsResult::Io));
    assert_eq!(p.abort(), Err(SsResult::Busy));
    assert!(p.armed());
    assert_eq!(p.start(request(READ, 2), &[0; 16]), Err(SsResult::Busy));
    p.io.map.insert(B, 0);
    p.abort().unwrap();
    assert!(!p.armed());
    assert_eq!(
        p.start(request(READ, 2), &area([0, 0, 1, 1, 0, 0, 0, 0])),
        Err(SsResult::State)
    );
}
