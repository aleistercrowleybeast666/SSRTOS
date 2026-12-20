//! Trusted service boundary. SVC transports only integers and checked
//! fixed-width stack records. Text, files, handlers and UART run in user mode.
use super::*;

pub(super) struct Services {
    #[cfg(any(ss_shell, ss_commands, ss_work))]
    now: u64,
    #[cfg(ss_shell)]
    switches: [u32; THREAD_COUNT],
    #[cfg(ss_shell)]
    cpu: [u32; THREAD_COUNT],
    #[cfg(ss_shell)]
    idle: u64,
    #[cfg(ss_log)]
    logs: [ss_service::Journal<8>; APP_COUNT],
    #[cfg(ss_trace)]
    trace: ss_service::Journal<32>,
    #[cfg(ss_commands)]
    mailbox: ss_service::Mailbox,
    #[cfg(ss_work)]
    work: [ss_service::WorkQueue<WORK_SLOTS>; APP_COUNT],
    #[cfg(ss_parameters)]
    params: [ss_service::Parameter; PARAM_COUNT],
    #[cfg(ss_watchdog)]
    watchdog: ss_service::Watchdog<APP_COUNT>,
}
impl Services {
    pub(super) const fn new() -> Self {
        Self {
            #[cfg(any(ss_shell, ss_commands, ss_work))]
            now: 0,
            #[cfg(ss_shell)]
            switches: [0; THREAD_COUNT],
            #[cfg(ss_shell)]
            cpu: [0; THREAD_COUNT],
            #[cfg(ss_shell)]
            idle: 0,
            #[cfg(ss_log)]
            logs: [const { ss_service::Journal::new(3) }; APP_COUNT],
            #[cfg(ss_trace)]
            trace: ss_service::Journal::new(0),
            #[cfg(ss_commands)]
            mailbox: ss_service::Mailbox::new(),
            #[cfg(ss_work)]
            work: [ss_service::WorkQueue::new(); APP_COUNT],
            #[cfg(ss_parameters)]
            params: PARAMETERS,
            #[cfg(ss_watchdog)]
            watchdog: ss_service::Watchdog::new(WATCHED, WATCHDOG_TICKS),
        }
    }
    #[cfg(all(ss_lifecycle, any(ss_commands, ss_work)))]
    pub(super) fn pending(&self, app: u8) -> bool {
        #[cfg(ss_commands)]
        if self.mailbox.pending(app, app == CONSOLE) {
            return true;
        }
        #[cfg(ss_work)]
        if self.work[app as usize].pending() {
            return true;
        }
        false
    }
    #[cfg(ss_lifecycle)]
    pub(super) fn reset(&mut self, _app: u8) {
        #[cfg(ss_commands)]
        self.mailbox.reset(_app, _app == CONSOLE);
        #[cfg(ss_work)]
        {
            self.work[_app as usize] = ss_service::WorkQueue::new();
        }
        #[cfg(ss_parameters)]
        for (i, param) in self.params.iter_mut().enumerate() {
            if param.owner == _app {
                *param = PARAMETERS[i];
            }
        }
    }
    #[cfg(all(ss_watchdog, ss_lifecycle))]
    pub(super) fn initialized(&mut self, app: usize) {
        self.watchdog.reset(app);
    }
    #[cfg(ss_shell)]
    pub(super) fn switched(&mut self, old: usize, next: usize, _tick: u32) {
        if old == next {
            return;
        }
        if next < THREAD_COUNT {
            self.switches[next] = self.switches[next].saturating_add(1);
        }
        #[cfg(ss_trace)]
        if self.trace.level > 0 {
            let _ = self.trace.push(ss_service::Event {
                tick: _tick,
                source: old as u32,
                level: 1,
                code: 1,
                value: next as u32,
            });
        }
    }
}

#[cfg(all(ss_shell, any(ss_log, ss_trace)))]
fn journal_view<const N: usize>(journal: &ss_service::Journal<N>) -> [u32; 8] {
    [N as u32, journal.retained() as u32, journal.overwritten, journal.level, 0, 0, 0, 0]
}

