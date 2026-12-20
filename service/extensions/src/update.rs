//! Verify a complete, immutable update in a caller-owned staging area. This
//! module cannot write to a flash controller or change the boot selection.
use ed25519_dalek::{Signature, VerifyingKey};
pub const HEADER_BYTES: usize = 16;
pub const SIGNATURE_BYTES: usize = 64;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Size,
    Format,
    Target,
    Rollback,
    InvalidKey,
    Signature,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Candidate<'a> {
    version: u32,
    body: &'a [u8],
}
impl<'a> Candidate<'a> {
    pub fn version(&self) -> u32 {
        self.version
    }
    pub fn image(&self) -> &'a [u8] {
        self.body
    }
}

/// Format: SSU1, target id, version, body length (all little-endian u32),
/// body, Ed25519 signature over header and body. Supply the *trusted* public
/// key and last confirmed version from outside the received package.
pub fn verify<'a>(
    staged: &'a [u8],
    key: &[u8; 32],
    target: u32,
    current: u32,
    max_bytes: usize,
) -> Result<Candidate<'a>, Error> {
    if staged.len() <= HEADER_BYTES + SIGNATURE_BYTES {
        return Err(Error::Size);
    }
    let (content, sig) = staged.split_at(staged.len() - SIGNATURE_BYTES);
    if &content[..4] != b"SSU1" {
        return Err(Error::Format);
    }
    let field =
        |i: usize| u32::from_le_bytes([content[i], content[i + 1], content[i + 2], content[i + 3]]);
    let body = &content[HEADER_BYTES..];
    if body.len() > max_bytes || body.len() != field(12) as usize {
        return Err(Error::Size);
    }
    if target != field(4) {
        return Err(Error::Target);
    }
    let version = field(8);
    if version <= current {
        return Err(Error::Rollback);
    }
    let pk = VerifyingKey::from_bytes(key).map_err(|_| Error::InvalidKey)?;
    let signature = Signature::from_slice(sig).map_err(|_| Error::Signature)?;
    pk.verify_strict(content, &signature)
        .map_err(|_| Error::Signature)?;
    Ok(Candidate { version, body })
}

/// Reception errors are separate from the format and trust checks performed
/// on a completely received package.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ReceiveError {
    Size,
    Offset,
    EmptyChunk,
    Incomplete,
    Package(Error),
}

/// Sequential transport adapter for a fixed, caller-owned staging buffer.
/// No operation writes the boot slot or modifies the confirmed version.
#[must_use]
pub struct Receiver<'a> {
    packet: &'a mut [u8],
    received: usize,
}

impl<'a> Receiver<'a> {
    /// The transport supplies the length of the entire SSU1 packet, including
    /// its header and signature. A fitting length alone grants no trust.
    pub fn new(storage: &'a mut [u8], total: usize) -> Result<Self, ReceiveError> {
        if total <= HEADER_BYTES + SIGNATURE_BYTES || total > storage.len() {
            return Err(ReceiveError::Size);
        }
        Ok(Self {
            packet: &mut storage[..total],
            received: 0,
        })
    }

    /// Next expected byte offset. An invalid chunk cannot advance this cursor.
    pub fn received(&self) -> usize {
        self.received
    }

    /// The application may retry the expected chunk after a transport error.
    /// Out-of-order, overlapping, empty and oversized chunks are refused whole.
    pub fn append(&mut self, offset: usize, bytes: &[u8]) -> Result<usize, ReceiveError> {
        if offset != self.received {
            return Err(ReceiveError::Offset);
        }
        if bytes.is_empty() {
            return Err(ReceiveError::EmptyChunk);
        }
        if bytes.len() > self.packet.len() - self.received {
            return Err(ReceiveError::Size);
        }
        let next = self.received + bytes.len();
        self.packet[self.received..next].copy_from_slice(bytes);
        self.received = next;
        Ok(next)
    }

    /// Clear only the received prefix and release the buffer.
    pub fn cancel(self) {
        self.packet[..self.received].fill(0);
    }

