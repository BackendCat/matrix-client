# matrix-client

A client for the chat protocol [Matrix](https://matrix.org) in [Rattle](https://github.com/anthropics/rattle), for the terminal and as a library. It reads and sends messages, also with end-to-end encryption. **For a room that its state holds as encrypted, the library never gives out a plain message, and it writes room keys only to devices that the server lists for the members that the state has. Both are proved, for every answer of a server.**

[![proved build](https://github.com/BackendCat/matrix-client/actions/workflows/proved.yml/badge.svg)](https://github.com/BackendCat/matrix-client/actions/workflows/proved.yml)
[![Rattle at commit 3237c14](https://img.shields.io/badge/Rattle-3237c14-5cc8b8)](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)
[![platform: x86-64 Linux](https://img.shields.io/badge/platform-x86--64%20Linux-e9a93c)](#install)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

> [!WARNING]
> Nobody has audited this, and Rattle is a research preview. It was tried only against one real server program, with made-up users. Don't trust it with real conversations. Read [what is not proved](#what-is-not-proved).

This is an independent project, not made or endorsed by the Matrix.org Foundation.

## The program

```text
$ ./matrix.sh login https://chat.example alice
$ ./matrix rooms
!gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8  room (2 members, encrypted, 1 new)
$ echo "Yes." | ./matrix send room
sent to !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8
$ ./matrix read room
2026-12-25 03:59 [encrypted, device dPLpFEzecP not verified] !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8 @bob:chat.example Are you there?
2026-12-25 03:59 [encrypted, by this device] !gmeQ3mqP60cOFh20s9WSezY2WUCLLLplPCE8z1OM4i8 @alice:chat.example Yes.
```

| Call | |
|---|---|
| `login SERVER USER` | Makes this computer a new device. The password is the first line of the input. |
| `rooms` | The rooms that you are in, with the number of new messages. |
| `read ROOM [COUNT]` | The last messages, 20 if you don't say how many, from at most 20 pages of history. What it doesn't show stays new. |
| `send [--not-encrypted] ROOM` | Sends the input as a new message. A room that is not encrypted needs the option. |
| `listen` | Shows new messages until you stop it. |
| `waiting [NAME]` | Your messages that the server has not confirmed, or the text of one. |
| `retry NAME [--anyway]` | Tries one again that is held or was refused. |
| `drop NAME` | Gives one up, and prints it. |

- `ROOM` is an id (`!...`), an alias (`#...`) or a name. The server can give your room's name or alias to another room. Where it matters, use the id, which `send` prints: encryption and messages are tied to it.
- A message without the server's answer is tried again in each later call but `waiting` and `drop`, which work offline. The server takes it once, though it may go out in another form if the room has changed. `drop` can't call back what has arrived.
- A message is **held** if no device of the others could read it, or if somebody joined after you wrote it. It is **refused** if the server turns it down for good. Both stay until you say `retry` or `drop`. `--anyway` sends it to all who are in the room now.
- [matrix.sh](programs/matrix/matrix.sh) hides what is typed.
- The state, with the token and all keys, is a file that only you can read, in `$MATRIX_CLIENT_FOLDER`, else in `matrix-client` under `$XDG_STATE_HOME` or `~/.local/state`. **It is not encrypted.** Never use a copy of it, which would encrypt other messages with the same keys: log in again.
- `https://` is TLS 1.3 only, with a certificate that your system trusts. `$SSL_CERT_FILE` replaces the system's list. `http://` works for `127.0.0.1`, `localhost` and `[::1]` only.

It can't join a room, make an account, verify a device, restore keys, or show pictures, reactions and threads.

## Install

You need x86-64 Linux.

```sh
curl -LO https://github.com/BackendCat/matrix-client/releases/download/v0.1.0/matrix-client-0.1.0-linux-x86_64.tar.gz
curl -LO https://github.com/BackendCat/matrix-client/releases/download/v0.1.0/matrix-client-0.1.0-linux-x86_64.tar.gz.sha256
sha256sum -c matrix-client-0.1.0-linux-x86_64.tar.gz.sha256 && tar -xf matrix-client-0.1.0-linux-x86_64.tar.gz
cd matrix-client-0.1.0-linux-x86_64 && ./matrix.sh login https://SERVER USER
```

Or [build it](#build).

## Whom it trusts

**No device is ever verified.** The server says who is in a room and with which devices. It can add one of its own, which then gets new keys. You are told of new devices of people you know. If a known device shows other keys, you are told, and they are not used.

**Times, order and gaps are the server's word**, also in encrypted rooms: it can hold a message back, or show it late. It can't show an encrypted message a second time as a new one: a copy under another id or time is marked as such, and one that is too old to tell is not shown. `listen` shows none twice, unless it was killed before it saved or the key was dropped. It can repeat, change or invent messages that are not encrypted, and sees who writes to whom, when and how much.

**Bounds.** Beyond them the oldest is lost:

- 1000 room keys from each person, and 100 from all who shared no room with you when they sent them. You are told, since what was written with them can't be read any more.
- For each room key, the 1000 read messages with the highest numbers. Below a forgotten one, only remembered ones are shown.
- 5 sessions with each device and 100 with each person, for keys. 500 messages that wait for a key. 1000 new messages counted in a room.

An event may have 100 levels, an answer 256 MB and, once connected, five minutes. The state as a whole has no limit. A room gets a new key after 100 messages or a week, or sooner if it asks.

## The library

`matrix_client` is one logged-in device, without input or output. It says what to do next, and your program does it, as here:

<!-- example: programs/matrix/src/main.rs 193-213 -->
```rust
    fn settle(&mut self) -> Result<(), String> {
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
                Next::Nothing => return Ok(()),
            }
        }
    }
```

After a crash it goes on from the last saved state and asks the same again. Hand in the answer of a sync before you ask what is next: somebody may have left since. The library takes room ids only: which room a name means is for your program to decide.

`signed_json` is the canonical JSON that Matrix signs, and `matrix_http` is HTTP/1.1. The encryption itself is [ratchet](https://github.com/BackendCat/ratchet).

## What is proved

Rattle checks the proofs, without holes or axioms. Each is about one call of the library, for every answer of a server.

- **No plain message:** a room that the state holds as encrypted stays so, and `next` never gives a plain message for it.
- **No waiting message vanishes:** only `drop` and the server's acceptance take a message out of those that wait. Every other step keeps them all, with text, room and order.
- **The right key to the right device:** a new letter brings the key of the session that the state has for the room of a waiting message. It is encrypted for a listed device of a member of that room, in a session with that user and that device's identity key.
- **Only who is there now:** `next` gives out a letter only if its device may read in the room by the state of that moment.
- `next` gives a request only from a state that you reported as saved.
- The keys of a known device never change, and each device's keys carry their own valid signature.
- If a tree gets a canonical text, it has the specification's order, and up to 128 levels it reads back as the same tree.
- `http://` is refused for every host but the three above, and no target, host or token can break a line of a request.
- The libraries never panic, and neither they nor the program corrupt memory. Each call ends, which is not proved for those that draw random bytes.

## What is not proved

- That anything stays secret, or that timing gives no key away.
- That a sealed message holds your text, that a saved state reads back as the same, that the program saves before it sends, that a message goes out at all, or is held if somebody joined. These are tested.
- That the TLS handshake and the check of certificates are right: see [third_party](third_party/README.md). Revoked certificates are not noticed.
- What the server does. It can hide from the start that a room is encrypted.

## What others do better

[Element](https://element.io) and, in the terminal, [iamb](https://iamb.chat) and [gomuks](https://github.com/gomuks/gomuks) verify devices, back up keys, and show threads, reactions and files. To chat, take one of these.

## Build

Rattle has to be in `.cache/upstream`: [rattle-prebuilt](https://github.com/BackendCat/rattle-prebuilt#on-your-computer) has it ready. Then, with [Bazelisk](https://bazel.build/install/bazelisk):

```sh
bazel build //...    # checks every proof, and puts the program into bazel-bin/programs/matrix/
```

[CONTRIBUTING](CONTRIBUTING.md) says how to run the tests, against a real server with [matrix-nio](https://github.com/matrix-nio/matrix-nio) as the other person, and against a lying one.

## License

MIT, see [LICENSE](LICENSE). JSON is from [coilson](https://github.com/iluebbe/coilson), and TLS from [curdle](https://github.com/oddurs/curdle): [third_party](third_party/README.md) says what was taken.
