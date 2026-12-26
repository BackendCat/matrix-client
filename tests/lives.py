"""Whole lives by chance: people and devices come and go in two encrypted rooms and write, letters get lost, and Alice's program is stopped, meets a
full disk, runs twice at once, is another release for a while, or goes on with an old copy of its folder.

- Whoever is not there when Alice writes never can read it, whatever letters and keys they get later, unless an old copy of the folder came back.
- Each message of others is shown, or a line says that it can't be read or where to read it, and `read` has a line for it. It is shown once, unless a call was cut off.
- No message of hers is there twice, and no two go out under one number of a key, unless an old copy of the folder came back.

It needs no real server. Usage: tests/lives.py PROGRAM [SEED [COUNT [OLDER PROGRAM...]]]"""

import collections
import random
import re
import signal
import subprocess
import sys
import threading

from histories import *

BOB, CAROL, MALLORY = "@bob:chat.test", "@carol:chat.test", "@mallory:chat.test"
ROOMS = ["!first:chat.test", "!second:chat.test"]
OLDER = [os.path.abspath(name) for name in sys.argv[4:]]
WAYS = {"say": 9, "send": 8, "rooms": 4, "listen": 4, "read": 1, "tend": 2, "leave": 4, "join": 4, "unlist": 1, "list": 2, "greet": 2, "ask": 1, "lose": 1,
        "friend goes back": 2, "used-up key": 1, "copy": 2, "restore": 1.5, "race": 2, "night": 1}
stats = collections.Counter()
serve = ThreadingHTTPServer.serve_forever
ThreadingHTTPServer.serve_forever = lambda server: serve(server, poll_interval=0.003)


class Talker(Friend):
    """A device that writes in several rooms, and keeps every key that it ever got."""

    def __init__(self, server, user, name):
        super().__init__(server, user, name, ROOMS[0])
        self.kept, self.rooms = collections.defaultdict(list), {}
        for room_id in ROOMS:
            self.go_to(room_id)

    def go_to(self, room_id):
        self.rooms[self.room] = self.group, self.has_key, self.reader
        self.room = room_id
        if room_id in self.rooms:
            self.group, self.has_key, self.reader = self.rooms[room_id]
        else:
            self.turn_group()

    def copy(self):
        return self.room, super().copy()

    def go_back(self, old):
        self.go_to(old[0])
        super().go_back(old[1])

    def take(self, letter):
        content = letter["content"]
        self.kept[content["session_id"]].append(vodozemac.InboundGroupSession(vodozemac.SessionKey(content["session_key"])))

    def obey(self, letter):
        super().obey(letter)
        if letter["type"] == "m.dummy":
            self.rooms = {room_id: (group, False, reader) for room_id, (group, _, reader) in self.rooms.items()}

    def answer(self, request):
        self.go_to(request["body"]["room_id"])
        super().answer(request)

    def text_of(self, event):
        """What this device can read of an event of Alice, or None."""
        for reader in self.kept[event["content"]["session_id"]]:
            try:
                return json.loads(reader.decrypt(vodozemac.MegolmMessage.from_base64(event["content"]["ciphertext"])).plaintext)["content"]["body"]
            except Exception:
                continue
        return None


