# Changelog

## 0.6.2 - 2026-12-26

- Room history shows plaintext reactions, redactions and proposed edits as
  separate events. Before, a reaction was left out and an edit showed only
  its fallback text.
- A message whose answer was lost stays waiting until the server shows it
  with an event id. An event with only the sender and the transaction
  removed it before, and the client said that it was sent.
- Document the root overrides for ratchet and passhash. A project that
  names only Rattle and matrix-client fails before Bazel can load the
  library. The build now checks the example in a separate project.

## 0.6.0 - 2026-12-26

For test accounts only. Continue `read` or `events` with the `--before`
position from standard error, even after 1000 messages or part of a
page. Unreadable messages have ids. Only displayed rows count as read.
The library exposes the same walk through `Client::begin_history` and
`Cursor`. Login format 5 stays the same.

The command asks Linux not to write its memory, with your passwords and
keys, into a crash dump. If Linux refuses, it warns you and continues.
Earlier dumps are left as they are.

## 0.5.0 - 2026-12-26

- A first encrypted message from gomuks could say its key was lost until
  another key arrived. The client now reads the first envelope in the
  field order used by mautrix-go as well.
- `matrix events ROOM [COUNT]` writes JSON Lines to a pipe or file.
  It includes event ids, origins and reasons for unreadable messages.
  It marks messages read and may send waiting messages, like `read`.
- The archive includes [a ping bot](docs/bot.md) for a quiet test room.
  It needs Python 3.11 or later. Keep its reply records separate from
  the login. A rollback can silently erase drafts.
- The library uses ratchet 0.4.1 and passhash 0.3.0. The login still
  uses format 5 and works with 0.4.0. Keep the latest state in place.

## 0.4.0 - 2026-12-26

A new login gets older messages back from the backup of room keys that another client keeps on the server, and its own keys go into that backup.

- **Repaired: a device that somebody took off their account could read on.** If the server could not say which devices they have now, because it failed or
  their own server was away, the next messages still went out with a key that the old device had, and nothing was said. Now nobody of whom the server owes
  that answer gets a key. The message goes to the others, and you are told whom it left out, also if these are your own other devices. Or it waits for the
  next call, if nobody else could read it.
- `restore` fetches the backup, asks for the recovery key of the account's secret storage, and opens the keys here. A message that such a key opens is
  marked "backup key, sender NOT verified", since the server could have made it up.
- After `verify`, the keys of rooms go into the backup by themselves, encrypted to its key, if your master key signed that. `backup` sends all of them again.
  Restored keys never go up.
- If the backup has another key than the last time, nothing goes there before you call `backup`: the server could show an older one whose key was stolen.
- `matrix.sh` keeps what is typed before the question out of the shell and its history, also for `login` and `verify`. Ctrl-Z and Ctrl-\ do nothing there,
  since the first would show the key and the second write it to the disk. For all other calls the script hides nothing any more.
- Proved: what goes into the backup is one room key, encrypted to a key that your master key signed. A restore changes nothing but the restored keys, and
  makes none of them worse. The list of the devices that got a room's key from here misses none, over all calls.
- **There is no way back.** The state has version 5. A login of 0.3.2 or before goes on, but once 0.4.0 has saved it, no older version takes it. 0.3.2 would
  drop restored keys and which backup had yours, and 0.3.1 also the requests for lost keys. `waiting` alone saves nothing.
- For users of the library: new are `Client::recover`, `backup_item`, `backup_destination`, `reader_count`, `receipt`, `note_receipt` and
  `members_unknown`, `SecretStorage::objection` and `Origin::Backup`, for which a `match` needs a new arm.

## 0.3.2 - 2026-12-26

Two faults of 0.3.1:

- One false event of a server was enough to throw away the sessions with all devices: a message in your name that this device never wrote. The state then
  counts as an old copy, and whatever others still wrote in those sessions was lost, with the keys of their messages. Now those sessions stay for reading.
- `retry --anyway` for a message that may be there twice counted for good. If the answer to that try was lost too, a later call could send the message a third
  time without asking, after another hour and a gap. Now it is a yes to one try.

Letters between devices, which bring the keys of messages, are no longer lost without a word:

