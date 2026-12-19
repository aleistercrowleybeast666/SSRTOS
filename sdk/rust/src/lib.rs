//! Typed application calls. The assembly veneers provide the actual ABI.
#![no_std]
extern "C" {
    fn ss_kernel_time_now() -> u32;
    fn ss_kernel_time_sleep(ticks: u32) -> i32;
    fn ss_kernel_thread_yield() -> i32;
    fn ss_kernel_thread_id() -> u16;
    fn ss_comm_notify_send(target: u16, bits: u32) -> i32;
    fn ss_comm_notify_wait(timeout: u32) -> i32;
    fn ss_comm_notify_take_try() -> u32;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(transparent)]
pub struct Error(pub i32);
pub type Result<T = ()> = core::result::Result<T, Error>;
fn checked(status: i32) -> Result {
    if status == 0 {
        Ok(())
    } else {
        Err(Error(status))
    }
}
pub fn now() -> u32 {
    unsafe { ss_kernel_time_now() }
}
pub fn sleep(ticks: u32) -> Result {
    checked(unsafe { ss_kernel_time_sleep(ticks) })
}
pub fn yield_now() -> Result {
    checked(unsafe { ss_kernel_thread_yield() })
}
pub fn thread_id() -> u16 {
    unsafe { ss_kernel_thread_id() }
}
pub fn notify(target: u16, bits: u32) -> Result {
    checked(unsafe { ss_comm_notify_send(target, bits) })
}
pub fn wait(timeout: u32) -> Result {
    checked(unsafe { ss_comm_notify_wait(timeout) })
}
pub fn take() -> Option<core::num::NonZeroU32> {
    core::num::NonZeroU32::new(unsafe { ss_comm_notify_take_try() })
}

pub mod comm {
    use super::{checked, Result};
    extern "C" {
        fn ss_comm_semaphore_take(id: u16, timeout: u32) -> i32;
        fn ss_comm_semaphore_give(id: u16) -> i32;
        fn ss_comm_mutex_lock(id: u16, timeout: u32) -> i32;
        fn ss_comm_mutex_unlock(id: u16) -> i32;
        fn ss_comm_mutex_repair(id: u16) -> i32;
        fn ss_comm_queue_send(id: u16, value: u32, timeout: u32) -> i32;
        fn ss_comm_queue_receive(id: u16, value: *mut u32, timeout: u32) -> i32;
        fn ss_comm_event_post(id: u16, bits: u32) -> i32;
        fn ss_comm_event_wait(id: u16, mask: u32, options: u32, timeout: u32) -> i32;
        fn ss_comm_event_clear(id: u16, bits: u32) -> i32;
    }
    pub fn take(id: u16, timeout: u32) -> Result {
        checked(unsafe { ss_comm_semaphore_take(id, timeout) })
    }
    pub fn give(id: u16) -> Result {
        checked(unsafe { ss_comm_semaphore_give(id) })
    }
    pub fn lock(id: u16, timeout: u32) -> Result {
        checked(unsafe { ss_comm_mutex_lock(id, timeout) })
    }
    pub fn unlock(id: u16) -> Result {
        checked(unsafe { ss_comm_mutex_unlock(id) })
    }
    pub fn repair(id: u16) -> Result {
        checked(unsafe { ss_comm_mutex_repair(id) })
    }
    pub fn send(id: u16, value: u32, timeout: u32) -> Result {
        checked(unsafe { ss_comm_queue_send(id, value, timeout) })
    }
    pub fn receive(id: u16, timeout: u32) -> Result<u32> {
        let mut value = 0;
        checked(unsafe { ss_comm_queue_receive(id, &mut value, timeout) })?;
        Ok(value)
    }
    pub fn post(id: u16, bits: u32) -> Result {
        checked(unsafe { ss_comm_event_post(id, bits) })
    }
    pub fn clear(id: u16, bits: u32) -> Result {
        checked(unsafe { ss_comm_event_clear(id, bits) })
    }
    pub fn wait(id: u16, mask: u32, all: bool, consume: bool, timeout: u32) -> Result {
        checked(unsafe {
            ss_comm_event_wait(
                id,
                mask,
                u32::from(all) | (u32::from(consume) << 1),
                timeout,
            )
        })
    }
}

pub mod app {
    use super::{checked, Error, Result};
    #[repr(C)]
    #[derive(Debug, Default, Clone, Copy)]
    pub struct Delivery {
        pub delivered: u32,
        pub failed: u32,
        pub first_error: i32,
    }
    #[repr(C)]
    #[derive(Debug, Default, Clone, Copy)]
    pub struct Sample {
        pub value: u32,
        pub sequence: u32,
        pub tick_low: u32,
        pub tick_high: u32,
        pub generation: u32,
    }
    impl Sample {
        pub fn timestamp(self) -> u64 {
            (u64::from(self.tick_high) << 32) | u64::from(self.tick_low)
        }
    }
    extern "C" {
        fn ss_app_port_write(port: u16, value: u32, result: *mut Delivery) -> i32;
        fn ss_app_port_read_try(port: u16, value: *mut Sample) -> i32;
        fn ss_app_port_wait(port: u16, timeout: u32) -> i32;
        fn ss_app_port_reply(port: u16, sequence: u32, value: u32) -> i32;
        fn ss_app_port_collect_try(port: u16, value: *mut Sample) -> i32;
    }
    pub fn write(port: u16, value: u32) -> core::result::Result<Delivery, (Error, Delivery)> {
        let mut report = Delivery::default();
        match checked(unsafe { ss_app_port_write(port, value, &mut report) }) {
            Ok(()) => Ok(report),
            Err(e) => Err((e, report)),
        }
    }
    pub fn read(port: u16) -> Result<Sample> {
        let mut msg = Sample::default();
        checked(unsafe { ss_app_port_read_try(port, &mut msg) })?;
        Ok(msg)
    }
    pub fn wait(port: u16, timeout: u32) -> Result {
        checked(unsafe { ss_app_port_wait(port, timeout) })
    }
    pub fn reply(port: u16, sequence: u32, value: u32) -> Result {
        checked(unsafe { ss_app_port_reply(port, sequence, value) })
    }
    pub fn collect(port: u16) -> Result<Sample> {
        let mut msg = Sample::default();
        checked(unsafe { ss_app_port_collect_try(port, &mut msg) })?;
        Ok(msg)
    }
}

