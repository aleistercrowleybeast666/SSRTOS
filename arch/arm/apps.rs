use super::*;
#[cfg(ss_records)]
mod records;
#[cfg(ss_lifecycle)]
use ss_app::{Action, Hazards};
use ss_app::{Life, Phase};

#[cfg(ss_ports)]
const PORT_WAIT_BASE: u16 = 0x400;

#[cfg(ss_lifecycle)]
pub(super) struct Memory {
    pub data: *mut u8,
    pub end: *mut u8,
    pub load: *const u8,
    pub bss: *mut u8,
    pub zero_end: *mut u8,
}
#[cfg(ss_lifecycle)]
impl Memory {
    pub(super) fn restore(&self) {
        // Linker symbols delimit non-overlapping, privileged image regions.
        unsafe {
            core::ptr::copy_nonoverlapping(
                self.load,
                self.data,
                self.end as usize - self.data as usize,
            );
            core::ptr::write_bytes(self.bss, 0, self.zero_end as usize - self.bss as usize);
        }
    }
}
pub(super) struct Applications {
    pub(super) life: [Life; APP_COUNT],
    #[cfg(ss_lifecycle)]
    pub(super) pending: Option<(u8, Action)>,
    #[cfg(ss_ports)]
    pub(super) ports: PortFabric,
    #[cfg(ss_ports)]
    time: u64,
}
impl Applications {
    pub(super) const fn new() -> Self {
        Self {
            life: [Life::running(); APP_COUNT],
            #[cfg(ss_lifecycle)]
            pending: None,
            #[cfg(all(ss_ports, not(ss_records)))]
            ports: PortFabric::new(&ROUTES),
            #[cfg(ss_records)]
            ports: PortFabric::new(&ROUTES, &RECORD_LAYOUT),
            #[cfg(ss_ports)]
            time: 0,
        }
    }
    pub(super) fn eligible(&self) -> u32 {
        let mut mask = 0;
        let mut id = 0;
        while id < THREAD_COUNT {
            if self.life[THREADS[id].app as usize].phase() == Phase::Running {
                mask |= 1 << id;
            }
            id += 1;
        }
        mask
    }
    #[cfg(ss_ports)]
    pub(super) fn advance(&mut self, elapsed: u32) {
        self.time = self.time.saturating_add(u64::from(elapsed));
    }
    #[cfg(ss_ports)]
    fn receivers(&self) -> u32 {
        self.life.iter().enumerate().fold(0, |m, (i, a)| {
            if matches!(a.phase(), Phase::Running | Phase::Paused) {
                m | (1 << i)
            } else {
                m
            }
        })
    }
}

