#![no_std]
include!(env!("SS_APP_CONFIG"));

use ss::Error;

#[no_mangle]
pub extern "C" fn Driver_Run() -> ! {
    if HANDLE_FLASH.flash_read(0x0800_0000) != Ok(0x2002_0000)
        || HANDLE_FLASH.flash_read(0x0800_0004) != Err(Error::DENIED)
    {
        ss::finish_test(1);
    }
    if HANDLE_USART2.sdio_command(8, 0x1aa) != Err(Error::DENIED)
        || HANDLE_USART2.transmit_async(&[], 1) != Err(Error::INVALID)
        || HANDLE_USART2.transmit_async(&[1; 65], 1) != Err(Error::INVALID)
    {
        ss::finish_test(2);
    }
    if HANDLE_USART2.transmit_async(b"S", 4) != Err(Error::DENIED)
        || HANDLE_USART2.transmit_async(&[2; 64], 4) != Err(Error::DENIED)
        || HANDLE_USART2.completion_try() != Err(Error::EMPTY)
    {
        ss::finish_test(3);
    }
    ss::finish_test(0)
}
