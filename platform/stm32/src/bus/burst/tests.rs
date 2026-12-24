use super::*;
mod target;
use crate::{
    model::{Model, D},
    native::IDLE,
    silicon::{f103, f407, g474, h743},
};
const DEV: [Device; 1] = [Device {
    kind: Kind::Route(0),
    parameter: 0, // generated route without additional SPI targets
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
fn uart_half_duplex_dma_rejects_duplex_and_requires_tc_before_release() {
    let p = Route {
        hw: f103::USART2,
        words: [8000000, 12, 0, 8, 69, 255 | crate::native::LINE],
    };
    let b = p.hw.base;
    let mut c = fixture(F103, &p, &[0, 1, 7, 0, 6, 0, 0, 1]);
    p.init(&mut c.io).unwrap();
    assert_eq!(c.start(request(Bus::Uart, 1), &[7]), Err(SsResult::Invalid));
    assert!(!c.armed());
    c.start(request(Bus::Uart, 0), &[7]).unwrap();
    assert_eq!(c.io.read(b + 12) & 12, 8);
    assert_eq!(c.io.read(b + 20), 136);
    c.io.map.insert(f103::DMA1, 2 << 24);
    c.io.map.insert(f103::DMA1 + 12 + 6 * 20, 0);
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.io.read(b + 12) & 12, 8);
    c.io.map.insert(b, 64);
    assert_eq!(c.step(), Ok(Some(&[][..])));
    assert_eq!(c.io.read(b + 12) & 12, 4);
    assert_eq!(c.io.read(b + 20), 8);
    c.start(request(Bus::Uart, 1), &[]).unwrap();
    assert_eq!(c.io.read(b + 20), 72);
    c.abort().unwrap();
    assert_eq!(c.io.read(b + 12) & 12, 4);
    assert_eq!(c.io.read(b + 20), 8);
}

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
fn g431_dma2_channel_one_follows_six_mux_inputs() {
    let mut io = Model::default();
    io.w1c.insert(g474::DMA2 + 4, g474::DMA2);
    let buffer = G431.memory(9, 0x2000_57c0).unwrap();
    assert!(G431.memory(9, 0x2000_57e0).is_ok());
    assert!(G431.memory(9, 0x2000_7fc0).is_ok());
    assert!(G431.memory(9, 0x2000_7fe0).is_err());
    assert!(G431.memory(9, 0x1000_0000).is_err());
    for hole in [0, 7, 8, 15, 16] {
        assert!(G431.lane(hole, 12).is_err());
    }
    for (slot, mux) in [(9, 6), (14, 11)] {
        let lane = G431.lane(slot, 12).unwrap();
        let ctrl = g474::DMA2 + 8 + 20 * (u32::from(slot) - 9);
        assert_eq!(lane.cr, ctrl);
        let reg = g474::DMAMUX1 + mux * 4;
        io.write(reg + 8, 77);
        lane.arm(&mut io, g474::SPI2.base + 12, buffer, 8, 1, false)
            .unwrap();
        assert_eq!(io.read(reg), 12);
        assert_eq!(io.read(ctrl + 12), buffer);
        assert_eq!(lane.stop(&mut io, false), Ok(8));
        assert_eq!(io.read(reg), 0);
        assert_eq!(io.read(reg + 8), 77);
    }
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

// The full channel and stream register maps are exercised by the one-shot
// fixture above. These tests deliberately race a wrap against the CPU.
#[test]
fn continuous_half_cache_lines_and_gap_before_fresh_data() {
    use crate::native::CIRCULAR;
    let p = Route {
        hw: h743::USART2,
        words: [64000000, 12, 0, 0, 556, 127 | CIRCULAR],
    };
    let row = [0, 1, 0, 0, 1, 43, 255, 1];
    let mut c = fixture(H743, &p, &row);
    let b = ring::Binding::new(&c.io, H743, &p, row).unwrap();
    let mut r = ring::Stream::new();
    let m = &mut c.io;
    let d = h743::DMA1;
    let ndtr = d + 20;
    m.write(0xe000_ed14, 1 << 16);
    r.start(m, &b).unwrap();
    assert_eq!(m.read(d + 16), 0x501);
    assert_eq!(m.read(ndtr), 64);
    assert_eq!(m.read(d + 24), p.hw.base + 36);
    assert_eq!(m.read(p.hw.base + 8) & 192, 64);
    let mut out = [0u8; 64];
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::WouldBlock));
    for n in 0..128u32 {
        let second = n % 2;
        let from = RXMEM + 32 * second;
        for i in 0..32u32 {
            m.write_byte(from + i, (128 + n + i) as u8)
        }
        m.write(d, 16 << second);
        m.write(ndtr, 31 + 32 * second);
        let start = m.trace.len();
        assert_eq!(r.read(m, &b, &mut out[..3]), Ok(3));
        assert_eq!(r.read(m, &b, &mut out[3..]), Ok(29));
        for i in 0..32 {
            assert_eq!(out[i], (n as u8 + i as u8) & 127)
        }
        assert_eq!(m.trace[start], (0xe000_ef5c, from));
        assert_eq!(m.read(d), 0);
    }
    m.write(d, 48);
    let before = out;
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::Overflow));
    assert_eq!(out, before);
    assert!(r.active());
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::WouldBlock));
    m.sequence.insert(d, [16, 48].into());
    m.write(ndtr, 20);
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::Overflow));
    assert_eq!(out, before);
    m.sequence.insert(d, [16, 16, 32].into());
    m.write(ndtr, 11);
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::Overflow));
    assert_eq!(out, before);
    r.stop(m, &b).unwrap();
    assert!(!r.active());
    assert_eq!(m.read(h743::DMAMUX1), 0);
    assert_eq!(m.read(p.hw.base + 8) & 192, 0);
}
#[test]
fn f1_channel_gap_stop_and_no_stale_prefix_after_restart() {
    use crate::native::CIRCULAR;
    let p = Route {
        hw: f103::USART2,
        words: [8000000, 12, 0, 0, 69, 255 | CIRCULAR],
    };
    let row = [0, 1, 7, 0, 6, 0, 0, 1];
    let mut c = fixture(F103, &p, &row);
    let b = ring::Binding::new(&c.io, F103, &p, row).unwrap();
    let mut r = ring::Stream::new();
    let m = &mut c.io;
    let cr = f103::DMA1 + 8 + 5 * 20;
    r.start(m, &b).unwrap();
    assert_eq!(m.read(cr), 0xa1);
    assert_eq!(r.start(m, &b), Err(SsResult::Busy));
    m.write(f103::DMA1, 4 << 20);
    m.write(cr + 4, 32);
    m.write_byte(RXMEM, 55);
    let mut out = [1u8];
    assert_eq!(r.read(m, &b, &mut out), Ok(1));
    assert_eq!(out, [55]);
    r.stop(m, &b).unwrap();
    r.start(m, &b).unwrap();
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::WouldBlock));
    m.write(f103::DMA1, 8 << 20);
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::Io));
    m.sequence.insert(cr, [1; 34].into());
    assert!(r.stop(m, &b).is_err());
    assert!(r.active());
    assert_eq!(r.read(m, &b, &mut out), Err(SsResult::State));
    m.sequence.clear();
    r.stop(m, &b).unwrap();
    assert!(!r.active())
}
#[test]
fn concurrent_tx_and_abort_do_not_reset_stream_or_spoof_dma_rx() {
    use crate::native::CIRCULAR;
    let p = Route {
        hw: f407::USART2,
        words: [16000000, 12, 0, 0, 139, 255 | CIRCULAR],
    };
    let row = [0, 1, 7, 4, 6, 4, 0, 1];
    let mut c = fixture(F407, &p, &row);
    let b = ring::Binding::new(&c.io, F407, &p, row).unwrap();
    let mut r = ring::Stream::new();
    r.start(&mut c.io, &b).unwrap();
    let rx = f407::DMA1 + 16 + 5 * 24;
    let tx = rx + 24;
    let gate = p.hw.base + 20;
    assert_eq!(
        c.start(request(Bus::Uart, 16), &[]),
        Err(SsResult::Unsupported)
    );
    c.abort().unwrap();
    assert_eq!(c.io.read(gate) & 192, 64);
    c.start(request(Bus::Uart, 0), &[123]).unwrap();
    assert_eq!(c.io.read(gate) & 192, 192);
    c.io.write(tx + 4, 0);
    c.io.write(f407::DMA1 + 4, 32 << 16 | 16 << 6);
    c.io.write(rx + 4, 19);
    c.io.write(p.hw.base, 64);
    assert_eq!(c.step(), Ok(Some(&[][..])));
    assert_eq!(c.io.read(gate) & 192, 64);
    assert_eq!(c.io.read(f407::DMA1 + 4), 16 << 6);
    c.start(request(Bus::Uart, 0), &[4]).unwrap();
    c.io.write(p.hw.base, 0);
    assert_eq!(c.abort(), Err(SsResult::Busy));
    assert_eq!(c.io.read(gate) & 192, 64);
    assert_eq!(c.io.read(rx) & 1, 1);
    c.io.write(p.hw.base, 64);
    c.abort().unwrap();
    let mut out = [0u8; 32];
    assert_eq!(r.read(&mut c.io, &b, &mut out), Ok(32));
    r.stop(&mut c.io, &b).unwrap();
    assert_eq!(c.io.read(gate) & 192, 0);
    assert!(!c.io.trace.iter().any(|&(a, _)| a == p.hw.reset));
}

