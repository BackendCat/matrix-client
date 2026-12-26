# One bot in one quiet encrypted test room

Use `ping.py` with Python 3.11 or later on Linux.
It answers a literal `!ping` with `pong` and a reference to the request.
The reference is the SHA-256 of the UTF-8 room id, a zero byte and the
UTF-8 event id, in lower-case hex. It is public. The bot accepts messages
from known devices without authenticating the person. Never attach a
shell, private data or a privileged action to this example.

## Start

Start in the unpacked release directory. If you already ran the login
example in the README, the folders below select a separate login.
Replace the server, user and room id with the values for your test.

Make a separate test account. Use another client to set up cross-signing
and secret storage and to join the room. Save the recovery key privately.
In a source checkout the example is in `examples/`. Keep the state
on a private disk.
It contains the login token and keys in the clear.

```sh
umask 077
export MATRIX_CLIENT_FOLDER="$HOME/.local/state/ping-lab"
export MATRIX_PING_FOLDER="$HOME/.local/state/ping-records"
mkdir -p "$MATRIX_CLIENT_FOLDER" "$MATRIX_PING_FOLDER"
./matrix.sh login https://chat.example bot
./matrix.sh verify
./matrix rooms
room='!replace-with-the-room-id'
./matrix agree "$room"
```

Use the wrapper in a terminal. Wait for each prompt. Verify once per
login. It signs this device. It gives no other person authority.
Compare the people, device keys and master keys with their owners.
Use the list name printed by `agree` only if they match. For example,
replace `k7mq2x` below with that name. Never automate agreement.

```sh
./matrix agree "$room" k7mq2x
python3 ping.py "$PWD/matrix" "$room" --once
python3 ping.py "$PWD/matrix" "$room"
```

From a second account on a known device, send just `!ping`. Look for one
`pong` followed by a long reference. The bot prints no success message. If the sender has a master key, use a device they signed.
If there is no reply, check stderr and `./matrix waiting` before restarting.

The first poll processes up to 100 recent messages, including older
requests. Later polls repeat the window every ten seconds, so a late
room key can make a request readable. Even a read message is in history.
One process holds the bot lock. Each call releases the login before
the next one starts. A running `listen` would hold it.

## Keep it running

- Keep both private folders fixed. Use one pair per bot. Keep the reply
  records outside any restore of the login. A rollback can silently erase
  a draft that never reached the server. Rolling back both folders can
  also cause duplicate replies. A new empty database starts from scratch.
  The table grows by one row per reply. Monitor space, stderr and exit
  status. Treat stderr as private. Check the room on a warning. The example stops on a failed
  call or after a 90 second timeout. Restart it after checking the cause.
- A row marked `sent` means the server accepted the reply or this device
  saw it in history. The requester might still lack its room key. There
  is no acknowledgement of decryption. Check on the receiving device if
  this matters. Never resend on a timer to guess at delivery.
- A new reader can hold a reply. Inspect `./matrix waiting`, the room and
  `./matrix agree "$room"`. Agree only after checking. Agreement can send
  the held reply. Restart with the same folder. The bot records a pending
  event before calling `send`. A stop between those two steps leaves no
  reply. A stop just after sending can leave one. On restart the bot looks
  for its own matching reply before clearing that record. It stops if
  the result is uncertain.
  The warning names the request event. Even if `waiting` is empty, a
  restored login may have erased the draft. Check the room for the
  matching reference and check the reply records.
  Do not erase the database or blindly repeat a send. After resolving an
  intentionally dropped or never submitted reply, an operator can mark
  just that room and event as sent in the stopped bot's replies table to
  skip it. Keep a record of skipped requests.
- A missing last event stops the bot. Inspect `./matrix read "$room" 1000`
  for gaps. Reconcile requests first. Only then remove the row for this
  room from the stopped bot's last table to start another window. Old
  pending replies still need a decision. The first poll and a server
  that omits messages have no reliable gap check. A late key outside
  the window needs manual handling. This is not an exactly-once queue.
- To upgrade, stop the bot, inspect `waiting`, replace the binaries and
  example together, and run once with the same folder. Keep the current
  state. Never roll it back. 0.4.0, 0.5.0, 0.6.0 and 0.6.1 share state format 5.
  After losing the folder use a new login, verify again and reconcile
  old requests manually before starting. Backup keys do not restore
  the reply table or pending messages.
- `logout` removes the Matrix login. The SQLite file and lock belong to
  the example and remain in the reply folder.

## History for a program

Pipe `matrix events '!room-id' 100` into a program. Check the exit status
before acting on any output. Each UTF-8 line ends with LF. Parse JSON,
never split on arbitrary Unicode line breaks or interpret text as terminal
output. The program refuses a terminal. It marks the displayed messages
read, may send waiting messages and uses the same limits as `read`
(default 20, count clamped to 1 through 1000, up to 20 pages).
Results are oldest first in server order. Warnings and continuation
positions go to stderr. After success, look for a whole line matching
`^--before [0-9a-f]{32}$`. Pass the two words as separate arguments after
the count to fetch the preceding batch. Never run stderr as shell code.
Continue even after an empty batch if there is a position. Each login
keeps eight recent positions. The example only polls the latest batch.

An unreadable row with a missing or unsafe sender says `(unknown)` there.
Each object has `room`, `event`, `sender`, `time` in server milliseconds
since the Unix epoch, `origin`, `device`, `kind`, `body` and `detail`.
Use room and event together to identify a message. Never trust a timestamp
to order work. Treat every string as untrusted input.

- Only `kind=text` has a string body. Other kinds have a null body.
  `other`, `withheld` and `unreadable` have a detail string for the type,
  refusal code or problem. `no_key`, `lost_key`, `before_login` and
  `too_early` distinguish other missing text. Otherwise detail is null.
- In room history, plaintext reactions and redactions have `kind=other`.
  Their detail describes the target and, for reactions, the key. These are
  separate events. Text edits also appear as `other` with their proposed
  text and target. They do not change the target or certify its author.
  A later redaction can withdraw a reaction or edit. Do not count
  the lines as votes or treat a reaction as a command.
- `origin=own` means this device. `unverified` and `unsigned` name a device.
  The latter lacks the expected signature. Otherwise device is null.
  `open` is plaintext. `stranger` lacks a matching known device. `backup`
  has no authenticated sender. `unknown` gives no origin assurance.
  Ignore unfamiliar values. The example replies only to `unverified` text.
