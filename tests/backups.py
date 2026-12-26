"""Room key backups on loopback. Usage: tests/backups.py PROGRAM [NAME...]"""

import json
import os
import pty
import resource
import select
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier

import vodozemac as v

from attacks import BOB, MALLORY, PROGRAM, ROOM, good, refused, scene as login
from made_up import ALICE, MEGOLM, Device, Writer, from_base64, joined, recovery_text, small_files, text_of, to_base64
from owners import hidden_key_for, scene_with_vault, verify

SECRET = "m.megolm_backup.v1"
ALGORITHM = SECRET + ".curve25519-aes-sha2"
LABEL = "[encrypted, backup key, sender NOT verified]"


class Backup:
    def __init__(self, server, owner, vault):
        self.secret = v.PkDecryption()
        self.writer = v.PkEncryption.from_key(self.secret.public_key)
        self.rooms = {}
        self.puts = []
        self.version = "1"
        self.auth = owner.master.sign({"public_key": text_of(self.secret.public_key)}, ALICE)
        sealed = vault.sealed(SECRET, text_of(self.secret.key).encode())
        server.account_data[SECRET] = {"encrypted": {vault.ID: sealed}}
        server.account_data["m.key_backup"] = {"enabled": True}
        self.other = server.answer
        server.answer = self.answer

    def answer(self, path, sent):
        receipt = {"count": sum(len(room["sessions"]) for room in self.rooms.values()), "etag": str(len(self.puts))}
        if path.endswith("/room_keys/version"):
            if self.version is None:
                return None
            return {**receipt, "version": self.version, "algorithm": ALGORITHM, "auth_data": self.auth}
        if "/room_keys/keys?" in path:
            if not path.endswith("?version=" + str(self.version)):
                return None
            if sent is None:
                return {"rooms": self.rooms}
            self.puts.append(sent)
            for room, contents in sent["rooms"].items():
                for name, entry in contents["sessions"].items():
                    self.add(room, name, entry)
            return {**receipt, "etag": str(len(self.puts)), "count": sum(len(r["sessions"]) for r in self.rooms.values())}
        return self.other(path, sent)

    def add(self, room, name, entry):
        sessions = self.rooms.setdefault(room, {"sessions": {}})["sessions"]

        def order(key):
            return (not key["is_verified"], key["first_message_index"], key["forwarded_count"])

        if name not in sessions or order(entry) < order(sessions[name]):
            sessions[name] = entry

    def entry(self, session, identity, signing, index=0):
        plain = {"algorithm": MEGOLM, "sender_key": identity, "sender_claimed_keys": {"ed25519": signing},
                 "forwarding_curve25519_key_chain": [], "session_key": text_of(session.export_at(index))}
        encrypted = self.writer.encrypt(json.dumps(plain).encode())
        return {"first_message_index": index, "forwarded_count": 0, "is_verified": True,
                "session_data": {"ephemeral": to_base64(encrypted.ephemeral_key), "mac": to_base64(encrypted.mac),
                                 "ciphertext": to_base64(encrypted.ciphertext)}}

    def open(self, name):
        encrypted = self.rooms[ROOM]["sessions"][name]["session_data"]
        message = v.Message.from_base64(encrypted["ciphertext"], encrypted["mac"], encrypted["ephemeral"])
        plain = json.loads(self.secret.decrypt(message))
        assert plain["algorithm"] == MEGOLM and not plain.get("shared_history", False)
        session = v.InboundGroupSession.import_session(v.ExportedSessionKey(plain["session_key"]))
        assert session.session_id == name
        return session


def scene():
    server, alice, bob, owner, vault = scene_with_vault()
    backup = Backup(server, owner, vault)
    writer = Writer(server, bob, ROOM)
    reader = v.InboundGroupSession(writer.group.session_key)
    server.chunk = [writer.event("before login", "$first")]
    backup.add(ROOM, reader.session_id, backup.entry(reader, bob.identity, bob.signing))
    return server, alice, bob, owner, vault, backup, reader


