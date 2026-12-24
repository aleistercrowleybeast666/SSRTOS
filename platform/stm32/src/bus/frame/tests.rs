use super::super::{
    burst::{self, Map, Plan},
    tests::{nvic, routed},
};
use super::*;
use crate::{
    model::{Model, D},
    silicon::{f103, f407, g474, h743},
};
use ss_driver::bus::EventPort;
extern crate std;
use std::vec::Vec;
const AREA: Window = Window {
    tx: 0x2401_0000,
    rx: 0x2401_1000,
    capacity: LIMIT,
};
const DMA_DEV: [Device; 1] = [Device {
    kind: Kind::Route(0),
    parameter: 0,
    dma: true,
    ..D
}];
const DEV: [Device; 1] = [Device {
    kind: Kind::Route(0),
    parameter: 0,
    ..D
}];

fn request(bus: Bus, n: usize) -> Transfer {
    Transfer {
        device: 0,
        bus,
        owner: 1,
        thread: 3,
        receive: n,
        endpoint: if bus == Bus::I2c { 0x52 } else { 0 },
        timeout: 100,
    }
}
fn dma<'a>(p: &'a Route, map: Map, plan: &'a Plan) -> Controller<'a, Model> {
    let mut io = Model {
        frame_area: Some(AREA),
        ..Default::default()
    };
    for b in [f103::DMA1, g474::DMA2, h743::BDMA] {
        io.w1c.insert(b + 4, b);
    }
    Controller::new(Host::Routed, io, &DMA_DEV)
        .with_routes(core::slice::from_ref(p))
        .with_dma(map, core::slice::from_ref(plan))
}
fn ready(c: &mut Controller<Model>) -> Option<Fragment> {
    FramePort::take(c).unwrap()
}
fn tail(c: &mut Controller<Model>, first: Fragment) -> Vec<u8> {
    let mut out = Vec::new();
    let total = first.total;
    let mut p = first;
    loop {
        assert_eq!(p.offset, out.len());
        assert_eq!(p.total, total);
        out.extend_from_slice(&p.bytes[..p.size()]);
        assert!(p.bytes[p.size()..].iter().all(|v| *v == 0));
        if p.last() {
            break;
        }
        p = ready(c).unwrap();
    }
    assert!(!c.framed());
    assert_eq!(out.len(), total);
    out
}
fn upload(c: &mut Controller<Model>, bytes: &[u8]) {
    for (i, b) in bytes.chunks(64).enumerate() {
        assert!(ready(c).is_none());
        c.put(i * 64, b).unwrap()
    }
}
#[test]
fn armed_i2c_slave_reply_never_aliases_the_long_rx_window() {
    let p = Route {
        hw: h743::I2C4,
        words: [
            16_000_000,
            0x0050_3d5a,
            100000,
            100,
            crate::native::I2C_TARGET | 0x52,
            0,
        ],
    };
    let b = p.hw.base;
    for n in [65, 255, 256, 1025, LIMIT] {
        let mut c = routed(core::slice::from_ref(&p));
        c.io.frame_area = Some(AREA);
        let arm = |c: &mut Controller<Model>, event| {
            c.io.map.insert(b + 24, event);
            assert!(ready(c).is_none());
        };
        let bytes: Vec<_> = (0..n).map(|i| (i * 17) as u8).collect();
        let incoming: Vec<_> = bytes.iter().map(|v| v ^ 0xff).collect();
        c.open(request(Bus::I2c, n), n).unwrap();
        assert_eq!(c.io.map[&b] & 1, 0);
        upload(&mut c, &bytes);
        arm(&mut c, (0x52 << 17) | 8);
        for v in &incoming {
            c.io.map.insert(b + 36, u32::from(*v));
            arm(&mut c, 4);
        }
        arm(&mut c, (0x52 << 17) | (1 << 16) | 8);
        for v in &bytes {
            arm(&mut c, 2);
            assert_eq!(c.io.map[&(b + 40)], u32::from(*v));
        }
        arm(&mut c, 16);
        c.io.map.insert(b + 24, 32);
        let first = ready(&mut c).unwrap();
        assert_eq!(tail(&mut c, first), incoming);
        assert!(!c.armed())
    }
}

