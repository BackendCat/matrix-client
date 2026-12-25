//! One request and its answer over a connection of its own.

use crate::tls::{self, Authorities};
use coilson::Json;
use matrix_http::{Address, Method, address, answer, request};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::time::Duration;

/// More than the server's own patience, in seconds.
const GRACE: u64 = 30;
/// No answer may be larger.
const MOST_BYTES: usize = 256 << 20;

pub struct Server {
    address: Address,
    /// For `https://` only.
    authorities: Option<Authorities>,
}

pub struct Reply {
    pub status: u16,
    pub json: Json,
}

impl Server {
    pub fn new(text: &str) -> Result<Server, String> {
        let address = address(text)
            .ok_or_else(|| format!("{text} is no address: it has to be https://NAME, or http:// for this computer only"))?;
        let authorities = if address.is_secure { Some(Authorities::open()?) } else { None };
        Ok(Server { address, authorities })
    }

    /// `POST`, with a body.
    pub fn ask(&self, target: &str, token: Option<&str>, body: Option<&Json>, wait: u64) -> Result<Reply, String> {
        self.send(Method::Post, target, token, body, wait)
    }

    /// `wait` is how many milliseconds the server may take on purpose.
    pub fn send(&self, method: Method, target: &str, token: Option<&str>, body: Option<&Json>, wait: u64) -> Result<Reply, String> {
        let body = match body {
            Some(json) => coilson::write(json),
            None => Vec::new(),
        };
        let bytes = request(method, target, &self.address.authority(), token, &body)
            .ok_or_else(|| "the request can't be written as HTTP".to_string())?;
        let received = self.exchange(&bytes, wait)?;
        let answer = answer(&received).ok_or_else(|| "the server's answer was cut off, or is no HTTP".to_string())?;
        // A proxy may answer with a page. The status then says enough.
        let json = match coilson::read(&answer.body) {
            Some(json) => json,
            None if answer.status == 200 => return Err("the server's answer is no JSON".to_string()),
            None => Json::Null,
        };
        Ok(Reply { status: answer.status, json })
    }

    fn exchange(&self, bytes: &[u8], wait: u64) -> Result<Vec<u8>, String> {
        let mut stream = self.connected(wait).map_err(unreachable)?;
        if let Some(authorities) = &self.authorities {
            return tls::exchange(&mut stream, &self.address.host, authorities, crate::now()? / 1000, bytes, MOST_BYTES);
        }
        stream.write_all(bytes).map_err(unreachable)?;
        let mut received = Vec::new();
        stream.take(MOST_BYTES as u64).read_to_end(&mut received).map_err(unreachable)?;
        Ok(received)
    }

    fn connected(&self, wait: u64) -> std::io::Result<TcpStream> {
        let host = match self.address.host.as_str() {
            host if self.address.is_secure => host,
            "[::1]" => "[::1]",
            // Not looked up: without TLS, who controls the names could lead the password away.
            _ => "127.0.0.1",
        };
        let stream = TcpStream::connect(format!("{host}:{}", self.address.port))?;
        let limit = Some(Duration::from_secs(wait / 1000 + GRACE));
        stream.set_read_timeout(limit)?;
        stream.set_write_timeout(limit)?;
        Ok(stream)
    }
}

fn unreachable(error: std::io::Error) -> String {
    format!("the server can't be reached: {error}")
}

/// How long to wait before the same request, if the server says that there were too many.
pub fn delay_of(reply: &Reply) -> Option<Duration> {
    if reply.status != 429 {
        return None;
    }
    let milliseconds = match reply.json.get("retry_after_ms") {
        Some(Json::Number(number)) => number.as_u64().unwrap_or(1000),
        _ => 1000,
    };
    Some(Duration::from_millis(milliseconds.clamp(100, 60_000)))
}