def restore(alice, vault, **settings):
    return alice.run("restore", text=vault.recovery_key + "\n", **settings)


def from_vodozemac():
    server, alice, bob, owner, vault, backup, reader = scene()
    before = alice.state()
    backup.auth.pop("signatures")  # The private key in secret storage suffices for restore.
    server.chunk[0]["sender"] = ALICE
    assert "before login" not in good(alice.run("read", ROOM))[1]
    for _ in range(2):
        outcome = good(restore(alice, vault))
        assert alice.state()["readers"] == before["readers"]
        line = good(alice.run("read", ROOM))[1]
        assert LABEL in line and "before login" in line and "by this device" not in line, line
        for secret in [vault.recovery_key, to_base64(vault.key), text_of(backup.secret.key)]:
            assert secret not in str((server.requests, outcome, alice.state()))


def repeated_event():
    server, alice, bob, owner, vault, backup, reader = scene()
    good(restore(alice, vault))
    assert LABEL in good(alice.run("read", ROOM))[1]
    good(restore(alice, vault))
    server.chunk[0]["event_id"] = "$repeated"
    line = good(alice.run("read", ROOM))[1]
    assert "copy of an older message" in line and "before login" not in line, line


def to_vodozemac():
    server, alice, bob, owner, vault, backup, _ = scene()
    good(verify(alice, vault))
    good(alice.run("send", ROOM, text="for a new device"))
    event = server.messages()[-1]
    session = backup.open(event["session_id"])
    message = session.decrypt(v.MegolmMessage.from_base64(event["ciphertext"]))
    assert json.loads(message.plaintext)["content"]["body"] == "for a new device"
    sent = str(server.requests)
    for secret in (text_of(session.export_at(0)), alice.state()["readers"][-1]["session"], vault.recovery_key,
                   to_base64(vault.key), text_of(backup.secret.key), to_base64(owner.master.seed), to_base64(owner.self_signing.seed)):
        assert secret not in sent, "a secret went out"
    assert len(backup.puts) == 1
    item = backup.puts[0]["rooms"][ROOM]["sessions"][event["session_id"]]
    assert set(item) == {"first_message_index", "forwarded_count", "is_verified", "session_data"}
    assert item["first_message_index"] == item["forwarded_count"] == 0 and item["is_verified"] is False
    assert set(item["session_data"]) == {"ephemeral", "ciphertext", "mac"}


def restore_cuts():
    server, alice, bob, owner, vault, backup, reader = scene()
    before = alice.state()
    for part in ("/room_keys/version", "default_key", "m.secret_storage.key.", SECRET, "/room_keys/keys?"):
        for _ in range(2):
            server.cut = lambda path: part in path
            refused(restore(alice, vault))
            assert alice.state() == before
        server.honest()
    refused(alice.with_bad_disk(small_files, "restore", text=vault.recovery_key + "\n"))
    assert alice.state() == before
    server.requests.clear()
    good(restore(alice, vault))
    assert len(server.requests) == 5 and all(body is None for _, body in server.requests)
    assert len(alice.state()["archive"]) == 1


def only_earlier():
    server, alice, bob, owner, vault, backup, reader = scene()
    sessions = backup.rooms[ROOM]["sessions"]

    def replace(index, identity=bob.identity, signing=bob.signing, source=reader):
        entry = backup.entry(source, identity, signing, index)
        entry["first_message_index"] = 0
        sessions[reader.session_id] = entry
        good(restore(alice, vault))
        return alice.state()["archive"]

    first = replace(12)
    assert len(first) == 1
    assert replace(15) == first
    assert replace(1, signing=text_of(backup.secret.public_key)) == first
    assert replace(0, identity=text_of(backup.secret.public_key)) == first
    changed = bytearray(from_base64(text_of(reader.export_at(0))))
    changed[5] ^= 1
    other = v.InboundGroupSession.import_session(v.ExportedSessionKey(to_base64(changed)))
    assert replace(0, source=other) == first
    assert replace(4) != first
    assert "before login" not in good(alice.run("read", ROOM))[1]
    assert replace(0)[0]["session"] == text_of(reader.export_at(0))
    assert LABEL in good(alice.run("read", ROOM))[1]


