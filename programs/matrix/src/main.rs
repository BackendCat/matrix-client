//! A Matrix client for the terminal. The library decides, and this program does what it says: it owns the sockets, the files and the clock.

mod arguments;
mod backups;
mod exchange;
mod folder;
mod password;
mod shown;
mod tls;

use arguments::{Task, USAGE, task};
use coilson::Json;
use exchange::{Reply, Server, delay_of};
use folder::{Folder, NotDone};
use matrix_client::{CannotSign, Client, Cursor, Draft, Next, NotRestored, NotTaken, Request, Room, SecretStorage, Shown, Stage, Warning, login_request, signature_refusal};
use matrix_http::Method;
use olm::Account;
use password::secret;
use shown::{
    agree_call, cannot_sign, count, draft_line, held_before, hindrance, lines, listener_lines, name, objections, open_question, own_device_line, own_lines,
    pasteable, question, quoted, room_line, title, warning_line,
};
use std::cell::Cell;
use std::collections::{HashMap, HashSet};
use std::env;
use std::io::{self, IsTerminal, Read, Write};
use std::os::linux;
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

/// Where the server is asked before the person is.
const KEY_LATER: &str = "asking the server first. Type the recovery key only when you are asked for it";

/// Why a call ends without having done what it was for. The status is for scripts: only after `NOTHING_DONE` may one send the same text again.
struct Failure {
    status: u8,
    message: String,
}

const NOTHING_DONE: u8 = 1;
/// The message is kept, and a later call sends it by itself.
const KEPT: u8 = 3;
/// The message is kept, and goes only after a word of the person.
const HELD: u8 = 4;

impl Failure {
    fn with(self, status: u8, more: &str) -> Failure {
        Failure { status, message: format!("{}. {more}", self.message) }
    }
}

impl From<String> for Failure {
    fn from(message: String) -> Failure {
        Failure { status: NOTHING_DONE, message }
    }
}

/// Linux's number for the setting that says whether a crash of this process may leave a file of its memory.
const SET_DUMPABLE: u32 = 4;

fn main() -> ExitCode {
    // Before a secret is in memory. It also keeps the user's other programs from reading that.
    if linux::prctl_set_dumpable(SET_DUMPABLE, 0) != 0 {
        say("the system does not let this program protect its memory, so a crash could write keys to the disk");
    }
    let done = match task(env::args().skip(1).collect()) {
        Some(task) => run(task),
        None => Err(Failure::from(USAGE.to_string())),
    };
    match done {
        Ok(()) => ExitCode::SUCCESS,
        Err(failure) => {
            say(&failure.message);
            ExitCode::from(failure.status)
        }
    }
}

/// To the standard error. Whether it was written: if nobody reads that, there is nobody to tell.
fn say(message: &str) -> bool {
    writeln!(io::stderr(), "{message}").is_ok()
}

fn run(task: Task) -> Result<(), Failure> {
    match task {
        Task::Help => Ok(print(&[USAGE.to_string()])?),
        Task::Login { server, user } => log_in(&server, &user),
        Task::Restore => Session::open()?.restore(),
        Task::Backup => Session::open()?.backup(),
        Task::Verify => Session::open()?.verify(),
        Task::Rooms => {
            let mut session = Session::open()?;
            session.catch_up()?;
            let client = &session.client;
            let rows: Vec<String> = client.rooms().iter().map(|room| room_line(room, client)).collect();
            Ok(print(&rows)?)
        }
        Task::Read { room, count, json, before } => {
            if json && io::stdout().is_terminal() {
                return Err(Failure::from("pipe events to a program or a file. Use read for a terminal".to_string()));
            }
            let mut session = Session::open()?;
            session.catch_up()?;
            // The server still shows a room that this user has left.
            let room = session.find(&room).or_else(|trouble| if room.starts_with('!') { Ok(room) } else { Err(trouble) })?;
            session.read(&room, count, json, before.as_deref())
        }
        Task::Send { room, may_be_plain } => {
            let mut text = String::new();
            io::stdin().read_to_string(&mut text).map_err(|error| format!("the message can't be read: {error}"))?;
            let text = text.trim_end_matches('\n');
            if text.is_empty() {
                return Err(Failure::from("the message is empty".to_string()));
            }
            Session::open().map_err(not_kept)?.send(&room, text, may_be_plain)
        }
        Task::Listen => listen(),
        Task::Agree { room, list: Some(list) } => Session::open()?.agree(&room, &list),
        Task::Agree { room, list: None } => Session::open()?.show_agreement(&room),
        Task::Waiting => {
            let client = saved_client()?;
            let mut rows = Vec::new();
            let mut asked = Vec::new();
            for draft in client.drafts() {
                rows.push(draft_line(draft));
                rows.extend(hindrance(draft, &client).map(|why| format!("    {why}")));
                asked.extend(open_question(&client, &draft.room).filter(|_| needs_agreement(draft)));
            }
            asked.dedup_by_key(|agreement| agreement.name.clone());
            rows.extend(asked.iter().map(|agreement| question(agreement, &client)));
            Ok(print(&rows)?)
        }
        Task::Text { name } => Ok(print(&[find_draft(&saved_client()?, &name)?.text.clone()])?),
        Task::Retry { name, anyway } => {
            let mut session = Session::open()?;
            let draft = session.draft(&name)?;
            let (transaction, room) = (draft.transaction.clone(), draft.room.clone());
            let was_going = matches!(draft.stage, Stage::Ready | Stage::Waiting);
            if anyway {
                // It may have been told to another call only, such as one that a timer made.
                let agreed = if let Stage::Held(hold) = &draft.stage { objections(hold) } else { Vec::new() };
                let agreed = if agreed.is_empty() { "nothing, since nothing of that kind speaks against it".to_string() } else { agreed.join(", and ") };
                say(&format!("--anyway agrees to this: {agreed}"));
            }
            session.client.retry(&transaction, anyway);
            session.told.remove(&transaction);
            session.own = transaction.clone();
            // After the word of the person, who was told only of what spoke against it until now.
            let reached = session.sync(0);
            let done = session.finish(&transaction, &room, reached);
            // The next call finds the message as it was before this one.
            let is_lost = !was_going && !session.has_saved && !session.sent.contains(&transaction);
            done.map_err(|failure| if is_lost { failure.with(HELD, "Your word is not kept: the message waits for it as before") } else { failure })
        }
        Task::Drop { name } => Session::open()?.drop(&name),
        Task::LogOut { may_lose_messages } => Session::open()?.log_out(may_lose_messages),
    }
}

