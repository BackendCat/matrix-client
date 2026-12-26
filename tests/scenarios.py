"""What a person and a hostile server do to the program. Usage: tests/scenarios.py PROGRAM [NAME...]"""

import base64
import copy
import json
import os
import pty
import random
import re
import signal
import ssl
import subprocess
import sys
import termios

import vodozemac

from between import Between, Cut
from certificates import AUTHORITY, BadWire, Certificates, TlsEnd, server_extensions
from other_side import SERVER, Nio, Person, Program, ask, must, quoted, run
from questions import question_in

PROGRAM = os.path.abspath(sys.argv[1])
_count = random.randrange(10**8)


def person(name):
    global _count
    _count += 1
    return Person(f"{name}{_count}")


def texts_of(printed):
    """The messages in the program's output, without the time, the mark, the room and the sender in front of them."""
    return re.findall(r"^\d{4}-\d\d-\d\d \d\d:\d\d \[.*?\] \S+ \S+ (.*)$", printed, re.M)


def is_message(path):
    return "/send/" in path


def is_letter(path):
    return "/sendToDevice/" in path


async def couple(encrypted=True, server=SERVER, trusted=None, **settings):
    """Alice with our program, Bob with matrix-nio, and a room of both."""
    alice, bob = person("alice"), person("bob")
    ours = Program(alice, PROGRAM, server, trusted)
    ours.log_in()
    theirs = Nio(bob)
    await theirs.log_in()
    room = bob.create_room("room", [alice], encrypted, **settings)
    await theirs.sync()
    return alice, bob, ours, theirs, room


async def open_room():
    alice, bob, ours, theirs, room = await couple(encrypted=False)
    bob.say(room, "from bob", "t1")
    assert "1 new" in ours.run("rooms")
    assert "--not-encrypted" in ours.run("send", "room", text="by mistake", fails=True)
    ours.run("send", "--not-encrypted", "room", text="from alice\n")
    ours.run("send", "--not-encrypted", room, text="two\nlines")
    await theirs.sync()
    assert theirs.texts(room) == ["from bob", "from alice", "two\nlines"], theirs.texts(room)
    shown = ours.run("read", "room")
    assert texts_of(shown) == ["from bob", "from alice", "two"], shown
    assert shown.count("[NOT encrypted]") == 3
    await theirs.client.close()


async def closed_room():
    alice, bob, ours, theirs, room = await couple()
    sent = []
    for turn in range(6):
        text = f"turn {turn}: \u00e9\u4f60 \U0001f600 \"\\ end"
        sent.append(text)
        if turn % 2:
            await theirs.sync()
            await theirs.say(room, text)
        else:
            ours.run("send", "room", text=text)
    await theirs.sync()
    assert not theirs.unread(room)
    assert set(theirs.texts(room)) == set(sent), theirs.texts(room)
    shown = ours.run("read", "room")
    assert texts_of(shown) == sent, shown
    assert shown.count("not verified") == 3 and shown.count("by this device") == 3, shown
    assert all(event["type"] != "m.room.message" for event in bob.events(room))
    await theirs.client.close()