def false_archive():
    """A wrong key must leave the message waiting for the real one."""
    server, alice, bob, owner, vault, backup, _ = scene()
    writer = Writer(server, bob, ROOM)
    reader = v.InboundGroupSession(writer.group.session_key)
    changed = bytearray(from_base64(text_of(reader.export_at(0))))
    changed[5] ^= 1
    other = v.InboundGroupSession.import_session(v.ExportedSessionKey(to_base64(changed)))
    backup.add(ROOM, reader.session_id, backup.entry(other, bob.identity, bob.signing))
    server.chunk = [writer.event("eventually", "$later")]
    server.syncs[0]["rooms"]["join"][ROOM]["timeline"]["events"] = server.chunk
    good(alice.run("rooms"))
    assert alice.state()["waiting"]
    assert "eventually" not in good(restore(alice, vault))[1]
    assert alice.state()["waiting"]
    server.syncs.append({"to_device": {"events": [writer.letter()]}})
    shown = good(alice.run("read", ROOM))[1]
    assert "eventually" in shown and LABEL not in shown and not alice.state()["waiting"], shown


def restore_changed():
    server, alice, bob, owner, vault, backup, reader = scene()
    before = alice.state()

    def rotate(path, status, answer):
        if path.endswith("/room_keys/version"):
            backup.version = "2"
        return status, answer

    server.change = rotate
    outcome = alice.run("restore")
    refused(outcome)
    assert "It is not kept" not in outcome[2] and alice.state() == before
    server.honest()
    good(restore(alice, vault))
    assert LABEL in good(alice.run("read", ROOM))[1]


def master_missing():
    server, alice, bob, owner, vault, backup, reader = scene()
    good(verify(alice, vault))
    assert "no room keys" in good(alice.run("backup"))[1]
    assert not backup.puts
    server, alice, bob, owner, vault, backup, reader = scene()
    master = server.account_data.pop("m.cross_signing.master")
    shown = good(verify(alice, vault))[1]
    assert "this device is verified" in shown and "room keys will not be backed up" in shown
    good(alice.run("send", ROOM, text="one"))
    refused(alice.run("backup"))
    assert not backup.puts
    server.account_data["m.cross_signing.master"] = master
    good(verify(alice, vault))
    assert len(backup.puts) == 1


def direct_wins():
    server, alice, bob, owner, vault, backup, reader = scene()
    writer = Writer(server, bob, ROOM)
    older = v.InboundGroupSession(writer.group.session_key)
    first = writer.event("earlier", "$earlier")
    letter = writer.letter(session_key=text_of(writer.group.session_key))
    last = writer.event("later", "$later")
    server.syncs[0]["to_device"] = {"events": [letter]}
    server.chunk = [last, first]
    assert "later" in good(alice.run("read", ROOM))[1]
    before = alice.state()["readers"]
    for identity in (text_of(backup.secret.public_key), bob.identity):
        backup.rooms.clear()
        backup.add(ROOM, older.session_id, backup.entry(older, identity, bob.signing))
        good(restore(alice, vault))
        assert alice.state()["readers"] == before
        lines = good(alice.run("read", ROOM))[1].splitlines()
        assert any("later" in line and LABEL not in line for line in lines)
        # Whoever the backup names as the sender: that is not shown, and the message can't be read otherwise.
        assert any("earlier" in line and LABEL in line for line in lines), lines


