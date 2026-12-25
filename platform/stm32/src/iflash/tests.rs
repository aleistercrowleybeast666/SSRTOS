//! Independent CMSIS register offsets and command ordering, synthetic storage.
//! No chip timing, retention, brownout, wait-state or erase claims.
extern crate std;
use super::*;
use std::{collections::BTreeMap, vec::Vec};
const USER: Caller = (3, 2);
const OTHER: Caller = (3, 1);
const F1: [u32; 7] = [0x0800_fc00, 1024, 1024, 2, 0, 65536, 3];
const F4: [u32; 7] = [0x0806_0000, 131072, 131072, 4, 0, 524288, 3];
const G4: [u32; 7] = [0x0804_1000, 2048, 2048, 8, 1, 524288, 3];
const H7: [u32; 7] = [0x081e_0000, 131072, 131072, 32, 1, 2097152, 3];

struct Model {
    cr: u32,
    sr: u32,
    ack: u32,
    key: u32,
    access: u32,
    lock: u32,
    busy: u32,
    cells: BTreeMap<u32, u32>,
    writes: Vec<(u32, u32)>,
    unlocked: bool,
    key1: bool,
    reads: usize,
}
impl Model {
    fn new(series: u8) -> Self {
        let (block, cr, sr, key, lock, density, cap, busy) = match series {
            F103 => (0x40022000, 16, 12, 4, 128, 0x1ffff7e0, 64, 1),
            F407 => (0x40023c00, 16, 12, 4, 1 << 31, 0x1fff7a22, 512, 1 << 16),
            G474 => (0x40022000, 20, 16, 8, 3 << 30, 0x1fff75e0, 512, 1 << 16),
            H743 => (0x52002100, 12, 16, 4, 1, 0x1ff1e880, 2048, 4),
            _ => panic!(),
        };
        let mut cells = BTreeMap::from([(block + cr, lock), (density, cap)]);
        if series == F103 {
            cells.insert(0x40021000, 3);
        }
        if series == G474 {
            cells.insert(block + 32, 1 << 22);
        }
        if series == G474 || series == F407 {
            cells.insert(block, 0x705);
        }
        Self {
            cr: block + cr,
            sr: block + sr,
            ack: block + if series == H743 { 20 } else { sr },
            key: block + key,
            access: block,
            lock,
            busy,
            cells,
            writes: Vec::new(),
            unlocked: true,
            key1: false,
            reads: 0,
        }
    }
    fn cell(&self, addr: u32) -> u32 {
        self.cells
            .get(&addr)
            .copied()
            .unwrap_or(if (BASE..BASE + 2097152).contains(&addr) {
                u32::MAX
            } else {
                0
            })
    }
    fn status(&mut self, value: u32) {
        self.cells.insert(self.sr, value);
    }
}
impl Registers for Model {
    fn read(&mut self, a: u32) -> u32 {
        if (BASE..BASE + 2097152).contains(&a) {
            self.reads += 1;
        }
        self.cell(a)
    }
    fn write(&mut self, a: u32, v: u32) {
        self.writes.push((a, v));
        if a == self.key {
            if self.unlocked && self.key1 && v == 0xcdef89ab {
                self.cells.insert(self.cr, self.lock & (1 << 30));
            }
            self.key1 = v == 0x45670123;
        } else if a == self.ack {
            self.status(self.cell(self.sr) & !v);
        } else {
            if a == self.cr {
                assert_eq!(self.cell(self.sr) & self.busy, 0, "wrote CR while busy");
                let opt = self.lock & (1 << 30);
                assert_eq!(self.cell(self.cr) & self.lock, opt, "locked command");
                if opt != 0 {
                    assert_eq!(v & opt, opt, "G4 option lock not preserved");
                }
            }
            self.cells.insert(a, v);
        }
    }
    fn read_byte(&mut self, _: u32) -> u8 {
        panic!()
    }
    fn write_byte(&mut self, _: u32, _: u8) {
        panic!()
    }
    fn fence(&mut self) {}
}
impl FlashIo for Model {
    fn write_half(&mut self, a: u32, v: u16) {
        assert_eq!(a % 2, 0);
        let shift = (a % 4) * 8;
        let word = (self.cell(a & !3) & !(0xffff << shift)) | (u32::from(v) << shift);
        self.cells.insert(a & !3, word);
        self.writes.push((a, u32::from(v)));
    }
    fn read_half(&mut self, a: u32) -> u16 {
        if (BASE..BASE + 2097152).contains(&a) {
            (self.cell(a & !3) >> ((a % 4) * 8)) as u16
        } else {
            self.cell(a) as u16
        }
    }
    fn instruction_barrier(&mut self) {
        self.writes.push((0, 0));
    }
}

