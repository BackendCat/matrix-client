# matrix-client

In an encrypted chat a new login can't read what was written before it, and a server can add a device to somebody's account that reads along. This is a client for the chat protocol [Matrix](https://matrix.org) in [Rattle](https://github.com/anthropics/rattle), for the terminal and as a library, that answers both: `restore` brings the older messages back from the backup in your account, and an encrypted message waits until you agreed to everybody who can read it.

**The library proves, for every server reply, that a message for a room that its state holds as encrypted goes out only encrypted, that its key goes only to the people and devices that you agreed to and to your own that you have signed, and that a room key goes into a backup only if it is encrypted to a key signed by the master key that `verify` found to be yours.** That a master key belongs to the person whose name it has is the server's word until you compare it, and nothing proves that the encryption can't be broken.

[![proved build](https://github.com/BackendCat/matrix-client/actions/workflows/proved.yml/badge.svg)](https://github.com/BackendCat/matrix-client/actions/workflows/proved.yml)
[![Rattle at commit 3237c14](https://img.shields.io/badge/Rattle-3237c14-5cc8b8)](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)
[![platform: x86-64 Linux](https://img.shields.io/badge/platform-x86--64%20Linux-e9a93c)](#install)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

> [!WARNING]
> For test accounts only. Nobody has audited this, and Rattle is a research preview. We tried Synapse and Tuwunel with made-up users. Do not use it for real conversations. Read [what is not proved](#what-is-not-proved).

The Matrix.org Foundation has not made or endorsed this program.

## The program

```text
$ ./matrix.sh login https://chat.example alice
$ ./matrix.sh verify
this device is verified
...
$ ./matrix rooms
!gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8  room (2 members, encrypted, 1 new)
$ echo "Yes." | ./matrix send room
message Sxt6K3Gc for !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8 is held: you did not agree to everybody who can read there (list k7mq2x). ...
list k7mq2x, who can read in !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8: 1 person (1 new), 1 device (1 new). You agreed to nobody there yet:
    @bob:chat.example, with every device that they sign, master key sXILisXa0hELqvNfwtCqg+BFrK9JKRY0BZ7owp8eDfo
    @bob:chat.example, device dPLpFEzecP, key boyS7PYRb9+rn+k5C5o6JVaKS9DtS6FjxIQ+JHKjwqQ, which they signed
$ ./matrix agree room k7mq2x
in !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8 may read from now on:
    @bob:chat.example, with every device that they sign, master key sXILisXa0hELqvNfwtCqg+BFrK9JKRY0BZ7owp8eDfo
    @bob:chat.example, device dPLpFEzecP, key boyS7PYRb9+rn+k5C5o6JVaKS9DtS6FjxIQ+JHKjwqQ, which they signed
1 message waits for this room and can go out now
message Sxt6K3Gc, which waited, is sent to !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8
$ ./matrix read room
2026-12-25 03:59 [encrypted, device dPLpFEzecP not verified] !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8 @bob:chat.example Are you there?
2026-12-25 03:59 [encrypted, by this device] !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8 @alice:chat.example Yes.
```

| Call | |
|---|---|
| `login SERVER USER` | Makes this computer a new device. The password is the first line of the input, and [matrix.sh](programs/matrix/matrix.sh) hides it. |
| `verify` | Signs this device with your account's recovery key, which is the first line of the input. `matrix.sh` hides it. |
| `restore` | Opens the room key backup with your recovery key. Use `matrix.sh` to hide the input. |
| `backup` | Sends all local room keys except restored ones to your signed backup, also if the backup has a new key now. |
| `rooms` | Your rooms, with the number of new messages. |
| `read ROOM [COUNT] [--before POSITION]` | The last messages, or the preceding batch. A room that you left needs its id. |
| `send [--not-encrypted] ROOM` | Sends the input. A room that is not encrypted needs the option. |
| `events ROOM [COUNT] [--before POSITION]` | Like `read`, as JSON Lines to a pipe or file. Use the room id. |
| `listen` | Shows what nobody has read yet, and then new messages until stopped. |
| `agree ROOM [LIST]` | Shows who can read in an encrypted room, first those to whom you did not agree yet. With the name of a list, you agree to those on it. |
| `waiting [NAME]` | Your messages that no server confirmed yet, or the text of one. |
| `retry NAME [--anyway]` | Tries one again that is held or was refused. |
| `drop NAME` | Gives one up, and prints it. |
| `logout [--lose-waiting]` | Ends the login, and removes its keys from this computer. |

### Older messages

Run `./matrix read '!family:chat.test' 100`. If there may be more, a line
on standard error says `--before` followed by a position. Add that pair to
the next call, for example
`./matrix read '!family:chat.test' 100 --before 438a61c2a48976eac5048207855e72eb`.
Use each new position in turn, even after an empty batch. You can switch
between `read` and `events` and change the count. Each batch is oldest first.
Prepend it to what you have.

The default is 20 messages. Counts below 1 become 1 and above 1000 become
1000. A call looks at up to 20 server pages. Even partway through a page,
the next call continues from the first message left over. The walk starts
at one sync. On stable pages it shows each message id once, including an
id and reason when a message cannot be opened. Start again without
`--before` for newer messages or keys. The server can omit messages,
change pages or expire positions. A missing next id on replay fails the
call. A repeated server position ends the walk with a warning.

Positions work only for this login and room. The last eight positions in
use share a private, unencrypted file called `history` beside `state`.
It holds ids and server positions. Space grows with the walk. Other polls
can displace old positions. Logout removes them.
Logging out with 0.5.0 leaves older message IDs and server positions on disk.
Reusing a position can repeat a batch. Check the exit status before using output.

**What counts as read.** Only the room and event ids printed by a successful
`read` or `events` leave the local unread list, including placeholders.
Fetching other rows leaves them alone. There is no read receipt. A failed
output can leave printed rows new. A later sync can count a message again,
including when its key arrives. The count covers at most 1000 new messages
from others per room. Overflow drops the oldest ids and gives a warning.
History works independently of that count.

### Using the login

- **Who can read is your word.** In an encrypted room, a message is held as long as there is a person or a device that you did not agree to: at the first message, and when somebody comes or takes a new device. Whoever has a master key is asked about once in each room, and every device that they sign comes with them, now and later. The list names those of now, each with its key. If one more is known by the time of your yes, the yes does not count. A device that they did not sign is asked about by itself, and so is everything of a person without such a key. If somebody's master key is another one than before, you are warned, and nothing goes out before you agree to them again. The list has a name drawn at random, and `agree` counts only for that name: if the list has changed, or you have logged in anew, you get another. `agree` says how many messages go out with your word.
- **`verify` makes this device one of yours for others,** and your other signed devices ones that may read what you write here, in every room and without a question. It needs the recovery key of an account that has cross-signing and a secret storage, which another client sets up. The key is not kept, and goes to nobody. It says "verified" only if the server's last answer shows the signature, and signs anew if one is gone. Once it has found which master key is yours, it signs nothing under another one without the same proof. After any failure call it again.
- **Nobody checks whether you read the list.** A yes out of habit protects from nothing: agree unread only where a stranger could read along anyway, and in a room that matters compare the master key of each person, or the key of each device, with the one that they show you. `agree ROOM` ends with your own master key, for the others to compare. If they use this program too, that is where they see theirs. Where another client shows it, we can't say: we have not tried Element.
- `ROOM` is an id (`!...`), an alias (`#...`) or a name. Put it in single quotes, since shells read `!` and `#` too. Paste names only as `rooms` shows them: a quote would end yours. Better is the id, to which encryption is tied: the server can give a name or alias to another room. If it leads elsewhere than the last time, the message waits, both ids are shown, and `agree` takes your word for the new one.
- A message without the server's answer, or written without a network, goes out by itself with any later call but `restore`, `backup`, `waiting`, `drop` and `logout`, also after weeks. The server takes it once in the same form, as long as it remembers the message's name. If the room shows the message by then, with an event id and the name that this login gave it, it counts as sent. `drop` calls nothing back. No message overtakes an older one for the same room, unless the server refused that one.
- A message is also **held** if no device of the others could read it, if somebody joined a room without encryption after you wrote it, if it may have arrived unencrypted and the room is encrypted now, or if it may have arrived over an hour ago and the server has left out a part of the room since: it could arrive twice. Then `read` continued with `--before` finds it if it is there, and it counts as sent. It is **refused** if the server turns it down for good. Both stay until you say `retry` or `drop`, also if the reason is gone by then: that is said. `--anyway` agrees to what `retry` then prints, and never to who can read in an encrypted room.
- **Exit status:** 0 done, and with `send`, `retry` and `agree`: sent. 1 failed. A backup or restore may be partly done. 3 kept, and a later call sends it by itself. 4 kept, and it needs your word, or this login is over. So write a text again only after 1. If `send` was interrupted, look at `waiting` first and then at the room: write it again only if it is in neither.
- Who gets a message and can't read it is named after it is out. That can be somebody whose devices have changed while the server does not say which there are now: they get no key until it does. Warnings come again until a call shows them in a terminal, or `listen` does.
- **Letters that can't be read:** devices bring each other the keys of messages in encrypted letters. If one of a known device can't be read here, you are told which device it is and since when, but not twice in an hour. This program then begins a new session with it by itself, at most once an hour, and asks it for the lost keys. A message whose key comes that way is shown as new. Whether the other side gives a key again is up to it. In our tests gomuks sent a missing key after a request. With matrix-nio and Python mautrix we had to wait for a fresh room key. This may take 100 messages or a week unless the room says otherwise.
- While `listen` runs, only `waiting` works beside it. A call may wait five minutes for an answer, and ten more if the server says that it is busy: put `timeout` in front of it in a script.
- The command asks Linux to disable core dumps. If this fails it warns and continues. Passwords and keys can remain in memory.
- The state, with the token and all keys, is a file that only you can read, in `$MATRIX_CLIENT_FOLDER`, else in `matrix-client` under `$XDG_STATE_HOME` or `~/.local/state`. **It is not encrypted.** Never bring back an older copy, also not from a backup, since that would use keys twice: log in again. The first sync that shows an unknown message or session of this device can reveal a rollback. A draft that never reached the server can disappear without any warning. `logout` removes it.
- `https://` is TLS 1.3 only, with a certificate that your system trusts. `$SSL_CERT_FILE` replaces the system's list. `http://` works for `127.0.0.1`, `localhost` and `[::1]` only.

It can't join a room, make an account or its cross-signing keys, take a passphrase in place of the recovery key, compare emoji, set up a backup, or show pictures and threads.

### Running a bot

[The example](examples/ping.py) answers `!ping` in one quiet encrypted test room.
[Install](#install) and unpack the archive first. For a bot, skip the
login at the end of the install block. Follow [the bot setup](docs/bot.md)
or open `bot.md` beside `ping.py`. You need Python 3.11 or later, a test
account already in the room, cross-signing and its recovery key.
The guide uses separate folders for the login and the reply records.
Send `!ping` from a second account to check that you get one `pong`.

It uses `events` to get event ids, text and origin in separate JSON fields,
including a reason for each unreadable message. After each poll it releases
the login before answering. It stops on gaps and uncertain replies.
It never agrees to a reader. A ping carries no authority.

### Reading older messages on a new device

If another client of yours keeps a backup of your room keys on the server, `restore` fetches it, and your recovery key opens it here:

```text
$ ./matrix.sh restore
asking the server first. Type the recovery key only when you are asked for it
the recovery key opens your room key backup here. It is not kept
recovery key: 
room keys restored: 1, here already: 0. `matrix read ROOM COUNT` shows older messages
$ ./matrix read family 100
2025-12-25 02:33 [encrypted, backup key, sender NOT verified] !family:chat.test @bob:chat.test before login
```

Type the recovery key only when you are asked for it. `matrix.sh` hides it, and it is neither kept nor sent. It works before `verify`, and after a cut you can run it again: what is here stays. Never copy the state from an old device instead.

**[encrypted, backup key, sender NOT verified]** means that the server could have made up the message and its sender, even if the name is yours. The key that encrypts for a backup is public, and the format has nothing that shows who used it.

**After `verify` this device puts the keys of its rooms into the backup too,** if your master key signed the backup's key, and if `verify` found your master key in the secret storage. Whoever has the private key of the backup can read what those keys open. Restored keys are not sent again, and no question for old keys is answered. A signature never gets old, so a server can show an earlier backup whose key was stolen. Therefore nothing goes to another key than the last time until you say so with `matrix backup`, which sends all keys of this device again. The first time, a new login can't tell.

Whether the server keeps the keys is its word, and so is whether your account has turned backups off. Try `restore` on another device before you give up this one. It needs the whole backup in one answer of 64 MB, which is about 75,000 keys. The backup has to be of the usual kind, `m.megolm_backup.v1.curve25519-aes-sha2`, and another client has to set it up.

### Other clients

We exchanged new encrypted text in one room with matrix-commander-rs
(matrix-rust-sdk), matrix-js-sdk with Rust crypto, gomuks (mautrix-go)
and matrix-nio on both Synapse and Tuwunel. This does not guarantee
delivery or access to older messages. This client neither sends nor
imports shared history bundles (MSC4268). In a room with shared history,
the same account could read a message from before the invitation on
a new matrix-js-sdk device while this program still lacked the key.

## Install

On x86-64 Linux, start in an empty folder. Replace `SERVER` and `USER` before running these commands. The verification step needs [gh](https://cli.github.com) 2.68 or later and `gh auth login`.

```sh
curl -fLO --fail-early "https://github.com/BackendCat/matrix-client/releases/download/v0.6.1/matrix-client-0.6.1-linux-x86_64.tar.gz{,.sha256}" &&
gh attestation verify matrix-client-0.6.1-linux-x86_64.tar.gz --repo BackendCat/matrix-client \
  --signer-workflow BackendCat/matrix-client/.github/workflows/release.yml --source-ref refs/tags/v0.6.1 && \
tar -xf matrix-client-0.6.1-linux-x86_64.tar.gz &&
cd matrix-client-0.6.1-linux-x86_64 && ./matrix.sh login https://SERVER USER
```

The second command asks whether [our workflow](.github/workflows/release.yml) on GitHub made the archive from this tag, by a build with all proofs. That says where it was made, not that it is right. Without gh, replace both lines of the `gh attestation` command with `sha256sum -c matrix-client-0.6.1-linux-x86_64.tar.gz.sha256 &&`. This checks only that the archive arrived whole.

Versions 0.4.0, 0.5.0, 0.6.0 and 0.6.1 use login format 5. Keep the latest file. You can also upgrade from 0.3.2, 0.3.1, 0.3.0, 0.2 or 0.1. Once saved, the login is too new for those versions. They would drop restored keys or other state. `waiting` alone saves nothing. Use a new login to go back that far. Never restore an older copy of the login.

To whom you agreed in 0.2 stays so, and nobody's master key counts as agreed to. From 0.1, whoever has the key of a room counts as agreed to.

## Whom it trusts

**The master key of a person is the server's word until you compare it.** The server says who is in a room, with which devices and which master key. Once you agreed to a master key, it can't add a device under that person's name without a question, since the device lacks the signature. But the key that it shows first may be its own: compare it with the one that the person sees. A known device that shows other keys is told, and they are not used.

**An old signature stays good as long as its key is shown.** Matrix has no way to take a self-signing key back. If somebody replaces a stolen one under the same master key, a server can go on showing the old one, and what that signs still counts here.

**Element will shut out devices that are not verified.** Its makers have announced that they "will be excluded from encrypted conversations". As of 25 December 2026, Element Web and Desktop ask [each new login](https://element.io/blog/element-web-device-verification-becomes-mandatory-by-default/) to verify itself, older ones go on, and there is no date for the end. `matrix verify` signs this device as the specification says. Python mautrix and matrix-js-sdk with Rust crypto accepted that signature in our tests. We did not test Element.

**Times, order and gaps are the server's word**, also in encrypted rooms: it can hold a message back. It can't show an encrypted message a second time as a new one: a copy under another id or time is marked, and one that is too old to tell has a warning in place of its text. `listen` shows none twice, unless it was killed before it saved or the key was dropped. It can repeat, change or invent messages that are not encrypted, and sees who writes to whom, when and how much.

**Bounds.** Beyond them the oldest is lost:

- Restored keys are kept separately with no limit on the total. For other keys the limits are 1000 room keys from each person's known devices, 100 in their name from others, and 100 from all who shared no room with you then. You are told, since what was written with them can't be read any more.
- For each room key, the 1000 read messages with the highest numbers. Below a forgotten one, only remembered ones show their text.
- 5 sessions with each device and 100 with each person, for keys, and as many that we began and nobody has answered yet. The same numbers for each device of those that are only read in, since the state was an old copy. 10 lost keys are asked for again after each new session. 500 messages that wait for a key. 1000 new messages in a room: you are told if there are more, and `read` shows them.

An event may have 100 levels, and an answer five minutes, once connected, and 64 MB. A first sync of that size, with over 100,000 members, takes 0.7 GB of memory and up to a minute. One made to harm takes about 5 GB. The state as a whole has no limit. A room gets a new key after 100 messages or a week, or sooner if it asks.

## The library

In a Rattle project, add `"@matrix_client//matrix_client"` to the target's `deps`.
Bazel reads overrides only from your own project. Include ratchet and passhash even if you call only matrix_client. Your root `MODULE.bazel` already names Rattle, as in [the example](tests/consumer/MODULE.bazel). Add these lines to it.

```python
bazel_dep(name = "matrix_client")
git_override(module_name = "matrix_client", remote = "https://github.com/BackendCat/matrix-client.git", tag = "v0.6.1")

bazel_dep(name = "passhash")
git_override(module_name = "passhash", remote = "https://github.com/BackendCat/passhash.git", tag = "v0.3.0")

bazel_dep(name = "ratchet")
git_override(module_name = "ratchet", remote = "https://github.com/BackendCat/ratchet.git", tag = "v0.4.1")
```

`matrix_client` is one logged-in device, without input or output. It says what to do next, and your program does it, as here:

<!-- example: programs/matrix/src/main.rs 353-376 -->
```rust
    fn settle(&mut self) -> Result<(), Failure> {
        loop {
            match self.next()? {
                Next::Save(bytes) => self.write(&bytes)?,
                Next::Ask(request) => {
                    let reply = match self.reply(&request) {
                        Ok(reply) => reply,
                        Err(message) => {
                            say(&message);
                            return Ok(());
                        }
                    };
                    let is_accepted = self.client.answered(&request, reply.status, &reply.json).is_ok();
                    if !self.report(request, &reply, is_accepted) {
                        return self.save();
                    }
                }
                Next::Nothing => {
                    self.try_backup();
                    return Ok(());
                }
            }
        }
    }
```

After a crash it asks the same again, but for a new session with a device: that has to wait for the next hour. Hand in each answer before you ask what is next: it takes one request at a time. It takes room ids only, no names. How to save, and how to ask who may read, stands in [lib.rt](matrix_client/src/lib.rt).

For a history view, keep one `Cursor` per walk. After a sync call
`client.begin_history(room, 50)`. Send `cursor.request()` when present.
Give its answer to `cursor.older(&mut client, &answer, count)` for the next
rows, newest first. Drain shown drafts and drive `next` as after history.
Check `cursor.stalled()` at the end. Only pass displayed rows to
`client.mark_read`. Save the session separately from any cursor bookmark.

`signed_json` is the canonical JSON that Matrix signs, and `matrix_http` is HTTP/1.1. The encryption itself is [ratchet](https://github.com/BackendCat/ratchet).

## What is proved

Rattle checks the proofs, without holes or axioms. They cover individual calls for every server answer and histories of calls.

- **Encrypted, and yours:** a room that the state holds as encrypted stays so, and `next` never gives a plain message for it. What it gives has five fields. Four name the algorithm, this device with its key and the session, and the fifth is what ratchet's `encrypt` makes of the waiting message. This goes for every step from a new login on. That a state comes back from its file as it was saved is tested.
- **Only who you agreed to:** `next` gives out a letter with a room's key, or an encrypted message, only if each device that gets or holds the key is one that you agreed to, or one that its owner signed. That owner is somebody whose master key you agreed to for this room, or yourself, with the master key that `verify` found to be yours. After a change of a person's master key, only an agreement to the new one counts. Only `agree` adds somebody, and only those on the list with that name. It takes no yes if a device could read there that is known, was not agreed to before and is not on the list. As long as a list has its name, nobody is added to it, and a new list gets a name that no other has.
- A device counts as a holder from the moment this client makes a letter for it. It stays on the list as long as that session lives, even if it reports losing the key. This assumes a reload gives back the saved state and a new session draws a fresh signing seed.
- A backup item holds the room, session id, public metadata and an encrypted export for a key signed by your own master key. A restored key can never stand in for a direct reader to identify a sender. Each saved archive record reads back unchanged. See [the exact limits](docs/guarantees.md).
- **Which signature counts:** a device counts as signed by its owner only if a self-signing key signed it that the master key signed, for this user and this use. If the server shows none or a wrong one, the last right one goes on counting.
- **What `verify` signs:** the only thing that is ever signed with your self-signing key is the ids and public keys of this device, and the request has nothing else that comes from the recovery key. It is signed only if the key in the storage is the one that the server shows. The library calls this device signed only by an answer that has it with its keys and that chain of signatures. No other step changes which master key counts as yours.
- **The names of messages say nothing of them:** the name that the server gets with a message is made of random bytes only.
- **The published keys are this device's:** what goes out with them is made of its ids, its public keys and its signatures, and nothing else.
- **No waiting message vanishes:** whatever calls follow each other, a message still waits as it was written, or there is a call that ended it: the server took it and named its event, or showed an event of yours under its name, or you gave it up. Every other step keeps text, room and order. That the state comes back from its file is tested.
- **Rubbish costs little:** whatever comes, and whatever calls follow each other, an hour lies between two sessions that this program begins with a device because its letters can't be read, by the clock that it is told, unless that is set back. No session in which a letter was read is dropped for one that we begin, before the other side writes in that, and a letter that can't be read changes none. The first letter of a new session says nothing.
- **The right key to the right device:** a new letter brings the key of the room of a waiting message. It is encrypted for a listed device of a member of that room, in a session with that user and that device's identity key.
- **Only who is there now:** `next` gives out a letter only if its device may read in the room by the state of that moment, and an encrypted message only if it names the room's session and all devices with its key may.
- `next` gives a request only from a state that you reported as saved.
- The keys of a known device never change, and each device's keys carry their own valid signature.
- If a tree gets a canonical text, it has the specification's order, and up to 128 levels it reads back as the same tree.
- `http://` is refused for every host but the three above, and no target, host or token can break a line of a request.
- The libraries never panic, and neither they nor the program corrupt memory. Each call ends, which is not proved for those that draw random bytes.

## What is not proved

- Secrecy or constant time. An earlier manual run of `login`, `rooms` and `read` found no key-dependent jumps or addresses in X25519, HMAC-SHA-256, ChaCha20 or Poly1305. That result covers only those inputs and that build.
- Who has the backup private key, or who was given a copy by somebody else. The holder list covers the devices this client made letters for.
- That the program neither keeps nor shows the recovery key, that nothing goes into a changed backup without your word, that `restore` takes every key it can, that you are asked about a person without any device, that a saved state reads back as the same, that the program saves before it sends, that a message goes out at all. These are tested. What we mean to keep, and what holds each promise, is in [docs/guarantees.md](docs/guarantees.md).
- That TLS and the check of certificates are right: see [third_party](third_party/README.md). Revoked ones are not noticed.
- What the server does. It can hide from the start that a room is encrypted.

## What others do better

[Element](https://element.io) and, in the terminal, [iamb](https://iamb.chat) and [gomuks](https://github.com/gomuks/gomuks) verify people and devices by emoji, make the keys for that, set up backups, and show threads and files. To chat, take one of these.

## Build

In a fresh clone on x86-64 Linux with AVX2 and Docker, run
`./tools/prove.sh` from the top folder. Allow 16 GB of RAM and
30 GB of free disk. The first run downloads a 2.9 GB unofficial
[Rattle image](https://github.com/BackendCat/rattle-prebuilt)
and any project dependencies. It checks a temporary copy.
The clone stays read-only. Build outputs go away on exit.

Rattle has to be in `.cache/upstream`: [rattle-prebuilt](https://github.com/BackendCat/rattle-prebuilt#on-your-computer) has it ready. Then, with [Bazelisk](https://bazel.build/install/bazelisk):

```sh
bazel build //...    # checks every proof, and puts the program into bazel-bin/programs/matrix/
```

[CONTRIBUTING](CONTRIBUTING.md) says how to run the tests, against a real server and a lying one.

## License

MIT, see [LICENSE](LICENSE). JSON is from [coilson](https://github.com/iluebbe/coilson), and TLS from [curdle](https://github.com/oddurs/curdle): [third_party](third_party/README.md) says what was taken.

AI agents (Claude and Codex) wrote the code, the proofs and the texts. [docs/guarantees.md](docs/guarantees.md) says what is proved, what is tested and what is trusted.
