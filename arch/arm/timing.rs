use super::*;
use ss_kernel::time::Schedule;

pub(super) struct Timing {
    pub(super) schedule: Schedule<THREAD_COUNT, APP_COUNT, WINDOW_COUNT>,
    pub(super) exhausted: Option<(usize, bool)>,
}
impl Timing {
    pub(super) const fn new() -> Self {
        Self {
            schedule: Schedule::new(&JOBS, &BUDGETS, &WINDOWS, FRAME),
            exhausted: None,
        }
    }
}
impl Runtime {
    pub(super) fn time_call(&mut self, frame: usize, op: u32, a: u32) -> Ss<u32> {
        let id = self.actual;
        if op == 64 {
            self.time.schedule.complete(id)?;
            schedule();
        } else {
            self.check_words(frame, a, 8)?;
            let job = self.time.schedule.account(id)?;
            let app = self.time.schedule.total(THREADS[id].app as usize)?;
            for (i, v) in [
                job.remaining(),
                app.remaining(),
                job.exhaustions(),
                app.exhaustions(),
                self.time.schedule.missed(id)?,
                self.time.schedule.phase(),
                job.used() as u32,
                app.used() as u32,
            ]
            .into_iter()
            .enumerate()
            {
                write(a as usize + i * 4, v);
            }
        }
        Ok(0)
    }

    /// Tick-sampled accounting, including time spent in the interrupted
    /// thread's system calls. This does not establish a physical stop bound.
    #[cfg(not(ss_cycle_budget))]
    pub(super) fn charge(
        &mut self,
        dt: Tick,
        #[cfg(ss_schedule_trace)] sample: Option<(u32, u32)>,
    ) -> Ss {
        let id = self.actual;
        let (_running, events) = self
            .time
            .schedule
            .advance_sampled((id != IDLE).then_some(id), dt)?;
        #[cfg(ss_job_trace)]
        if events.deadlines != 0 || events.thread_exhausted || events.app_exhausted {
            job_trace::reject();
        }
        #[cfg(ss_schedule_trace)]
        dispatch_trace::charged(
            sample,
            self.core.now().wrapping_add(dt),
            id,
            _running,
            events,
        );
        if events.thread_exhausted || events.app_exhausted {
            self.time.exhausted = Some((id, events.app_exhausted));
        }
        Ok(())
    }

    /// The interrupted context has already been saved by PendSV. Rebuilding
    /// an entry frame is permitted only at a declared restartable job boundary.
    pub(super) fn overrun(&mut self) -> Ss {
        let Some((id, whole)) = self.time.exhausted.take() else {
            return Ok(());
        };
        // A tick can tail-chain after a supervisor SVC and before PendSV.
        // Its accepted operation targets a different app. Complete it before
        // the current app's budget policy uses the same pending slot.
        #[cfg(ss_lifecycle)]
        self.finish_control()?;
        let t = &THREADS[id];
        let app = t.app as usize;
        #[cfg(ss_mpu)]
        {
            let sp = self.saved[id].sp;
            let exc = self.saved[id].exception_return;
            let frame = sp + 36 + if exc & 16 == 0 { 64 } else { 0 };
            let pc = if self.saved[id].contains(frame, 32) {
                read(frame + 24)
            } else {
                0
            };
            self.faults.push(ss_kernel::protection::Fault {
                kind: if whole { 0x81 } else { 0x80 },
                app: app as u32,
                thread: id as u32,
                generation: self.apps.life[app].generation(),
                tick: self.core.now(),
                pc,
                sp: frame as u32,
                status: 0,
                address: 0,
                exception_return: exc,
            });
        }
        #[cfg(not(ss_mpu))]
        let _ = whole;
        match POLICIES[app] {
            Policy::Resume => Ok(()),
            #[cfg(ss_lifecycle)]
            Policy::RestartJob => {
                #[cfg(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]
                if self.driver.manager.active(t.app as u16) {
                    self.apps.life[app].fault(0);
                    self.apps.pending = Some((t.app, ss_app::Action::Stop));
                    return Ok(());
                }
                #[cfg(ss_mutex)]
                if self.ipc.held(id as u8) {
                    self.apps.life[app].fault(0);
                    self.apps.pending = Some((t.app, ss_app::Action::Stop));
                    return Ok(());
                }
                #[cfg(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx))]
                self.cancel_transfers(t.app, Some(id as u8))?;
                #[cfg(ss_pool)]
                self.ipc.revoke_blocks(t.app, id as u8)?;
                if self.core.thread(id as u8)?.state() != ss_kernel::State::Dormant {
                    self.core.remove(id as u8)?;
                }
                let base = self.saved[id].low;
                self.saved[id].init(base, t.stack_bytes, t.entry);
                #[cfg(ss_mpu)]
                write(self.saved[id].sp + 14 * 4, REGIONS[app].code.base + APP_EXIT_THUMB);
                if t.notify != NONE {
                    self.notes[t.notify as usize] = Notification::new();
                }
                self.core.start(id as u8, t.app, t.priority, t.threshold)?;
                self.time.schedule.activate(id)?;
                Ok(())
            }
            #[cfg(ss_lifecycle)]
            action => {
                let restart =
                    self.apps.life[app].fault(RESTART_LIMIT) && action == Policy::RestartApp;
                self.apps.pending = Some((
                    t.app,
                    if restart {
                        ss_app::Action::Restart
                    } else {
                        ss_app::Action::Stop
                    },
                ));
                Ok(())
            }
            #[cfg(not(ss_lifecycle))]
            _ => Err(SsResult::Unsupported),
        }
    }
}
