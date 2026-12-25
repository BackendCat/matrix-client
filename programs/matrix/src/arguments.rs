//! What the person wants.

pub const USAGE: &str = "usage: matrix login SERVER USER           the password is read from the input
       matrix rooms                       your rooms
       matrix read ROOM [COUNT]           its last messages
       matrix send [--not-encrypted] ROOM
                                          a new message, read from the input
       matrix listen                      new messages, until you stop it
       matrix waiting [NAME]              your messages that no server confirmed yet, or the whole text of one
       matrix retry NAME [--anyway]       tries one again that is held or was refused
       matrix drop NAME                   gives one up, and prints it
SERVER is https://NAME, or http:// for this computer only. ROOM is an id, an alias or a name, in single quotes: shells read ! and # too.
NAME is what `waiting` shows, or at least 4 characters of its beginning.
--not-encrypted sends to a room where the server reads along. --anyway agrees to all that the program said against sending it.";

/// So many messages `read` shows, if no number says otherwise.
const COUNT: usize = 20;
/// And no more than this at once.
const MOST: usize = 1000;
/// Fewer characters of a name could be a slip.
const SHORTEST_NAME: usize = 4;

pub enum Task {
    Help,
    Login { server: String, user: String },
    Rooms,
    Read { room: String, count: usize },
    Send { room: String, may_be_plain: bool },
    Listen,
    Waiting,
    Text { name: String },
    Retry { name: String, anyway: bool },
    Drop { name: String },
}

/// `None` if the arguments are none of the usage.
pub fn task(arguments: Vec<String>) -> Option<Task> {
    let words: Vec<&str> = arguments.iter().map(|word| word.as_str()).collect();
    match words.as_slice() {
        ["help" | "--help" | "-h"] => Some(Task::Help),
        ["login", server, user] => Some(Task::Login { server: server.to_string(), user: user.to_string() }),
        ["rooms"] => Some(Task::Rooms),
        ["read", room] => Some(Task::Read { room: room.to_string(), count: COUNT }),
        ["read", room, count] => Some(Task::Read { room: room.to_string(), count: count.parse::<usize>().ok()?.clamp(1, MOST) }),
        ["send", room] => Some(Task::Send { room: room.to_string(), may_be_plain: false }),
        ["send", "--not-encrypted", room] => Some(Task::Send { room: room.to_string(), may_be_plain: true }),
        ["listen"] => Some(Task::Listen),
        ["waiting"] => Some(Task::Waiting),
        ["waiting", name] => Some(Task::Text { name: long_enough(name)? }),
        ["retry", name] => Some(Task::Retry { name: long_enough(name)?, anyway: false }),
        ["retry", name, "--anyway"] | ["retry", "--anyway", name] => Some(Task::Retry { name: long_enough(name)?, anyway: true }),
        ["drop", name] => Some(Task::Drop { name: long_enough(name)? }),
        _ => None,
    }
}

fn long_enough(name: &str) -> Option<String> {
    if name.len() < SHORTEST_NAME { None } else { Some(name.to_string()) }
}