def squatted_session():
    """A member who sends on the key of a room, late or for another room, keeps nobody from restoring it. Nor does what another client then puts into the
    backup for that other room."""
    other = "!aaa:chat.test"
    for room_id, is_late, is_in_backup in ((ROOM, True, False), (other, True, False), (other, False, False), (other, True, True)):
        server, alice, bob, owner, vault, backup, _ = scene()
        mallory = Device(MALLORY, "MALDEV")
        server.devices[MALLORY] = [mallory]
        server.syncs[0]["rooms"]["join"][ROOM]["state"]["events"] += joined(MALLORY)
        theirs, squatter = Writer(server, bob, ROOM), Writer(server, mallory, ROOM)
        whole = v.InboundGroupSession(theirs.group.session_key)
        server.chunk = [theirs.event("early", "$early")]
        key = text_of(theirs.group.session_key) if is_late else theirs.first_key
        genuine = backup.entry(whole, bob.identity, bob.signing)
        backup.rooms = {}
        if is_in_backup:
            late = v.InboundGroupSession(v.SessionKey(key))
            backup.add(room_id, whole.session_id, backup.entry(late, mallory.identity, mallory.signing, index=1))
        else:
            server.syncs[0]["to_device"] = {"events": [squatter.letter(key, whole.session_id, room_id)]}
        backup.add(ROOM, whole.session_id, genuine)
        good(alice.run("rooms"))
        for _ in range(2):
            good(restore(alice, vault))
            shown = good(alice.run("read", ROOM))[1]
            assert LABEL in shown and "early" in shown, (room_id, is_late, is_in_backup, shown)


def earlier_key():
    """If the key of a room comes again from an earlier message on, the backup gets it again."""
    server, alice, bob, owner, vault, backup, reader = scene()
    good(verify(alice, vault))
    writer = Writer(server, bob, ROOM)
    writer.event("skipped", "$skipped")
    for key, index in ((text_of(writer.group.session_key), 1), (writer.first_key, 0)):
        server.syncs.append({"to_device": {"events": [writer.letter(session_key=key)]}})
        good(alice.run("rooms"))
        assert backup.open(writer.group.session_id).first_known_index == index


def says_what_to_do():
    """Each way to fail names its reason and the next step, and the state stays as it was."""
    server, alice, bob, owner, vault, backup, reader = scene()
    before = alice.state()

    def fails(text, *parts):
        said = refused(alice.run("restore", text=text + "\n"))
        assert all(part in said for part in parts) and alice.state() == before, said

    about = server.account_data[f"m.secret_storage.key.{vault.ID}"]
    fails("tom the cat", "is wrong or missing", "Read it again")
    fails(recovery_text(os.urandom(32)), "does not open your secret storage", "use that one")
    about["passphrase"] = {"algorithm": "m.pbkdf2", "salt": "salt", "iterations": 5}
    fails("tom the cat", "made with a passphrase", "It has a recovery key too")
    check = about.pop("iv"), about.pop("mac")
    fails(recovery_text(os.urandom(32)), "does not open your secret storage")
    about["iv"], about["mac"] = check
    key = backup.auth["public_key"]
    backup.auth["public_key"] = bob.identity
    fails(vault.recovery_key, "is right", "set up the backup again")
    backup.auth["public_key"] = key
    for name, part in ((SECRET, "Turn the backup on"), ("m.secret_storage.default_key", "Set up recovery")):
        entry = server.account_data.pop(name)
        fails(vault.recovery_key, part)
        server.account_data[name] = entry
    server.change = lambda path, status, answer: (401, {"errcode": "M_UNKNOWN_TOKEN"}) if "/room_keys/" in path else (status, answer)
    fails(vault.recovery_key, "has ended this login")
    asked = []

    def busy(path, status, answer):
        asked.append(path)
        return (429, {"errcode": "M_LIMIT_EXCEEDED", "retry_after_ms": 100}) if len(asked) == 1 else (status, answer)

    server.change = busy
    good(restore(alice, vault))
    server.honest()
    backup.rooms[ROOM]["sessions"]["none"] = {}
    said = refused(restore(alice, vault))
    assert "trying again does not help" in said, said
    backup.version = None
    said = refused(restore(alice, vault))
    assert "Set one up in another client" in said, said


