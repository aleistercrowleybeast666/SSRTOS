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

#[cfg(test)]
mod tests {
    use super::*;
    use ed25519_dalek::{Signer, SigningKey};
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