    /// Consume the reception session. The returned view keeps the complete
    /// packet immutably borrowed while the accepted body is being used.
    pub fn finish(
        self,
        key: &[u8; 32],
        target: u32,
        current: u32,
        max_bytes: usize,
    ) -> Result<Candidate<'a>, ReceiveError> {
        if self.received != self.packet.len() {
            return Err(ReceiveError::Incomplete);
        }
        verify(self.packet, key, target, current, max_bytes).map_err(ReceiveError::Package)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ed25519_dalek::{Signer, SigningKey};
    #[test]
    fn reception_is_contiguous_and_cancellation_is_local() {
        let mut slot = [0xa5; 128];
        for n in [0, HEADER_BYTES + SIGNATURE_BYTES, 129, usize::MAX] {
            assert!(matches!(
                Receiver::new(&mut slot, n),
                Err(ReceiveError::Size)
            ));
        }
        let mut session = Receiver::new(&mut slot, 84).unwrap();
        assert_eq!(session.append(3, b"late"), Err(ReceiveError::Offset));
        assert_eq!(session.append(0, b""), Err(ReceiveError::EmptyChunk));
        assert_eq!(session.append(0, b"SSU1"), Ok(4));
        assert_eq!(session.append(0, b"SSU1"), Err(ReceiveError::Offset));
        assert_eq!(session.append(usize::MAX, b"x"), Err(ReceiveError::Offset));
        assert_eq!(session.append(4, &[0; 81]), Err(ReceiveError::Size));
        assert_eq!(session.received(), 4);
        session.cancel();
        assert_eq!(&slot[..4], &[0; 4]);
        assert_eq!(&slot[4..], &[0xa5; 124]);

        // Stale bytes in the unfilled suffix cannot complete a new session.
        let mut short = Receiver::new(&mut slot, 84).unwrap();
        short.append(0, &[1; 83]).unwrap();
        assert_eq!(
            short.finish(&[0; 32], 7, 2, 4),
            Err(ReceiveError::Incomplete)
        );
    }

    #[test]
    fn trusted_manifest_binds_target_version_and_bytes() {
        // Test-only throwaway key, never linked into firmware.
        let signing = SigningKey::from_bytes(&[0x61; 32]);
        let key = signing.verifying_key().to_bytes();
        let mut image = [0u8; 84];
        image[..4].copy_from_slice(b"SSU1");
        image[4] = 7;
        image[8] = 3;
        image[12] = 4;
        image[16..20].copy_from_slice(b"demo");
        let signature = signing.sign(&image[..20]);
        image[20..].copy_from_slice(&signature.to_bytes());
        assert_eq!(verify(&image, &key, 7, 2, 4).unwrap().image(), b"demo");
        let mut slot = [0xa5; 88];
        for chunk in [1, 7, 16, 64, image.len()] {
            let mut session = Receiver::new(&mut slot, image.len()).unwrap();
            for part in image.chunks(chunk) {
                session.append(session.received(), part).unwrap();
            }
            assert_eq!(session.append(image.len(), b"x"), Err(ReceiveError::Size));
            let verified = session.finish(&key, 7, 2, 4).unwrap();
            assert_eq!(verified.version(), 3);
            assert_eq!(verified.image(), b"demo");
            assert_eq!(&slot[84..], &[0xa5; 4]);
        }
        let mut stale = Receiver::new(&mut slot, image.len()).unwrap();
        stale.append(0, &image).unwrap();
        assert_eq!(
            stale.finish(&key, 7, 3, 4),
            Err(ReceiveError::Package(Error::Rollback))
        );
        assert_eq!(verify(&image, &key, 8, 2, 4), Err(Error::Target));
        assert_eq!(verify(&image, &key, 7, 3, 4), Err(Error::Rollback));
        assert_eq!(verify(&image, &key, 7, 1, 3), Err(Error::Size));
        for n in 0..image.len() {
            assert!(verify(&image[..n], &key, 7, 1, 4).is_err());
        }
        for i in [8, 16, 83] {
            let mut corrupt = image;
            corrupt[i] ^= 1;
            assert_eq!(verify(&corrupt, &key, 7, 1, 4), Err(Error::Signature));
        }
    }
}