pub mod driver {
    use super::{checked, Result};
    #[repr(transparent)]
    #[derive(Clone, Copy, Debug)]
    pub struct Device(pub u16);

    extern "C" {
        fn ss_driver_gpio_write(id: u16, pin: u32, high: u32) -> i32;
        fn ss_driver_gpio_read(id: u16, pin: u32, level: *mut u32) -> i32;
        fn ss_driver_uart_send_try(id: u16, byte: u32) -> i32;
        fn ss_driver_uart_receive_try(id: u16, byte: *mut u32) -> i32;
        fn ss_driver_spi_transfer(id: u16, cs: u32, tx: u32, rx: *mut u32) -> i32;
        fn ss_driver_spi_transfer_word(id: u16, cs: u32, tx: u32, rx: *mut u32) -> i32;
        fn ss_driver_i2c_read(id: u16, address: u32, reg: u32, value: *mut u32) -> i32;
        fn ss_driver_i2c_write(id: u16, address: u32, reg: u32, value: u32) -> i32;
        fn ss_driver_can_send(id: u16, frame: u32, data: u32) -> i32;
        fn ss_driver_can_receive_try(id: u16, frame: u32, data: *mut u32) -> i32;
        fn ss_driver_adc_read(id: u16, channel: u32, sample: *mut u32) -> i32;
        fn ss_driver_dac_write(id: u16, channel: u32, value: u32) -> i32;
        fn ss_driver_pwm_write(id: u16, channel: u32, pulse: u32) -> i32;
        fn ss_driver_timer_read(id: u16, ticks: *mut u32) -> i32;
    }
    impl Device {
        pub fn set_pin(self, pin: u8, high: bool) -> Result {
            checked(unsafe { ss_driver_gpio_write(self.0, pin.into(), high.into()) })
        }
        pub fn pin(self, pin: u8) -> Result<bool> {
            let mut v = 0;
            checked(unsafe { ss_driver_gpio_read(self.0, pin.into(), &mut v) })?;
            Ok(v != 0)
        }
        pub fn send_byte(self, v: u8) -> Result {
            checked(unsafe { ss_driver_uart_send_try(self.0, v.into()) })
        }
        pub fn receive_byte(self) -> Result<u8> {
            let mut v = 0;
            checked(unsafe { ss_driver_uart_receive_try(self.0, &mut v) })?;
            Ok(v as u8)
        }
        pub fn spi_byte(self, cs: u8, tx: u8) -> Result<u8> {
            let mut v = 0;
            checked(unsafe { ss_driver_spi_transfer(self.0, cs.into(), tx.into(), &mut v) })?;
            Ok(v as u8)
        }
        pub fn spi_word(self, cs: u8, tx: u16) -> Result<u16> {
            let mut v = 0;
            checked(unsafe { ss_driver_spi_transfer_word(self.0, cs.into(), tx.into(), &mut v) })?;
            Ok(v as u16)
        }
        pub fn read_register(self, address: u8, reg: u8) -> Result<u8> {
            let mut v = 0;
            checked(unsafe { ss_driver_i2c_read(self.0, address.into(), reg.into(), &mut v) })?;
            Ok(v as u8)
        }
        pub fn write_register(self, address: u8, reg: u8, v: u8) -> Result {
            checked(unsafe { ss_driver_i2c_write(self.0, address.into(), reg.into(), v.into()) })
        }
        pub fn can_send(self, id: u16, data: u32) -> Result {
            checked(unsafe { ss_driver_can_send(self.0, id.into(), data) })
        }
        pub fn can_receive(self, id: u16) -> Result<u32> {
            let mut v = 0;
            checked(unsafe { ss_driver_can_receive_try(self.0, id.into(), &mut v) })?;
            Ok(v)
        }
        pub fn adc(self, ch: u8) -> Result<u16> {
            let mut v = 0;
            checked(unsafe { ss_driver_adc_read(self.0, ch.into(), &mut v) })?;
            Ok(v as u16)
        }
        pub fn dac(self, ch: u8, v: u16) -> Result {
            checked(unsafe { ss_driver_dac_write(self.0, ch.into(), v.into()) })
        }
        pub fn pwm(self, ch: u8, pulse_us: u32) -> Result {
            checked(unsafe { ss_driver_pwm_write(self.0, ch.into(), pulse_us) })
        }
        pub fn timer(self) -> Result<u32> {
            let mut v = 0;
            checked(unsafe { ss_driver_timer_read(self.0, &mut v) })?;
            Ok(v)
        }
    }
}
