extern crate std;
use super::*;
use std::{sync::Mutex, vec::Vec};

#[derive(Default)]
struct State {
    calls: Vec<(Command, u32)>,
    event: u32,
    out: Option<(u8, Vec<u8>)>,
    input: Option<(u8, Vec<u8>)>,
    failed: Option<Command>,
}

#[derive(Default)]
struct Host(Mutex<State>);
impl Transport for &Host {
    fn control(&self, cmd: Command, arg: u32) -> Result<u32> {
        assert!(cmd.accepts(arg));
        let mut s = self.0.lock().unwrap();
        s.calls.push((cmd, arg));
        if s.failed == Some(cmd) {
            return Err(UsbError::InvalidState);
        }
        match cmd {
            Command::Poll => Ok(core::mem::take(&mut s.event)),
            Command::BusReset => {
                s.out = None;
                s.input = None;
                Ok(0)
            }
            _ => Ok(0),
        }
    }
    fn transmit(&self, ep: u8, buf: &[u8]) -> Result<()> {
        let mut s = self.0.lock().unwrap();
        if s.input.is_some() {
            return Err(UsbError::WouldBlock);
        }
        s.input = Some((ep, buf.to_vec()));
        Ok(())
    }
    fn receive(&self, ep: u8, buf: &mut [u8]) -> Result<usize> {
        let mut s = self.0.lock().unwrap();
        let Some((addr, data)) = s.out.as_ref() else {
            return Err(UsbError::WouldBlock);
        };
        assert_eq!(ep, *addr);
        if buf.len() < data.len() {
            return Err(UsbError::BufferOverflow);
        }
        let n = data.len();
        buf[..n].copy_from_slice(data);
        s.out = None;
        Ok(n)
    }
}
impl Host {
    fn queued(&self, ep: u8) -> Vec<u8> {
        let (addr, bytes) = self.0.lock().unwrap().input.take().unwrap();
        assert_eq!(addr, ep);
        bytes
    }
    fn seen(&self, cmd: Command, n: u32) -> bool {
        self.0.lock().unwrap().calls.contains(&(cmd, n))
    }
    fn step(&self, p: &mut Port<&Host>, event: u32, packet: Option<&[u8]>) -> bool {
        {
            let mut s = self.0.lock().unwrap();
            assert!(s.out.is_none());
            s.event = event;
            s.out = packet.map(|buf| (if event == 4 { 2 } else { 0 }, buf.to_vec()));
        }
        p.poll().unwrap()
    }
    fn setup(&self, p: &mut Port<&Host>, setup: [u8; 8]) {
        self.step(p, wire::SETUP, Some(&setup));
    }
    fn descriptor(&self, p: &mut Port<&Host>, kind: u8) -> Vec<u8> {
        self.setup(p, [0x80, 6, 0, kind, 0, 0, 0xff, 0]);
        let mut answer = Vec::new();
        loop {
            let bytes = self.queued(0x80);
            assert!(bytes.len() <= 64);
            answer.extend_from_slice(&bytes);
            self.step(p, 256, None);
            if bytes.len() != 64 {
                break;
            }
            assert!(answer.len() < 255);
        }
        self.step(p, 1, Some(&[]));
        answer
    }
    fn configure(&self, p: &mut Port<&Host>) {
        self.setup(p, [0, 5, 9, 0, 0, 0, 0, 0]);
        assert!(self.queued(0x80).is_empty());
        assert!(!self.seen(Command::SetAddress, 9));
        assert!(!self.step(p, 256, None));
        assert!(self.seen(Command::SetAddress, 9));
        self.setup(p, [0, 9, 1, 0, 0, 0, 0, 0]);
        assert!(self.queued(0x80).is_empty());
        assert!(self.step(p, 256, None));
        assert!(self.seen(Command::Configure, 1));
    }
}

