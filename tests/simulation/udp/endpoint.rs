#![no_std]
use ss_extensions::udp::{Endpoint, MAX_DATAGRAM};
extern "C" {
    fn ss_arch_simulation_end(code: u32) -> !;
}

fn loopback() -> bool {
    let Ok(tx) = Endpoint::new([192, 0, 2, 1], 8080, [192, 0, 2, 2], 8081) else {
        return false;
    };
    let Ok(rx) = Endpoint::new([192, 0, 2, 2], 8081, [192, 0, 2, 1], 8080) else {
        return false;
    };
    let mut packet = [0; MAX_DATAGRAM];
    let Ok(len) = tx.send(b"SSRTOS", &mut packet) else {
        return false;
    };
    if rx.receive(&packet[..len]) != Ok(b"SSRTOS".as_slice()) {
        return false;
    }
    packet[len - 1] ^= 1;
    rx.receive(&packet[..len]).is_err()
}

#[no_mangle]
pub extern "C" fn network_main() -> ! {
    let ok = loopback();
    unsafe { ss_arch_simulation_end(if ok { 0 } else { 1 }) }
}
