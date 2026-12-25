use super::*;
use crate::model::Model;
const WHO: (u16, u8) = (1, 3);
const T: u32 = 1_704_067_200;

#[test]
fn calendar_staged_write_and_torn_read() {
    for hw in [F407, H743, G474, C031, C071, G071] {
        for hz in [32_000, 32_768] {
            let mut m = Model::default();
            let a = hw.base;
            let mut req = Request::new();
            m.map.insert(a + 4, 0xdeadbeef);
            hw.sync(&mut m).unwrap();
            assert_eq!(m.map[&(a + 4)], 0xdeadbeef);
            assert_eq!(m.map.get(&hw.pwr).copied(), hw.dbp.then_some(0));
            assert_eq!(m.map[&(a + WPR)], 255);
            assert_eq!(req.read_try(hw, &mut m, hz), Err(SsResult::WouldBlock));
            req.start(hw, &mut m, hz, WHO, T).unwrap();
            assert_eq!(req.start(hw, &mut m, hz, WHO, T), Err(SsResult::Busy));
            assert_eq!(req.take((1, 4)), Err(SsResult::State));
            assert_eq!(req.take(WHO), Err(SsResult::WouldBlock));
            req.step(hw, &mut m);
            assert_eq!(m.map[&(a + 4)], 0xdeadbeef);
            m.map.insert(a + ISR, READY | INIT);
            req.step(hw, &mut m);
            assert!(m.trace.windows(2).any(|p| p
                == [
                    (a + PRER, hz / 128 - 1),
                    (a + PRER, (127 << 16) | (hz / 128 - 1))
                ]));
            assert_eq!(m.map[&a], 0);
            assert_eq!(m.map[&(a + 4)], 0x242101);
            assert_eq!(req.revoke(hw, &mut m, 1, None), Err(SsResult::Busy));
            m.map.insert(a + ISR, RSF);
            req.step(hw, &mut m);
            assert_eq!(req.take(WHO), Ok(()));
            assert_eq!(req.take(WHO), Err(SsResult::State));
            assert_eq!(req.read_try(hw, &mut m, hz), Ok(T));
            m.sequence.insert(a, [0, 1].into());
            assert_eq!(req.read_try(hw, &mut m, hz), Err(SsResult::WouldBlock));
            m.map.insert(a + PRER, 0);
            assert_eq!(req.read_try(hw, &mut m, hz), Err(SsResult::State));
            assert_eq!(m.map.get(&hw.pwr).copied(), hw.dbp.then_some(0));
            assert_eq!(m.map[&(a + WPR)], 255);
            assert!(!m
                .trace
                .iter()
                .any(|&(p, _)| p != hw.pwr && !(a..a + 40).contains(&p)));
        }
    }
}
#[test]
fn compact_revocation_obeys_each_power_gate_without_reset() {
    for hw in [C031, C071, G071] {
        let mut m = Model::default();
        let mut req = Request::new();
        m.map.insert(hw.pwr, 0x200);
        m.map.insert(hw.base + 4, 0x242101);
        req.start(hw, &mut m, 32_000, WHO, T).unwrap();
        req.revoke(hw, &mut m, 1, None).unwrap();
        assert_eq!(m.map[&(hw.base + ISR)] & INIT, 0);
        assert_eq!(m.map[&(hw.base + WPR)], 255);
        assert_eq!(m.map[&(hw.base + 4)], 0x242101);
        assert_eq!(m.map[&hw.pwr], 0x200);
        assert_eq!(m.trace.contains(&(hw.pwr, 0x200 | DBP)), hw.dbp);
        assert!(m
            .trace
            .iter()
            .all(|(a, _)| *a == hw.base + ISR || *a == hw.base + WPR || hw.dbp && *a == hw.pwr));
    }
}
#[test]
fn revoked_init_timeout_and_dead_shadow_are_distinct() {
    let hw = G474;
    let mut req = Request::new();
    let mut m = Model::default();
    let a = hw.base;
    m.map.insert(hw.pwr, DBP);
    req.start(hw, &mut m, 32768, WHO, T).unwrap();
    req.revoke(hw, &mut m, 1, Some(4)).unwrap();
    assert!(req.pending(1, None));
    req.revoke(hw, &mut m, 1, Some(3)).unwrap();
    assert!(!req.pending(1, None));
    assert_eq!(m.map[&hw.pwr], DBP);
    assert_eq!(m.map[&(a + ISR)] & INIT, 0);
    req.start(hw, &mut m, 32768, WHO, T).unwrap();
    for _ in 0..8 {
        req.step(hw, &mut m)
    }
    assert_eq!(m.map[&(a + ISR)] & INIT, 0);
    assert_eq!(req.take(WHO), Err(SsResult::Timeout));
    req.start(hw, &mut m, 32768, WHO, T).unwrap();
    m.map.insert(a + ISR, READY | INIT);
    for _ in 0..9 {
        req.step(hw, &mut m)
    }
    assert!(req.pending(1, None));
    assert_eq!(req.revoke(hw, &mut m, 1, None), Err(SsResult::State));
    assert_eq!(req.start(hw, &mut m, 32768, WHO, T), Err(SsResult::State));
}
#[test]
fn conflict_early_refusal_and_dbp_not_granted() {
    let hw = H743;
    let mut req = Request::new();
    let mut m = Model::default();
    let a = hw.base;
    m.map.insert(a + ISR, INIT);
    assert_eq!(hw.sync(&mut m), Err(SsResult::Busy));
    assert_eq!(
        req.start(hw, &mut m, 32768, WHO, T),
        Err(SsResult::WouldBlock)
    );
    m.map.insert(a + ISR, 0);
    m.map.insert(a + hw.control, 1 << 8);
    assert_eq!(
        req.start(hw, &mut m, 32768, WHO, T),
        Err(SsResult::Unsupported)
    );
    m.map.insert(a + hw.control, 0);
    assert_eq!(req.start(hw, &mut m, 32768, WHO, 0), Err(SsResult::Invalid));
    assert_eq!(m.writes, 0);
    m.sequence.insert(hw.pwr, [0; 18].into());
    assert_eq!(req.start(hw, &mut m, 32768, WHO, T), Err(SsResult::State));
    assert_eq!(m.map[&hw.pwr], 0);
    assert!(m.trace.iter().all(|&(p, _)| p == hw.pwr));
}
#[test]
fn counter_never_reads_write_only_reload_and_checks_rollover() {
    let mut m = Model::default();
    let hw = F103;
    let a = hw.base;
    let mut req = Request::new();
    assert_eq!(
        req.start(hw, &mut m, 40000, WHO, T),
        Err(SsResult::WouldBlock)
    );
    m.map.insert(a + CRL, RTOFF | SYNC);
    hw.sync(&mut m).unwrap();
    m.map.insert(a + CRL, RTOFF | SYNC);
    req.start(hw, &mut m, 40000, WHO, T).unwrap();
    assert_eq!(m.map[&(a + 12)], 39999);
    m.read_clear.insert(a + 12, (a + CRL, RTOFF));
    m.read_clear.insert(a + 8, (a + CRL, RTOFF));
    m.map.insert(a + CRL, RTOFF | SYNC);
    req.step(hw, &mut m);
    assert_eq!(req.take(WHO), Ok(()));
    assert_eq!(req.read_try(hw, &mut m, 40000), Ok(T));
    m.sequence.insert(a + 24, [1, 2].into());
    assert_eq!(req.read_try(hw, &mut m, 40000), Err(SsResult::WouldBlock));
    assert_eq!(m.map[&hw.pwr] & DBP, 0);
    req.start(hw, &mut m, 40000, WHO, T).unwrap();
    m.map.insert(a + CRL, RTOFF | SYNC);
    m.map.insert(a + 28, (T + 30) & 0xffff);
    req.step(hw, &mut m);
    assert_eq!(req.take(WHO), Err(SsResult::State));
}
