//! Host-only structural test. Compile the original scheduler in a private
//! fixture. Never dispatch an inconsistent state or expose a production hook.
#![forbid(unsafe_code)]

#[allow(dead_code)]
mod fixture {
    include!("../../kernel/src/scheduler.rs");

    fn linked() -> CoreState<3> {
        let mut state = CoreState::new(0, 1);
        state.start(0, 0, 3, 3).unwrap();
        state.start(1, 0, 3, 3).unwrap();
        assert_eq!(state.select(), Some(0));
        assert!(state.consistent());
        state
    }

    fn rejected(change: impl FnOnce(&mut CoreState<3>)) {
        let mut state = linked();
        change(&mut state);
        assert!(!state.consistent());
    }

    #[test]
    fn checks_identity_backlinks_and_bounds() {
        rejected(|s| s.ready[3].head = 3);
        rejected(|s| s.threads[0].next = 0);
        rejected(|s| s.threads[1].prev = NONE);
        rejected(|s| s.ready[3].tail = 0);
        rejected(|s| s.bitmap = 0);
        rejected(|s| s.bitmap |= 1 << 5);
    }

    #[test]
    fn checks_queue_membership_and_current() {
        rejected(|s| s.threads[0].state = State::Suspended);
        rejected(|s| s.threads[0].priority = 4);
        rejected(|s| s.threads[2].state = State::Ready);
        rejected(|s| s.current = 2);
        rejected(|s| s.current = 32);
        let mut state = linked();
        state.sleep(1).unwrap();
        assert!(state.consistent());
        state.threads[0].state = State::Ready;
        assert!(!state.consistent());
    }

    #[test]
    fn cycle_after_last_allowed_node_never_passes() {
        let mut state = linked();
        state.start(2, 1, 3, 3).unwrap();
        assert!(state.consistent());
        state.threads[2].next = 1;
        assert!(!state.consistent());
    }
}