async def late_key():
    """The letter with the key comes after the message."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    ours.run("rooms")
    held = []

    def hold(method, path, status, answer):
        if "/sync" in path and answer.get("to_device", {}).get("events"):
            held.extend(answer["to_device"].pop("events"))
        return status, answer

    between.after = hold
    await theirs.sync()
    await theirs.say(room, "too early")
    shown = ours.run("read", "room")
    assert "does not have its key" in shown and "too early" not in shown, shown
    assert held

    # As a real server does, until the program says that it has them: here it always comes again.
    def release(method, path, status, answer):
        if "/sync" in path:
            answer.setdefault("to_device", {}).setdefault("events", []).extend(held)
        return status, answer

    between.after = release
    listening = subprocess.Popen([PROGRAM, "listen"], stdout=subprocess.PIPE, env=ours.environment())
    line = listening.stdout.readline().decode()
    listening.send_signal(signal.SIGKILL)
    listening.wait()
    assert texts_of(line) == ["too early"], line
    assert texts_of(ours.run("read", "room")) == ["too early"]
    await theirs.client.close()


async def cut_off_everywhere():
    """The program dies at each request of a message, before it reaches the server and after it, and goes on afterwards."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    guest = person("guest")
    expected, step, dead = [], 0, {}

    def until(number, is_late):
        seen = [0]

        def count():
            seen[0] += 1
            if seen[0] == number:
                dead["program"].send_signal(signal.SIGKILL)
                dead["program"].wait()
                raise Cut

        between.honest()
        if is_late:
            between.after = lambda method, path, status, answer: count() or (status, answer)
        else:
            between.before = lambda method, path, body: count()

    def call(*arguments, text=""):
        dead["program"] = subprocess.Popen(
            [PROGRAM, *arguments], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=ours.environment())
        said = dead["program"].communicate(text.encode())[1].decode()
        return dead["program"].returncode, said

    # Each round gives the room a new device, so that every kind of request is there: query, claim, letters, message. The person agrees to it in between.
    for number in range(1, 9):
        for is_late in (False, True):
            step += 1
            device = Nio(bob)
            await device.log_in()
            text = f"step {step}"
            until(number, is_late)
            code, said = call("send", "room", text=text)
            if code == 4:
                code, _ = call("agree", *question_in(said))
            was_killed = code == -signal.SIGKILL
            between.honest()
            ours.run("rooms")
            if asked := question_in(ours.run("waiting")):
                ours.run("agree", *asked)
            await device.sync()
            arrived = device.texts(room)[-1:] == [text]
            assert not device.unread(room) or arrived, device.unread(room)
            if arrived:
                expected.append(text)
            # A sync gives the last ten messages only.
            await theirs.sync()
            # Killed before the message was a draft: it is simply not sent.
            assert arrived or was_killed and number <= 2, (number, is_late, was_killed)
            await device.client.close()
    await theirs.sync()
    assert theirs.texts(room) == expected, (theirs.texts(room), expected)
    assert len(expected) >= 12, expected
    assert texts_of(ours.run("read", "room", "100")) == expected
    await theirs.client.close()


