# What matrix-client promises

As of 0.3.1. *Proof*: AnTT checked the contract that is named, for every answer of a server. Nearly every contract says what holds **if** something goes out,
and a client that never sends would keep them all, so that a good message arrives is held by tests. *Nothing*: we mean it, and no check of ours holds it.

**Who** says which part keeps the promise: the *library* `matrix_client`, whatever program uses it, or only our *program* `matrix`. Files, sockets, the screen
and the exit status are always the program's, and rest on tests.

Tests are in `tests/`, named as `file: function`, and contracts as `function` (`clause`).

## Promises

**Write to somebody**

| Promise | Who | Held by | Where |
|---|---|---|---|
| In an encrypted room, nobody can read what you write but the people and devices that you agreed to, as the server names them, and your own devices that you signed after `verify`: each person by their master key with the devices that it vouches for, or without one by name, and each other device with its key | library | proof for every device that gets or holds the key; tests that people without a device are asked about too | `Client::next` (`letters`, `delivered`, `sealed`); `attacks.py: late_reader`, `new_device`; `owners.py: one_question`, `own_devices` |
| Only your word adds somebody to them: `agree`, and `verify` for your own signed devices. `agree` adds them, and exactly those on the list with the name that you gave | library | proof | `Client::agree` (`agreed`, `nothing`), `Client::confirm_signed` (`only`), and `kept` of every other step; `attacks.py: named_lists` |
| A device comes with its owner only if their self-signing key signed it, and the master key that you agreed to signed that key, each for this user and this use. If the server shows no self-signing key or a wrong one, the last right one counts | library | proof that no other device does. That each one that is signed so does come is tested, and proved for the check of a single signature; tests with seven kinds of false signatures, and eight of false keys | `Owner::signer_of`, `person_key`, `checked_self_signing`; `owners.py: false_signatures`, `false_self_signing`, `false_master`, `swapped_keys`, `replaced_self_signing` |
| The list names each device that a yes covers by then, with its key, and `agree` takes no yes if one is missing: whoever reads after your yes could do so before, or stood on the list, or came to be known later | library | proof, for each device that is known, listed by the server and of a member; tests that it is printed | `Client::agree` (`shown`); `owners.py: one_question`, `late_master`, `device_since_the_list` |
| Below "you agreed that these read" stands nobody to whom you did not agree, and of a person agreed to by name it is said that they have a master key now | both | tests | `owners.py: one_question`, `late_master` |
| You are told of a new device of somebody whose others are known, unless you agreed to it or to the master key of its owner, or it is your own and `verify` covers it | both | tests | `owners.py: late_master`, `signed_meanwhile`, `one_question`; `attacks.py: first_label` |
| A device that its owner did not sign is asked about by itself, and marked | both | proof that it gets no key; tests | `Client::next` (`letters`); `owners.py: false_signatures` |
| If somebody's master key is another one than before, nothing goes out in rooms with them before you agree to it, and you are warned, whatever else there is to warn of | both | proof that no device of theirs gets a key, and that a warning gets in however many there are; tests that an answer with another master key gives one, and that it stays until you saw it | `Client::next` (`letters`, `sealed`), `Client::warn` (`told`); `owners.py: changed_master` |
| That a master key is no longer shown, or shown wrongly, lets nobody read and makes nobody forgotten | library | proof that it is kept; tests | `KnownDevices::learn_owner`; `owners.py: vanished_master`, `false_master` |
| A name stands for one list: nobody is added under it, and the list of another login or of an older copy has another one | library | proof that a list keeps its name and people or is emptied, and that a new one gets a name that none has; chance that no earlier list had it, one in 900 million; tests | `Client::next`, `Client::ask` (`kept`), `Client::agree` (`lists`); `attacks.py: named_lists`, `list_of_another_login`, `same_people` |
| That list was shown before you could agree to it, and is printed before your word counts | program | tests | `attacks.py: unseen_list`, `late_reader` |
| The list says how many can read and how many are new, shows the new ones first and nothing invisible, and `agree` says how many messages go out | program | tests | `attacks.py: shown_list`, `false_names`, `yes_to_many` |
| Once this device saw a room encrypted, nothing that you write there goes out readable for the server, whatever it says later | library | proof that no plain message goes out, and that what goes out is your message, encrypted, for every step from a new login on; tests that a saved state is read back right | `Client::next` (`never_plain`, `encrypted`), `EncryptedRooms::add`; `scenarios.py: once_encrypted` |
| Without `--not-encrypted`, nothing goes to a room that is not encrypted | both | tests | `attacks.py: plain_room`, `chosen_way` |
| A message goes to the room whose id is printed; a name that fits two rooms is refused | both | proof that a waiting message keeps its room; tests for the choice | `Client::say` (`added`), `Client::next` (`messages`); `attacks.py: chosen_room`, `chosen_way` |
| If a name leads to another room than the last time, the message waits, both ids are shown, and only `agree` with the name that is shown sends it, also if you agreed to everybody in both rooms | both | tests | `attacks.py: moved_name`, `moved_back` |
| Messages for one room go out in the order in which you wrote them. Only one that the server refused lets later ones pass | library | tests | `attacks.py: oldest_first` |
| Whoever left or was banned, as far as the server says, can't read what you write afterwards | library | proof for the devices that have the key; tests | `Client::next` (`sealed`); `attacks.py: comings_and_goings`, `banned_meanwhile`, `older_session`, `left_since` |
| A device that was once seen keeps its keys: others under its name are not used, and you are told | both | proof; tests for the telling | `KnownDevices::learn`; `scenarios.py: false_devices` |
| After a message went out, you are told which members can't read it | program | tests | `attacks.py: named_unread` |
| A message that nobody else could read is held | library | tests | `attacks.py: unread_message`; `scenarios.py: false_one_time_key` |
| A message to a usual encrypted room arrives, once, and the others can read it | both | tests with matrix-nio; nothing for Element | `scenarios.py: closed_room`, `both_begin`, `new_keys`; `attacks.py: tried_after_agreement` |

