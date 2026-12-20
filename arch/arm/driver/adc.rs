//! A protected or explicitly staged single-shot conversion. Every retry
//! validates the caller and the current output address independently.
use super::*;

fn converter() -> Ss<ss_stm32::adc::Port<Io>> {
    use ss_stm32::adc::{Host, Port};
    #[cfg(ss_f103)]
    let host = Host::F103;
    #[cfg(ss_f407)]
    let host = Host::F407;
    #[cfg(ss_g474)]
    let host = Host::G474;
    #[cfg(ss_h743)]
    let host = Host::H743;
    Port::new(host, DEVICES[ADC_DEVICE as usize], Io)
}

impl Runtime {
    pub(super) fn adc_read(&mut self, frame: usize, channel: u32) -> Ss<u32> {
        let ptr = read(frame + 8) as usize;
        self.output_word(self.actual, frame, ptr)?;
        let request = ss_driver::adc::Sample {
            device: ADC_DEVICE,
            channel,
            owner: THREADS[self.actual].app.into(),
            thread: self.actual as u8,
        };
        let value = self
            .driver
            .adc
            .read(&mut converter()?, &GRANTS, request, self.core.now())?;
        write(ptr, value);
        Ok(0)
    }

    pub(crate) fn adc_tick(&mut self) {
        self.driver.adc.tick(self.core.now());
    }
}
