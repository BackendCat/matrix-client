# Security

## What counts

matrix-client reads what a server and other people send, and holds a token and keys. A report is wanted for:

- a message that goes out readable for the server in a room that was once seen encrypted, or to another room than the one that was named;
- a room's key that goes to a person or a device that nobody agreed to and that no agreed person signed, or whose user is not in that room by the state that the server gave, or a
  letter that another device can read;
- a room's key that goes into a backup whose key your master key did not sign, or, without a call of `backup`, into one with another key than the last time;
- a way for a member of a room, or for anybody but the server, to keep `restore` from bringing back a key that the backup has;
- a message shown as from somebody, or as encrypted by a device, though that is not so;
- text of others that changes what the terminal shows, a line of a request, or a command that the program proposes;
- a server or a member who can stop the program for good, or make it lose or repeat a message that you send;
- a device that counts as signed by its owner without the right chain of signatures, or a changed master key that is not told;
- a false certificate that is accepted, or the password, the recovery key, the token or another key in a place where the documentation names none;
- a definition in a `specs/` folder that is not what the Matrix specification says, a theorem that is stated so that it is empty, or proved from an axiom.

Not a vulnerability, since the README says it: the first master key that a server shows for somebody may be its own, and it can add devices to any person or
room, and you are only asked about them. It can go on showing a self-signing key that was replaced, and to a new login an older backup.
Names, aliases, times, order and gaps are the server's word. A server can make the program use much memory, as the README says. The state file is not
encrypted, memory is not wiped, and revoked certificates are not noticed. A copy of the state file that is used beside the first one breaks the
encryption of what both send.

A problem in the encryption itself belongs to [ratchet](https://github.com/BackendCat/ratchet/security), one in Rattle's compiler or in AnTT to
[Rattle](https://github.com/anthropics/rattle), and one in the design of the protocol to [Matrix](https://matrix.org/security-disclosure-policy/).

## How to report

Use "Report a vulnerability" on the Security tab of the repository, which is private. Please do not open a public issue before there is a
fix. Say the version, what you called, and what you saw. Never send the state file, a token, or messages of a real account.

Only the latest version is maintained.