#[test]
fn ten_bit_dma_keeps_full_address_on_both_pulses() {
    let p = Route {
        hw: g474::I2C1,
        words: [16000000, 1, 0, 0, 0, crate::native::I2C_TEN],
    };
    let mut c = fixture(G474, &p, &[0, 1, 1, 17, 10, 16, 0, 1]);
    let b = p.hw.base;
    c.io.write(b, 1);
    c.io.w1c.insert(b + 28, b + 24);
    c.start(
        Transfer {
            endpoint: 0x355,
            ..request(Bus::I2c, 2)
        },
        &[7],
    )
    .unwrap();
    assert_eq!(c.io.read(b + 4), 0x0001_2b55);
    c.io.write(g474::DMA1, 2);
    c.io.write(g474::DMA1 + 12, 0);
    c.io.write(b + 24, 64);
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.io.read(b + 4), 0x0202_3f55);
    c.io.write(b + 24, 16 | 32);
    assert_eq!(c.step(), Err(SsResult::Io));
    c.abort().unwrap();
    assert!(!c.burst.active());
    assert_eq!(c.io.read(g474::DMAMUX1 + 36), 0);
}

#[test]
fn short_idle_prefix_stops_rx_only_and_restarts_from_first_half() {
    use crate::native::CIRCULAR;
    for (map, hw, slot, request) in [
        (F103, f103::USART2, 6, 0),
        (F407, f407::USART2, 6, 4),
        (G474, g474::USART2, 1, 26),
        (H743, h743::USART2, 1, 43),
    ] {
        let legacy = hw.ip == Ip::Uart1;
        let route = Route {
            hw,
            words: [16_000_000, 12, 0, 0, 139, 127 | CIRCULAR | IDLE],
        };
        let row = [0, 1, 0, 0, slot, request, 255, 1];
        let mut c = fixture(map, &route, &row);
        let b = ring::Binding::new(&c.io, map, &route, row).unwrap();
        let mut r = ring::Stream::new();
        let m = &mut c.io;
        let (cr, flags, ht) = if map == F103 {
            (f103::DMA1 + 108, f103::DMA1, 4 << 20)
        } else if map == F407 {
            (f407::DMA1 + 136, f407::DMA1 + 4, 16 << 6)
        } else if map == H743 {
            (h743::DMA1 + 16, h743::DMA1, 16)
        } else {
            (g474::DMA1 + 8, g474::DMA1, 4)
        };
        let gate = hw.base + if legacy { 20 } else { 8 };
        let status = hw.base + if legacy { 0 } else { 28 };
        let data = hw.base + if legacy { 4 } else { 36 };
        if !legacy {
            m.w1c.insert(hw.base + 32, status);
        }
        if map == H743 {
            m.write(0xe000_ed14, 1 << 16);
        }
        r.start(m, &b).unwrap();
        m.write(gate, 192);
        let mut packet = [0u8; 64];
        m.write(status, 16);
        assert_eq!(r.read(m, &b, &mut packet), Err(SsResult::WouldBlock));
        for second in [false, true] {
            for n in 1..32u32 {
                if second {
                    m.write(flags, ht);
                    m.write(cr + 4, 32);
                    assert_eq!(r.read(m, &b, &mut packet), Ok(32));
                }
                let from = RXMEM + u32::from(second) * 32;
                for i in 0..n {
                    m.write_byte(from + i, 128 + n as u8 + i as u8)
                }
                m.write(cr + 4, (if second { 32 } else { 64 }) - n);
                for s in [0, 16 | 32] {
                    m.write(status, s);
                    assert_eq!(r.read(m, &b, &mut packet), Err(SsResult::WouldBlock));
                }
                m.sequence.insert(data, [0x91].into());
                m.write(status, 16);
                let start = m.trace.len();
                assert_eq!(r.read(m, &b, &mut packet[..1]), Ok(1));
                assert_eq!(m.read(cr + 4), 64);
                assert_eq!(m.read(cr) & 1, 1);
                assert_eq!(m.read(gate), 192);
                assert_eq!(m.read(data), 0x91, "a DMA-owned DR was consumed");
                if map == H743 {
                    let stopped = m.trace[start..]
                        .iter()
                        .position(|(a, w)| *a == cr && w & 1 == 0)
                        .unwrap();
                    let invalidated = m.trace[start..]
                        .iter()
                        .position(|&(a, w)| a == 0xe000_ef5c && w == from)
                        .unwrap();
                    let restarted = m.trace[start..]
                        .iter()
                        .position(|(a, w)| *a == cr && w & 1 == 1)
                        .unwrap();
                    assert!(stopped < invalidated && invalidated < restarted);
                }
                if n > 1 {
                    assert_eq!(r.read(m, &b, &mut packet[1..]), Ok(n as usize - 1));
                }
                for i in 0..n {
                    assert_eq!(packet[i as usize], (n + i) as u8)
                }
                assert_eq!(r.read(m, &b, &mut packet), Err(SsResult::WouldBlock));
            }
        }
        r.stop(m, &b).unwrap();
        assert_eq!(m.read(gate), 128);
    }
}

