#![no_std]
include!(env!("SS_APP_CONFIG"));

use ss::{service, Error, Result};

#[cfg(not(ss_simulation))]
fn send(bytes: &[u8]) -> Result {
    for &b in bytes {
        let start = ss::now();
        loop {
            match HANDLE_USART2.send_byte(b) {
                Err(Error::WOULD_BLOCK) if ss::now().wrapping_sub(start) < 50 => continue,
                result => result?,
            }
            break;
        }
    }
    Ok(())
}

#[cfg(not(ss_simulation))]
fn console() -> ! {
    use core::ffi::CStr;

    let mut line = [0u8; 112];
    let mut output = [0u8; 2048];
    let mut len = 0;
    let mut discard = false;
    let _ = send(b"SSRTOS console 0.1\r\nss> ");
    loop {
        match HANDLE_USART2.receive_byte() {
            Ok(b'\r' | b'\n') if len == 0 && !discard => {}
            Ok(b'\r' | b'\n') => {
                let _ = send(b"\r\n");
                line[len] = 0;
                let reply = if discard {
                    Err(Error::OVERFLOW)
                } else {
                    CStr::from_bytes_with_nul(&line[..=len])
                        .map_err(|_| Error::INVALID)
                        .and_then(|command| service::shell_execute(command, &mut output))
                };
                let _ = send(match reply {
                    Ok(text) if text.to_bytes().is_empty() => b"ok\r\n",
                    Ok(text) => text.to_bytes(),
                    Err(Error::DENIED) => b"denied\r\n",
                    Err(Error::STATE) => b"wrong state\r\n",
                    Err(Error::TIMEOUT) => b"timeout\r\n",
                    Err(Error::OVERFLOW) => b"overflow\r\n",
                    Err(Error::UNSUPPORTED) => b"unknown command\r\n",
                    Err(_) => b"command failed\r\n",
                });
                len = 0;
                discard = false;
                let _ = send(b"ss> ");
            }
            Ok(8 | 127) => len = len.saturating_sub(1),
            Ok(b @ 32..=126) if len < line.len() - 1 => {
                line[len] = b;
                len += 1;
            }
            Ok(_) => discard = true,
            Err(error) => {
                // A FIFO gap follows its valid prefix. Discard up to the next delimiter.
                if error != Error::WOULD_BLOCK {
                    len = 0;
                    discard = true;
                }
                let _ = ss::sleep(1);
            }
        }
    }
}

#[cfg(ss_simulation)]
fn command(id: u16, argument: u32) -> Result<service::Response> {
    let ticket = service::command_submit_try(id, argument)?;
    for _ in 0..20 {
        match service::command_collect_try(ticket) {
            Err(Error::WOULD_BLOCK) => ss::sleep(1)?,
            other => return other,
        }
    }
    Err(Error::TIMEOUT)
}

#[cfg(ss_simulation)]
fn exercise() -> Result {
    use ss::app::{self, Phase};
    use ss::driver::rights;
    use ss::service::{Control, Query};

    HANDLE_USART2.check(rights::READ | rights::WRITE, 0, 0)?;
    if HANDLE_USART2.check(rights::RESET, 0, 0) != Err(Error::DENIED)
        || ss::fault(0) != Err(Error::EMPTY)
    {
        ss::finish_test(10);
    }
    let initial = app::status(PEER_SENSOR)?;
    let mut file = [0u8; 6];
    service::fs_read(c"welcome.txt", 0, &mut file)?;
    if initial.phase != Phase::RUNNING
        || &file != b"SSRTOS"
        || service::fs_read(c"welcome.txt", u32::MAX, &mut file) != Err(Error::OVERFLOW)
    {
        ss::finish_test(11);
    }
    service::set_log_level(3)?;
    service::trace_enable(true)?;
    ss::sleep(3)?;
    service::trace_enable(false)?;
    service::trace_read(0)?;
    if service::shell_query(Query::Time, 0)?[0] < 3 {
        ss::finish_test(12);
    }
    let work = service::shell_query(Query::Work, PEER_SENSOR.into())?;
    let log = service::shell_query(Query::Log, PEER_SENSOR.into())?;
    let trace = service::shell_query(Query::Trace, 0)?;
    let watchdog = service::shell_query(Query::Watchdog, PEER_SENSOR.into())?;
    if work[..2] != [4, 2]
        || work[3..5] != [1, 1]
        || log[0] != 8
        || log[3] != 3
        || trace[0] != 32
        || trace[1] == 0
        || trace[3] != 0
        || watchdog[..2] != [1, 500]
        || watchdog[3] != 0
    {
        ss::finish_test(19);
    }
    // The command table is declared in system.toml, status first, scale second.
    let update = command(1, 7)?;
    let query = command(0, 0)?;
    if update.status != 0
        || update.value != 7
        || query != update
        || command(1, 11)?.status != Error::INVALID.0
    {
        ss::finish_test(13);
    }
    let mut reply = [0u8; 256];
    if !service::shell_execute(c"sensor status", &mut reply)?
        .to_bytes()
        .starts_with(b"value=7")
        || service::shell_execute(c"help", &mut []) != Err(Error::INVALID)
    {
        ss::finish_test(14);
    }
    app::pause(PEER_SENSOR)?;
    if app::status(PEER_SENSOR)?.phase != Phase::PAUSED {
        ss::finish_test(15);
    }
    app::resume(PEER_SENSOR)?;
    service::shell_control(PEER_SENSOR, Control::Pause)?;
    service::shell_control(PEER_SENSOR, Control::Resume)?;
    app::restart(PEER_SENSOR)?;
    if app::status(PEER_SENSOR)?.generation != initial.generation + 1 || command(0, 0)?.value != 2 {
        ss::finish_test(16);
    }
    app::stop(PEER_SENSOR)?;
    if app::status(PEER_SENSOR)?.phase != Phase::STOPPED {
        ss::finish_test(17);
    }
    app::start(PEER_SENSOR)?;
    let current = app::status(PEER_SENSOR)?;
    if current.phase != Phase::RUNNING
        || current.generation != initial.generation + 2
        || current.faults != 0
    {
        ss::finish_test(18);
    }
    Ok(())
}

#[no_mangle]
pub extern "C" fn Console_Run() -> ! {
    #[cfg(ss_simulation)]
    ss::finish_test(match exercise() {
        Ok(()) => 0,
        Err(error) => 100 + error.0.unsigned_abs(),
    });
    #[cfg(not(ss_simulation))]
    console()
}
