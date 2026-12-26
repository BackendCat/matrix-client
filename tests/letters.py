"""Letters between two devices that can't be read, and how both go on. It needs no real server. Usage: tests/letters.py PROGRAM [NAME...]"""

import json
import os
import shutil
import sys
import time

from made_up import *

PROGRAM = os.path.abspath(sys.argv[1])
BOB = "@bob:chat.test"
ROOM = "!family:chat.test"


def good(outcome):
    assert outcome[0] == 0, outcome
    return outcome


def now():
    """A minute from now, so that nothing is from before the login."""
    return round(time.time() * 1000) + 60000


def talk():
    """Alice and Bob in an encrypted room, where each has read the other: both have a session that has gone back and forth."""
    server = Server()
    bob = Friend(server, BOB, "BOBDEV", ROOM)
    server.devices = {BOB: [bob]}
    alice = Alice(PROGRAM, server)
    good(alice.login)
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB), encryption(), name("family"))}))
    hears(server, alice, bob, "hello alice")
    good(alice.run("send", ROOM, text="hello bob"))
    bob.hear()
    assert bob.read(server.messages()[-1]) == "hello bob"
    assert "before it" in hears(server, alice, bob, "before it")[1]
    return server, alice, bob


def hears(server, alice, bob, text):
    """Bob writes with a new key, and Alice reads the room. What she saw and what she was told."""
    bob.turn_group()
    return hears_more(server, alice, bob, text)


def hears_more(server, alice, bob, text):
    event = bob.say(text, now())
    server.chunk = bob.events[::-1]
    server.syncs.append({"to_device": {"events": bob.mail()}, **news(**{ROOM: room(timeline=[event])})})
    return good(alice.run("read", ROOM))


def old_copy_of_theirs():
    """Bob's device comes back from an old copy, and writes with keys that it has used."""
    server, alice, bob = talk()
    old = bob.copy()
    hears(server, alice, bob, "after the copy")
    bob.go_back(old)
    print(hears(server, alice, bob, "lost"))
    for turn in range(3):
        bob.hear()
        print(hears(server, alice, bob, f"later {turn}")[1])


def used_up_key():
    """The server hands out a one-time key that Alice has no more."""
    server, alice, bob = talk()
    bob.sessions.clear()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    print(hears(server, alice, bob, "lost"))
    for turn in range(3):
        bob.hear()
        print(hears(server, alice, bob, f"later {turn}")[1])


def damaged_session():
    """Alice's half of the session is another one."""
    server, alice, bob = talk()
    kept = alice.state()
    kept["links"] = []
    with open(alice.folder + "/state", "w") as file:
        json.dump(kept, file)
    print(hears(server, alice, bob, "lost"))
    for turn in range(3):
        bob.hear()
        print(hears(server, alice, bob, f"later {turn}")[1])


SCENARIOS = [old_copy_of_theirs, used_up_key, damaged_session]

if __name__ == "__main__":
    wanted = sys.argv[2:]
    for scenario in SCENARIOS:
        if not wanted or scenario.__name__ in wanted:
            scenario()
            print(f"{scenario.__name__}: as expected", flush=True)