#[test]
fn idle_half_race_is_deferred_or_rejected_before_any_stale_delivery() {
    use crate::native::CIRCULAR;
    let p = Route {
        hw: h743::USART2,
        words: [64_000_000, 12, 0, 0, 556, 255 | CIRCULAR | IDLE],
    };
    let row = [0, 1, 0, 0, 1, 43, 255, 1];
    let mut c = fixture(H743, &p, &row);
    let b = ring::Binding::new(&c.io, H743, &p, row).unwrap();
    let mut r = ring::Stream::new();
    let m = &mut c.io;
    let flags = h743::DMA1;
    let ndtr = flags + 20;
    let status = p.hw.base + 28;
    m.w1c.insert(p.hw.base + 32, status);
    r.start(m, &b).unwrap();
    m.write(status, 16);
    m.write(ndtr, 32);
    m.sequence.insert(flags, [0, 16].into());
    let mut packet = [0x55; 64];
    assert_eq!(r.read(m, &b, &mut packet), Err(SsResult::WouldBlock));
    m.write(flags, 16);
    m.write_byte(RXMEM, 0x33);
    assert_eq!(r.read(m, &b, &mut packet), Ok(32));
    assert_eq!(packet[0], 0x33);
    // DMA raced with the gate and advanced NDTR. Publish nothing.
    let old = packet;
    m.sequence.insert(ndtr, [27, 26].into());
    assert_eq!(r.read(m, &b, &mut packet), Err(SsResult::Overflow));
    assert_eq!(packet, old);
    assert_eq!(m.read(ndtr), 64);
    assert!(r.active());
    m.write(status, 16);
    m.write(ndtr, 63);
    m.write_byte(RXMEM, 0x44);
    assert_eq!(r.read(m, &b, &mut packet), Ok(1));
    assert_eq!(packet[0], 0x44);
    m.write(status, 16 | 8);
    m.write(ndtr, 61);
    assert_eq!(r.read(m, &b, &mut packet), Err(SsResult::Overflow));
    assert_eq!(packet[0], 0x44);
    r.stop(m, &b).unwrap();
}