async def once_encrypted():
    """A server that takes the encryption back gets no plain message."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    ours.run("rooms")

    def deny(method, path, status, answer):
        if "/sync" in path:
            plain = {"type": "m.room.encryption", "state_key": "", "content": {}, "event_id": "$x", "sender": bob.user, "origin_server_ts": 1}
            answer["rooms"] = {"leave": {room: {}}} if between.step == 0 else {"join": {room: {"state": {"events": [
                {"type": "m.room.member", "state_key": user, "content": {"membership": "join"}, "event_id": "$" + user, "sender": user}
                for user in (alice.user, bob.user)] + [plain]}, "timeline": {"events": []}}}}
            between.step += 1
        return status, answer

    between.step = 0
    between.requests = []
    between.after = deny
    ours.run("rooms")
    ours.run("send", room, text="still secret")
    sent = [(path, body) for method, path, body in between.requests if is_message(path)]
    assert len(sent) == 1 and "/m.room.encrypted/" in sent[0][0] and "still secret" not in json.dumps(sent), sent
    await theirs.sync()
    assert "still secret" in theirs.texts(room)
    await theirs.client.close()


def device_keys(user, device, signer=None):
    """Keys that the server made up. With `signer`, they are signed by another key than the one inside."""
    account = vodozemac.Account()
    keys = {
        "user_id": user,
        "device_id": device,
        "algorithms": ["m.olm.v1.curve25519-aes-sha2", "m.megolm.v1.aes-sha2"],
        "keys": {f"curve25519:{device}": account.curve25519_key.to_base64(), f"ed25519:{device}": account.ed25519_key.to_base64()},
    }
    message = json.dumps(keys, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    signature = (signer or account).sign(message)
    signature = signature if isinstance(signature, str) else signature.to_base64()
    return {**keys, "signatures": {user: {f"ed25519:{device}": signature}}}


async def false_devices():
    """Devices with a wrong signature or under another name get no letter, and a known device keeps its keys."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    ours.run("send", "room", text="first")
    known = theirs.client.device_id

    def lie(method, path, status, answer):
        if "/sync" in path:
            answer.setdefault("device_lists", {}).setdefault("changed", []).append(bob.user)
        if "/keys/query" in path and bob.user in answer.get("device_keys", {}):
            devices = answer["device_keys"][bob.user]
            devices["FORGED"] = device_keys(bob.user, "FORGED", signer=vodozemac.Account())
            devices["OTHERNAME"] = device_keys(bob.user, "ANOTHER")
            devices["OTHERUSER"] = device_keys(alice.user, "OTHERUSER")
            devices["SIGNED"] = device_keys(bob.user, "SIGNED")
            devices[known] = device_keys(bob.user, known)
        return status, answer

    between.requests = []
    between.after = lie
    done = ours.run_once("send", "room", text="second")
    assert done.returncode == 4, done
    warnings = done.stderr.decode()
    assert f"device {known} of {bob.user} shows OTHER keys" in warnings, warnings
    assert all(f"device {name} of {bob.user} shows keys without a right signature" in warnings for name in ("FORGED", "OTHERNAME", "OTHERUSER")), warnings
    assert re.findall(r"^    \S+, device (\w+), key", warnings, re.M) == ["SIGNED"], warnings
    ours.run("agree", *question_in(warnings))
    asked = [body["one_time_keys"] for method, path, body in between.requests if "/keys/claim" in path]
    # It is signed by itself, which is all that anybody can check without verification.
    assert asked == [{bob.user: {"SIGNED": "signed_curve25519"}}], asked
    assert not [path for method, path, body in between.requests if is_letter(path)]
    await theirs.sync()
    assert theirs.texts(room) == ["first", "second"], theirs.texts(room)
    await theirs.client.close()