#[test]
fn descriptor_address_class_requests_and_bulk_packets() {
    let h = Host::default();
    with_port(&h, 0x1209, 1, |p| {
        assert!(h.seen(Command::Attach, 0));
        assert!(!h.step(p, wire::RESET, None));
        assert!(h.seen(Command::BusReset, 0));
        let mut out = [0; 64];
        assert!(matches!(p.read(&mut out), Err(UsbError::WouldBlock)));
        let device = h.descriptor(p, 1);
        assert_eq!(device.len(), 18);
        assert_eq!((device[1], device[4], device[7]), (1, 2, 64));
        assert_eq!(device[8..12], [9, 0x12, 1, 0]);
        let config = h.descriptor(p, 2);
        assert!(config.len() > 64);
        assert_eq!(
            config.len(),
            u16::from_le_bytes([config[2], config[3]]) as usize
        );
        assert_eq!(config[4], 2);
        let mut offset = 0;
        let mut endpoints = Vec::new();
        while offset < config.len() {
            let len = config[offset] as usize;
            assert!(len >= 2 && offset + len <= config.len());
            if config[offset + 1] == 5 {
                endpoints.push((config[offset + 2], config[offset + 3], config[offset + 4]));
            }
            offset += len;
        }
        endpoints.sort();
        assert_eq!(endpoints, [(2, 2, 64), (0x81, 3, 8), (0x82, 2, 64)]);
        h.configure(p);
        h.setup(p, [0x21, 0x22, 3, 0, 0, 0, 0, 0]);
        assert!(h.queued(0x80).is_empty());
        h.step(p, 256, None);
        assert!(p.dtr());
        let coding = [0, 0xc2, 1, 0, 0, 0, 8]; // 115200 8N1
        h.setup(p, [0x21, 0x20, 0, 0, 0, 0, 7, 0]);
        h.step(p, 1, Some(&coding));
        assert!(h.queued(0x80).is_empty());
        h.step(p, 256, None);
        assert_eq!(p.baud_rate(), 115200);
        h.setup(p, [0xa1, 0x21, 0, 0, 0, 0, 7, 0]);
        assert_eq!(h.queued(0x80), coding);
        h.step(p, 256, None);
        h.step(p, 1, Some(&[]));
        for n in [0, 1, 3, 63, 64] {
            let src = [n as u8; 64];
            h.step(p, 4, Some(&src[..n]));
            assert_eq!(p.read(&mut out)?, n);
            assert_eq!(out[..n], src[..n]);
            assert_eq!(p.write(&out[..n])?, n);
            assert!(matches!(p.write(&[]), Err(UsbError::WouldBlock)));
            assert_eq!(h.queued(0x82), src[..n]);
            h.step(p, 1 << 10, None);
        }
        assert!(matches!(p.write(&[0; 65]), Err(UsbError::BufferOverflow)));
        assert!(!h.step(p, wire::SUSPEND, None));
        assert!(h.seen(Command::Suspend, 0));
        assert!(matches!(p.write(&[1]), Err(UsbError::WouldBlock)));
        assert!(h.step(p, wire::RESUME, None));
        assert!(h.seen(Command::Resume, 0));
        assert!(!h.step(p, wire::RESET, None));
        assert!(h.seen(Command::Configure, 0));
        assert!(matches!(p.write(&[1]), Err(UsbError::WouldBlock)));
        Ok(())
    })
    .unwrap();
    assert!(h.seen(Command::Detach, 0));
}

#[test]
fn unsupported_requests_stall_but_next_setup_works() {
    let h = Host::default();
    with_port(&h, 0x1209, 1, |p| {
        h.step(p, wire::RESET, None);
        h.setup(p, [0x80, 6, 0, 0x7f, 0, 0, 8, 0]);
        assert!(h.seen(Command::Stall, 0));
        assert!(h.seen(Command::Stall, 0x80));
        assert_eq!(h.descriptor(p, 1).len(), 18);
        Ok(())
    })
    .unwrap();
}

#[test]
fn control_errors_fail_closed_and_drop_disconnects() {
    let h = Host::default();
    let result = with_port(&h, 0x1209, 1, |p| {
        h.0.lock().unwrap().failed = Some(Command::Poll);
        p.poll()
    });
    assert!(matches!(result, Err(UsbError::InvalidState)));
    assert!(h.seen(Command::Detach, 0));
    let other = Host::default();
    other.0.lock().unwrap().failed = Some(Command::Attach);
    assert!(matches!(
        with_port(&other, 0x1209, 1, |_| Ok(())),
        Err(UsbError::InvalidState)
    ));
    assert!(!other.seen(Command::Detach, 0));
}

#[test]
fn worker_preserves_backpressured_packet_and_can_stop() {
    let h = Host::default();
    with_port(&h, 0x1209, 1, |p| {
        h.step(p, wire::RESET, None);
        h.configure(p);
        {
            let mut s = h.0.lock().unwrap();
            s.input = Some((0x82, std::vec![1]));
            s.event = 4;
            s.out = Some((2, std::vec![5, 6, 7]));
        }
        let mut worker = Pump::default();
        assert!(worker.step(p, |e, out| {
            assert!(e.ready && e.tx_ready);
            let data = e.received.unwrap();
            out[..data.len()].copy_from_slice(data);
            Ok(Action::Send(data.len()))
        })?);
        assert!(worker.pending.is_some());
        assert_eq!(h.queued(0x82), [1]);
        assert!(worker.step(p, |e, _| {
            assert!(!e.tx_ready && e.received.is_none());
            Ok(Action::Continue)
        })?);
        assert_eq!(h.queued(0x82), [5, 6, 7]);
        let mut iterations = 0;
        let mut pauses = 0;
        p.run(
            |e, _| {
                assert!(e.ready);
                iterations += 1;
                Ok(if iterations == 1 {
                    Action::Send(0)
                } else {
                    Action::Stop
                })
            },
            || {
                pauses += 1;
                Ok(())
            },
        )?;
        assert_eq!(iterations, 2);
        assert_eq!(pauses, 1);
        assert!(h.queued(0x82).is_empty());
        Ok(())
    })
    .unwrap();
}

#[test]
fn reset_discards_pending_in_and_reports_detach_failure() {
    let h = Host::default();
    let result = with_port(&h, 0x1209, 1, |p| {
        h.step(p, wire::RESET, None);
        h.configure(p);
        let mut worker = Pump::default();
        assert!(worker.step(p, |_, _| Ok(Action::Send(1)))?);
        assert!(worker.step(p, |_, _| Ok(Action::Send(64)))?);
        assert!(worker.pending.is_some());
        h.0.lock().unwrap().event = wire::RESET;
        assert!(worker.step(p, |e, _| {
            assert!(!e.ready && !e.tx_ready);
            Ok(Action::Continue)
        })?);
        assert!(worker.pending.is_none());
        h.0.lock().unwrap().failed = Some(Command::Detach);
        Ok(())
    });
    assert!(matches!(result, Err(UsbError::InvalidState)));
}
