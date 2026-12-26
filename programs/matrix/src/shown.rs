//! Rooms and messages as lines of text.

use matrix_client::{Agreement, Body, CannotSign, Client, Device, Draft, Hold, Listener, Origin, Room, Shown, Stage, Warning};
use matrix_encoding::to_base64;

/// So many members name a room that has no name.
const NAMED_MEMBERS: usize = 3;
/// So many characters of its transaction, which is random, are the name of a draft: 39 bits.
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

/// The id of a user or a device. The specification has only ASCII there, and anything else could look like another id or like nothing: it is shown as its
/// number.
pub fn id(text: &str) -> String {
    text.chars().map(|c| if c.is_ascii_graphic() { c.to_string() } else { format!("<U+{:04X}>", c as u32) }).collect()
}

fn ids(users: &[String]) -> String {
    users.iter().map(|user| id(user)).collect::<Vec<String>>().join(", ")
}

/// The same for a user in a list, where nobody may look like a word of ours.
fn listed_user(user: &str) -> String {
    if user.starts_with('@') { id(user) } else { format!("{} (not a right id)", id(user)) }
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
        Origin::Unverified(device) => format!("encrypted, device {} not verified", id(device)),
        Origin::Unsigned(device) => format!("encrypted, device {} NOT signed by its owner", id(device)),
        Origin::Stranger => "encrypted, by a device that is NOT known as the sender's".to_string(),
        Origin::Backup => "encrypted, backup key, sender NOT verified".to_string(),
        Origin::Unknown => "encrypted".to_string(),
    };
    let body = match &message.body {
        Body::Text(text) => text.clone(),
        Body::Other(kind) => format!("({kind})"),
        Body::NoKey => "(can't be read yet: this device does not have its key)".to_string(),
        Body::LostKey => "(can't be read yet: its key may have been in a letter that could not be read)".to_string(),
        Body::BeforeLogin => "(can't be read: it is from before this login. Try `matrix.sh restore` if you have a backup)".to_string(),
        Body::Withheld(code) => format!("(can't be read: {})", refused_key(code)),
        Body::TooEarly => "(can't be read: it was written before we got the key)".to_string(),
        Body::Unreadable(why) => format!("(can't be read: {why})"),
    };
    let body = match &message.body {
        Body::Text(_) => body,
        _ => format!("{body} {}", id(&message.event)),
    };
    let mut parts = body.split('\n');
    let first = parts.next().unwrap_or("");
    let mut lines = vec![format!("{} [{origin}] {} {} {}", minute(message.time), safe(&message.room), id(&message.sender), safe(first))];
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
    let is_gone = client.rooms().iter().all(|known| known.id != draft.room);
    let hold = match &draft.stage {
        Stage::Ready | Stage::Waiting => {
            let before = self::name(&held_before(draft, client)?.transaction);
            return Some(format!("message {name} for {room} goes after message {before}, which is held"));
        }
        Stage::Held(_) | Stage::Refused(_) if is_gone => {
            return Some(format!("message {name} for {room} can't go out: you are no longer in that room{doubt}. `matrix drop {name}` gives it up"));
        }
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
        let list = open_question(client, &draft.room).map(|agreement| format!(" (list {})", agreement.name)).unwrap_or_default();
        reasons.insert(0, format!("you did not agree to everybody who can read there{list}"));
        ways.push(match open_question(client, &draft.room) {
            Some(agreement) => format!("{} agrees to them", agree_call(agreement)),
            None => "`matrix agree` with the room shows them".to_string(),
        });
    }
    if let Some(moved) = &hold.moved {
        let called = cited(&moved.called);
        reasons.insert(0, format!("\"{called}\" led to {} the last time, and leads to {room} now", safe(&moved.from)));
        ways.insert(0, format!("`matrix agree '{room}' {}` says that {room} is right", moved.name));
    }
    if reasons.is_empty() {
        let whom = if client.is_encrypted(&draft.room) { "to whom you did not agree" } else { "who joined after it was written" };
        reasons.push(format!("nobody is left there {whom}"));
        ways.push(format!("`matrix retry {name}` sends it"));
    } else if reasons.len() > ways.len() {
        if hold.is_unread {
            // Perhaps only the answer with the keys was lost.
            ways.push(format!("`matrix retry {name}` asks once more for their keys"));
        }
        ways.push(format!("`matrix retry {name} --anyway` sends it all the same"));
    }
    ways.push(format!("`matrix drop {name}` gives it up"));
    Some(format!("message {name} for {room} is held: {}{doubt}. {}", reasons.join(", and "), ways.join(", ")))
}

