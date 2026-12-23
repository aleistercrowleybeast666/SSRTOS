//! Controller ownership is fixed by the verified project. No user pointer is
//! held beyond this SVC. Old scalar APIs use detached, finite transactions.
use super::*;
use ss_driver::can::{Frame, Request as Submission, TxPort, FD};
use ss_stm32::can::{Controller, RETRIES, TIMEOUT};
type Port<'a> = Controller<'a, Io, CAN_MODEL>;
pub(super) fn index(device: u16) -> Option<usize> {
    CAN_PLAN.iter().position(|p| p[0] == u32::from(device))
}
pub(super) fn controller<'a>(io: &'a mut Io, plan: &'a ss_stm32::can::Plan) -> Ss<Port<'a>> {
    Controller::bind(io, plan)
}
pub(super) fn owns(owner: u16, device: u16) -> bool {
    ss_driver::exclusive_owner(&GRANTS, owner, device)
}
fn allowed(owner: u16, device: u16, op: Operation, id: u32) -> Ss {
    ss_driver::authorize(
        &GRANTS,
        owner,
        Request {
            device,
            op,
            endpoint: id,
            value: 0,
        },
    )
}
fn store<const N: usize>(ptr: usize, words: [u32; N]) {
    for (i, value) in words.into_iter().enumerate() {
        write(ptr + 4 * i, value);
    }
}
impl Runtime {
    pub(crate) fn can_tick(&mut self) {
        for (engine, plan) in self.driver.can.iter_mut().zip(CAN_PLAN.iter()) {
            if let Ok(mut port) = controller(&mut Io, plan) {
                engine.tick(&mut port, self.core.now());
            }
        }
    }
    fn can_range(&self, frame: usize, addr: u32, size: usize, aligned: bool) -> Ss<usize> {
        let p = addr as usize;
        let context = &self.saved[self.actual];
        if (aligned && p & 3 != 0)
            || p < frame + 32
            || p < context.user_sp
            || !context.contains(p, size)
        {
            return Err(SsResult::Denied);
        }
        Ok(p)
    }
    fn can_frame(&self, stack: usize, op: u32, b: u32, c: u32, d: u32) -> Ss<Frame> {
        let mut f = Frame::EMPTY;
        let src = match op {
            88 if b <= 0x7ff => {
                f.id = b;
                f.length = 4;
                f.data[..4].copy_from_slice(&c.to_le_bytes());
                return Ok(f);
            }
            98 if b <= 0x7ff && d <= 64 && !ss_stm32::can::classic(CAN_MODEL) => {
                f.id = b;
                f.length = d as u8;
                f.flags = FD;
                if d == 0 {
                    return Ok(f);
                }
                self.can_range(stack, c, d as usize, false)?
            }
            156 => {
                let p = self.can_range(stack, b, 72, true)?;
                f.id = read(p);
                let desc = read(p + 4);
                f.length = desc as u8;
                f.flags = (desc >> 8) as u8;
                if desc >> 16 != 0 || f.length > 64 {
                    return Err(SsResult::Invalid);
                }
                p + 8
            }
            _ => return Err(SsResult::Invalid),
        };
        // SAFETY: only the validated byte count is read from the caller's
        // live stack, disjoint from this kernel-local frame.
        unsafe {
            core::ptr::copy_nonoverlapping(
                src as *const u8,
                f.data.as_mut_ptr(),
                f.length as usize,
            );
        }
        Ok(f)
    }
    fn can_read(
        &self,
        stack: usize,
        device: u16,
        op: u32,
        b: u32,
        addr: u32,
        port: &mut Port<'_>,
    ) -> Ss {
        let owner = u16::from(THREADS[self.actual].app);
        let (fifo, bytes) = match op {
            89 if b <= 0x7ff => (0, 4),
            99 if b <= 0x7ff && !ss_stm32::can::classic(CAN_MODEL) => (0, 68),
            159 => (b, 72),
            _ => return Err(SsResult::Invalid),
        };
        let dest = self.can_range(stack, addr, bytes, true)?;
        if !GRANTS.iter().any(|g| {
            g.owner == owner && g.device == device && g.rights & ss_kernel::protection::READ != 0
        }) {
            return Err(SsResult::Denied);
        }
        let data = port.receive(fifo, |f| {
            allowed(owner, device, Operation::CanReceive, f.id)?;
            if op != 159
                && (f.id != b || (f.flags & FD != 0) != (op == 99) || (op == 89 && f.length != 4))
            {
                return Err(SsResult::WouldBlock);
            }
            Ok(())
        })?;
        if op == 89 {
            write(dest, u32::from_le_bytes(data.data[..4].try_into().unwrap()));
        } else {
            let offset = if op == 99 {
                write(dest, u32::from(data.length));
                4
            } else {
                store(
                    dest,
                    [
                        data.id,
                        u32::from(data.length) | (u32::from(data.flags) << 8),
                    ],
                );
                8
            };
            // SAFETY: the caller owns the complete validated output and
            // Frame::EMPTY zero-initialized all bytes beyond the DLC.
            unsafe {
                core::ptr::copy_nonoverlapping(data.data.as_ptr(), (dest + offset) as *mut u8, 64);
            }
        }
        Ok(())
    }
    pub(super) fn can_call(
        &mut self,
        stack: usize,
        op: u32,
        device: u16,
        b: u32,
        c: u32,
        d: u32,
    ) -> Ss<u32> {
        let owner = u16::from(THREADS[self.actual].app);
        let thread = self.actual as u8;
        let idx = index(device).ok_or(SsResult::Denied)?;
        let plan = &CAN_PLAN[idx];
        if !owns(owner, device) {
            return Err(SsResult::Denied);
        }
        let now = self.core.now();
        let mut io = Io;
        let mut port = controller(&mut io, plan)?;
        self.driver.can[idx].tick(&mut port, now);
        match op {
            157 => {
                let out = self.can_range(stack, c, 16, true)?;
                store(out, self.driver.can[idx].status(thread, b)?);
                return Ok(0);
            }
            160 => {
                let out = self.can_range(stack, b, 32, true)?;
                let mut state = port.diagnostics();
                state[0] |= (u32::from(self.driver.can[idx].isolated()) << 5)
                    | (u32::from(self.driver.can[idx].stopped()) << 6);
                store(out, state);
                return Ok(0);
            }
            161 => {
                if !GRANTS.iter().any(|g| {
                    g.check(owner, device, ss_kernel::protection::RESET, 0, 0)
                        .is_ok()
                }) {
                    return Err(SsResult::Denied);
                }
                self.driver.can[idx].revoke(&mut port, None)?;
            }
            _ => {}
        }
        if self.driver.can[idx].isolated() {
            return Err(SsResult::State);
        }
        if self.driver.can[idx].stopped() {
            let started = port.resume();
            if started.is_err() {
                port.isolate();
            }
            self.driver.can[idx].arm(started)?;
        }
        match op {
            88 | 98 | 156 => {
                let f = self.can_frame(stack, op, b, c, d)?;
                allowed(owner, device, Operation::CanSend, f.id)?;
                let detached = op != 156;
                let interval = if detached || c == 0 { plan[TIMEOUT] } else { c };
                if interval > plan[TIMEOUT] {
                    return Err(SsResult::Invalid);
                }
                if !detached {
                    self.output_word(self.actual, stack, d as usize)?;
                }
                let request = Submission {
                    thread,
                    now,
                    interval,
                    retries: plan[RETRIES] as u8,
                    detached,
                };
                let token = self.driver.can[idx].submit_for(
                    &mut port,
                    request,
                    &f,
                    idx as u32,
                    CAN_COUNT as u32,
                )?;
                if !detached {
                    write(d as usize, token);
                }
            }
            89 | 99 | 159 => self.can_read(stack, device, op, b, c, &mut port)?,
            158 => self.driver.can[idx].cancel(&mut port, thread, b, now)?,
            161 => {}
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
}