fn success<const IP: u8>(plan: &[u32; 7], erase: u32, pg: u32, data: &[u32]) {
    let mut io = Model::new(IP);
    let hw = Region::<IP>::new(plan, 16384).unwrap();
    let mut session = Session::new();
    let address = plan[0];
    session.start(hw, &mut io, USER, address, None).unwrap();
    assert_eq!(io.cell(io.cr), erase);
    if IP == F103 {
        assert_eq!(io.cell(0x40022014), address)
    }
    if matches!(IP, F407 | G474) {
        assert_eq!(io.cell(io.access), 0x105);
    }
    io.status(io.busy);
    session.tick(hw, &mut io);
    assert!(session.pending(USER.0, None));
    assert_eq!(
        session.complete_try(hw, &mut io, OTHER),
        Err(SsResult::Stale)
    );
    assert_eq!(
        session.start(hw, &mut io, USER, address, None),
        Err(SsResult::Busy)
    );
    assert_eq!(session.read(hw, &mut io, address), Err(SsResult::Busy));
    assert_eq!(
        session.complete_try(hw, &mut io, USER),
        Err(SsResult::WouldBlock)
    );
    assert_eq!(io.reads, 0);
    io.status(match IP {
        F103 => 0x20,
        H743 => 0x10000,
        _ => 1,
    });
    session.tick(hw, &mut io);
    assert_eq!(io.cell(io.cr), io.lock);
    assert_eq!(io.cell(io.sr), 0);
    if matches!(IP, F407 | G474) {
        assert_eq!(io.cell(io.access), 0x705);
    }
    for n in 1..=plan[2] / 128 {
        assert_eq!(
            session.complete_try(hw, &mut io, USER),
            if n == plan[2] / 128 {
                Ok(())
            } else {
                Err(SsResult::WouldBlock)
            }
        );
        assert_eq!(io.reads, n as usize * 32);
    }
    assert_eq!(
        session.complete_try(hw, &mut io, USER),
        Err(SsResult::Stale)
    );
    let loc = address + plan[2] - plan[3];
    session.start(hw, &mut io, USER, loc, Some(data)).unwrap();
    assert_eq!(io.cell(io.cr), pg);
    assert_eq!(
        io.writes.last().copied(),
        Some((loc + 4 * (data.len() as u32 - 1), *data.last().unwrap()))
    );
    if IP == G474 {
        assert!(io
            .writes
            .ends_with(&[(loc, data[0]), (0, 0), (loc + 4, data[1])]))
    }
    assert_eq!(session.complete_try(hw, &mut io, USER), Ok(()));
    assert_eq!(io.cell(io.cr), io.lock);
    assert_eq!(
        session.read(hw, &mut io, loc & !3),
        Ok(if IP == F103 {
            0xffff | (data[0] << 16)
        } else {
            data[0]
        })
    );
    assert_eq!(
        session.start(hw, &mut io, USER, loc, Some(data)),
        Err(SsResult::State)
    );
    assert!(!session.pending(USER.0, None));
}

#[test]
fn f103_halfword_and_page() {
    success::<F103>(&F1, 0x42, 1, &[0x1280]);
}
#[test]
fn f407_three_sector_widths() {
    success::<F407>(&F4, 0x1023a, 0x201, &[123]);
    success::<F407>(
        &[0x0800_c000, 16384, 16384, 4, 0, 524288, 3],
        0x1021a,
        0x201,
        &[456],
    );
    success::<F407>(
        &[0x0801_0000, 65536, 65536, 4, 0, 524288, 3],
        0x10222,
        0x201,
        &[78],
    );
}
#[test]
fn g474_two_stores_separated_by_isb() {
    success::<G474>(&G4, 0x40010812, 0x40000001, &[0xfe, 0xfa]);
}
#[test]
fn h743_sector_seven_on_bank_two() {
    success::<H743>(&H7, 0x7a4, 0x22, &[1, 2, 3, 4, 5, 6, 7, 8]);
}

#[test]
fn layout_ranges_and_data_are_verified_before_unlock() {
    for (i, v) in [
        (0, 0x0800_0000),
        (1, 0),
        (2, 512),
        (3, 1),
        (4, 0),
        (5, 262144),
        (6, 0),
    ] {
        let mut bad = G4;
        bad[i] = v;
        assert!(Region::<G474>::new(&bad, 65536).is_err(), "{i}");
    }
    let hw = Region::<G474>::new(&G4, 65536).unwrap();
    let mut m = Model::new(G474);
    let mut s = Session::new();
    for a in [0, BASE, G4[0] - 2048, G4[0] + 1, G4[0] + 2048, u32::MAX - 7] {
        assert!(s.start(hw, &mut m, USER, a, None).is_err());
        assert!(s.start(hw, &mut m, USER, a, Some(&[1, 2])).is_err());
        assert!(s.read(hw, &mut m, a).is_err());
    }
    for data in [&[][..], &[0][..], &[1, 2, 3][..], &[u32::MAX; 2][..]] {
        assert!(s.start(hw, &mut m, USER, G4[0], Some(data)).is_err());
    }
    assert!(m.writes.iter().all(|(a, _)| *a == 0x40021060));
}

