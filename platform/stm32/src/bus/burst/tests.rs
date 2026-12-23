use super::*;
use crate::{
    model::{Model, D},
    native::IDLE,
    silicon::{f103, f407, g474, h743},
};
const DEV: [Device; 1] = [Device {
    kind: Kind::Route(0),
    dma: true,
    ..D
}];
fn fixture<'a>(map: Map, p: &'a Route, row: &'a Plan) -> Controller<'a, Model> {
    let mut io = Model::default();
    for base in [f103::DMA1, g474::DMA2] {
        io.w1c.insert(base + 4, base);
    }
    if matches!(map, H743 | F407) {
        for base in if map == F407 {
            [f407::DMA1, f407::DMA2]
        } else {
            [h743::DMA1, h743::DMA2]
        } {
            io.w1c.remove(&(base + 4));
            io.w1c.insert(base + 8, base);
            io.w1c.insert(base + 12, base + 4);
        }
    }
    Controller::new(Host::Routed, io, &DEV)
        .with_routes(core::slice::from_ref(p))
        .with_dma(map, core::slice::from_ref(row))
}
fn request(bus: Bus, receive: usize) -> Transfer {
    Transfer {
        bus,
        device: 0,
        owner: 1,
        thread: 3,
        endpoint: if bus == Bus::I2c { 0x52 } else { 0 },
        receive,
        timeout: 10,
    }
}
const TXMEM: u32 = 0x2400_0000;
const RXMEM: u32 = TXMEM + 64;

#[test]
fn fixed_f1_rx_idle_prefix_and_stale_byte_mask() {
    let p = Route {
        hw: f103::USART2,
        words: [8000000, 12, 0, 0, 69, 127 | IDLE],
    };
    let mut c = fixture(F103, &p, &[0, 1, 7, 0, 6, 0, 0, 1]);
    let ch = f103::DMA1 + 8 + 5 * 20;
    c.start(request(Bus::Uart, 12), &[]).unwrap();
    assert_eq!(c.io.read(ch + 8), p.hw.base + 4);
    assert_eq!(c.io.read(ch + 12), RXMEM);
    c.io.write(p.hw.base, 0x10);
    assert_eq!(c.step(), Ok(None));
    c.io.write(ch + 4, 10);
    c.io.write_byte(RXMEM, 0x81);
    c.io.write_byte(RXMEM + 1, 3);
    assert_eq!(c.step(), Ok(Some(&[1, 3][..])));
    assert_eq!(c.io.read(ch) & 1, 0);
    assert_eq!(c.io.read(p.hw.base + 20) & 192, 0);
    assert_eq!(
        c.start(request(Bus::Uart, 1), &[0xff]),
        Err(SsResult::Invalid)
    );
}

#[test]
fn f4_stream_high_flags_and_selector_need_uart_tc() {
    let p = Route {
        hw: f407::USART2,
        words: [16000000, 12, 0, 0, 139, 255],
    };
    let mut c = fixture(F407, &p, &[0, 1, 7, 4, 6, 4, 0, 1]);
    c.start(request(Bus::Uart, 0), &[1, 2]).unwrap();
    let ch = f407::DMA1 + 16 + 24 * 6;
    assert_eq!(c.io.read(ch), 4 << 25 | 1 << 10 | 1 << 6 | 1);
    assert_eq!(c.io.read(ch + 12), TXMEM);
    assert_eq!(c.io.read_byte(TXMEM + 1), 2);
    c.io.write(ch + 4, 0);
    c.io.write(f407::DMA1 + 4, 32 << 16 | 1 << 11);
    assert_eq!(c.step(), Ok(None));
    c.io.write(p.hw.base, 64);
    assert_eq!(c.step(), Ok(Some(&[][..])));
    assert_eq!(c.io.read(f407::DMA1 + 4), 1 << 11);
}

