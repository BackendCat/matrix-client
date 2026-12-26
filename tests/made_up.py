"""A made-up Matrix server on 127.0.0.1 that lies as it is told, and people whose devices are made with vodozemac."""

import base64
import copy
import ctypes
import errno
import hmac
import json
import os
import re
import resource
import signal
import struct
import subprocess
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import vodozemac
from Crypto.Cipher import AES
from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

from questions import question_in

ALICE = "@alice:chat.test"
OLM, MEGOLM = "m.olm.v1.curve25519-aes-sha2", "m.megolm.v1.aes-sha2"
TIME = 1766630000000


# In a program that starts with these, the disk fails.

def small_files():
    """No room for a state."""
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (100, 100))


def unsynced_folder():
    """A change of the folder is made, and then the disk does not say that it is written. The program opens the folder after its lock, which is number 3."""
    fsync, no_new_privileges, set_seccomp, filtered = 74, 38, 22, 2
    load, jump_if_equal, give, allow, fail = 0x20, 0x15, 0x06, 0x7FFF0000, 0x00050000 | errno.EIO
    steps = [(load, 0, 0, 0), (jump_if_equal, 0, 3, fsync), (load, 0, 0, 16), (jump_if_equal, 0, 1, 4), (give, 0, 0, fail), (give, 0, 0, allow)]
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *step) for step in steps))
    program = ctypes.create_string_buffer(struct.pack("HxxxxxxQ", len(steps), ctypes.addressof(code)))
    libc = ctypes.CDLL(None, use_errno=True)
    assert libc.prctl(no_new_privileges, 1, 0, 0, 0) == 0 and libc.prctl(set_seccomp, filtered, program, 0, 0) == 0, os.strerror(ctypes.get_errno())


def text_of(key):
    return key if isinstance(key, str) else key.to_base64()


def from_base64(text):
    return base64.b64decode(text + "=" * (-len(text) % 4))


def canonical(tree):
    return json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def to_base64(data):
    return base64.b64encode(data).decode().rstrip("=")


class SigningKey:
    """A key of a person, which signs like that of a device but is named by itself."""

    def __init__(self, seed=None):
        self.seed = seed or os.urandom(32)
        self.secret = ECC.construct(curve="Ed25519", seed=self.seed)
        self.public = to_base64(self.secret.public_key().export_key(format="raw"))

    def signature(self, tree):
        """Over all but the signatures that it has."""
        bare = {name: value for name, value in tree.items() if name not in ("signatures", "unsigned")}
        return to_base64(eddsa.new(self.secret, "rfc8032").sign(canonical(bare)))

    def sign(self, tree, user, name=None):
        """The tree with one signature more, under the key's own name if there is no other."""
        signatures = {of: dict(those) for of, those in tree.get("signatures", {}).items()}
        signatures.setdefault(user, {})[f"ed25519:{name or self.public}"] = self.signature(tree)
        return {**tree, "signatures": signatures}

    def shown(self, user, usage):
        return {"user_id": user, "usage": [usage], "keys": {f"ed25519:{self.public}": self.public}}


class Identity:
    """The master key of a person and the key that signs their devices."""

    def __init__(self, user):
        self.user, self.master, self.self_signing = user, SigningKey(), SigningKey()

    def answers(self):
        """What a server shows of them, by the names in its answer."""
        shown = self.master.sign(self.self_signing.shown(self.user, "self_signing"), self.user)
        return {"master_keys": self.master.shown(self.user, "master"), "self_signing_keys": shown}


class Vault:
    """The secret storage of a person: `entries` are the account's data, and `recovery_key` opens them."""

    ALGORITHM, ID = "m.secret_storage.v1.aes-hmac-sha2", "made-up/key"

    def __init__(self, identity, has_master=True):
        self.key = os.urandom(32)
        self.recovery_key = recovery_text(self.key)
        check = self.sealed("", bytes(32))
        self.entries = {
            "m.secret_storage.default_key": {"key": self.ID},
            f"m.secret_storage.key.{self.ID}": {"algorithm": self.ALGORITHM, "iv": check["iv"], "mac": check["mac"]},
            "m.cross_signing.self_signing": self.entry("m.cross_signing.self_signing", identity.self_signing),
        }
        if has_master:
            self.entries["m.cross_signing.master"] = self.entry("m.cross_signing.master", identity.master)

    def entry(self, name, key):
        return {"encrypted": {self.ID: self.sealed(name, to_base64(key.seed).encode())}}

    def sealed(self, name, plain):
        prior = hmac.digest(bytes(32), self.key, "sha256")
        first = hmac.digest(prior, name.encode() + b"\1", "sha256")
        second = hmac.digest(prior, first + name.encode() + b"\2", "sha256")
        iv = bytearray(os.urandom(16))
        iv[8] &= 0x7F
        ciphertext = AES.new(first, AES.MODE_CTR, nonce=b"", initial_value=bytes(iv)).encrypt(plain)
        return {"iv": to_base64(iv), "ciphertext": to_base64(ciphertext), "mac": to_base64(hmac.digest(second, ciphertext, "sha256"))}


