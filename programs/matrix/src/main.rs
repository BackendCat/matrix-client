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
use matrix_client::{Client, Draft, Next, NotTaken, Request, Room, Shown, Stage, login_request};
use olm::Account;
use password::password;
use shown::{cited, draft_line, hindrance, lines, name, pasteable, quoted, room_line, title};
use std::collections::HashMap;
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
/// So many events `read` asks for at least: many are no messages.
const EVENTS: usize = 50;
/// So many pages `read` looks through for messages.
const PAGES: usize = 20;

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
            let messages = session.last_messages(&room, count)?;
            session.show(&messages)
        }
        Task::Send { room, may_be_plain } => {
            let mut text = String::new();
            io::stdin().read_to_string(&mut text).map_err(|error| format!("the message can't be read: {error}"))?;
            let text = text.trim_end_matches('\n');
            if text.is_empty() {
                return Err("the message is empty".to_string());
            }
            Session::open()?.send(&room, text, may_be_plain)
        }
        Task::Listen => listen(),
        Task::Waiting => {
            let session = Session::open()?;
            let mut rows = Vec::new();
            for draft in session.client.drafts() {
                rows.push(draft_line(draft));
                rows.extend(hindrance(draft).map(|why| format!("    {why}")));
            }
            print(&rows)
        }
        Task::Text { name } => print(&[Session::open()?.draft(&name)?.text.clone()]),
        Task::Retry { name, anyway } => {
            let mut session = Session::open()?;
            let draft = session.draft(&name)?;
            let (transaction, room) = (draft.transaction.clone(), draft.room.clone());
            session.client.retry(&transaction, anyway);
            session.told.remove(&transaction);
            // After the word of the person, who was told only of what spoke against it until now.
            let reached = session.sync(0);
            session.finish(&transaction, &room, reached)
        }
        Task::Drop { name } => Session::open()?.drop(&name),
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
    let mut session = Session::new(folder, server, client);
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
                let news = session.client.news();
                session.show(&news)?;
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
    /// The transaction of the message that this call is about, if there is one.
    own: String,
    /// Whether that message is on the disk.
    is_own_kept: bool,
    /// The transactions of the messages that the server accepted in this call.
    sent: Vec<String>,
    /// Why messages do not go on by themselves, as the person was told last, by transaction.
    told: HashMap<String, String>,
}

impl Session {
    fn new(folder: Folder, server: Server, client: Client) -> Session {
        let told = client.drafts().iter().filter_map(|draft| Some((draft.transaction.clone(), hindrance(draft)?))).collect();
        Session { folder, server, client, own: String::new(), is_own_kept: true, sent: Vec::new(), told }
    }