#[test]
fn i2c_mux_repeated_start_and_nack_never_returns_dirty_rx() {
    let p = Route {
        hw: g474::I2C1,
        words: [16000000, 1, 0, 0, 0, 0],
    };
    let mut c = fixture(G474, &p, &[0, 1, 1, 17, 10, 16, 0, 1]);
    let b = p.hw.base;
    c.io.write(b, 1);
    c.io.w1c.insert(b + 28, b + 24);
    c.start(request(Bus::I2c, 2), &[7]).unwrap();
    assert_eq!(c.io.read(g474::DMAMUX1), 17);
    assert_eq!(c.io.read(g474::DMAMUX1 + 36), 16);
    assert_eq!(c.io.read(b + 4) & (1 << 25), 0);
    c.io.write(g474::DMA1, 2);
    c.io.write(g474::DMA1 + 12, 0);
    c.io.write(b + 24, 64);
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.io.read(b + 4), 0x0202_24a4);
    assert_eq!(c.io.read(b), 0x8001);
    c.io.write(g474::DMA2, 32);
    c.io.write(g474::DMA2 + 32, 0);
    c.io.write_byte(RXMEM, 7);
    assert_eq!(c.step(), Ok(None));
    c.io.write(b + 24, 32);
    assert_eq!(c.step(), Ok(Some(&[7, 0][..])));
    assert_eq!(c.io.read(g474::DMAMUX1), 0);
    assert_eq!(c.io.read(g474::DMAMUX1 + 36), 0);
    c.start(request(Bus::I2c, 2), &[7]).unwrap();
    c.io.write(b + 24, 16 | 32);
    assert_eq!(c.step(), Err(SsResult::Io));
    c.abort().unwrap();
    assert!(!c.burst.active());
}

#[test]
fn h7_cache_acquisition_and_release_follow_both_streams_and_spi_guard() {
    let p = Route {
        hw: h743::SPI2,
        words: [32000000, 15, 0, 0, 0, 16 | 9 << 8],
    };
    let mut c = fixture(H743, &p, &[0, 1, 1, 40, 2, 39, 0, 1]);
    let b = p.hw.base;
    c.io.write(0xe000_ed14, 1 << 16);
    c.io.w1c.insert(b + 0x18, b + 0x14);
    c.start(request(Bus::Spi, 4), &[1, 0, 2, 0]).unwrap();
    let tx = h743::DMA1 + 16;
    assert_eq!(c.io.read(tx + 4), 2);
    assert_eq!(c.io.read(tx + 8), b + 32);
    assert_eq!(c.io.read(tx + 24 + 8), b + 48);
    assert_eq!(c.io.read(tx) >> 25, 0);
    assert_eq!(c.io.read(0xe000_ef70), RXMEM + 32);
    assert_eq!(c.io.read(0xe000_ef68), TXMEM + 32);
    c.io.write(b + 0x14, 0x1008);
    assert_eq!(c.step(), Ok(None));
    c.io.write(h743::DMA1, 32 | 32 << 6);
    c.io.write(tx + 4, 0);
    c.io.write(tx + 24 + 4, 0);
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.io.read(0xe000_ef5c), 0);
    c.io.write_byte(RXMEM + 3, 25);
    assert_eq!(c.step(), Ok(Some(&[0, 0, 0, 25][..])));
    assert_eq!(c.io.read(0xe000_ef5c), RXMEM + 32);
    assert_eq!(c.io.read(b + 8) & 0xc000, 0);
    assert_eq!(c.io.read(h743::DMAMUX1 + 4), 0);
}

#[test]
fn wrong_owner_error_or_stuck_stream_never_publishes_a_reply() {
    let p = Route {
        hw: f407::SPI2,
        words: [16000000, 4, 0, 0, 0, 8],
    };
    let mut c = fixture(F407, &p, &[0, 1, 5, 0, 4, 0, 0, 1]);
    c.io.write(p.hw.base, 4);
    let op = request(Bus::Spi, 2);
    assert_eq!(
        c.start(Transfer { owner: 2, ..op }, &[0; 2]),
        Err(SsResult::Denied)
    );
    assert_eq!(c.io.writes, 1);
    c.start(op, &[0; 2]).unwrap();
    c.io.write(f407::DMA1 + 4, 8);
    assert_eq!(c.step(), Err(SsResult::Io));
    let tx = f407::DMA1 + 16 + 24 * 4;
    c.io.sequence.insert(tx, [1; 33].into());
    assert_eq!(c.abort(), Err(SsResult::Timeout));
    assert!(c.burst.active());
    assert_eq!(c.start(op, &[0; 2]), Err(SsResult::Busy));
    c.abort().unwrap();
    assert!(!c.burst.active());
}

#[test]
fn inconsistent_tc_or_invalid_buffer_pair_cannot_release_partial_bytes() {
    let p = Route {
        hw: g474::USART2,
        words: [16000000, 12, 0, 0, 139, 255],
    };
    let mut c = fixture(G474, &p, &[0, 1, 1, 27, 2, 26, 1, 1]);
    assert_eq!(c.start(request(Bus::Uart, 5), &[1]), Err(SsResult::Invalid));
    c.start(request(Bus::Uart, 5), &[]).unwrap();
    c.io.write(g474::DMA1, 32);
    assert_eq!(c.step(), Err(SsResult::Io));
    c.io.write(p.hw.base + 28, 3 << 21);
    c.abort().unwrap();
    assert_eq!(c.io.read(g474::DMA1), 0);
}
