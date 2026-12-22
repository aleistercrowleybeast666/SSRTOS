use super::*;

#[test]
fn alpha_last_ticket_stale_completion_and_quarantine() {
    let mut devices = Manager::<2>::new();
    devices.slots[0].generation = u32::MAX - 2;
    let old = devices.reserve(0, 3, 0, u32::MAX - 1, 2).unwrap();
    assert_eq!(devices.expired(old, u32::MAX), Ok(false));
    assert_eq!(devices.expired(old, 0), Ok(true));
    assert_eq!(devices.finish(old, false), Err(SsResult::Busy));
    assert_eq!(devices.reserve(1, 4, 0, 0, 2), Err(SsResult::Busy));
    let other = devices.reserve(1, 4, 1, 0, 2).unwrap();
    devices.finish(old, true).unwrap();
    let last = devices.reserve(1, 4, 0, 1, 2).unwrap();
    assert_eq!(last.generation, u32::MAX);
    assert_eq!(devices.finish(old, true), Err(SsResult::Stale));
    assert!(devices.live(last));
    devices.finish(last, true).unwrap();
    for _ in 0..4 {
        assert_eq!(devices.reserve(1, 4, 0, 2, 2), Err(SsResult::Exhausted));
        assert_eq!(devices.finish(last, true), Err(SsResult::Stale));
    }
    assert!(devices.live(other));
    devices.finish(other, true).unwrap();
    assert!(!devices.active(1));
}
