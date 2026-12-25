"""A made-up Matrix server on 127.0.0.1 that lies as it is told, and people whose devices are made with vodozemac."""

import base64
import json
import os
import re
import subprocess
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import vodozemac

ALICE = "@alice:chat.test"
OLM, MEGOLM = "m.olm.v1.curve25519-aes-sha2", "m.megolm.v1.aes-sha2"
TIME = 1766630000000


def text_of(key):
    return key if isinstance(key, str) else key.to_base64()


def from_base64(text):
    return base64.b64decode(text + "=" * (-len(text) % 4))


def canonical(tree):
    return json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


class Device:
    """`identity` is a key of somebody else that the device claims as its own."""

    def __init__(self, user, name, identity=None):
        self.user, self.name, self.account, self.readers = user, name, vodozemac.Account(), {}
        self.identity = identity or self.account.curve25519_key.to_base64()
        self.signing = self.account.ed25519_key.to_base64()

    def sign(self, tree):
        signature = text_of(self.account.sign(canonical(tree)))
        return {**tree, "signatures": {self.user: {f"ed25519:{self.name}": signature}}}

    def keys(self):
        keys = {f"curve25519:{self.name}": self.identity, f"ed25519:{self.name}": self.signing}
        return self.sign({"user_id": self.user, "device_id": self.name, "algorithms": [OLM, MEGOLM], "keys": keys})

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
    leads there. `change(path, status, answer)` may lie, and where `cut(path)` holds, the connection ends without an answer."""

    def __init__(self):
        self.syncs, self.chunk, self.requests, self.devices = [], [], [], {}
        self.alice_keys, self.alice_one_time, self.count, self.end = None, {}, 0, None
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
                status, answer = outer.change(path, 200, outer.answer(path, sent))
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
            return {"user_id": ALICE, "device_id": "ALICEDEV", "access_token": "made-up-token"}
        if "/keys/upload" in path:
            self.alice_keys = sent.get("device_keys", self.alice_keys)
            self.alice_one_time.update(sent.get("one_time_keys", {}))
            return {"one_time_key_counts": {"signed_curve25519": 50}}
        if "/keys/query" in path:
            return {"device_keys": {user: {device.name: device.keys() for device in self.devices.get(user, [])} for user in sent["device_keys"]}}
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


def question_in(said):
    """The room and the number of the last question who may read there."""
    asked = re.findall(r"`matrix agree '(.*?)' (\d+)`", said)
    return asked[-1] if asked else None


class Alice:
    """The program, logged in. As long as she `agrees`, she answers yes to each question of `send` and `retry` who may read in a room."""

    agrees = True

    def __init__(self, program, server):
        self.program, self.server = program, server
        self.folder = tempfile.mkdtemp(prefix="alice-", dir=os.environ.get("TMPDIR"))
        self.environment = {"MATRIX_CLIENT_FOLDER": self.folder}
        self.login = self.run("login", server.address, "alice", text="made-up\n")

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