#[test]
fn one_spi_select_covers_many_user_fragments() {
    let cs = f407::GPIOA + 0x418;
    let p = Route {
        hw: f407::SPI3,
        words: [16_000_000, 0x304, 0, cs, 1 << 9, 8 | 16 << 8],
    };
    let b = p.hw.base;
    for n in [1, 64, 65, 255, 256, 511, 512, 1025, 4096] {
        let mut c = routed(core::slice::from_ref(&p));
        c.io.frame_area = Some(AREA);
        let bytes: Vec<_> = (0..n).map(|i| (i * 17) as u8).collect();
        c.open(request(Bus::Spi, n), n).unwrap();
        assert!(c.io.trace.is_empty());
        upload(&mut c, &bytes);
        assert_eq!(c.io.read(cs - 4), 0);
        for &byte in &bytes {
            c.io.write(b + 8, 2);
            assert!(ready(&mut c).is_none());
            assert_eq!(c.io.read_byte(b + 12), byte);
            c.io.write_byte(b + 12, !byte);
            c.io.write(b + 8, 1);
            assert!(ready(&mut c).is_none());
        }
        c.io.write(b + 8, 2);
        let first = ready(&mut c).unwrap();
        assert_eq!(
            tail(&mut c, first),
            bytes.iter().map(|v| !*v).collect::<Vec<_>>()
        );
        assert_eq!(
            c.io.trace
                .iter()
                .filter(|(a, _)| *a == cs)
                .copied()
                .collect::<Vec<_>>(),
            [(cs, 1 << 25), (cs, 1 << 9)]
        );
    }
}

#[test]
fn high_byte_at_user_boundary_is_checked_before_enable() {
    let p = Route {
        hw: g474::SPI2,
        words: [16_000_000, 0x304, 11 << 8, 0, 0, 12 | 16 << 8],
    };
    let mut c = routed(core::slice::from_ref(&p));
    c.io.frame_area = Some(AREA);
    c.open(request(Bus::Spi, 66), 66).unwrap();
    c.put(0, &[1; 63]).unwrap();
    assert_eq!(c.put(63, &[16, 0, 0]), Err(SsResult::Invalid));
    assert_eq!(c.io.read(p.hw.base) & 64, 0);
    c.abort().unwrap();
    assert!(!c.framed());
    for window in [
        Window { tx: 0, ..AREA },
        Window {
            rx: AREA.tx + 32,
            ..AREA
        },
        Window {
            rx: u32::MAX - 31,
            ..AREA
        },
        Window {
            capacity: LIMIT + 1,
            ..AREA
        },
        Window {
            tx: AREA.tx + 1,
            ..AREA
        },
    ] {
        c.io.frame_area = Some(window);
        assert!(c.open(request(Bus::Spi, 66), 66).is_err());
    }
}

fn event_or_poll(c: &mut Controller<Model>, p: &Route, status: u32) -> Option<Fragment> {
    c.io.write(p.hw.base + 24, status);
    if p.events() {
        c.event(u32::from(p.hw.irq))
    }
    ready(c)
}
#[test]
fn i2c2_reload_keeps_each_direction_in_a_single_address_phase() {
    for hw in [g474::I2C1, h743::I2C4] {
        for event in [0, 1 << 31] {
            for n in [64, 65, 254, 255, 256, 510, 511, 512, 1024, 4096] {
                let b = hw.base;
                let p = Route {
                    hw,
                    words: [16000000, 0x125244, 100000, 500, 300, event],
                };
                let mut c = routed(core::slice::from_ref(&p));
                nvic(&mut c.io);
                c.io.frame_area = Some(AREA);
                c.open(request(Bus::I2c, n), n).unwrap();
                let bytes: Vec<_> = (0..n).map(|i| i as u8).collect();
                upload(&mut c, &bytes);
                for (i, v) in bytes.iter().enumerate() {
                    assert!(event_or_poll(&mut c, &p, 2).is_none());
                    assert_eq!(c.io.read_byte(b + 40), *v);
                    if (i + 1) % 255 == 0 && i + 1 < n {
                        if event != 0 {
                            assert_ne!(c.io.read(b) & 64, 0);
                        }
                        assert!(event_or_poll(&mut c, &p, 128).is_none());
                    }
                }
                assert!(event_or_poll(&mut c, &p, 64).is_none());
                for (i, v) in bytes.iter().enumerate() {
                    c.io.write_byte(b + 36, *v);
                    let tcr = if (i + 1) % 255 == 0 && i + 1 < n {
                        128
                    } else {
                        0
                    };
                    assert!(event_or_poll(&mut c, &p, 4 | tcr).is_none());
                }
                let first = event_or_poll(&mut c, &p, 32).unwrap();
                assert_eq!(tail(&mut c, first), bytes);
                let controls: Vec<_> =
                    c.io.trace
                        .iter()
                        .filter_map(|&(a, v)| (a == b + 4 && v != 0).then_some(v))
                        .collect();
                assert_eq!(controls.len(), 2 * n.div_ceil(255));
                for (i, block) in controls.chunks_exact(n.div_ceil(255)).enumerate() {
                    let mut left = n;
                    for (j, &ctrl) in block.iter().enumerate() {
                        assert_eq!(ctrl & 0x3ff, 0xa4);
                        assert_eq!((ctrl >> 10) & 1, i as u32);
                        assert_eq!(ctrl & 1 << 13 != 0, j == 0);
                        assert_eq!(ctrl >> 16 & 255, left.min(255) as u32);
                        assert_eq!(ctrl & 1 << 24 != 0, left > 255);
                        assert_eq!(ctrl & 1 << 25 != 0, left <= 255 && i == 1);
                        left = left.saturating_sub(255);
                    }
                }
            }
        }
    }
}

