//! Transfers of room keys. A restore makes all its requests before it reads anything secret.

use super::shown::cannot_open;
use super::{Failure, KEY_LATER, Session, print, print_messages, refusal, say, secret};
use coilson::Json;
use matrix_http::{Method, encoded};

const VERSION: &str = "/_matrix/client/v3/room_keys/version";
const NO_BACKUP: &str = "the server has no backup of your room keys. Set one up in another client first";

struct Version {
    description: Json,
    target: String,
    count: u64,
}

impl Session {
    fn version(&self) -> Result<Version, String> {
        let reply = self.patient(Method::Get, VERSION, None, 0)?;
        match reply.status {
            404 => return Err(NO_BACKUP.to_string()),
            200 => {}
            _ => return Err(refusal(&reply)),
        }
        let description = reply.json;
        let name = field(&description, "version")?;
        let target = format!("/_matrix/client/v3/room_keys/keys?version={}", encoded(name));
        let count = count(&description)?;
        Ok(Version { description, target, count })
    }

    pub(super) fn restore(&mut self) -> Result<(), Failure> {
        say(KEY_LATER);
        let version = self.version()?;
        let storage = self.storage_description("your account has no secret storage, where the key of the backup would be. Set up recovery in another client first")?;
        let entry = self.stored("m.megolm_backup.v1")?.ok_or(
            "your secret storage does not have the key of the backup. Turn the backup on in another client that still reads your messages".to_string(),
        )?;
        let reply = self.patient(Method::Get, &version.target, None, 0)?;
        if reply.status != 200 {
            return Err(Failure::from(format!("{}. The backup may have changed meanwhile: run `matrix restore` again", refusal(&reply))));
        }
        say("the recovery key opens your room key backup here. It is not kept");
        let recovery = secret("recovery key")?;
        let restored = self.client.recover(&storage, &recovery, &entry, &version.description, &reply.json)
            .ok_or_else(|| cannot_open(storage.objection(&recovery)))?;
        let messages = self.client.news();
        self.save()?;
        let (added, kept, refused) = (restored.added, restored.kept, restored.refused);
        print(&[format!("{added} room keys restored, {kept} were here already. `matrix read ROOM COUNT` shows older messages")])?;
        print_messages(&messages)?;
        if (added + kept + refused) as u64 != version.count {
            return Err(Failure::from("the server did not give as many keys as it counts. What came is kept. Run `matrix restore` again".to_string()));
        }
        if refused > 0 {
            return Err(Failure::from(format!("{refused} of the backup's entries can't be read, and trying again does not help. All others are kept")));
        }
        Ok(())
    }
}

fn field<'a>(object: &'a Json, name: &str) -> Result<&'a str, String> {
    if let Some(Json::String(text)) = object.get(name) {
        if !text.is_empty() && text.len() <= 255 {
            return Ok(text.as_str());
        }
    }
    Err("the backup description is incomplete".to_string())
}

fn count(object: &Json) -> Result<u64, String> {
    if let Some(Json::Number(number)) = object.get("count") {
        if let Some(count) = number.as_u64() {
            return Ok(count);
        }
    }
    Err("the backup has no count of keys".to_string())
}

// The same PUT can go again after a cut, even if only the answer went missing.
// A new version, key or server revision makes every reader due again.
const BATCH: usize = 50;

impl Session {
    /// A failed backup must never make the caller send a message twice. `listen` comes here after each answer, so a trouble is told once.
    pub(super) fn try_backup(&mut self) {
        if self.client.reader_count() == 0 || !self.client.is_own_master_shown() {
            return;
        }
        let trouble = match self.upload(false) {
            Ok(_) => String::new(),
            // An account that never had one lacks nothing.
            Err(trouble) if trouble.message == NO_BACKUP && self.client.receipt().is_none() => return,
            Err(trouble) => trouble.message,
        };
        if !trouble.is_empty() && trouble != self.backup_trouble {
            say(&format!("new room keys are NOT in your backup: {trouble}"));
        }
        self.backup_trouble = trouble;
    }

    pub(super) fn backup(&mut self) -> Result<(), Failure> {
        let sent = self.upload(true)?;
        if sent == 0 {
            return Ok(print(&["there are no room keys here to upload".to_string()])?);
        }
        Ok(print(&[format!("the server acknowledged a backup request for {sent} room keys. Only a restore can check what it kept")])?)
    }

    fn upload(&mut self, force: bool) -> Result<usize, Failure> {
        if !self.client.is_own_master_shown() {
            return Err(Failure::from("run `matrix verify` with the recovery key to establish your master key first".to_string()));
        }
        let preference = self.stored("m.key_backup")?;
        if matches!(preference.as_ref().and_then(|entry| entry.get("enabled")), Some(Json::Bool(false))) {
            if force {
                return Err(Failure::from("your account has disabled room key backups".to_string()));
            }
            return Ok(0);
        }
        let version = self.version()?;
        let public = self.client.backup_destination(&version.description)
            .ok_or("your master key did not sign the backup that the server shows. Let another client that is verified set it up again".to_string())?;
        // An old signature stays good, so the server could lead the keys to a backup whose key was stolen.
        if !force && self.client.receipt().is_some_and(|last| last.public != public) {
            return Err(Failure::from(
                "the server shows another backup than the one that got your keys until now. If you or a client of yours made a new one, run `matrix backup`. \
                 If not, it may be an old one whose key somebody has: set up a new backup in another client first"
                    .to_string(),
            ));
        }
        let name = field(&version.description, "version")?;
        let etag = field(&version.description, "etag")?;
        let total = self.client.reader_count();
        let start = match self.client.receipt() {
            Some(last) if !force && last.version == name && last.etag == etag
                && last.count == version.count && last.through <= total => last.through,
            _ => 0,
        };
        let mut at = start;
        let mut previous = version.count;
        while at < total {
            let began = at;
            let end = at.saturating_add(BATCH).min(total);
            let mut rooms: std::collections::BTreeMap<String, Vec<(String, Json)>> = std::collections::BTreeMap::new();
            while at < end {
                let item = self.client.backup_item(&version.description, at).ok_or("could not encrypt a room key".to_string())?;
                let sessions = rooms.entry(item.room).or_default();
                // A second device can claim the same session. Never send duplicate JSON members.
                if sessions.iter().any(|(id, _)| *id == item.id) {
                    break;
                }
                sessions.push((item.id, item.entry));
                at += 1;
            }
            let contents = rooms.into_iter().map(|(room, sessions)| (room, object("sessions", Json::Object(sessions)))).collect();
            let body = object("rooms", Json::Object(contents));
            let reply = self.patient(Method::Put, &version.target, Some(&body), 0)?;
            if reply.status != 200 {
                return Err(Failure::from(format!("{}. `matrix backup` tries again", refusal(&reply))));
            }
            let count = count(&reply.json)?;
            if count < previous || count < (at - began) as u64 {
                return Err(Failure::from("the server counts fewer keys than it got. `matrix backup` sends all of them again".to_string()));
            }
            previous = count;
            self.client.note_receipt(matrix_client::Receipt {
                version: name.to_string(), public, etag: field(&reply.json, "etag")?.to_string(), count, through: at,
            });
            self.save()?;
        }
        Ok(total - start)
    }
}

fn object(key: &str, value: Json) -> Json {
    Json::Object(vec![(key.to_string(), value)])
}
