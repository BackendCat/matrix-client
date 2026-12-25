"""The server and the other people in the tests: accounts and rooms over plain requests, and matrix-nio as a client with encryption."""

import asyncio
import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import nio

from questions import question_in

SERVER = f"http://127.0.0.1:{os.environ.get('MATRIX_TEST_PORT', '18008')}"
REGISTRATION_TOKEN = "made-up-token"
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ask(method, path, body=None, token=None):
    """The status and the JSON of the server's answer."""
    request = urllib.request.Request(SERVER + "/_matrix/client/v3/" + path, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    data = None if body is None else json.dumps(body).encode()
    try:
        with _opener.open(request, data, timeout=60) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def must(method, path, body=None, token=None):
    status, answer = ask(method, path, body, token)
    assert status == 200, (method, path, status, answer)
    return answer


def quoted(text):
    return urllib.parse.quote(text, safe="")


class Person:
    """An account. Its own login only makes rooms and joins them."""

    def __init__(self, name):
        self.name = name
        self.password = f"password of {name}"
        auth = {"type": "m.login.registration_token", "token": REGISTRATION_TOKEN}
        answer = must("POST", "register", {"username": name, "password": self.password, "auth": auth})
        self.user, self.token = answer["user_id"], answer["access_token"]

    def create_room(self, name, guests, encrypted, **settings):
        state = []
        if encrypted:
            content = {"algorithm": "m.megolm.v1.aes-sha2", **settings}
            state.append({"type": "m.room.encryption", "state_key": "", "content": content})
        body = {"name": name, "preset": "private_chat", "invite": [guest.user for guest in guests], "initial_state": state}
        room = must("POST", "createRoom", body, self.token)["room_id"]
        for guest in guests:
            must("POST", f"join/{quoted(room)}", {}, guest.token)
        return room

    def say(self, room, text, transaction):
        content = {"msgtype": "m.text", "body": text}
        return must("PUT", f"rooms/{quoted(room)}/send/m.room.message/{transaction}", content, self.token)

    def events(self, room):
        """All events of the room, the oldest first, as the server has them."""
        return must("GET", f"rooms/{quoted(room)}/messages?dir=b&limit=1000", token=self.token)["chunk"][::-1]


class Program:
    """Our program, as this person's device."""

    def __init__(self, person, program, server=SERVER, trusted=None):
        self.person, self.program, self.server, self.trusted = person, program, server, trusted
        self.folder = tempfile.mkdtemp(prefix="matrix-", dir=os.environ.get("TMPDIR"))

    def run(self, *arguments, text="", fails=False):
        """Says yes to each question of `send` and `retry` who may read in the room."""
        done = self.run_once(*arguments, text=text)
        while arguments[0] in ("send", "retry") and done.returncode == 4 and (asked := question_in(done.stderr.decode())):
            done = self.run_once("agree", *asked)
        assert (done.returncode != 0) == fails, (arguments, done.returncode, done.stdout.decode(), done.stderr.decode())
        return (done.stderr if fails else done.stdout).decode()

    def run_once(self, *arguments, text=""):
        return subprocess.run([self.program, *arguments], input=text.encode(), capture_output=True, timeout=120, env=self.environment())

    def environment(self):
        return {"MATRIX_CLIENT_FOLDER": self.folder, **({"SSL_CERT_FILE": self.trusted} if self.trusted else {})}

    def log_in(self):
        return self.run("login", self.server, self.person.name, text=self.person.password + "\n")

    def device(self):
        """The one device of this person that has keys."""
        answer = must("POST", "keys/query", {"device_keys": {self.person.user: []}}, self.person.token)
        (device,) = answer["device_keys"][self.person.user]
        return device


class Nio:
    """matrix-nio, as this person's device."""

    def __init__(self, person):
        self.folder = tempfile.mkdtemp(prefix="nio-", dir=os.environ.get("TMPDIR"))
        config = nio.AsyncClientConfig(encryption_enabled=True, store_sync_tokens=True)
        self.person = person
        self.client = nio.AsyncClient(SERVER, person.user, store_path=self.folder, config=config)
        self.seen = []
        self.client.add_event_callback(lambda room, event: self.seen.append((room.room_id, event)), (nio.RoomMessageText, nio.MegolmEvent))

    async def log_in(self):
        answer = await self.client.login(self.person.password, device_name="nio")
        assert isinstance(answer, nio.LoginResponse), answer
        await self.sync()

    async def sync(self):
        """Twice, since the first answer may ask for keys that the second one needs."""
        for _ in range(2):
            answer = await self.client.sync(timeout=0, full_state=True)
            assert isinstance(answer, nio.SyncResponse), answer
            if self.client.should_upload_keys:
                await self.client.keys_upload()
            if self.client.should_query_keys:
                await self.client.keys_query()
            await self.client.send_to_device_messages()

    async def say(self, room, text):
        content = {"msgtype": "m.text", "body": text}
        answer = await self.client.room_send(room, "m.room.message", content, ignore_unverified_devices=True)
        assert isinstance(answer, nio.RoomSendResponse), answer

    def texts(self, room):
        return [event.body for at, event in self.seen if at == room and isinstance(event, nio.RoomMessageText)]

    def unread(self, room):
        return [event for at, event in self.seen if at == room and isinstance(event, nio.MegolmEvent)]


def run(scenario):
    asyncio.run(scenario)