#[test]
fn dma_reload_keeps_the_request_live_and_waits_for_stop() {
    let p = Route {
        hw: g474::I2C1,
        words: [16000000, 1, 0, 0, 0, 0],
    };
    let b = p.hw.base;
    let mut c = dma(&p, burst::G474, &[0, 1, 1, 17, 10, 16, 0, 1]);
    c.io.write(b, 1);
    c.io.w1c.insert(b + 28, b + 24);
    c.open(request(Bus::I2c, 1024), 256).unwrap();
    upload(&mut c, &[7; 256]);
    assert_eq!(c.io.read(g474::DMA1 + 20), AREA.tx);
    assert_eq!(c.io.read(g474::DMA1 + 12), 256);
    assert_eq!(c.io.read(g474::DMA2 + 40), AREA.rx);
    assert_eq!(c.io.read(g474::DMA2 + 32), 1024);
    assert_eq!(c.io.read(b + 4), 0x01ff_20a4);
    assert!(event_or_poll(&mut c, &p, 128).is_none());
    assert_eq!(c.io.read(b + 4), 0x0001_00a4);
    c.io.write(g474::DMA1, 2);
    c.io.write(g474::DMA1 + 12, 0);
    assert!(event_or_poll(&mut c, &p, 64).is_none());
    assert_eq!(c.io.read(b + 4), 0x01ff_24a4);
    for left in [769, 514, 259, 4] {
        c.io.write(g474::DMA2 + 32, left);
        assert!(event_or_poll(&mut c, &p, 128).is_none());
        assert_eq!(
            c.io.read(b + 4),
            if left > 255 { 0x01ff_04a4 } else { 0x0204_04a4 }
        );
    }
    for i in 0..1024 {
        c.io.write_byte(AREA.rx + i, i as u8);
    }
    c.io.write(g474::DMA2, 32);
    c.io.write(g474::DMA2 + 32, 0);
    assert!(event_or_poll(&mut c, &p, 0).is_none());
    let out = event_or_poll(&mut c, &p, 32).unwrap();
    assert_eq!(
        tail(&mut c, out),
        (0..1024).map(|i| i as u8).collect::<Vec<_>>()
    );
    assert_eq!(c.io.read(b), 1);
}

#[test]
fn long_rx_idle_is_not_limited_to_the_first_application_copy() {
    let p = Route {
        hw: f103::USART2,
        words: [8000000, 12, 0, 0, 69, 127 | crate::native::IDLE],
    };
    let mut c = dma(&p, burst::F103, &[0, 1, 7, 0, 6, 0, 0, 1]);
    c.open(request(Bus::Uart, 1024), 0).unwrap();
    let ch = f103::DMA1 + 8 + 5 * 20;
    assert_eq!(c.io.read(ch + 4), 1024);
    c.io.write(p.hw.base, 16);
    assert!(ready(&mut c).is_none());
    c.io.write(ch + 4, 1024 - 193);
    for i in 0..193 {
        c.io.write_byte(AREA.rx + i, i as u8 | 128);
    }
    let out = ready(&mut c).unwrap();
    assert!(c.idle_prefix());
    assert_eq!(c.io.read(ch) & 1, 0);
    assert_eq!(
        tail(&mut c, out),
        (0..193).map(|i| i as u8 & 127).collect::<Vec<_>>()
    );
}

