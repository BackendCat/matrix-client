//! What the person wants.

pub const USAGE: &str = "usage: matrix login SERVER USER    the password is read from the input
       matrix rooms                your rooms
       matrix read ROOM [COUNT]    its last messages
       matrix send ROOM            the message is read from the input
       matrix listen               new messages, until you stop it
SERVER is https://NAME, or http:// for this computer only. ROOM is an id, an alias or a name.";

/// So many messages `read` shows, if no number says otherwise.
const COUNT: u64 = 20;
/// More than that no server gives at once.
const MOST: u64 = 1000;

pub enum Task {
    Help,
    Login { server: String, user: String },
    Rooms,
    Read { room: String, count: u64 },
    Send { room: String },
    Listen,
}

/// `None` if the arguments are none of the usage.
pub fn task(arguments: Vec<String>) -> Option<Task> {
    let words: Vec<&str> = arguments.iter().map(|word| word.as_str()).collect();
    match words.as_slice() {
        ["help" | "--help" | "-h"] => Some(Task::Help),
        ["login", server, user] => Some(Task::Login { server: server.to_string(), user: user.to_string() }),
        ["rooms"] => Some(Task::Rooms),
        ["read", room] => Some(Task::Read { room: room.to_string(), count: COUNT }),
        ["read", room, count] => Some(Task::Read { room: room.to_string(), count: count.parse::<u64>().ok()?.clamp(1, MOST) }),
        ["send", room] => Some(Task::Send { room: room.to_string() }),
        ["listen"] => Some(Task::Listen),
        _ => None,
    }
}
