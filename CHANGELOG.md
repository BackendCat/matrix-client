# Changelog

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
