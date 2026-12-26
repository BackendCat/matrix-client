//! What the person wants.

pub const USAGE: &str = "usage: matrix login SERVER USER           the password is read from the input
       matrix verify                      signs this device as yours. The account's recovery key is read from the input
       matrix restore                     reads room keys from your backup. The recovery key is read from the input
       matrix backup                      resends local room keys to your signed backup
       matrix rooms                       your rooms
       matrix read ROOM [COUNT] [--before POSITION]    its last messages
       matrix events ROOM [COUNT] [--before POSITION]  like read, as JSON Lines for a pipe. ROOM must be an id
       matrix send [--not-encrypted] ROOM
                                          a new message, read from the input
       matrix listen                      new messages, until you stop it
       matrix agree ROOM [LIST]           who can read in an encrypted room, or your word that those on that list may
       matrix waiting [NAME]              your messages that no server confirmed yet, or the whole text of one
       matrix retry NAME [--anyway]       tries one again that is held or was refused
       matrix drop NAME                   gives one up, and prints it
       matrix logout [--lose-waiting]     ends the login, and removes its keys from this computer
Use the --before POSITION line from standard error to go further back in the same room.
SERVER is https://NAME, or http:// for this computer only. ROOM is an id, an alias or a name, in single quotes: shells read ! and # too.
NAME is what `waiting` shows, or at least 4 characters of its beginning. LIST is the name that a list is shown with, whole.
--not-encrypted sends to a room where the server reads along. --anyway agrees to what `retry` then says: that nobody else can read the message, that
it may arrive twice, or that somebody joined a room without encryption. Who may read in an encrypted room is only for `agree`.

A message that waits goes out by itself with any later call but `backup`, `restore`, `waiting`, `drop` and `logout`, also after weeks. None overtakes an older one for the
same room, unless the server refused that. If a name leads to another room than the last time, the message waits, and `agree` says that it is right.
Exit status: 0 done, and with `send`, `retry` and `agree`: sent. 1 failed. A backup or restore may be partly done. 3 kept, and a later call sends it by itself. 4 kept, and it goes only
after your word: `agree`, `retry` or `drop`. Once the login is over, it does not go at all. So send a text again only after 1.
A warning comes again with each call until one shows it in a terminal, or `listen` does. While `listen` runs, only `waiting` works beside it.
A call waits up to 5 minutes for an answer, and up to 10 more if the server says that it is busy. Put `timeout` in front of it in a script.
Never bring back an older copy of the state, also not from a backup: keys would be used twice. Log in again.";

/// So many messages `read` shows, if no number says otherwise.
const COUNT: usize = 20;
/// And no more than this at once.
const MOST: usize = 1000;
/// Fewer characters of a name could be a slip.
const SHORTEST_NAME: usize = 4;

pub enum Task {
    Help,
    Login { server: String, user: String },
    Verify,
    Restore,
    Backup,
    Rooms,
    Read { room: String, count: usize, json: bool, before: Option<String> },
    Send { room: String, may_be_plain: bool },
    Listen,
    Agree { room: String, list: Option<String> },
    Waiting,
    Text { name: String },
    Retry { name: String, anyway: bool },
    Drop { name: String },
    LogOut { may_lose_messages: bool },
}

/// `None` if the arguments are none of the usage.
pub fn task(arguments: Vec<String>) -> Option<Task> {
    let words: Vec<&str> = arguments.iter().map(|word| word.as_str()).collect();
    match words.as_slice() {
        ["help" | "--help" | "-h"] => Some(Task::Help),
        ["login", server, user] => Some(Task::Login { server: server.to_string(), user: user.to_string() }),
        ["verify"] => Some(Task::Verify),
        ["restore"] => Some(Task::Restore),
        ["backup"] => Some(Task::Backup),
        ["rooms"] => Some(Task::Rooms),
        [command @ ("read" | "events"), args @ ..] => {
            let (args, before) = match args {
                ["--before", name, rest @ ..] | [rest @ .., "--before", name] => (rest, Some(name.to_string())),
                _ => (args, None),
            };
            let (room, count) = match args {
                [room] => (room, COUNT),
                [room, count] => (room, count.parse::<usize>().ok()?.clamp(1, MOST)),
                _ => return None,
            };
            let json = *command == "events";
            if json && !room.starts_with('!') {
                return None;
            }
            Some(Task::Read { room: room.to_string(), count, json, before })
        }
        ["send", room] => Some(Task::Send { room: room.to_string(), may_be_plain: false }),
        ["send", "--not-encrypted", room] => Some(Task::Send { room: room.to_string(), may_be_plain: true }),
        ["listen"] => Some(Task::Listen),
        ["agree", room] => Some(Task::Agree { room: room.to_string(), list: None }),
        ["agree", room, list] => Some(Task::Agree { room: room.to_string(), list: Some(list.to_string()) }),
        ["waiting"] => Some(Task::Waiting),
        ["waiting", name] => Some(Task::Text { name: long_enough(name)? }),
        ["retry", name] => Some(Task::Retry { name: long_enough(name)?, anyway: false }),
        ["retry", name, "--anyway"] | ["retry", "--anyway", name] => Some(Task::Retry { name: long_enough(name)?, anyway: true }),
        ["drop", name] => Some(Task::Drop { name: long_enough(name)? }),
        ["logout"] => Some(Task::LogOut { may_lose_messages: false }),
        ["logout", "--lose-waiting"] => Some(Task::LogOut { may_lose_messages: true }),
        _ => None,
    }
}

fn long_enough(name: &str) -> Option<String> {
    if name.len() < SHORTEST_NAME { None } else { Some(name.to_string()) }
}
