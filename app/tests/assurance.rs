//! Public-API witnesses. The optional row stream is compared with Lean by
//! tests/assurance/lifecycle.py, independently of these assertions.
use ss_app::{Action, Hazards, Life, Phase};
use ss_core::SsResult;

#[test]
fn every_retry_limit_stops_even_at_saturation() {
    let emit = std::env::var_os("SS_ASSURANCE_ROWS").is_some();
    if emit {
        println!(); // Keep the libtest status prefix out of the first data row.
    }
    for limit in 0..=u8::MAX {
        let mut life = Life::running();
        for prior in 0..=256u32 {
            let retry = life.fault(limit);
            if emit {
                println!("RETRY {limit} {prior} {}", u8::from(retry));
            }
            assert_eq!(
                retry,
                prior < u32::from(limit),
                "limit {limit} prior {prior}"
            );
            assert_eq!(life.phase(), Phase::Faulted);
            assert_eq!(life.faults(), prior + 1);
        }
        life.acknowledge_health();
        assert_eq!(life.fault(limit), limit > 0);
        assert_eq!(life.faults(), 258);
    }
}

fn reach(phase: Phase) -> Life {
    let mut life = Life::running();
    let clear = Hazards::default();
    match phase {
        Phase::Running => {}
        Phase::Paused => life.begin(Action::Pause, clear).unwrap(),
        Phase::Faulted => assert!(!life.fault(0)),
        Phase::Stopping => life.begin(Action::Stop, clear).unwrap(),
        Phase::Stopped | Phase::Starting => {
            life.begin(Action::Stop, clear).unwrap();
            life.cleaned(false, clear).unwrap();
            if phase == Phase::Starting {
                life.begin(Action::Start, clear).unwrap();
            }
        }
    }
    assert_eq!(life.phase(), phase);
    life
}

#[test]
fn lifecycle_actions_across_all_hazard_masks() {
    let emit = std::env::var_os("SS_ASSURANCE_ROWS").is_some();
    if emit {
        println!(); // Keep the libtest status prefix out of the first data row.
    }
    let phases = [
        Phase::Stopped,
        Phase::Starting,
        Phase::Running,
        Phase::Paused,
        Phase::Stopping,
        Phase::Faulted,
    ];
    let actions = [
        Action::Start,
        Action::Pause,
        Action::Resume,
        Action::Stop,
        Action::Restart,
    ];
    for phase in phases {
        for (index, action) in actions.iter().copied().enumerate() {
            let base = reach(phase);
            for mask in 0..16 {
                let h = Hazards {
                    dma_active: mask & 1 != 0,
                    transaction_open: mask & 2 != 0,
                    shared_commit: mask & 4 != 0,
                    foreign_lock: mask & 8 != 0,
                };
                let mut life = base;
                let outcome = match life.begin(action, h) {
                    Ok(()) => 0,
                    Err(SsResult::State) => 1,
                    Err(SsResult::Busy) => 2,
                    other => panic!("unexpected status {other:?}"),
                };
                if emit {
                    println!(
                        "LIFE {} {index} {mask} {outcome} {}",
                        phase as u8,
                        life.phase() as u8
                    );
                }
                assert_eq!(life.generation(), base.generation());
                if !base.permits(action) {
                    assert_eq!((outcome, life.phase()), (1, phase));
                } else if mask != 0 {
                    assert_eq!((outcome, life.phase()), (2, Phase::Faulted));
                } else {
                    assert_eq!(outcome, 0);
                }
            }
        }
    }
}
