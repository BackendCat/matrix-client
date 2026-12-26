"""Long histories by chance: the network, the disk and the program fail at any moment, rooms are left, nights pass, letters between the devices can't be
read, and a person does what the program says. In the end each message that they wrote is in its room exactly once, or they gave it up, and each message of
others was shown, or the program said where to read it or that it can't be read. Never is more than one session an hour begun with a device whose letters
can't be read, and in the end both sides read each other. It needs no real server. Usage: tests/histories.py PROGRAM [SEED [SECONDS]]"""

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
        self.start = round(time.time() * 1000) + 60000
        self.chance, self.trouble, self.process, self.kill_at, self.is_listening = chance, 0, None, None, False
        self.log, self.began, self.left, self.names, self.members = [], {}, {}, {}, {}
        self.bob = Friend(self, BOB, "BOBDEV", CLOSED)
        self.bob.mends = chance.random() < 0.5
        self.devices, self.claims, self.copies = {BOB: [self.bob]}, 0, []
        self.cut, self.change = self.goes_wrong, self.comes_wrong
        self.open_room(OPEN)
        self.open_room(CLOSED, encryption())

    def open_room(self, room_id, *more):
        self.began[room_id], self.members[room_id] = len(self.log), [*joined(ALICE, BOB), *more]
        self.write(room_id, BOB, "m.room.create", {}, state_key="")

    def write(self, room_id, sender, kind, content, **more):
        event = {"type": kind, "sender": sender, "event_id": f"$e{len(self.log)}", "origin_server_ts": self.now(), "content": content, **more}
        self.log.append((room_id, event))
        return event["event_id"]

    def now(self):
        """The events stay in their order, and none is from before the login."""
        return self.start + len(self.log)

    def bring(self, *letters):
        """Letters stand in the log too, so that they come again until the program has saved what came with them."""
        self.log += [(None, letter) for letter in letters]

    def bob_says(self, text):
        event = self.bob.say(text, self.now())
        self.bring(*self.bob.mail())
        self.write(CLOSED, BOB, "m.room.encrypted", event["content"])

    def break_letters(self):
        """Something becomes of the sessions between Bob and Alice."""
        bob, what = self.bob, self.chance.choice(["old copy", "used-up key", "rubbish", "forgotten", "new key"])
        if what == "old copy" and self.copies:
            bob.go_back(self.chance.choice(self.copies))
            # He writes in a chain that Alice still knows, and can't follow her newer one. Only his client can notice that.
            bob.mends = True
        elif what == "used-up key":
            bob.begin(text_of(vodozemac.Account().curve25519_key))
            bob.turn_group()
        elif what == "rubbish":
            body = {"type": self.chance.choice([0, 1, 1]), "body": to_base64(b"\x03" + self.chance.randbytes(80))}
            self.bring({"type": "m.room.encrypted", "sender": BOB, "content": {"algorithm": OLM, "sender_key": bob.identity, "ciphertext": {bob.alice: body}}})
        elif what == "forgotten":
            bob.sessions.clear()
        else:
            bob.turn_group()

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
        if "/sendToDevice/" in path:
            self.bob.get(path, sent)
            self.bring(*self.bob.mail())
        if path.endswith("/keys/claim"):
            self.claims += 1
        return super().answer(path, sent)

    def sync(self, asked):
        since = int(asked["since"][1:]) if "since" in asked else 0
        joins, leaves = {}, {}
        letters = [letter for of, letter in self.log[since:] if of is None]
        for room_id, began in self.began.items():
            is_new = "since" not in asked or since <= began
            events = self.events(room_id, since)
            if room_id in self.left and (is_new or since >= self.left[room_id]) or not is_new and not events:
                continue
            told = room(*(self.members[room_id] if is_new else ()), timeline=events[-LIMIT:], limited=len(events) > LIMIT)
            (leaves if room_id in self.left else joins)[room_id] = told
        if self.is_listening and int(asked.get("timeout", 0)) > 0 and not joins and not leaves and not letters:
            self.kill()
        return {"next_batch": f"s{len(self.log)}", "device_one_time_keys_count": {"signed_curve25519": len(self.alice_one_time)},
                "rooms": {"join": joins, "leave": leaves}, "to_device": {"events": letters}}

    def pass_night(self):
        """The server forgets the names of the messages that it took."""
        self.names = {name: event for name, event in self.names.items() if isinstance(name, str)}

    def arrivals(self, text, kept):
        """How many events have the text. Bob may lack a key, but Alice has kept those of her own messages."""
        readers = {reader["identity"] + reader["room"]: [] for reader in kept["readers"]}
        for reader in kept["readers"]:
            session = vodozemac.InboundGroupSession.import_session(vodozemac.ExportedSessionKey(reader["session"]))
            readers[reader["identity"] + reader["room"]].append(session)
        bodies = []
        for room_id, event in self.log:
            if event["sender"] == ALICE and "ciphertext" in event["content"]:
                content = event["content"]
                (own,) = [session for session in readers[content["sender_key"] + room_id] if session.session_id == content["session_id"]]
                bodies.append(json.loads(own.decrypt(vodozemac.MegolmMessage.from_base64(content["ciphertext"])).plaintext)["content"]["body"])
            elif event["sender"] == ALICE:
                bodies.append(event["content"].get("body"))
        return bodies.count(text)


