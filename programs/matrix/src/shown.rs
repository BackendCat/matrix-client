//! Rooms and messages as lines of text.

use matrix_client::{Agreement, Body, Client, Draft, Hold, Listener, Origin, Room, Shown, Stage, Warning};

/// So many members name a room that has no name.
const NAMED_MEMBERS: usize = 3;
/// So many characters of its transaction, which is random, are the name of a draft: 48 bits.
const NAME: usize = 8;
/// So much of what a server says about an error is shown.
const LONGEST_QUOTE: usize = 200;

/// Text of others for a sentence of this program. What stands in backquotes there is a command to type, and only this program proposes one.
pub fn cited(text: &str) -> String {
    safe(text).replace('`', "'")
}

/// The server's own words, which nobody should take for ours.
pub fn quoted(text: &str) -> String {
    let start: String = text.chars().take(LONGEST_QUOTE).collect();
    format!("\"{}\"", cited(&start).replace('"', "'"))
}

/// Text of others, without what could move the cursor, change colours, turn the direction of the line around or hide in it.
pub fn safe(text: &str) -> String {
    text.chars().map(|c| if is_harmless(c) { c } else { '\u{fffd}' }).collect()
}

fn is_harmless(c: char) -> bool {
    let turns_text_around = matches!(c, '\u{200e}' | '\u{200f}' | '\u{061c}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}');
    let is_invisible = matches!(c, '\u{ad}' | '\u{34f}' | '\u{115f}' | '\u{1160}' | '\u{17b4}' | '\u{17b5}' | '\u{180e}' | '\u{200b}'
        | '\u{2060}'..='\u{206f}' | '\u{2800}' | '\u{3164}' | '\u{feff}' | '\u{ffa0}' | '\u{fff0}'..='\u{fffb}' | '\u{1d159}'
        | '\u{1d173}'..='\u{1d17a}' | '\u{e0000}'..='\u{e0fff}');
    !c.is_control() && !turns_text_around && !is_invisible && !matches!(c, '\u{2028}' | '\u{2029}')
}

pub fn room_line(room: &Room, client: &Client) -> String {
    let lock = if client.is_encrypted(&room.id) { "encrypted" } else { "NOT encrypted" };
    let unread = if room.unread.is_empty() { String::new() } else { format!(", {} new", room.unread.len()) };
    format!("{}  {} ({} members, {lock}{unread})", safe(&room.id), safe(&title(room, client)), room.members.len())
}

/// Its name, its alias, or who is in it, as `pasteable`.
pub fn title(room: &Room, client: &Client) -> String {
    if let Some(name) = room.name.as_ref().or(room.alias.as_ref()) {
        return pasteable(name);
    }
    let others: Vec<&str> = room.members.iter().map(|member| member.user.as_str()).filter(|user| *user != client.user()).collect();
    if others.is_empty() {
        return "only you".to_string();
    }
    let named = pasteable(&others.iter().take(NAMED_MEMBERS).copied().collect::<Vec<&str>>().join(", "));
    if others.len() > NAMED_MEMBERS { format!("{named} and {} more", others.len() - NAMED_MEMBERS) } else { named }
}

/// Text of others that a person may put between single quotes in a shell, with characters that look alike in place of two: a quote would end theirs, so
/// that the rest is a command, and in some shells a backslash keeps theirs from ending it. PowerShell takes the curly ones for quotes too.
pub fn pasteable(text: &str) -> String {
    let lookalike = |c| match c {
        '\'' | '\u{2018}'..='\u{201b}' => '\u{2bc}',
        '\\' => '\u{2216}',
        _ => c,
    };
    text.chars().map(lookalike).collect()
}

/// One line, and one more for each further line of the message. What the origin is stands in front of everything that somebody else wrote.
pub fn lines(message: &Shown) -> Vec<String> {
    let origin = match &message.origin {
        Origin::Open => "NOT encrypted".to_string(),
        Origin::Own => "encrypted, by this device".to_string(),
        Origin::Unverified(device) => format!("encrypted, device {} not verified", safe(device)),
        Origin::Stranger => "encrypted, by a device that is NOT known as the sender's".to_string(),
        Origin::Unknown => "encrypted".to_string(),
    };
    let body = match &message.body {
        Body::Text(text) => text.clone(),
        Body::Other(kind) => format!("({kind})"),
        Body::NoKey => "(can't be read yet: its key has not come)".to_string(),
        Body::BeforeLogin => "(can't be read: it is from before this login, and nobody sends its key any more)".to_string(),
        Body::Withheld(code) => format!("(can't be read: {})", refused_key(code)),
        Body::TooEarly => "(can't be read: it was written before we got the key)".to_string(),
        Body::Unreadable(why) => format!("(can't be read: {why})"),
    };
    let mut parts = body.split('\n');
    let first = parts.next().unwrap_or("");
    let mut lines = vec![format!("{} [{origin}] {} {} {}", minute(message.time), safe(&message.room), safe(&message.sender), safe(first))];
    for part in parts {
        lines.push(format!("    {}", safe(part)));
    }
    lines
}