#[test]
fn f1_requires_hsi() {
    let mut m = Model::new(F103);
    m.cells.insert(0x40021000, 0);
    let hw = Region::<F103>::new(&F1, 16384).unwrap();
    assert_eq!(
        Session::new().start(hw, &mut m, USER, F1[0], None),
        Err(SsResult::Unsupported)
    );
    assert!(m.writes.is_empty());
}
#[test]
fn mapping_density_cache_and_controller_preconditions() {
    for (reg, value) in [
        (0x1fff75e0, 256),
        (0x40022020, 0),
        (0x40010000, 256),
        (0x40022014, 0),
        (0x40022014, 1 << 31),
        (0x40022010, 1 << 16),
        (0x40022010, 1 << 4),
    ] {
        let mut m = Model::new(G474);
        m.cells.insert(reg, value);
        let hw = Region::<G474>::new(&G4, 65536).unwrap();
        assert!(Session::new().start(hw, &mut m, USER, G4[0], None).is_err());
        assert_eq!(m.cell(0x40021060), 0);
        assert!(m.writes.iter().all(|(a, _)| *a != m.key));
    }
    for (reg, value) in [
        (0x52002018, 1 << 31),
        (0x5200201c, 1 << 31),
        (0xe000ed14, 1 << 16),
        (0x52002110, 2),
        (0x52002110, 8),
    ] {
        let mut m = Model::new(H743);
        m.cells.insert(reg, value);
        let hw = Region::<H743>::new(&H7, 65536).unwrap();
        assert!(Session::new().start(hw, &mut m, USER, H7[0], None).is_err());
        assert!(m.writes.is_empty());
    }
}

#[test]
fn readback_faults_and_w1c_relock_without_retry() {
    for fault in [0, 1 << 17, 1 << 21, 1 << 26] {
        let mut m = Model::new(H743);
        let hw = Region::<H743>::new(&H7, 65536).unwrap();
        let mut s = Session::new();
        s.start(hw, &mut m, USER, H7[0], Some(&[3; 8])).unwrap();
        if fault == 0 {
            m.cells.insert(H7[0] + 28, 0);
        }
        m.status(fault);
        assert_eq!(s.complete_try(hw, &mut m, USER), Err(SsResult::Io));
        assert_eq!(m.cell(m.cr), 1);
        assert_eq!(m.cell(m.sr), 0);
        assert_eq!(
            s.start(hw, &mut m, OTHER, H7[0], None),
            Err(SsResult::Fault)
        );
    }
    let mut m = Model::new(F103);
    let hw = Region::<F103>::new(&F1, 16384).unwrap();
    m.unlocked = false;
    assert_eq!(
        Session::new().start(hw, &mut m, USER, F1[0], None),
        Err(SsResult::Denied)
    );
    assert_eq!(m.cell(m.cr), 128);
}

#[test]
fn erase_readback_checks_last_word() {
    let mut m = Model::new(F103);
    let hw = Region::<F103>::new(&F1, 16384).unwrap();
    m.cells.insert(F1[0] + 1020, 1);
    let mut s = Session::new();
    s.start(hw, &mut m, USER, F1[0], None).unwrap();
    for _ in 0..7 {
        assert_eq!(s.complete_try(hw, &mut m, USER), Err(SsResult::WouldBlock));
    }
    assert_eq!(s.complete_try(hw, &mut m, USER), Err(SsResult::Io));
    assert_eq!(m.reads, 256);
}
#[test]
fn stalled_timeout_and_death_quarantine_across_late_writes() {
    for cancel in [true, false] {
        let mut m = Model::new(G474);
        let hw = Region::<G474>::new(&G4, 65536).unwrap();
        let mut s = Session::new();
        s.start(hw, &mut m, USER, G4[0], None).unwrap();
        m.status(m.busy);
        s.revoke(hw, &mut m, OTHER.0, Some(OTHER.1)).unwrap();
        assert!(s.pending(USER.0, None));
        if cancel {
            assert_eq!(s.revoke(hw, &mut m, USER.0, None), Err(SsResult::Partial));
        } else {
            for _ in 0..3 {
                s.tick(hw, &mut m);
            }
            assert_eq!(s.complete_try(hw, &mut m, USER), Err(SsResult::Timeout));
        }
        assert!(s.in_hardware());
        assert_eq!(s.complete_try(hw, &mut m, USER), Err(SsResult::Stale));
        assert_eq!(s.start(hw, &mut m, USER, G4[0], None), Err(SsResult::Fault));
        m.status(1);
        s.tick(hw, &mut m);
        assert!(!s.in_hardware());
        assert_eq!(m.cell(m.cr), m.lock);
        assert_eq!(m.cell(m.access), 0x705);
        assert_eq!(
            s.start(hw, &mut m, OTHER, G4[0], None),
            Err(SsResult::Fault)
        );
    }
}
