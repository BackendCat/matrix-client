//! A Matrix client for the terminal. The library decides, and this program does what it says: it owns the sockets, the files and the clock.

mod arguments;
mod exchange;
mod folder;
mod password;
mod shown;
mod tls;

use arguments::{Task, USAGE, task};
use coilson::Json;
use exchange::{Reply, Server, delay_of};
use folder::Folder;
use matrix_client::{Client, Next, Request, Shown, login_request};
use olm::Account;
use password::password;
use shown::{lines, room_line, title};
use std::env;
use std::io::{self, Read, Write};
use std::process::ExitCode;
use std::thread::sleep;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// How long the server may hold back its answer while nothing happens, in milliseconds.
const PATIENCE: u64 = 30_000;
/// How long `listen` waits after the network failed.
const PAUSE_SECONDS: u64 = 5;

fn main() -> ExitCode {
    let done = match task(env::args().skip(1).collect()) {
        Some(task) => run(task),
        None => Err(USAGE.to_string()),
    };
    match done {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            say(&message);
            ExitCode::FAILURE
        }
    }
}

/// To the standard error. If nobody reads that, there is nobody to tell.
fn say(message: &str) {
    let _ = writeln!(io::stderr(), "{message}");
}

fn run(task: Task) -> Result<(), String> {
    match task {
        Task::Help => print(&[USAGE.to_string()]),
        Task::Login { server, user } => log_in(&server, &user),
        Task::Rooms => {
            let mut session = Session::open()?;
            session.catch_up()?;
            let client = &session.client;
            let rows: Vec<String> = client.rooms().iter().map(|room| room_line(room, client)).collect();
            print(&rows)
        }
        Task::Read { room, count } => {
            let mut session = Session::open()?;
            session.catch_up()?;
            let room = session.find(&room)?;
            let answer = session.ask(&session.client.history_request(&room, count))?;
            let messages = session.client.history(&room, &answer).map_err(|_| no_answer())?;
            print_messages(&messages)?;
            session.settle()
        }
        Task::Send { room } => {
            let mut text = String::new();
            io::stdin().read_to_string(&mut text).map_err(|error| format!("the message can't be read: {error}"))?;
            let text = text.trim_end_matches('\n');
            if text.is_empty() {
                return Err("the message is empty".to_string());
            }
            let mut session = Session::open()?;
            session.catch_up()?;
            let room = session.find(&room)?;
            session.client.say(&room, text).map_err(|_| "there is no such room".to_string())?;
            session.settle()
        }
        Task::Listen => listen(),
    }
}

fn log_in(address: &str, user: &str) -> Result<(), String> {
    let server = Server::new(address)?;
    let folder = Folder::open()?;
    if folder.read()?.is_some() {
        return Err(format!("there is a login already, in {}", folder.name()));
    }
    let account = Account::new().map_err(|_| no_randomness())?;
    let body = login_request(user, &password()?, "matrix-client");
    let reply = server.ask("/_matrix/client/v3/login", None, Some(&body), 0)?;
    if reply.status != 200 {
        return Err(refusal(&reply));
    }
    let client = Client::new(address, &reply.json, account).ok_or_else(no_answer)?;
    let mut session = Session { folder, server, client };
    session.settle()?;
    session.catch_up()?;
    let key = matrix_encoding::to_base64(&session.client.signing_key());
    print(&[format!("logged in as {}, device {}, key {key}", session.client.user(), session.client.device())])
}

fn listen() -> Result<(), String> {
    let mut session = Session::open()?;
    session.settle()?;
    loop {
        // What the program shows it has not saved yet. If it dies in between, the next one shows it again.
        match session.sync(PATIENCE) {
            Ok(messages) => {
                print_messages(&messages)?;
                session.settle()?;
            }
            Err(Trouble::Network(message)) => {
                say(&message);
                sleep(Duration::from_secs(PAUSE_SECONDS));
            }
            Err(Trouble::Refused(message)) => return Err(message),
        }
    }
}

enum Trouble {
    /// It may work the next time.
    Network(String),
    Refused(String),
}

impl From<Trouble> for String {
    fn from(trouble: Trouble) -> String {
        match trouble {
            Trouble::Network(message) | Trouble::Refused(message) => message,
        }
    }
}

struct Session {
    folder: Folder,
    server: Server,
    client: Client,
}