/// What the code of a withheld key means. It came without encryption, so it is the server's word that the sender said so.
fn refused_key(code: &str) -> String {
    match code {
        "m.unverified" => "its sender gives no keys to devices that are not verified, as this one is".to_string(),
        "m.blacklisted" => "its sender has blocked this device".to_string(),
        "m.unauthorised" => "its sender says that this device may not read it".to_string(),
        _ => format!("its sender gives this device no key, with the reason {}", quoted(code)),
    }
}

/// Milliseconds since 1970 as `2026-12-25 03:10`, in UTC.
fn minute(time: u64) -> String {
    let minutes = time / 60_000;
    let (year, month, day) = date(minutes / 1440);
    format!("{year:04}-{month:02}-{day:02} {:02}:{:02}", minutes / 60 % 24, minutes % 60)
}

/// The day that comes so many days after 1970-01-01. Years are counted from March here, so that a leap day is the last one.
fn date(days: u64) -> (u64, u64, u64) {
    let days = days + 719_468;
    let (era, day_of_era) = (days / 146_097, days % 146_097);
    let year_of_era = (day_of_era - day_of_era / 1460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let shifted_month = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * shifted_month + 2) / 5 + 1;
    let month = if shifted_month < 10 { shifted_month + 3 } else { shifted_month - 9 };
    let year = era * 400 + year_of_era + if month <= 2 { 1 } else { 0 };
    (year, month, day)
}

/// Of the message with this transaction. It stays the same as long as the message waits.
pub fn name(transaction: &str) -> &str {
    transaction.get(..NAME).unwrap_or(transaction)
}

/// The draft with where it stands, by its first line.
pub fn draft_line(draft: &Draft) -> String {
    let stage = match &draft.stage {
        Stage::Ready | Stage::Waiting if draft.may_have_arrived => "not confirmed",
        Stage::Ready | Stage::Waiting => "not sent",
        Stage::Held(_) => "held",
        Stage::Refused(_) => "refused",
    };
    let first = draft.text.split('\n').next().unwrap_or("");
    let more = if first.len() < draft.text.len() { " ..." } else { "" };
    format!("{} [{stage}] {} {}{more}", name(&draft.transaction), safe(&draft.room), safe(first))
}

/// Why it does not go on by itself, and what the person can do. `None` if it does. Who is asked about is in `question`.
pub fn hindrance(draft: &Draft, client: &Client) -> Option<String> {
    let (name, room) = (name(&draft.transaction), safe(&draft.room));
    let doubt = if draft.may_have_arrived { ". It may be on the server already, and nothing changes that one" } else { "" };
    let hold = match &draft.stage {
        Stage::Ready | Stage::Waiting => return None,
        Stage::Refused(refused) => {
            let (status, code, reason) = (refused.status, quoted(&refused.code), quoted(&refused.reason));
            return Some(format!("message {name} for {room} is refused: {status} {code} {reason}{doubt}. `matrix retry {name}` tries again"));
        }
        Stage::Held(hold) => hold,
    };
    let mut reasons = objections(hold);
    let mut ways = Vec::new();
    if hold.needs_agreement {
        // The list is known once the server was asked.
        let number = open_question(client, &draft.room).map(|agreement| format!(" (list {})", agreement.number)).unwrap_or_default();
        reasons.insert(0, format!("you did not agree to everybody who can read there{number}"));
        ways.push(match open_question(client, &draft.room) {
            Some(agreement) => format!("{} agrees to them", agree_call(agreement)),
            None => "`matrix agree` with the room shows them".to_string(),
        });
    }
    if reasons.is_empty() {
        reasons.push("whoever was new there has left again".to_string());
        ways.push(format!("`matrix retry {name}` sends it"));
    } else if reasons.len() > ways.len() {
        ways.push(format!("`matrix retry {name} --anyway` sends it all the same"));
    }
    ways.push(format!("`matrix drop {name}` gives it up"));
    Some(format!("message {name} for {room} is held: {}{doubt}. {}", reasons.join(", and "), ways.join(", ")))
}