async def false_one_time_key():
    """No letter is made with a key that the device did not sign. The message is kept, since nobody could read it."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)

    def lie(method, path, status, answer):
        if "/keys/claim" in path:
            for devices in answer["one_time_keys"].values():
                for keys in devices.values():
                    for key in keys.values():
                        key["key"] = vodozemac.Account().curve25519_key.to_base64()
        return status, answer

    between.after = lie
    between.requests = []
    done = ours.run_once("send", "room", text="nobody reads this")
    done = ours.run_once("agree", *question_in(done.stderr.decode()))
    assert done.returncode == 4 and b"has no usable one-time key" in done.stderr and b"is held" in done.stderr, done
    assert not [path for method, path, body in between.requests if is_letter(path) or is_message(path)]
    between.honest()
    ours.run("retry", ours.run("waiting").split(" ")[0])
    await theirs.sync()
    assert theirs.texts(room) == ["nobody reads this"], theirs.texts(room)
    await theirs.client.close()


async def copied_message():
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    ours.run("rooms")
    await theirs.sync()
    await theirs.say(room, "pay once")

    def twice(method, path, status, answer):
        if "/messages" in path:
            copies = [{**event, "event_id": "$another"} for event in answer["chunk"] if event["type"] == "m.room.encrypted"]
            answer["chunk"][:0] = copies
        return status, answer

    between.after = twice
    shown = ours.run("read", "room")
    assert shown.count("pay once") == 1 and "copy of an older message" in shown, shown
    await theirs.client.close()


async def deep_message():
    """A member writes a message that nests as deeply as the server takes. It is one line, and everything else goes on."""
    alice, bob, ours, theirs, room = await couple(encrypted=False)
    ours.run("rooms")
    for depth in range(130, 100, -1):
        nested = 1
        for _ in range(depth):
            nested = [nested]
        content = {"msgtype": "m.text", "body": "deep", "x": nested}
        status, _ = ask("PUT", f"rooms/{quoted(room)}/send/m.room.message/t{depth}", content, bob.token)
        if status == 200:
            break
    assert status == 200 and depth > 110, (status, depth)
    ask("PUT", f"sendToDevice/m.any/t{depth}", {"messages": {alice.user: {"*": content}}}, bob.token)
    bob.say(room, "good", "t1")
    assert "2 new" in ours.run("rooms")
    shown = ours.run("read", room)
    assert "nested too deeply" in shown and "good" in shown, shown
    ours.run("rooms")
    await theirs.client.close()


async def both_begin():
    """Both devices begin a session before they heard of each other's, and the first letters of one come in the wrong order."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address, rotation_period_msgs=1)
    ours.run("rooms")
    await theirs.sync()

    # Two keys, both in letters that begin the same session, since nobody has answered.
    await theirs.say(room, "bob 1")
    theirs.client.invalidate_outbound_session(room)
    await theirs.say(room, "bob 2")
    held = []

    def hold(method, path, status, answer):
        if "/sync" in path:
            held.extend(answer.get("to_device", {}).pop("events", []))
        return status, answer

    between.after = hold
    ours.run("send", "room", text="alice 1")
    kinds = [list(event["content"]["ciphertext"].values())[0]["type"] for event in held if event["type"] == "m.room.encrypted"]
    assert kinds == [0, 0], kinds

    def release(method, path, status, answer):
        if "/sync" in path and held:
            answer.setdefault("to_device", {})["events"] = held[::-1]
            held.clear()
        return status, answer

    between.after = release
    assert texts_of(ours.run("read", "room")) == ["bob 1", "bob 2", "alice 1"]
    between.honest()
    for number in range(2, 5):
        await theirs.sync()
        await theirs.say(room, f"bob {number + 1}")
        ours.run("send", "room", text=f"alice {number}")
    await theirs.sync()
    assert not theirs.unread(room), theirs.unread(room)
    assert {f"alice {number}" for number in range(1, 5)} <= set(theirs.texts(room))
    shown = ours.run("read", "room")
    assert "can't be read" not in shown and len(texts_of(shown)) == 9, shown
    await theirs.client.close()


def lose_sessions(ours):
    """The state without its sessions, so that no letter that comes in them can be read."""
    with open(ours.folder + "/state") as file:
        kept = json.load(file)
    with open(ours.folder + "/state", "w") as file:
        json.dump({**kept, "links": [], "senders": []}, file)


async def lost_sessions():
    """Our sessions are gone. The next letter of matrix-nio is lost, which is said once. Its next message can't be read either, since it does not give a key
    twice, and from the room's next key on all can be."""
    alice, bob, ours, theirs, room = await couple()
    for turn in range(2):
        await theirs.sync()
        await theirs.say(room, f"before {turn}")
        ours.run("send", "room", text=f"mine {turn}")
    lose_sessions(ours)
    await theirs.sync()
    theirs.client.invalidate_outbound_session(room)
    await theirs.say(room, "the lost one")
    first = ours.run_once("read", "room")
    shown, said = first.stdout.decode(), first.stderr.decode()
    assert "in a letter that could not be read" in shown and said.count("can't be read here. Such letters") == 1, first
    await theirs.sync()
    await theirs.say(room, "under the same key")
    assert "under the same key" not in ours.run("read", "room")
    for turn in range(3):
        await theirs.sync()
        theirs.client.invalidate_outbound_session(room)
        await theirs.say(room, f"later {turn}")
        shown = ours.run("read", "room")
        assert f"later {turn}" in shown, shown
    ours.run("send", "room", text="mine after all")
    await theirs.sync()
    assert "mine after all" in theirs.texts(room) and not theirs.unread(room), theirs.unread(room)
    await theirs.client.close()