impl Runtime {
    #[cfg(any(ss_lifecycle, ss_time, ss_ports, ss_log, ss_work, ss_shell))]
    pub(super) fn check_words(&self, frame: usize, addr: u32, words: u32) -> Ss {
        self.output_word(self.actual, frame, addr as usize)?;
        self.output_word(
            self.actual,
            frame,
            addr.checked_add(4 * (words - 1)).ok_or(SsResult::Denied)? as usize,
        )
    }
    #[cfg(ss_ports)]
    fn wake_ports(&mut self, mask: u32, why: Wake) -> Ss<bool> {
        if mask == 0 {
            return Ok(false);
        }
        // Each blocked thread has one wait key. A publication can deliver
        // to many routes and several threads can wait on the same route.
        let mut woke = false;
        for id in 0..THREAD_COUNT as u8 {
            let Some(key) = self.core.thread(id)?.waiting_key() else {
                continue;
            };
            let route = usize::from(key.wrapping_sub(PORT_WAIT_BASE));
            if route < ROUTE_COUNT && mask & (1u32 << route) != 0 {
                self.core.wake(id, why)?;
                woke = true;
            }
        }
        Ok(woke)
    }
    #[cfg(ss_ports)]
    pub(super) fn port_call(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let id = self.actual;
        let app = THREADS[id].app;
        let port = u16::try_from(a).map_err(|_| SsResult::Invalid)?;
        let now = self.apps.time;
        match op {
            40 => {
                let ptr = read(frame + 8);
                self.check_words(frame, ptr, 3)?;
                let generation = self.apps.life[app as usize].generation();
                let receivers = self.apps.receivers();
                let result = self
                    .apps
                    .ports
                    .publish(app, port, b, now, generation, receivers);
                write(ptr as usize, result.delivered);
                write(ptr as usize + 4, result.failed);
                write(ptr as usize + 8, result.first_error as u32);
                // Deliveries to polling readers do not change readiness.
                // Even a partial fanout can wake a higher-priority reader.
                if self.wake_ports(result.delivered, Wake::Signalled)? {
                    schedule();
                }
                result.status()?;
            }
            41 | 44 => {
                self.check_words(frame, b, 5)?;
                let msg = if op == 41 {
                    self.apps.ports.take(app, port, now)?
                } else {
                    self.apps.ports.collect(app, port, now)?
                };
                for (i, value) in [
                    msg.value,
                    msg.sequence,
                    msg.timestamp as u32,
                    (msg.timestamp >> 32) as u32,
                    msg.generation,
                ]
                .iter()
                .enumerate()
                {
                    write(b as usize + 4 * i, *value);
                }
            }
            42 => {
                if !self.apps.ports.ready(app, port)? {
                    let key = PORT_WAIT_BASE + self.apps.ports.input(app, port)? as u16;
                    self.core.wait(id as u8, key, b)?;
                    self.saved[id].pending = frame;
                    schedule();
                }
            }
            43 => self.apps.ports.reply(app, port, b, read(frame + 8), now)?,
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }

    #[cfg(ss_lifecycle)]
    pub(super) fn control_call(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let target = a as usize;
        let caller = THREADS[self.actual].app as usize;
        let life = *self.apps.life.get(target).ok_or(SsResult::Invalid)?;
        if CONTROL[caller] & (1 << target) == 0 {
            return Err(SsResult::Denied);
        }
        if op == 53 {
            self.check_words(frame, b, 3)?;
            write(b as usize, life.phase() as u32);
            write(b as usize + 4, life.generation());
            write(b as usize + 8, life.faults());
            return Ok(0);
        }
        #[cfg(ss_shell)]
        if caller == CONSOLE as usize && SHELL_CONTROL & (1 << target) == 0 {
            return Err(SsResult::Denied);
        }
        let action = match op {
            48 => Action::Start,
            49 => Action::Stop,
            50 => Action::Pause,
            51 => Action::Resume,
            52 => Action::Restart,
            _ => return Err(SsResult::Unsupported),
        };
        self.request_control(target as u8, action)?;
        Ok(0)
    }
    #[cfg(ss_lifecycle)]
    pub(super) fn request_control(&mut self, target: u8, action: Action) -> Ss {
        if self.apps.pending.is_some() {
            return Err(SsResult::Busy);
        }
        if !self
            .apps
            .life
            .get(target as usize)
            .ok_or(SsResult::Invalid)?
            .permits(action)
        {
            return Err(SsResult::State);
        }
        self.apps.pending = Some((target, action));
        schedule();
        Ok(())
    }
    /// Runs on the kernel stack with maskable interrupts disabled through
    /// cancellation, the final sample and image restoration. A failed step
    /// propagates to the kernel stop path before this app can be scheduled.
    #[cfg(ss_lifecycle)]
    pub(super) fn finish_control(&mut self) -> Ss {
        let Some((app, action)) = self.apps.pending.take() else {
            return Ok(());
        };
        let index = app as usize;
        if action == Action::Start {
            let hazards = self.recovery_hazards(app);
            self.apps.life[index].begin(action, hazards)?;
        } else {
            self.apps.life[index].begin_managed(action)?;
        }
        if matches!(action, Action::Stop | Action::Restart) {
            self.stop_resources(app)?;
            let hazards = self.recovery_hazards(app);
            self.apps.life[index].cleaned(action == Action::Restart, hazards)?;
        }
        if self.apps.life[index].phase() == Phase::Starting {
            self.initialize_application(app)?;
        }
        Ok(())
    }

    #[cfg(ss_lifecycle)]
    fn recovery_hazards(&self, _app: u8) -> Hazards {
        #[cfg(ss_ports)]
        let ports = self.apps.ports.pending(_app);
        #[cfg(not(ss_ports))]
        let ports = false;
        #[cfg(any(ss_commands, ss_work))]
        let services = self.services.pending(_app);
        #[cfg(not(any(ss_commands, ss_work)))]
        let services = false;
        Hazards {
            #[cfg(ss_dma)]
            dma_active: self.dma_pending(_app, None),
            #[cfg(not(ss_dma))]
            dma_active: false,
            #[cfg(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx, ss_exti, ss_own_can, ss_own_tim, ss_own_dac, ss_line))]
            transaction_open: self.transfers_pending(_app, None),
            #[cfg(not(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx, ss_exti, ss_own_can, ss_own_tim, ss_own_dac, ss_line)))]
            transaction_open: false,
            shared_commit: ports || services,
            #[cfg(ss_mutex)]
            foreign_lock: THREADS
                .iter()
                .enumerate()
                .any(|(i, t)| t.app == _app && self.ipc.held(i as u8)),
            #[cfg(not(ss_mutex))]
            foreign_lock: false,
        }
    }

    #[cfg(ss_lifecycle)]
    fn stop_resources(&mut self, app: u8) -> Ss {
        #[cfg(any(ss_dma, ss_sd_read, ss_media, ss_bus, ss_uart_rx, ss_adc_step, ss_lptim, ss_iflash, ss_usb, ss_rtc, ss_can_tx, ss_exti, ss_own_can, ss_own_tim, ss_own_dac, ss_line))]
        self.cancel_transfers(app, None)?;
        self.remove_threads(app)?;
        #[cfg(ss_ports)]
        {
            let invalid = self.apps.ports.reset_app(app);
            self.wake_ports(invalid, Wake::Cancelled)?;
        }
        #[cfg(ss_ipc)]
        self.ipc.reset(app)?;
        #[cfg(ss_dynamic)]
        self.dynamic.reset(app);
        #[cfg(ss_service)]
        self.services.reset(app);
        Ok(())
    }

    #[cfg(ss_lifecycle)]
    fn remove_threads(&mut self, app: u8) -> Ss {
        for (i, t) in THREADS.iter().enumerate() {
            if t.app != app {
                continue;
            }
            let id = i as u8;
            if self.core.thread(id)?.state() != ss_kernel::State::Dormant {
                #[cfg(ss_mutex)]
                self.ipc.abandon(&mut self.core, id)?;
                #[cfg(ss_time)]
                self.time.schedule.deactivate(i)?;
                self.core.remove(id)?;
            }
            if t.notify != NONE {
                self.notes[t.notify as usize] = Notification::new();
            }
            self.saved[i].pending = 0;
        }
        Ok(())
    }

    #[cfg(ss_lifecycle)]
    fn initialize_application(&mut self, app: u8) -> Ss {
        let index = app as usize;
        // check_layout verified the linker payload and a descending, gap-free
        // suffix of disjoint stacks in immutable THREADS / STACK_BASE. Wipe the
        // entire prefix, including slack and pools. Saved::init below overwrites
        // every byte of each stack (including guard and frame) before dispatch.
        #[cfg(ss_mpu)]
        unsafe {
            fill_private_ram(
                REGIONS[index].data.base as usize,
                self.attrs[index].wipe_bytes() as usize,
                0,
            );
        }
        MEMORY[index].restore();
        for (i, t) in THREADS.iter().enumerate() {
            if t.app != app {
                continue;
            }
            #[cfg(ss_mpu)]
            let base = STACK_BASE[i];
            #[cfg(not(ss_mpu))]
            let base = self.saved[i].low;
            self.saved[i].init(base, t.stack_bytes, t.entry);
            #[cfg(ss_mpu)]
            write(self.saved[i].sp + 14 * 4, REGIONS[index].code.base + APP_EXIT_THUMB);
            #[cfg(ss_dynamic)]
            if i >= STATIC_COUNT {
                continue;
            }
            #[cfg(ss_time)]
            self.time.schedule.activate(i)?;
            self.core.start(i as u8, app, t.priority, t.threshold)?;
        }
        #[cfg(ss_line)]
        super::driver::restore_lines(app)?;
        #[cfg(ss_uart_ring)]
        self.driver.start_ring(Some(app))?;
        #[cfg(ss_rx_irq)]
        self.driver.restore_rx(app)?;
        self.apps.life[index].initialized()?;
        #[cfg(ss_watchdog)]
        self.services.initialized(index);
        Ok(())
    }
}
