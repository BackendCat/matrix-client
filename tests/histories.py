"""Long histories by chance: the network, the disk and the program fail at any moment, rooms are left, nights pass, and a person does what the program
says. In the end each message that they wrote is in its room exactly once, or they gave it up, and each message of others was shown, or the program said
where to read it. It needs no real server. Usage: tests/histories.py PROGRAM [SEED [SECONDS]]"""

import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import time

import vodozemac

from made_up import *
from questions import question_in

PROGRAM = os.path.abspath(sys.argv[1])
SEED = sys.argv[2] if len(sys.argv) > 2 else str(random.randrange(10**6))
SECONDS = float(sys.argv[3]) if len(sys.argv) > 3 else 60
BOB = "@bob:chat.test"
OPEN, CLOSED = "!open:chat.test", "!closed:chat.test"
STEPS = 40
# So many events of a room come with one sync at most.
LIMIT = 6
TWO_HOURS = 2 * 3600 * 1000


class World(Server):
    """A server that remembers what it said, so that a lost answer comes again. `trouble` is the chance that a request goes wrong."""

    def __init__(self, chance):
        super().__init__()
        self.chance, self.trouble, self.process, self.kill_at, self.is_listening = chance, 0, None, None, False
        self.log, self.began, self.left, self.names, self.members = [], {}, {}, {}, {}
        self.bob = Device(BOB, "BOBDEV")
        self.devices, self.sessions = {BOB: [self.bob]}, []
        self.cut, self.change = self.goes_wrong, self.comes_wrong
        self.open_room(OPEN)
        self.open_room(CLOSED, encryption())

    def open_room(self, room_id, *more):
        self.began[room_id], self.members[room_id] = len(self.log), [*joined(ALICE, BOB), *more]
        self.write(room_id, BOB, "m.room.create", {}, state_key="")

    def write(self, room_id, sender, kind, content, **more):
        event = {"type": kind, "sender": sender, "event_id": f"$e{len(self.log)}", "origin_server_ts": TIME + len(self.log), "content": content, **more}
        self.log.append((room_id, event))
        return event["event_id"]

    def leave(self, room_id):
        self.write(room_id, ALICE, "m.room.member", {"membership": "leave"}, state_key=ALICE)
        self.left[room_id] = len(self.log)

    def events(self, room_id, begin=0):
        return [event for of, event in self.log[begin:self.left.get(room_id)] if of == room_id]

    def kill(self):
        self.process.send_signal(signal.SIGKILL)
        self.process.wait()

    def dies_now(self):
        if self.kill_at is None:
            return False
        self.kill_at -= 1
        if self.kill_at == 0:
            self.kill()
        return self.kill_at == 0

    def is_wrong(self):
        if self.chance.random() >= self.trouble / 3:
            return False
        # `listen` would wait for some seconds before it tries again. Mostly nobody waits for that.
        if self.is_listening and self.chance.random() < 0.95:
            self.kill()
        return True

    def goes_wrong(self, path):
        return self.dies_now() or self.is_wrong()

    def comes_wrong(self, path, status, answer):
        if self.dies_now() or self.is_wrong():
            return None
        if self.is_wrong():
            return self.chance.choice([(500, {}), (502, b"<html>"), (200, {}), (200, b"<html>")])
        return status, answer

    def answer(self, path, sent):
        path, _, query = path.partition("?")
        asked = dict(part.split("=", 1) for part in query.split("&")) if query else {}
        if path.endswith("/sync"):
            return self.sync(asked)
        if "/messages" in path:
            events = self.events(path.split("/rooms/")[1].split("/")[0])[::-1]
            begin = int(asked["from"][1:]) if asked.get("from", "").startswith("p") else 0
            end = begin + int(asked["limit"])
            return {"chunk": events[begin:end], **({"end": f"p{end}"} if end < len(events) else {})}
        if "/send/" in path:
            room_id, _, kind, transaction = path.split("/rooms/")[1].split("/")
            if (room_id, transaction) not in self.names:
                if room_id in self.left:
                    return None
                self.names[room_id, transaction] = self.write(room_id, ALICE, kind, sent, unsigned={"transaction_id": transaction})
            return {"event_id": self.names[room_id, transaction]}
        if "/sendToDevice/" in path and (letter := sent["messages"].get(BOB, {}).get("BOBDEV")) and path not in self.names:
            self.names[path] = True
            self.take(letter)
        return super().answer(path, sent)

    def take(self, letter):
        """Bob's device gets a letter with the key of a room."""
        body = letter["ciphertext"][self.bob.identity]
        message = vodozemac.AnyOlmMessage.from_parts(body["type"], from_base64(body["body"]))
        for session in self.sessions:
            try:
                return self.bob.take(json.loads(session.decrypt(message)))
            except Exception:
                continue
        session, plain = self.bob.account.create_inbound_session(
            vodozemac.Curve25519PublicKey.from_base64(letter["sender_key"]), message.to_pre_key())
        self.sessions.append(session)
        self.bob.take(json.loads(plain))

    def sync(self, asked):
        since = int(asked["since"][1:]) if "since" in asked else 0
        joins, leaves = {}, {}
        for room_id, began in self.began.items():
            is_new = "since" not in asked or since <= began
            events = self.events(room_id, since)
            if room_id in self.left and (is_new or since >= self.left[room_id]) or not is_new and not events:
                continue
            told = room(*(self.members[room_id] if is_new else ()), timeline=events[-LIMIT:], limited=len(events) > LIMIT)
            (leaves if room_id in self.left else joins)[room_id] = told
        if self.is_listening and int(asked.get("timeout", 0)) > 0 and not joins and not leaves:
            self.kill()
        return {"next_batch": f"s{len(self.log)}", "device_one_time_keys_count": {"signed_curve25519": len(self.alice_one_time)},
                "rooms": {"join": joins, "leave": leaves}}

    def pass_night(self):
        """The server forgets the names of the messages that it took."""
        self.names = {name: event for name, event in self.names.items() if isinstance(name, str)}

    def arrivals(self, text):
        """How many events have the text."""
        bodies = [self.bob.read(content) if "ciphertext" in content else content.get("body")
                  for content in (event["content"] for _, event in self.log if event["sender"] == ALICE)]
        return bodies.count(text)