fn log_in(address: &str, user: &str) -> Result<(), Failure> {
    let server = Server::new(address)?;
    let folder = Folder::open()?;
    if folder.read()?.is_some() {
        let place = folder.name();
        return Err(Failure::from(format!("there is a login already, in {place}. `matrix logout` ends it, or set MATRIX_CLIENT_FOLDER to another folder")));
    }
    let account = Account::new().map_err(|_| no_randomness())?;
    let body = login_request(user, &secret("password")?, "matrix-client");
    let reply = server.ask("/_matrix/client/v3/login", None, Some(&body), 0)?;
    if reply.status != 200 {
        return Err(Failure::from(refusal(&reply)));
    }
    let client = Client::new(address, &reply.json, account, now()?).ok_or_else(no_answer)?;
    let mut session = Session::new(folder, server, client);
    // Before anything else: without its keys on the disk, the device would be of no use, and would stay with the server.
    if let Err(failure) = session.save() {
        let left = match session.end_login() {
            Ok(()) => "The login is ended again".to_string(),
            Err(_) => format!("Remove the device {} in another client", shown::safe(session.client.device())),
        };
        // It would stand in the way of the next login.
        let rest = match if session.is_in_place { session.folder.clear() } else { Ok(()) } {
            Err(NotDone::Unchanged(trouble)) => format!(". {trouble}: `matrix logout` removes it"),
            _ => String::new(),
        };
        return Err(Failure::from(format!("{}. {left}{rest}", failure.message)));
    }
    // From here on there is a login, whatever else fails.
    if let Err(failure) = session.settle().and_then(|()| session.catch_up()) {
        say(&format!("{}. You are logged in all the same, and the next call goes on from here", failure.message));
    }
    let key = matrix_encoding::to_base64(&session.client.signing_key());
    let (user, device) = (shown::safe(session.client.user()), shown::safe(session.client.device()));
    if let Err(trouble) = print(&[format!("logged in as {user}, device {device}, key {key}")]) {
        say(&format!("you are logged in, but {trouble}"));
    }
    Ok(())
}

fn listen() -> Result<(), Failure> {
    let mut session = Session::open()?;
    session.is_seen = true;
    let mut is_first = true;
    // What was left over does not wait for news.
    let mut wait = 0;
    loop {
        match session.sync(wait) {
            Ok(()) => {
                session.settle()?;
                let mut news = session.client.news();
                if is_first {
                    // Nothing is counted for a room that this user has left, so these would be lost if the program died while it looks for the others.
                    let rooms: HashSet<String> = session.client.rooms().iter().map(|room| room.id.clone()).collect();
                    let (here, left): (Vec<Shown>, Vec<Shown>) = news.into_iter().partition(|message| rooms.contains(&message.room));
                    session.show(&left)?;
                    news = here;
                    session.show_missed(&news)?;
                    is_first = false;
                }
                session.show(&news)?;
                wait = PATIENCE;
            }
            Err(Trouble::Network(message)) => {
                say(&message);
                sleep(Duration::from_secs(PAUSE_SECONDS));
            }
            Err(Trouble::Refused(message)) => return Err(Failure::from(message)),
        }
    }
}