def typed(alice, vault, before_the_question, keys=b""):
    """All that a shell shows if the recovery key is typed while `matrix.sh restore` runs, and what it said until then."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../programs/matrix/matrix.sh")
    shell, terminal = pty.fork()
    if shell == 0:
        os.execve("/bin/bash", ["bash", "--norc", "--noprofile", "-i"], {
            **alice.environment, "MATRIX": PROGRAM, "PATH": "/usr/bin:/bin", "HOME": alice.folder, "PS1": "READY> ", "TERM": "dumb"})
    screen = b""

    def until(part, seconds):
        nonlocal screen
        seen, end = b"", time.monotonic() + seconds
        while part not in seen and time.monotonic() < end:
            if select.select([terminal], [], [], 0.1)[0]:
                seen += os.read(terminal, 65536)
        screen += seen
        return part in seen

    try:
        assert until(b"READY> ", 20)
        os.write(terminal, f"sh {script} restore\n".encode())
        assert until(b"only when you are asked" if before_the_question else b"recovery key: ", 20), screen
        if keys:
            os.write(terminal, keys)
            until(b"READY> ", 1)
        os.write(terminal, vault.recovery_key.encode() + b"\n")
        assert until(b"READY> ", 20), screen
        until(b"never", 0.5)
    finally:
        os.kill(shell, signal.SIGKILL)
        os.waitpid(shell, 0)
        os.close(terminal)
    return screen.decode()


def typed_early():
    """A key that is typed before the question does not end up in the shell if the call fails, and works if it does not."""
    for fails in (True, False):
        server, alice, bob, owner, vault, backup, reader = scene()
        if fails:
            backup.version = None
        answer = server.answer

        def slow(path, sent):
            if path.endswith("/room_keys/version"):
                time.sleep(1)
            return answer(path, sent)

        server.answer = slow
        screen = typed(alice, vault, True)
        assert vault.recovery_key not in screen and "command not found" not in screen, screen
        assert ("room keys restored: 1" in screen) != fails, screen


def stopped_question():
    """Neither Ctrl-Z nor Ctrl-\\ at the question shows the key or writes a core dump, which would have it."""
    limit = resource.getrlimit(resource.RLIMIT_CORE)
    resource.setrlimit(resource.RLIMIT_CORE, (limit[1], limit[1]))
    for keys in (b"\x1a", b"\x1c"):
        server, alice, bob, owner, vault, backup, reader = scene()
        screen = typed(alice, vault, False, keys)
        assert vault.recovery_key not in screen and "room keys restored: 1" in screen and "Quit" not in screen, screen
    resource.setrlimit(resource.RLIMIT_CORE, limit)


def without_backup():
    """An account that has none is not told so with each call. If one is gone that had keys, that is told, by `listen` once."""
    server, alice, bob, owner, vault, backup, reader = scene()
    backup.version = None
    good(verify(alice, vault))
    assert "backup" not in good(alice.run("send", ROOM, text="one"))[2]
    backup.version = "1"
    good(alice.run("rooms"))
    assert len(backup.puts) == 1
    backup.version = None
    answer = server.answer

    def slow(path, sent):
        if "/sync" in path:
            time.sleep(0.2)
        return answer(path, sent)

    server.answer = slow
    said = alice.run("listen", limit=3)[2]
    assert len(server.sent("/sync")) > 4 and said.count("NOT in your backup") == 1, said


def cannot_open():
    server, alice, bob, owner, vault, backup, reader = scene()
    before = alice.state()
    refused(alice.run("restore", text="wrong key\n"))
    auth = deepcopy(backup.auth)
    backup.auth["public_key"] = bob.identity
    refused(restore(alice, vault))
    backup.auth = auth
    original = deepcopy(backup.rooms)
    for name in ("mac", "ephemeral", "ciphertext"):
        backup.rooms = deepcopy(original)
        backup.rooms[ROOM]["sessions"][reader.session_id]["session_data"][name] = to_base64(bytes(8 if name == "mac" else 32))
        refused(restore(alice, vault))
        assert not alice.state()["archive"]
    backup.rooms = original
    backup.rooms[ROOM]["sessions"][bob.signing] = backup.entry(reader, bob.identity, bob.signing)
    refused(restore(alice, vault))
    assert len(alice.state()["archive"]) == 1
    assert alice.state()["readers"] == before["readers"]


def signed_only():
    server, alice, bob, owner, vault, backup, reader = scene()
    good(alice.run("send", ROOM, text="private"))
    refused(alice.run("backup"))
    signed = deepcopy(backup.auth)
    backup.auth.pop("signatures")
    good(verify(alice, vault))
    refused(alice.run("backup"))
    backup.auth = {**signed, "public_key": bob.identity}
    refused(alice.run("backup"))
    backup.auth = owner.master.sign({"public_key": to_base64(bytes(32))}, ALICE)
    refused(alice.run("backup"))
    backup.auth = signed
    server.account_data["m.key_backup"] = {"enabled": False}
    refused(alice.run("backup"))
    good(alice.run("rooms"))
    assert not backup.puts
    del server.account_data["m.key_backup"]
    good(alice.run("rooms"))
    assert len(backup.puts) == 1
    good(alice.run("rooms"))
    assert len(backup.puts) == 1
    good(alice.run("backup"))
    assert len(backup.puts) == 2 and backup.puts[0] != backup.puts[1]


def upload_cuts():
    server, alice, bob, owner, vault, backup, reader = scene()
    good(verify(alice, vault))
    server.change = lambda path, status, answer: None if "/room_keys/keys?" in path else (status, answer)
    good(alice.run("send", ROOM, text="once"))
    assert len(backup.puts) == 1 and not alice.state()["receipt"]
    server.honest()
    good(alice.run("rooms"))
    assert len(backup.puts) == 2 and len(server.messages()) == 1
    backup.rooms.clear()
    good(alice.run("rooms"))
    assert len(backup.puts) == 3
    backup.version = None
    refused(alice.run("backup"))
    assert len(backup.puts) == 3
    backup.version = "2"

    def rotate(path, status, answer):
        if path.endswith("/room_keys/version"):
            backup.version = "3"
        return status, answer

    server.change = rotate
    refused(alice.run("backup"))
    assert alice.state()["receipt"]["version"] == "1"
    server.honest()
    good(alice.run("rooms"))
    assert alice.state()["receipt"]["version"] == "3"
    assert len(backup.puts) == 4


def lost_during_upload():
    """The server reports fewer keys in the PUT response than were present at discovery."""
    server, alice, bob, owner, vault, backup, reader = scene()
    good(verify(alice, vault))
    good(alice.run("send", ROOM, text="first"))
    initial = alice.state()["receipt"]
    assert initial["count"] == 2

    def deleted(path, status, answer):
        if path.endswith("/room_keys/version"):
            backup.rooms.clear()
        return status, answer

    server.change = deleted
    refused(alice.run("backup"))
    assert alice.state()["receipt"] == initial
    server.honest()
    good(alice.run("rooms"))
    assert len(backup.puts) == 3
    backup.open(server.messages()[-1]["session_id"])


def different_key():
    """A signature never gets old, so the server can show an older backup, whose key somebody may have. Nothing goes there before the person says so, also
    not after a room's key was replaced. Then all readers go there, even if the version, count and revision are unchanged."""
    server, alice, bob, owner, vault, backup, reader = scene()
    good(verify(alice, vault))
    good(alice.run("send", ROOM, text="sent once"))
    event = server.messages()[-1]
    before = backup.open(event["session_id"])
    assert len(backup.puts) == 1
    backup.secret = v.PkDecryption()
    backup.auth = owner.master.sign({"public_key": text_of(backup.secret.public_key)}, ALICE)
    refused(restore(alice, vault))  # The signature cannot fix a stale secret.
    for _ in range(2):
        assert "another backup than the one" in good(alice.run("rooms"))[2]
    assert "another backup than the one" in good(alice.run("send", ROOM, text="sent later"))[2]
    writer = Writer(server, bob, ROOM)
    first = text_of(writer.group.session_key)
    writer.event("skipped", "$skipped")
    for key in (text_of(writer.group.session_key), first):
        server.syncs.append({"to_device": {"events": [writer.letter(session_key=key)]}})
        assert "another backup than the one" in good(alice.run("rooms"))[2]
    assert len(backup.puts) == 1
    good(alice.run("backup"))
    assert len(backup.puts) == 2
    assert "another backup" not in good(alice.run("rooms"))[2]
    # Inspect what was sent even if the server kept the first entry on a tie.
    backup.rooms = backup.puts[-1]["rooms"]
    assert text_of(backup.open(event["session_id"]).export_at(0)) == text_of(before.export_at(0))
    assert len(server.messages()) == 2