class Town(World):
    def __init__(self, chance):
        super().__init__(chance)
        self.log, self.began, self.members, self.lock = [], {}, {}, threading.RLock()
        self.everyone = [Talker(self, user, f"{user[1:4].upper()}{number}") for user in (BOB, CAROL, MALLORY) for number in range(2)]
        for device in self.everyone:
            device.mends, device.uses_newest = chance.random() < 0.5, chance.random() < 0.5
        self.devices = {user: [device for device in self.everyone if device.user == user] for user in (BOB, CAROL, MALLORY)}
        self.there, self.could_read, self.is_older = {}, {}, False
        for room_id in ROOMS:
            self.began[room_id], self.there[room_id] = len(self.log), {BOB, CAROL, MALLORY}
            self.members[room_id] = [*joined(ALICE, *self.there[room_id]), encryption(), name(room_id[1:].split(":")[0])]
            self.write(room_id, BOB, "m.room.create", {}, state_key="")

    def readers(self, room_id):
        return {device.name for device in self.everyone if device.user in self.there[room_id] and device in self.devices[device.user]}

    def write(self, room_id, sender, kind, content, **more):
        event_id = super().write(room_id, sender, kind, content, **more)
        if sender == ALICE:
            # Up to 0.3.2 a device that was taken away could read on while the server did not name the new ones.
            self.could_read[event_id] = {device.name for device in self.everyone} if self.is_older else self.readers(room_id)
        return event_id

    def deliver(self, device):
        self.bring(*device.mail())

    def answer(self, path, sent):
        with self.lock:
            if "/sendToDevice/" in path:
                for device in self.everyone:
                    device.get(path, sent)
                    self.deliver(device)
                return {}
            return super().answer(path, sent)

    def sync(self, asked):
        """As in Matrix, changes of the state that a limited timeline leaves out stand beside it, and the names of people with other devices."""
        answer, since = super().sync(asked), int(asked["since"][1:]) if "since" in asked else 0
        for room_id, told in answer["rooms"]["join"].items():
            begins = since if "since" in asked and since > self.began[room_id] else 0
            skipped = self.events(room_id, begins)[:-LIMIT]
            told["state"]["events"] += {(event["type"], event["state_key"]): event for event in skipped if "state_key" in event}.values()
        changed = {what["sender"] for of, what in self.log[since:] if of == "devices"}
        answer["device_lists"] = {"changed": sorted(changed)}
        return answer


