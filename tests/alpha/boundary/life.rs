use super::*;

#[test]
fn alpha_life_last_generation_and_saturated_faults() {
    let mut a = Life::running();
    a.generation = u32::MAX - 1;
    a.faults = u32::MAX - 1;
    assert!(a.fault(2));
    a.begin_managed(Action::Restart).unwrap();
    a.cleaned(true, Hazards::default()).unwrap();
    a.initialized().unwrap();
    assert_eq!(a.generation(), u32::MAX);
    assert!(a.fault(2));
    assert!(!a.fault(2));
    assert_eq!(a.faults(), u32::MAX);
    a.begin_managed(Action::Restart).unwrap();
    a.cleaned(true, Hazards::default()).unwrap();
    for _ in 0..4 {
        assert_eq!(a.initialized(), Err(SsResult::Exhausted));
        assert_eq!(a.phase(), Phase::Starting);
        assert!(!a.permits(Action::Resume));
        assert_eq!(a.generation(), u32::MAX);
    }
}