/// Why some members of the room get no key now, or nothing if there are none.
pub fn unknown_devices(users: &[String]) -> String {
    if users.is_empty() {
        return String::new();
    }
    format!(", and did not say which devices these have now, so they get no key yet: {}", ids(users))
}

/// The older message for the same room that this one waits behind, if that needs the person's word.
pub fn held_before<'a>(draft: &Draft, client: &'a Client) -> Option<&'a Draft> {
    let older = client.drafts().iter().take_while(|older| older.transaction != draft.transaction);
    older.filter(|older| older.room == draft.room).find(|older| matches!(older.stage, Stage::Held(_)))
}

/// What the person agrees to with `--anyway`.
pub fn objections(hold: &Hold) -> Vec<String> {
    let mut reasons = Vec::new();
    if hold.may_come_twice {
        reasons.push("it may have arrived where the server can read it, and since the room is encrypted now, it could arrive twice".to_string());
    }
    if hold.is_late {
        reasons.push("it may have arrived, and after so long a time the server may take it a second time: `matrix read` finds it if it is there, with a COUNT that goes back so far".to_string());
    }
    if hold.is_unread {
        reasons.push("no device of the others there can read it".to_string());
    }
    if !hold.newcomers.is_empty() {
        reasons.push(format!("{} joined after it was written", cited(&ids(&hold.newcomers))));
    }
    reasons
}

/// What is still to be answered for a room.
pub fn open_question<'a>(client: &'a Client, room: &str) -> Option<&'a Agreement> {
    client.agreement(room).filter(|agreement| !agreement.asked.is_empty())
}

/// The library takes no id of a room that means anything to a shell between single quotes.
pub fn agree_call(agreement: &Agreement) -> String {
    format!("`matrix agree '{}' {}`", safe(&agreement.room), agreement.name)
}

/// Whom the person is asked about, after how many there are in all.
pub fn question(agreement: &Agreement, client: &Client) -> String {
    let (room, name) = (safe(&agreement.room), &agreement.name);
    let begin = if agreement.agreed.is_empty() { "You agreed to nobody there yet" } else { "Not agreed to yet" };
    let rows = listener_lines(&agreement.asked, &agreement.agreed, client).join("\n");
    let total = count(&client.listeners(&agreement.room).agreed, &agreement.asked, &agreement.agreed);
    format!("list {name}, who can read in {room}: {total}. {begin}:\n{rows}")
}

/// Such as `12 people, 31 devices (1 new)`. Whoever is asked about is new, unless they stand among those of `before` in another way.
pub fn count(agreed: &[Listener], asked: &[Listener], before: &[Listener]) -> String {
    let is_person = |listener: &&Listener| matches!(listener, Listener::Person(_) | Listener::Master { .. });
    let all = [agreed, asked].concat();
    let new: Vec<Listener> = asked.iter().filter(|listener| !before.iter().any(|known| is_same(listener, known))).cloned().collect();
    let part = |all: usize, new: usize, one: &str, more: &str| {
        let what = if all == 1 { one } else { more };
        if new == 0 { format!("{all} {what}") } else { format!("{all} {what} ({new} new)") }
    };
    let (people, new_people) = (all.iter().filter(is_person).count(), new.iter().filter(is_person).count());
    let (devices, new_devices) = (all.len() - people, new.len() - new_people);
    let devices = part(devices, new_devices, "device", "devices");
    if people == 0 { devices } else { format!("{}, {devices}", part(people, new_people, "person", "people")) }
}

/// Whether both are the same person, or the same device with the same key.
fn is_same(one: &Listener, other: &Listener) -> bool {
    match (device_of(one), device_of(other)) {
        (None, None) => one.user() == other.user(),
        (one, other) => one == other,
    }
}

fn device_of(listener: &Listener) -> Option<(&String, &String, &[u8; 32])> {
    match listener {
        Listener::OnDevice { user, id, identity } | Listener::WithOwner { user, id, identity } => Some((user, id, identity)),
        Listener::Person(_) | Listener::Master { .. } => None,
    }
}