impl Runtime {
    pub(super) fn service_tick(&mut self, _dt: u32) {
        #[cfg(any(ss_shell, ss_commands, ss_work))]
        {
            self.services.now = self.services.now.saturating_add(u64::from(_dt));
        }
        #[cfg(ss_shell)]
        if self.actual == IDLE {
            self.services.idle = self.services.idle.saturating_add(u64::from(_dt));
        } else {
            let cpu = &mut self.services.cpu[self.actual];
            *cpu = cpu.saturating_add(_dt);
        }
        #[cfg(ss_watchdog)]
        {
            let mut running = 0u32;
            for (i, life) in self.apps.life.iter().enumerate() {
                if life.phase() == ss_app::Phase::Running {
                    running |= 1 << i;
                }
            }
            let _raised = self.services.watchdog.advance(running, _dt);
            #[cfg(ss_log)]
            if _raised != 0 {
                for (app, log) in self.services.logs.iter_mut().enumerate() {
                    if _raised & (1 << app) != 0 {
                        let _ = log.push(ss_service::Event {
                            tick: self.core.now(),
                            source: app as u32,
                            level: 1,
                            code: 0xffff0001,
                            value: WATCHDOG_TICKS,
                        });
                    }
                }
            }
        }
        #[cfg(ss_commands)]
        self.services.mailbox.expire(self.services.now);
    }
    #[cfg(ss_shell)]
    pub(super) fn snapshot(&self, kind: u32, index: usize) -> Ss<[u32; 8]> {
        let mut words = [0u32; 8];
        match kind {
            0 => {
                let app = self.apps.life.get(index).ok_or(SsResult::Invalid)?;
                words[0] = app.phase() as u32;
                words[1] = app.generation();
                words[2] = app.faults();
                words[3] = (SHELL_CONTROL >> index) & 1;
            }
            1 => {
                let t = THREADS.get(index).ok_or(SsResult::Invalid)?;
                let state = self.core.thread(index as u8)?;
                let context = &self.saved[index];
                words = [
                    t.app as u32,
                    state.state() as u32,
                    state.priority() as u32,
                    t.stack_bytes as u32,
                    context.peak as u32,
                    self.services.switches[index],
                    self.services.cpu[index],
                    u32::from(self.actual == index),
                ];
            }
            2 => {
                let t = THREADS.get(index).ok_or(SsResult::Invalid)?;
                words[0] = t.app as u32;
                words[1] = u32::MAX;
                words[2] = u32::MAX;
                #[cfg(ss_time)]
                {
                    let schedule = &self.time.schedule;
                    let job = schedule.account(index)?;
                    let app = schedule.total(t.app as usize)?;
                    words[1] = job.remaining();
                    words[2] = app.remaining();
                    words[3] = job.exhaustions();
                    words[4] = app.exhaustions();
                    words[5] = schedule.missed(index)?;
                    words[6] = schedule.phase();
                }
            }
            #[cfg(ss_ports)]
            3 => {
                let m = self.apps.ports.metadata(index)?;
                words[0] = m.published;
                words[1] = m.consumed;
                words[2] = m.lost;
                words[3] = m.invalidations;
            }
            4 => {
                words[0] = self.services.now as u32;
                words[1] = (self.services.now >> 32) as u32;
                words[2] = self.services.idle as u32;
                words[3] = (self.services.idle >> 32) as u32;
            }
            #[cfg(ss_work)]
            5 => {
                let queue = self.services.work.get(index).ok_or(SsResult::Invalid)?;
                let view = queue.status(self.services.now);
                words[0] = WORK_SLOTS as u32;
                words[1] = view.used;
                words[2] = view.ready;
                words[3] = view.periodic;
                words[4] = view.triggered;
            }
            #[cfg(ss_log)]
            6 => {
                let log = self.services.logs.get(index).ok_or(SsResult::Invalid)?;
                words = journal_view(log);
            }
            #[cfg(ss_trace)]
            7 => {
                if index != 0 {
                    return Err(SsResult::Invalid);
                }
                words = journal_view(&self.services.trace);
            }
            #[cfg(ss_watchdog)]
            8 => {
                let watchdog = &self.services.watchdog;
                if let Some(remaining) = watchdog.remaining(index)? {
                    words[0] = 1;
                    words[1] = WATCHDOG_TICKS;
                    words[2] = remaining;
                    words[3] = (watchdog.alarm >> index) & 1;
                }
            }
            _ => return Err(SsResult::Unsupported),
        }
        Ok(words)
    }
    #[cfg(any(ss_trace, ss_log))]
    fn record(&self, frame: usize, addr: u32, e: ss_service::Event, loss: u32) -> Ss {
        self.check_words(frame, addr, 6)?;
        for (i, v) in [e.tick, e.source, e.level, e.code, e.value, loss]
            .into_iter()
            .enumerate()
        {
            write(addr as usize + i * 4, v);
        }
        Ok(())
    }
    pub(super) fn service_call(&mut self, frame: usize, op: u32, a: u32, b: u32) -> Ss<u32> {
        let app = THREADS[self.actual].app;
        let _c = read(frame + 8);
        let _d = read(frame + 12);
        let _ = b;
        match op {
            #[cfg(ss_shell)]
            100 if app == CONSOLE => {
                self.check_words(frame, _c, 8)?;
                for (i, v) in self.snapshot(a, b as usize)?.into_iter().enumerate() {
                    write(_c as usize + 4 * i, v);
                }
            }
            #[cfg(all(ss_shell, ss_lifecycle))]
            101 if app == CONSOLE
                && a < APP_COUNT as u32
                && b <= 4
                && SHELL_CONTROL & (1 << a) != 0 =>
            {
                return self.control_call(frame, 48 + b, a, 0);
            }
            #[cfg(ss_log)]
            102 => {
                self.services.logs[app as usize].push(ss_service::Event {
                    tick: self.core.now(),
                    source: app as u32,
                    level: a,
                    code: b,
                    value: _c,
                })?;
            }
            #[cfg(ss_log)]
            103 if app == CONSOLE => {
                if a > 5 {
                    return Err(SsResult::Invalid);
                }
                for log in &mut self.services.logs {
                    log.level = a;
                }
            }
            #[cfg(ss_log)]
            104 if app == CONSOLE || a == app as u32 => {
                let log = self
                    .services
                    .logs
                    .get(a as usize)
                    .ok_or(SsResult::Invalid)?;
                self.record(frame, _c, log.get(b as usize)?, log.overwritten)?;
            }
            #[cfg(ss_trace)]
            105 if app == CONSOLE => {
                if a > 1 {
                    return Err(SsResult::Invalid);
                }
                self.services.trace.level = a;
            }
            #[cfg(ss_trace)]
            106 if app == CONSOLE => {
                let trace = &self.services.trace;
                self.record(frame, b, trace.get(a as usize)?, trace.overwritten)?;
            }
            #[cfg(ss_watchdog)]
            107 => self.services.watchdog.feed(app as usize)?,
            #[cfg(ss_watchdog)]
            108 => {
                self.output_word(self.actual, frame, a as usize)?;
                let mask = if app == CONSOLE { u32::MAX } else { 1 << app };
                write(a as usize, self.services.watchdog.alarm & mask);
            }
            #[cfg(ss_work)]
            110 => self.services.work[app as usize].schedule(self.services.now, a, b, _c, _d)?,
            #[cfg(ss_work)]
            111 => self.services.work[app as usize].signal(a)?,
            #[cfg(ss_work)]
            112 => self.services.work[app as usize].cancel(a)?,
            #[cfg(ss_work)]
            113 => {
                self.check_words(frame, a, 3)?;
                let w = self.services.work[app as usize].take(self.services.now)?;
                write(a as usize, w.key);
                write(a as usize + 4, w.releases);
                write(a as usize + 8, w.events);
            }
            #[cfg(ss_parameters)]
            114 => {
                self.output_word(self.actual, frame, b as usize)?;
                let p = self
                    .services
                    .params
                    .get(a as usize)
                    .ok_or(SsResult::Invalid)?;
                write(b as usize, p.get(app)?);
            }
            #[cfg(ss_parameters)]
            115 => self
                .services
                .params
                .get_mut(a as usize)
                .ok_or(SsResult::Invalid)?
                .set(app, b)?,
            #[cfg(ss_commands)]
            116 if app == CONSOLE => {
                self.output_word(self.actual, frame, _c as usize)?;
                let (owner, arg) = *COMMANDS.get(a as usize).ok_or(SsResult::Invalid)?;
                if !arg && b != 0 {
                    return Err(SsResult::Invalid);
                }
                if self.apps.life[owner as usize].phase() != ss_app::Phase::Running {
                    return Err(SsResult::State);
                }
                let id =
                    self.services
                        .mailbox
                        .submit(owner, a, b, self.services.now, COMMAND_TTL)?;
                write(_c as usize, id);
            }
            #[cfg(ss_commands)]
            117 => {
                self.check_words(frame, a, 3)?;
                let req = self.services.mailbox.take(app)?;
                write(a as usize, req.ticket);
                write(a as usize + 4, req.command);
                write(a as usize + 8, req.argument);
            }
            #[cfg(ss_commands)]
            118 => {
                if !(-20..=0).contains(&(b as i32)) {
                    return Err(SsResult::Invalid);
                }
                self.services.mailbox.reply(
                    app,
                    a,
                    ss_service::Response {
                        status: b as i32,
                        value: _c,
                    },
                )?;
            }
            #[cfg(ss_commands)]
            119 if app == CONSOLE => {
                self.check_words(frame, b, 2)?;
                let r = self.services.mailbox.collect(a)?;
                write(b as usize, r.status as u32);
                write(b as usize + 4, r.value);
            }
            _ => return Err(SsResult::Denied),
        }
        Ok(0)
    }
}
