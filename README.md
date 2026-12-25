# matrix-client

A client for the chat protocol [Matrix](https://matrix.org) in [Rattle](https://github.com/anthropics/rattle), for the terminal and as a library. You log in, list your rooms, and read and send messages, also in rooms with end-to-end encryption. **A room that was once seen encrypted never gets a plain message, and a room's key goes only to devices that the server lists for its members. Both are proved, for every answer of a server.**

[![proved build](https://github.com/BackendCat/matrix-client/actions/workflows/proved.yml/badge.svg)](https://github.com/BackendCat/matrix-client/actions/workflows/proved.yml)
[![Rattle at commit 3237c14](https://img.shields.io/badge/Rattle-3237c14-5cc8b8)](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56)
[![platform: x86-64 Linux](https://img.shields.io/badge/platform-x86--64%20Linux-e9a93c)](#install)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

> [!WARNING]
> Nobody has audited this, and Rattle is a research preview. It was tried only against one real server program on one computer, with made-up users. Don't protect real conversations with it. Read [what is not proved](#what-is-not-proved).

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
| `login SERVER USER` | Makes this computer a new device of the account. The password is the first line of the input. |
| `rooms` | The rooms that you are in, with the number of new messages. |
| `read ROOM [COUNT]` | The last messages, 20 if you don't say how many. |
| `send [--not-encrypted] [--anyway] ROOM` | Sends the input as one message. It refuses a room that is not encrypted, and holds back a message that no device of the others could read, unless you say so. |
| `listen` | Shows new messages as they come, until you stop it. |
| `waiting` | Your messages that are not sent yet. Each later call tries again. |
| `drop NUMBER` | Gives up one of them. |

- `ROOM` is an id (`!...`), an alias (`#...`) or a name. The server gives names and aliases, and can give yours to another room. Two rooms with one name are an error. Where it matters, use the id: a room's encryption and messages are tied to it. `send` prints the id that it wrote to.
- [matrix.sh](programs/matrix/matrix.sh) hides what is typed. Without it, the program refuses a terminal that shows the password.
- A message whose key has not come is shown as one that can't be read. Read again later.
- The state, with the token and all keys, is a file that only you can read, in `~/.local/state/matrix-client` or `$MATRIX_CLIENT_FOLDER`. **It is not encrypted.** Never use a copy or a backup of it: two states that go on from one point encrypt different messages with the same keys. Log in again instead.
- `https://` is TLS 1.3 only, with a certificate that your system trusts or that is in `$SSL_CERT_FILE`. `http://` works for this computer only.

It can't join a room, make an account, verify a device, restore keys from a backup, or show pictures, reactions and threads.

## Install

You need x86-64 Linux. There is no release yet: [build it](#build), then `tools/release.sh VERSION` makes an archive with the program and all licences.

## Whom it trusts

**No device is ever verified.** The server says which devices a person has and who is in a room. It can add a device of its own, which then gets the keys of new messages. You are told when somebody known gets a new device. If a known device shows other keys, they are not used, and you are told.

**Times, order and gaps are the server's word**, also in encrypted rooms: it can hold a message back, or show it late. It can't show an encrypted message a second time as a new one: a copy under another id or time is marked as such. `listen` shows no encrypted message twice, unless it was killed before it saved. Messages that are not encrypted can be repeated, changed or invented.

The server sees who writes to whom, when, and how much.

**Bounds**, so that nobody can fill the disk or stop the program: 1000 room keys from each person and 100 from all unknown devices together; 5 sessions with each device and 100 with each person; for each room key the last 1000 messages seen, below which older ones are refused; 500 messages that wait for a key; 100 levels in one event; 256 MB and 5 minutes for one answer. The oldest goes first. A room gets new keys after 100 messages or a week, or sooner if it asks, but by time at most once an hour.

## The library

`matrix_client` is one logged-in device, without input or output. It says what to do next, and your program does it. This is how the program here does:

<!-- example: programs/matrix/src/main.rs 174-201 -->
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
                    let is_refused = self.client.answered(&request, reply.status, &reply.json).is_err();
                    self.warn();
                    if is_refused {
                        say(&refusal(&reply));
                    }
                    match request {
                        // Nothing works before the server has the keys of this device.
                        Request::Upload { .. } if is_refused => return self.save(),
                        Request::Say { transaction, .. } if !is_refused => self.sent.push(transaction),
                        _ => {}
                    }
                }
                Next::Nothing => return Ok(()),
            }
        }
    }
```

If it is killed at any point, it goes on from the last saved state and asks the same again, under the same name, so the server drops what it already has. Hand in the answer of a sync before you ask what is next: somebody may have left since.

The library takes room ids only. Which room a person means by a name is your program's to decide.

`signed_json` is the canonical JSON that Matrix signs, and `matrix_http` turns requests and answers of HTTP/1.1 into bytes and back. The encryption itself is [ratchet](https://github.com/BackendCat/ratchet).

## What is proved

The proofs are checked by Rattle, without holes or axioms. They hold for every answer that a server could send, and each is about one call.

- **No plain message:** a room that the state once held as encrypted stays so, and `next` never gives a plain message for it.
- **The right key to the right device:** a new letter with a room key brings the key of the session that the state has for the room of a waiting message, and of no other room. It is encrypted for a known, listed device of a member of that room, in a session that belongs to the user and the identity key of that device.
- **Only who is there now:** `next` gives a letter only if its device may read in the room as the state is at that moment, not when it was written.
- `next` gives a request only from a state that you reported as saved.
- The keys of a known device never change, and each device's keys carry their own valid signature.
- The canonical text of a tree is the specification's, and reading it gives the same tree back, its members in order.
- `http://` is refused for every other computer, and nothing from a server can break a line of a request.
- The libraries never panic, and neither they nor the program corrupt memory. Each call of them ends, but for the few that draw random bytes: for those it is not proved.

## What is not proved

- That anything stays secret, or that no timing gives a key away.
- That a sealed message holds your text in that session, that a saved state reads back as the same state, that the program saves before it sends, and that a message is out after a bounded number of requests. These are tested.
- That the TLS handshake and the check of certificates are right as a whole: see [third_party](third_party/README.md). Revoked certificates are not noticed.
- What the server does. One that hides from the start that a room is encrypted makes it look plain, and `send` refuses it.

## What others do better

[Element](https://element.io) and, in the terminal, [iamb](https://iamb.chat) and [gomuks](https://github.com/gomuks/gomuks) verify devices, keep a backup of keys, and show threads, reactions and files. iamb stands on [matrix-rust-sdk](https://github.com/matrix-org/matrix-rust-sdk), which many people use. To chat, take one of these.

## Build

Rattle has to be in `.cache/upstream`: [rattle-prebuilt](https://github.com/BackendCat/rattle-prebuilt#on-your-computer) has it ready. Then, with [Bazelisk](https://bazel.build/install/bazelisk) as `bazel`:

```sh
bazel build //...    # checks every proof, and puts the program into bazel-bin/programs/matrix/
```

[CONTRIBUTING](CONTRIBUTING.md) says how to run the tests: a real server with [matrix-nio](https://github.com/matrix-nio/matrix-nio) as the other person, a made-up server that lies, members that attack, false certificates, and a program that is killed before and after every request.

## License

MIT, see [LICENSE](LICENSE). JSON is from [coilson](https://github.com/iluebbe/coilson), and TLS from [curdle](https://github.com/oddurs/curdle): [third_party](third_party/README.md) says what was taken.
