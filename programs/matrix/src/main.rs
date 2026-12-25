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
use matrix_client::{Allowed, Client, Next, NotTaken, Request, Room, Shown, login_request};
use olm::Account;
use password::password;
use shown::{draft_line, lines, room_line, title};
use std::env;
use std::io::{self, Read, Write};
use std::process::ExitCode;
use std::thread::sleep;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// How long the server may hold back its answer while nothing happens, in milliseconds.
const PATIENCE: u64 = 30_000;
/// How long `listen` waits after the network failed.
const PAUSE_SECONDS: u64 = 5;
/// So often the same request goes out, if the server says each time that there were too many. It may ask for a minute in between.
const TRIES: u32 = 10;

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
            session.save()
        }
        Task::Send { room, allowed } => {
            let mut text = String::new();
            io::stdin().read_to_string(&mut text).map_err(|error| format!("the message can't be read: {error}"))?;
            let text = text.trim_end_matches('\n');
            if text.is_empty() {
                return Err("the message is empty".to_string());
            }
            let mut session = Session::open()?;
            session.sync(0)?;
            let room = session.find(&room)?;
            session.send(&room, text, allowed)
        }
        Task::Listen => listen(),
        Task::Waiting => {
            let session = Session::open()?;
            let rows: Vec<String> = session.client.drafts().iter().enumerate().map(|(at, draft)| draft_line(at + 1, draft)).collect();
            print(&rows)
        }
        Task::Drop { number } => {
            let mut session = Session::open()?;
            if number == 0 || !session.client.give_up(number - 1) {
                return Err(format!("no message {number} waits: `matrix waiting` lists them"));
            }
            session.save()
        }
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
    let mut session = Session { folder, server, client, sent: Vec::new() };
    session.settle()?;
    session.catch_up()?;
    let key = matrix_encoding::to_base64(&session.client.signing_key());
    let (user, device) = (shown::safe(session.client.user()), shown::safe(session.client.device()));
    print(&[format!("logged in as {user}, device {device}, key {key}")])
}