/// What the person agrees to with `--anyway`.
pub fn objections(hold: &Hold) -> Vec<String> {
    let mut reasons = Vec::new();
    if hold.may_come_twice {
        reasons.push("it may have arrived where the server can read it, and since the room is encrypted now, it could arrive twice".to_string());
    }
    if hold.is_unread {
        reasons.push("no device of the others there can read it".to_string());
    }
    if !hold.newcomers.is_empty() {
        reasons.push(format!("{} joined after it was written", cited(&hold.newcomers.join(", "))));
    }
    reasons
}

/// What is still to be answered for a room.
pub fn open_question<'a>(client: &'a Client, room: &str) -> Option<&'a Agreement> {
    client.agreement(room).filter(|agreement| !agreement.asked.is_empty())
}

/// The library takes no id of a room that means anything to a shell between single quotes.
pub fn agree_call(agreement: &Agreement) -> String {
    format!("`matrix agree '{}' {}`", safe(&agreement.room), agreement.number)
}

/// Whom the person is asked about.
pub fn question(agreement: &Agreement, client: &Client) -> String {
    let (room, number) = (safe(&agreement.room), agreement.number);
    let begin = if agreement.agreed.is_empty() { "you agreed to nobody there yet" } else { "these are new there" };
    let rows = listener_lines(&agreement.asked, client).join("\n");
    format!("list {number}, who can read in {room}: {begin}\n{rows}")
}

/// One line for each person and each device, with the key that people compare.
pub fn listener_lines(listeners: &[Listener], client: &Client) -> Vec<String> {
    let line = |listener: &Listener| match listener {
        Listener::Person(user) => format!("    {}", cited(user)),
        Listener::OnDevice { user, id, .. } => {
            let whose = if user == client.user() { "you" } else { user.as_str() };
            let key = client.devices().iter().find(|device| device.user == *user && device.id == *id);
            let key = key.map(|device| matrix_encoding::to_base64(&device.signing)).unwrap_or_default();
            format!("    {}, device {}, key {key}", cited(whose), cited(id))
        }
    };
    listeners.iter().map(line).collect()
}

pub fn warning_line(warning: &Warning) -> String {
    let about = |user: &str, device: &str, what: &str| format!("device {device} of {user} {what}");
    cited(&match warning {
        Warning::NewDevice { user, device } => about(user, device, "is new. In encrypted rooms it gets no key before you agree to it"),
        Warning::UnsignedKeys { user, device } => about(user, device, "shows keys without a right signature. They are not used"),
        Warning::DoubledKey { user, device, other } => about(user, device, &format!("shows the key of device {other}. It is not used")),
        Warning::ChangedKeys { user, device } => {
            about(user, device, "shows OTHER keys than before. The new ones are not used, and messages go on under the old ones")
        }
        Warning::NoOneTimeKey { user, device } => about(user, device, "has no usable one-time key, so it can't read the next message"),
        Warning::CannotRead { room, transaction, users } => {
            format!("message {} is in {room}, but these members have no device that can read it: {}", name(transaction), users.join(", "))
        }
        Warning::DroppedKeys { user, is_from_known_device } => {
            let whose = match user {
                None => "people who are in no room with you".to_string(),
                Some(user) if *is_from_known_device => user.clone(),
                Some(user) => format!("{user}, from devices that are not known as theirs,"),
            };
            format!("more room keys came in the name of {whose} than are kept. The oldest of these are dropped, and what was written with them can't be read any more")
        }
        Warning::Gap { room } => format!("there are older messages in {room} that are not shown here: read the room to see them"),
        Warning::BadRoomName => "the server names a room in a way that no room is named. It is left out".to_string(),
        Warning::Invited { room, by } => format!("{by} invites you to {room}. This program can't join: do that in another client, or never mind it"),
        Warning::Removed { room, by: Some(by) } => format!("{by} removed you from {room}. Nothing more comes from there"),
        Warning::Removed { room, by: None } => format!("the server says that you are no longer in {room}. Nothing more comes from there"),
        Warning::OldState => "the saved state is an OLD COPY: this device has already sent messages that it does not know of. New keys are made for the next messages. \
            What was sent since that copy was made may be unreadable for the others, and what came since then for you"
            .to_string(),
        Warning::More => "there were more warnings than are kept".to_string(),
    })
}