- If a letter from a device could not be read, it was dropped, and so was every later one from that device, since both sides stayed with the broken session.
  The program said "its key has not come", which was false. This happens if one of the two goes back to an old copy, if the server hands out a one-time key
  twice, or if a session is damaged. Now you are told: which device, since when, what it means, and what you can do.
- A new session begins with that device by itself, with an `m.dummy` in it, as the specification says, at most once an hour. The device is asked for the lost
  keys again (`m.room_key_request`), and an answer from the device that wrote the message is taken (`m.forwarded_room_key`). Some clients, such as matrix-nio
  and mautrix, give no key twice. Then its messages can be read from the room's next key on.
- If another device says in the same way that it could not read ours, it gets the room's key again with your next message.
- Proved: an hour lies between two such sessions with one device, whatever the server sends and whatever calls follow each other, unless the clock is set
  back. No session in which a letter was read is dropped for one that we begin, before the other side writes in it. The first letter of a new session says
  nothing.
- A message without its key says "this device does not have its key", or that the key may have been in a letter that could not be read. If you look for the
  old text "its key has not come" in a script, change it.
- A login of 0.3.1 goes on, and 0.3.1 can go on with it again. There is no way back to 0.3.0 or before. But when 0.3.1 saves the login, it drops without a word
  which letters were lost, the warnings of them, open requests to devices, and when new sessions began.
- For users of the library: new are `Request::Renew`, `Greet` and `AskAgain`, `Body::LostKey` and `Warning::LostLetter`. A program that sends each request as
  `method`, `target` and `body` say needs no change. One that shows messages needs an arm for `Body::LostKey` and one for `Warning::LostLetter`. It uses ratchet
  0.3.0.

## 0.3.1 - 2026-12-26

What the program says about a message is true now after rare failures too:

- If the disk failed at the very end of a save, `send` said "not sent and not kept" of a message that was kept, and that a later call sent. Now it says
  that it is kept. `drop` and `login` say in the same way what stays.
- A 200 of the server without the id of an event counted as acceptance, and the message was gone. Now it stays and goes out again under the same name.
- A message whose answer was lost counts as sent once its room shows it. If over an hour has passed and the server left out a part of the room since the
  first try, you are asked before it goes out again, since the server may take it twice. `send` ends with 4 then, and later messages for that room wait
  behind it. `read` with a `COUNT` that goes back so far finds it if it is there, and all go on.
- If the disk fails during `agree` or `retry`, they say whether your word is kept. If it is, `agree` ends with 3, not with 1. If it is not, `retry` ends
  with 4, not with 3. A `drop` that is done ends with 0.
- If you leave a room with messages that nobody has read or that the server left out, or if a room has more than are counted, you are told. `read` takes the id of a room that you left,
  and of one that you were never in it says what the server answers.
- Once the server has ended the login, `send` no longer says that later calls try again, and its status is 4. A login or logout that is done ends with 0,
  whatever fails then.
- If no device could read a message, plain `retry` is proposed too: it asks for the keys once more.
- Proved: whatever calls follow each other, a message that waits stays as it was written, until the server names its event or shows it, or you give it up.
- If a login can't be saved, nothing of it stays in the folder. A new folder is flushed to the disk too, before the login counts as saved.
- **There is no way back.** The state has version 4. A login of 0.3.0, 0.2 or 0.1 goes on, but once 0.3.1 has saved it, no older version can use it.
- In the library: `Client::take_shown_draft` and `skip_news`, `Hold::is_late`, `Warning::LeftUnread` and `Uncounted`. After each `synced` and `history`,
  a program has to call `take_shown_draft` until it gives nothing. `answered` gives an error for a message whose 200 names no event.

## 0.3.0 - 2026-12-26

- **`matrix verify` signs this device as yours**, with the recovery key of your account. Then others can see that it is your own, and your other signed
  devices may read what you write here without a question. It needs cross-signing and a secret storage, which another client sets up.
- **You agree to people instead of single devices.** Whoever has a master key is asked about once in each room, and every device that they sign comes
  with them. The list names those that they have by then. A device that its owner did not sign is asked about by itself, and marked as that, also in
  `read`. If a master key changes, you are warned, and nothing goes out before you agree again.