#[test]
fn split_rx_can_poll_tx_during_a_dma_transfer_without_resetting_tx() {
    use crate::{
        model::req,
        native::{CPU_RX, CPU_TX, LINE},
    };
    use ss_driver::Operation::{UartRx, UartTx};
    let mut p = Route {
        hw: f407::USART2,
        words: [16000000, 12, 0, 0, 139, 255 | LINE | CPU_TX],
    };
    let b = p.hw.base;
    assert!(p.cpu_direction(UartTx));
    assert!(!p.cpu_direction(UartRx));
    let mut c = fixture(F407, &p, &[0, 1, 0, 0, 6, 4, 255, 1]);
    c.start(request(Bus::Uart, 8), &[]).unwrap();
    c.io.write(b, 128);
    p.transfer(&mut c.io, req(UartTx, 0, 0x37)).unwrap();
    assert_eq!(c.io.read(b + 4), 0x37);
    assert_eq!(c.io.read(b + 20) & 192, 64);
    c.abort().unwrap();
    assert_eq!(c.io.read(b + 20) & 192, 0);
    assert!(!c.io.trace.iter().any(|&(a, _)| a == p.hw.reset));
    assert_eq!(c.start(request(Bus::Uart, 0), &[1]), Err(SsResult::Denied));
    p.words[5] |= CPU_RX;
    assert!(!p.cpu_direction(UartTx));
    assert!(!p.cpu_direction(UartRx));
}
#[test]
fn split_tx_preserves_rx_interrupt_and_waits_for_tc_on_abort() {
    use crate::{
        model::req,
        native::{CPU_RX, LINE},
    };
    use ss_driver::Operation::{UartRx, UartTx};
    let p = Route {
        hw: g474::USART2,
        words: [16000000, 12, 0, 0, 139, 255 | LINE | CPU_RX],
    };
    let b = p.hw.base;
    assert!(p.cpu_direction(UartRx));
    assert!(!p.cpu_direction(UartTx));
    let mut c = fixture(G474, &p, &[0, 1, 1, 27, 0, 0, 0, 255]);
    c.io.write(b, 0x3d);
    c.start(request(Bus::Uart, 0), &[2]).unwrap();
    c.io.write(b + 28, 32);
    c.io.write(b + 36, 0x31);
    assert_eq!(p.transfer(&mut c.io, req(UartRx, 0, 0)), Ok(0x31));
    assert_eq!(c.abort(), Err(SsResult::Busy));
    c.io.write(b + 28, 64);
    c.abort().unwrap();
    assert_eq!(c.io.read(b), 0x3d);
    assert!(!c
        .io
        .trace
        .iter()
        .any(|&(a, _)| a == p.hw.reset || a == b + 32));
}

#[test]
fn compact_dma_limits_mux_and_abort_do_not_touch_sibling_channels() {
    use crate::silicon::{c031, c071, g071};
    for (map, hw, max) in [
        (C031, c031::I2C1, 3u8),
        (C071, c071::I2C1, 5),
        (G071, g071::I2C1, 7),
    ] {
        assert!(map.lane(max + 1, 10).is_err() && map.lane(1, 64).is_err());
        let p = Route {
            hw,
            words: [16_000_000, 1, 0, 0, 0, crate::native::I2C_COMPACT],
        };
        let row = [0, 1, 1, 11, max, 10, 0, 1];
        let mut c = fixture(map, &p, &row);
        let b = p.hw.base;
        let mux = c031::DMAMUX1;
        let dma = c031::DMA1;
        let id = u32::from(max - 1);
        let other = dma + 8 + 20;
        c.io.write(other, 1);
        c.io.write(mux + 4, 53);
        c.io.write(b, 1);
        c.io.w1c.insert(b + 28, b + 24);
        c.start(request(Bus::I2c, 2), &[7]).unwrap();
        assert_eq!(c.io.read(c031::RCC + 0x38) & 1, 1);
        assert_eq!(c.io.read(mux), 11);
        assert_eq!(c.io.read(mux + 4 * id), 10);
        c.io.write(dma, 2);
        c.io.write(dma + 12, 0);
        c.io.write(b + 24, 64);
        assert_eq!(c.step(), Ok(None));
        assert_eq!(c.io.read(b + 4), 0x0202_24a4);
        // TX and RX completion flags share one ISR on these controllers.
        c.io.write(dma, 2 | (2 << (id * 4)));
        c.io.write(dma + 12 + 20 * id, 0);
        c.io.write_byte(RXMEM, 9);
        assert_eq!(c.step(), Ok(None));
        c.io.write(b + 24, 32);
        assert_eq!(c.step(), Ok(Some(&[9, 0][..])));
        c.start(request(Bus::I2c, 2), &[7]).unwrap();
        c.io.write(b + 24, 16 | 32);
        assert_eq!(c.step(), Err(SsResult::Io));
        c.abort().unwrap();
        assert_eq!((c.io.read(mux), c.io.read(mux + 4 * id)), (0, 0));
        assert_eq!((c.io.read(mux + 4), c.io.read(other)), (53, 1));
    }
}

fn v1_frame(c: &mut Controller<'_, Model>, sr: u32) -> Ss<bool> {
    c.io.map.insert(c.base + 0x14, sr);
    Ok(c.step()?.is_some())
}