/// What was saved last, only to look at.
fn saved_client() -> Result<Client, String> {
    let (folder, bytes) = Folder::glance()?;
    restored(bytes, &folder)
}

fn restored(bytes: Option<Vec<u8>>, folder: &str) -> Result<Client, String> {
    let bytes = bytes.ok_or_else(|| "log in first: matrix login SERVER USER".to_string())?;
    Client::restore(&bytes).map_err(|reason| match reason {
        NotRestored::Newer => format!("a newer version of this program wrote the file in {folder}. Use that version: this one can't go on with it"),
        NotRestored::Damaged => format!(
            "the file in {folder} is damaged, and its keys and waiting messages with it. Move the folder away, log in again, and remove the old device in another client"
        ),
    })
}

fn needs_agreement(draft: &Draft) -> bool {
    matches!(&draft.stage, Stage::Held(hold) if hold.needs_agreement)
}

/// The waiting message whose transaction begins like this.
fn find_draft<'a>(client: &'a Client, name: &str) -> Result<&'a Draft, String> {
    let found: Vec<&Draft> = client.drafts().iter().filter(|draft| draft.transaction.starts_with(name)).collect();
    match found.as_slice() {
        [draft] => Ok(draft),
        [] => Err(format!("no message {name} waits: `matrix waiting` lists them")),
        _ => Err(format!("more than one waiting message begins with {name}: use more of its name")),
    }
}

enum Trouble {
    /// It may work the next time.
    Network(String),
    Refused(String),
}

impl From<Trouble> for Failure {
    fn from(trouble: Trouble) -> Failure {
        Failure::from(String::from(trouble))
    }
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
    /// Whether the next call finds what was saved last, even if saving it ended with an error.
    is_in_place: bool,
    /// Whether the next call finds anything that this one has changed.
    has_saved: bool,
    /// Whether the server said in this call that it no longer knows this login.
    is_over: Cell<bool>,
    /// The transactions of the messages that the server accepted in this call.
    sent: Vec<String>,
    /// Why messages do not go on by themselves, as the person was told last, by transaction.
    told: HashMap<String, String>,
    /// The names of the lists that this call has shown.
    asked: Vec<String>,
    /// The client's warnings that were written, and stay in the state since nobody may have seen them.
    written_warnings: Vec<Warning>,
    /// Whether somebody reads what is written to the standard error. A timer's call has no terminal, and must not use up a warning.
    is_seen: bool,
    /// Why room keys did not get into the backup, as it was told last.
    backup_trouble: String,
}

impl Session {
    fn new(folder: Folder, server: Server, client: Client) -> Session {
        let told = client.drafts().iter().filter_map(|draft| Some((draft.transaction.clone(), hindrance(draft, &client)?))).collect();
        let is_seen = io::stderr().is_terminal();
        Session {
            folder,
            server,
            client,
            own: String::new(),
            is_own_kept: true,
            is_in_place: false,
            has_saved: false,
            is_over: Cell::new(false),
            sent: Vec::new(),
            told,
            asked: Vec::new(),
            written_warnings: Vec::new(),
            is_seen,
            backup_trouble: String::new(),
        }
    }

    fn open() -> Result<Session, String> {
        let folder = Folder::open()?;
        let client = restored(folder.read()?, &folder.name())?;
        let server = Server::new(client.server())?;
        Ok(Session::new(folder, server, client))
    }

