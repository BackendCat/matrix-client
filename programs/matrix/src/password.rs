//! Where the password comes from.

use std::io::{self, BufRead, IsTerminal, Write};

/// The bytes of a `struct termios`, the place of its local flags in there, and the flag that shows what is typed.
const SETTINGS_BYTES: usize = 36;
const LOCAL_FLAGS: usize = 12;
const ECHO: u8 = 8;
const TCGETS: u32 = 0x5401;

/// The first line of the input, without its end.
pub fn password() -> Result<String, String> {
    line().map_err(|error| format!("the password can't be read: {error}"))
}

fn line() -> io::Result<String> {
    let is_terminal = io::stdin().is_terminal();
    if is_terminal {
        // The standard library can read a terminal's settings but not change them.
        if shows_what_is_typed() {
            return Err(io::Error::other("the terminal would show it. Run `matrix.sh`, which turns that off meanwhile"));
        }
        write!(io::stderr(), "password: ")?;
    }
    let mut line = String::new();
    let count = io::stdin().lock().read_line(&mut line)?;
    if is_terminal {
        // It only ends the line of the prompt.
        let _ = writeln!(io::stderr());
    }
    if count == 0 {
        return Err(io::Error::other("the input is empty"));
    }
    Ok(line.trim_end_matches(['\n', '\r']).to_string())
}

fn shows_what_is_typed() -> bool {
    let mut settings = [0; SETTINGS_BYTES];
    std::os::linux::ioctl_tcgets(0, TCGETS, &mut settings) != 0 || settings[LOCAL_FLAGS] & ECHO != 0
}