- `agree ROOM` ends with your own master key and says whether this device is signed.
- Proved: a device counts as signed by its owner only if the chain of signatures from the master key is right. Nobody gets a key without that or your
  agreement, no yes is taken while a known device that it would cover is missing on the list, and nothing but this device's public keys is ever signed
  with your self-signing key.
- `signed_json`: `canonical` and `is_signed` find every text and every signature that the specification allows, also as a theorem. `signed_by_key` is
  new.
- In a room with 5000 devices, `agree` took 21 seconds and takes 6 to 8, or about 9 if all of them are signed: letters go to 250 devices in one request,
  as with matrix-rust-sdk. Signatures make the other calls slower there, since each call checks them anew: `send` takes 1.8 seconds instead of 1.0, and
  `rooms` 1.6 instead of 0.8.
- The archive of the program is made on GitHub, by a build with all proofs, and tested there. `gh attestation verify` shows that.
- In the library: `Listener::Master` and `WithOwner`, `Listeners`, `Origin::Unsigned`, `Client::is_outdated`, `Client::sign_device`, `confirm_signed`,
  `owner` and `is_vouched_for`, three more warnings and two more requests. A login of 0.2 goes on with its agreements as they are. 0.2 names a state of
  0.3.0 as newer.

## 0.2.0 - 2026-12-25

- **You agree to who can read.** In an encrypted room, a message is held as long as there is a person or a device that you did not agree to: at the first
  message to a room, and when somebody comes or takes a new device. The list is shown under a name drawn at random, and `matrix agree ROOM LIST` agrees
  to exactly that list. `retry --anyway` is no longer for this. A login of 0.1 goes on: whoever has the key of a room and
  is still there counts as agreed to.
- If a name or alias leads to another room than the last time, the message waits until `agree` confirms the new one.
- Messages for one room go out in the order in which they were written.
- Proved: nobody gets or holds the key of a message that goes out whom you did not agree to, and what goes out is the waiting message, encrypted
  by this device. A list keeps its people as long as it has its name. The published keys are this device's, and the name of a message is random.
- The exit status says what became of a message: 0 sent, 3 kept and sent later, 4 kept until you say something, 1 nothing done. Before, all but 0 were 1.
- `listen` begins with what other calls took in and nobody has read.
- The members who can't read a message are named after it was sent. Warnings come again until a call shows them in a terminal. Invitations, and being
  removed from a room, are told.
- `matrix logout` ends the login. If the server ended it, the way on is said, and a login whose state can't be saved leaves no device behind.
- An older copy of the state is noticed when the server shows a message or a session that it does not know, and new keys are made.
- `waiting` works while `listen` runs. It is said whether a key may still come, was refused, or is from before the login. The state of a newer version is
  not called damaged.
- [docs/guarantees.md](docs/guarantees.md) lists what is promised, and what holds each promise.
- In the library: `Agreement` has a `name`, `confirm_move` answers a `Move`, `say` takes the name that the person used, warnings are values, `take_warnings` is now `warnings` and `warnings_shown`, `Client::new` takes the time, and `restore` says why it gives
  nothing. 0.1 can't read a state of 0.2.0.

## 0.1.1 - 2026-12-25

- Many room keys of one person no longer hold up a call: 1000 of them took 16 to 37 seconds, and take about one.
- `rooms` shows a quote or a backslash in a name as a character that looks like it. So a name can be pasted between single quotes, and no part of it
  becomes a command. The room is found under both spellings.

## 0.1.0 - 2026-12-25

The first version: a client for Matrix in Rattle.

- `matrix`, a program for the terminal: log in, list rooms, read, send and listen, also in rooms with end-to-end encryption. A message that is not sent
  waits under a name, until the server confirms it or you drop it.
- `matrix_client`: one logged-in device as a state and its steps, without input or output.
- `signed_json`: the canonical JSON of Matrix, and signatures over it.
- `matrix_http`: requests and answers of HTTP/1.1 as bytes.
- Theorems on which room's key is in which letter, for which device it is encrypted, that an encrypted room never gets a plain message,
  and that a waiting message leaves the state only by the server's acceptance or by hand. Not on secrecy.