#[test]
fn uart_irq_duplex_uses_disjoint_windows_and_waits_for_tc() {
    let p = Route {
        hw: g474::USART3,
        words: [
            16_000_000,
            12 | 1 << 12,
            0,
            0,
            139,
            511 | 1 << 31 | crate::native::IDLE,
        ],
    };
    let b = p.hw.base;
    let irq = u32::from(p.hw.irq);
    let mut io = Model {
        frame_area: Some(AREA),
        ..Default::default()
    };
    io.map.insert(b + 28, 3 << 21);
    nvic(&mut io);
    p.init(&mut io).unwrap();
    let mut c = Controller::new(Host::Routed, io, &DEV).with_routes(core::slice::from_ref(&p));
    c.open(request(Bus::UartIrq, 512), 256).unwrap();
    upload(&mut c, &[1; 256]);
    for i in 0..129 {
        c.io.write(b + 36, i);
        c.io.write(b + 28, 32 | if i == 128 { 16 } else { 0 });
        c.event(irq);
    }
    for _ in 0..128 {
        c.io.write(b + 28, 128);
        c.event(irq);
        assert_eq!(c.io.read(b + 40), 257);
    }
    assert!(ready(&mut c).is_none());
    c.io.write(b + 28, 64);
    c.event(irq);
    let first = ready(&mut c).unwrap();
    assert!(c.idle_prefix());
    let got = tail(&mut c, first);
    assert_eq!(
        got,
        (0..129u16).flat_map(u16::to_le_bytes).collect::<Vec<_>>()
    );
}

#[test]
fn large_bdma_stays_within_sram4_and_completes_cache_maintenance_before_delivery() {
    const D3: u32 = 0x3800_0000;
    let p = Route {
        hw: h743::SPI6,
        words: [32000000, 15, 0, 0, 0, 16 | 9 << 8],
    };
    let b = p.hw.base;
    let mut c = dma(&p, burst::H743, &[0, 1, 17, 12, 24, 11, 0, 1]);
    assert_eq!(
        burst::init_bdma_frames(&mut c.io, D3, 0, 0),
        Err(SsResult::Invalid)
    );
    assert_eq!(
        burst::init_bdma_frames(&mut c.io, D3, 1, 4097),
        Err(SsResult::Invalid)
    );
    burst::init_bdma_frames(&mut c.io, D3, 2, 8192).unwrap();
    assert_eq!(c.io.map.get(&(D3 + 128 + 8192 - 4)), Some(&0));
    assert!(!c.io.map.contains_key(&(D3 + 128 + 8192)));
    c.io.write(0xe000_ed14, 1 << 16);
    c.io.w1c.insert(b + 0x18, b + 0x14);
    let tx = D3 + 128;
    let rx = tx + 4096;
    for bad in [
        Window {
            tx,
            rx: AREA.rx,
            capacity: 4096,
        },
        Window {
            tx,
            rx: D3 + 65536 - 128,
            capacity: 4096,
        },
    ] {
        c.io.frame_area = Some(bad);
        let before = c.io.trace.len();
        assert_eq!(
            c.open(request(Bus::Spi, 4096), 4096),
            Err(SsResult::Invalid)
        );
        assert_eq!(before, c.io.trace.len());
        assert!(!c.framed());
    }
    c.io.frame_area = Some(Window {
        tx,
        rx,
        capacity: 4096,
    });
    c.open(request(Bus::Spi, 4096), 4096).unwrap();
    upload(&mut c, &[15; 4096]);
    let out = h743::BDMA + 8;
    let input = out + 7 * 20;
    assert_eq!(c.io.read(b + 4), 2048);
    assert_eq!(c.io.read(input + 4), 2048);
    assert_eq!(c.io.read(input + 12), rx);
    assert_eq!(c.io.read(out + 12), tx);
    assert_eq!(c.io.read(0xe000_ef70), rx + 4096 - 32);
    assert_eq!(c.io.read(0xe000_ef68), tx + 4096 - 32);
    c.io.write(b + 0x14, 0x1008);
    c.io.write(h743::BDMA, 2 | 2 << 28);
    c.io.write(out + 4, 0);
    c.io.write(input + 4, 0);
    c.io.write_byte(rx + 4095, 57);
    for _ in 0..2 {
        assert!(ready(&mut c).is_none());
    }
    let reply = ready(&mut c).unwrap();
    assert_eq!(c.io.read(0xe000_ef5c), rx + 4096 - 32);
    assert_eq!(tail(&mut c, reply)[4095], 57);
}
