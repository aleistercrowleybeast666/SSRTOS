//! Only simulation builds have a diagnostic UART path.
use super::{fence, load, store};
const UART0: usize = 0x6000_0000;
fn print(bytes: &[u8]) {
    for &byte in bytes {
        for _ in 0..200_000 {
            if ((load(UART0 + 0x1c) >> 16) & 0x3ff) < 126 {
                break;
            }
        }
        store(UART0, byte as u32);
    }
    fence();
}
pub fn terminal(code: u32, label: &[u8]) {
    if code == 0 {
        print(concat!("PASS SSRTOS ", env!("SS_FIXTURE"), " ").as_bytes());
        print(label);
    } else {
        print(b"FAIL SSRTOS ");
        print(label);
        print(b" ");
        for i in (0..8).rev() {
            print(&[b"0123456789abcdef"[((code >> (i * 4)) & 15) as usize]]);
        }
    }
    print(b"\n");
}
