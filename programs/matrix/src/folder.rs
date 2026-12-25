//! The folder with the state. Only its owner can look into it, and only one program at a time uses it.

use std::env;
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, ErrorKind, Write};
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt};
use std::path::PathBuf;

pub struct Folder {
    path: PathBuf,
    /// The lock ends with it.
    _lock: File,
}

impl Folder {
    /// `$MATRIX_CLIENT_FOLDER`, or `matrix-client` where programs keep their state.
    pub fn open() -> Result<Folder, String> {
        let path = place().ok_or_else(|| "neither MATRIX_CLIENT_FOLDER nor HOME is set".to_string())?;
        let trouble = |error: io::Error| format!("{} can't be used: {error}", path.display());
        DirBuilder::new().recursive(true).mode(0o700).create(&path).map_err(trouble)?;
        if fs::metadata(&path).map_err(trouble)?.permissions().mode() & 0o077 != 0 {
            return Err(format!("{} is open to others. Close it first: chmod 700", path.display()));
        }

        let lock = OpenOptions::new().write(true).create(true).mode(0o600).open(path.join("lock")).map_err(trouble)?;
        if lock.try_lock().is_err() {
            return Err("another matrix program runs, perhaps `listen`. Two at once would use the same keys twice".to_string());
        }
        Ok(Folder { path, _lock: lock })
    }

    pub fn name(&self) -> String {
        self.path.display().to_string()
    }

    /// `None` if nothing was ever saved.
    pub fn read(&self) -> Result<Option<Vec<u8>>, String> {
        match fs::read(self.path.join("state")) {
            Ok(bytes) => Ok(Some(bytes)),
            Err(error) if error.kind() == ErrorKind::NotFound => Ok(None),
            Err(error) => Err(format!("the state can't be read: {error}")),
        }
    }

    /// After a crash at any moment there is either the old state or the new one.
    pub fn write(&self, bytes: &[u8]) -> Result<(), String> {
        self.replace(bytes).map_err(|error| format!("the state can't be saved, so nothing is sent: {error}"))
    }

    fn replace(&self, bytes: &[u8]) -> io::Result<()> {
        let new = self.path.join("state.new");
        // One that a crash left behind may have been made with other permissions.
        match fs::remove_file(&new) {
            Err(error) if error.kind() != ErrorKind::NotFound => return Err(error),
            _ => {}
        }
        let mut file = OpenOptions::new().write(true).create_new(true).mode(0o600).open(&new)?;
        file.write_all(bytes)?;
        file.sync_all()?;
        fs::rename(&new, self.path.join("state"))?;
        File::open(&self.path)?.sync_all()
    }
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