#[test]
fn legacy_i2c_dma_write_waits_for_btf_then_read_waits_for_stop() {
    for (map, hw, plan) in [
        (F103, f103::I2C1, [0, 1, 6, 0, 7, 0, 0, 1]),
        (F407, f407::I2C1, [0, 1, 7, 1, 1, 1, 0, 1]),
    ] {
        let b = hw.base;
        let p = Route {
            hw,
            words: [16_000_000, 16, 100, 17, 80_000, 0],
        };
        let mut c = fixture(map, &p, &plan);
        let (tx, rx) = (
            map.lane(plan[2], plan[3]).unwrap(),
            map.lane(plan[4], plan[5]).unwrap(),
        );
        c.io.write(b, 1);
        c.io.write(b + 4, 16);
        c.start(request(Bus::I2c, 2), &[9, 8]).unwrap();
        assert_eq!(c.io.read(tx.cr + 8), b + 0x10);
        assert_eq!(c.io.read(rx.cr + 8), b + 0x10);
        assert_eq!(c.io.read(b + 4), 16);
        assert_eq!(v1_frame(&mut c, SB), Ok(false));
        assert_eq!(c.io.read(b + 0x10), 0xa4);
        c.io.map.insert(b + 0x18, 7);
        assert_eq!(v1_frame(&mut c, ADDR), Ok(false));
        assert_eq!(c.io.read(b + 4), 16 | 0x800);
        c.io.map.insert(b, 1);
        c.io.map.insert(tx.cr + 4, 0);
        let (dma, status, tx_tc, rx_tc) = if map == F103 {
            (f103::DMA1, f103::DMA1, 2 << 20, 2 << 24)
        } else {
            (f407::DMA1, f407::DMA1 + 4, 32 << 16, 32)
        };
        c.io.map.insert(status, tx_tc);
        assert_eq!(v1_frame(&mut c, TXE), Ok(false));
        assert_eq!(c.io.read(b) & START, 0);
        assert_eq!(v1_frame(&mut c, TXE | BTF), Ok(false));
        assert_eq!(c.io.read(b + 4), 16);
        assert_eq!(c.io.read(b) & START, START);
        assert_eq!(v1_frame(&mut c, SB), Ok(false));
        assert_eq!(c.io.read(b + 0x10), 0xa5);
        c.io.map.insert(b + 0x18, 3);
        c.io.map.insert(b, 1 | ACK);
        assert_eq!(v1_frame(&mut c, ADDR), Ok(false));
        assert_eq!(c.io.read(b + 4), 16 | 0x1800);
        assert_eq!(v1_frame(&mut c, RXNE), Ok(false));
        assert_eq!(c.io.read(b) & STOP, 0);
        c.io.map.insert(rx.cr + 4, 0);
        *c.io.map.entry(dma).or_default() |= rx_tc;
        c.io.write_byte(RXMEM, 7);
        c.io.write_byte(RXMEM + 1, 42);
        assert_eq!(v1_frame(&mut c, 0), Ok(false));
        assert_eq!(c.io.read(b) & STOP, STOP);
        assert_eq!(c.io.read(b + 4), 16);
        assert_eq!(v1_frame(&mut c, 0), Ok(false));
        c.io.map.insert(b + 0x18, 0);
        assert_eq!(v1_frame(&mut c, 0), Ok(false));
        c.io.map.insert(b, 1 | ACK);
        assert_eq!(c.step(), Ok(Some(&[7, 42][..])));
        assert_eq!(c.io.read(b), 1);
        assert!(!c.burst.active());
    }
}

#[test]
fn legacy_i2c_dma_ten_bit_read_has_no_write_payload_and_nacks_one_byte() {
    let p = Route {
        hw: f103::I2C2,
        words: [8_000_000, 8, 50, 9, 80_000, crate::native::I2C_TEN],
    };
    let b = p.hw.base;
    let mut c = fixture(F103, &p, &[0, 1, 0, 0, 5, 0, 255, 1]);
    c.io.write(b, 1);
    c.io.write(b + 4, 8);
    c.start(
        Transfer {
            endpoint: 0x3ab,
            ..request(Bus::I2c, 1)
        },
        &[],
    )
    .unwrap();
    assert_eq!(v1_frame(&mut c, SB), Ok(false));
    assert_eq!(c.io.read(b + 16), 0xf6);
    assert_eq!(v1_frame(&mut c, 8), Ok(false));
    assert_eq!(c.io.read(b + 16), 0xab);
    c.io.map.insert(b + 24, 7);
    assert_eq!(v1_frame(&mut c, ADDR), Ok(false));
    assert_eq!(c.io.read(b + 4), 8);
    assert_eq!(v1_frame(&mut c, SB), Ok(false));
    assert_eq!(c.io.read(b + 16), 0xf7);
    c.io.map.insert(b + 24, 3);
    c.io.map.insert(b, 1 | ACK);
    assert_eq!(v1_frame(&mut c, ADDR), Ok(false));
    assert_eq!(c.io.read(b + 4), 8 | 0x800);
    assert_eq!(c.io.read(b), 1 | STOP);
    c.io.map.insert(b + 24, 0);
    c.io.map.insert(b, 1);
    c.io.map.insert(f103::DMA1 + 8 + 4 * 20 + 4, 0);
    c.io.map.insert(f103::DMA1, 2 << 16);
    c.io.write_byte(RXMEM, 0x78);
    assert_eq!(v1_frame(&mut c, 0), Ok(false));
    assert_eq!(c.step(), Ok(Some(&[0x78][..])));
}

#[test]
fn legacy_i2c_dma_does_not_publish_after_address_loss_or_transfer_error() {
    let p = Route {
        hw: f407::I2C3,
        words: [16_000_000, 16, 100, 17, 80_000, 0],
    };
    let b = p.hw.base;
    for (event, fault, mode) in [
        (0x200, 0, 1),
        (0x400, 0, 0),
        (ADDR, 0, 1),
        (ADDR, 8 << 16, 7),
    ] {
        let mut c = fixture(F407, &p, &[0, 1, 5, 3, 3, 3, 0, 1]);
        c.io.write(b, 1);
        c.io.write(b + 4, 16);
        c.start(request(Bus::I2c, 1), &[9]).unwrap();
        assert_eq!(v1_frame(&mut c, SB), Ok(false));
        c.io.map.insert(b + 24, mode);
        c.io.map.insert(f407::DMA1, fault);
        assert_eq!(v1_frame(&mut c, event), Err(SsResult::Io));
        c.io.sequence.insert(b + 24, [mode, 0].into());
        c.abort().unwrap();
        assert_eq!(c.io.read(b + 4), 16);
        assert!(!c.burst.active());
        if event == 0x200 {
            assert!(!c.io.trace.iter().any(|&(a, v)| a == b && v & STOP != 0));
        }
    }
}