def recovery_text(key):
    """A key as a person writes it down: https://spec.matrix.org/latest/client-server-api/#key-representation."""
    framed = b"\x8b\x01" + key
    parity = 0
    for byte in framed:
        parity ^= byte
    number, text = int.from_bytes(framed + bytes([parity])), ""
    while number:
        number, digit = divmod(number, 58)
        text = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[digit] + text
    return " ".join(text[at:at + 4] for at in range(0, len(text), 4))


class Device:
    """`identity` is a key of somebody else that the device claims as its own. `signed` may add what others sign of its keys."""

    def __init__(self, user, name, identity=None):
        self.user, self.name, self.account, self.readers = user, name, vodozemac.Account(), {}
        self.signed = lambda keys: keys
        self.identity = identity or self.account.curve25519_key.to_base64()
        self.signing = self.account.ed25519_key.to_base64()

    def sign(self, tree):
        signature = text_of(self.account.sign(canonical(tree)))
        return {**tree, "signatures": {self.user: {f"ed25519:{self.name}": signature}}}

    def keys(self):
        keys = {f"curve25519:{self.name}": self.identity, f"ed25519:{self.name}": self.signing}
        return self.signed(self.sign({"user_id": self.user, "device_id": self.name, "algorithms": [OLM, MEGOLM], "keys": keys}))

    def signed_by(self, identity):
        """This device, which its owner signs from now on."""
        self.signed = lambda keys: identity.self_signing.sign(keys, self.user)
        return self

    def one_time(self):
        self.account.generate_one_time_keys(1)
        key = text_of(list(self.account.one_time_keys.values())[0])
        self.account.mark_keys_as_published()
        return {"signed_curve25519:AAAA": self.sign({"key": key})}

    def open(self, content):
        """The letter for this device in a to-device event that begins a session."""
        first = vodozemac.PreKeyMessage.from_base64(content["ciphertext"][self.identity]["body"])
        _, plain = self.account.create_inbound_session(vodozemac.Curve25519PublicKey.from_base64(content["sender_key"]), first)
        return json.loads(plain)

    def take(self, letter):
        content = letter["content"]
        self.readers[content["session_id"]] = vodozemac.InboundGroupSession(vodozemac.SessionKey(content["session_key"]))

    def read(self, content):
        done = self.readers[content["session_id"]].decrypt(vodozemac.MegolmMessage.from_base64(content["ciphertext"]))
        return json.loads(done.plaintext)["content"]["body"]