class Person(Alice):
    """Writes a text again only if the program said that it did nothing, or if a killed call left no trace of it."""

    def __init__(self, world, chance):
        self.chance, self.diary = chance, []
        super().__init__(PROGRAM, world)
        assert self.login[0] == 0, self.login
        self.world, self.wanted, self.unwritten = world, {}, []
        self.given_up, self.never_sent, self.to_read = set(), set(), {}
        self.seen, self.heard = "", 0

    def run_once(self, *arguments, text="", limit=60):
        world, chance, disk = self.server, self.chance, None
        if world.trouble:
            world.kill_at = chance.choice([None, None, None, chance.randint(1, 12)])
            disk = chance.choice([None] * 7 + [small_files, unsynced_folder, "closed"])
        if disk == "closed":
            os.chmod(self.folder, 0o300)
        world.is_listening = arguments == ("listen",)
        world.process = subprocess.Popen([self.program, *arguments], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         env=self.environment, preexec_fn=disk if callable(disk) else None)
        try:
            shown, said = (part.decode() for part in world.process.communicate(text.encode(), timeout=limit))
        finally:
            world.process.kill()
            os.chmod(self.folder, 0o700)
        world.kill_at = None
        code = world.process.returncode
        self.diary.append(f"{' '.join(arguments)} {text!r} [disk {getattr(disk, '__name__', disk)}] -> {code}\n{shown}{said}")
        if arguments[0] in ("read", "listen"):
            self.seen += shown
        for line in said.splitlines():
            if "read the room" in line:
                self.to_read[re.search(r"!\w+:chat\.test", line)[0]] = True
        return code, shown, said

    def send(self, text, room_id):
        self.wanted[text] = room_id
        code, _, said = self.run_once("send", "--not-encrypted", room_id, text=text)
        if code == 0:
            assert self.world.arrivals(text) == 1, "said to be sent"
        elif code == 1 or code == -signal.SIGKILL and not self.has_trace(text, room_id):
            assert self.world.arrivals(text) == 0, "said not to be sent"
            if room_id in self.world.left:
                self.never_sent.add(text)
            else:
                self.unwritten.append(text)

    def calmly(self, *arguments, text=""):
        """Looks at it when the network and the disk are well again."""
        trouble, self.world.trouble = self.world.trouble, 0
        outcome = self.run_once(*arguments, text=text)
        self.world.trouble = trouble
        assert outcome[0] in (0, 3, 4, -signal.SIGKILL), outcome
        return outcome

    def has_trace(self, text, room_id):
        waits = any(line.endswith(f" {text}") for line in self.calmly("waiting")[1].splitlines())
        return waits or bool(re.search(rf" {text}$", self.calmly("read", room_id, "1000")[1], re.M))

    def tend(self):
        """Does what `waiting` says of each message."""
        listed = self.calmly("waiting")[1]
        for name_of_it, room_id, why in re.findall(r"message (\w+) for (!\w+:chat\.test) (.*)", listed):
            if "goes after message" in why:
                continue
            if "no longer in that room" in why or why.startswith("is refused"):
                self.drop(name_of_it)
            elif "second time" in why:
                self.calmly("read", room_id, "1000")
                if name_of_it in self.waiting():
                    self.run_once("retry", name_of_it, "--anyway")
            elif "asks once more for their keys" in why:
                self.run_once("retry", name_of_it)
            elif question := question_in(listed):
                self.run_once("agree", *question)
            else:
                raise AssertionError(why)

    def drop(self, name_of_it):
        text = self.waiting()[name_of_it].split(" ")[-1]
        code, shown, said = self.run_once("drop", name_of_it)
        if name_of_it in self.waiting():
            assert code != 0 and "is dropped" not in said, said
        else:
            assert "NOT dropped" not in said, said
            assert shown == f"{text}\n", shown
            self.given_up.add(text)
            if "It was never sent" in said:
                self.never_sent.add(text)

    def waiting(self):
        listed = self.calmly("waiting")[1]
        return {line.split(" ")[0]: line for line in listed.splitlines() if re.match(r"\w+ \[", line)}

    def pass_night(self):
        """So does time for what waits."""
        self.world.pass_night()
        kept = self.state()
        for draft in kept["drafts"]:
            draft["went_out"] = max(0, draft["went_out"] - TWO_HOURS)
        with open(self.folder + "/state", "w") as file:
            json.dump(kept, file)

    def hear(self, room_id, count):
        for _ in range(count):
            self.heard += 1
            self.world.write(room_id, BOB, "m.room.message", {"msgtype": "m.text", "body": f"his{self.heard}."})

    def step(self, number):
        world, chance = self.world, self.chance
        rooms = [room_id for room_id in world.began if room_id not in world.left]
        what = chance.choices(["send", "bob", "rooms", "listen", "read", "tend", "drop", "night", "room", "leave"], [8, 6, 3, 3, 1, 4, 1, 4, 2, 2])[0]
        if what == "send":
            if self.unwritten:
                text = self.unwritten.pop(0)
                self.send(text, self.wanted[text])
            else:
                self.send(f"mine{number}", chance.choice(rooms))
        elif what == "bob":
            room_id = chance.choice(rooms)
            self.hear(room_id, chance.choice([1, 1, 2, LIMIT + 3]))
        elif what == "rooms":
            self.run_once("rooms")
        elif what == "listen":
            self.run_once("listen")
        elif what == "read":
            self.run_once("read", chance.choice(rooms))
        elif what == "tend":
            self.tend()
        elif what == "drop" and self.waiting():
            self.drop(chance.choice(list(self.waiting())))
        elif what == "night":
            self.pass_night()
            waiting = " ".join(self.waiting().values())
            for room_id in rooms if chance.random() < 0.7 else ():
                if room_id in waiting:
                    self.hear(room_id, LIMIT + 1)
        elif what == "room":
            world.open_room(f"!short{number}:chat.test")
        elif what == "leave":
            known = [room_id for room_id in rooms[2:] if room_id in str(self.state()["rooms"])]
            if known:
                world.leave(known[0])

    def finish(self):
        """The troubles are over."""
        for _ in range(20):
            unwritten, self.unwritten = self.unwritten, []
            for text in unwritten:
                if self.wanted[text] in self.world.left:
                    self.never_sent.add(text)
                else:
                    self.send(text, self.wanted[text])
            self.calmly("rooms")
            self.tend()
            if not self.unwritten and not self.waiting():
                break
        assert not self.waiting() and not self.unwritten, "it still waits"
        self.run_once("listen")
        for room_id in self.to_read:
            self.calmly("read", room_id, "1000")

    def check(self):
        for text in self.wanted:
            count = self.world.arrivals(text)
            wanted = {0} if text in self.never_sent else {0, 1} if text in self.given_up else {1}
            assert count in wanted, f"{text} is there {count} times"
        for number in range(1, self.heard + 1):
            assert f" his{number}.\n" in self.seen, f"his{number} was never shown"


def play(number):
    chance = random.Random(f"{SEED}/{number}")
    world = World(chance)
    person = Person(world, chance)
    try:
        world.trouble = chance.choice([0.02, 0.1, 0.25])
        for step in range(STEPS):
            person.step(step)
        world.trouble = 0
        person.finish()
        person.check()
    except Exception:
        print("\n".join(person.diary[-60:]), f"\nhistory {number} of seed {SEED}", file=sys.stderr)
        raise
    finally:
        world.server.shutdown()
        world.server.server_close()
        shutil.rmtree(person.folder)
    return len(person.diary)


if __name__ == "__main__":
    begin, number, calls = time.monotonic(), 0, 0
    while time.monotonic() - begin < SECONDS:
        calls += play(number)
        number += 1
    print(f"{number} histories with {calls} calls, seed {SEED}: as expected", flush=True)