**Be sure what became of it**

| Promise | Who | Held by | Where |
|---|---|---|---|
| Status 0 of `send` means that the server accepted the message, also if only the printing failed | program | tests | `attacks.py: statuses`, `not_confirmed`, `refused_message` |
| Status 3 means that it is kept and a later call sends it, 4 that it is kept and does not go out by itself, 1 that nothing was done | program | tests | `attacks.py: statuses`, `ended_login` |
| If a message is not kept, that is said, and it is said only then: also if the disk fails after the new state is in place | program | tests | `attacks.py: busy_folder`, `plain_room`, `no_disk`, `unsure_disk`; `histories.py` |
| A message counts as sent only if the server named its event, or showed it in its room under our name for it | library | proof, but for the room in which it showed it; tests | `Client::answered` (`messages`), `Client::take_shown_draft` (`taken`); `attacks.py: no_receipt`, `shown_draft` |
| Whatever calls follow each other: a message that was kept waits unchanged, or the server gave a receipt for it, or showed it, or you gave it up | library | proof over all histories of calls, for a state that comes back from its file as it was; tests | `keeps_or_ends` in `proofs/Histories.antt`; `histories.py`; `attacks.py: dropped_message` |
| If `drop` could not be saved, it says whether the message may still go out. `agree` and `retry` say whether your word is kept | program | tests | `attacks.py: unsure_disk`, `unsaved_word` |
| Once the login is over, no message is said to go out by itself | program | tests | `attacks.py: ended_login` |
| For a room that you are no longer in, only `drop` is proposed | program | tests | `attacks.py: left_room` |
| `drop` gives one up only after its text was printed | program | tests | `attacks.py: unprinted_drop` |
| `retry --anyway` agrees to what this very call prints, and never to who may read in an encrypted room | both | tests | `attacks.py: named_newcomers`, `late_member`, `late_reader` |
| A message without an answer is not there twice after the next try | both | tests that its name stays the same; the rest is the server's memory | `attacks.py: not_confirmed`, `unsaved_acceptance`; `scenarios.py: cut_off_everywhere` |
| If a server may have forgotten that name, since the first try is an hour old and it left out a part of the room since then, you are asked first | library | tests | `attacks.py: forgotten_name`, `remembered_gap`; `histories.py` |