def earlier_state():
    server, alice, bob, owner, vault, backup, reader = scene()
    filename = Path(alice.folder) / "state"
    state = alice.state()
    assert state["version"] == 5 and state.pop("archive") == [] and state.pop("receipt") is None
    filename.write_text(json.dumps({**state, "version": 4}))
    good(restore(alice, vault))
    saved = alice.state()
    assert saved["version"] == 5 and saved["archive"]
    for broken in (None, [], saved["archive"] * 2):
        changed = dict(saved, archive=broken)
        if broken == []:
            del changed["archive"]
        filename.write_text(json.dumps(changed))
        refused(alice.run("waiting"))


def no_forwarding():
    server, alice, bob, owner, vault, backup, reader = scene()
    good(restore(alice, vault))
    server.devices[ALICE] = [Device(ALICE, "OTHER").signed_by(owner)]
    assert "OTHER" in good(verify(alice, vault))[1]
    server.requests.clear()
    request = {"type": "m.room_key_request", "sender": ALICE,
               "content": {"action": "request", "requesting_device_id": "OTHER", "request_id": "one",
                           "body": {"algorithm": MEGOLM, "room_id": ROOM, "session_id": reader.session_id, "sender_key": bob.identity}}}
    server.syncs.append({"to_device": {"events": [request]}})
    good(alice.run("rooms"))
    good(alice.run("backup"))
    assert not backup.puts and not server.sent("/sendToDevice/")

    # Ask for a key actually received through Olm as well as the restored one.
    writer = Writer(server, bob, ROOM)
    server.syncs.append({"to_device": {"events": [writer.letter()]}})
    good(alice.run("rooms"))
    assert list(backup.puts[0]["rooms"][ROOM]["sessions"]) == [writer.group.session_id]
    server.requests.clear()
    request["content"]["request_id"] = "two"
    request["content"]["body"]["session_id"] = writer.group.session_id
    server.syncs.append({"to_device": {"events": [request]}})
    good(alice.run("rooms"))
    assert not server.sent("/sendToDevice/")