async def both_lost():
    """Two devices with this program, which both lose their sessions and write. Each begins one new session at most, and then all can be read."""
    alice, bob = person("alice"), person("bob")
    ours, theirs = Program(alice, PROGRAM), Program(bob, PROGRAM)
    ours.log_in()
    theirs.log_in()
    room = bob.create_room("room", [alice], True)
    for turn in range(3):
        ours.run("send", "room", text=f"alice {turn}")
        theirs.run("send", "room", text=f"bob {turn}")
    assert "can't be read" not in ours.run("read", "room") + theirs.run("read", "room")
    lose_sessions(theirs)
    ours.run("send", "room", text="in the old session")
    lose_sessions(ours)
    ours.run("send", "room", text="alice, in a new session")
    theirs.run("send", "room", text="bob, in a new session")
    lose_sessions(ours)
    lose_sessions(theirs)
    for turn in range(4):
        ours.run("send", "room", text=f"alice again {turn}")
        theirs.run("send", "room", text=f"bob again {turn}")
    for program in (ours, theirs):
        shown = program.run("read", "room")
        assert all(f"{name} again {turn}" in shown for name in ("alice", "bob") for turn in range(4)), shown
        with open(program.folder + "/state") as file:
            kept = json.load(file)
        assert len(kept["renewals"]) <= 1 and not kept["errands"], (kept["renewals"], kept["errands"])


