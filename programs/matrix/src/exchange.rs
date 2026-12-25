//! One request and its answer over a connection of its own.

use crate::tls::{self, Authorities};
use coilson::Json;
use matrix_client::read_answer;
use matrix_http::{Address, Method, address, answer, request};
use std::io::{self, ErrorKind, Read, Write};
use std::net::TcpStream;
use std::time::{Duration, Instant};

/// More than the server's own patience, in seconds.
const GRACE: u64 = 30;
/// Once connected, a whole exchange may not take longer, in seconds, however the server spreads its bytes: another call could never begin.
const MOST_SECONDS: u64 = 300;
/// No answer may be larger. A first sync tells of everybody in every room, in 350 to 600 bytes each. As a tree it takes 10 times its size in memory, and 80
/// times if somebody chose it for that.
const MOST_BYTES: usize = 64 << 20;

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
        let json = match read_answer(&answer.body) {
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
        stream.take(MOST_BYTES as u64 + 1).read_to_end(&mut received).map_err(unreachable)?;
        if received.len() > MOST_BYTES { Err(too_large()) } else { Ok(received) }
    }

    fn connected(&self, wait: u64) -> io::Result<Connection> {
        let host = match self.address.host.as_str() {
            host if self.address.is_secure => host,
            "[::1]" => "[::1]",
            // Not looked up: without TLS, who controls the names could lead the password away.
            _ => "127.0.0.1",
        };
        let stream = TcpStream::connect(format!("{host}:{}", self.address.port))?;
        Ok(Connection { stream, pause: Duration::from_secs(wait / 1000 + GRACE), end: Instant::now() + Duration::from_secs(MOST_SECONDS) })
    }
}

/// A connection that ends when a pause or the whole exchange takes too long.
pub struct Connection {
    stream: TcpStream,
    pause: Duration,
    end: Instant,
}

impl Connection {
    fn limit(&self) -> io::Result<Option<Duration>> {
        let left = self.end.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return Err(io::Error::from(ErrorKind::TimedOut));
        }
        Ok(Some(left.min(self.pause)))
    }
}

impl Read for Connection {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        self.stream.set_read_timeout(self.limit()?)?;
        self.stream.read(buffer)
    }
}

impl Write for Connection {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.stream.set_write_timeout(self.limit()?)?;
        self.stream.write(bytes)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.stream.flush()
    }
}

pub fn too_large() -> String {
    format!("the server's answer is larger than {} MB", MOST_BYTES >> 20)
}

fn unreachable(error: io::Error) -> String {
    format!("the server can't be reached: {}", trouble(&error))
}

/// A connection whose time is over says so in a way that nobody understands.
pub fn trouble(error: &io::Error) -> String {
    match error.kind() {
        ErrorKind::WouldBlock | ErrorKind::TimedOut => "it takes too long to answer".to_string(),
        _ => error.to_string(),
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