**Read**

| Promise | Who | Held by | Where |
|---|---|---|---|
| Each line says whether the message was encrypted, and by which device of its sender; nobody else's text can stand in front of that | both | tests | `attacks.py: false_front`, `squatted_session`, `first_label` |
| If the sender has a master key and did not sign that device, the line says so | both | tests | `owners.py: unsigned_writer` |
| An encrypted message that comes again under another id or time is not shown as a new one | library | tests | `attacks.py: repeated_message`, `forgotten_message`; `scenarios.py: copied_message` |
| No text of others controls the terminal, hides, or proposes a command | program | tests | `attacks.py: empty_cell`, `proposed_command`, `pasted_name` |
| `read` shows the last messages in the server's order, or says why there are fewer | both | tests | `attacks.py: partial_history`, `repeated_pages` |
| What can't be read has a line, and it says whether the key may still come, was refused, or is from before the login | both | tests | `attacks.py: unreadable`, `deep_event`; `scenarios.py: late_key` |
| `listen` begins with what other calls took in and nobody has read, or says how many of them it can't show | program | tests | `attacks.py: missed_messages` |
| If you leave a room with messages that nobody has read, you are told how many, and `read` with its id shows them as long as the server does | both | tests | `attacks.py: left_unread`; `histories.py` |
| If a room has more new messages than are counted, you are told | both | tests | `attacks.py: uncounted` |
| `listen` goes on after the connection was lost | program | tests | `attacks.py: broken_line` |
| You are told if somebody invites you, or removes you from a room | both | tests | `attacks.py: invited_and_removed` |
| A warning comes again until a call shows it in a terminal, or `listen` does | both | tests | `attacks.py: lasting_warning` |
| Other warnings can't crowd out that a device shows other keys, or that the state is an old copy | library | tests | `attacks.py: grave_warning` |
| Nobody can stop the program for good by what they write | both | tests | `attacks.py: deep_event`, `always_refused`, `many_letters`; `scenarios.py: nonsense` |

**Be known as yourself**

| Promise | Who | Held by | Where |
|---|---|---|---|
| `verify` says "verified" only if the server's answer just then has this device with its keys, signed by the self-signing key in that answer, which the master key in it signed. What earlier answers had does not count | both | proof for what `confirm_signed` says of the answer that it is given; tests that the program gives it the last one | `Client::confirm_signed` (`signed`); `owners.py: signed_device`, `not_taken`, `lost_signature` |
| `agree ROOM` says that this device is signed only if the last answer about your keys showed it | both | tests | `owners.py: lost_signature` |
| Once `verify` has found which master key is yours, nothing is signed under another one before the storage shows the same of that | library | proof; tests | `Client::sign_device` (`known`); `owners.py: other_master_without_proof` |
| Only the ids and public keys of this device are ever signed with your self-signing key, and only if the key in your secret storage is the one that the server shows | library | proof | `Client::sign_device` (`signed`); `owners.py: signed_device`, `not_signed` |
| The recovery key, and what it opens, goes out in no request and into no state | library | proof: the request is fixed by its contract, and `sign_device` changes no state | `Client::sign_device` (`signed`, `master`) |
| It is not shown, printed or named in an error | program | tests | `owners.py: signed_device`, `not_signed`, `hidden_key` |
| Each way to fail says what to do, and the same call works later, also after a cut at any request | both | tests | `owners.py: not_signed`, `not_taken`, `cut_while_signing` |
| Your other signed devices read without a question only after the storage showed that the master key is yours, and as long as the server shows that one | library | proof that the storage has to hold the private half of the master key that the server shows, and that nothing else says which one is yours; tests | `Client::sign_device` (`ours`), `Client::confirm_signed` (`only`, `shown`), `Client::is_own_master_shown`; `owners.py: own_devices`, `unproved_master`, `replaced_own_master` |
| `verify` says which of them those are, and `agree ROOM` shows your master key, whether it is known to be yours, and whether this device is signed | program | tests | `owners.py: own_devices`, `signed_device`, `replaced_own_master` |
| Others take the signature, and we take theirs | both | tests with mautrix; matrix-nio takes the signed keys; nothing for Element | `with_mautrix.py: signed_by_our_hand`, `signed_by_their_hand` |

