//! Exercise the public wall counter and the same one-tick update used by
//! physical Protected. The observer does not access private scheduler fields.
use ss_core::SsResult;
use ss_kernel::time::{meter::Meter, wall::Wall, Job, Limit, Schedule, Window};

const fn job(app: u8, period: u32) -> Job {
    Job {
        app,
        limit: Limit::OFF,
        period,
        deadline: period - 1,
    }
}

const JOBS: [Job; 2] = [job(0, 3), job(1, 5)];
const WINDOWS: [Window; 3] = [
    Window {
        app: 0,
        start: 0,
        length: 3,
    },
    Window {
        app: 1,
        start: 4,
        length: 4,
    },
    Window {
        app: 0,
        start: 9,
        length: 2,
    },
];

struct Trial {
    clock: Wall,
    schedule: Schedule<2, 2, 3>,
    meter: Meter<2, 2>,
    ticks: u32,
}

impl Trial {
    fn new(origin: u32) -> Self {
        let mut schedule = Schedule::new(&JOBS, &[Limit::OFF; 2], &WINDOWS, 11);
        schedule.activate(0).unwrap();
        schedule.activate(1).unwrap();
        Self {
            clock: Wall::new(origin),
            schedule,
            meter: Meter::new(1),
            ticks: 0,
        }
    }

    fn sample(&mut self, op: u32, period: u32, now: u32) -> [u32; 16] {
        let mut steps = [0; 4];
        let status = if op == 0 {
            *self = Self::new(now);
            8
        } else {
            assert_eq!(op, 1);
            match self.clock.due(now, period) {
                Ok(count) => {
                    for slot in &mut steps[..count as usize] {
                        let events = self.meter.tick(&mut self.schedule);
                        self.ticks += 1;
                        *slot = self.schedule.phase()
                            + 16 * (events.releases
                                + 4 * events.deadlines
                                + 16 * self.schedule.window_mask());
                    }
                    count
                }
                Err(SsResult::Invalid) => 5,
                Err(SsResult::Overflow) => 6,
                Err(SsResult::State) => 7,
                Err(error) => panic!("unexpected calendar error {error:?}"),
            }
        };
        [
            op,
            period,
            now,
            status,
            self.clock.coalesced,
            self.clock.maximum_delay,
            self.ticks,
            self.schedule.phase(),
            self.schedule.window_mask(),
            self.schedule.eligible(),
            self.schedule.missed(0).unwrap(),
            self.schedule.missed(1).unwrap(),
            steps[0],
            steps[1],
            steps[2],
            steps[3],
        ]
    }
}

#[test]
fn delayed_irq_passes_through_the_idle_gap_and_the_peer_release() {
    let mut t = Trial::new(u32::MAX - 4);
    let row = t.sample(1, 10, 36);
    assert_eq!(row[3..12], [4, 3, 31, 4, 4, 2, 2, 1, 1]);
    assert_eq!(row[14], 3 + 16);
    assert_eq!(t.sample(1, 10, 37)[3], 0);
    let refused = t.sample(1, 10, 38);
    assert_eq!(refused[3], 7);
    assert_eq!(refused[4..12], row[4..12]);
    assert_eq!(t.sample(1, 10, 45)[3], 1);
}

#[test]
fn optional_trace() {
    let Some(path) = std::env::var_os("SS_CALENDAR_INPUT") else {
        return;
    };
    // Separate the first record from libtest's optional test-name prefix.
    println!();
    let mut t = Trial::new(0);
    for line in std::fs::read_to_string(path).unwrap().lines() {
        let input: Vec<u32> = line
            .split_ascii_whitespace()
            .map(|v| v.parse().unwrap())
            .collect();
        assert_eq!(input.len(), 3);
        let row = t.sample(input[0], input[1], input[2]);
        println!("CLOCK {}", row.map(|n| n.to_string()).join(" "));
    }
}
