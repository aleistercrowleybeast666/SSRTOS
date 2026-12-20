//! Application lifecycle and static, mediated port routing.
#![no_std]
#![forbid(unsafe_code)]
mod ports;
pub use ports::*;
use ss_core::{Ss, SsResult};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u8)]
pub enum Phase {
    Stopped,
    Starting,
    Running,
    Paused,
    Stopping,
    Faulted,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Action {
    Start,
    Stop,
    Pause,
    Resume,
    Restart,
}
#[derive(Clone, Copy, Debug, Default)]
pub struct Hazards {
    pub dma_active: bool,
    pub transaction_open: bool,
    pub shared_commit: bool,
    pub foreign_lock: bool,
}
impl Hazards {
    pub fn isolated(self) -> bool {
        !(self.dma_active || self.transaction_open || self.shared_commit || self.foreign_lock)
    }
}
#[derive(Clone, Copy, Debug)]
pub struct Life {
    phase: Phase,
    generation: u32,
    faults: u32,
    consecutive: u8,
}
impl Life {
    pub const fn running() -> Self {
        Self {
            phase: Phase::Running,
            generation: 1,
            faults: 0,
            consecutive: 0,
        }
    }
    pub fn phase(&self) -> Phase {
        self.phase
    }
    pub fn generation(&self) -> u32 {
        self.generation
    }
    pub fn faults(&self) -> u32 {
        self.faults
    }
    pub fn permits(&self, action: Action) -> bool {
        match action {
            Action::Pause => self.phase == Phase::Running,
            Action::Resume => self.phase == Phase::Paused,
            Action::Stop => matches!(self.phase, Phase::Running | Phase::Paused | Phase::Faulted),
            Action::Start => self.phase == Phase::Stopped,
            Action::Restart => {
                matches!(self.phase, Phase::Running | Phase::Paused | Phase::Faulted)
            }
        }
    }
    /// Starting and stopping are not schedulable states. Only the supervisor
    /// completes them, after actually cleaning resources and restoring images.
    pub fn begin(&mut self, action: Action, hazards: Hazards) -> Ss {
        if !self.permits(action) {
            return Err(SsResult::State);
        }
        if !hazards.isolated() {
            self.phase = Phase::Faulted;
            return Err(SsResult::Busy);
        }
        self.phase = match action {
            Action::Start => Phase::Starting,
            Action::Stop | Action::Restart => Phase::Stopping,
            Action::Pause => Phase::Paused,
            Action::Resume => Phase::Running,
        };
        Ok(())
    }
    pub fn cleaned(&mut self, restart: bool) -> Ss {
        if self.phase != Phase::Stopping {
            return Err(SsResult::State);
        }
        self.phase = if restart {
            Phase::Starting
        } else {
            Phase::Stopped
        };
        Ok(())
    }
    pub fn initialized(&mut self) -> Ss {
        if self.phase != Phase::Starting {
            return Err(SsResult::State);
        }
        self.generation = self.generation.checked_add(1).ok_or(SsResult::Exhausted)?;
        self.phase = Phase::Running;
        Ok(())
    }
    pub fn fault(&mut self, limit: u8) -> bool {
        self.phase = Phase::Faulted;
        self.faults = self.faults.saturating_add(1);
        // Check the previous count. Comparing after saturation would allow
        // an unbounded number of retries when the caller sets limit = 255.
        let retry = self.consecutive < limit;
        self.consecutive = self.consecutive.saturating_add(1);
        retry
    }
    pub fn acknowledge_health(&mut self) {
        self.consecutive = 0;
    }
}
