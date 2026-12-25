//! The exchange over TLS 1.3. Every check is made in `curdle_tls13` and `curdle_x509`: this part gives them the bytes, the clock and the
//! certificates that this computer trusts.

use crate::exchange::{Connection, trouble};
use curdle_tls13::{AppRecord, ClientHandshake, HandshakeStep, TlsError, TlsSession, record_fragment_len};
use curdle_x509::{ParsedCert, X509Error, parse_ca_bundle};
use randomness::random_key;
use std::env;
use std::fs;
use std::io::{ErrorKind, Read, Write};

const HEADER: usize = 5;

/// Where systems keep the certificates of the authorities that they trust.
const PLACES: [&str; 4] = [
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
];

pub struct Authorities(Vec<ParsedCert>);

impl Authorities {
    /// Those in the file `$SSL_CERT_FILE` and no others, or else the system's.
    pub fn open() -> Result<Authorities, String> {
        if let Some(path) = env::var_os("SSL_CERT_FILE") {
            let bytes = fs::read(&path).map_err(|error| format!("the file SSL_CERT_FILE can't be read: {error}"))?;
            return Authorities::read(&bytes);
        }
        for place in PLACES {
            if let Ok(bytes) = fs::read(place) {
                return Authorities::read(&bytes);
            }
        }
        Err("this computer has no list of trusted certificates: name one in SSL_CERT_FILE".to_string())
    }

    fn read(bytes: &[u8]) -> Result<Authorities, String> {
        match parse_ca_bundle(bytes) {
            Ok(certificates) => Ok(Authorities(certificates)),
            Err(_) => Err("the list of trusted certificates is damaged, or empty".to_string()),
        }
    }
}

/// Sends the request once the server has proved who it is, and reads until it closes the connection or `most` bytes came.
pub fn exchange(stream: &mut Connection, host: &str, authorities: &Authorities, seconds: u64, request: &[u8], most: usize) -> Result<Vec<u8>, String> {
    let (last_flight, mut session) = shake_hands(stream, host, authorities, seconds)?;
    let mut sent = last_flight;
    sent.extend_from_slice(&session.seal_app_data(request).map_err(told)?);
    stream.write_all(&sent).map_err(broken)?;

    let mut received = Vec::new();
    // An end without the server's word for it may be an attacker's cut. The answer then misses bytes that its length or its JSON needs.
    while let Some((header, fragment)) = record(stream)? {
        match session.open_app_record(&header, &fragment).map_err(told)? {
            AppRecord::Data(bytes) => received.extend_from_slice(&bytes),
            AppRecord::KeyUpdateReply(reply) => stream.write_all(&reply).map_err(broken)?,
            AppRecord::Ignored => {}
            AppRecord::CloseNotify => break,
        }
        if received.len() > most {
            return Err("the server's answer is too long".to_string());
        }
    }
    Ok(received)
}

/// Gives what the server still waits for, and the session.
fn shake_hands(stream: &mut Connection, host: &str, authorities: &Authorities, seconds: u64) -> Result<(Vec<u8>, TlsSession), String> {
    let fresh = || random_key().map_err(|_| crate::no_randomness());
    let checks_nothing = false;
    let (hello, mut handshake) =
        ClientHandshake::start(&fresh()?, &fresh()?, &fresh()?, host.as_bytes(), checks_nothing, seconds).map_err(told)?;
    stream.write_all(&hello).map_err(broken)?;
    while let Some((header, fragment)) = record(stream)? {
        match handshake.process_server_record(&header, &fragment, &authorities.0).map_err(told)? {
            HandshakeStep::NeedMore => {}
            HandshakeStep::Finished { client_flight, session } => return Ok((client_flight, session)),
        }
    }
    Err("the server closed the connection before it proved who it is".to_string())
}

/// `None` if the connection ends in front of a record.
fn record(stream: &mut Connection) -> Result<Option<([u8; HEADER], Vec<u8>)>, String> {
    let mut header = [0; HEADER];
    match stream.read_exact(&mut header) {
        Err(error) if error.kind() == ErrorKind::UnexpectedEof => return Ok(None),
        done => done.map_err(broken)?,
    }
    let mut fragment = vec![0; record_fragment_len(&header).map_err(told)?];
    stream.read_exact(&mut fragment).map_err(broken)?;
    Ok(Some((header, fragment)))
}

fn broken(error: std::io::Error) -> String {
    format!("the connection broke: {}", trouble(&error))
}

fn told(error: TlsError) -> String {
    let reason = match error {
        TlsError::CertVerifyFailed(X509Error::HostnameMismatch) => "its certificate is for another name",
        TlsError::CertVerifyFailed(X509Error::CertificateExpired) => "its certificate is not valid today",
        TlsError::CertVerifyFailed(X509Error::UntrustedIssuer) => "nobody whom this computer trusts has signed its certificate",
        TlsError::CertVerifyFailed(_) => "its certificate can't be accepted",
        TlsError::BadCertificateVerify | TlsError::BadFinishedMac => "it does not have the key of its certificate",
        TlsError::AlertReceived(_)
        | TlsError::HelloRetryUnsupported
        | TlsError::UnsupportedVersion
        | TlsError::UnsupportedCipherSuite
        | TlsError::UnsupportedKeyShare => "it does not offer TLS 1.3 with ChaCha20-Poly1305 and X25519, the only kind that this program has",
        _ => "it breaks the rules of TLS, or somebody changed its bytes",
    };
    format!("the connection to the server is not safe: {reason}")
}
