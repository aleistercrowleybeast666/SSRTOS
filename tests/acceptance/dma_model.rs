//! Public-API differential runner. Compiled only in a temporary host directory.
//! The supervisor glue is explicit. Neither MMIO nor the ARM runtime runs here.
use ss_app::{Action, Hazards, Life, Phase};
use ss_core::{Id, Ss, SsResult, FOREVER};
use ss_driver::{
    dma::{Send, Transmitter},
    Manager, Transaction,
};
use ss_kernel::{
    protection::{Capability, DMA, READ, WRITE},
    CoreState, Notification, State, Wake, NOTIFY_KEY,
};
use std::{cell::Cell, env, fs};

const THREADS: [u8; 3] = [0, 1, 2];
const SCOPES: [(Id, Option<u8>); 5] = [
    (0, None),
    (1, None),
    (0, Some(0)),
    (0, Some(1)),
    (1, Some(2)),
];

fn owner(thread: u8) -> u8 {
    if thread < 2 {
        0
    } else {
        1
    }
}

#[derive(Default)]
struct Calls {
    events: Cell<u32>,
    released: Cell<u32>,
}

impl Calls {
    fn event(&self, digit: u32) {
        self.events.set(10 * self.events.get() + digit);
    }
    fn idle(&self, confirmed: bool) -> bool {
        self.event(1);
        confirmed
    }
    fn stop(&self, flags: u32) -> Ss {
        self.event(3);
        if flags & 1 == 0 {
            Ok(())
        } else {
            Err(SsResult::Timeout)
        }
    }
    fn release(&self, lease: u32) {
        self.event(4);
        assert_ne!(lease, 0);
        assert_eq!(self.released.replace(lease), 0);
    }
}

#[derive(Clone, Copy)]
struct Input {
    op: u32,
    t: Transaction,
    policy: u32,
    arg: u32,
    timeout: u32,
    now: u32,
    flags: u32,
}

impl Input {
    fn read(line: &str) -> Self {
        let v: Vec<u32> = line
            .split_whitespace()
            .map(|s| s.parse().unwrap())
            .collect();
        let [op, caller, thread, device, generation, policy, arg, timeout, now, flags]: [u32; 10] =
            v.try_into().unwrap();
        let t = Transaction {
            owner: caller.try_into().unwrap(),
            thread: thread.try_into().unwrap(),
            device: device.try_into().unwrap(),
            generation,
        };
        Self {
            op,
            t,
            policy,
            arg,
            timeout,
            now,
            flags,
        }
    }
    fn thread(&self) -> Option<u8> {
        (self.t.thread != u8::MAX).then_some(self.t.thread)
    }
    fn grants(&self) -> Vec<Capability> {
        let make = |rights| Capability {
            owner: self.t.owner,
            device: 0,
            rights,
            first: 0,
            last: 0,
            exclusive: false,
        };
        let full = make(WRITE | DMA);
        match self.policy {
            0 => vec![make(0)],
            1 => vec![make(WRITE)],
            2 => vec![make(DMA)],
            3 => vec![full],
            4 => vec![Capability {
                owner: self.t.owner + 1,
                ..full
            }],
            5 => vec![Capability { device: 1, ..full }],
            6 => vec![Capability {
                first: 1,
                last: 1,
                ..full
            }],
            7 => vec![make(WRITE), make(DMA)],
            8 => vec![make(READ | WRITE | DMA)],
            9 => vec![],
            _ => panic!("unknown policy"),
        }
    }
}

struct Bench {
    manager: Manager<1>,
    tx: Transmitter<u32, 3>,
    apps: [Life; 2],
    notes: [Notification; 3],
    core: CoreState<3>,
}

fn code(status: SsResult) -> u32 {
    (status as i32).unsigned_abs()
}