class Person(Alice):
    """Writes a text again only if the program said that it did nothing, or if a killed call left no trace of it."""

    def __init__(self, world, chance):
        self.chance, self.diary = chance, []
        super().__init__(PROGRAM, world)
        assert self.login[0] == 0, self.login
        self.world, self.wanted, self.unwritten = world, {}, []
        self.given_up, self.never_sent, self.to_read, self.sealed = set(), set(), {}, set()
        self.nights, self.begun, self.told_of_letters = 0, None, False
        self.seen, self.heard = "", 0

    def run_once(self, *arguments, text="", limit=60):
        world = self.server
        if not hasattr(self, "begun"):
            return self.run_by_chance(*arguments, text=text, limit=limit)
        had_session, claims = any(link["user"] == BOB for link in self.state()["links"]), world.claims
        outcome = self.run_by_chance(*arguments, text=text, limit=limit)
        self.check_pace(had_session, world.claims - claims)
        self.told_of_letters = self.told_of_letters or "Such letters bring the keys" in outcome[2]
        return outcome

    def check_pace(self, had_session, claims):
        """An hour lies between two new sessions, and as long as there is a session, a key is claimed for no other reason."""
        kept = self.state()
        begun = [renewal["at"] + self.nights * TWO_HOURS for renewal in kept["renewals"]]
        is_new = begun != [] and begun != [self.begun]
        if is_new:
            assert len(begun) == 1 and (self.begun is None or begun[0] - self.begun >= TWO_HOURS // 2), (begun, self.begun)
            self.begun = begun[0]
        assert claims <= is_new or not had_session, (claims, begun)
        assert len(kept["links"]) <= 10 and len(kept["errands"]) <= 12 and len(kept["losses"]) <= 1, kept

    def run_by_chance(self, *arguments, text="", limit=60):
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
            assert self.world.arrivals(text, self.state()) == 1, "said to be sent"
        elif code == 1 or code == -signal.SIGKILL and not self.has_trace(text, room_id):
            assert self.world.arrivals(text, self.state()) == 0, "said not to be sent"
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
        self.nights += 1
        self.change(self.make_older)

    @staticmethod
    def make_older(kept):
        for draft in kept["drafts"]:
            draft["went_out"] = max(0, draft["went_out"] - TWO_HOURS)
        for renewal in kept["renewals"]:
            renewal["at"] -= TWO_HOURS
        for loss in kept["losses"]:
            loss["since"], loss["last"] = max(0, loss["since"] - TWO_HOURS), max(0, loss["last"] - TWO_HOURS)

    def change(self, turn):
        kept = self.state()
        turn(kept)
        with open(self.folder + "/state", "w") as file:
            json.dump(kept, file)

    def hear(self, room_id, count):
        for _ in range(count):
            self.heard += 1
            if room_id == CLOSED:
                self.sealed.add(self.heard)
                self.world.bob_says(f"his{self.heard}.")
            else:
                self.world.write(room_id, BOB, "m.room.message", {"msgtype": "m.text", "body": f"his{self.heard}."})

    def step(self, number):
        world, chance = self.world, self.chance
        rooms = [room_id for room_id in world.began if room_id not in world.left]
        what = chance.choices(["send", "bob", "rooms", "listen", "read", "tend", "drop", "night", "room", "leave", "letters"], [8, 6, 3, 3, 1, 4, 1, 4, 2, 2, 9])[0]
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
        elif what == "letters":
            world.copies.append(world.bob.copy())
            if len(world.alice_one_time) > 5:
                world.break_letters()
            self.hear(CLOSED, chance.choice([0, 1, 2]))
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

    def talk_again(self):
        """Whatever became of the letters before: after a night or two, both sides read each other."""
        world = self.world
        for turn in range(4):
            self.pass_night()
            self.calmly("rooms")
            world.bob.turn_group()
            self.hear(CLOSED, 1)
            self.calmly("rooms")
        self.heard += 1
        self.world.bob_says(f"his{self.heard}.")
        shown = self.calmly("read", CLOSED, "1000")[1]
        assert f" his{self.heard}.\n" in shown, "Alice can't read Bob any more"
        # A client that never says that it could not read a letter gets the room's next key, not the present one again. Bob may learn only by this letter that
        # he can't follow our session any more. Then he begins a new one, and reads the next message.
        self.change(lambda kept: kept.update(senders=[]))
        for text in ("at last", "after all"):
            code, _, said = self.calmly("send", CLOSED, text=text)
            while code == 4 and (question := question_in(said)):
                code, _, said = self.calmly("agree", *question)
            assert code == 0, said
        ours = [event["content"] for of, event in world.log if of == CLOSED and event["sender"] == ALICE]
        assert ours[-1]["session_id"] in world.bob.readers and world.bob.read(ours[-1]) == "after all", "Bob can't read Alice any more"
        dark = [line for line in shown.splitlines() if "can't be read" in line]
        lost = {number for number in self.sealed if f" his{number}.\n" not in self.seen + shown}
        assert len(lost) <= len(dark), (lost, dark)
        # An old copy uses numbers of the room's key again, and who gives a key again gives it from then on. Both have a line of their own.
        reasons = ("in a letter that could not be read", "a copy of an older message", "before we got the key")
        silent = [line for line in dark if not any(reason in line for reason in reasons)]
        assert not silent and (self.told_of_letters or not [line for line in dark if "letter" in line]), silent
        self.lost = lost

    def check(self):
        for text in self.wanted:
            count = self.world.arrivals(text, self.state())
            wanted = {0} if text in self.never_sent else {0, 1} if text in self.given_up else {1}
            assert count in wanted, f"{text} is there {count} times"
        for number in set(range(1, self.heard)) - self.lost:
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
        person.talk_again()
        person.check()
    except Exception:
        print("\n".join(person.diary[-60:]), f"\nhistory {number} of seed {SEED}", file=sys.stderr)
        raise
    finally:
        world.server.shutdown()
        world.server.server_close()
        shutil.rmtree(person.folder)
    return len(person.diary), len(person.sealed), len(person.lost), world.claims


if __name__ == "__main__":
    begin, number, counts = time.monotonic(), 0, (0, 0, 0, 0)
    while time.monotonic() - begin < SECONDS:
        counts = tuple(map(sum, zip(counts, play(number))))
        number += 1
    calls, sealed, lost, claims = counts
    print(f"{number} histories with {calls} calls, seed {SEED}: as expected. Of {sealed} encrypted messages {lost} stayed unreadable, with {claims} claims",
          flush=True)
