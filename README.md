# matrix-client

A client for the chat protocol [Matrix](https://matrix.org) in [Rattle](https://github.com/anthropics/rattle), for the terminal and as a library. You log in, list your rooms, and read and send messages, also in rooms with end-to-end encryption.

> [!WARNING]
> This is an experiment, and a draft. Nobody has audited it, and Rattle is a research preview. It was tried only against one server program on one computer, with made-up users. Don't protect real conversations with it. Read [what is not proved](#what-is-not-proved).

This is an independent project, not made or endorsed by the Matrix.org Foundation.

## The program

```text
$ ./matrix.sh login https://chat.example alice
$ ./matrix rooms
!OJjubMsm27A4rWuwi3ICBKYa_RSF_VFfytR_XzrznW8  room (2 members, encrypted, 1 new)
$ echo "Yes." | ./matrix send room
$ ./matrix read room
2026-12-25 02:57 !OJjubMsm27A4rWuwi3ICBKYa_RSF_VFfytR_XzrznW8 @bob:chat.example [encrypted, device mUB62Jbvcg not verified] Are you there?
2026-12-25 02:58 !OJjubMsm27A4rWuwi3ICBKYa_RSF_VFfytR_XzrznW8 @alice:chat.example [encrypted, by this device] Yes.
```

| Call | |
|---|---|
| `login SERVER USER` | Makes this computer a new device of the account. The password is the first line of the input. |
| `rooms` | The rooms that you are in, with the number of new messages. |
| `read ROOM [COUNT]` | The last messages, 20 if you don't say how many. |
| `send ROOM` | Sends the input as one message. |
| `listen` | Shows new messages as they come, until you stop it. |

- `ROOM` is an id, an alias or a name. Times are in UTC.
- Rattle's library can't hide what is typed, so [matrix.sh](programs/matrix/matrix.sh) does that around the program. Without it, the program refuses a terminal that shows the password.
- A message whose key has not come yet is shown as one that can't be read. Read again later: once the key is there, so is the message.
- The state, with the token and all keys, is a file that only you can read, in `~/.local/state/matrix-client` or `$MATRIX_CLIENT_FOLDER`. **It is not encrypted.** Only one `matrix` runs at a time: two would use the same keys twice.
- `https://` is TLS 1.3 only. The server's certificate has to be signed by an authority that your system trusts, or that is in the file `$SSL_CERT_FILE`. `http://` works for this computer only, for example to a proxy on it.

What it can't do: join a room or make an account, verify a device, restore keys from a backup, show pictures and files, reactions or threads. Do that in another client.

## Whom it trusts

**No device is ever verified.** The server says which devices a person has and who is in a room. It can add a device of its own, which then gets the keys of new messages. The program says of each message that its device is not verified. If a known device suddenly shows other keys, they are not used and you are told.

The server sees who writes to whom, when, and how much.

## The library

The library does no input or output. `matrix_client` holds the state of one device and says what to do next, and your program does it:

```rust
match client.next(now)? {
    Next::Save(bytes) => { /* write them to the disk */ client.saved(); }
    Next::Ask(request) => { /* send it */ client.answered(&request, status, &answer)?; }
    Next::Nothing => {}
}
```

If your program is killed at any point, it goes on from the last saved state, asks the same again, and the server drops what it already has. After a refusal, call `next` once more: it saves that a message was given up. [main.rs](programs/matrix/src/main.rs) does all of this.

`signed_json` is the canonical JSON that Matrix signs, and `matrix_http` turns requests and answers of HTTP/1.1 into bytes and back. The encryption itself is [ratchet](https://github.com/BackendCat/ratchet).

## What is proved

The proofs are checked by Rattle, without holes or axioms. They hold for **every** answer that a server could send.

- A room that was once seen encrypted stays so, and `next` never gives a plain message for it.
- `next` gives a request only from a state that was saved.
- The keys of a known device never change, and each device's keys carry their own valid signature.
- New letters with a room key are addressed only to known devices of members of that room.
- The canonical text of a tree is the specification's, and reading it gives the same tree back, its members in order.
- `http://` is refused for every other computer, and nothing from a server can break a line of a request.
- The libraries never panic, and neither they nor the program corrupt memory. All of them always end, but for the few steps that draw random bytes: for those it is not proved.

## What is not proved

- That anything stays secret, or that no timing gives a key away.
- That a letter is encrypted with the key of the device that it is addressed to, that a saved state reads back as the same state, and that the program really saves before it sends. These are tested.
- That the TLS handshake and the check of certificates are right as a whole: see [third_party](third_party/README.md). Revoked certificates are not noticed.
- What the server does. One that hides from the start that a room is encrypted gets plain messages, and the program marks the room as `NOT encrypted`.

## Tests

`tests/run.sh PROGRAM` starts a server (tuwunel) in a container on this computer, with [matrix-nio](https://github.com/matrix-nio/matrix-nio) as the other person. The scenarios kill the program before and after every request, let keys come late, and put a lying server, false certificates and a broken wire in between.

## Build

`.cache/upstream` has to be a checkout of Rattle at commit 3237c14, `.cache/ratchet` one of ratchet at 7db0cb5, and `.cache/passhash` one of passhash. Then:

```sh
bazel build //...    # checks every proof
```