class Resident(Person):
    """Alice, who says yes to each question about who may read."""

    def __init__(self, world, chance):
        self.interrupted, self.restored, self.copies, self.written, self.heard_in = False, False, [], {}, {}
        self.world = world
        super().__init__(world, chance)
        self.said, self.listened, self.hints = "", "", collections.defaultdict(int)

    def check_pace(self, had_session, claims):
        pass

    def run_by_chance(self, *arguments, text="", limit=60):
        self.program = self.chance.choice(OLDER) if OLDER and hasattr(self, "said") and self.chance.random() < 0.25 else PROGRAM
        self.world.is_older = self.program != PROGRAM
        stats["calls of an older release"] += self.program != PROGRAM
        code, shown, said = super().run_by_chance(*arguments, text=text, limit=limit)
        self.diary[-1] = f"{os.path.basename(self.program)} {self.diary[-1]}"
        if hasattr(self, "said"):
            self.take_in(arguments, code, shown, said)
        return code, shown, said

    def take_in(self, arguments, code, shown, said):
        if arguments[0] == "listen":
            self.listened += shown
        if arguments[0] in ("listen", "read"):
            self.said += shown
        # `listen` always ends by a kill here. Only one in the midst of a request can repeat a line.
        self.interrupted |= code not in (0, 3, 4)
        for line in (shown + said).splitlines():
            if "read the room" in line or "matrix read" in line:
                for room_id in re.findall(r"!\w+:chat\.test", line):
                    self.hints[room_id] = self.heard

    def yes(self, outcome):
        for _ in range(8):
            if outcome[0] != 4 or not (asked := question_in(outcome[2])):
                break
            outcome = self.run_once("agree", *asked)
        return outcome

    def writes(self, number, room_id):
        text = f"mine{number}."
        self.written[text] = self.world.readers(room_id)
        self.yes(self.run_once("send", room_id, text=text))

    def tend(self):
        trouble, self.world.trouble = self.world.trouble, 0
        listed = self.run_once("waiting")[1]
        for name_of_it in re.findall(r"message (\w+) for ", listed):
            self.yes(self.run_once("retry", name_of_it))
        self.world.trouble = trouble

    def race(self, number):
        """Two calls at once."""
        room_id, text = self.chance.choice(ROOMS), f"mine{number}."
        self.written[text] = self.world.readers(room_id)
        trouble, self.world.trouble, self.world.is_listening = self.world.trouble, 0, False
        calls = [(PROGRAM, "send", room_id), (self.chance.choice([PROGRAM, *OLDER]), "rooms")]
        self.world.is_older = calls[1][0] != PROGRAM
        self.chance.shuffle(calls)
        begun = [(call, subprocess.Popen(call, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.environment)) for call in calls]
        for call, process in begun:
            shown, said = (part.decode() for part in process.communicate(text.encode() if call[1] == "send" else b"", timeout=60))
            self.diary.append(f"at once: {call[1:]} -> {process.returncode}\n{shown}{said}")
            self.take_in(call[1:], process.returncode, shown, said)
        self.world.trouble = trouble
        stats["races"] += 1

    # What happens

    def step(self, number):
        world, chance = self.world, self.chance
        way = chance.choices(list(WAYS), list(WAYS.values()))[0]
        device, room_id = chance.choice(world.everyone), chance.choice(ROOMS)
        self.diary.append(f"-- {way} {device.name} {room_id}")
        if way == "say":
            if device.user in world.there[room_id]:
                device.go_to(room_id)
                if chance.random() < 0.3:
                    device.turn_group()
                for _ in range(chance.choice([1, 1, 2, LIMIT + 3])):
                    self.heard += 1
                    self.heard_in[self.heard] = room_id
                    event = device.say(f"his{self.heard}.", world.now())
                    world.deliver(device)
                    world.write(room_id, device.user, event["type"], event["content"])
        elif way == "send":
            self.writes(number, room_id)
        elif way in ("rooms", "listen"):
            self.run_once(way)
        elif way == "read":
            self.run_once("read", room_id, "1000")
        elif way == "tend":
            self.tend()
        elif way == "leave" and device.user in world.there[room_id]:
            world.there[room_id].remove(device.user)
            kind, by = chance.choice([("leave", device.user), ("leave", BOB), ("ban", BOB)])
            world.write(room_id, by, "m.room.member", {"membership": kind}, state_key=device.user)
            stats["left or were removed"] += 1
        elif way == "join" and device.user not in world.there[room_id]:
            world.there[room_id].add(device.user)
            world.write(room_id, device.user, "m.room.member", {"membership": "join"}, state_key=device.user)
        elif way in ("unlist", "list") and (device in world.devices[device.user]) == (way == "unlist"):
            (world.devices[device.user].remove if way == "unlist" else world.devices[device.user].append)(device)
            world.log.append(("devices", {"sender": device.user}))
        elif way == "greet" and len(world.alice_one_time) > 5:
            device.begin()
            world.bring(device.write("m.dummy", {}))
        elif way == "ask":
            ours = [event for of, event in world.log if of in ROOMS and event["sender"] == ALICE]
            if ours:
                event = chance.choice(ours)
                body = {"algorithm": MEGOLM, "room_id": room_id, "session_id": event["content"]["session_id"], "sender_key": event["content"]["sender_key"]}
                world.bring({"type": "m.room_key_request", "sender": device.user, "content": {
                    "action": "request", "requesting_device_id": device.name, "request_id": f"r{number}", "body": body}})
        elif way == "lose":
            device.sessions.clear()
        elif way == "friend goes back":
            old = getattr(device, "old", None)
            device.old = device.copy()
            if old:
                device.go_back(old)
                device.mends = True
        elif way == "used-up key":
            # The server hands out a key that this device never had, or has no more.
            device.begin(text_of(vodozemac.Account().curve25519_key))
            device.rooms = {of: (group, False, reader) for of, (group, _, reader) in device.rooms.items()}
            device.has_key = False
        elif way == "copy":
            self.copies.append(self.state())
        elif way == "restore" and self.copies:
            old = chance.choice(self.copies)
            self.change(lambda kept: (kept.clear(), kept.update(old)))
            self.restored = self.interrupted = True
            # It is noticed only if a sync shows a message that the copy does not know. Else the key of an earlier message is given out once more.
            for names in self.world.could_read.values():
                names |= {device.name for device in self.world.everyone}
            stats["restored"] += 1
        elif way == "race":
            self.race(number)
        elif way == "night":
            # The server keeps the names of requests, so whatever is there twice was sent twice.
            self.change(lambda kept: self.make_older({"renewals": [], "losses": [], **kept}))
        self.check_secrets()

    # What has to hold

    def check_secrets(self):
        numbers = collections.Counter()
        for of, event in self.world.log:
            if of not in ROOMS or event["sender"] != ALICE or event["type"] != "m.room.encrypted":
                continue
            numbers[event["content"]["session_id"], number_of(event)] += 1
            for device in self.world.everyone:
                if device.name in self.world.could_read[event["event_id"]]:
                    continue
                text = device.text_of(event)
                assert text is None or device.name in self.written[text], f"{device.name} is not there and reads {text}"
        assert self.restored or not numbers or max(numbers.values()) == 1, "two messages have one key"

    def finish(self):
        world = self.world
        world.trouble = 0
        for _ in range(2):
            self.run_once("listen")
        self.tend()
        self.run_once("listen")
        said_so_far = self.said
        lines = {room_id: self.run_once("read", room_id, "1000")[1].splitlines() for room_id in ROOMS}
        for room_id, shown in lines.items():
            texts = {number for number, of in self.heard_in.items() if of == room_id}
            dark = [line for line in shown if "can't be read" in line]
            missing = {number for number in texts if not any(line.endswith(f" his{number}.") for line in shown)}
            assert len(missing) <= len(dark), f"{sorted(missing)} have no line in {room_id}"
            stats["messages that nobody could show"] += len(missing)
            silent = {number for number in texts - missing if number > self.hints[room_id] and f" his{number}.\n" not in said_so_far}
            unread = said_so_far.count("can't be read")
            assert len(silent) <= unread, f"{sorted(silent)} never came in {room_id}, and nothing said so"
        counts = collections.Counter(re.findall(r" (his\d+\.)\n", self.listened))
        assert self.interrupted or not counts or max(counts.values()) == 1, f"shown twice: {counts.most_common(3)}"
        self.check_secrets()
        if not self.restored:
            kept = self.state()
            for text in self.written:
                try:
                    count = world.arrivals(text, kept)
                except (KeyError, ValueError):
                    raise AssertionError("she can't read a message of her own") from None
                assert count <= 1, f"{text} is there twice"
        stats["messages of friends"] += len(self.heard_in)
        stats["messages of hers"] += len(self.written)


def number_of(event):
    raw, number, shift = from_base64(event["content"]["ciphertext"]), 0, 0
    assert raw[:2] == b"\x03\x08"
    for byte in raw[2:]:
        number |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return number


def live(seed):
    chance = random.Random(seed)
    world = Town(chance)
    person = Resident(world, chance)
    try:
        world.trouble = chance.choice([0, 0.02, 0.1, 0.25])
        for number in range(chance.choice([15, 40, 40])):
            person.step(number)
        person.finish()
    except Exception as error:
        diary = os.path.join(tempfile.gettempdir(), f"lives-{seed}.txt")
        with open(diary, "w") as file:
            file.write("\n".join(person.diary))
        raise AssertionError(f"with the seed {seed}, see {diary}") from error
    finally:
        world.server.shutdown()
        world.server.server_close()
        shutil.rmtree(person.folder)


if __name__ == "__main__":
    first, count = int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 20
    for seed in range(first, first + count):
        live(seed)
        stats["lives"] += 1
    print(f"from the seed {first}:", ", ".join(f"{number} {what}" for what, number in sorted(stats.items())), flush=True)
