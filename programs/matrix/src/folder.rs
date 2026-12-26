//! The folder with the state. Only its owner can look into it, and only one program at a time uses it.

use coilson::Json;
use std::env;
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, ErrorKind, Write};
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};

/// Why the folder is not as it should be now. What is said of a message depends on which state the next call will find.
pub enum NotDone {
    /// The state is the one from before.
    Unchanged(String),
    /// The next call finds the change. Only a power cut could still undo it.
    Unsure(String),
}

pub struct Folder {
    path: PathBuf,
    /// The lock ends with it.
    _lock: File,
}

impl Folder {
    /// `$MATRIX_CLIENT_FOLDER`, or `matrix-client` where programs keep their state.
    pub fn open() -> Result<Folder, String> {
        let path = closed_place()?;
        let trouble = |error: io::Error| format!("{} can't be used: {error}", path.display());
        let lock = OpenOptions::new().write(true).create(true).mode(0o600).open(path.join("lock")).map_err(trouble)?;
        if lock.try_lock().is_err() {
            return Err("another matrix program runs, perhaps `listen`. Two at once would use the same keys twice".to_string());
        }
        Ok(Folder { path, _lock: lock })
    }

    /// The name of the folder and what was saved last, also while another program works there. Only for looking: nothing may go out from it.
    pub fn glance() -> Result<(String, Option<Vec<u8>>), String> {
        let path = closed_place()?;
        Ok((path.display().to_string(), saved_in(&path)?))
    }

    pub fn name(&self) -> String {
        self.path.display().to_string()
    }

    /// `None` if nothing was ever saved.
    pub fn read(&self) -> Result<Option<Vec<u8>>, String> {
        saved_in(&self.path)
    }

    /// Removes the state with all keys. The empty folder stays.
    pub fn clear(&self) -> Result<(), NotDone> {
        self.change("removed", || {
            remove(&self.path.join("history.new"))?;
            remove(&self.path.join("history"))?;
            remove(&self.path.join("state.new"))?;
            remove(&self.path.join("state"))
        })
    }

    /// After a crash at any moment there is either the old state or the new one.
    pub fn write(&self, bytes: &[u8]) -> Result<(), NotDone> {
        self.change("saved", || self.replace("state", bytes))
    }

    /// Only local random names reach the command line. No server token or file name.
    pub fn positions(&self) -> Result<Vec<(String, Json)>, String> {
        match fs::read(self.path.join("history")) {
            Err(error) if error.kind() == ErrorKind::NotFound => Ok(Vec::new()),
            Err(error) => Err(format!("history positions can't be read: {error}")),
            Ok(bytes) => match coilson::read(&bytes) {
                Some(Json::Object(entries)) => Ok(entries),
                _ => Err("damaged history positions. Remove only the history file and start again".to_string()),
            },
        }
    }

    pub fn remember(&self, value: Json, previous: Option<&str>) -> Result<String, String> {
        let mut entries = self.positions()?;
        // Keep the position being used even if printing the new name fails.
        if let Some(index) = entries.iter().position(|(name, _)| Some(name.as_str()) == previous) {
            let entry = entries.remove(index);
            entries.insert(0, entry);
        }
        let bytes = randomness::random_key().map_err(|_| crate::no_randomness())?;
        let name = bytes[..16].iter().map(|byte| format!("{byte:02x}")).collect::<String>();
        entries.insert(0, (name.clone(), value));
        entries.truncate(8);
        let saved = coilson::write(&Json::Object(entries));
        self.change("saved", || self.replace("history", &saved)).map_err(|error| match error {
            NotDone::Unchanged(why) | NotDone::Unsure(why) => format!("history position: {why}"),
        })?;
        Ok(name)
    }

    /// The folder is opened first: after the change, only the disk itself can fail.
    fn change(&self, done: &str, change: impl FnOnce() -> io::Result<()>) -> Result<(), NotDone> {
        let unchanged = |error: io::Error| NotDone::Unchanged(format!("the state can't be {done}: {error}"));
        let folder = File::open(&self.path).map_err(unchanged)?;
        change().map_err(unchanged)?;
        folder.sync_all().map_err(|error| NotDone::Unsure(format!("the state is {done}, but a power cut could undo that: {error}")))
    }

    fn replace(&self, name: &str, bytes: &[u8]) -> io::Result<()> {
        let new = self.path.join(format!("{name}.new"));
        // One that a crash left behind may have been made with other permissions.
        remove(&new)?;
        let mut file = OpenOptions::new().write(true).create_new(true).mode(0o600).open(&new)?;
        file.write_all(bytes)?;
        file.sync_all()?;
        fs::rename(&new, self.path.join(name))
    }
}

fn remove(file: &Path) -> io::Result<()> {
    match fs::remove_file(file) {
        Err(error) if error.kind() != ErrorKind::NotFound => Err(error),
        _ => Ok(()),
    }
}

fn saved_in(folder: &Path) -> Result<Option<Vec<u8>>, String> {
    match fs::read(folder.join("state")) {
        Ok(bytes) => Ok(Some(bytes)),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(None),
        Err(error) => Err(format!("the state can't be read: {error}")),
    }
}

/// The folder, which is made if it is not there. Nobody else may look into it.
fn closed_place() -> Result<PathBuf, String> {
    let path = place().ok_or_else(|| "neither MATRIX_CLIENT_FOLDER nor HOME is set".to_string())?;
    let trouble = |error: io::Error| format!("{} can't be used: {error}", path.display());
    let missing: Vec<&Path> = path.ancestors().take_while(|folder| !folder.as_os_str().is_empty() && !folder.exists()).collect();
    DirBuilder::new().recursive(true).mode(0o700).create(&path).map_err(trouble)?;
    // A state in a folder that a power cut takes away is not saved.
    for folder in missing {
        let above = folder.parent().filter(|above| !above.as_os_str().is_empty()).unwrap_or(Path::new("."));
        File::open(above).and_then(|above| above.sync_all()).map_err(trouble)?;
    }
    if fs::metadata(&path).map_err(trouble)?.permissions().mode() & 0o077 != 0 {
        return Err(format!("{} is open to others. Close it first: chmod 700", path.display()));
    }
    Ok(path)
}

fn place() -> Option<PathBuf> {
    if let Some(folder) = env::var_os("MATRIX_CLIENT_FOLDER") {
        return Some(PathBuf::from(folder));
    }
    let state = match env::var_os("XDG_STATE_HOME") {
        Some(state) if !state.is_empty() => PathBuf::from(state),
        _ => PathBuf::from(env::var_os("HOME")?).join(".local/state"),
    };
    Some(state.join("matrix-client"))
}
