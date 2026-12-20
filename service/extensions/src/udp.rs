//! An application-bound IPv4/UDP endpoint. The caller supplies complete IP
//! datagrams and owns the transport, all packet memory and polling policy.
use smoltcp::phy::ChecksumCapabilities;
use smoltcp::wire::{IpProtocol, Ipv4Address, Ipv4Packet, Ipv4Repr, UdpPacket, UdpRepr};

pub const MAX_PAYLOAD: usize = 512;
pub const MAX_DATAGRAM: usize = MAX_PAYLOAD + 28;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Length,
    Address,
    Header,
    Protocol,
    Port,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Endpoint {
    local: Ipv4Address,
    remote: Ipv4Address,
    port: u16,
    peer: u16,
}
impl Endpoint {
    pub fn new(local: [u8; 4], port: u16, remote: [u8; 4], peer: u16) -> Result<Self, Error> {
        if peer == 0 || port == 0 {
            return Err(Error::Port);
        }
        let local = Ipv4Address::from(local);
        let remote = Ipv4Address::from(remote);
        if [local, remote]
            .iter()
            .any(|a| a.is_unspecified() || a.is_multicast() || a.is_broadcast())
        {
            return Err(Error::Address);
        }
        Ok(Self {
            local,
            remote,
            port,
            peer,
        })
    }
    pub fn send(&self, body: &[u8], out: &mut [u8]) -> Result<usize, Error> {
        if body.len() > MAX_PAYLOAD || out.len() < 28 + body.len() {
            return Err(Error::Length);
        }
        let size = 28 + body.len();
        let caps = ChecksumCapabilities::default();
        let ip = Ipv4Repr {
            src_addr: self.local,
            dst_addr: self.remote,
            next_header: IpProtocol::Udp,
            payload_len: 8 + body.len(),
            hop_limit: 64,
        };
        let mut packet = Ipv4Packet::new_unchecked(&mut out[..size]);
        ip.emit(&mut packet, &caps);
        let mut datagram = UdpPacket::new_unchecked(packet.payload_mut());
        UdpRepr {
            src_port: self.port,
            dst_port: self.peer,
        }
        .emit(
            &mut datagram,
            &self.local.into(),
            &self.remote.into(),
            body.len(),
            |x| x.copy_from_slice(body),
            &caps,
        );
        Ok(size)
    }
    fn check_peer(&self, hdr: &Ipv4Repr) -> Result<(), Error> {
        if hdr.src_addr != self.remote || hdr.dst_addr != self.local {
            return Err(Error::Address);
        }
        if hdr.hop_limit == 0 || hdr.next_header != IpProtocol::Udp {
            return Err(Error::Protocol);
        }
        Ok(())
    }

    pub fn receive<'a>(&self, input: &'a [u8]) -> Result<&'a [u8], Error> {
        if !(28..=MAX_DATAGRAM).contains(&input.len()) {
            return Err(Error::Length);
        }
        let caps = ChecksumCapabilities::default();
        let ip = Ipv4Packet::new_checked(input).map_err(|_| Error::Header)?;
        if ip.header_len() != 20 || ip.total_len() as usize != input.len() {
            return Err(Error::Length);
        }
        let hdr = Ipv4Repr::parse(&ip, &caps).map_err(|_| Error::Header)?;
        self.check_peer(&hdr)?;
        let udp = UdpPacket::new_checked(ip.payload()).map_err(|_| Error::Header)?;
        if udp.len() as usize != hdr.payload_len || udp.checksum() == 0 {
            return Err(Error::Header);
        }
        let ports = UdpRepr::parse(&udp, &self.remote.into(), &self.local.into(), &caps)
            .map_err(|_| Error::Header)?;
        if ports.src_port != self.peer || ports.dst_port != self.port {
            return Err(Error::Port);
        }
        Ok(udp.payload())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn datagrams_require_peer_checksums_length_and_port() {
        let a = [192, 0, 2, 1];
        let b = [192, 0, 2, 2];
        let tx = Endpoint::new(a, 9001, b, 9002).unwrap();
        let rx = Endpoint::new(b, 9002, a, 9001).unwrap();
        let other = Endpoint::new(b, 9003, a, 9001).unwrap();
        let mut buf = [0; MAX_DATAGRAM];
        for n in 0..=MAX_PAYLOAD {
            let bytes = [42u8; MAX_PAYLOAD];
            let size = tx.send(&bytes[..n], &mut buf).unwrap();
            assert_eq!(rx.receive(&buf[..size]), Ok(&bytes[..n]));
            assert_eq!(other.receive(&buf[..size]), Err(Error::Port));
            assert!(rx.receive(&buf[..size - 1]).is_err());
            buf[size - 1] ^= 1;
            assert!(rx.receive(&buf[..size]).is_err());
        }
        assert_eq!(tx.send(&[0; MAX_PAYLOAD + 1], &mut buf), Err(Error::Length));
        assert_eq!(tx.send(&[1], &mut buf[..28]), Err(Error::Length));
    }
}
