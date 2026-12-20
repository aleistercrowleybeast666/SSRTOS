//! Host probe of the same MPU reservation methods linked into Cortex-M firmware.
use ss_arm::regions::Attributes;
use ss_core::Region;

fn main() {
    let mut args = std::env::args().skip(1);
    let file = args.next().expect("trace");
    let m7 = match args.next().as_deref() {
        Some("M4") => false,
        Some("M7") => true,
        _ => panic!("target"),
    };
    let mut data = Region {
        base: if m7 { 0x2400_0000 } else { 0x2000_0000 },
        size: 0,
    };
    let code = Region {
        base: 0x0800_0000,
        size: 4096,
    };
    let mut attrs = Attributes::EMPTY;
    for line in std::fs::read_to_string(file).unwrap().lines() {
        let words: Vec<u32> = line
            .split_whitespace()
            .map(|s| s.parse().unwrap())
            .collect();
        let [size, low, bytes] = words[..] else {
            panic!("bad RAM trace");
        };
        if size != 0 {
            data.size = size;
            attrs = Attributes::prepare(code, data, m7).unwrap();
        }
        let old = attrs.wipe_bytes();
        let base = data.base.checked_add(low).unwrap();
        let ok = u8::from(attrs.reserve_stack(data, base, bytes, m7).is_ok());
        let top = attrs.wipe_bytes();
        println!("RAM {size} {low} {bytes} {old} {ok} {top}");
    }
}
