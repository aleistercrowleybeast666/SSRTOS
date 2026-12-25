//! EP addresses and command IDs are checked before use. USB setup and class
//! policy live in the owner application. Only one packet crosses each SVC.
use super::*;
use ss_core::usb::Command;
use ss_stm32::usb::Session;

#[cfg(any(ss_h743,ss_f407))]
type Engine=ss_stm32::usb::otg::Device<{cfg!(ss_h743)}>;
#[cfg(any(ss_g474,ss_c071))]
type Engine=ss_stm32::usb::Function;
pub(super) type Active=Session<Engine>;
pub(super) const fn session()->Active{Session::from_port(Engine::new())}

impl Runtime {
    pub(super) fn usb_call(&mut self, frame: usize, op: u32, device: u16, arg: u32) -> Ss<u32> {
        let d = DEVICES.get(device as usize).ok_or(SsResult::Invalid)?;
        if !d.enabled || d.kind != Kind::Usb {
            return Err(SsResult::Unsupported);
        }
        let app = u16::from(THREADS[self.actual].app);
        if !GRANTS
            .iter()
            .any(|g| g.exclusive && g.check(app, device, 3, 0, 0).is_ok())
        {
            return Err(SsResult::Denied);
        }
        let caller = (app, self.actual as u8);
        let c = read(frame + 8);
        let ptr = if op == 177 { c } else { read(frame + 12) } as usize;
        self.output_word(self.actual, frame, ptr)?;
        if op == 176 {
            let value = self
                .driver
                .usb
                .control(&mut Io, caller, Command::try_from(arg)?, c)?;
            write(ptr, value);
            return Ok(0);
        }
        let ep = u8::try_from(arg).map_err(|_| SsResult::Invalid)?;
        if !self.saved[self.actual].contains(ptr, 68) {
            return Err(SsResult::Denied);
        }
        let mut data = [0u8; 64];
        let count = if op == 177 { read(ptr) } else { c } as usize;
        if count > data.len() {
            return Err(SsResult::Overflow);
        }
        match op {
            177 => {
                // SAFETY: complete record in current stack above exception frame.
                // Copy only the initialized prefix. No borrowed memory escapes.
                unsafe {
                    core::ptr::copy_nonoverlapping(
                        (ptr + 4) as *const u8,
                        data.as_mut_ptr(),
                        count,
                    );
                }
                self.driver.usb.write(&mut Io, caller, ep, &data[..count])?;
            }
            178 => {
                let n = self
                    .driver
                    .usb
                    .read(&mut Io, caller, ep, &mut data[..count])?;
                // SAFETY: the driver checks n <= count <= 64. Kernel and application
                // stack objects are disjoint. Publish length last, only on success.
                unsafe {
                    core::ptr::copy_nonoverlapping(data.as_ptr(), (ptr + 4) as *mut u8, n);
                }
                write(ptr, n as u32);
            }
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
}
