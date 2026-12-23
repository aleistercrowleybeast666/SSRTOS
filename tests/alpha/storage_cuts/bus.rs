//! A bounded register fixture. It performs no MMIO, uses no probe and retains no driver state.
use ss_stm32::Registers;
use std::{
    cell::RefCell,
    collections::{BTreeMap, VecDeque},
    rc::Rc,
};

pub const Q: u32 = 0x5200_5000;
const F: u32 = 0x4001_2c00;
const H: u32 = 0x5200_7000;
const FR: u32 = 0x4002_3824;
const HR: u32 = 0x5802_447c;
const OTHER: u32 = 1;
pub const BLOCK: u32 = 128;
pub const OFFSET: u32 = 7 * 4096;
pub const VALUE: u8 = 0x52;

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Controller {
    F407,
    H743,
    Nor,
}

impl Controller {
    pub fn base(self) -> u32 {
        match self {
            Self::F407 => F,
            Self::H743 => H,
            Self::Nor => Q,
        }
    }
    pub fn status(self) -> u32 {
        self.base() + if self == Self::Nor { 8 } else { 0x34 }
    }
    pub fn address(self) -> u32 {
        if self == Self::Nor {
            OFFSET
        } else {
            BLOCK
        }
    }
    pub fn sector(self) -> u32 {
        if self == Self::Nor {
            7
        } else {
            BLOCK
        }
    }
}

#[derive(Default)]
struct Trace {
    regs: BTreeMap<u32, u32>,
    data: VecDeque<u32>,
    writes: Vec<(u32, u32)>,
    count: usize,
    stuck: bool,
    latch: Option<bool>,
}
#[derive(Clone, Default)]
pub struct Bus(Rc<RefCell<Trace>>);
impl Bus {
    pub fn new() -> Self {
        let b = Self::default();
        b.set(Q, (63 << 24) | 1);
        b.set(Q + 4, (22 << 16) | (7 << 8));
        b.set(FR, OTHER);
        b.set(HR, OTHER);
        b
    }
    pub fn count(&self) -> usize {
        self.0.borrow().count
    }
    pub fn begin(&self) {
        let mut t = self.0.borrow_mut();
        assert!(t.data.is_empty(), "unconsumed register input");
        t.writes.clear();
    }
    pub fn expect_quiet(&self) {
        assert!(
            self.0.borrow().writes.is_empty(),
            "unexpected controller write"
        );
    }
    pub fn set(&self, reg: u32, value: u32) {
        self.0.borrow_mut().regs.insert(reg, value);
    }
    pub fn value(&self, reg: u32) -> u32 {
        self.0.borrow().regs[&reg]
    }
    pub fn supply(&self, bytes: impl IntoIterator<Item = u32>) {
        self.0.borrow_mut().data.extend(bytes);
    }
    pub fn written(&self, reg: u32) -> Vec<u32> {
        self.0
            .borrow()
            .writes
            .iter()
            .filter_map(|&(r, v)| (r == reg).then_some(v))
            .collect()
    }
    pub fn reset_latch(&self, hold: bool) {
        self.0.borrow_mut().latch = Some(hold);
    }
    pub fn stuck(&self, enabled: bool) {
        self.0.borrow_mut().stuck = enabled;
    }
    pub fn reset_verified(&self, controller: Controller) {
        let writes = &self.0.borrow().writes;
        if controller == Controller::Nor {
            assert!(writes.iter().all(|&(r, _)| r == Q || r == Q + 12));
            if self.0.borrow().stuck {
                assert_eq!(self.written(Q), [(63 << 24) | 3], "missing ABORT");
                assert!(self.written(Q + 12).is_empty());
            }
            return;
        }
        let (reg, mask) = if controller == Controller::F407 {
            (FR, 1 << 11)
        } else {
            (HR, 1 << 16)
        };
        let base = controller.base();
        assert_eq!(self.written(reg), [OTHER | mask, OTHER]);
        assert!(writes
            .iter()
            .all(|&(r, _)| r == reg || r == base || r == base + 4));
        assert_eq!(self.value(reg), OTHER);
    }
}
impl Registers for Bus {
    fn read(&mut self, a: u32) -> u32 {
        let mut t = self.0.borrow_mut();
        t.count += 1;
        match a {
            _ if a == F + 0x80 || a == H + 0x80 => {
                t.data.pop_front().expect("unexpected FIFO read")
            }
            _ => *t.regs.get(&a).unwrap_or(&0),
        }
    }
    fn write(&mut self, a: u32, v: u32) {
        let mut t = self.0.borrow_mut();
        t.count += 1;
        t.writes.push((a, v));
        if a == Q && v & 2 != 0 && !t.stuck {
            t.regs.insert(Q + 8, 0);
            t.regs.insert(Q, v & !2);
        } else {
            t.regs.insert(a, v);
        }
        if a == FR || a == HR {
            if let Some(hold) = t.latch {
                let mask = if a == FR { 1 << 11 } else { 1 << 16 };
                t.regs.insert(a, if hold { v | mask } else { v & !mask });
            }
            let base = if a == FR { F } else { H };
            let sr = if t.stuck { 1 << 12 } else { 0 };
            t.regs.insert(base + 0x34, sr);
        }
    }
    fn read_byte(&mut self, a: u32) -> u8 {
        assert_eq!(a, Q + 32);
        let mut t = self.0.borrow_mut();
        t.count += 1;
        u8::try_from(t.data.pop_front().expect("short NOR response")).unwrap()
    }
    fn write_byte(&mut self, a: u32, v: u8) {
        assert_eq!(a, Q + 32);
        self.write(a, u32::from(v));
    }
    fn fence(&mut self) {
        self.0.borrow_mut().count += 1;
    }
}
