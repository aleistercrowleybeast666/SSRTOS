//! Host-only application and driver adapters with a traced register boundary.
//! No SVC frame, memory protection or physical reset is simulated here.
#![allow(dead_code, unexpected_cfgs)]

use ss_app::Phase;
use ss_core::{Ss, SsResult};
use ss_kernel::protection::{Capability, READ, WRITE};
use ss_kernel::{CoreState, Notification, State, NONE};
use ss_stm32::{Device, Kind, Pin, Registers};
use std::cell::{Cell, RefCell};

#[path = "../../../arch/arm/apps.rs"]
mod apps;
#[path = "../../../arch/arm/driver.rs"]
mod driver;

#[cfg(ss_f407)]
const ADDRS: (u32, u32, u32) = (0x4002_0418, 0x4000_0000, 0x4000_6400);
#[cfg(ss_g474)]
const ADDRS: (u32, u32, u32) = (0x4800_0418, 0x4001_2c00, 0x4000_6400);
#[cfg(ss_h743)]
const ADDRS: (u32, u32, u32) = (0x5802_0418, 0x4001_0000, 0x4000_a000);

thread_local! {
    static TRACE: RefCell<Vec<(u32, Option<u32>)>> = const { RefCell::new(Vec::new()) };
    static ARG: Cell<u32> = const { Cell::new(0) };
}
mod io {
    use super::*;
    pub struct Io;
    impl Registers for Io {
        fn read(&mut self, addr: u32) -> u32 {
            TRACE.with_borrow_mut(|t| t.push((addr, None)));
            // Deliberately never acknowledge TIM update or CAN loopback.
            if addr == ADDRS.1 + 0x18 {
                0x68
            } else {
                0
            }
        }
        fn write(&mut self, addr: u32, value: u32) {
            TRACE.with_borrow_mut(|t| t.push((addr, Some(value))));
        }
        fn read_byte(&mut self, _: u32) -> u8 {
            panic!("unexpected byte read")
        }
        fn write_byte(&mut self, _: u32, _: u8) {
            panic!("unexpected byte write")
        }
        fn fence(&mut self) {}
    }
}

const PINS: [Pin; 0] = [];
const APP_COUNT: usize = 3;
const THREAD_COUNT: usize = 4;
const DEVICE_COUNT: usize = 3;
const CONTROL: [u32; APP_COUNT] = [0, 5, 0];
const PORT: Device = Device {
    kind: Kind::Gpio(1),
    enabled: true,
    parameter: 0,
    mask: 9,
    outputs: 8,
    dma: false,
};
const DEVICES: [Device; DEVICE_COUNT] = [
    PORT,
    Device {
        kind: if cfg!(ss_f407) {
            Kind::Tim2
        } else {
            Kind::Tim1
        },
        mask: 1,
        outputs: 0,
        parameter: 60000,
        ..PORT
    },
    Device {
        kind: if cfg!(ss_f407) {
            Kind::Can1
        } else {
            Kind::Fdcan1
        },
        mask: 0,
        outputs: 0,
        ..PORT
    },
];
const GPIO: Capability = Capability {
    owner: 0,
    device: 0,
    rights: WRITE,
    first: 3,
    last: 3,
    exclusive: true,
};
const GRANTS: [Capability; 4] = [
    GPIO,
    Capability {
        first: 0,
        last: 0,
        rights: READ,
        ..GPIO
    },
    Capability {
        owner: 2,
        device: 1,
        first: 0,
        last: 0,
        ..GPIO
    },
    Capability {
        owner: 2,
        device: 2,
        first: 291,
        last: 291,
        ..GPIO
    },
];
struct Thread {
    app: u8,
    notify: u8,
    priority: u8,
    threshold: u8,
    stack_bytes: usize,
    entry: usize,
}
const fn thread(app: u8) -> Thread {
    Thread {
        app,
        notify: NONE,
        priority: 1,
        threshold: 1,
        stack_bytes: 512,
        entry: 1,
    }
}
const THREADS: [Thread; THREAD_COUNT] = [thread(0), thread(1), thread(0), thread(2)];
// The test replaces only memory, scheduling requests and frame I/O at this boundary.
struct Blank;
impl Blank {
    fn restore(&self) {}
}
const MEMORY: [Blank; APP_COUNT] = [Blank, Blank, Blank];
#[derive(Clone, Copy, Default)]
struct Saved {
    pending: u32,
    low: usize,
}
impl Saved {
    fn init(&mut self, _: usize, _: usize, _: usize) {
        self.pending = 0;
    }
}
fn schedule() {}
fn read(addr: usize) -> u32 {
    match addr {
        8 => ARG.get(),
        12 => 0,
        _ => panic!("unexpected frame read"),
    }
}
fn write(_: usize, _: u32) {
    panic!("unexpected frame write")
}
struct Runtime {
    core: CoreState<THREAD_COUNT>,
    apps: apps::Applications,
    notes: [Notification; 1],
    saved: [Saved; THREAD_COUNT],
    actual: usize,
    driver: driver::Devices,
}
impl Runtime {
    fn output_word(&self, _: usize, _: usize, _: usize) -> Ss {
        Err(SsResult::Denied)
    }
    fn set(&mut self, thread: usize, pin: u32, value: u32) -> Ss<u32> {
        assert_ne!(self.apps.eligible() & (1 << thread), 0);
        ARG.set(value);
        self.actual = thread;
        self.driver_call(0, 81, 0, pin)
    }
    fn control(&mut self, op: u32, target: u32) -> Ss {
        self.actual = 1;
        self.control_call(0, op, target, 0)?;
        self.finish_control()
    }
}
fn access() -> Vec<(u32, Option<u32>)> {
    TRACE.with_borrow_mut(std::mem::take)
}