def waiting():
    server, alice, bob, owner, vault, backup, reader = scene()
    server.syncs[0]["rooms"]["join"][ROOM]["timeline"]["events"] = server.chunk
    good(alice.run("rooms"))
    assert alice.state()["waiting"]
    outcome = good(restore(alice, vault))
    assert LABEL in outcome[1] and "before login" in outcome[1]
    assert not alice.state()["waiting"]
    assert "before login" not in good(restore(alice, vault))[1]


def batches():
    server, alice, bob, owner, vault, backup, reader = scene()
    good(verify(alice, vault))
    writer = Writer(server, bob, ROOM)
    letters = []
    for _ in range(51):
        writer.group = v.GroupSession()
        letters.append(writer.letter(session_key=text_of(writer.group.session_key)))
    server.syncs.append({"to_device": {"events": letters}})
    server.cut = lambda path: "/room_keys/keys?" in path and len(backup.puts) == 1
    good(alice.run("rooms"))
    assert len(alice.state()["readers"]) == 51
    assert alice.state()["receipt"]["through"] == 50
    server.honest()
    good(alice.run("rooms"))
    assert [len(put["rooms"][ROOM]["sessions"]) for put in backup.puts] == [50, 1]
    assert alice.state()["receipt"]["through"] == 51
    backup.open(writer.group.session_id)
    good(alice.run("rooms"))
    assert len(backup.puts) == 2


