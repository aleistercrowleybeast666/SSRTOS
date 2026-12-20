//! Interleave register-model RX interrupts with each real USART2 DMA
//! backend. The model supplies status flags and bytes, never a physical line.
use super::*;
use crate::{
    f407::F407,
    g474::G474,
    h743::H743,
    model::{Model, D},
};
use ss_driver::uart::Receiver;

const DEVICE: Device = Device {
    dma: true,
    mask: 1,
    ..D
};
const UART: u32 = 0x4000_4400;
const TX: u32 = 1 << 7;

fn rearm(line: &mut Line<Model>) {
    if !line.legacy {
        // The receiver is gated, old status is discarded, and the gate
        // acknowledges re-enable. Only the peripheral supplies REACK.
        line.io.sequence.insert(line.status(), [0, 0, REACK].into());
    }
}

fn receiver(io: &mut Model, host: Host) -> Receiver {
    let mut line = Line::new(host, DEVICE, core::mem::take(io)).unwrap();
    rearm(&mut line);
    let mut rx = Receiver::new();
    rx.start(&mut line).unwrap();
    *io = line.io;
    rx
}

fn interrupt_bytes(io: &mut Model, host: Host, rx: &mut Receiver) {
    let mut line = Line::new(host, DEVICE, core::mem::take(io)).unwrap();
    let dm = UART + if line.legacy { 0x14 } else { 8 };
    let cr = line.control();
    let sr = line.status();
    let dr = line.data();
    let before = line.io.map[&cr];
    let command_count = line.io.trace.len();
    assert_eq!(line.io.map[&dm] & TX, TX);
    assert_eq!(before & (RE | RXNEIE), RE | RXNEIE);
    let mut buf = [0u8; 64];
    for n in 0..96 {
        line.io.map.insert(sr, RXNE);
        line.io.map.insert(dr, n);
        rx.irq(&mut line).unwrap();
        if n % 16 == 15 {
            assert_eq!(rx.read(&mut line, &mut buf), Ok(16));
            for (i, &v) in buf[..16].iter().enumerate() {
                assert_eq!(u32::from(v), n - 15 + i as u32);
            }
        }
    }
    // A framing error must stop the receiver without affecting TX. The
    // next read reports the gap and rearms only the receive side.
    line.io.map.insert(sr, 0);
    line.io.sequence.insert(sr, [RXNE | 2].into());
    rx.irq(&mut line).unwrap();
    assert_eq!(line.io.map[&cr] & (RE | RXNEIE), 0);
    assert_eq!(line.io.map[&dm] & TX, TX);
    rearm(&mut line);
    assert_eq!(rx.read(&mut line, &mut buf), Err(SsResult::Io));
    assert_eq!(rx.read(&mut line, &mut buf), Err(SsResult::WouldBlock));
    assert_eq!(line.io.map[&cr], before);
    assert_eq!(line.io.map[&dm] & TX, TX);
    assert!(!line.io.trace[command_count..].iter().any(|&(a, _)| {
        a == dm || a == dr || a == UART + 0x28 || (0x4002_0000..0x4002_7000).contains(&a)
    }));
    *io = line.io;
}

fn after_tx(io: &mut Model, host: Host, rx: &mut Receiver) {
    let mut line = Line::new(host, DEVICE, core::mem::take(io)).unwrap();
    assert_eq!(line.io.map[&line.control()] & (RE | RXNEIE), RE | RXNEIE);
    line.io.map.insert(line.status(), RXNE);
    line.io.map.insert(line.data(), 0xa7);
    rx.irq(&mut line).unwrap();
    let mut last = [0; 1];
    assert_eq!(rx.read(&mut line, &mut last), Ok(1));
    assert_eq!(last, [0xa7]);
}

#[test]
fn f407_rx_continues_through_stream6_completion() {
    let mut b = F407 {
        io: Model::default(),
        devices: &[DEVICE],
    };
    b.init(DEVICE).unwrap();
    b.io.w1c.insert(0x4002_600c, 0x4002_6004);
    let mut rx = receiver(&mut b.io, Host::F407);
    b.dma_start(0x2000_0400, 64).unwrap();
    interrupt_bytes(&mut b.io, Host::F407, &mut rx);
    assert!(!b.dma_idle());
    b.io.map.insert(0x4002_60a4, 0); // stream 6 NDTR
    b.io.map.insert(0x4002_6004, 1 << 21);
    assert_eq!(b.dma_irq(), Some(Ok(())));
    b.dma_stop().unwrap();
    assert!(b.dma_idle());
    after_tx(&mut b.io, Host::F407, &mut rx);
}

#[test]
fn g474_rx_continues_through_channel1_error() {
    let mut b = G474 {
        io: Model::default(),
        devices: &[DEVICE],
    };
    b.io.map.insert(UART + 0x1c, 3 << 21);
    b.io.w1c.insert(0x4002_0004, 0x4002_0000);
    b.init(DEVICE).unwrap();
    let mut rx = receiver(&mut b.io, Host::G474);
    b.dma_start(0x2000_0400, 64).unwrap();
    interrupt_bytes(&mut b.io, Host::G474, &mut rx);
    assert!(!b.dma_idle());
    b.io.map.insert(0x4002_0000, 8); // TEIF1
    assert_eq!(b.dma_irq(), Some(Err(SsResult::Io)));
    b.dma_stop().unwrap();
    assert!(b.dma_idle());
    after_tx(&mut b.io, Host::G474, &mut rx);
}

#[test]
fn h743_rx_continues_through_stream0_abort() {
    let mut b = H743 {
        io: Model::default(),
        devices: &[DEVICE],
    };
    b.io.map.insert(UART + 0x1c, 3 << 21);
    b.io.map.insert(0xe000_ed14, 1 << 16);
    b.io.w1c.insert(0x4002_0008, 0x4002_0000);
    b.init(DEVICE).unwrap();
    let mut rx = receiver(&mut b.io, Host::H743);
    let tx = b.dma_start(0x2400_2000, 64).unwrap();
    interrupt_bytes(&mut b.io, Host::H743, &mut rx);
    assert!(!b.dma_idle());
    assert_eq!(b.dma_irq(), None);
    b.dma_stop().unwrap();
    assert!(b.dma_idle());
    tx.complete(&mut b.io);
    after_tx(&mut b.io, Host::H743, &mut rx);
}