fn main() {
    let mut rt = Runtime {
        core: CoreState::new(0, 1),
        apps: apps::Applications::new(),
        notes: [Notification::new()],
        saved: [Saved::default(); THREAD_COUNT],
        actual: 0,
        driver: driver::Devices::new(),
    };
    for (id, t) in THREADS.iter().enumerate() {
        rt.core
            .start(id as u8, t.app, t.priority, t.threshold)
            .unwrap();
    }
    let (bsrr, tim, can) = ADDRS;
    // Caller comes from the actual thread, not a user-provided owner.
    assert_eq!(rt.set(0, 3, 1), Ok(0));
    assert_eq!(access(), [(bsrr, Some(8))]);
    for pin in [0, 1, 2, 4, 16, u32::MAX] {
        assert_eq!(rt.set(2, pin, 0), Err(SsResult::Denied));
    }
    assert_eq!(rt.set(0, 3, 2), Err(SsResult::Invalid));
    assert_eq!(rt.set(1, 3, 0), Err(SsResult::Denied));
    rt.actual = 0;
    assert_eq!(rt.control_call(0, 49, 0, 0), Err(SsResult::Denied));
    rt.control(50, 0).unwrap();
    assert_eq!(rt.apps.eligible(), 0b1010);
    rt.control(51, 0).unwrap();
    assert_eq!(rt.apps.eligible(), 0b1111);
    assert_eq!(rt.apps.life[0].generation(), 1);
    for fault in [false, true] {
        if fault {
            assert!(!rt.apps.life[0].fault(0));
            assert_eq!(rt.apps.eligible(), 0b1010);
        }
        rt.control(49, 0).unwrap();
        assert_eq!(rt.apps.life[0].phase(), Phase::Stopped);
        assert_eq!(rt.apps.eligible(), 0b1010);
        for i in [0, 2] {
            assert_eq!(rt.core.thread(i).unwrap().state(), State::Dormant);
        }
        assert!(!rt.transfers_pending(0, None));
        assert_eq!(rt.set(1, 3, 0), Err(SsResult::Denied));
        assert_eq!(rt.control(51, 0), Err(SsResult::State));
        rt.control(48, 0).unwrap();
        assert_eq!(rt.apps.eligible(), 0b1111);
    }
    rt.control(52, 0).unwrap();
    assert_eq!(rt.apps.life[0].generation(), 4);
    assert_eq!(rt.apps.life[0].faults(), 1);
    // No implicit reset, delayed store, full-bank write, or cross-device action.
    assert!(access().is_empty());
    assert_eq!(rt.set(2, 3, 0), Ok(0));
    assert_eq!(access(), [(bsrr, Some(8 << 16))]);

    // An independent app owns the timer and CAN. A thread exit or pause must
    // not retire those devices. Whole-app restart must attempt BOTH stops.
    rt.cancel_transfers(2, Some(3)).unwrap();
    rt.control(50, 2).unwrap();
    rt.control(51, 2).unwrap();
    assert!(access().is_empty());
    assert_eq!(rt.control(52, 2), Err(SsResult::Timeout));
    let trace = access();
    assert_eq!(
        trace.iter().filter(|x| **x == (tim + 0x10, None)).count(),
        32
    );
    let (last, earlier) = trace.split_last().unwrap();
    assert_eq!(*last, (can + if cfg!(ss_f407) { 0x1c } else { 0x18 }, None));
    assert!(earlier
        .iter()
        .all(|&(a, _)| (tim..=tim + 0x44).contains(&a)));
    assert_eq!(rt.apps.eligible(), 0b0111);
    assert_eq!(rt.apps.life[2].phase(), Phase::Stopping);
    assert_eq!(rt.apps.life[2].generation(), 1);
    assert_eq!(rt.control(48, 2), Err(SsResult::State));
    println!(
        "PASS GPIO generation 4, no implicit writes, 32 TIM polls, CAN checked, restart blocked"
    );
}
