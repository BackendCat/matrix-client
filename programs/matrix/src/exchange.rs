//! One request and its answer over a connection of its own.

use coilson::Json;
use matrix_http::{Address, Method, address, answer, request};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::time::Duration;

/// More than the server's own patience, in seconds.
const GRACE: u64 = 30;
/// No answer may be larger.
const MOST_BYTES: u64 = 256 << 20;

pub struct Server {
    address: Address,
}

pub struct Reply {
    pub status: u16,
    pub json: Json,
}

impl Server {
    pub fn new(text: &str) -> Result<Server, String> {
        let address = address(text)
            .ok_or_else(|| format!("{text} is no address: it has to be https://NAME, or http:// for this computer only"))?;
        if address.is_secure {
            return Err("this program has no TLS yet: reach the server through a proxy on this computer, by http://127.0.0.1:PORT".to_string());
        }
        Ok(Server { address })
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
        let received = self.exchange(&bytes, wait).map_err(|error| format!("the server can't be reached: {error}"))?;
        let answer = answer(&received).ok_or_else(|| "the server's answer was cut off, or is no HTTP".to_string())?;
        // A proxy may answer with a page. The status then says enough.
        let json = match coilson::read(&answer.body) {
            Some(json) => json,
            None if answer.status == 200 => return Err("the server's answer is no JSON".to_string()),
            None => Json::Null,
        };
        Ok(Reply { status: answer.status, json })
    }

    fn exchange(&self, bytes: &[u8], wait: u64) -> std::io::Result<Vec<u8>> {
        // Not looked up: who controls the names could otherwise lead the password away.
        let host = match self.address.host.as_str() {
            "[::1]" => "[::1]",
            _ => "127.0.0.1",
        };
        let mut stream = TcpStream::connect(format!("{host}:{}", self.address.port))?;
        let limit = Some(Duration::from_secs(wait / 1000 + GRACE));
        stream.set_read_timeout(limit)?;
        stream.set_write_timeout(limit)?;
        stream.write_all(bytes)?;
        let mut received = Vec::new();
        stream.take(MOST_BYTES).read_to_end(&mut received)?;
        Ok(received)
    }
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
