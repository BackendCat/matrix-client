//! Transfers of room keys. A restore makes all its requests before it reads anything secret.

use super::{Failure, Session, print, print_messages, say, secret};
use coilson::Json;
use matrix_http::{Method, encoded};

const VERSION: &str = "/_matrix/client/v3/room_keys/version";

struct Version {
    description: Json,
    target: String,
    count: u64,
}

impl Session {
    fn version(&self) -> Result<Version, String> {
        let reply = self.server.send(Method::Get, VERSION, Some(self.client.token()), None, 0)?;
        match reply.status {
            404 => return Err("no room key backup. Set up recovery in another client first".to_string()),
            200 => {}
            _ => return Err("could not check the current room key backup".to_string()),
        }
        let description = reply.json;
        let name = field(&description, "version")?;
        let target = format!("/_matrix/client/v3/room_keys/keys?version={}", encoded(name));
        let count = count(&description)?;
        Ok(Version { description, target, count })
    }

    pub(super) fn restore(&mut self) -> Result<(), Failure> {
        let version = self.version()?;
        let storage = self.storage_description("your account has no secret storage")?;
        let entry = self.stored("m.megolm_backup.v1")?.ok_or("your secret storage has no room backup key".to_string())?;
        let reply = self.server.send(Method::Get, &version.target, Some(self.client.token()), None, 0)?;
        if reply.status != 200 {
            return Err(Failure::from("could not fetch the room keys. The backup may have changed. Run `matrix restore` again".to_string()));
        }
        say("the recovery key opens your room key backup here. It is not kept");
        let restored = self.client.recover(&storage, &secret("recovery key")?, &entry, &version.description, &reply.json)
            .ok_or("could not open this backup. Check the recovery key and that the backup belongs to it".to_string())?;
        let messages = self.client.news();
        self.save()?;
        let (added, kept, refused) = (restored.added, restored.kept, restored.refused);
        print(&[format!("{added} room keys restored, {kept} left unchanged, {refused} malformed. Use `matrix read ROOM` for older messages")])?;
        print_messages(&messages)?;
        if refused > 0 || (added + kept) as u64 != version.count {
            return Err(Failure::from("the backup was incomplete or changed. Valid keys were kept. Run `matrix restore` again".to_string()));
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
    /// A failed backup must never make the caller send a message twice.
    pub(super) fn try_backup(&mut self) {
        if self.client.reader_count() == 0 || !self.client.is_own_master_shown() {
            return;
        }
        if let Err(trouble) = self.upload(false) {
            say(&format!("room keys may be missing from your backup. {}. Try `matrix backup`", trouble.message));
        }
    }

    pub(super) fn backup(&mut self) -> Result<(), Failure> {
        let sent = self.upload(true)?;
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
            .ok_or("this backup has no supported key signed by your master key".to_string())?;
        let name = field(&version.description, "version")?;
        let etag = field(&version.description, "etag")?;
        let total = self.client.reader_count();
        let start = match self.client.receipt() {
            Some(last) if !force && last.public == public && last.version == name && last.etag == etag
                && last.count == version.count && last.through <= total => last.through,
            _ => 0,
        };
        let mut at = start;
        while at < total {
            let end = at.saturating_add(BATCH).min(total);
            let mut rooms: std::collections::BTreeMap<String, Vec<(String, Json)>> = std::collections::BTreeMap::new();
            while at < end {
                let item = self.client.backup_item(&version.description, at).ok_or("could not encrypt a room key".to_string())?;
                let sessions = rooms.entry(item.room).or_default();
                // A second device can claim the same session. Never send duplicate JSON members.
                if sessions.iter().any(|(id, _)| *id == item.id) {
                    break;
                }
                sessions.push((item.id, Json::Object(vec![
                    ("first_message_index".to_string(), Json::Number(coilson::Number::from(item.first as u64))),
                    ("forwarded_count".to_string(), Json::Number(coilson::Number::from(0u64))),
                    ("is_verified".to_string(), Json::Bool(false)),
                    ("session_data".to_string(), item.encrypted),
                ])));
                at += 1;
            }
            let contents = rooms.into_iter().map(|(room, sessions)| (room, object("sessions", Json::Object(sessions)))).collect();
            let body = object("rooms", Json::Object(contents));
            let reply = self.server.send(Method::Put, &version.target, Some(self.client.token()), Some(&body), 0)?;
            if reply.status != 200 {
                return Err(Failure::from("the server refused the keys or changed the backup".to_string()));
            }
            let count = count(&reply.json)?;
            if count == 0 {
                return Err(Failure::from("the server still reports an empty backup".to_string()));
            }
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