    fn open() -> Result<Session, String> {
        let folder = Folder::open()?;
        let bytes = folder.read()?.ok_or_else(|| "log in first: matrix login SERVER USER".to_string())?;
        let client = Client::restore(&bytes).ok_or_else(|| format!("the file in {} is damaged", folder.name()))?;
        let server = Server::new(client.server())?;
        Ok(Session::new(folder, server, client))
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
                    let is_accepted = self.client.answered(&request, reply.status, &reply.json).is_ok();
                    if !self.report(request, &reply, is_accepted) {
                        return self.save();
                    }
                }
                Next::Nothing => return Ok(()),
            }
        }
    }

    /// Says what the person should know of an answer. Whether to go on: nothing works before the server has the keys of this device.
    fn report(&mut self, request: Request, reply: &Reply, is_accepted: bool) -> bool {
        // Why a message is refused for good is told with its name.
        if !self.tell() && !is_accepted {
            say(&refusal(reply));
        }
        match request {
            Request::Upload { .. } => is_accepted,
            Request::Say { room, transaction, .. } if is_accepted => {
                self.note_sent(&room, transaction);
                true
            }
            _ => true,
        }
    }

    fn note_sent(&mut self, room: &str, transaction: String) {
        if self.own != transaction {
            say(&format!("message {}, which waited, is sent to {}", name(&transaction), shown::safe(room)));
        }
        self.sent.push(transaction);
    }

    fn next(&mut self) -> Result<Next, String> {
        let next = self.client.next(now()?);
        self.tell();
        next.map_err(|_| self.with_what_went_out(no_randomness()))
    }

    fn write(&mut self, bytes: &[u8]) -> Result<(), String> {
        self.folder.write(bytes).map_err(|error| self.with_what_went_out(error))?;
        self.client.saved();
        self.is_own_kept = true;
        Ok(())
    }

    /// A trouble of this computer, and what it means for the messages: nobody should write one again that has arrived.
    fn with_what_went_out(&self, trouble: String) -> String {
        if !self.sent.is_empty() {
            let names: Vec<&str> = self.sent.iter().map(|sent| name(sent)).collect();
            let names = names.join(", ");
            return format!("{trouble}. The server has accepted {names} all the same: don't write it again, even if `matrix waiting` still lists it");
        }
        if !self.is_own_kept {
            return not_kept(trouble);
        }
        let drafts = self.client.drafts();
        if drafts.iter().any(|draft| draft.may_have_arrived) {
            return format!("{trouble}. It is not certain whether the server has the messages that wait");
        }
        if drafts.is_empty() { trouble } else { format!("{trouble}. No message was sent. `matrix waiting` shows what is kept") }
    }

    /// For the end of a call, after a change that needs no request.
    fn save(&mut self) -> Result<(), String> {
        match self.next()? {
            Next::Save(bytes) => self.write(&bytes),
            Next::Ask(_) | Next::Nothing => Ok(()),
        }
    }

    /// What the library warns of, and why a message does not go on by itself, if that is new. After every step: the next request may never be answered, and
    /// `retry` counts on it that the person was told what is saved. Whether it was something about a message.
    fn tell(&mut self) -> bool {
        for warning in self.client.take_warnings() {
            say(&cited(&warning));
        }
        let mut is_new = false;
        for draft in self.client.drafts() {
            let Some(why) = hindrance(draft) else { continue };
            if self.told.get(&draft.transaction) != Some(&why) {
                say(&why);
                self.told.insert(draft.transaction.clone(), why);
                is_new = true;
            }
        }
        is_new
    }

    /// First what is new, and then what was left over: somebody may have left the room since, or the room may be encrypted now.
    fn catch_up(&mut self) -> Result<(), String> {
        self.sync(0)?;
        self.settle()?;
        // Nobody asked to see these. `read` shows them from the history.
        self.client.news();
        self.count_waiting();
        self.save()
    }

    /// The last messages of a room, the oldest first.
    fn last_messages(&mut self, room: &str, count: usize) -> Result<Vec<Shown>, String> {
        let mut newest_first: Vec<Shown> = Vec::new();
        // From where each page began, the newest first.
        let mut places: Vec<Option<String>> = vec![None];
        let mut has_more = true;
        while has_more && newest_first.len() < count && places.len() <= PAGES {
            let request = self.client.history_request(room, &places[places.len() - 1], count.max(EVENTS) as u64);
            let answer = self.ask(&request)?;
            let page = self.client.history(room, &answer).map_err(|_| no_answer())?;
            self.tell();
            for message in page.messages.into_iter().rev() {
                // Pages may overlap, and a server may repeat itself.
                if newest_first.len() < count && newest_first.iter().all(|known| known.event != message.event) {
                    newest_first.push(message);
                }
            }
            has_more = page.before.is_some() && !places.contains(&page.before);
            places.push(page.before);
        }
        if has_more && newest_first.len() < count {
            say(&format!("there is more in {}, but {PAGES} pages of it had only {} messages", shown::safe(room), newest_first.len()));
        }
        newest_first.reverse();
        Ok(newest_first)
    }

    /// Only what was shown counts as read. If the program dies before that is saved, the messages stay new.
    fn show(&mut self, messages: &[Shown]) -> Result<(), String> {
        print_messages(messages)?;
        self.client.mark_read(messages);
        self.save()
    }

    /// Without the server the message is kept for those who were in the room when the server was last asked.
    fn send(&mut self, room: &str, text: &str, may_be_plain: bool) -> Result<(), String> {
        let reached = self.sync(0);
        let room = match (self.find(room), &reached) {
            (Ok(room), _) => room,
            (Err(_), Err(Trouble::Network(trouble) | Trouble::Refused(trouble))) => return Err(not_kept(trouble.clone())),
            (Err(message), Ok(())) => return Err(not_kept(message)),
        };
        let transaction = self.client.say(&room, text, may_be_plain).map_err(|reason| {
            not_kept(match reason {
                NotTaken::UnknownRoom => "there is no such room".to_string(),
                NotTaken::NoRandomness => no_randomness(),
                NotTaken::NotEncrypted => {
                    format!("{} is not encrypted, so its server would read the message. If that is right, add --not-encrypted", shown::safe(&room))
                }
            })
        })?;
        self.is_own_kept = false;
        self.finish(&transaction, &room, reached)
    }

    /// Sends what waits, if the server was reached, and says what became of this message.
    fn finish(&mut self, transaction: &str, room: &str, reached: Result<(), Trouble>) -> Result<(), String> {
        self.own = transaction.to_string();
        match reached {
            Ok(()) => self.settle()?,
            Err(trouble) => say(&String::from(trouble)),
        }
        self.client.news();
        self.save()?;
        self.count_waiting();
        if self.sent.iter().any(|sent| sent == transaction) {
            return print(&[format!("sent to {}", shown::safe(room))]);
        }
        let stage = &self.draft(transaction)?.stage;
        let name = name(transaction);
        Err(match stage {
            Stage::Ready | Stage::Waiting => {
                format!("the server has not confirmed message {name}. Each later call tries again, until `matrix drop {name}` gives it up")
            }
            Stage::Held(_) | Stage::Refused(_) => format!("message {name} is not sent"),
        })
    }

    fn count_waiting(&self) {
        match self.client.drafts().len() {
            0 => {}
            1 => say("1 message waits: `matrix waiting` shows it"),
            count => say(&format!("{count} messages wait: `matrix waiting` lists them")),
        }
    }

    /// The waiting message whose transaction begins like this.
    fn draft(&self, name: &str) -> Result<&Draft, String> {
        let found: Vec<&Draft> = self.client.drafts().iter().filter(|draft| draft.transaction.starts_with(name)).collect();
        match found.as_slice() {
            [draft] => Ok(draft),
            [] => Err(format!("no message {name} waits: `matrix waiting` lists them")),
            _ => Err(format!("more than one waiting message begins with {name}: use more of its name")),
        }
    }

    fn drop(&mut self, name: &str) -> Result<(), String> {
        let transaction = self.draft(name)?.transaction.clone();
        let Some(draft) = self.client.give_up(&transaction) else { return Ok(()) };
        // First, so that the text is never lost.
        print(&[draft.text.clone()])?;
        self.save()?;
        let doubt = if draft.may_have_arrived { "If the server has it already, it can't be called back" } else { "It was never sent" };
        say(&format!("dropped message {} for {}. {doubt}", shown::name(&transaction), shown::safe(&draft.room)));
        Ok(())
    }

    fn sync(&mut self, wait: u64) -> Result<(), Trouble> {
        let reply = self.reply(&self.client.sync_request(wait)).map_err(Trouble::Network)?;
        if reply.status >= 500 {
            return Err(Trouble::Network(refusal(&reply)));
        }
        if reply.status != 200 {
            return Err(Trouble::Refused(refusal(&reply)));
        }
        let done = self.client.synced(&reply.json);
        self.tell();
        done.map_err(|_| Trouble::Refused(no_answer()))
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
            // Typed as it is or as `rooms` shows it.
            _ => title(room, &self.client) == pasteable(wanted),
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
        Some(Json::String(text)) => quoted(text),
        _ => String::new(),
    };
    format!("the server refuses: {} {} {}", reply.status, part("errcode"), part("error"))
}

fn not_kept(trouble: String) -> String {
    format!("{trouble}. Your message is not sent and not kept")
}

fn no_answer() -> String {
    "the server's answer is none that the specification allows".to_string()
}

fn no_randomness() -> String {
    "the system gives no random bytes".to_string()
}
