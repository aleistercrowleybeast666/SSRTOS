//! Single pre-authorized internal data partition. No application pointer is
//! retained after entry. Controller polling is independent of client polling.
use super::*;
use ss_stm32::iflash::{self, Region};
#[cfg(ss_f103)]
const IP: u8 = iflash::F103;
#[cfg(ss_f407)]
const IP: u8 = iflash::F407;
#[cfg(ss_g474)]
const IP: u8 = iflash::G474;
#[cfg(ss_h743)]
const IP: u8 = iflash::H743;

fn region() -> Ss<Region<'static, IP>> {
    let d = DEVICES
        .iter()
        .find(|d| d.enabled && d.kind == Kind::Flash)
        .ok_or(SsResult::State)?;
    Region::new(&FLASH_REGION, d.parameter)
}
impl Runtime {
    pub(crate) fn iflash_tick(&mut self) {
        if self.driver.iflash.in_hardware() {
            if let Ok(hw) = region() {
                self.driver.iflash.tick(hw, &mut Io);
            }
        }
    }
    pub(super) fn revoke_iflash(&mut self, app: u16, thread: Option<u8>) -> Ss {
        self.driver.iflash.revoke(region()?, &mut Io, app, thread)
    }
    pub(super) fn iflash_call(&mut self, frame: usize, op: u32, id: u16, arg: u32) -> Ss<u32> {
        let d = DEVICES.get(id as usize).ok_or(SsResult::Invalid)?;
        if d.kind != Kind::Flash || !d.enabled {
            return Err(SsResult::Unsupported);
        }
        let app = u16::from(THREADS[self.actual].app);
        let caller = (app, self.actual as u8);
        let hw = Region::<IP>::new(&FLASH_REGION, d.parameter)?;
        let first = FLASH_REGION[0];
        let last = first + FLASH_REGION[1] - 1;
        if !GRANTS
            .iter()
            .any(|g| g.exclusive && g.check(app, id, 3, first, last).is_ok())
        {
            return Err(SsResult::Denied);
        }
        let buffer = |ptr: usize, length: usize| -> Ss {
            self.output_word(self.actual, frame, ptr)?;
            if !self.saved[self.actual].contains(ptr, length) {
                return Err(SsResult::Denied);
            }
            Ok(())
        };
        match op {
            180 => {
                let ptr = arg as usize;
                buffer(ptr, 20)?;
                for (i, &value) in FLASH_REGION[..5].iter().enumerate() {
                    write(ptr + 4 * i, value)
                }
            }
            181 => {
                let ptr = read(frame + 8) as usize;
                buffer(ptr, 4)?;
                let value = self.driver.iflash.read(hw, &mut Io, arg)?;
                write(ptr, value);
            }
            182 => self.driver.iflash.start(hw, &mut Io, caller, arg, None)?,
            183 => {
                let ptr = read(frame + 8) as usize;
                let count = read(frame + 12) as usize;
                if count != FLASH_REGION[3].div_ceil(4) as usize || count > 8 {
                    return Err(SsResult::Invalid);
                }
                buffer(ptr, count * 4)?;
                let mut data = [0; 8];
                for (i, word) in data[..count].iter_mut().enumerate() {
                    *word = read(ptr + 4 * i)
                }
                self.driver
                    .iflash
                    .start(hw, &mut Io, caller, arg, Some(&data[..count]))?;
            }
            184 => self.driver.iflash.complete_try(hw, &mut Io, caller)?,
            _ => return Err(SsResult::Unsupported),
        }
        Ok(0)
    }
}