#[test]
fn half_duplex_legacy_tx_opens_only_the_transmit_request() {
    let p = Route {
        hw: f407::SPI2,
        words: [16_000_000, 0xc304, 0, 0, 0, 8 | 64],
    };
    let mut c = fixture(F407, &p, &[0, 1, 5, 0, 0, 0, 0, 255]);
    let b = p.hw.base;
    c.io.write(b, p.words[1]);
    c.start(request(Bus::Spi, 0), &[0xaa, 0xbb]).unwrap();
    assert_eq!(c.io.read(b + 4), 2);
    assert_eq!(c.io.read(b) & 0xc040, 0xc040);
    let tx = f407::DMA1 + 16 + 24 * 4;
    assert_eq!(c.io.read(tx + 4), 2);
    assert_eq!(c.io.read(tx + 12), TXMEM);
    c.io.write(tx + 4, 0);
    c.io.write(f407::DMA1 + 4, 32);
    c.io.write(b + 8, SPI_BUSY | SPI_TXE);
    assert_eq!(c.step(), Ok(None));
    c.io.write(b + 8, SPI_TXE);
    assert_eq!(c.step(), Ok(Some(&[][..])));
    assert_eq!(c.io.read(b + 4), 0);
    let mut c = fixture(F407, &p, &[0, 1, 5, 0, 4, 0, 0, 1]);
    c.io.write(b, p.words[1]);
    assert_eq!(c.start(request(Bus::Spi, 1), &[]), Err(SsResult::Invalid));
    assert_eq!(c.start(request(Bus::Spi, 1), &[42]), Err(SsResult::Invalid));
    assert!(!c.burst.active());
}

#[test]
fn v3_dma_single_wire_has_finite_size_one_direction_and_checked_tails() {
    let b = h743::SPI2.base;
    let p = Route {
        hw: h743::SPI2,
        words: [32_000_000, 23, 3 << 17 | 1 << 26, 0, 0, 24 | 64 | 1 << 8],
    };
    let mut c = fixture(H743, &p, &[0, 1, 1, 40, 2, 39, 0, 1]);
    c.io.w1c.insert(b + 0x18, b + 0x14);
    assert_eq!(c.start(request(Bus::Spi, 2), &[]), Err(SsResult::Invalid));
    assert_eq!(
        c.start(request(Bus::Spi, 4), &[1, 2, 3, 0]),
        Err(SsResult::Invalid)
    );
    c.start(request(Bus::Spi, 4), &[]).unwrap();
    assert_eq!(c.io.read(b) & 0x1a01, 0x1201);
    assert_eq!(c.io.read(b + 4), 1);
    assert_eq!(c.io.read(b + 8) & 0xc000, 0x4000);
    assert_eq!(c.io.read(h743::DMA1 + 16), 0);
    let rx = h743::DMA1 + 40;
    assert_eq!(c.io.read(rx + 4), 1);
    c.io.write(h743::DMA1, 32 << 6);
    c.io.write(rx + 4, 0);
    for j in 0..4 {
        c.io.write_byte(RXMEM + j, 0xff);
    }
    assert_eq!(c.step(), Ok(None));
    c.io.write(b + 0x14, 0x1008);
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.step(), Ok(Some(&[0xff, 0xff, 0xff, 0][..])));
    assert_eq!(c.io.read(b + 8) & 0xc000, 0);
    c.start(request(Bus::Spi, 0), &[0x55, 0x22, 0, 0]).unwrap();
    assert_eq!(c.io.read(b) & 0x1a01, 0x1a01);
    assert_eq!(c.io.read(b + 8) & 0xc000, 0x8000);
    c.abort().unwrap();
    assert_eq!(c.io.read(b) & 1, 0);
    assert!(!c.burst.active());
    c.io.map.insert(b + 0x14, 0);
    c.io.sequence.insert(b + 4, [0].into());
    assert_eq!(c.start(request(Bus::Spi, 8), &[]), Err(SsResult::Fault));
    assert_eq!(c.io.read(b) & 0x201, 0);
    c.abort().unwrap();
}

// Counts are halfwords in NDTR. The public length always counts bytes.
#[test]
fn nine_bit_uart_dma_short_prefix_has_even_bytes_and_high_bit() {
    for (map, hw, plan) in [
        (F103, f103::USART2, [0, 1, 7, 0, 6, 0, 0, 1]),
        (F407, f407::USART2, [0, 1, 7, 4, 6, 4, 0, 1]),
        (G474, g474::USART2, [0, 1, 2, 27, 1, 26, 0, 1]),
        (H743, h743::USART2, [0, 1, 2, 44, 1, 43, 0, 1]),
    ] {
        let p = Route {
            hw,
            words: [16_000_000, 12 | 4096, 0, 0, 139, 511 | IDLE],
        };
        let mut c = fixture(map, &p, &plan);
        let status = hw.base + if hw.ip == Ip::Uart1 { 0 } else { 28 };
        let tx = map.lane(plan[2], plan[3]).unwrap().cr;
        let rx = map.lane(plan[4], plan[5]).unwrap().cr;
        assert_eq!(c.start(request(Bus::Uart, 3), &[]), Err(SsResult::Invalid));
        assert_eq!(c.start(request(Bus::Uart, 0), &[0]), Err(SsResult::Invalid));
        assert_eq!(
            c.start(request(Bus::Uart, 0), &[0, 2]),
            Err(SsResult::Invalid)
        );
        assert!(!c.burst.active());
        c.start(request(Bus::Uart, 0), &[0xcd, 1, 0x88, 0]).unwrap();
        assert_eq!(c.io.read(tx + 4), 2);
        assert_eq!(c.io.read_byte(TXMEM + 1), 1);
        if hw.ip == Ip::Uart2 {
            assert_eq!(c.abort(), Err(SsResult::Timeout));
            assert!(c.burst.active());
            c.io.write(status, 3 << 21); // restored TEACK + REACK
        }
        c.abort().unwrap();
        for count in 1..32u32 {
            c.start(request(Bus::Uart, 64), &[]).unwrap();
            assert_eq!(c.io.read(rx + 4), 32);
            let size = if matches!(map, F103 | G474) { 8 } else { 11 };
            assert_eq!(c.io.read(rx) >> size & 15, 5);
            c.io.write(status, 16);
            assert_eq!(c.step(), Ok(None));
            for i in 0..count * 2 {
                c.io.write_byte(RXMEM + i, if i % 2 == 0 { i as u8 } else { 0xff });
            }
            c.io.write(rx + 4, 32 - count);
            let data = c.step().unwrap().unwrap();
            assert_eq!(data.len(), 2 * count as usize);
            for (i, chunk) in data.chunks_exact(2).enumerate() {
                assert_eq!(chunk, &[(2 * i) as u8, 1]);
            }
        }
    }
}

