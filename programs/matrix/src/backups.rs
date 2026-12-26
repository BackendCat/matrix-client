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