    /// Does what the library asks for, until it has nothing more: it is saved before anything goes out. An error is one of this computer. What the server
    /// refuses, or a broken connection, is only told, since it is no reason not to show what the server did say.
    fn settle(&mut self) -> Result<(), Failure> {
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
                Next::Nothing => {
                    self.try_backup();
                    return Ok(());
                }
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

    /// What the server shows has arrived, though its answer was lost.
    fn note_shown(&mut self) {
        while let Some(draft) = self.client.take_shown_draft() {
            self.note_sent(&draft.room, draft.transaction.clone());
        }
    }

    fn next(&mut self) -> Result<Next, Failure> {
        // First, since what is told may change the state that is saved.
        self.tell();
        let next = self.client.next(now()?);
        next.map_err(|_| self.with_what_went_out(no_randomness()))
    }

    fn write(&mut self, bytes: &[u8]) -> Result<(), Failure> {
        let written = self.folder.write(bytes);
        self.is_in_place = !matches!(written, Err(NotDone::Unchanged(_)));
        self.is_own_kept = self.is_own_kept || self.is_in_place;
        self.has_saved = self.has_saved || self.is_in_place;
        written.map_err(|(NotDone::Unchanged(trouble) | NotDone::Unsure(trouble))| self.with_what_went_out(trouble))?;
        self.client.saved();
        Ok(())
    }

    /// A trouble of this computer, and what it means for the messages: nobody should write one again that has arrived.
    fn with_what_went_out(&self, trouble: String) -> Failure {
        if !self.sent.is_empty() {
            let names: Vec<&str> = self.sent.iter().map(|sent| name(sent)).collect();
            let names = names.join(", ");
            let message =
                format!("{trouble}. The server has accepted {names} all the same: don't write it again, even if `matrix waiting` still lists it");
            // A sync may have shown an older one before this call's own could be saved.
            if !self.is_own_kept {
                return Failure::from(format!("{message}. The new message is not sent and not kept"));
            }
            // The next call finds it in the old state and sends it under the same name, which the server takes once.
            return Failure { status: KEPT, message };
        }
        if !self.is_own_kept {
            return Failure::from(not_kept(trouble));
        }
        let drafts = self.client.drafts();
        let message = if drafts.iter().any(|draft| draft.may_have_arrived) {
            format!("{trouble}. It is not certain whether the server has the messages that wait")
        } else if drafts.is_empty() {
            trouble
        } else {
            format!("{trouble}. No message was sent. `matrix waiting` shows what is kept")
        };
        Failure { status: if self.own.is_empty() { NOTHING_DONE } else { KEPT }, message }
    }

    /// For the end of a call, after a change that needs no request.
    fn save(&mut self) -> Result<(), Failure> {
        match self.next()? {
            Next::Save(bytes) => self.write(&bytes),
            Next::Ask(_) | Next::Nothing => Ok(()),
        }
    }

    /// What the library warns of, and why a message does not go on by itself, if that is new. After every step: the next request may never be answered, and
    /// `retry` counts on it that the person was told what is saved. Whether it was something about a message.
    fn tell(&mut self) -> bool {
        let warnings = self.client.warnings().to_vec();
        let is_due = |warning: &&Warning| !self.written_warnings.contains(warning) && !self.client.is_outdated(warning);
        let is_written = warnings.iter().filter(is_due).all(|warning| say(&warning_line(warning, &self.client)));
        if is_written && self.is_seen {
            self.client.warnings_shown(warnings.len());
            self.written_warnings.clear();
        } else {
            self.written_warnings = warnings;
        }

        let mut is_new = false;
        for draft in self.client.drafts() {
            let Some(why) = hindrance(draft, &self.client) else { continue };
            if self.told.get(&draft.transaction) == Some(&why) {
                continue;
            }
            say(&why);
            self.told.insert(draft.transaction.clone(), why);
            is_new = true;
            if !needs_agreement(draft) {
                continue;
            }
            if let Some(agreement) = open_question(&self.client, &draft.room) {
                if !self.asked.contains(&agreement.name) {
                    say(&question(agreement, &self.client));
                    self.asked.push(agreement.name.clone());
                }
            }
        }
        is_new
    }

    /// First what is new, and then what was left over: somebody may have left the room since, or the room may be encrypted now.
    fn catch_up(&mut self) -> Result<(), Failure> {
        self.sync(0)?;
        self.settle()?;
        // Nobody asked to see these. `read` and `listen` show them from the history.
        self.client.skip_news();
        self.count_waiting();
        self.save()
    }

    /// One batch, oldest first. Both output streams must work before anything counts as read.
    fn read(&mut self, room: &str, count: usize, json: bool, before: Option<&str>) -> Result<(), Failure> {
        let mut cursor = match before {
            None => self.client.begin_history(room, count.max(EVENTS) as u64),
            Some(name) => self.folder.positions()?.iter()
                .find(|(key, _)| key == name)
                .and_then(|(_, value)| Cursor::resume(&self.client, room, value))
                .ok_or_else(|| "unknown history position for this room and login. Start again without --before".to_string())?,
        };
        let mut messages = Vec::new();
        for _ in 0..PAGES {
            let Some(request) = cursor.request() else { break };
            let answer = self.ask(&request)?;
            let batch = cursor.older(&mut self.client, &answer, count - messages.len())
                .map_err(|_| "history changed or the server gave a bad page. Try again or start without --before".to_string())?;
            self.note_shown();
            self.tell();
            messages.extend(batch);
            if messages.len() == count {
                break;
            }
        }
        messages.reverse();
        if json {
            shown::print_events(&messages)?;
        } else {
            print_messages(&messages)?;
        }
        if cursor.request().is_some() {
            if messages.len() < count {
                say(&format!("there is more in {}, but {PAGES} pages of it had only {} messages", shown::safe(room), messages.len()));
            }
            let name = self.folder.remember(cursor.bookmark(&self.client), before)?;
            if !say(&format!("--before {name}")) {
                return Err(Failure::from("the history position can't be written".to_string()));
            }
        } else if cursor.stalled() && !say("the server repeated a history position. Older messages may be missing") {
            return Err(Failure::from("the history warning can't be written".to_string()));
        }
        self.client.mark_read(&messages);
        self.save()
    }

    /// Shows what other calls took in and nobody has read. The state has only the ids, so the messages come from the history. `news` are still to be shown.
    fn show_missed(&mut self, news: &[Shown]) -> Result<(), Failure> {
        let mut missed: Vec<(String, Vec<String>)> = Vec::new();
        for room in self.client.rooms() {
            let ids: Vec<String> = room.unread.iter().filter(|id| news.iter().all(|message| message.event != **id)).cloned().collect();
            if !ids.is_empty() {
                missed.push((room.id.clone(), ids));
            }
        }
        for (room, ids) in missed {
            let ids: HashSet<String> = ids.into_iter().collect();
            let messages = match self.search(&room, ids.len(), |message| ids.contains(&message.event)) {
                Ok((messages, _)) => messages,
                Err(trouble) => {
                    say(&trouble);
                    Vec::new()
                }
            };
            if messages.len() < ids.len() {
                let (count, room) = (ids.len() - messages.len(), shown::safe(&room));
                let messages = if count == 1 { "message" } else { "messages" };
                say(&format!("{count} new {messages} in {room} came before this, but not among the last ones there: read the room to see more"));
            }
            self.show(&messages)?;
        }
        Ok(())
    }

    /// The last messages of a room that are wanted, at most `count`, the oldest first. Whether there is more where nobody looked.
    fn search(&mut self, room: &str, count: usize, is_wanted: impl Fn(&Shown) -> bool) -> Result<(Vec<Shown>, bool), String> {
        let mut newest_first: Vec<Shown> = Vec::new();
        // From where each page began, the newest first.
        let mut places: Vec<Option<String>> = vec![None];
        let mut has_more = true;
        while has_more && newest_first.len() < count && places.len() <= PAGES {
            let request = self.client.history_request(room, &places[places.len() - 1], count.max(EVENTS) as u64);
            let answer = self.ask(&request)?;
            let page = self.client.history(room, &answer).map_err(|_| no_answer())?;
            self.note_shown();
            self.tell();
            for message in page.messages.into_iter().rev() {
                // Pages may overlap, and a server may repeat itself.
                if is_wanted(&message) && newest_first.len() < count && newest_first.iter().all(|known| known.event != message.event) {
                    newest_first.push(message);
                }
            }
            has_more = page.before.is_some() && !places.contains(&page.before);
            places.push(page.before);
        }
        newest_first.reverse();
        Ok((newest_first, has_more))
    }

    /// Only what was shown counts as read. If the program dies before that is saved, the messages stay new.
    fn show(&mut self, messages: &[Shown]) -> Result<(), Failure> {
        print_messages(messages)?;
        self.client.mark_read(messages);
        self.save()
    }

    /// Without the server the message is kept for those who were in the room when the server was last asked.
    fn send(&mut self, wanted: &str, text: &str, may_be_plain: bool) -> Result<(), Failure> {
        let reached = self.sync(0);
        let room = match (self.find(wanted), &reached) {
            (Ok(room), _) => room,
            (Err(_), Err(Trouble::Network(trouble) | Trouble::Refused(trouble))) => {
                return Err(Failure::from(not_kept(trouble.clone())));
            }
            (Err(message), Ok(())) => return Err(Failure::from(not_kept(message))),
        };
        // An id always leads to the same room.
        let called = if wanted.starts_with('!') { None } else { Some(pasteable(wanted)) };
        let transaction = self.client.say(&room, text, may_be_plain, called.as_deref()).map_err(|reason| {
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
    fn finish(&mut self, transaction: &str, room: &str, reached: Result<(), Trouble>) -> Result<(), Failure> {
        self.own = transaction.to_string();
        self.go_on(reached)?;
        self.count_waiting();
        self.fate(transaction)?;
        if let Err(trouble) = print(&[format!("sent to {}", shown::safe(room))]) {
            say(&format!("the message is sent, but {trouble}"));
        }
        Ok(())
    }

    /// Whether the message is sent, or why not. For the end of a call.
    fn fate(&self, transaction: &str) -> Result<(), Failure> {
        let Some(draft) = self.client.drafts().iter().find(|draft| draft.transaction == transaction) else { return Ok(()) };
        let name = name(transaction);
        Err(match draft.stage {
            _ if self.is_over.get() => {
                let doubt = if draft.may_have_arrived { "It may be on the server already" } else { "It is not sent" };
                Failure { status: HELD, message: format!("message {name} can't go out any more, since this login is over. {doubt}. `matrix waiting {name}` gives its text") }
            }
            Stage::Ready | Stage::Waiting if held_before(draft, &self.client).is_none() => Failure {
                status: KEPT,
                message: format!(
                    "the server has not confirmed message {name}{}. Each later call tries again, until `matrix drop {name}` gives it up",
                    shown::unknown_devices(&self.client.members_unknown(&draft.room))
                ),
            },
            _ => {
                Failure { status: HELD, message: format!("message {name} is not sent. It is kept, and waits for your word: `matrix waiting` shows why") }
            }
        })
    }

    /// The person agrees to those on the list with this name, or to the room that a name leads to now. What was held for that goes out, unless somebody else
    /// came meanwhile.
    fn agree(&mut self, room: &str, list: &str) -> Result<(), Failure> {
        let room = self.find(room)?;
        let mut rows = if let Some(listeners) = self.client.agree(&room, list) {
            [vec![format!("in {} may read from now on:", shown::safe(&room))], listener_lines(&listeners, &[], &self.client)].concat()
        } else if let Some(moved) = self.client.confirm_move(&room, list) {
            vec![format!("\"{}\" means {} from now on", shown::cited(&moved.called), shown::safe(&room))]
        } else {
            return self.refuse_list(&room, list);
        };
        let waiting: Vec<&Draft> =
            self.client.drafts().iter().filter(|draft| draft.room == room && !matches!(draft.stage, Stage::Refused(_))).collect();
        let next = waiting.iter().take_while(|draft| !matches!(draft.stage, Stage::Held(_))).count();
        if next > 0 {
            rows.push(format!("{next} {} for this room and can go out now", if next == 1 { "message waits" } else { "messages wait" }));
        }
        let waiting: Vec<String> = waiting.iter().map(|draft| draft.transaction.clone()).collect();
        // Before that is saved: whoever does not see to whom they agree has not agreed.
        print(&rows)?;
        for transaction in &waiting {
            self.told.remove(transaction);
        }
        let reached = self.sync(0);
        self.go_on(reached).map_err(|failure| match self.has_saved {
            true => failure.with(KEPT, "Your yes is kept"),
            false => failure.with(NOTHING_DONE, "Your yes is NOT kept: you have agreed to nothing"),
        })?;
        self.count_waiting();
        waiting.iter().try_for_each(|transaction| self.fate(transaction))
    }

    /// Sends what waits, if the server was reached.
    fn go_on(&mut self, reached: Result<(), Trouble>) -> Result<(), Failure> {
        match reached {
            Ok(()) => self.settle()?,
            Err(trouble) => {
                say(&String::from(trouble));
            }
        }
        self.client.skip_news();
        self.save()
    }

    fn refuse_list(&mut self, room: &str, list: &str) -> Result<(), Failure> {
        self.catch_up()?;
        self.ask_about(room)?;
        let now = match open_question(&self.client, room) {
            Some(agreement) if self.asked.contains(&agreement.name) => format!("The list of now is {}", agreement.name),
            Some(agreement) => format!("{} agrees to the list of now:\n{}", agree_call(agreement), question(agreement, &self.client)),
            None => "There is nobody to agree to now".to_string(),
        };
        let (list, room) = (shown::cited(list), shown::safe(room));
        Err(Failure::from(format!("{list} is not the name of the list for {room} any more, or never was. You have agreed to nobody. {now}")))
    }

    fn ask_about(&mut self, room: &str) -> Result<(), Failure> {
        self.client.ask(room).map_err(|_| no_randomness())?;
        self.save()
    }

    /// First who is new, and then the others.
    fn show_agreement(&mut self, room: &str) -> Result<(), Failure> {
        self.catch_up()?;
        let room = self.find(room)?;
        let shown_room = shown::safe(&room);
        if !self.client.is_encrypted(&room) {
            return Err(Failure::from(format!("{shown_room} is not encrypted: its server and all who are there read everything")));
        }
        self.ask_about(&room)?;
        let mut rows = Vec::new();
        if let Some(agreement) = open_question(&self.client, &room) {
            rows.push(question(agreement, &self.client));
            rows.push(format!("{} agrees to these", agree_call(agreement)));
        }
        let agreed = self.client.listeners(&room).agreed;
        if !agreed.is_empty() {
            rows.push(format!("you agreed that these read in {shown_room}: {}", count(&agreed, &[], &agreed)));
            rows.extend(listener_lines(&agreed, &agreed, &self.client));
        }
        if rows.is_empty() {
            rows.push(format!("nobody else can read in {shown_room}"));
        }
        rows.extend(own_lines(&self.client));
        Ok(print(&rows)?)
    }

    /// Signs this device with the key in the account's secret storage. Nothing is kept before the server shows the signature, so after any failure the same
    /// call begins anew.
    fn verify(&mut self) -> Result<(), Failure> {
        say(KEY_LATER);
        self.catch_up()?;
        let mut answer = self.learn_own_keys()?;
        // A signature that is gone stays gone, whatever fails from here on.
        self.save()?;
        // Before the person types anything.
        if !self.client.has_cross_signing() {
            return Err(Failure::from(cannot_sign(CannotSign::NoCrossSigning)));
        }
        let storage = self.secret_storage()?;
        let was_signed = self.client.is_signed();
        say(if was_signed {
            "this device is signed already. The recovery key can still show that the master key of your account is yours"
        } else {
            "the recovery key of your account opens the key that signs your devices. It is not kept"
        });
        say("if your account has a backup that your master key signed, this device puts the keys of its rooms there, encrypted");
        let signing = self.client.sign_device(&secret("recovery key")?, &storage).map_err(cannot_sign)?;
        if let Some(request) = &signing.request {
            let unknown = |trouble: String| format!("{trouble}. It is not certain whether the server has the signature: run `matrix verify` again");
            let reply = self.reply(request).map_err(unknown)?;
            if reply.status != 200 {
                return Err(Failure::from(format!("{}. This device is not signed", refusal(&reply))));
            }
            if let Some(refused) = signature_refusal(&reply.json) {
                let (code, reason) = (quoted(&refused.code), quoted(&refused.reason));
                return Err(Failure::from(format!("the server does not take the signature: {code} {reason}. This device is not signed")));
            }
            answer = self.learn_own_keys().map_err(unknown)?;
        }
        let is_shown = self.client.confirm_signed(&signing, &answer);
        self.save()?;
        if !is_shown {
            return Err(Failure::from("the server took the signature but does not show it, so this device is NOT verified: run `matrix verify` again".to_string()));
        }
        self.try_backup();
        self.show_verified(was_signed)
    }

    fn show_verified(&self, was_signed: bool) -> Result<(), Failure> {
        let client = &self.client;
        let mut rows = vec![if was_signed { "this device was verified before" } else { "this device is verified" }.to_string()];
        rows.extend(own_lines(client));
        if client.is_own_master_shown() {
            rows.push("your devices that it has signed may read what you write here in every encrypted room, also those that it signs later:".to_string());
            let is_other = |device: &&matrix_client::Device| device.user == client.user() && device.id != client.device() && device.is_listed;
            let covered: Vec<String> =
                client.devices().iter().filter(is_other).filter(|device| client.is_vouched_for(device)).map(own_device_line).collect();
            rows.extend(if covered.is_empty() { vec!["    none at the moment".to_string()] } else { covered });
        } else {
            rows.push(
                "your secret storage does not have the master key, so nothing shows that this one is yours. You are asked about each of your other devices. Your room keys will not be backed up"
                    .to_string(),
            );
        }
        Ok(print(&rows)?)
    }

    /// The server's answer about the keys and devices of this user, once the library has taken it.
    fn learn_own_keys(&mut self) -> Result<Json, String> {
        let request = self.client.own_keys_request();
        let reply = self.reply(&request)?;
        let is_accepted = self.client.answered(&request, reply.status, &reply.json).is_ok();
        self.tell();
        if is_accepted { Ok(reply.json) } else { Err(refusal(&reply)) }
    }

    fn secret_storage(&self) -> Result<SecretStorage, String> {
        let none = "your account has no secret storage, where the key would be that signs your devices. Set up recovery in another client, and then come back. \
                    Nothing was signed";
        let mut storage = self.storage_description(none)?;
        storage.self_signing = self.stored("m.cross_signing.self_signing")?;
        storage.master = self.stored("m.cross_signing.master")?;
        Ok(storage)
    }

    fn storage_description(&self, none: &str) -> Result<SecretStorage, String> {
        let default = self.stored("m.secret_storage.default_key")?;
        let Some(Json::String(key)) = default.as_ref().and_then(|entry| entry.get("key")) else { return Err(none.to_string()) };
        let about_key = self.stored(&format!("m.secret_storage.key.{key}"))?.ok_or(none)?;
        Ok(SecretStorage { key: key.clone(), about_key, self_signing: None, master: None })
    }

    /// An entry of the account's data. `None` if there is no such one.
    fn stored(&self, name: &str) -> Result<Option<Json>, String> {
        let reply = self.reply(&self.client.stored_request(name))?;
        match reply.status {
            200 => Ok(Some(reply.json)),
            404 => Ok(None),
            _ => Err(refusal(&reply)),
        }
    }

    fn log_out(&mut self, may_lose_messages: bool) -> Result<(), Failure> {
        let count = self.client.drafts().len();
        if count > 0 && !may_lose_messages {
            return Err(Failure::from(format!(
                "{count} of your messages wait and would be lost: `matrix waiting` shows them. `matrix logout --lose-waiting` logs out all the same"
            )));
        }
        self.end_login().map_err(|trouble| {
            format!("{trouble}. Nothing is removed. If that server is gone for good, delete the folder {} yourself", self.folder.name())
        })?;
        match self.folder.clear() {
            Err(NotDone::Unchanged(trouble)) => {
                return Err(Failure::from(format!("the login is ended, but {trouble}. Delete the folder {} yourself", self.folder.name())));
            }
            Err(NotDone::Unsure(trouble)) => {
                say(&trouble);
            }
            Ok(()) => {}
        }
        let device = shown::safe(self.client.device());
        let messages = if count > 0 { format!("{count} waiting messages and ") } else { String::new() };
        let farewell = format!(
            "logged out. Gone from this computer: {messages}all keys of the device {device}. What was written to it in encrypted rooms can't be read here again"
        );
        if let Err(trouble) = print(&[farewell]) {
            say(&format!("you are logged out, but {trouble}"));
        }
        Ok(())
    }

    /// Tells the server that this device is no more. It is also done if the server had ended the login itself.
    fn end_login(&self) -> Result<(), String> {
        let reply = self.server.ask("/_matrix/client/v3/logout", Some(self.client.token()), Some(&Json::Object(Vec::new())), 0)?;
        if reply.status == 200 || is_login_over(&reply) { Ok(()) } else { Err(refusal(&reply)) }
    }

    fn count_waiting(&self) {
        match self.client.drafts().len() {
            0 => return,
            1 => say("1 message waits: `matrix waiting` shows it"),
            count => say(&format!("{count} messages wait: `matrix waiting` lists them")),
        };
        say("Restoring an older copy can erase unsent drafts without warning.");
    }

    fn draft(&self, name: &str) -> Result<&Draft, String> {
        find_draft(&self.client, name)
    }

    fn drop(&mut self, name: &str) -> Result<(), Failure> {
        let transaction = self.draft(name)?.transaction.clone();
        let Some(draft) = self.client.give_up(&transaction) else { return Ok(()) };
        // First, so that the text is never lost.
        print(&[draft.text.clone()])?;
        let (name, room) = (shown::name(&transaction), shown::safe(&draft.room));
        if let Err(failure) = self.save() {
            if !self.is_in_place {
                return Err(failure.with(NOTHING_DONE, &format!("Message {name} for {room} is NOT dropped, and a later call may still send it")));
            }
            say(&failure.message);
        }
        let doubt = if draft.may_have_arrived { "If the server has it already, it can't be called back" } else { "It was never sent" };
        say(&format!("dropped message {name} for {room}. {doubt}"));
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
        self.note_shown();
        self.tell();
        done.map_err(|_| Trouble::Refused(no_answer()))
    }

    fn ask(&self, request: &Request) -> Result<Json, String> {
        let reply = self.reply(request)?;
        if reply.status == 200 { Ok(reply.json) } else { Err(refusal(&reply)) }
    }

    fn reply(&self, request: &Request) -> Result<Reply, String> {
        let wait = match request {
            Request::Sync { wait, .. } => *wait,
            _ => 0,
        };
        self.patient(request.method(), &request.target(), request.body().as_ref(), wait)
    }

    /// Asks again if the server says that it was too soon.
    fn patient(&self, method: Method, target: &str, body: Option<&Json>, wait: u64) -> Result<Reply, String> {
        for _ in 0..TRIES {
            let reply = self.server.send(method, target, Some(self.client.token()), body, wait)?;
            match delay_of(&reply) {
                Some(delay) => sleep(delay),
                None => {
                    self.is_over.set(is_login_over(&reply));
                    return Ok(reply);
                }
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

/// The server no longer knows the token: somebody logged this device out, or changed the password.
fn is_login_over(reply: &Reply) -> bool {
    reply.status == 401 && matches!(reply.json.get("errcode"), Some(Json::String(code)) if code == "M_UNKNOWN_TOKEN")
}

fn refusal(reply: &Reply) -> String {
    if is_login_over(reply) {
        return "the server has ended this login (401 M_UNKNOWN_TOKEN), so nothing can be sent or read any more. `matrix waiting` shows what was not sent. \
            Then `matrix logout` clears this computer, and `matrix login` begins anew, as a new device without the old keys"
            .to_string();
    }
    if reply.status == 200 {
        return no_answer();
    }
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