#[test]
fn circular_nine_bit_tails_and_wrapping_halves_always_align() {
    for (map, hw, slot, sel) in [
        (F103, f103::USART2, 6, 0),
        (F407, f407::USART2, 6, 4),
        (G474, g474::USART2, 1, 26),
        (H743, h743::USART2, 1, 43),
    ] {
        let p = Route {
            hw,
            words: [
                16_000_000,
                12 | 4096,
                0,
                0,
                139,
                511 | IDLE | crate::native::CIRCULAR,
            ],
        };
        let row = [0, 1, 0, 0, slot, sel, 255, 1];
        let mut c = fixture(map, &p, &row);
        let b = ring::Binding::new(&c.io, map, &p, row).unwrap();
        let mut r = ring::Stream::new();
        let io = &mut c.io;
        let cr = map.lane(slot, sel).unwrap().cr;
        let status = hw.base + if hw.ip == Ip::Uart1 { 0 } else { 28 };
        let (flags, ht, tc) = match map {
            F103 => (f103::DMA1, 4 << 20, 2 << 20),
            F407 => (f407::DMA1 + 4, 16 << 6, 32 << 6),
            G474 => (g474::DMA1, 4, 2),
            H743 => (h743::DMA1, 16, 32),
            _ => unreachable!(),
        };
        if hw.ip != Ip::Uart1 {
            io.w1c.insert(hw.base + 32, status);
        }
        if map == H743 {
            io.write(0xe000_ed14, 1 << 16);
        }
        r.start(io, &b).unwrap();
        assert_eq!(b.frame_bytes(), 2);
        assert_eq!(io.read(cr + 4), 32);
        let mut out = [0u8; 32];
        assert_eq!(r.read(io, &b, &mut out[..1]), Err(SsResult::Invalid));
        for j in 0..64u32 {
            io.write_byte(RXMEM + j, if j % 2 == 0 { j as u8 } else { 0xff });
        }
        for second in [false, true] {
            for count in 1..16u32 {
                if second {
                    io.write(flags, ht);
                    io.write(cr + 4, 16);
                    assert_eq!(r.read(io, &b, &mut out), Ok(32));
                }
                let from = if second { 32 } else { 0 };
                io.write(cr + 4, 32 - from / 2 - count);
                io.write(status, 16);
                assert_eq!(r.read(io, &b, &mut out[..2]), Ok(2));
                assert_eq!(&out[..2], &[from as u8, 1]);
                if count > 1 {
                    assert_eq!(r.read(io, &b, &mut out[2..]), Ok(count as usize * 2 - 2));
                    assert_eq!(out[count as usize * 2 - 2], (from + 2 * count - 2) as u8);
                }
                assert_eq!(io.read(cr + 4), 32);
            }
        }
        for (edge, left, first) in [(ht, 16, 0), (tc, 32, 32), (ht, 16, 0), (tc, 31, 32)] {
            io.write(flags, edge);
            io.write(cr + 4, left);
            assert_eq!(r.read(io, &b, &mut out), Ok(32));
            assert_eq!(&out[..2], &[first, 1]);
        }
        r.stop(io, &b).unwrap();
    }
}

const D3: u32 = 0x3800_0000;
fn sram4(io: &mut Model) {
    io.dma_base = Some(D3);
    io.w1c.insert(h743::BDMA + 4, h743::BDMA);
}

#[test]
fn d3_cold_start_is_bounded_before_first_cache_or_dma_use() {
    let mut m = Model::default();
    for (a, n) in [(D3, 0), (D3, 63), (D3, 576), (D3 + 64, 64), (TXMEM, 128)] {
        assert_eq!(init_bdma(&mut m, a, n), Err(SsResult::Invalid));
    }
    assert_eq!(m.writes, 0);
    m.map.insert(0xe000_ed14, 1 << 16);
    assert_eq!(init_bdma(&mut m, D3, 64), Err(SsResult::State));
    m.map.clear();
    m.map.insert(h743::BDMA + 8 + 7 * 20, 1);
    assert_eq!(init_bdma(&mut m, D3, 64), Err(SsResult::Busy));
    assert!(!m.map.contains_key(&D3));
    m.map.clear();
    init_bdma(&mut m, D3, 384).unwrap();
    for n in 0..96 {
        assert_eq!(m.map.get(&(D3 + 4 * n)), Some(&0));
    }
    assert!(!m.map.contains_key(&(D3 + 384)));
    assert_ne!(m.read(h743::RCC + 0xe0) & (1 << 21), 0);
    assert_eq!(m.read(h743::RCC + 0x108), (1 << 21) | (1 << 29));
}