fn listen() -> Result<(), String> {
    let mut session = Session::open()?;
    // What was left over does not wait for news.
    let mut wait = 0;
    loop {
        match session.sync(wait) {
            Ok(()) => {
                session.settle()?;
                // What is shown is not saved yet. If the program dies in between, the next one shows it again.
                print_messages(&session.client.news())?;
                session.save()?;
                wait = PATIENCE;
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
    /// The transactions of the messages that the server took in this call.
    sent: Vec<String>,
}

impl Session {
    fn open() -> Result<Session, String> {
        let folder = Folder::open()?;
        let bytes = folder.read()?.ok_or_else(|| "log in first: matrix login SERVER USER".to_string())?;
        let client = Client::restore(&bytes).ok_or_else(|| format!("the file in {} is damaged", folder.name()))?;
        let server = Server::new(client.server())?;
        Ok(Session { folder, server, client, sent: Vec::new() })
    }

    /// Does what the library asks for, until it has nothing more: it is saved before anything goes out. An error is one of this computer. What the server
    /// refuses, or a broken connection, is only told, since it is no reason not to show what the server did say.
    fn settle(&mut self) -> Result<(), String> {
        loop {
            match self.next()? {
                Next::Save(bytes) => self.write(&bytes)?,
                Next::Ask(request) => {
                    let reply = match self.reply(&request) {
                        Ok(reply) => reply,
                        Err(message) => {
                            say(&message);
                            return Ok(());
                        }
                    };
                    let is_refused = self.client.answered(&request, reply.status, &reply.json).is_err();
                    self.warn();
                    if is_refused {
                        say(&refusal(&reply));
                    }
                    match request {
                        // Nothing works before the server has the keys of this device.
                        Request::Upload { .. } if is_refused => return self.save(),
                        Request::Say { transaction, .. } if !is_refused => self.sent.push(transaction),
                        _ => {}
                    }
                }
                Next::Nothing => return Ok(()),
            }
        }
    }

    fn next(&mut self) -> Result<Next, String> {
        self.client.next(now()?).map_err(|_| no_randomness())
    }

    fn write(&mut self, bytes: &[u8]) -> Result<(), String> {
        self.folder.write(bytes)?;
        self.client.saved();
        Ok(())
    }

    /// For the end of a call, after a change that needs no request.
    fn save(&mut self) -> Result<(), String> {
        match self.next()? {
            Next::Save(bytes) => self.write(&bytes),
            Next::Ask(_) | Next::Nothing => Ok(()),
        }
    }

    /// Before the next request, which may never be answered.
    fn warn(&mut self) {
        for warning in self.client.take_warnings() {
            say(&shown::safe(&warning));
        }
    }

    /// First what is new, and then what was left over: somebody may have left the room since, or the room may be encrypted now.
    fn catch_up(&mut self) -> Result<(), String> {
        self.sync(0)?;
        self.settle()?;
        // Nobody asked to see these. `read` shows them from the history.
        self.client.news();
        if !self.client.drafts().is_empty() {
            say(&self.about_waiting());
        }
        self.save()
    }

    fn send(&mut self, room: &str, text: &str, allowed: Allowed) -> Result<(), String> {
        let transaction = self.client.say(room, text, allowed).map_err(|reason| match reason {
            NotTaken::UnknownRoom => "there is no such room".to_string(),
            NotTaken::NoRandomness => no_randomness(),
            NotTaken::NotEncrypted => {
                let room = shown::safe(room);
                format!("{room} is not encrypted, so its server would read the message. If that is right: matrix send --not-encrypted '{room}'")
            }
        })?;
        self.settle()?;
        self.client.news();
        self.save()?;
        if self.sent.contains(&transaction) {
            return print(&[format!("sent to {}", shown::safe(room))]);
        }
        if self.client.drafts().iter().any(|draft| draft.transaction == transaction) {
            return Err(self.about_waiting());
        }
        Err("the message is not sent, and it is given up".to_string())
    }

    fn about_waiting(&self) -> String {
        let count = self.client.drafts().len();
        let messages = if count == 1 { "1 message is".to_string() } else { format!("{count} messages are") };
        format!(
            "{messages} not sent yet. Each later call tries again: `matrix waiting` shows what waits, and `matrix drop NUMBER` gives it up. \
             A message that nobody else can read yet goes out only with `matrix send --anyway`"
        )
    }

    fn sync(&mut self, wait: u64) -> Result<(), Trouble> {
        let reply = self.reply(&self.client.sync_request(wait)).map_err(Trouble::Network)?;
        if reply.status >= 500 {
            return Err(Trouble::Network(refusal(&reply)));
        }
        if reply.status != 200 {
            return Err(Trouble::Refused(refusal(&reply)));
        }
        self.client.synced(&reply.json).map_err(|_| Trouble::Refused(no_answer()))?;
        self.warn();
        Ok(())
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
        for _ in 0..TRIES {
            let reply = self.server.send(request.method(), &request.target(), Some(token), request.body().as_ref(), wait)?;
            match delay_of(&reply) {
                Some(delay) => sleep(delay),
                None => return Ok(reply),
            }
        }
        Err("the server says again and again that there are too many requests".to_string())
    }

    /// The id of a room by its id, its alias or its name. All of them are the server's word, but the id is what the messages of a room and its
    /// encryption are tied to. So a text that is written like an id or an alias is never taken for a name.
    fn find(&self, wanted: &str) -> Result<String, String> {
        let is_wanted = |room: &Room| match wanted.chars().next() {
            Some('!') => room.id == wanted,
            Some('#') => room.alias.as_deref() == Some(wanted),
            _ => title(room, &self.client) == wanted,
        };
        let found: Vec<&Room> = self.client.rooms().iter().filter(|room| is_wanted(room)).collect();
        match found.as_slice() {
            [room] => Ok(room.id.clone()),
            [] => Err(format!("you are in no room {wanted}: `matrix rooms` lists them")),
            _ => Err(format!("more than one room is called {wanted}: use its id")),
        }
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