impl Bench {
    fn new() -> Self {
        let mut s = Self {
            manager: Manager::new(),
            tx: Transmitter::new(),
            apps: [Life::running(); 2],
            notes: [Notification::new(); 3],
            core: CoreState::new(0, 1),
        };
        for id in THREADS {
            s.core.start(id, owner(id), 1, 1).unwrap();
        }
        s
    }

    fn submit(&mut self, i: &Input, seq: u32, calls: &Calls) -> Ss {
        let send = Send {
            owner: i.t.owner,
            thread: i.t.thread,
            device: i.t.device,
            bytes: i.arg,
            timeout: i.timeout,
        };
        let mut first = true;
        self.tx.submit(
            &mut self.manager,
            &i.grants(),
            send,
            i.now,
            || {
                let ready = if std::mem::take(&mut first) {
                    i.flags != 1
                } else {
                    matches!(i.flags, 3 | 5)
                };
                calls.idle(ready)
            },
            || {
                calls.event(2);
                match i.flags {
                    0 => Ok(seq),
                    2 => Err(SsResult::Busy),
                    3 | 4 => Err(SsResult::Io),
                    5 | 6 => Err(SsResult::Fault),
                    _ => panic!("stage called without idle confirmation"),
                }
            },
        )
    }

    fn complete(&mut self, i: &Input, calls: &Calls) -> Ss {
        let status = match i.arg {
            0 => SsResult::Ok,
            4 => SsResult::Timeout,
            20 => SsResult::Io,
            _ => panic!("unexpected completion status"),
        };
        self.tx.complete(
            &mut self.manager,
            i.t,
            status,
            || calls.stop(i.flags),
            |l| calls.release(l),
        )?;
        // Mirror finish_dma with notifications allocated for all three threads.
        let thread = i.t.thread;
        let waiting = self.core.thread(thread)?.waiting_for(NOTIFY_KEY);
        calls.event(5);
        self.notes[thread as usize].send(&mut self.core, thread, 1 << 31)?;
        if waiting {
            assert_eq!(self.core.thread(thread)?.wake(), Wake::Signalled);
        }
        Ok(())
    }

    fn cancel(&mut self, app: Id, thread: Option<u8>, flags: u32, calls: &Calls) -> Ss {
        self.tx.cancel(
            &mut self.manager,
            app,
            thread,
            || calls.stop(flags),
            |l| calls.release(l),
        )
    }

    fn hazards(&self, app: Id, flags: u32, calls: &Calls) -> Hazards {
        Hazards {
            dma_active: self
                .tx
                .pending(&self.manager, app, None, || calls.idle(flags & 4 == 0)),
            transaction_open: self.manager.busy(app, None) || flags & 32 != 0,
            shared_commit: flags & 8 != 0,
            foreign_lock: flags & 16 != 0,
        }
    }

    fn remove(&mut self, app: u8) -> Ss {
        for id in THREADS.into_iter().filter(|&id| owner(id) == app) {
            if self.core.thread(id)?.state() != State::Dormant {
                self.core.remove(id)?;
            }
            self.notes[id as usize] = Notification::new();
        }
        Ok(())
    }

    fn control(&mut self, i: &Input, calls: &Calls) -> Ss {
        let action = [
            Action::Start,
            Action::Stop,
            Action::Pause,
            Action::Resume,
            Action::Restart,
        ][i.arg as usize];
        let app = i.t.owner;
        let index = usize::from(app);
        if !self.apps[index].permits(action) {
            return Err(SsResult::State);
        }
        if action == Action::Start {
            let fresh = self.hazards(app, i.flags, calls);
            self.apps[index].begin(action, fresh)?;
        } else {
            self.apps[index].begin_managed(action)?;
        }
        if matches!(action, Action::Stop | Action::Restart) {
            let cancelled = self.cancel(app, None, i.flags, calls);
            let pending = self
                .tx
                .pending(&self.manager, app, None, || calls.idle(i.flags & 2 == 0));
            cancelled?;
            if pending || self.manager.busy(app, None) {
                return Err(SsResult::Busy);
            }
            calls.event(6);
            self.remove(app as u8)?;
            let fresh = self.hazards(app, i.flags, calls);
            self.apps[index].cleaned(action == Action::Restart, fresh)?;
        }
        if self.apps[index].phase() == Phase::Starting {
            calls.event(7);
            for id in THREADS.into_iter().filter(|&id| owner(id) == app as u8) {
                self.core.start(id, owner(id), 1, 1)?;
            }
            self.apps[index].initialized()?;
        }
        Ok(())
    }