def other_uploads():
    """What another device puts into the backup is no reason to send ours again. If keys are gone, it is."""
    server, alice, bob, owner, vault, backup, reader = scene()
    good(verify(alice, vault))
    good(alice.run("send", ROOM, text="one"))
    assert len(backup.puts) == 1
    ours = backup.rooms[ROOM]["sessions"][server.messages()[-1]["session_id"]]
    for _ in range(3):
        other = v.InboundGroupSession(v.GroupSession().session_key)
        backup.puts.append({"rooms": {ROOM: {"sessions": {other.session_id: backup.entry(other, bob.identity, bob.signing)}}}})
        backup.add(ROOM, other.session_id, backup.puts[-1]["rooms"][ROOM]["sessions"][other.session_id])
        good(alice.run("rooms"))
    assert len(backup.puts) == 4 and ours in backup.rooms[ROOM]["sessions"].values()
    backup.rooms.clear()
    good(alice.run("rooms"))
    assert len(backup.puts) == 5 and server.messages()[-1]["session_id"] in backup.rooms[ROOM]["sessions"]


def two_devices():
    """Two independent logins. Both see the same backup revision before either PUT."""
    server, alice, bob, owner, vault, backup, reader = scene()
    other, tablet, _ = login(BOB, login_device="TABLET")
    assert alice.state()["device"] != tablet.state()["device"]
    other.identities[ALICE] = owner
    other.account_data = server.account_data
    own = other.answer
    other.answer = lambda path, sent: backup.answer(path, sent) if "/room_keys/" in path else own(path, sent)
    for device, text in ((alice, "phone"), (tablet, "tablet")):
        good(verify(device, vault))
    barrier = Barrier(2)

    def together(path, status, reply):
        if path.endswith("/room_keys/version"):
            barrier.wait(timeout=20)
        return status, reply

    server.change = other.change = together
    with ThreadPoolExecutor(max_workers=2) as workers:
        runs = [workers.submit(device.run, "send", ROOM, text=text) for device, text in ((alice, "phone"), (tablet, "tablet"))]
        for run in runs:
            good(run.result())
    server.honest()
    other.honest()
    assert len(backup.puts) == 2
    for endpoint in (server, other):
        backup.open(endpoint.messages()[-1]["session_id"])
    good(restore(alice, vault))
    good(restore(tablet, vault))
    assert len(alice.state()["archive"]) == len(tablet.state()["archive"]) == 2


def hidden_recovery():
    hidden_key_for("restore", scene, b"room keys restored: 1")


SCENARIOS = [from_vodozemac, repeated_event, to_vodozemac, restore_cuts, restore_changed, only_earlier, direct_wins,
             false_archive, cannot_open, master_missing,
             signed_only, upload_cuts, lost_during_upload, different_key, earlier_state, no_forwarding, waiting, batches, two_devices, hidden_recovery,
             squatted_session, earlier_key, other_uploads, says_what_to_do, typed_early, stopped_question, without_backup]

if __name__ == "__main__":
    for check in SCENARIOS:
        if not sys.argv[2:] or check.__name__ in sys.argv[2:]:
            check()
            print(f"{check.__name__}: as expected", flush=True)