**Keep the account**

| Promise | Who | Held by | Where |
|---|---|---|---|
| The password and the token go only to the server that was named, over TLS 1.3 with a valid certificate, or to this computer | program | proof that `http://` is for this computer; tests for certificates | `address`; `scenarios.py: refused_calls`, `over_tls`, `false_certificates` |
| The typed password or recovery key is not shown | program | tests | `scenarios.py: hidden_password`; `owners.py: hidden_key` |
| The state is a file that only you can read; if the folder is open to others, nothing runs | program | tests | `scenarios.py: refused_calls`; `attacks.py: no_disk` |
| What is sent was saved before, so a crash uses no key twice | both | proof that the library asks for it; tests with a kill | `Client::next` (`saved_first`); `scenarios.py: cut_off_everywhere`; `attacks.py: no_disk` |
| One-time keys are on the disk before the server gets them, and so is the key with which this device reads its own messages, before the first one of a session is encrypted | both | proof that the library asks for the save before each request; tests with a kill between | `Client::next` (`saved_first`); `attacks.py: killed_at_first_use` |
| What the server gets as the keys of this device is made of its ids, its public keys and its signatures | library | proof | `Client::next` (`uploads`) |
| The name of a message, which the server sees, says nothing of its text | library | proof that it is made of random bytes | `Client::say` (`name`) |
| The same at a power cut | program | nothing: the calls that wait for the disk are there and in order, by reading `Folder::write` | |
| A `login` whose state can't be saved is ended again, or you are told which device to remove | program | tests | `attacks.py: unsaved_login` |
| Once a login is on the disk, `login` says so and ends with 0, whatever fails then. The same goes for `logout` once it is done | program | tests | `attacks.py: half_done_login` |
| If the server has ended the login, you are told how to go on | program | tests | `attacks.py: ended_login` |
| `logout` says what is lost, refuses while messages wait, and changes nothing if the server can't be asked | program | tests | `attacks.py: logged_out` |

**Use the library**

| Promise | Who | Held by | Where |
|---|---|---|---|
| No answer makes it panic, and each step ends | library | proof; not for the end of steps that draw random bytes | `#![total]` in each `lib.rt`, `#[never_panics]`; `attacks.py: bounded_steps` |
| After a crash it asks for the same request again | library | proof that a request changes nothing | `Client::next` (`saved_first`) |
| A saved state reads back as the same | library | tests, by each call of the program | `scenarios.py: closed_room` |
| It reads and writes nothing by itself | library | nothing: by its signatures and the text of `lib.rt` | |

## Together

| Promise | Who | Held by | Where |
|---|---|---|---|
| Two calls at once: one works, the other changes nothing and says so. `waiting` works beside any other | program | tests | `scenarios.py: refused_calls`; `attacks.py: busy_folder` |
| If somebody comes while you decide, your word for the older list counts for nothing | both | proof, tests | `Client::agree` (`agreed`); `attacks.py: late_reader` |
| A message that is held stays so after the reason is gone, and that is said, with the way to send it | both | tests | `attacks.py: late_member`; `owners.py: signed_meanwhile` |
| A message that waits is held if somebody came since, also in a room that is not encrypted | library | tests | `attacks.py: late_member`, `late_reader`, `back_again` |
| A message that waits, for a room that is encrypted by now, goes out encrypted or is held | library | proof that it is not plain; tests | `Client::next` (`never_plain`); `attacks.py: encrypted_meanwhile` |
| A full disk after the server took a message: that is said, and it is not sent twice | program | tests | `attacks.py: unsaved_acceptance` |
| After weeks away, others could still write to you, and you can read it | both | tests with all one-time keys used up | `scenarios.py: used_up` |
| An older copy of the state is noticed when a sync shows a message of this device that it does not know, or one in a session that it does not know. Then it makes new keys, and says so, also in `send` | both | tests | `attacks.py: noticed_copy`, `copy_without_session` |
| It goes on with a state of 0.3.0 and all that waits there | both | tests, with the released 0.3.0 | `upgrades.py` |
| It goes on with a state of 0.2: agreements stay exactly as they are, nobody's master key counts as agreed to, and the keys of all readers are asked for before the next message | both | tests, with the released 0.2.0 | `upgrades.py` |
| It goes on with a state of 0.1: whoever has the key of a room and is still in it counts as agreed to, everybody else is asked about, and what waits stays | both | tests, also with the released 0.1.1 | `attacks.py: older_state`; `upgrades.py` |
| The state of a newer version is named as that, and stays as it is | both | tests | `attacks.py: newer_state` |