#[test]
fn d3_domains_peripheral_and_direction_must_all_agree() {
    assert!(H743.memory(1, D3).is_err());
    assert!(H743.memory(17, TXMEM).is_err());
    assert!(H743.memory(24, D3 + 65536 - 32).is_err());
    assert!(H743.memory(24, D3 + 65536 - 64).is_ok());
    assert!(G474.lane(17, 9).is_err());
    for (slot, req) in [(25, 10), (17, 8), (24, 15)] {
        assert!(H743.lane(slot, req).is_err());
    }
    let lane = H743.lane(23, 12).unwrap();
    let mut m = Model::default();
    for (reg, mem, tx) in [
        (h743::SPI1.base + 32, D3, true),
        (h743::SPI6.base + 32, TXMEM, true),
        (h743::SPI6.base + 32, D3, false),
    ] {
        assert_eq!(lane.arm(&mut m, reg, mem, 4, 1, tx), Err(SsResult::Invalid));
    }
    assert_eq!(m.writes, 0);
}

#[test]
fn spi6_bdma_fences_both_ends_and_preserves_other_channels() {
    let p = Route {
        hw: h743::SPI6,
        words: [32000000, 15, 0, 0, 0, 16 | 9 << 8],
    };
    let mut c = fixture(H743, &p, &[0, 1, 17, 12, 24, 11, 0, 1]);
    sram4(&mut c.io);
    let b = p.hw.base;
    c.io.write(0xe000_ed14, 1 << 16);
    c.io.w1c.insert(b + 0x18, b + 0x14);
    c.io.write(h743::DMAMUX2 + 4, 19);
    c.start(request(Bus::Spi, 4), &[1, 0, 2, 0]).unwrap();
    let tx = h743::BDMA + 8;
    let rx = tx + 7 * 20;
    assert_eq!(c.io.read(tx + 4), 2);
    for (off, reg, addr) in [(tx, b + 32, D3), (rx, b + 48, D3 + 64)] {
        assert_eq!(c.io.read(off + 8), reg);
        assert_eq!(c.io.read(off + 12), addr);
    }
    assert_eq!(c.io.read(h743::DMAMUX2), 12);
    assert_eq!(c.io.read(h743::DMAMUX2 + 28), 11);
    assert_eq!(c.io.read(0xe000_ef70), D3 + 96);
    assert_eq!(c.io.read(0xe000_ef68), D3 + 32);
    c.io.write(b + 0x14, 0x1008);
    c.io.write(h743::BDMA, 2 | 2 << 28 | 8 << 4);
    c.io.write(tx + 4, 0);
    c.io.write(rx + 4, 0);
    c.io.write_byte(D3 + 64, 25);
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.step(), Ok(None));
    assert_eq!(c.step(), Ok(Some(&[25, 0, 0, 0][..])));
    assert_eq!(c.io.read(0xe000_ef5c), D3 + 96);
    assert_eq!(c.io.read(h743::DMAMUX2), 0);
    assert_eq!(c.io.read(h743::DMAMUX2 + 28), 0);
    assert_eq!(c.io.read(h743::DMAMUX2 + 4), 19);
    assert_eq!(c.io.read(h743::BDMA), 8 << 4);
}

#[test]
fn i2c4_bdma_cancel_waits_for_disable_before_flag_clear() {
    let p = Route {
        hw: h743::I2C4,
        words: [64000000, 1, 0, 0, 0, 0],
    };
    let mut c = fixture(H743, &p, &[0, 1, 18, 14, 19, 13, 0, 1]);
    sram4(&mut c.io);
    c.io.write(p.hw.base, 1);
    c.io.w1c.insert(p.hw.base + 28, p.hw.base + 24);
    let op = request(Bus::I2c, 2);
    c.start(op, &[7]).unwrap();
    let tx = h743::BDMA + 8 + 20;
    assert_eq!(c.io.read(h743::DMAMUX2 + 4), 14);
    assert_eq!(c.io.read(h743::DMAMUX2 + 8), 13);
    c.io.write(h743::BDMA, 8 << 4);
    assert_eq!(c.step(), Err(SsResult::Io));
    c.io.sequence.insert(tx, [1; 33].into());
    let before = c.io.trace.len();
    assert_eq!(c.abort(), Err(SsResult::Timeout));
    assert!(!c.io.trace[before..]
        .iter()
        .any(|(a, v)| *a == h743::BDMA + 4 && v & (1 << 4) != 0));
    assert_eq!(c.start(op, &[7]), Err(SsResult::Busy));
    c.abort().unwrap();
    assert_eq!(c.io.read(h743::DMAMUX2 + 4), 0);
    assert_eq!(c.io.read(h743::DMAMUX2 + 8), 0);
}

#[test]
fn lpuart_bdma_active_ack_uses_individual_flags() {
    let p = Route {
        hw: h743::LPUART1,
        words: [64000000, 12, 0, 0, 556, 255 | crate::native::CIRCULAR],
    };
    let row = [0, 1, 0, 0, 20, 9, 255, 0];
    let mut m = Model::default();
    sram4(&mut m);
    let b = ring::Binding::new(&m, H743, &p, row).unwrap();
    let mut r = ring::Stream::new();
    r.start(&mut m, &b).unwrap();
    let ch = h743::BDMA + 8 + 3 * 20;
    let mut out = [0u8; 32];
    for i in 0..8 {
        let half = i % 2;
        let flag = (4 >> half) << 12;
        m.write_byte(D3 + 32 * half, i as u8);
        m.write(h743::BDMA, flag);
        m.write(ch + 4, 31 + 32 * half);
        let start = m.trace.len();
        assert_eq!(r.read(&mut m, &b, &mut out), Ok(32));
        assert_eq!(out[0], i as u8);
        let mut acks = m.trace[start..]
            .iter()
            .filter(|(a, _)| *a == h743::BDMA + 4);
        assert_eq!(acks.next(), Some(&(h743::BDMA + 4, flag)));
        assert!(acks.next().is_none());
    }
    r.stop(&mut m, &b).unwrap();
    assert_eq!(m.read(h743::DMAMUX2 + 12), 0);
}