class Server:
    """`syncs` are the answers to come, one for each sync, and `chunk` is the history, the newest first, given in pages. With `end` it is one page that
    leads there. `change(path, status, answer)` may lie, or give None if the answer is lost. Where `cut(path)` holds, the request itself is lost."""

    def __init__(self, login_device="ALICEDEV"):
        self.login_device = login_device
        self.syncs, self.chunk, self.requests, self.devices = [], [], [], {}
        self.alice_keys, self.alice_one_time, self.count, self.end = None, {}, 0, None
        self.identities, self.account_data = {}, {}
        self.change = lambda path, status, answer: (status, answer)
        self.cut = lambda path: False
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def handle_one(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                sent = json.loads(body) if body else None
                path = urllib.parse.unquote(self.path)
                outer.requests.append((path, sent))
                if outer.cut(path):
                    self.close_connection = True
                    return
                answer = outer.answer(path, sent)
                changed = outer.change(path, 200, answer) if answer is not None else outer.change(path, 404, {"errcode": "M_NOT_FOUND", "error": "made up"})
                if changed is None:
                    self.close_connection = True
                    return
                status, answer = changed
                raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_GET = do_POST = do_PUT = handle_one

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def honest(self):
        self.change = lambda path, status, answer: (status, answer)
        self.cut = lambda path: False

    def answer(self, path, sent):
        if "/login" in path:
            return {"user_id": ALICE, "device_id": self.login_device, "access_token": "made-up-token"}
        if "/keys/upload" in path:
            self.alice_keys = sent.get("device_keys", self.alice_keys)
            self.alice_one_time.update(sent.get("one_time_keys", {}))
            return {"one_time_key_counts": {"signed_curve25519": 50}}
        if "/keys/query" in path:
            users = sent["device_keys"]
            answer = {"device_keys": {user: {device.name: device.keys() for device in self.devices.get(user, [])} for user in users}}
            if ALICE in users and self.alice_keys:
                answer["device_keys"][ALICE][self.login_device] = self.alice_keys
            for user in users:
                for kind, key in self.identities[user].answers().items() if user in self.identities else ():
                    answer.setdefault(kind, {})[user] = key
            return answer
        if "/keys/signatures/upload" in path:
            for name, signatures in sent[ALICE][self.login_device]["signatures"].items():
                self.alice_keys = copy.deepcopy(self.alice_keys)
                self.alice_keys["signatures"].setdefault(name, {}).update(signatures)
            return {"failures": {}}
        if "/keys/claim" in path:
            return {"one_time_keys": {user: {device.name: device.one_time() for device in self.devices.get(user, []) if device.name in names}
                                      for user, names in sent["one_time_keys"].items()}}
        if "/sync" in path:
            self.count += 1
            news = self.syncs.pop(0) if self.syncs else {}
            return {"next_batch": f"s{self.count}", "device_one_time_keys_count": {"signed_curve25519": len(self.alice_one_time)}, **news}
        if "/messages" in path:
            asked = dict(part.split("=", 1) for part in path.split("?", 1)[1].split("&"))
            if self.end:
                return {"chunk": self.chunk, "end": self.end}
            begin = int(asked["from"][1:]) if asked["from"].startswith("p") else 0
            end = begin + int(asked["limit"])
            return {"chunk": self.chunk[begin:end], **({"end": f"p{end}"} if end < len(self.chunk) else {})}
        if "/account_data/" in path:
            return self.account_data.get(path.split("/account_data/", 1)[1])
        if "/send/" in path:
            return {"event_id": f"$sent{len(self.requests)}"}
        return {}

    def sent(self, part):
        return [(path, body) for path, body in self.requests if part in path]

    def letters(self):
        """All letters since `requests` was emptied, as (user, device, content)."""
        return [(user, name, content) for _, body in self.sent("/sendToDevice/") for user, devices in body["messages"].items() for name, content in devices.items()]

    def messages(self):
        """The contents of all messages for rooms since then."""
        return [body for _, body in self.sent("/send/")]


def state(kind, content, key="", sender=ALICE, time=TIME):
    return {"type": kind, "state_key": key, "content": content, "sender": sender, "event_id": f"${kind}{key}", "origin_server_ts": time}


def membership(kind, *users):
    return [state("m.room.member", {"membership": kind}, user) for user in users]


def joined(*users):
    return membership("join", *users)


def encryption(**settings):
    return state("m.room.encryption", {"algorithm": MEGOLM, **settings})


def name(text):
    return state("m.room.name", {"name": text})


def plain(body, event_id="$plain", sender="@bob:chat.test", time=TIME, **more):
    return {"type": "m.room.message", "sender": sender, "event_id": event_id, "origin_server_ts": time, "content": {"msgtype": "m.text", "body": body, **more}}


def room(*state_events, timeline=(), limited=False):
    return {"state": {"events": list(state_events)}, "timeline": {"events": list(timeline), "limited": limited}}


def news(**rooms):
    """A sync with changes of the joined rooms."""
    return {"rooms": {"join": rooms}}


class Alice:
    """The program, logged in. As long as she `agrees`, she answers yes to each question of `send` and `retry` who may read in a room."""

    agrees = True

    def __init__(self, program, server):
        self.program, self.server = program, server
        self.folder = tempfile.mkdtemp(prefix="alice-", dir=os.environ.get("TMPDIR"))
        self.environment = {"MATRIX_CLIENT_FOLDER": self.folder}
        self.login = self.run("login", server.address, "alice", text="made-up\n")

    def with_bad_disk(self, trouble, *arguments, text=""):
        """The same as `run_once`, with one of the functions above."""
        done = subprocess.run([self.program, *arguments], input=text.encode(), capture_output=True, env=self.environment, preexec_fn=trouble)
        return done.returncode, done.stdout.decode(), done.stderr.decode()

    def run(self, *arguments, text="", limit=60):
        """The exit code, or None after `limit` seconds, and both outputs."""
        outcome = self.run_once(*arguments, text=text, limit=limit)
        while self.agrees and arguments[0] in ("send", "retry") and outcome[0] == 4 and (asked := question_in(outcome[2])):
            outcome = self.run_once("agree", *asked, limit=limit)
        return outcome

    def run_once(self, *arguments, text="", limit=60):
        try:
            done = subprocess.run([self.program, *arguments], input=text.encode(), capture_output=True, timeout=limit, env=self.environment)
        except subprocess.TimeoutExpired as late:
            return None, (late.stdout or b"").decode(), (late.stderr or b"").decode()
        return done.returncode, done.stdout.decode(), done.stderr.decode()

    def agree(self):
        """Says yes to the question that `waiting` shows last."""
        return self.run("agree", *question_in(self.run("waiting")[1]))

    def waiting(self):
        """The names and the lines of the messages that wait."""
        code, listed, said = self.run("waiting")
        assert code == 0, said
        return {line.split(" ")[0]: line for line in listed.splitlines() if re.match(r"\w+ \[", line)}

    def state(self):
        with open(os.path.join(self.folder, "state")) as file:
            return json.load(file)


class Writer:
    """A session of Olm between a device and Alice, and one of Megolm for a room."""

    def __init__(self, server, device, room_id):
        self.device, self.room, self.group = device, room_id, vodozemac.GroupSession()
        self.first_key = text_of(self.group.session_key)
        self.alice = server.alice_keys["keys"]["curve25519:ALICEDEV"]
        self.alice_signing = server.alice_keys["keys"]["ed25519:ALICEDEV"]
        one_time = server.alice_one_time.popitem()[1]["key"]
        self.olm = device.account.create_outbound_session(
            vodozemac.Curve25519PublicKey.from_base64(self.alice), vodozemac.Curve25519PublicKey.from_base64(one_time))

    def letter(self, session_key=None, session_id=None, room_id=None):
        """The to-device event with the room's key."""
        content = {"algorithm": MEGOLM, "room_id": room_id or self.room, "session_id": session_id or self.group.session_id,
                   "session_key": session_key or self.first_key}
        whole = {"type": "m.room_key", "content": content, "sender": self.device.user, "sender_device": self.device.name,
                 "keys": {"ed25519": self.device.signing}, "recipient": ALICE, "recipient_keys": {"ed25519": self.alice_signing}}
        kind, body = self.olm.encrypt(json.dumps(whole).encode()).to_parts()
        body = body if isinstance(body, str) else base64.b64encode(body).decode().rstrip("=")
        return {"type": "m.room.encrypted", "sender": self.device.user, "content": {
            "algorithm": OLM, "sender_key": self.device.identity, "ciphertext": {self.alice: {"type": kind, "body": body}}}}

    def event(self, body, event_id, time=TIME):
        whole = {"type": "m.room.message", "content": {"msgtype": "m.text", "body": body}, "room_id": self.room}
        ciphertext = text_of(self.group.encrypt(json.dumps(whole).encode()))
        return {"type": "m.room.encrypted", "sender": self.device.user, "event_id": event_id, "origin_server_ts": time, "content": {
            "algorithm": MEGOLM, "ciphertext": ciphertext, "device_id": self.device.name, "sender_key": self.device.identity,
            "session_id": self.group.session_id}}


class Friend(Device):
    """A device that keeps its sessions with Alice. It writes in the one that was used last, or, as matrix-rust-sdk does, `uses_newest`. As that, it gives the
    key of its room again to whoever began a new session with an `m.dummy`, and to whoever asks and had it before. `mends` says whether it begins a new
    session itself if a letter of Alice can't be read."""

    def __init__(self, server, user, name, room_id):
        super().__init__(user, name)
        self.server, self.room, self.mends, self.uses_newest = server, room_id, False, False
        self.sessions, self.taken, self.dummies, self.asked, self.lost = [], set(), 0, [], 0
        self.events, self.outbox = [], []
        self.turn_group()

    def turn_group(self):
        self.group, self.has_key, self.reader = vodozemac.GroupSession(), False, None
        self.reader = vodozemac.InboundGroupSession(self.group.session_key)

    def copy(self):
        """Everything that a backup of this device would have."""
        key = bytes(32)
        return self.account.pickle(key), [session.pickle(key) for session in self.sessions], self.group.pickle(key), self.has_key

    def go_back(self, old):
        key = bytes(32)
        account, sessions, group, self.has_key = old
        self.account = vodozemac.Account.from_pickle(account, key)
        self.sessions = [vodozemac.Session.from_pickle(session, key) for session in sessions]
        self.group = vodozemac.GroupSession.from_pickle(group, key)

    @property
    def alice(self):
        return self.server.alice_keys["keys"]["curve25519:ALICEDEV"]

    def begin(self, one_time=None):
        """A new session with Alice, under a one-time key that the server hands out."""
        one_time = one_time or self.server.alice_one_time.popitem()[1]["key"]
        key = vodozemac.Curve25519PublicKey.from_base64
        self.sessions.append(self.account.create_outbound_session(key(self.alice), key(one_time)))

    def write(self, kind, content):
        """A letter for Alice, in the session that was used last."""
        if not self.sessions:
            self.begin()
        whole = {"type": kind, "content": content, "sender": self.user, "sender_device": self.name, "keys": {"ed25519": self.signing},
                 "recipient": ALICE, "recipient_keys": {"ed25519": self.server.alice_keys["keys"]["ed25519:ALICEDEV"]}}
        number, body = self.sessions[-1].encrypt(json.dumps(whole).encode()).to_parts()
        return {"type": "m.room.encrypted", "sender": self.user, "content": {
            "algorithm": OLM, "sender_key": self.identity, "ciphertext": {self.alice: {"type": number, "body": to_base64(body)}}}}

    def say(self, text, time):
        """A message for the room, and in front of it a letter with the key if Alice does not have it."""
        if not self.has_key:
            self.has_key = True
            self.outbox.append(self.write("m.room_key", {"algorithm": MEGOLM, "room_id": self.room, "session_id": self.group.session_id,
                                                         "session_key": text_of(self.group.session_key)}))
        whole = {"type": "m.room.message", "content": {"msgtype": "m.text", "body": text}, "room_id": self.room}
        ciphertext = text_of(self.group.encrypt(json.dumps(whole).encode()))
        event = {"type": "m.room.encrypted", "sender": self.user, "event_id": f"${self.name}{len(self.events)}", "origin_server_ts": time, "content": {
            "algorithm": MEGOLM, "ciphertext": ciphertext, "device_id": self.name, "sender_key": self.identity, "session_id": self.group.session_id}}
        self.events.append(event)
        return event

    def mail(self):
        """The letters that are still to be brought to Alice."""
        letters, self.outbox = self.outbox, []
        return letters

    def hear(self):
        """Takes what Alice sent to this device since the last time."""
        for path, body in self.server.sent("/sendToDevice/"):
            self.get(path, body)

    def get(self, path, body):
        """One request with letters, of which the server knows the name when it comes again."""
        content = body["messages"].get(self.user, {}).get(self.name)
        if path in self.taken or content is None:
            return
        self.taken.add(path)
        if "/m.room_key_request/" in path:
            self.answer(content)
        elif letter := self.opened(content):
            self.obey(letter)

    def opened(self, content):
        body = content["ciphertext"][self.identity]
        message = vodozemac.AnyOlmMessage.from_parts(body["type"], from_base64(body["body"]))
        for session in self.sessions:
            try:
                plain = session.decrypt(message)
            except Exception:
                continue
            if not self.uses_newest:
                self.sessions.remove(session)
                self.sessions.append(session)
            return json.loads(plain)
        try:
            session, plain = self.account.create_inbound_session(vodozemac.Curve25519PublicKey.from_base64(content["sender_key"]), message.to_pre_key())
        except Exception:
            self.lost += 1
            if self.mends:
                self.begin()
                self.outbox.append(self.write("m.dummy", {}))
            return None
        self.sessions.append(session)
        return json.loads(plain)

    def obey(self, letter):
        assert letter["sender"] == ALICE and letter["recipient"] == self.user and letter["recipient_keys"]["ed25519"] == self.signing, letter
        if letter["type"] == "m.dummy":
            self.dummies, self.has_key = self.dummies + 1, False
        elif letter["type"] == "m.room_key":
            self.take(letter)

    def answer(self, request):
        """Only the present session is given again, and only to a device that had its key."""
        self.asked.append(request)
        body = request["body"]
        assert request["action"] == "request" and request["requesting_device_id"] == "ALICEDEV" and body["algorithm"] == MEGOLM, request
        if body["session_id"] == self.group.session_id:
            self.outbox.append(self.write("m.forwarded_room_key", {
                "algorithm": MEGOLM, "room_id": self.room, "session_id": self.group.session_id, "session_key": self.reader.export_at(0).to_base64(),
                "sender_key": self.identity, "sender_claimed_ed25519_key": self.signing, "forwarding_curve25519_key_chain": []}))
