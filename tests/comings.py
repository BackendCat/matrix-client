"""People and devices come and go by chance, lose their letters, greet us anew and bring rubbish, while Alice writes. Usage: tests/comings.py PROGRAM [SEED [COUNT]]

Whoever is not there when she writes never has the key of that message, and in the end all who are there can read. It needs no real server."""

import random

from letters import *

STEPS = 40
WAYS = ["greet", "greet", "rubbish", "say", "lose", "leave", "join", "unlist", "list", "old copy"]


class Play:
    def __init__(self, seed):
        self.chance, self.server, self.done = random.Random(seed), Server(), []
        self.devices = [Friend(self.server, user, f"{user[1:4].upper()}{number}", ROOM) for user in (BOB, CAROL, MALLORY) for number in range(2)]
        self.there = {device.user for device in self.devices}
        self.server.devices = {user: [device for device in self.devices if device.user == user] for user in self.there}
        self.alice = Alice(PROGRAM, self.server)
        good(self.alice.login)
        self.server.syncs.append(news(**{ROOM: room(*joined(ALICE, *self.there), encryption(), name("family"))}))
        good(self.alice.run("rooms"))

    def readers(self):
        """The devices that may read what is written now."""
        return {device.name for device in self.devices if device.user in self.there and device in self.server.devices[device.user]}

    def happens(self, step, letters, events, changed):
        device, way = self.chance.choice(self.devices), self.chance.choice(WAYS)
        listed = self.server.devices[device.user]
        self.done.append((step, way, device.name))
        if way == "greet":
            device.begin()
            letters.append(device.write("m.dummy", {}))
        elif way == "rubbish":
            letters.append(rubbish(device.user, device.identity, self.server, self.chance.choice((0, 1))))
        elif way == "say" and device.user in self.there:
            device.turn_group()
            events.append(device.say("anything", now()))
            letters.extend(device.mail())
        elif way == "lose":
            device.sessions.clear()
        elif way == "leave" and device.user in self.there:
            self.there.remove(device.user)
            events.extend(membership(self.chance.choice(("ban", "leave")), device.user))
        elif way == "join" and device.user not in self.there:
            self.there.add(device.user)
            events.extend(joined(device.user))
        elif way == "unlist" and device in listed:
            listed.remove(device)
            changed.append(device.user)
        elif way == "list" and device not in listed:
            listed.append(device)
            changed.append(device.user)
        elif way == "old copy":
            events.append({"type": "m.room.encrypted", "sender": ALICE, "event_id": f"$own{step}", "origin_server_ts": now(), "content": {
                "algorithm": MEGOLM, "device_id": "ALICEDEV", "session_id": vodozemac.GroupSession().session_id, "ciphertext": "AAAA"}})

    def writes(self):
        """Alice writes, and everybody hears what is for them. The message, or None if it was held since nobody could read it."""
        before = len(self.server.messages())
        code = self.alice.run("send", ROOM, text="for those who are there")[0]
        assert code in (0, 4), (code, self.done)
        for waiting in self.alice.waiting() if code else ():
            good(self.alice.run("drop", waiting))
        for device in self.devices:
            device.hear()
        messages = self.server.messages()[before:]
        for message in messages:
            strangers = {device.name for device in self.devices if message["session_id"] in device.readers} - self.readers()
            assert not strangers, ("they can read and are not there", strangers, self.done)
        return messages[-1] if messages else None

    def run(self):
        for step in range(STEPS):
            letters, events, changed = [], [], []
            for _ in range(self.chance.randint(1, 3)):
                self.happens(step, letters, events, changed)
            self.server.syncs.append({"to_device": {"events": letters}, "device_lists": {"changed": changed}, **news(**{ROOM: room(timeline=events)})})
            if self.chance.random() < 0.5:
                good(self.alice.run("rooms"))
            if self.chance.random() < 0.2:
                pass_hours(self.alice, 1.1)
            self.writes()
        # Who can't read says so, and then can.
        for _ in range(3):
            brings(self.server, *(device.write("m.dummy", {}) for device in self.devices if device.begin() is None))
            last = self.writes()
        lacking = {device.name for device in self.devices if last and last["session_id"] not in device.readers} & self.readers()
        assert not lacking and (last or not self.readers()), ("they are there and can't read", lacking, self.done)


if __name__ == "__main__":
    first = int(sys.argv[2]) if len(sys.argv) > 2 else random.randrange(10**8)
    for seed in range(first, first + (int(sys.argv[3]) if len(sys.argv) > 3 else 5)):
        try:
            Play(seed).run()
        except AssertionError as error:
            raise AssertionError(f"with the seed {seed}") from error
    print(f"comings, from the seed {first} on: as expected", flush=True)