## What we rely on

- **The server's word** on who is in a room, with which devices, and who left. If it hides somebody, you are not asked about them, but they get no key from you.
- **The server's memory** for names of messages. The specification sets no time for it. If it forgets one within an hour, or shows us a room without our own message in it, a message that is tried again is there twice.
- **AnTT and Rattle's compiler.** If they are wrong, the proofs may be, or the program is another one.
- **The definitions in `specs`** are those of Matrix. Tests against matrix-nio, vodozemac and tuwunel look for that.
- **ratchet and curdle**, for encryption and TLS. If they fail, others read along.
- **The system's random bytes.** If they repeat, keys do too.
- **The disk** keeps what it confirmed. If not, a key may be used twice.
- **The clock**, for certificates, for whether a message is older than the login, and for how long one waits. If it is wrong, nothing connects.

## What we do not promise

- **That you read the list.** In a large room questions go on, for each newcomer and each device that its owner did not sign, and `agree` can't tell a yes out of habit from one that was thought about.
- **That a master key or a device belongs to a person.** The first one that the server shows may be its own. Compare the key that `agree` shows with the one that
  they see, by another way.
- **That a message is from the person whose name it has.** A signature says that whoever has the master key took the device as theirs. Whose master key that is, only a
  comparison tells, so `read` says "not verified" of such a device too.
- **That a replaced self-signing key is dead.** Matrix has no way to take one back. A server can go on showing an older one of the same master key, and then what
  that signed still counts. The same goes for your own: a server that serves your old keys and your old storage together looks right to `verify`. So after a theft
  change the recovery key too, and look at the devices that `verify` lists.
- **That your other clients are honest.** After `verify`, each device that your account signs may read what you write here.
- **That Element will always talk to us.** It has announced to exclude devices that are not verified, at a date that is open. After `verify` this one is
  signed as the specification says, and nobody has tried that with Element.
- **That those you agreed to keep it to themselves**, or that nobody else has their keys.
- **That past messages stay secret** if somebody gets the state file. It is not encrypted, and holds the keys of what you read and of what comes next.
- **Backups.** Never restore the state or use it on two computers: log in anew on each. An old copy is noticed only once the server shows a message that it
  does not know, so the first message after it may use a key again. Older messages can't be read after a new login; keep Element for them.
- **Going back to an older version.** 0.3.0 and 0.2 name the state of 0.3.1 as newer, and 0.1 calls it damaged. Use `logout`, and log in with the older one. A copy of the folder from before is no way back: it would use keys twice.
- **Order, times and gaps.** They are the server's word. Times are UTC.
- **That a message goes out only when you say so.** One that waits goes out with any later call, also a month later. `drop` it if it is stale.
- **That `listen` shows a line only once.** If it is stopped between a line and the save after it, the line comes again. None is left out for that.
- **That an interrupted `send` tells what it did.** Look at `waiting` first and then at the room, and write the text again only if it is in neither.
- **Other calls while `listen` runs.** Only `waiting` works. Stop `listen`, write, and start it again: it begins with what came in between.
- **Edited and withdrawn messages.** An edit is a new line that begins with `*`, and a withdrawal is not shown while `listen` runs.
- **Pictures, files, threads, joining rooms.** You see the kind of what you miss. Use another client.
- **Servers whose address differs from their name** (`.well-known`). Give the address of the server itself.
- **An end within a certain time.** An answer may take five minutes, and a busy server is asked ten times. Use `timeout` in a script.
- **Accounts whose answers are over 64 MB.** They can't be used.
- **Several requests at once**, for those who use the library: hand in one answer before you ask for the next.