/// One line for each person and each device, with the key that people compare. `before` are those to whom the person had agreed.
pub fn listener_lines(listeners: &[Listener], before: &[Listener], client: &Client) -> Vec<String> {
    let line = |listener: &Listener| match listener {
        Listener::Person(user) => format!("    {}", cited(&listed_user(user))),
        Listener::Master { user, key } => {
            let is_changed = client.owner(user).is_some_and(|owner| owner.before.is_some_and(|before| before != *key));
            let had_none = before.contains(&Listener::Person(user.clone()));
            let change = if is_changed {
                ". This is ANOTHER master key than before: ask them whether it is theirs"
            } else if had_none {
                ". They have a master key now, and had none when you agreed to them"
            } else {
                ""
            };
            format!("    {}, with every device that they sign, master key {}{change}", cited(&listed_user(user)), to_base64(key))
        }
        Listener::OnDevice { user, id, .. } | Listener::WithOwner { user, id, .. } => {
            let whose = if user == client.user() { "you".to_string() } else { listed_user(user) };
            let device = client.devices().iter().find(|device| device.user == *user && device.id == *id);
            let key = device.map(|device| to_base64(&device.signing)).unwrap_or_default();
            // Whoever signs their devices has left this one out, or somebody else has added it.
            let is_unsigned = client.owner(user).is_some() && !device.is_some_and(|device| client.is_signed_by_owner(device));
            let sign = match listener {
                Listener::WithOwner { .. } => ", which they signed",
                _ if is_unsigned => ", NOT signed by its owner",
                _ => "",
            };
            format!("    {}, device {}, key {key}{sign}", cited(&whose), cited(&self::id(id)))
        }
    };
    listeners.iter().map(line).collect()
}

/// This user and this device, with what others compare. Whose word the master key is stands beside it.
pub fn own_lines(client: &Client) -> Vec<String> {
    let mut lines = vec![format!("you are {}, on device {} with key {}", id(client.user()), id(client.device()), to_base64(&client.signing_key()))];
    let Some(owner) = client.owner(client.user()) else {
        lines.push("the server shows no master key of yours".to_string());
        return lines;
    };
    let whose = if client.is_own_master_shown() {
        "your master key is"
    } else {
        "NOT shown to be yours, only the server says so: master key"
    };
    let sign = if client.is_signed() { "It has signed this device" } else { "It has NOT signed this device: `matrix verify` does that" };
    lines.push(format!("{whose} {}. {sign}", to_base64(&owner.master)));
    lines
}

pub fn own_device_line(device: &Device) -> String {
    format!("    device {}, key {}", id(&device.id), to_base64(&device.signing))
}

/// Why this device can't be signed, and what the person can do.
pub fn cannot_sign(reason: CannotSign) -> String {
    format!("{}. Nothing was signed", trouble_of_storage(reason))
}

/// Why the backup stays closed. `None` if the recovery key is right.
pub fn cannot_open(reason: Option<CannotSign>) -> String {
    match reason {
        Some(reason) => format!("{}. Nothing was restored", trouble_of_storage(reason)),
        None => "the recovery key is right, but what your secret storage has does not open this backup. It belongs to another one, or is damaged. \
                 Let another client that is verified set up the backup again. Nothing was restored"
            .to_string(),
    }
}

fn trouble_of_storage(reason: CannotSign) -> &'static str {
    match reason {
        CannotSign::NoCrossSigning => {
            "the server shows no keys for your account that could sign this device. Turn on cross-signing in another client, and then come back"
        }
        CannotSign::NotStored => {
            "your secret storage has no self-signing key under this recovery key. Let another client that is verified set up the recovery again"
        }
        CannotSign::NoRecoveryKey => "this is no recovery key, or a character of it is wrong or missing. Read it again and repeat the call",
        CannotSign::OnlyRecoveryKey => {
            "this is no recovery key. Your secret storage was made with a passphrase, which this program does not take. It has a recovery key too, \
             which was shown when it was made. If that is lost, make a new one in another client"
        }
        CannotSign::WrongRecoveryKey => {
            "this is a recovery key, but it does not open your secret storage. A newer one may have taken its place: use that one"
        }
        CannotSign::Damaged => "your secret storage has something that this program can't read. Let another client that is verified set up the recovery again",
        CannotSign::OtherSelfSigning => {
            "the self-signing key in your secret storage is NOT the one that the server shows for you. Somebody has replaced one of them. If it was not \
             you, the server or somebody with your password shows false keys. If it was, let that client set up the recovery again"
        }
        CannotSign::OtherMaster => {
            "the master key in your secret storage is NOT the one that the server shows for you. Somebody has replaced one of them. If it was not you, \
             the server or somebody with your password shows false keys. If it was, let that client set up the recovery again"
        }
        CannotSign::UnprovedMaster => {
            "the server shows ANOTHER master key than the one that matrix verify found to be yours, and your secret storage does not have it. If it was not \
             you who made new keys, the server or somebody with your password shows false ones. If it was, let that client set up the recovery again"
        }
    }
}

