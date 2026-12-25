//! Rooms and messages as lines of text.

use matrix_client::{Body, Client, Draft, Origin, Room, Shown, Stage};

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

/// Why it does not go on by itself, and what the person can do. `None` if it does.
pub fn hindrance(draft: &Draft) -> Option<String> {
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
    let (why, option) = match reasons.as_slice() {
        [] => ("whoever joined after it was written has left again".to_string(), ""),
        _ => (reasons.join(", and "), " --anyway"),
    };
    Some(format!("message {name} for {room} is held: {why}{doubt}. `matrix retry {name}{option}` sends it all the same, `matrix drop {name}` gives it up"))
}
