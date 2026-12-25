//! Compile-time routes from the frozen board description. Default Cargo
//! users retain all backends. The firmware builder explicitly selects each
//! active family, including legacy scalar interfaces only where requested.
//! These constants do not authorize requests. Capability checks remain live.
const ALL: bool = !cfg!(feature = "fixed-ip");

pub(super) const ADC: bool = ALL || cfg!(feature = "ip-adc");
pub(super) const CAN: bool = ALL || cfg!(feature = "ip-can");
pub(super) const DAC: bool = ALL || cfg!(feature = "ip-dac");
pub(super) const FLASH: bool = ALL || cfg!(feature = "ip-flash");
pub(super) const GPIO: bool = ALL || cfg!(feature = "ip-gpio");
pub(super) const I2C: bool = ALL || cfg!(feature = "ip-i2c");
pub(super) const QSPI_IDENTIFY: bool = ALL || cfg!(feature="ip-qspi-identify");
pub(super) const SD_COMMAND: bool = ALL || cfg!(feature="ip-sd-command");
pub(super) const QSPI: bool = ALL || cfg!(feature = "ip-qspi");
pub(super) const SCALAR_ADC: bool = ALL || cfg!(feature = "ip-scalar-adc");
pub(super) const SCALAR_I2C: bool = ALL || cfg!(feature = "ip-scalar-i2c");
pub(super) const SCALAR_SPI: bool = ALL || cfg!(feature = "ip-scalar-spi");
pub(super) const SD: bool = ALL || cfg!(feature = "ip-sd");
pub(super) const SPI: bool = ALL || cfg!(feature = "ip-spi");
#[cfg(any(test, feature = "stepped-bus"))]
pub(super) const STEP_I2C: bool = ALL || cfg!(feature = "ip-step-i2c");
#[cfg(any(test, feature = "stepped-bus"))]
pub(super) const STEP_SPI: bool = ALL || cfg!(feature = "ip-step-spi");
pub(super) const TIMER: bool = ALL || cfg!(feature = "ip-timer");
pub(super) const UART: bool = ALL || cfg!(feature = "ip-uart");
#[cfg(any(test, feature = "usb-fs"))]
pub(super) const USB: bool = ALL || cfg!(feature = "ip-usb");