pub fn warning_line(warning: &Warning, client: &Client) -> String {
    let about = |user: &str, device: &str, what: &str| format!("device {} of {} {what}", id(device), id(user));
    cited(&match warning {
        Warning::NewDevice { user, device } => {
            let known = client.devices().iter().find(|known| known.user == *user && known.id == *device);
            let what = match known {
                Some(known) if client.is_vouched_for(known) => "to the master key of its owner, who signed it",
                Some(known) if client.is_signed_by_owner(known) => "to it, or before matrix verify shows that you have signed it",
                _ => "to it",
            };
            about(user, device, &format!("is new. In encrypted rooms it gets no key before you agree {what}"))
        }
        Warning::UnsignedKeys { user, device } => about(user, device, "shows keys without a right signature. They are not used"),
        Warning::DoubledKey { user, device, other } => about(user, device, &format!("shows the key of device {}. It is not used", id(other))),
        Warning::ChangedKeys { user, device } => {
            about(user, device, "shows OTHER keys than before. The new ones are not used, and messages go on under the old ones")
        }
        Warning::NamedLikeKey { user, device } => {
            about(user, device, "is named like a key of its owner, as no right device is. It is not used, and whoever added it may want to be taken for them")
        }
        Warning::ChangedMaster { user } if user == client.user() => "YOUR master key is ANOTHER ONE than before. If you have made new keys, run matrix verify \
            again. If not, somebody else shows theirs in your name: check your account in another client. Until then this device asks you about each of your others"
            .to_string(),
        Warning::ChangedMaster { user } => format!(
            "the master key of {} is ANOTHER ONE than before. They have made new keys, or somebody else shows theirs in that name: ask them. \
             In encrypted rooms with them nothing goes out before you agree to it",
            id(user)
        ),
        Warning::WrongMaster { user } => {
            format!("the server shows keys for {} that DON'T belong together. They are not used, and the last right ones count", id(user))
        }
        Warning::NoOneTimeKey { user, device } => about(user, device, "has no usable one-time key, so it can't read the next message"),
        Warning::CannotRead { room, transaction, users } => {
            let (own, others): (Vec<String>, Vec<String>) = users.iter().cloned().partition(|user| user == client.user());
            let mut left_out = Vec::new();
            if !others.is_empty() {
                left_out.push(format!("these members have no device that can read it: {}", ids(&others)));
            }
            if !own.is_empty() {
                left_out.push("your other devices can't read it".to_string());
            }
            // A warning can come again after the server has answered, and then this is over.
            let mut unknown = client.members_unknown(room);
            unknown.retain(|user| users.contains(user));
            let reason = if unknown.is_empty() {
                String::new()
            } else {
                format!(". The server does not say which devices these have now, so they get no key until it does: {}", ids(&unknown))
            };
            format!("message {} is in {room}, but {}{reason}", name(transaction), left_out.join(", and "))
        }
        Warning::DroppedKeys { user, is_from_known_device } => {
            let whose = match user {
                None => "people who are in no room with you".to_string(),
                Some(user) if *is_from_known_device => id(user),
                Some(user) => format!("{}, from devices that are not known as theirs,", id(user)),
            };
            format!("more room keys came in the name of {whose} than are kept. The oldest of these are dropped, and what was written with them can't be read any more")
        }
        Warning::LostLetter { user, device, since } => {
            let is_listed = client.devices().iter().any(|known| known.user == *user && known.id == *device && known.is_listed);
            let (when, whose) = (minute(*since), format!("device {} of {}", id(device), id(user)));
            if client.is_read_again(user, device) {
                return cited(&format!(
                    "at {when} UTC, a letter from {whose} could not be read here. Such letters bring the keys of messages, so some messages from that device may stay \
                     unreadable: ask their sender for what you miss. Newer letters from it can be read again"
                ));
            }
            let what_next = if is_listed {
                "This program begins a new session with that device by itself, at most once an hour, and asks it for the missing keys. Some programs give no \
                 key twice: then its messages can be read again from the room's next key on, after 100 messages or a week if the room does not say otherwise"
            } else {
                "The server no longer lists that device, so it can't be asked for them"
            };
            format!(
                "since {when} UTC, letters from {whose} can't be read here. Such letters bring the keys of messages, so some messages from that device may stay \
                 unreadable: ask their sender for what you miss. One of you may have gone back to an old copy, or the server has changed letters or made them \
                 up. {what_next}"
            )
        }
        Warning::Gap { room } => format!("there are older messages in {room} that are not shown here: read the room to see them"),
        Warning::LeftUnread { room, count } => {
            let messages = if *count == 1 { "1 new message".to_string() } else { format!("{count} new messages") };
            format!("nobody has seen {messages} in {room} before you left it: read the room by its id, as long as the server still shows it")
        }
        Warning::Uncounted { room } => {
            format!("more new messages are in {room} than are counted. The oldest will not be shown by themselves: read the room to see them")
        }
        Warning::BadRoomName => "the server names a room in a way that no room is named. It is left out".to_string(),
        Warning::Invited { room, by } => format!("{} invites you to {room}. This program can't join: do that in another client, or never mind it", id(by)),
        Warning::Removed { room, by: Some(by) } => format!("{} removed you from {room}. Nothing more comes from there", id(by)),
        Warning::Removed { room, by: None } => format!("the server says that you are no longer in {room}. Nothing more comes from there"),
        Warning::OldState => "the saved state is an OLD COPY: this device has already sent messages that it does not know of. New keys are made for the next messages. \
            What was sent since that copy was made may be unreadable for the others, and what came since then for you. \
            You may have lost unsent drafts. Check the room and your own records before writing again"
            .to_string(),
        Warning::More => "there were more warnings than are kept".to_string(),
    })
}