    fn step(&mut self, i: &Input, seq: u32, calls: &Calls) -> Ss<u32> {
        let t = i.t;
        match i.op {
            0 => *self = Self::new(),
            1 => self.submit(i, seq, calls)?,
            2 => self.complete(i, calls)?,
            3 => self.cancel(t.owner, i.thread(), i.flags, calls)?,
            4 => {
                return self
                    .tx
                    .take(&i.grants(), t.owner, t.thread, t.device)
                    .map(code)
            }
            5 => return self.manager.expired(t, i.now).map(u32::from),
            6 => {
                return Ok(self.tx.pending(&self.manager, t.owner, i.thread(), || {
                    calls.idle(i.flags & 1 == 0)
                }) as u32)
            }
            7 => self.control(i, calls)?,
            8 => return self.notes[t.thread as usize].take(),
            9 => {
                if !self.notes[t.thread as usize].pending() {
                    self.core.wait(t.thread, NOTIFY_KEY, FOREVER)?;
                }
            }
            10 => {
                let retry = self.apps[usize::from(t.owner)].fault(2) && i.arg != 0;
                self.control(
                    &Input {
                        arg: if retry { 4 } else { 1 },
                        ..*i
                    },
                    calls,
                )?;
            }
            _ => panic!("unknown operation"),
        }
        Ok(0)
    }

    fn snapshot(&self, seq: u32, result: Ss<u32>, calls: &Calls) {
        let (error, value) = match result {
            Ok(v) => (0, v),
            Err(e) => (code(e), 0),
        };
        let ticket = self.tx.active().unwrap_or(Transaction {
            owner: 0,
            thread: 0,
            device: 0,
            generation: 0,
        });
        let mut busy = 0;
        let mut pending = [0; 2];
        for (index, (app, thread)) in SCOPES.into_iter().enumerate() {
            busy |= (self.manager.busy(app, thread) as u32) << index;
            for (mask, idle) in pending.iter_mut().zip([true, false]) {
                *mask |= (self.tx.pending(&self.manager, app, thread, || idle) as u32) << index;
            }
        }
        let (mut note, mut waiting, mut down) = (0, 0, 0);
        for id in THREADS {
            let t = self.core.thread(id).unwrap();
            note |= (self.notes[id as usize].pending() as u32) << id;
            waiting |= (t.waiting_for(NOTIFY_KEY) as u32) << id;
            down |= ((t.state() == State::Dormant) as u32) << id;
        }
        let row = [
            seq,
            error,
            value,
            calls.events.get(),
            calls.released.get(),
            ticket.owner.into(),
            ticket.thread.into(),
            ticket.device.into(),
            ticket.generation,
            busy,
            pending[0],
            pending[1],
            note,
            waiting,
            down,
            self.apps[0].phase() as u32,
            self.apps[0].generation(),
            self.apps[1].phase() as u32,
            self.apps[1].generation(),
            self.apps[0].faults(),
            self.apps[1].faults(),
        ];
        println!("DMA {}", row.map(|v| v.to_string()).join(" "));
    }
}

fn main() {
    let input = fs::read_to_string(env::args_os().nth(1).unwrap()).unwrap();
    let mut bench = Bench::new();
    for (index, line) in input.lines().enumerate() {
        let calls = Calls::default();
        let seq = u32::try_from(index + 1).unwrap();
        let result = bench.step(&Input::read(line), seq, &calls);
        bench.snapshot(seq, result, &calls);
    }
}