async def used_up():
    """While the program is away, others take all its one-time keys. The next ones get the fallback key, and later there is a new one."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    ours.run("rooms")

    def uploaded():
        return [body["fallback_keys"] for method, path, body in between.requests if path.endswith("/keys/upload") and "fallback_keys" in body]

    first = uploaded()
    assert len(first) == 1, first
    wanted = {"one_time_keys": {alice.user: {ours.device(): "signed_curve25519"}}}
    taken = []
    while not taken or not taken[-1].get("fallback"):
        assert len(taken) < 200
        answer = must("POST", "keys/claim", wanted, bob.token)
        taken.extend(answer["one_time_keys"][alice.user][ours.device()].values())
    assert len(taken) > 50

    await theirs.sync()
    await theirs.say(room, "by the fallback key")
    between.requests = []
    assert texts_of(ours.run("read", "room")) == ["by the fallback key"]
    second = uploaded()
    assert len(second) == 1 and second != first, second
    ours.run("send", "room", text="answer")
    await theirs.sync()
    assert "answer" in theirs.texts(room)
    await theirs.client.close()


def with_padding(value):
    """The tree with padding behind each Base64 text that a signature does not cover."""
    if isinstance(value, list):
        return [with_padding(item) for item in value]
    if not isinstance(value, dict):
        return value
    padded = {}
    for name, item in value.items():
        if name == "signatures":
            item = {user: {key: text + "=" * (-len(text) % 4) for key, text in keys.items()} for user, keys in item.items()}
        elif name in ("body", "sender_key") and isinstance(item, str):
            item += "=" * (-len(item) % 4)
        else:
            item = with_padding(item)
        padded[name] = item
    return padded


async def padding():
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    between.after = lambda method, path, status, answer: (status, with_padding(answer))
    ours.run("send", "room", text="one")
    await theirs.sync()
    await theirs.say(room, "two")
    assert texts_of(ours.run("read", "room")) == ["one", "two"]
    assert theirs.texts(room) == ["one"], theirs.texts(room)
    await theirs.client.close()


async def new_keys():
    """A session ends after as many messages as the room says, and when a member leaves."""
    alice, bob, ours, theirs, room = await couple(rotation_period_msgs=2)

    def sessions():
        return [event["content"]["session_id"] for event in bob.events(room) if event["type"] == "m.room.encrypted"]

    for number in range(5):
        ours.run("send", "room", text=f"{number}")
    ids = sessions()
    assert ids[0] == ids[1] != ids[2] == ids[3] != ids[4], ids

    carol = person("carol")
    must("POST", f"rooms/{quoted(room)}/invite", {"user_id": carol.user}, bob.token)
    must("POST", f"join/{quoted(room)}", {}, carol.token)
    third = Nio(carol)
    await third.log_in()
    ours.run("send", "room", text="with carol")
    await third.sync()
    assert "with carol" in third.texts(room)
    must("POST", f"rooms/{quoted(room)}/leave", {}, carol.token)
    ours.run("send", "room", text="without carol")
    ids = sessions()
    assert ids[-1] != ids[-2] == ids[4], ids
    await theirs.sync()
    assert not theirs.unread(room) and theirs.texts(room)[-1] == "without carol"
    await theirs.client.close()
    await third.client.close()


def damaged(value, rng):
    """A tree of JSON with one place changed."""
    value = copy.deepcopy(value)
    places = []

    def collect(node):
        if isinstance(node, (dict, list)):
            for key in list(node.keys()) if isinstance(node, dict) else range(len(node)):
                places.append((node, key))
                collect(node[key])

    collect(value)
    if places:
        node, key = rng.choice(places)
        junk = [None, True, -1, 0, 2**70, 1.5, "", "\u0000", "x" * 3000, [], {}, [[[]]], {"a": {"b": 1}}, base64.b64encode(rng.randbytes(40)).decode()]
        change = rng.randrange(3)
        if change == 0:
            del node[key]
        else:
            node[key] = rng.choice(junk)
    return value


async def nonsense():
    """Changed answers may be refused, but never crash the program or spoil its state."""
    between = Between()
    alice, bob, ours, theirs, room = await couple(server=between.address)
    ours.run("send", "room", text="before")
    rng = random.Random(7)

    def spoil(method, path, status, answer):
        kind = rng.randrange(12)
        if kind == 0:
            return rng.choice([200, 400, 500, 302]), rng.randbytes(rng.randrange(60))
        if kind == 1:
            raw = json.dumps(answer).encode()
            return status, raw[: rng.randrange(len(raw) + 1)]
        if kind < 9:
            for _ in range(rng.randrange(1, 5)):
                answer = damaged(answer, rng)
        return status, answer

    for number in range(150):
        between.after = spoil
        if number % 10 == 0:
            await theirs.say(room, f"in between {number}")
        command = rng.choice([["rooms"], ["read", room], ["send", room]])
        done = subprocess.run([PROGRAM, *command], input=f"noise {number}".encode(), capture_output=True, timeout=60, env=ours.environment())
        assert done.returncode in (0, 1, 3, 4), (command, done)
    between.honest()
    ours.run("rooms")
    ours.run("send", room, text="after")
    await theirs.sync()
    assert all("/m.room.message/" not in path for method, path, body in between.requests)
    assert theirs.texts(room)[-1] == "after", theirs.texts(room)
    await theirs.client.close()


async def refused_calls():
    ours = Program(person("alice"), PROGRAM)
    assert "log in first" in ours.run("rooms", fails=True)
    for address in ("http://chat.example", "http://127.0.0.1.example", "http://127.0.0.1@evil.example", "ftp://127.0.0.1", "chat.example"):
        assert "is no address" in ours.run("login", address, "alice", text="x\n", fails=True), address
    assert "M_FORBIDDEN" in ours.run("login", ours.server, ours.person.name, text="wrong\n", fails=True)
    ours.log_in()
    assert "there is a login already" in ours.run("login", ours.server, ours.person.name, text="x\n", fails=True)
    assert "in no room" in ours.run("send", "nowhere", text="x", fails=True)
    room = ours.person.create_room("mine", [], encrypted=True)
    assert "M_TOO_LARGE" in ours.run("send", room, text="x" * 70000, fails=True)
    ours.run("send", room, text="a short one")
    assert texts_of(ours.run("read", room)) == ["a short one"]
    listening = subprocess.Popen([PROGRAM, "listen"], stdout=subprocess.PIPE, env=ours.environment())
    while subprocess.run(["flock", "-n", f"{ours.folder}/lock", "true"]).returncode == 0:
        pass
    assert "another matrix program runs" in ours.run("rooms", fails=True)
    listening.kill()
    listening.wait()
    os.chmod(ours.folder, 0o755)
    assert "open to others" in ours.run("rooms", fails=True)
    os.chmod(ours.folder, 0o700)
    assert os.stat(f"{ours.folder}/state").st_mode & 0o777 == 0o600


def port_of(address):
    return int(address.rsplit(":", 1)[1])


async def over_tls():
    made = Certificates()
    made.make("good", "root", server_extensions())
    end = TlsEnd(made.path("good.crt"), made.path("good.key"), port_of(SERVER))
    alice, bob, ours, theirs, room = await couple(server=end.address, trusted=made.trusted)
    ours.run("send", room, text="over TLS " + "long " * 5000)
    await theirs.sync()
    await theirs.say(room, "an answer")
    assert texts_of(ours.run("read", room))[-1] == "an answer"
    assert theirs.texts(room)[0].startswith("over TLS long")

    # The answers cut off or changed at some byte: an error, and never half an answer that is taken for a whole one.
    rng = random.Random(8)
    for turn in range(40):
        place, cuts = rng.randrange(4000), turn % 2 == 0

        def harm(at, passed):
            if not at <= place < at + len(passed):
                return passed
            if cuts:
                return None
            return passed[: place - at] + bytes([passed[place - at] ^ 1]) + passed[place - at + 1 :]

        with open(f"{ours.folder}/state") as file:
            state = file.read()
        with open(f"{ours.folder}/state", "w") as file:
            file.write(state.replace(end.address, BadWire(end.port, harm).address))
        done = subprocess.run([PROGRAM, "read", room], capture_output=True, timeout=60, env=ours.environment())
        assert done.returncode in (0, 1), done
        assert done.returncode == 1 or texts_of(done.stdout.decode())[-1] == "an answer", (place, cuts, done)
        with open(f"{ours.folder}/state") as file:
            state = file.read()
        with open(f"{ours.folder}/state", "w") as file:
            file.write(re.sub(r"https://localhost:\d+", end.address, state))
    ours.run("send", room, text="after")
    await theirs.sync()
    assert theirs.texts(room)[-1] == "after"
    await theirs.client.close()


async def false_certificates():
    made = Certificates()
    made.make("stranger", None, AUTHORITY)
    made.make("same_name", None, AUTHORITY, subject="root")
    made.make("middle", "root", AUTHORITY)
    made.make("old_middle", "root", AUTHORITY, until="20260201000000Z")
    made.make("no_authority", "root", server_extensions())
    made.make("may_not_sign", "root", "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,digitalSignature\n")
    made.make("last", "root", "basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign\n")
    made.make("behind_last", "last", AUTHORITY)
    made.make("elsewhere", "root", AUTHORITY + "nameConstraints=critical,permitted;DNS:other.example\n")
    good = server_extensions()
    unknown = "1.2.3.4.5=critical,ASN1:UTF8String:x\n"
    # What is wrong, who signed, what the server sends behind its own certificate, and that certificate. `None`: nothing is wrong.
    cases = [
        (None, "root", [], {"extensions": good}),
        (None, "root", [], {"extensions": good, "kind": "P-384"}),
        (None, "rsa_root", [], {"extensions": good, "kind": "RSA"}),
        (None, "middle", ["middle"], {"extensions": good}),
        ("another name", "root", [], {"extensions": server_extensions("DNS:other.example"), "subject": "localhost"}),
        ("an address in place of the name", "root", [], {"extensions": server_extensions("IP:127.0.0.1")}),
        ("a longer name", "root", [], {"extensions": server_extensions("DNS:localhost.example")}),
        ("a star for every name", "root", [], {"extensions": server_extensions("DNS:*")}),
        ("expired", "root", [], {"extensions": good, "until": "20260301000000Z"}),
        ("not valid yet", "root", [], {"extensions": good, "since": "20350101000000Z"}),
        ("an unknown authority", "stranger", ["stranger"], {"extensions": good}),
        ("an authority with a trusted one's name", "same_name", ["same_name"], {"extensions": good}),
        ("signed by itself", None, [], {"extensions": good, "subject": "localhost"}),
        ("signed by a server's key", "no_authority", ["no_authority"], {"extensions": good}),
        ("signed by one that may not", "may_not_sign", ["may_not_sign"], {"extensions": good}),
        ("a path that is too long", "behind_last", ["behind_last", "last"], {"extensions": good}),
        ("an expired one between", "old_middle", ["old_middle"], {"extensions": good}),
        ("an authority for other names", "elsewhere", ["elsewhere"], {"extensions": good}),
        ("a missing one between", "middle", [], {"extensions": good}),
        ("only for clients", "root", [], {"extensions": server_extensions(usage="clientAuth")}),
        ("a critical part that nobody knows", "root", [], {"extensions": server_extensions(more=unknown)}),
    ]
    alice = person("alice")
    for number, (wrong, issuer, behind, certificate) in enumerate(cases):
        name = f"server{number}"
        made.make(name, issuer, **certificate)
        end = TlsEnd(made.joined(name, [name, *behind]), made.path(f"{name}.key"), port_of(SERVER))
        ours = Program(alice, PROGRAM, end.address, made.trusted)
        if wrong is None:
            assert "logged in" in ours.log_in(), number
            assert alice.password.encode() in end.received
            continue
        said = ours.run("login", end.address, alice.name, text=alice.password + "\n", fails=True)
        assert "certificate" in said and "is not safe" in said, (wrong, said)
        assert end.received == b"", wrong

    old = TlsEnd(made.path("server0.crt"), made.path("server0.key"), port_of(SERVER), newest=ssl.TLSVersion.TLSv1_2)
    said = Program(alice, PROGRAM, old.address, made.trusted).run("login", old.address, alice.name, text="x\n", fails=True)
    assert "does not offer TLS 1.3" in said, said
    # Without a list of its own, the program trusts whom this computer trusts, and that is not our authority.
    end = TlsEnd(made.path("server0.crt"), made.path("server0.key"), port_of(SERVER))
    said = Program(alice, PROGRAM, end.address).run("login", end.address, alice.name, text="x\n", fails=True)
    assert "nobody whom this computer trusts" in said, said
    assert end.received == b""


async def hidden_password():
    """In a terminal: the program refuses to read what everyone sees, and the script beside it hides it."""
    alice = person("alice")
    ours = Program(alice, PROGRAM)
    script = os.path.join(os.path.dirname(__file__), "../programs/matrix/matrix.sh")
    for command, works in ([PROGRAM], False), ([script], True):
        ours_end, its_end = pty.openpty()
        environment = {**ours.environment(), "MATRIX": PROGRAM, "PATH": os.environ["PATH"]}
        running = subprocess.Popen([*command, "login", ours.server, alice.name], stdin=its_end, stdout=its_end, stderr=its_end, env=environment)
        screen = b""
        if works:
            while b"assword" not in screen:
                screen += os.read(ours_end, 1000)
            os.write(ours_end, alice.password.encode() + b"\n")
        assert (running.wait(timeout=60) == 0) == works
        assert termios.tcgetattr(its_end)[3] & termios.ECHO, "the terminal stays silent"
        os.close(its_end)
        while True:
            try:
                screen += os.read(ours_end, 1000)
            except OSError:
                break
        assert (b"logged in" in screen) == works, screen
        assert alice.password.encode() not in screen, screen


SCENARIOS = [open_room, closed_room, late_key, cut_off_everywhere, once_encrypted, false_devices, false_one_time_key, copied_message, deep_message, both_begin, lost_sessions, both_lost,
             used_up, padding, new_keys, refused_calls, hidden_password, over_tls, false_certificates, nonsense]

if __name__ == "__main__":
    wanted = sys.argv[2:]
    for scenario in SCENARIOS:
        if not wanted or scenario.__name__ in wanted:
            run(scenario())
            print(f"{scenario.__name__}: as expected", flush=True)