/// One JSON object per event. Keep the original text out of the terminal.
pub fn print_events(messages: &[Shown]) -> Result<(), String> {
    use coilson::{Json, Number};
    use std::io::{self, Write};

    let mut output = io::stdout().lock();
    for message in messages {
        let (origin, device) = match &message.origin {
            Origin::Open => ("open", Json::Null),
            Origin::Own => ("own", Json::Null),
            Origin::Unverified(id) => ("unverified", Json::String(id.clone())),
            Origin::Unsigned(id) => ("unsigned", Json::String(id.clone())),
            Origin::Stranger => ("stranger", Json::Null),
            Origin::Backup => ("backup", Json::Null),
            Origin::Unknown => ("unknown", Json::Null),
        };
        let (kind, body, detail) = match &message.body {
            Body::Text(text) => ("text", Json::String(text.clone()), Json::Null),
            Body::Other(name) => ("other", Json::Null, Json::String(name.clone())),
            Body::NoKey => ("no_key", Json::Null, Json::Null),
            Body::LostKey => ("lost_key", Json::Null, Json::Null),
            Body::BeforeLogin => ("before_login", Json::Null, Json::Null),
            Body::Withheld(code) => ("withheld", Json::Null, Json::String(code.clone())),
            Body::TooEarly => ("too_early", Json::Null, Json::Null),
            Body::Unreadable(why) => ("unreadable", Json::Null, Json::String(why.clone())),
        };
        let value = Json::Object(vec![
            ("room".to_string(), Json::String(message.room.clone())),
            ("event".to_string(), Json::String(message.event.clone())),
            ("sender".to_string(), Json::String(message.sender.clone())),
            ("time".to_string(), Json::Number(Number::from(message.time))),
            ("origin".to_string(), Json::String(origin.to_string())),
            ("device".to_string(), device),
            ("kind".to_string(), Json::String(kind.to_string())),
            ("body".to_string(), body),
            ("detail".to_string(), detail),
        ]);
        let mut row = coilson::write(&value);
        row.push(b'\n');
        output.write_all(&row).map_err(|error| format!("the output can't be written: {error}"))?;
    }
    output.flush().map_err(|error| format!("the output can't be written: {error}"))
}