impl Session {
    fn open() -> Result<Session, String> {
        let folder = Folder::open()?;
        let bytes = folder.read()?.ok_or_else(|| "log in first: matrix login SERVER USER".to_string())?;
        let client = Client::restore(&bytes).ok_or_else(|| format!("the file in {} is damaged", folder.name()))?;
        let server = Server::new(client.server())?;
        Ok(Session { folder, server, client })
    }

    /// Does what the library asks for, until it has nothing more: it is saved before anything goes out. After a refusal it asks for nothing more, but
    /// still saves, since the library may have given up a message that would be refused every time.
    fn settle(&mut self) -> Result<(), String> {
        let mut refused = None;
        loop {
            match self.client.next(now()?).map_err(|_| no_randomness())? {
                Next::Save(bytes) => {
                    self.folder.write(&bytes)?;
                    self.client.saved();
                }
                Next::Ask(request) if refused.is_none() => {
                    let reply = self.reply(&request)?;
                    if self.client.answered(&request, reply.status, &reply.json).is_err() {
                        refused = Some(refusal(&reply));
                    }
                }
                Next::Ask(_) | Next::Nothing => break,
            }
        }
        for warning in self.client.take_warnings() {
            say(&shown::safe(&warning));
        }
        refused.map_or(Ok(()), Err)
    }

    fn catch_up(&mut self) -> Result<(), String> {
        self.settle()?;
        self.sync(0)?;
        self.settle()
    }

    fn sync(&mut self, wait: u64) -> Result<Vec<Shown>, Trouble> {
        let reply = self.reply(&self.client.sync_request(wait)).map_err(Trouble::Network)?;
        if reply.status >= 500 {
            return Err(Trouble::Network(refusal(&reply)));
        }
        if reply.status != 200 {
            return Err(Trouble::Refused(refusal(&reply)));
        }
        self.client.synced(&reply.json).map_err(|_| Trouble::Refused(no_answer()))
    }

    fn ask(&self, request: &Request) -> Result<Json, String> {
        let reply = self.reply(request)?;
        if reply.status == 200 { Ok(reply.json) } else { Err(refusal(&reply)) }
    }

    /// Asks again if the server says that it was too soon.
    fn reply(&self, request: &Request) -> Result<Reply, String> {
        let wait = match request {
            Request::Sync { wait, .. } => *wait,
            _ => 0,
        };
        let token = self.client.token();
        loop {
            let reply = self.server.send(request.method(), &request.target(), Some(token), request.body().as_ref(), wait)?;
            match delay_of(&reply) {
                Some(delay) => sleep(delay),
                None => return Ok(reply),
            }
        }
    }

    /// A room by its id, its alias or its name.
    fn find(&self, wanted: &str) -> Result<String, String> {
        let mut found = None;
        for room in self.client.rooms() {
            if room.id == wanted || room.alias.as_deref() == Some(wanted) {
                return Ok(room.id.clone());
            }
            if title(room, &self.client) == wanted {
                if found.is_some() {
                    return Err(format!("more than one room is called {wanted}: use its id"));
                }
                found = Some(room.id.clone());
            }
        }
        found.ok_or_else(|| format!("you are in no room {wanted}: `matrix rooms` lists them"))
    }
}

fn print_messages(messages: &[Shown]) -> Result<(), String> {
    let mut rows = Vec::new();
    for message in messages {
        rows.extend(lines(message));
    }
    print(&rows)
}

fn print(rows: &[String]) -> Result<(), String> {
    let mut output = io::stdout().lock();
    for row in rows {
        writeln!(output, "{row}").map_err(|error| format!("the output can't be written: {error}"))?;
    }
    output.flush().map_err(|error| format!("the output can't be written: {error}"))
}

/// In milliseconds since 1970.
fn now() -> Result<u64, String> {
    let time = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|_| "the clock stands before 1970".to_string())?;
    u64::try_from(time.as_millis()).map_err(|_| "the clock is wrong".to_string())
}

fn refusal(reply: &Reply) -> String {
    let part = |name: &str| match reply.json.get(name) {
        Some(Json::String(text)) => shown::safe(text),
        _ => String::new(),
    };
    format!("the server refuses: {} {} {}", reply.status, part("errcode"), part("error"))
}

fn no_answer() -> String {
    "the server's answer is none that the specification allows".to_string()
}

fn no_randomness() -> String {
    "the system gives no random bytes".to_string()
}
