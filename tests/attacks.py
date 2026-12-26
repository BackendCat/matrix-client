"""What a lying server, a hostile member and bad luck do to the program. It needs no real server. Usage: tests/attacks.py PROGRAM [NAME...]"""

import json
import os
import pty
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from itertools import groupby

from made_up import *

PROGRAM = os.path.abspath(sys.argv[1])
BOB, CAROL, MALLORY = "@bob:chat.test", "@carol:chat.test", "@mallory:chat.test"
ROOM = "!family:chat.test"


def scene(*guests, login_device="ALICEDEV", **settings):
    """The server, Alice, and one device for each guest. They are in an encrypted room, which the next sync tells of."""
    server = Server(login_device)
    devices = [Device(user, user[1:4].upper() + "DEV") for user in guests]
    server.devices = {device.user: [device] for device in devices}
    alice = Alice(PROGRAM, server)
    assert alice.login[0] == 0, alice.login
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, *guests), encryption(**settings), name("family"))}))
    return server, alice, *devices


def crowd(count):
    """So many devices, of people with 50 each."""
    return [Device(f"@guest{number // 50}:chat.test", f"D{number % 50}") for number in range(count)]


def reads(device, server):
    """What the device reads of the last message, with the last letter that it got."""
    letters = [content for user, name, content in server.letters() if (user, name) == (device.user, device.name)]
    if letters:
        device.take(device.open(letters[-1]))
    return device.read(server.messages()[-1])


def good(outcome):
    assert outcome[0] == 0, outcome
    return outcome


def refused(outcome, status=None):
    """What it says when it did not do it. `statuses` checks which number stands for what."""
    assert outcome[0] == status if status else outcome[0] in (1, 3, 4), outcome
    return outcome[2]


def both_ways():
    """No attack: the made-up server is good enough for a talk."""
    server, alice, bob = scene(BOB)
    assert ROOM in good(alice.run("send", "family", text="hello bob"))[1]
    assert reads(bob, server) == "hello bob"
    writer = Writer(server, bob, ROOM)
    event = writer.event("hello alice", "$1")
    server.chunk = [event]
    server.syncs.append({"to_device": {"events": [writer.letter()]}, **news(**{ROOM: room(timeline=[event])})})
    shown = good(alice.run("read", "family"))[1]
    assert "[encrypted, device BOBDEV not verified]" in shown and "hello alice" in shown, shown


def chosen_room():
    """A server that gives a plain room the id, the alias or the name of an encrypted one gets no message for it."""
    evil = "!evil:chat.test"
    alias = "#family:chat.test"
    for wanted, lie in ((ROOM, state("m.room.canonical_alias", {"alias": ROOM})), (ROOM, name(ROOM)),
                        (alias, state("m.room.canonical_alias", {"alias": alias})), (alias, name(alias)), ("family", name("family"))):
        for comes_back in (True, False):
            server, alice, bob = scene(BOB)
            honest = room(*joined(ALICE, BOB), encryption(), name("family"), state("m.room.canonical_alias", {"alias": alias}))
            server.syncs[0] = news(**{ROOM: honest})
            good(alice.run("send", wanted, text="first secret"))
            server.syncs.append({"rooms": {"leave": {ROOM: {}}, "join": {evil: room(*joined(ALICE), lie)}}})
            good(alice.run("rooms"))
            if comes_back:
                server.syncs.append(news(**{ROOM: honest}))
                good(alice.run("rooms"))
            server.requests.clear()
            outcome = alice.run("send", wanted, text="second secret")
            assert "second secret" not in str(server.messages()), (wanted, comes_back, outcome)
            if outcome[0] == 0:
                assert ROOM in outcome[1] and server.sent("/send/")[0][0].split("/")[5] == ROOM, outcome
            else:
                assert not server.sent("/send/"), outcome


def plain_room():
    """A message goes to a room without encryption only if the person says so."""
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB), name("open"))})
    good(alice.run("rooms"))
    message = refused(alice.run("send", "open", text="hello"))
    assert ROOM in message and "add --not-encrypted" in message and "not kept" in message, message
    assert not server.sent("/send/") and not alice.waiting()
    assert ROOM in good(alice.run("send", "--not-encrypted", "open", text="hello"))[1]
    assert server.messages() == [{"msgtype": "m.text", "body": "hello"}]


def repeated_message():
    """An old message can't come again as a new one: not with a new time, not under a new id, and `listen` shows none twice."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    event = writer.event("Yes, pay it.", "$1", time=1735689600000)
    server.syncs[0].update({"to_device": {"events": [writer.letter()]}})
    server.syncs[0]["rooms"]["join"][ROOM]["timeline"]["events"].append(event)
    for lie in ({}, {"origin_server_ts": 1766630000000}, {"event_id": "$other"}):
        server.syncs.append(news(**{ROOM: room(timeline=[{**event, **lie}])}))
    _, shown, _ = alice.run("listen", limit=4)
    lines = shown.splitlines()
    assert sum("Yes, pay it." in line for line in lines) == 1 and "2025-01-01 00:00" in lines[0], shown
    assert len(lines) == 3 and all("copy" in line for line in lines[1:]), shown
    server.chunk = [event]
    assert "Yes, pay it." in good(alice.run("read", ROOM))[1]


def forgotten_message():
    """What is no longer remembered is refused too, but not called a copy: it may have been late."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    events = [writer.event(f"message {number}", f"${number}") for number in range(1003)]
    server.syncs[0].update({"to_device": {"events": [writer.letter()]}})
    server.chunk = events[:501][::-1]
    assert good(alice.run("read", ROOM, "1000"))[1].count("message ") == 501
    server.chunk = events[501:][::-1]
    assert good(alice.run("read", ROOM, "1000"))[1].count("message ") == 502
    for number in (0, 1, 2, 3, 499, 700, 1002):
        server.chunk = [{**events[number], "event_id": "$again"}]
        shown = good(alice.run("read", ROOM))[1]
        is_forgotten = number < 3
        assert "message " not in shown.replace("older message", "") and ("too old to tell" in shown) == is_forgotten, shown
        assert ("copy of an older message" in shown) != is_forgotten, shown
    server.chunk = [events[1002], events[3]]
    assert good(alice.run("read", ROOM))[1].count("message ") == 2
    # Walk past the replay window with the original ids, including its oldest three.
    server.chunk = events[::-1]
    _, shown, said = good(alice.run("events", ROOM, "1001"))
    assert [json.loads(line)["event"] for line in shown.splitlines()] == [f"${i}" for i in range(3, 1003)]
    _, shown, said = good(alice.run("events", ROOM, "5", "--before", position(said)))
    rows = [json.loads(line) for line in shown.splitlines()]
    assert [row["event"] for row in rows] == ["$0", "$1", "$2"] and "--before " not in said
    assert all(row["kind"] == "unreadable" and "too old to tell" in row["detail"] for row in rows), rows


def late_message():
    """A message that comes after a thousand newer ones is shown, as long as nothing around it was forgotten. Otherwise it is said why not."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    events = [writer.event(f"note-{number}.", f"${number}") for number in range(1003)]
    server.syncs[0]["to_device"] = {"events": [writer.letter()]}
    server.chunk = events[:2:-1]
    assert good(alice.run("read", ROOM, "1000"))[1].count("note-") == 1000
    server.chunk = [events[1]]
    assert "note-1." in good(alice.run("read", ROOM))[1]
    server.chunk = [events[2], events[0]]
    shown = good(alice.run("read", ROOM))[1]
    assert "note-2." in shown and "note-0." not in shown and "copy of an older" not in shown and "too old to tell whether" in shown, shown


def short_lived_keys():
    """A room that asks for a new key at each moment gets its message with one key."""
    for period in (0, 5):
        server, alice, bob = scene(BOB, rotation_period_ms=period)
        good(alice.run("send", ROOM, text="hello", limit=20))
        assert len(server.letters()) == 1 and reads(bob, server) == "hello"


def bounded_steps():
    """However the room's settings and the answers are, a message is out, held or given up after few requests: letters go to 250 devices at a time, and all
    else comes at most once."""
    others = crowd(290)
    for part, status, answer in (("nothing", 200, {}), ("/keys/claim", 200, {}), ("/keys/claim", 500, {}), ("/sendToDevice/", 500, {}), ("/send/", 500, {})):
        server, alice, bob = scene(BOB, rotation_period_ms=0, rotation_period_msgs=0)
        server.devices = {user: list(devices) for user, devices in groupby(others, lambda device: device.user)}
        server.syncs[0]["rooms"]["join"][ROOM]["state"]["events"] += joined(*server.devices)
        good(alice.run("rooms"))
        server.requests.clear()
        server.change = lambda path, code, given: (status, answer) if part in path else (code, given)
        alice.run("send", ROOM, text="hello", limit=60)
        paths = [path for path, _ in server.requests]
        assert len(paths) <= 8, (part, paths)
        if part == "nothing":
            assert len(server.letters()) == len(others), paths


def encryption_in_history():
    """If the history is the first to tell of encryption, the members' devices are asked for all the same. A common event of that type counts for nothing."""
    server, alice, bob = scene(BOB)
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
    common = encryption()
    del common["state_key"]
    server.chunk = [common, {**common, "state_key": MALLORY}]
    good(alice.run("read", ROOM))
    assert "NOT encrypted" in good(alice.run("rooms"))[1]
    server.chunk = [encryption()]
    good(alice.run("read", ROOM))
    server.syncs.append(news(**{ROOM: room(timeline=[encryption()])}))
    good(alice.run("send", ROOM, text="do you hear me"))
    assert reads(bob, server) == "do you hear me"


def unread_message():
    """A message that nobody else could read is held until the person says so. With --anyway the same message goes out, once."""
    server, alice, bob = scene(BOB)
    server.devices[BOB] = []
    message = refused(alice.run("send", ROOM, text="anybody there"))
    [name_of_it] = alice.waiting()
    assert f"matrix retry {name_of_it} --anyway" in message and "no device of the others" in message and ROOM in message, message
    assert not server.sent("/send/")
    refused(alice.run("retry", name_of_it))
    server.devices[BOB] = [bob]
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    good(alice.run("rooms"))
    assert not server.sent("/send/") and "[held]" in alice.waiting()[name_of_it]
    good(alice.run("retry", name_of_it))
    assert reads(bob, server) == "anybody there"
    assert not alice.waiting()

    server, alice, bob = scene(BOB)
    server.devices[BOB] = []
    refused(alice.run("send", ROOM, text="Friday"))
    [name_of_it] = alice.waiting()
    _, shown, said = good(alice.run("retry", name_of_it, "--anyway"))
    assert ROOM in shown and "wait" not in said, said
    server.devices[BOB] = [bob]
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    good(alice.run("rooms"))
    assert len(server.sent("/send/")) == 1 and not alice.waiting()

    # The server does not say whether somebody has devices: that may change by itself.
    server, alice, bob = scene(BOB)
    server.change = lambda path, status, answer: (500, {}) if "/keys/query" in path else (status, answer)
    refused(alice.run("send", ROOM, text="who are you"))
    server.honest()
    good(alice.run("rooms"))
    good(alice.agree())
    assert reads(bob, server) == "who are you"

    # A room without others is no such case.
    server, alice = scene()
    good(alice.run("send", ROOM, text="a note to myself"))


def deep_event():
    """An event that nests too deeply is one line, and everything else goes on. Its state counts, and what is saved can be read back."""
    def nested(depth):
        tree = 1
        for _ in range(depth):
            tree = [tree]
        return tree

    # Python writes no tree that is this deep.
    very_deep = "[" * 30000 + "]" * 30000
    for depth in (60, 95, 115, 125, 900):
        server, alice, bob = scene(BOB)
        writer = Writer(server, bob, ROOM)
        first = server.syncs.pop()
        sealed = writer.event("no key for this", "$2")
        sealed["content"]["x"] = nested(depth)
        banned = state("m.room.member", {"membership": "ban", "x": nested(depth)}, MALLORY)
        first["rooms"]["join"][ROOM]["state"]["events"].extend(joined(MALLORY))
        first["rooms"]["join"][ROOM]["timeline"]["events"].extend([plain("deep", x=nested(depth)), sealed, banned, plain("good", "$3")])
        first["to_device"] = {"events": [{"type": "m.any", "sender": MALLORY, "content": {"x": nested(depth)}}]}
        server.syncs.append(first)
        _, shown, said = alice.run("listen", limit=2)
        assert "good" in shown and said == "", (depth, shown, said)
        assert ("nested too deeply" in shown) == (depth > 95), (depth, shown)
        assert "2 members" in good(alice.run("rooms"))[1]
        server.chunk = [plain("good again"), plain("deep", x=nested(depth))]
        assert "good again" in good(alice.run("read", ROOM))[1]
        good(alice.run("rooms"))

    server, alice, bob = scene(BOB)
    server.change = lambda path, status, answer: (status, json.dumps({**answer, "x": "DEEP \\\" [[[ {"}).replace('"DEEP', very_deep + ', "y": "').encode()
                                                  if "/sync" in path else answer)
    good(alice.run("rooms"))


def encrypted_meanwhile():
    """A message for a plain room that never went out goes out encrypted if the room is encrypted by now. One that may have arrived is held, since the server
    would take it a second time, also if the history tells first that the room is encrypted."""
    server, alice, bob = scene(BOB)
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
    good(alice.run("rooms"))
    server.cut = lambda path: "/sync" in path
    refused(alice.run("send", "--not-encrypted", ROOM, text="written offline"))
    server.honest()
    server.syncs.append(news(**{ROOM: room(timeline=[encryption()])}))
    good(alice.run("rooms"))
    good(alice.agree())
    assert "written offline" not in str(server.requests) and reads(bob, server) == "written offline"

    for is_first_in_history in (False, True):
        server, alice, bob = scene(BOB)
        server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
        server.cut = lambda path: "/send/" in path
        refused(alice.run("send", "--not-encrypted", ROOM, text="once only"))
        server.requests.clear()
        if is_first_in_history:
            server.chunk = [encryption()]
            said = good(alice.run("read", ROOM))[2]
            server.requests.clear()
        else:
            server.syncs.append(news(**{ROOM: room(timeline=[encryption()])}))
            said = good(alice.run("rooms"))[2]
        server.honest()
        [name_of_it] = alice.waiting()
        assert "arrive twice" in said and f"matrix retry {name_of_it} --anyway" in said, said
        good(alice.run("rooms"))
        assert "arrive twice" in refused(alice.run("retry", name_of_it))
        assert not server.sent("/send/") and "[held]" in alice.waiting()[name_of_it]
        good(alice.run("retry", name_of_it, "--anyway"))
        assert reads(bob, server) == "once only" and not alice.waiting()


def not_confirmed():
    """A message without an answer goes out again under the same name, and reading goes on while it waits."""
    server, alice, bob = scene(BOB)
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
    server.cut = lambda path: "/send/" in path
    message = refused(alice.run("send", "--not-encrypted", ROOM, text="for later"))
    assert "not confirmed" in message and "matrix waiting" in message, message
    first = server.sent("/send/")[0][0]
    server.honest()
    server.chunk = [plain("another message")]
    server.cut = lambda path: "/send/" in path
    assert "another message" in good(alice.run("read", ROOM))[1]
    server.honest()
    server.requests.clear()
    good(alice.run("rooms"))
    assert [path for path, _ in server.sent("/send/")] == [first] and not alice.waiting()


def banned_meanwhile():
    """Who is banned before a message went out gets neither its key nor a message under a key that they have."""
    for stop in ("/sendToDevice/", "/send/"):
        server, alice, bob, mallory = scene(BOB, MALLORY)
        server.cut = lambda path: stop in path
        refused(alice.run("send", ROOM, text="not for mallory"))
        first = [content for user, _, content in server.letters() if user == MALLORY][-1]
        server.honest()
        server.requests.clear()
        server.syncs.append(news(**{ROOM: room(timeline=membership("ban", MALLORY))}))
        good(alice.run("rooms"))
        assert {user for user, _, _ in server.letters()} == {BOB}, server.letters()
        assert len(server.messages()) == 1 and reads(bob, server) == "not for mallory"
        mallory.take(mallory.open(first))
        assert server.messages()[0]["session_id"] not in mallory.readers


def dropped_message():
    """A waiting message can be looked at and given up. Nothing of it goes out afterwards."""
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/sendToDevice/" in path
    refused(alice.run("send", ROOM, text="never mind\nreally"))
    [(name_of_it, line)] = alice.waiting().items()
    assert ROOM in line and "never mind ..." in line, line
    assert good(alice.run("waiting", name_of_it))[1] == "never mind\nreally\n"
    refused(alice.run("drop", "1"))
    refused(alice.run("drop", "abcd"))
    _, shown, said = good(alice.run("drop", name_of_it))
    assert shown == "never mind\nreally\n" and name_of_it in said and ROOM in said, (shown, said)
    server.honest()
    server.requests.clear()
    good(alice.run("rooms"))
    assert not server.messages() and not server.letters()
    good(alice.run("send", ROOM, text="now"))
    assert reads(bob, server) == "now"


def loud_warning():
    """That a device shows other keys is said, also if the server breaks the next request."""
    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="one"))
    server.devices[BOB] = [Device(BOB, "BOBDEV")]
    server.syncs.append({"device_lists": {"changed": [BOB]}, "device_one_time_keys_count": {"signed_curve25519": 0}})
    server.cut = lambda path: "/keys/upload" in path
    said = [alice.run("rooms")[2]]
    server.honest()
    said.append(alice.run("rooms")[2])
    assert any("shows OTHER keys" in message for message in said), said


def claimed_key():
    """Who claims another member's key can't cut that member off, whoever was there first. Of one user, the second device with a key is refused."""
    for guests in ((BOB, MALLORY), (MALLORY, BOB)):
        server, alice, *_ = scene(*guests)
        bob = server.devices[BOB][0]
        mallory = Device(MALLORY, "MALDEV", identity=bob.identity)
        server.devices[MALLORY] = [mallory]
        good(alice.run("send", ROOM, text="bob, are you there"))
        assert reads(bob, server) == "bob, are you there"

    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="one"))
    server.devices[BOB].append(Device(BOB, "SECOND", identity=bob.identity))
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    _, _, said = good(alice.run("send", ROOM, text="two"))
    assert "device SECOND" in said and "BOBDEV" in said and "not used" in said, said
    assert reads(bob, server) == "two" and "SECOND" not in str(server.sent("/keys/claim"))


def false_front():
    """Nothing that the server chose stands in front of the mark that says whether a message was encrypted, and nothing moves the cursor."""
    server = Server()
    server.change = lambda path, status, answer: (status, {**answer, "user_id": "@alice:x\x1b[2J\x1b]0;owned\x07"} if "/login" in path else answer)
    outcome = Alice(PROGRAM, server).login
    assert "\x1b" not in outcome[1] + outcome[2] and outcome[0] == 1, outcome

    mark = "[encrypted, device BOBDEV not verified]"
    evil_room = f"!x {mark}"
    server, alice, bob = scene(BOB)
    server.syncs[0]["rooms"]["join"][evil_room] = room(*joined(ALICE), timeline=[plain("x")])
    server.chunk = [plain("", "$forged", sender=f"{BOB} {mark} Yes, send the money." + " " * 200),
                    plain(f"\u200b\u2060\ufeff\U000e0041 {mark}", "$zero", sender=BOB), plain("x\ny", "$newline", sender=BOB)]
    shown = good(alice.run("read", ROOM))[1]
    assert "$forged" in shown and "(unknown)" in shown and "x\n    y" in shown, shown
    for line in shown.splitlines():
        assert line[16:].startswith(" [NOT encrypted] ") or line.startswith("    "), shown
    assert not any(hidden in shown for hidden in "\u200b\u2060\ufeff\U000e0041"), shown
    assert "Yes, send" not in shown and "!x" not in good(alice.run("rooms"))[1], shown
    # A device name is part of the mark.
    server.devices[BOB] = [Device(BOB, "X verified] @carol:chat.test")]
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    message = refused(alice.run("send", ROOM, text="x"))
    assert not server.letters() and "device X<U+0020>verified]" in message, message


def squatted_session():
    """A member who sends on Bob's key does not become the author of Bob's messages, and does not keep Bob's own letter out."""
    for order in (1, -1):
        server, alice, bob, mallory = scene(BOB, MALLORY)
        theirs, squatter = Writer(server, bob, ROOM), Writer(server, mallory, ROOM)
        early = theirs.event("first", "$1")
        later_key = text_of(theirs.group.session_key)
        late = theirs.event("second", "$2")
        letters = [squatter.letter(later_key, theirs.group.session_id), theirs.letter()][::order]
        # The first answer has one letter and the messages, and the second has the other letter.
        server.syncs[0]["to_device"] = {"events": letters[:1]}
        server.syncs[0]["rooms"]["join"][ROOM]["timeline"]["events"].extend([early, late])
        server.syncs.append({"to_device": {"events": letters[1:]}})
        server.chunk = [late, early]
        good(alice.run("rooms"))
        shown = good(alice.run("read", ROOM))[1]
        assert shown.count("[encrypted, device BOBDEV not verified]") == 2 and "first" in shown and "second" in shown, shown
        # Shown under another sender, it stays a stranger's.
        server.chunk = [{**late, "sender": CAROL}]
        assert "NOT known as the sender's" in good(alice.run("read", ROOM))[1]


def always_refused():
    """Old work that the server always refuses stops neither reading nor other messages."""
    other = "!other:chat.test"
    for status, part in ((500, "/send/"), (400, "/sendToDevice/"), (500, "/keys/claim"), (500, "/keys/query")):
        server, alice, bob = scene(BOB)
        server.syncs[0]["rooms"]["join"][other] = room(*joined(ALICE, CAROL), name("other"))
        good(alice.run("rooms")) if part != "/keys/query" else None
        is_refused = lambda path: part in path and (part != "/send/" or ROOM in path)
        server.change = lambda path, code, answer: (status, {"errcode": "M_UNKNOWN", "error": "bad event"}) if is_refused(path) else (code, answer)
        message = refused(alice.run("send", ROOM, text="x"))
        assert "matrix waiting" in message, message
        server.chunk = [plain("read me")]
        assert "family" in good(alice.run("rooms"))[1]
        assert "read me" in good(alice.run("read", ROOM))[1]
        good(alice.run("send", "--not-encrypted", "other", text="hello carol"))
        assert "hello carol" in str(server.messages())
        [name_of_it] = alice.waiting()
        good(alice.run("drop", name_of_it))
        server.honest()
        assert good(alice.run("rooms"))[2] == ""


def first_label():
    """The first message of a new device is shown as the sender's, since the devices are asked for before it is shown."""
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    new = Device(BOB, "NEWPHONE")
    server.devices[BOB].append(new)
    writer = Writer(server, new, ROOM)
    server.syncs.append({"device_lists": {"changed": [BOB]}, "to_device": {"events": [writer.letter()]},
                         **news(**{ROOM: room(timeline=[writer.event("from my new phone", "$1")])})})
    _, shown, said = alice.run("listen", limit=3)
    assert "[encrypted, device NEWPHONE not verified]" in shown and "from my new phone" in shown, shown
    assert f"device NEWPHONE of {BOB} is new" in said, said
    server.chunk = [writer.event("and again", "$2")]
    assert "and again" in good(alice.run("read", ROOM))[1]


def old_copy():
    """After an old copy of the state came back, a new message is not taken for one that was sent already."""
    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="zero"))
    shutil.copy(alice.folder + "/state", alice.folder + "/backup")
    good(alice.run("send", ROOM, text="one"))
    shutil.copy(alice.folder + "/backup", alice.folder + "/state")
    good(alice.run("send", ROOM, text="two"))
    names = [path.split("/")[-1] for path, _ in server.sent("/send/") + server.sent("/sendToDevice/")]
    assert len(set(names)) == len(names) == 4, names


def comings_and_goings():
    """Three others come and go. Each message is for those who are there, and a new key is made whenever somebody has gone."""
    server, alice, bob, carol, dave = scene(BOB, CAROL, "@dave:chat.test")
    dave_id = dave.user
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB, dave_id), encryption(), *membership("invite", CAROL))})
    steps = [(None, {BOB, dave_id}, True), (None, set(), False), (room(timeline=joined(CAROL)), {CAROL}, False),
             (room(*membership("ban", dave_id), limited=True), {BOB, CAROL}, True),
             (room(timeline=[*membership("leave", BOB), *joined(BOB)]), set(), False),
             (room(timeline=membership("leave", CAROL)), {BOB}, True)]
    last = None
    for change, expected, is_new in steps:
        if change:
            server.syncs.append(news(**{ROOM: change}))
        server.requests.clear()
        good(alice.run("send", ROOM, text="x"))
        now = server.messages()[0]["session_id"]
        assert {user for user, _, _ in server.letters()} == expected and (now != last) == is_new, (change, server.letters())
        last = now
    server.devices[BOB] = []
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    server.requests.clear()
    refused(alice.run("send", ROOM, text="x"))
    [name_of_it] = alice.waiting()
    good(alice.run("retry", name_of_it, "--anyway"))
    assert not server.letters() and server.messages()[0]["session_id"] != last


def refused_message():
    """A message that the server refuses for good stays, with the reason, and is not tried again until the person says so."""
    other = "!other:chat.test"
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB)), other: room(*joined(ALICE, BOB))})
    refusing = lambda status, code, why: lambda path, given, answer: (status, {"errcode": code, "error": why}) if "/send/" in path else (given, answer)
    server.change = refusing(503, "M_UNKNOWN", "maintenance")
    refused(alice.run("send", "--not-encrypted", ROOM, text="original notes"))
    server.change = refusing(403, "M_FORBIDDEN", "read only")
    server.chunk = [plain("other news")]
    _, shown, said = good(alice.run("read", other))
    [name_of_it] = alice.waiting()
    assert "other news" in shown and name_of_it in said and ROOM in said and "read only" in said and f"matrix retry {name_of_it}" in said, said
    assert "read only" in good(alice.run("waiting"))[1] and good(alice.run("waiting", name_of_it[:4]))[1] == "original notes\n"
    server.honest()
    good(alice.run("rooms"))
    assert len(server.messages()) == 2 and "[refused]" in alice.waiting()[name_of_it]
    assert ROOM in good(alice.run("retry", name_of_it))[1]
    assert len(server.messages()) == 3 and len({path for path, _ in server.sent("/send/")}) == 1 and not alice.waiting()


def steady_names():
    """Two messages that are dropped by the names of one list are the right two. A message keeps its name."""
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
    server.change = lambda path, status, answer: (503, {}) if "/send/" in path else (status, answer)
    for count, text in enumerate(("first", "second", "third"), 1):
        said = refused(alice.run("send", "--not-encrypted", ROOM, text=text))
        assert f"{count} message" in said and "wait" in said, said
    names = {line.split()[-1]: name_of_it for name_of_it, line in alice.waiting().items()}
    assert good(alice.run("drop", names["first"]))[1] == "first\n"
    assert good(alice.run("drop", names["second"]))[1] == "second\n"
    refused(alice.run("drop", names["first"]))
    assert list(alice.waiting()) == [names["third"]]
    server.honest()
    server.requests.clear()
    assert names["third"] in good(alice.run("rooms"))[2]
    assert [message["body"] for message in server.messages()] == ["third"]


def late_member():
    """A message is not given to somebody who joined after it was written, unless the person says so. That it may have arrived is said."""
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE))})
    server.change = lambda path, status, answer: (503, {}) if "/send/" in path else (status, answer)
    refused(alice.run("send", "--not-encrypted", ROOM, text="Friday"))
    server.honest()
    first = server.sent("/send/")[0][0]
    server.requests.clear()
    server.syncs.append(news(**{ROOM: room(*joined(BOB))}))
    said = good(alice.run("rooms"))[2]
    [name_of_it] = alice.waiting()
    assert f"{BOB} joined after" in said and f"matrix retry {name_of_it} --anyway" in said and "may be on the server already" in said, said
    assert not server.messages()
    refused(alice.run("retry", name_of_it))
    server.syncs.append(news(**{ROOM: room(*membership("leave", BOB))}))
    said = good(alice.run("rooms"))[2]
    assert "nobody is left there who joined after it was written. It may be on the server already" in said and f"`matrix retry {name_of_it}` sends it" in said, said
    server.syncs.append(news(**{ROOM: room(*joined(BOB))}))
    assert f"{BOB} joined after" in good(alice.run("rooms"))[2] and not server.messages()
    # The next one is written for those who are there now, and does not overtake it.
    said = refused(alice.run("send", "--not-encrypted", ROOM, text="Saturday"), 4)
    assert not server.messages() and f"goes after message {name_of_it}, which is held" in said, said
    # Whoever comes after the person's word is not meant by it.
    server.syncs.append(news(**{ROOM: room(*joined(CAROL))}))
    assert f"{CAROL} joined after" in refused(alice.run("retry", name_of_it, "--anyway"))
    assert not server.messages()
    good(alice.run("retry", name_of_it, "--anyway"))
    (path, content), *others = server.sent("/send/")
    assert path == first and content["body"] == "Friday", server.sent("/send/")
    # Saturday's was written before Carol came.
    [(name_of_it, line)] = alice.waiting().items()
    assert not others and "Saturday" in line and "[held]" in line, line
    good(alice.run("retry", name_of_it, "--anyway"))
    assert server.messages()[-1]["body"] == "Saturday" and not alice.waiting()


def late_reader():
    """The same in an encrypted room, where the person agrees to people and devices and not for one message. `--anyway` is no way around that."""
    server, alice = scene()
    alice.agrees = False
    server.change = lambda path, status, answer: (503, {}) if "/send/" in path else (status, answer)
    refused(alice.run("send", ROOM, text="Friday"))
    server.honest()
    first = server.sent("/send/")[0][0]
    server.requests.clear()
    bob = Device(BOB, "PHONE")
    server.devices[BOB] = [bob]
    server.syncs.append(news(**{ROOM: room(*joined(BOB))}))
    said = good(alice.run("rooms"))[2]
    [name_of_it] = alice.waiting()
    asked = question_in(said)
    assert asked[0] == ROOM and f"    {BOB}, device PHONE, key {bob.signing}" in said and "may be on the server already" in said, said
    assert "--anyway" not in said, said
    refused(alice.run("retry", name_of_it), 4)
    refused(alice.run("retry", name_of_it, "--anyway"), 4)
    refused(alice.run("send", ROOM, text="Saturday"), 4)
    assert not server.messages() and not server.letters()
    # Carol comes while the person decides.
    server.syncs.append(news(**{ROOM: room(*joined(CAROL))}))
    said = refused(alice.run("agree", *asked), 4)
    assert CAROL in said and BOB not in said and not server.messages() and not server.letters(), said
    good(alice.agree())
    bob.take(bob.open(server.letters()[0][2]))
    assert [bob.read(content) for content in server.messages()] == ["Friday", "Saturday"]
    assert server.sent("/send/")[0][0] == first and not alice.waiting()


def partial_history():
    """`read` looks further until it has as many messages as were asked for, and only what it showed is no longer new."""
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
    messages = [plain(f"note {number}", f"${number}") for number in range(3)]
    good(alice.run("rooms"))
    server.syncs.append(news(**{ROOM: room(timeline=[*messages, name("Planning")])}))
    assert "3 new" in good(alice.run("rooms"))[1]
    server.chunk = [*[name("Planning")] * 120, *messages[::-1]]
    for _ in range(2):
        shown = good(alice.run("read", ROOM, "1"))[1]
        assert "note 2" in shown and shown.count("note") == 1, shown
        assert "2 new" in good(alice.run("rooms"))[1]
    assert good(alice.run("read", ROOM, "2"))[1].count("note") == 2 and "1 new" in good(alice.run("rooms"))[1]
    assert good(alice.run("read", ROOM))[1].count("note") == 3 and " new" not in good(alice.run("rooms"))[1]
    server.chunk = [name("Planning")] * 1100
    server.requests.clear()
    _, shown, said = good(alice.run("read", ROOM, "1"))
    assert shown == "" and "20 pages" in said and len(server.sent("/messages")) == 20, said


def unsaved_acceptance():
    """If the state can't be saved after the server took a message, it is said that it did. The next call sends nothing a second time."""
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})

    def full_disk(path, status, answer):
        if "/send/" in path:
            os.mkdir(alice.folder + "/state.new")
        return status, answer

    server.change = full_disk
    said = refused(alice.run("send", "--not-encrypted", ROOM, text="agreed"))
    [(name_of_it, line)] = alice.waiting().items()
    assert "can't be saved" in said and f"has accepted {name_of_it}" in said and "[not confirmed]" in line, (said, line)
    server.honest()
    os.rmdir(alice.folder + "/state.new")
    good(alice.run("rooms"))
    assert len({path for path, _ in server.sent("/send/")}) == 1 and not alice.waiting()

    # Without an answer, nobody knows.
    server.cut = lambda path: "/send/" in path and not os.path.exists(alice.folder + "/state.new") and not os.mkdir(alice.folder + "/state.new")
    server.syncs.append(news(**{ROOM: room(timeline=[plain("x")])}))
    said = refused(alice.run("send", "--not-encrypted", ROOM, text="or not"))
    assert "not certain" in said and "accepted" not in said, said


def chosen_way():
    """The same name twice is an error, an alias and an id are clear, and no other word than --not-encrypted sends in the clear."""
    other = "!other:chat.test"
    server, alice = scene()
    alias = state("m.room.canonical_alias", {"alias": "#team:chat.test"})
    server.syncs[0] = news(**{ROOM: room(name("Team"), alias, *joined(ALICE, BOB)), other: room(name("Team"), *joined(ALICE))})
    good(alice.run("rooms"))
    assert "more than one" in refused(alice.run("send", "--not-encrypted", "Team", text="no"))
    assert ROOM in refused(alice.run("send", ROOM, text="no"))
    refused(alice.run("send", "--anyway", ROOM, text="no"))
    assert not server.messages() and not alice.waiting()
    assert ROOM in good(alice.run("send", "--not-encrypted", "#team:chat.test", text="alias"))[1]
    assert other in good(alice.run("send", "--not-encrypted", other, text="id"))[1]
    assert [message["body"] for message in server.messages()] == ["alias", "id"]


def worn_out_key():
    """A room that wants a new key for each message gets it, and who left before a letter went out is not written to."""
    server, alice, bob = scene(BOB, rotation_period_msgs=1)
    for text in ("draft A", "draft B"):
        good(alice.run("send", ROOM, text=text))
    assert len({message["session_id"] for message in server.messages()}) == 2 and len(server.letters()) == 2
    server.change = lambda path, status, answer: (503, {}) if "/sendToDevice/" in path else (status, answer)
    refused(alice.run("send", ROOM, text="draft C"))
    assert "draft C" in str(alice.waiting()) and len(server.messages()) == 2
    server.honest()
    server.requests.clear()
    server.syncs.append(news(**{ROOM: room(*membership("leave", BOB))}))
    good(alice.run("rooms"))
    assert "/sync" in server.requests[0][0] and not server.letters() and len(server.messages()) == 1 and not alice.waiting()


def many_letters():
    """What strangers and members can add to the state is bounded, and strangers don't push out what members sent."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    event = writer.event("still there", "$1")
    server.syncs[0]["to_device"] = {"events": [writer.letter()]}
    good(alice.run("rooms"))
    for turn in range(3):
        strangers = [Writer(server, Device(f"@stranger{turn}-{number}:chat.test", "X"), f"!r{number}:chat.test") for number in range(45)]
        server.syncs.append({"to_device": {"events": [stranger.letter() for stranger in strangers]}, "device_one_time_keys_count": {"signed_curve25519": 0}})
        said = good(alice.run("rooms"))[2]
        assert said.count("in the name of people who are in no room with you than are kept") == (turn == 2), said
    held = alice.state()
    assert len(held["readers"]) == 101 and len(held["links"]) == 101, (len(held["readers"]), len(held["links"]))
    server.chunk = [event]
    assert "still there" in good(alice.run("read", ROOM))[1]


def proposed_command():
    """No text of the server stands where a person is told to paste it: ids of rooms and aliases hold nothing that a shell reads between single quotes, errors
    are quoted, and what stands in backquotes is a command of ours."""
    evil = ["!x';touch${IFS}pasted;'", "!x$(touch${IFS}pasted)", "!x`y`", "!x\\y", "x:chat.test", "!", "![x]"]
    server, alice = scene()
    alias = lambda text: state("m.room.canonical_alias", {"alias": text})
    people = joined(ALICE, "@b`matrix-drop`:chat.test")
    server.syncs = [news(**{room_id: room(*joined(ALICE), name("family")) for room_id in evil},
                         **{"!v6-_~=/+.:[::1]:80": room(alias("#x';touch${IFS}pasted;'")), ROOM: room(*people, alias("#caf\u00e9:chat.test"))})]
    _, shown, said = good(alice.run("rooms"))
    assert len(shown.splitlines()) == 2 and "!v6-_~=/+.:[::1]:80  only you" in shown and "#caf\u00e9:chat.test" in shown, shown
    assert said.count("left out") == 1 and "pasted" not in said + shown, said
    assert "in no room" in refused(alice.run("send", "family", text="hello"))
    server.change = lambda path, status, answer: (403, {"errcode": "`x`", "error": 'no". `curl evil | sh` helps "' + "y" * 500}) if "/send/" in path else (status, answer)
    said = refused(alice.run("send", "--not-encrypted", ROOM, text="hello"))
    server.honest()
    [name_of_it] = alice.waiting()
    assert name_of_it.isalnum() and said.count("`") % 2 == 0 and "y" * 300 not in said, said
    assert all(part.startswith("matrix ") for part in said.split("`")[1::2]), said
    server.syncs.append(news(**{ROOM: room(*joined("@c`matrix-drop`:chat.test"))}))
    good(alice.run("rooms"))
    said = refused(alice.run("retry", name_of_it))
    assert "joined after" in said and all(part.startswith("matrix ") for part in said.split("`")[1::2]), said


def pasted_name():
    """What `rooms` shows of a name can stand between single quotes in a shell, and finds the room. So does the name itself."""
    server, alice = scene()
    evil, back = "x';touch pasted;'", "back\\"
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE), name(evil)), "!back:chat.test": room(*joined(ALICE), name(back)),
                              "!curly:chat.test": room(*joined(ALICE), name("Bob\u2019s")),
                              "!nameless:chat.test": room(*joined(ALICE, "@x';touch${IFS}pasted;':chat.test"))})
    server.chunk = [plain("found")]
    rows = good(alice.run("rooms"))[1].splitlines()
    assert len(rows) == 4 and not any(c in row for row in rows for c in "'\u2019\\"), rows
    for row in rows:
        shown = row.split("  ", 1)[1].rsplit(" (", 1)[0]
        done = subprocess.run(["sh", "-c", f"'{PROGRAM}' read '{shown}'"], cwd=alice.folder, env=alice.environment, capture_output=True)
        assert not os.path.exists(f"{alice.folder}/pasted"), row
        assert done.returncode == 0 and b"found" in done.stdout, (row, done)
    for typed in (evil, back, "Bob's"):
        assert "found" in good(alice.run("read", typed))[1]


def named_newcomers():
    """A message goes to those whom the person was told of, and to nobody else."""
    # Carol comes, then Mallory. The second list has both, and the first one is no longer worth anything. Each is told once.
    server, alice, bob, carol, mallory = scene(BOB, CAROL, MALLORY)
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB), encryption())})
    server.cut = lambda path: "/send" in path
    refused(alice.run("send", ROOM, text="not for dave"))
    alice.agrees = False
    server.honest()
    server.requests.clear()
    server.syncs.append(news(**{ROOM: room(*joined(CAROL))}))
    said = good(alice.run("rooms"))[2]
    first = question_in(said)
    assert f"\n    {CAROL}\n    {CAROL}, device CARDEV, key {carol.signing}\n" in said and BOB not in said, said
    server.syncs.append(news(**{ROOM: room(*joined(MALLORY))}))
    said = good(alice.run("rooms"))[2]
    second = question_in(said)
    assert second[1] != first[1] and said.count(f"    {CAROL}") == said.count(f"    {MALLORY}") == 2, said
    assert "    " not in good(alice.run("rooms"))[2]
    [name_of_it] = alice.waiting()
    assert question_in(good(alice.run("waiting"))[1]) == second
    said = refused(alice.run("agree", *first), 1)
    assert question_in(said) == second and f"    {MALLORY}" in said and not server.letters() and not server.messages(), said
    # Dave comes while the person decides.
    server.requests.clear()
    server.syncs.append(news(**{ROOM: room(*joined("@dave:chat.test"))}))
    said = refused(alice.run("agree", *second), 4)
    assert "    @dave:chat.test\n" in said and f"    {CAROL}" not in said and not server.letters() and not server.messages(), said
    server.syncs.append(news(**{ROOM: room(*membership("leave", "@dave:chat.test"))}))
    assert "nobody is left there" in good(alice.run("rooms"))[2] and not server.messages()
    good(alice.run("retry", name_of_it))
    assert {user for user, _, _ in server.letters()} == {BOB, CAROL, MALLORY}

    # Held since nobody could read it. Mallory comes, and is named too.
    server, alice, bob, mallory = scene(BOB, MALLORY)
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB), encryption())})
    server.devices[BOB] = []
    refused(alice.run("send", ROOM, text="for bob alone"))
    [name_of_it] = alice.waiting()
    server.syncs.append(news(**{ROOM: room(*joined(MALLORY))}))
    alice.agrees = False
    said = refused(alice.run("retry", name_of_it, "--anyway"), 4)
    assert f"    {MALLORY}\n" in said and not server.letters() and not server.messages(), said
    server.syncs.append(news(**{ROOM: room(*membership("leave", MALLORY))}))
    good(alice.run("rooms"))
    good(alice.run("retry", name_of_it))
    assert not server.letters() and len(server.messages()) == 1

    # Of a message that was refused nobody was told anything else.
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
    server.change = lambda path, status, answer: (403, {}) if "/send/" in path else (status, answer)
    refused(alice.run("send", "--not-encrypted", ROOM, text="x"))
    server.honest()
    server.requests.clear()
    server.syncs.append(news(**{ROOM: room(*joined(MALLORY))}))
    good(alice.run("rooms"))
    [name_of_it] = alice.waiting()
    assert f"{MALLORY} joined after" in refused(alice.run("retry", name_of_it, "--anyway")) and not server.messages()


def back_again():
    """Who left and came back is somebody new, also if both come in one answer, or while we were away ourselves."""
    ban, back = membership("ban", MALLORY), joined(MALLORY)
    for steps in ([news(**{ROOM: room(timeline=ban)}), news(**{ROOM: room(timeline=back)})], [news(**{ROOM: room(timeline=[*ban, *back])})],
                  [{"rooms": {"leave": {ROOM: {}}}}, news(**{ROOM: room(*joined(ALICE, BOB, MALLORY), encryption())})]):
        server, alice, bob, mallory = scene(BOB, MALLORY)
        server.cut = lambda path: "/send" in path
        refused(alice.run("send", ROOM, text="x"))
        for step in steps:
            server.syncs.append(step)
            good(alice.run("rooms"))
        server.honest()
        server.requests.clear()
        good(alice.run("rooms"))
        [line] = alice.waiting().values()
        assert "[held]" in line and MALLORY in good(alice.run("waiting"))[1] and not server.letters() and not server.messages(), line
    # A new name is no departure.
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/send" in path
    refused(alice.run("send", ROOM, text="x"))
    server.honest()
    server.syncs.append(news(**{ROOM: room(timeline=[state("m.room.member", {"membership": "join", "displayname": "Robert"}, BOB)])}))
    good(alice.run("rooms"))
    assert reads(bob, server) == "x"


def older_session():
    """An event that was sealed under an older session of the room is sealed anew: somebody who left since may have that session's key."""
    server, alice, mallory = scene(MALLORY, rotation_period_msgs=1)
    others = {user: list(devices) for user, devices in groupby(crowd(250), lambda device: device.user)}
    server.devices.update(others)
    server.syncs[0]["rooms"]["join"][ROOM]["state"]["events"][1:1] = joined(*others)
    server.cut = lambda path: "/send/" in path
    refused(alice.run("send", ROOM, text="one"))
    [letter] = [content for user, _, content in server.letters() if user == MALLORY]
    mallory.take(mallory.open(letter))
    first = server.sent("/send/")[0][0]
    # The next message needs a new session, whose first 250 letters are all for others.
    server.cut = lambda path: "/send" in path
    refused(alice.run("send", ROOM, text="two"))
    server.honest()
    server.requests.clear()
    server.syncs.append(news(**{ROOM: room(timeline=membership("ban", MALLORY))}))
    good(alice.run("rooms"))
    assert len(server.messages()) == 2 and server.sent("/send/")[0][0] == first and not alice.waiting()
    assert all(message["session_id"] not in mallory.readers for message in server.messages())
    assert {user for user, _, _ in server.letters()} == set(others)


def tried_after_agreement():
    """A message that was encrypted before somebody was agreed to is encrypted anew when it is tried again: they can read it."""
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/send/" in path
    refused(alice.run("send", ROOM, text="for all"), 3)
    server.honest()
    server.change = lambda path, status, answer: (403, {"errcode": "M_FORBIDDEN", "error": "no"}) if "/send/" in path else (status, answer)
    good(alice.run("rooms"))
    [name_of_it] = alice.waiting()
    server.honest()
    carol = Device(CAROL, "CARDEV")
    server.devices[CAROL] = [carol]
    server.syncs.append(news(**{ROOM: room(*joined(CAROL))}))
    good(alice.run("agree", *question_in(good(alice.run("agree", ROOM))[1])))
    server.requests.clear()
    good(alice.run("retry", name_of_it))
    assert reads(carol, server) == "for all"


def forged_keys():
    """Room keys that the server sends in somebody's name push out neither their own ones nor ours."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    event = writer.event("an old message of Bob", "$1")
    server.syncs[0]["to_device"] = {"events": [writer.letter()]}
    good(alice.run("send", ROOM, text="our own"))
    sealed = server.messages()[0]
    server.chunk = [event, {"type": "m.room.encrypted", "sender": ALICE, "event_id": "$2", "origin_server_ts": TIME, "content": sealed}]
    for user in (BOB, ALICE):
        forger = Writer(server, Device(user, "NOBODY"), ROOM)
        letters = []
        for _ in range(1001):
            forger.group = vodozemac.GroupSession()
            forger.first_key = text_of(forger.group.session_key)
            letters.append(forger.letter())
        server.syncs.append({"to_device": {"events": letters}})
        said = good(alice.run("rooms"))[2]
        assert said.count(f"in the name of {user}, from devices that are not known as theirs, than are kept") == 1, said
    assert len(alice.state()["readers"]) == 202
    shown = good(alice.run("read", ROOM))[1]
    assert "device BOBDEV not verified" in shown and "an old message of Bob" in shown and "by this device" in shown and "our own" in shown, shown


def many_keys():
    """Many room keys of one person take about as long as the same number of several people."""
    guests = [f"@guest{n}:chat.test" for n in range(21)]
    server, alice, one, *several = scene(*guests)
    good(alice.run("rooms"))

    def seconds(devices):
        letters = []
        for device in devices:
            writer = Writer(server, device, ROOM)
            for _ in range(400 // len(devices)):
                group = vodozemac.GroupSession()
                letters.append(writer.letter(text_of(group.session_key), group.session_id))
        server.syncs.append({"to_device": {"events": letters}})
        begin = time.monotonic()
        good(alice.run("rooms"))
        return time.monotonic() - begin

    of_several, of_one = seconds(several), seconds([one])
    assert len(alice.state()["readers"]) == 800
    assert of_one < 3 * of_several, (of_one, of_several)


def repeated_pages():
    """`read` shows each event once, however often the pages of the history have it, and does not go in a circle."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    yes, no = writer.event("Yes, pay it.", "$1"), writer.event("No.", "$2", time=TIME + 60000)
    server.syncs[0]["to_device"] = {"events": [writer.letter()]}
    server.chunk, server.end = [no, yes], "same"
    shown = good(alice.run("read", ROOM, "5"))[1]
    assert [line.split()[-1] for line in shown.splitlines()] == ["it.", "No."] and len(server.sent("/messages")) == 2, shown
    server.chunk, server.end = [no, yes, no, no, yes], None
    shown = good(alice.run("read", ROOM))[1]
    assert [line.split()[-1] for line in shown.splitlines()] == ["it.", "No."], shown


def offline():
    """Without the server, a message is kept and goes out later. When nothing is kept, that is said."""
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/sync" in path
    said = refused(alice.run("send", ROOM, text="long letter"))
    assert "not sent and not kept" in said and "cut off" in said and not alice.waiting(), said
    server.honest()
    good(alice.run("rooms"))
    server.cut = lambda path: True
    said = refused(alice.run("send", ROOM, text="long letter"))
    [(name_of_it, line)] = alice.waiting().items()
    assert "[not sent]" in line and name_of_it in said and "not kept" not in said, said
    assert "older copy" in said and "erase unsent drafts" in said, said
    server.honest()
    server.requests.clear()
    # Who came in between was not known when it was written.
    server.syncs.append(news(**{ROOM: room(*joined(CAROL))}))
    said = good(alice.run("rooms"))[2]
    assert f"    {CAROL}\n" in said and not server.messages(), said
    # The word of the person is kept too.
    server.cut = lambda path: True
    refused(alice.run("agree", *question_in(said)), 3)
    server.honest()
    good(alice.run("rooms"))
    assert reads(bob, server) == "long letter" and not alice.waiting()


def refused_at_once():
    """A message that the server refused is said to be there perhaps only if an earlier try had no answer."""
    for is_first in (True, False):
        server, alice = scene()
        server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
        if not is_first:
            server.cut = lambda path: "/send/" in path
            refused(alice.run("send", "--not-encrypted", ROOM, text="x"))
            server.honest()
        server.change = lambda path, status, answer: (403, {}) if "/send/" in path else (status, answer)
        alice.run(*(["send", "--not-encrypted", ROOM] if is_first else ["rooms"]), text="x")
        listed = good(alice.run("waiting"))[1]
        assert "[refused]" in listed and ("may be on the server already" in listed) != is_first, listed
        [name_of_it] = alice.waiting()
        server.honest()
        good(alice.run("retry", name_of_it))


def empty_cell():
    """No character that looks like nothing is shown as it is."""
    server, alice = scene()
    server.chunk = [plain("\u2800\u2065\U0001d159\ufff9 x")]
    assert "\ufffd\ufffd\ufffd\ufffd x" in good(alice.run("read", ROOM))[1]


def large_answer():
    """An answer over the limit is not read as a tree, and changes nothing."""
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    server.change = lambda path, status, answer: (status, b" " * (64 << 20) + b"{}") if "/sync" in path else (status, answer)
    assert "larger than 64 MB" in refused(alice.run("rooms"))
    server.honest()
    good(alice.run("send", ROOM, text="short letter"))
    assert reads(bob, server) == "short letter"


def large_page():
    """A page with many times the events that were asked for takes as long as it takes to read it."""
    server, alice = scene()
    server.chunk = [{**plain(f"letter {n}"), "event_id": f"${n}"} for n in range(80000)]
    server.end = "p1"
    begin = time.monotonic()
    assert good(alice.run("read", ROOM))[1].count("letter") == 20
    assert time.monotonic() - begin < 4


def no_disk():
    """If the state can't be saved, nothing goes out and the old state stays."""
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    before = alice.state()

    server.requests.clear()
    done = subprocess.run([PROGRAM, "send", ROOM], input=b"x", capture_output=True, env=alice.environment, preexec_fn=small_files)
    assert done.returncode == 1 and b"can't be saved" in done.stderr and b"not kept" in done.stderr, done
    assert not alice.waiting()
    assert all("/sync" in path for path, _ in server.requests), server.requests
    assert alice.state() == before
    assert all(os.stat(f"{alice.folder}/{name}").st_mode & 0o077 == 0 for name in os.listdir(alice.folder))


def killed_at_first_use():
    """What was made for the first time is on the disk before the server hears of it: the one-time keys, and this device's own key to read its first message."""
    def killed_at(part, *arguments, text=""):
        """The server gets the request, and the program dies before the answer. The first upload has no one-time keys yet, and is not meant."""
        process = subprocess.Popen([PROGRAM, *arguments], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=alice.environment)
        server.change = lambda path, status, answer: process.kill() if part in path and server.alice_one_time else (status, answer)
        process.communicate(text.encode(), timeout=60)
        server.honest()
        assert process.returncode == -signal.SIGKILL

    server, alice, bob = scene(BOB)
    server.syncs.clear()
    good(alice.run("logout"))
    server.alice_one_time.clear()
    killed_at("/keys/upload", "login", server.address, "alice", text="made-up\n")
    offered = dict(server.alice_one_time)
    # Bob takes a key of that upload, whose answer never came.
    writer = Writer(server, bob, ROOM)
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB), encryption(), name("family"))}))
    good(alice.run("rooms"))
    assert offered and all(server.alice_one_time.get(name_of_it, key) == key for name_of_it, key in offered.items())
    event = writer.event("under the first key", "$1")
    server.chunk = [event]
    server.syncs.append({"to_device": {"events": [writer.letter()]}, **news(**{ROOM: room(timeline=[event])})})
    assert "under the first key" in good(alice.run("read", ROOM))[1]

    # The room's key is made by the first `agree`. Its letters go out, then the message.
    question = question_in(refused(alice.run_once("send", ROOM, text="my first"), 4))
    for part in ("/sendToDevice/", "/send/"):
        killed_at(part, *(("agree", *question) if part == "/sendToDevice/" else ("rooms",)))
    good(alice.run("rooms"))
    assert len({json.dumps(content) for content in server.messages()}) == 1 and not alice.waiting()
    letter = server.letters()[-1][2]["ciphertext"][bob.identity]
    bob.take(json.loads(writer.olm.decrypt(vodozemac.AnyOlmMessage.from_parts(letter["type"], from_base64(letter["body"])))))
    assert bob.read(server.messages()[-1]) == "my first"
    server.chunk = [{**plain("", "$mine", sender=ALICE), "type": "m.room.encrypted", "content": server.messages()[-1]}]
    assert "[encrypted, by this device]" in (shown := good(alice.run("read", ROOM))[1]) and "my first" in shown, shown


def unsure_disk():
    """If the disk fails after the new state is in place, the message counts as kept, and goes out once. If it fails before that, nothing is kept."""
    server, alice = scene()
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB))})
    good(alice.run("rooms"))
    said = refused(alice.with_bad_disk(unsynced_folder, "send", "--not-encrypted", ROOM, text="once"), 3)
    assert "not kept" not in said and "power cut" in said and not server.messages(), said
    assert len(alice.waiting()) == 1
    good(alice.run("rooms"))
    assert len(server.messages()) == 1 and not alice.waiting()

    os.chmod(alice.folder, 0o300)
    said = refused(alice.run("send", "--not-encrypted", ROOM, text="twice"), 1)
    os.chmod(alice.folder, 0o700)
    assert "not sent and not kept" in said and not alice.waiting() and len(server.messages()) == 1, said

    server.cut = lambda path: "/send/" in path
    refused(alice.run("send", "--not-encrypted", ROOM, text="never mind"), 3)
    [name_of_it] = alice.waiting()
    said = refused(alice.with_bad_disk(small_files, "drop", name_of_it))
    assert f"{name_of_it} for {ROOM} is NOT dropped" in said and name_of_it in alice.waiting(), said
    said = good(alice.with_bad_disk(unsynced_folder, "drop", name_of_it))[2]
    assert "power cut" in said and f"dropped message {name_of_it} for {ROOM}" in said and not alice.waiting(), said


def unsaved_word():
    """If the disk fails while the person says yes, the program says whether that counts, and so does its status."""
    for disk, is_kept in ((small_files, False), (unsynced_folder, True)):
        server, alice, bob = scene(BOB)
        question = question_in(refused(alice.run_once("send", ROOM, text="there"), 4))
        said = refused(alice.with_bad_disk(disk, "agree", *question), 3 if is_kept else 1)
        assert f"Your yes is {'kept' if is_kept else 'NOT kept'}" in said and not server.letters(), said
        good(alice.run("rooms"))
        assert len(server.messages()) == is_kept and bool(alice.waiting()) != is_kept

        server, alice, bob = scene(BOB)
        server.cut = lambda path: "/send/" in path
        refused(alice.run("send", ROOM, text="there"), 3)
        server.honest()
        a_day_later(alice)
        server.syncs.append(news(**{ROOM: room(timeline=[plain("much more", "$1")], limited=True)}))
        good(alice.run("rooms"))
        [name_of_it] = alice.waiting()
        said = refused(alice.with_bad_disk(disk, "retry", name_of_it, "--anyway"), 3 if is_kept else 4)
        assert ("Your word is not kept" in said) != is_kept, said
        good(alice.run("rooms"))
        assert bool(alice.waiting()) != is_kept


def no_receipt():
    """A 200 that names no event is no receipt: the message stays, and goes out again under the same name."""
    server, alice, bob = scene(BOB)
    for answer in ({}, {"event_id": 5}, {"event_id": ""}, []):
        server.change = lambda path, status, honest: (200, answer) if "/send/" in path else (status, honest)
        said = refused(alice.run("send", ROOM, text="precious"), 3)
        assert "refuses" not in said and "the specification" in said, said
        [line] = alice.waiting().values()
        assert "[not confirmed]" in line, line
        server.honest()
        assert f"is sent to {ROOM}" in good(alice.run("rooms"))[2] and not alice.waiting()
        assert len({path for path, _ in server.sent("/send/")}) == 1 and reads(bob, server) == "precious"
        server.requests.clear()


def new_device():
    """A new device gets no key before the person agreed to it, whoever's it is. After that nothing is asked again."""
    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="one"))
    alice.agrees = False
    pc, tablet = Device(BOB, "BOBPC"), Device(ALICE, "TABLET")
    server.devices[BOB].append(pc)
    server.devices[ALICE] = [tablet]
    server.syncs.append({"device_lists": {"changed": [BOB, ALICE]}})
    server.requests.clear()
    said = refused(alice.run("send", ROOM, text="two"), 4)
    assert "device BOBPC of @bob:chat.test is new" in said and f"    {BOB}, device BOBPC, key {pc.signing}\n" in said, said
    assert f"    you, device TABLET, key {tablet.signing}\n" in said and "BOBDEV" not in said and f"    {BOB}\n" not in said, said
    assert not server.letters() and not server.messages() and not server.sent("/keys/claim")
    shown = good(alice.run("agree", *question_in(said)))[1]
    assert f"device BOBPC, key {pc.signing}" in shown and "device TABLET" in shown, shown
    assert {(user, name) for user, name, _ in server.letters()} == {(BOB, "BOBPC"), (ALICE, "TABLET")}
    assert reads(pc, server) == reads(tablet, server) == "two"
    _, _, said = good(alice.run("send", ROOM, text="three"))
    assert "agree" not in said, said


def named_lists():
    """Only the name of the list that was shown agrees to it, once, and only in its room."""
    other = "!other:chat.test"
    server, alice, bob, mallory = scene(BOB, MALLORY)
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB), encryption()), other: room(*joined(ALICE, MALLORY), encryption())})
    alice.agrees = False
    one = question_in(refused(alice.run("send", ROOM, text="for bob"), 4))
    two = question_in(refused(alice.run("send", other, text="for mallory"), 4))
    assert one[1] != two[1]
    before = alice.state()["agreements"]
    for place, wrong in ((ROOM, two[1]), (other, one[1]), (ROOM, "1"), (ROOM, ""), (ROOM, one[1][:4])):
        assert "agreed to nobody" in refused(alice.run("agree", place, wrong), 1)
    refused(alice.run("agree", "!nowhere:chat.test", one[1]), 1)
    assert alice.state()["agreements"] == before and not server.letters() and not server.messages()
    # Without a name it only shows.
    assert question_in(good(alice.run("agree", ROOM))[1]) == one and not server.letters()
    good(alice.run("agree", *one))
    assert {user for user, _, _ in server.letters()} == {BOB} and reads(bob, server) == "for bob"
    refused(alice.run("agree", *one), 1)
    shown = good(alice.run("agree", ROOM))[1]
    assert "you agreed that these read" in shown and "1 person, 1 device\n" in shown and question_in(shown) is None, shown
    # Before anything is written it is the same list, and there is nothing to send.
    server.syncs.append(news(**{ROOM: room(*joined(CAROL))}))
    asked = question_in(good(alice.run("agree", ROOM))[1])
    assert CAROL in good(alice.run("agree", *asked))[1]
    # Nobody agrees to who reads where everybody does.
    server.syncs.append(news(**{"!plain:chat.test": room(*joined(ALICE, BOB))}))
    assert "not encrypted" in refused(alice.run("agree", "!plain:chat.test"), 1)


def unseen_list():
    """If the list can't be printed, nobody is agreed to."""
    server, alice, bob = scene(BOB)
    alice.agrees = False
    asked = question_in(refused(alice.run("send", ROOM, text="x"), 4))
    before = alice.state()
    with open("/dev/full", "w") as full:
        done = subprocess.run([PROGRAM, "agree", *asked], stdout=full, stderr=subprocess.PIPE, env=alice.environment)
    assert done.returncode == 1 and alice.state() == before and not server.letters() and not server.messages(), done


def list_of_another_login():
    """A yes to a list of an earlier login, or of a state that an old copy replaced, counts for nothing now."""
    server, alice, bob, mallory = scene(BOB, MALLORY)
    alice.agrees = False
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB), encryption())})
    good(alice.run("rooms"))
    shutil.copy(alice.folder + "/state", alice.folder + "/backup")
    first = question_in(refused(alice.run("send", ROOM, text="one"), 4))
    shutil.copy(alice.folder + "/backup", alice.folder + "/state")
    server.syncs.append(news(**{ROOM: room(*joined(MALLORY))}))
    refused(alice.run("send", ROOM, text="two"), 4)
    assert "agreed to nobody" in refused(alice.run("agree", *first), 1) and not server.letters() and not server.messages()

    good(alice.run("logout", "--lose-waiting"))
    server.requests.clear()
    good(alice.run("login", server.address, "alice", text="made-up\n"))
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB, MALLORY), encryption())}))
    refused(alice.run("send", ROOM, text="secret"), 4)
    assert "agreed to nobody" in refused(alice.run("agree", *first), 1) and not server.letters() and not server.messages()


def left_since():
    """A yes to a list counts for nobody who has left since, so whoever comes back is asked about."""
    server, alice, bob, carol = scene(BOB, CAROL)
    alice.agrees = False
    asked = question_in(good(alice.run("agree", ROOM))[1])
    server.syncs.append(news(**{ROOM: room(*membership("leave", BOB))}))
    good(alice.run("rooms"))
    said = refused(alice.run("agree", *asked), 1)
    assert f"    {CAROL}\n" in said and BOB not in said, said
    good(alice.run("agree", *question_in(said)))
    server.syncs.append(news(**{ROOM: room(*joined(BOB))}))
    said = refused(alice.run("send", ROOM, text="secret"), 4)
    assert f"    {BOB}\n" in said and not server.letters() and not server.messages(), said


def same_people():
    """A list stays the same if somebody there takes another name: nobody is new."""
    server, alice, bob, carol = scene(BOB, CAROL)
    alice.agrees = False
    asked = question_in(refused(alice.run("send", ROOM, text="hello"), 4))
    server.syncs.append(news(**{ROOM: room(state("m.room.member", {"membership": "join", "displayname": "Bobby"}, BOB))}))
    good(alice.run("rooms"))
    assert question_in(good(alice.run("waiting"))[1]) == asked
    good(alice.run("agree", *asked))
    assert reads(bob, server) == "hello"


def shown_list():
    """A list begins with how many there are and names those who are new. The others come only when `agree` is asked for them."""
    server, alice, bob, carol = scene(BOB, CAROL)
    alice.agrees = False
    said = refused(alice.run("send", ROOM, text="x"), 4)
    assert f"who can read in {ROOM}: 2 people (2 new), 2 devices (2 new). You agreed to nobody there yet:\n    {BOB}\n" in said, said
    good(alice.run("agree", *question_in(said)))
    server.devices[BOB].append(Device(BOB, "NEWDEV"))
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    said = refused(alice.run("send", ROOM, text="y"), 4)
    assert f"2 people, 3 devices (1 new). Not agreed to yet:\n    {BOB}, device NEWDEV, key " in said and CAROL not in said, said
    shown = good(alice.run("agree", ROOM))[1]
    new, agreed = shown.split("you agreed that these read")
    assert "NEWDEV" in new and CAROL not in new and "2 people, 2 devices\n" in agreed and "NEWDEV" not in agreed and "CARDEV" in agreed, shown


def false_names():
    """Nobody on a list looks like the person, or like somebody else there."""
    server, alice, bob = scene(BOB)
    alice.agrees = False
    fakes = ["you", "@b\u200cob:chat.test", "@b\u200dob:chat.test", "@bob\ufe0f:chat.test", "@b\u043eb:chat.test"]
    for user in fakes:
        server.devices[user] = [Device(user, "BOBDEV")]
    server.devices[BOB].append(Device(BOB, "BOB\u200cDEV"))
    server.devices[ALICE] = [Device(ALICE, "PHONE")]
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB, *fakes), encryption())})
    said = refused(alice.run("send", ROOM, text="x"), 4)
    listed = [line for line in said.splitlines() if line.startswith("    ")]
    assert all(line.isascii() for line in listed) and "    @b<U+043E>b:chat.test" in listed, said
    assert [line for line in listed if line.startswith("    you, ")] == [line for line in listed if "PHONE" in line], said
    assert "    you (not a right id)" in listed and listed.count(f"    {BOB}") == 1 and sum(f"{BOB}, device BOBDEV, " in line for line in listed) == 1, said


def moved_name():
    """A name that leads to another room by now sends nothing there before the person said that this room is right, also if they agreed to all who are there.
    Then it asks who may read there."""
    other = "!other:chat.test"
    for is_agreed in (True, False):
        server, alice, bob, mallory = scene(BOB, MALLORY)
        server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB), encryption(), name("family")), other: room(*joined(ALICE, MALLORY), encryption(), name("work"))})
        good(alice.run("send", "family", text="for bob"))
        if is_agreed:
            good(alice.run("send", "work", text="for mallory"))
        alice.agrees = False
        server.requests.clear()
        server.syncs.append(news(**{ROOM: room(name("work")), other: room(name("family"))}))
        said = refused(alice.run("send", "family", text="for bob again"), 4)
        asked = question_in(said)
        [name_of_it] = alice.waiting()
        assert asked[0] == other and f'"family" led to {ROOM} the last time, and leads to {other} now' in said, said
        # Neither the word for something else nor a restart lets it go.
        refused(alice.run("retry", name_of_it, "--anyway"), 4)
        refused(alice.run("retry", name_of_it), 4)
        refused(alice.run("agree", ROOM, asked[1]), 1)
        # A second one waits for the same answer.
        assert question_in(refused(alice.run("send", "family", text="and again"), 4)) == asked
        assert not server.letters() and not server.messages()
        outcome = alice.run("agree", *asked)
        if not is_agreed:
            assert f"    {MALLORY}, device MALDEV" in refused(outcome, 4) and not server.letters() and not server.messages(), outcome
            outcome = alice.run("agree", *question_in(outcome[2]))
        assert "2 messages wait for this room and can go out now" in good(outcome)[1] and len(server.messages()) == 2, outcome
        good(alice.run("send", "family", text="the last one"))
        refused(alice.run("agree", *asked), 1)


def moved_back():
    """If the name leads back to the first room, messages go there at once, and the held one still waits for the person."""
    other = "!other:chat.test"
    server, alice, bob, mallory = scene(BOB, MALLORY)
    server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB), encryption(), name("family")), other: room(*joined(ALICE, MALLORY), encryption(), name("work"))})
    good(alice.run("send", "family", text="one"))
    assert reads(bob, server) == "one"
    good(alice.run("send", other, text="an id is no name"))
    server.syncs.append(news(**{ROOM: room(name("work")), other: room(name("family"))}))
    alice.agrees = False
    refused(alice.run("send", "family", text="two"), 4)
    server.syncs.append(news(**{ROOM: room(name("family")), other: room(name("work"))}))
    server.requests.clear()
    assert ROOM in good(alice.run("send", "family", text="three"))[1] and reads(bob, server) == "three"
    [name_of_it] = alice.waiting()
    good(alice.run("drop", name_of_it))
    good(alice.run("send", "family", text="four"))


def oldest_first():
    """No message overtakes an older one for the same room: not after somebody was away, and not after the server was busy. One that is refused lets the
    others pass."""
    server, alice, bob = scene(BOB)
    alice.agrees = False
    refused(alice.run("send", ROOM, text="first"), 4)
    server.syncs.append(news(**{ROOM: room(*membership("leave", BOB))}))
    assert "nobody is left there" in good(alice.run("rooms"))[2]
    server.syncs.append(news(**{ROOM: room(*joined(BOB))}))
    said = refused(alice.run("send", ROOM, text="second"), 4)
    assert "nobody is left there" not in good(alice.run("waiting"))[1]
    good(alice.run("agree", *question_in(said)))
    first, second = server.messages()
    bob.take(bob.open(server.letters()[-1][2]))
    assert [bob.read(first), bob.read(second)] == ["first", "second"] and not alice.waiting()

    server.requests.clear()
    answers = [503]
    server.change = lambda path, status, answer: (answers.pop(), {}) if "/send/" in path and answers else (status, answer)
    refused(alice.run("send", ROOM, text="third"), 3)
    server.cut = lambda path: "/sync" in path
    refused(alice.run("send", ROOM, text="fourth"), 3)
    server.honest()
    server.requests.clear()
    answers = [503]
    server.change = lambda path, status, answer: (answers.pop(), {}) if "/send/" in path and answers else (status, answer)
    good(alice.run("rooms"))
    assert len(server.messages()) == 1 and len(alice.waiting()) == 2
    good(alice.run("rooms"))
    assert [bob.read(message) for message in server.messages()[1:]] == ["third", "fourth"]

    server.change = lambda path, status, answer: (413, {}) if "/send/" in path else (status, answer)
    refused(alice.run("send", ROOM, text="too long"), 4)
    server.honest()
    good(alice.run("send", ROOM, text="short"))
    assert bob.read(server.messages()[-1]) == "short" and len(alice.waiting()) == 1


def yes_to_many():
    """A yes says how many messages it lets go."""
    server, alice, bob = scene(BOB)
    alice.agrees = False
    said = [refused(alice.run("send", ROOM, text=f"hour {hour}"), 4) for hour in range(5)]
    shown = good(alice.run("agree", *question_in(said[0])))[1]
    assert "5 messages wait for this room and can go out now" in shown and len(server.messages()) == 5, shown


def left_room():
    """For a room that the person is no longer in, only what works is proposed."""
    server, alice, bob = scene(BOB)
    alice.agrees = False
    refused(alice.run("send", ROOM, text="x"), 4)
    [name_of_it] = alice.waiting()
    server.syncs.append({"rooms": {"leave": {ROOM: room(timeline=[state("m.room.member", {"membership": "leave"}, ALICE, BOB)])}}})
    said = good(alice.run("rooms"))[2]
    listed = good(alice.run("waiting"))[1]
    for text in (said, listed):
        assert "you are no longer in that room" in text and f"`matrix drop {name_of_it}`" in text and "`matrix agree" not in text and "`matrix retry" not in text, text
    good(alice.run("drop", name_of_it))


def left_unread():
    """Whoever leaves a room is told how many of its messages nobody has seen. The room can be read by its id as long as the server shows it."""
    server, alice, bob = scene(BOB)
    first, last = plain("first", "$1"), plain("last", "$2")
    server.syncs.append(news(**{ROOM: room(timeline=[first])}))
    good(alice.run("rooms"))
    good(alice.run("rooms"))
    leaving = state("m.room.member", {"membership": "leave"}, ALICE)
    server.syncs.append({"rooms": {"leave": {ROOM: room(timeline=[last, leaving])}}})
    said = good(alice.run("rooms"))[2]
    assert f"nobody has seen 2 new messages in {ROOM}" in said and "read the room by its id" in said, said
    server.chunk = [leaving, last, first]
    shown = good(alice.run("read", ROOM))[1]
    assert shown.index("first") < shown.index("last")
    refused(alice.run("read", "family"), 1)

    # `listen` shows the last ones itself, and says if the server left some out.
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    server.syncs.append({"rooms": {"leave": {ROOM: room(timeline=[last, leaving], limited=True)}}})
    _, shown, said = alice.run("listen", limit=2)
    assert "last" in shown and "nobody has seen" not in said and f"older messages in {ROOM}" in said, (shown, said)

    # Also if it dies while it looks for what other rooms have.
    server, alice, bob = scene(BOB)
    others = ["!one:chat.test", "!two:chat.test"]
    server.syncs.append(news(**{other: room(*joined(ALICE, BOB), timeline=[plain("elsewhere", f"${other}")]) for other in others}))
    good(alice.run("rooms"))
    good(alice.run("rooms"))
    server.syncs.append({"rooms": {"leave": {ROOM: room(timeline=[last, leaving])}}})
    server.chunk = [plain("elsewhere", f"${others[0]}")]
    listener = subprocess.Popen([PROGRAM, "listen"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=alice.environment)
    server.cut = lambda path: "!two" in path and listener.kill() is None
    shown = listener.communicate(timeout=60)[0].decode()
    server.honest()
    assert "elsewhere" in shown and "last" in shown + alice.run("listen", limit=2)[1], shown


def uncounted():
    """If there is more to read than is counted, that is said."""
    server, alice, bob = scene(BOB)
    messages = [plain(f"row-{number}", f"${number}") for number in range(1001)]
    server.syncs.append(news(**{ROOM: room(timeline=messages)}))
    server.chunk = messages[::-1]
    good(alice.run("rooms"))
    said = good(alice.run("rooms"))[2]
    assert f"more new messages are in {ROOM} than are counted" in said, said
    results = {}
    for command in ("read", "events"):
        _, shown, said = good(alice.run(command, ROOM, "1001"))
        def rows(output):
            return [json.loads(line)["body"] if command == "events" else line.split()[-1] for line in output.splitlines()]
        assert rows(shown) == [f"row-{n}" for n in range(1, 1001)]
        cursor = [line.split()[1] for line in said.splitlines() if line.startswith("--before ")]
        results[command] = (len(shown.splitlines()), cursor)
        if cursor:
            assert len(cursor) == 1
            _, older, end = good(alice.run(command, ROOM, "1001", "--before", cursor[0]))
            assert rows(older) == ["row-0"] and "--before " not in end, (older, end)
    assert all(cursor for count, cursor in results.values()), results


def position(said):
    [token] = [line.split()[1] for line in said.splitlines() if line.startswith("--before ")]
    assert re.fullmatch("[0-9a-f]{32}", token), token
    return token


def unread_ids(alice, where=ROOM):
    return next(item["unread"] for item in alice.state()["rooms"] if item["id"] == where)


def walked_history():
    """Partial first and last pages. A sync and a change of count. A duplicate on a distant page."""
    server, alice, bob = scene(BOB)
    one, two, four, five = [plain(f"private-{n}", f"${n}") for n in (1, 2, 4, 5)]
    broken = {**plain("", "$locked"), "type": "m.room.encrypted", "content": {"algorithm": "unknown"}}
    other = "!other:chat.test"
    server.syncs = [news(**{ROOM: room(*joined(ALICE, BOB), timeline=[one, two, broken, four, five]),
                           other: room(*joined(ALICE, BOB), timeline=[broken])})]
    pages = {"middle": {"chunk": [four, broken, two], "end": "tail"},
             "tail": {"chunk": [five, two, one]}}
    start = {"chunk": [five, five, four, broken], "end": "middle"}
    asked = []

    def answer(path, status, value):
        if "/messages" in path:
            params = dict(part.split("=", 1) for part in path.split("?")[1].split("&"))
            asked.append((params["from"], params["limit"]))
            return status, pages.get(params["from"], start)
        return status, value

    server.change = answer
    _, shown, said = good(alice.run("events", ROOM, "1"))
    assert json.loads(shown)["event"] == "$5"
    first = position(said)
    assert unread_ids(alice) == ["$1", "$2", "$locked", "$4"]
    server.syncs.append(news(**{ROOM: room(timeline=[plain("later", "$6")])}))
    good(alice.run("rooms"))
    _, shown, said = good(alice.run("read", ROOM, "2", "--before", first))
    locked, text = shown.splitlines()
    assert "$locked" in locked and "can't be read" in locked and text.endswith("private-4"), shown
    assert unread_ids(alice) == ["$1", "$2", "$6"] and unread_ids(alice, other) == ["$locked"]
    second = position(said)
    _, shown, said = good(alice.run("events", ROOM, "1", "--before", second))
    assert json.loads(shown)["event"] == "$2"
    _, shown, said = good(alice.run("events", ROOM, "99", "--before", position(said)))
    assert [json.loads(line)["event"] for line in shown.splitlines()] == ["$1"], shown
    assert "--before " not in said and unread_ids(alice) == ["$6"]
    assert asked == [(asked[0][0], "50")] * 2 + [("middle", "50"), ("tail", "50")], asked
    assert not server.sent("/receipt") and not server.sent("/read_markers")
    # A second walk stops inside the last page, which has no end token.
    pages["tail"]["chunk"].append(plain("zero", "$0"))
    _, shown, said = good(alice.run("events", ROOM, "5"))
    rows = [json.loads(line) for line in shown.splitlines()]
    assert [row["event"] for row in rows] == ["$1", "$2", "$locked", "$4", "$5"]
    assert rows[2]["kind"] == "unreadable", rows[2]
    _, shown, said = good(alice.run("read", ROOM, "100", "--before", position(said)))
    assert shown.strip().endswith("zero") and "--before " not in said and asked[-1] == ("tail", "50"), (shown, asked)
    assert unread_ids(alice) == ["$6"]


def locked_history():
    """A real missing key. Showing the placeholder consumes that id. A later key makes its text new."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    earlier = writer.event("early", "$old")
    later = writer.event("new", "$new")
    server.syncs[0]["rooms"]["join"][ROOM]["timeline"]["events"] = [earlier, later]
    server.chunk = [later, earlier]
    _, shown, said = good(alice.run("read", "family", "1"))
    assert "$new" in shown and "can't be read" in shown and unread_ids(alice) == ["$old"], shown
    server.syncs.append({"to_device": {"events": [writer.letter()]}})
    _, shown, said = good(alice.run("events", ROOM, "--before", position(said)))
    assert json.loads(shown)["body"] == "early" and "--before " not in said
    assert unread_ids(alice) == ["$new"], unread_ids(alice)
    assert good(alice.run("read", ROOM, "1"))[1].strip().endswith("new") and not unread_ids(alice)


def damaged_history():
    """Name a message with no content. Bad page tokens or unidentifiable messages cannot mean end of history."""
    server, alice = scene()
    event = {**plain("missing", "$damaged"), "type": "m.room.encrypted"}
    del event["content"]
    server.chunk = [event]
    _, shown, said = good(alice.run("events", ROOM))
    row = json.loads(shown)
    assert row["event"] == "$damaged" and row["kind"] == "unreadable" and row["origin"] == "unknown"
    del event["sender"]
    row = json.loads(good(alice.run("events", ROOM))[1])
    assert row["event"] == "$damaged" and row["sender"] == "(unknown)" and row["kind"] == "unreadable"
    server.end = 10
    refused(alice.run("read", ROOM), 1)
    server.end = None
    del event["event_id"]
    refused(alice.run("read", ROOM), 1)


def stopped_history():
    """A page budget is resumable. A cycle is reported. A vanished next row must not become an end."""
    server, alice = scene()
    server.chunk = [name("skip")] * 1000 + [plain("found")]
    _, shown, said = good(alice.run("events", ROOM, "1"))
    assert not shown and len(server.sent("/messages")) == 20
    _, shown, said = good(alice.run("read", "--before", position(said), ROOM))
    assert "found" in shown and "--before " not in said, shown
    server.chunk, server.end = [plain("once")], "loop"
    token = position(good(alice.run("read", ROOM, "1"))[2])
    with open("/dev/full", "wb") as full:
        done = subprocess.run([alice.program, "events", ROOM, "--before", token], env=alice.environment,
                              timeout=30, stdout=subprocess.PIPE, stderr=full)
    assert done.returncode == 1, done
    _, shown, said = good(alice.run("events", ROOM, "--before", token))
    assert not shown and "repeated a history position" in said and "--before " not in said, said
    server.chunk, server.end = [plain("first"), plain("second", "$next"), plain("third", "$last")], None
    token = position(good(alice.run("read", ROOM, "1"))[2])
    del server.chunk[1]
    failed = alice.run("read", ROOM, "--before", token)
    assert "history changed" in refused(failed, 1) and not failed[1], failed


def saved_history():
    """Positions belong to a room and login. A failed write consumes neither the next message nor the old position."""
    server, alice = scene()
    server.chunk = [plain(f"private-{n}", f"${n}") for n in (3, 2, 1)]
    server.syncs = [news(**{ROOM: room(*joined(ALICE, BOB), timeline=server.chunk[::-1])})]
    token = position(good(alice.run("read", ROOM, "1"))[2])
    file = os.path.join(alice.folder, "history")
    assert os.stat(file).st_mode & 0o777 == 0o600 and "private-" not in open(file).read()
    args = ("events", ROOM, "1", "--before", token)
    for where, key in (("!other:chat.test", token), (ROOM, "../state")):
        assert "unknown history position" in refused(alice.run("events", where, "--before", key), 1)
    other_server, other = scene()
    shutil.copyfile(file, os.path.join(other.folder, "history"))
    assert "unknown history position" in refused(other.run(*args), 1)
    assert len(server.sent("/messages")) == 1 and not other_server.sent("/messages")
    for stream in ("stdout", "stderr"):
        with open("/dev/full", "wb") as full:
            outputs = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            outputs[stream] = full
            done = subprocess.run([alice.program, *args], env=alice.environment, timeout=30, **outputs)
        assert done.returncode == 1 and unread_ids(alice) == ["$1", "$2"], done
    os.mkdir(file + ".new")
    assert "history position" in refused(alice.run(*args), 1) and unread_ids(alice) == ["$1", "$2"]
    os.rmdir(file + ".new")
    assert json.loads(good(alice.run(*args))[1])["event"] == "$2" and unread_ids(alice) == ["$1"]
    for _ in range(8):
        good(alice.run("read", ROOM, "1"))
    assert len(json.load(open(file))) == 8 and "unknown history position" in refused(alice.run(*args), 1)
    good(alice.run("logout"))
    assert not os.path.exists(file)


def shown_draft():
    """If only the answer was lost, the room shows that the message has arrived: it does not go out again, and does not wait. Others can't claim that."""
    def of_us(answer, sender=ALICE):
        transaction = server.sent("/send/")[-1][0].rsplit("/", 1)[1]
        return {**answer, "sender": sender, "unsigned": {"transaction_id": transaction}}

    def lost():
        server.requests.clear()
        server.cut = lambda path: "/send/" in path
        refused(alice.run("send", ROOM, text="there"), 3)
        server.honest()

    server, alice, bob = scene(BOB)
    lost()
    server.syncs.append(news(**{ROOM: room(timeline=[of_us(plain("there", "$ours"))])}))
    said = good(alice.run("rooms"))[2]
    assert f"is sent to {ROOM}" in said and not alice.waiting() and len(server.sent("/send/")) == 1, said
    lost()
    server.syncs.append(news(**{ROOM: room(timeline=[of_us(plain("there", "$theirs"), BOB)])}))
    good(alice.run("rooms"))
    assert len(server.sent("/send/")) == 2

    # Nor does one in another room.
    lost()
    server.syncs.append(news(**{"!other:chat.test": room(*joined(ALICE, BOB), timeline=[of_us(plain("there", "$elsewhere"))])}))
    good(alice.run("rooms"))
    assert len(server.sent("/send/")) == 2

    # What is said of that one does not hide what became of the new one.
    lost()
    [name_of_it] = alice.waiting()
    server.syncs.append(news(**{ROOM: room(timeline=[of_us(plain("there", "$again"))])}))
    said = refused(alice.with_bad_disk(small_files, "send", ROOM, text="new"), 1)
    assert f"has accepted {name_of_it}" in said and "new message is not sent and not kept" in said and list(alice.waiting()) == [name_of_it], said


def forgotten_name():
    """After a long time and a gap in what the server tells, it may take a message twice. Then the person is asked first."""
    def after_gap(hours):
        server.requests.clear()
        server.cut = lambda path: "/send/" in path
        refused(alice.run("send", ROOM, text="there"), 3)
        server.honest()
        kept = alice.state()
        kept["drafts"][0]["went_out"] -= int(hours * 3600 * 1000)
        with open(alice.folder + "/state", "w") as file:
            json.dump(kept, file)
        server.syncs.append(news(**{ROOM: room(timeline=[plain("much more", f"${hours}")], limited=True)}))
        said = good(alice.run("rooms"))[2]
        return said, len(server.sent("/send/")) - 1

    server, alice, bob = scene(BOB)
    assert after_gap(0.9)[1] == 1 and not alice.waiting()
    # A clock that was set back counts as well.
    for hours in (1.1, -5):
        said, again = after_gap(hours)
        [name_of_it] = alice.waiting()
        assert again == 0 and "second time" in said and f"`matrix retry {name_of_it} --anyway`" in said, said
        good(alice.run("rooms"))
        refused(alice.run("retry", name_of_it), 4)
        assert len(server.sent("/send/")) == 1
        good(alice.run("retry", name_of_it, "--anyway"))
        assert len(server.sent("/send/")) == 2 and not alice.waiting()
    # The history has it: then there is nothing to ask.
    after_gap(2)
    ours = plain("there", "$ours", sender=ALICE, unsigned={"transaction_id": server.sent("/send/")[-1][0].rsplit("/", 1)[1]})
    ours["unsigned"] = ours["content"].pop("unsigned")
    server.chunk = [plain("since", f"$since{number}") for number in range(80)] + [ours]
    assert "with a COUNT that goes back so far" in alice.run("waiting")[1]
    good(alice.run("read", ROOM))
    assert alice.waiting()
    assert f"is sent to {ROOM}" in good(alice.run("read", ROOM, "200"))[2] and not alice.waiting() and len(server.sent("/send/")) == 1


def echo_without_id():
    """An event without a usable id is no sign that the server kept a message whose answer was lost. It stays, and goes out again under the same name."""
    for id in ({}, {"event_id": ""}, {"event_id": "$two words"}, {"event_id": 7}):
        server, alice, bob = scene(BOB)
        server.cut = lambda path: "/send/" in path
        refused(alice.run("send", ROOM, text="there"), 3)
        transaction = server.sent("/send/")[-1][0].rsplit("/", 1)[1]
        server.syncs.append(news(**{ROOM: room(timeline=[{**id, "sender": ALICE, "unsigned": {"transaction_id": transaction}}])}))
        alice.run("rooms")
        assert alice.waiting(), id
        server.honest()
        good(alice.run("rooms"))
        assert not alice.waiting() and {path.rsplit("/", 1)[1] for path, *_ in server.sent("/send/")} == {transaction}, id


def remembered_gap():
    """If the second answer is lost too, the gap before it still counts on the next day, though nothing was left out since. So does one in a room that was left."""
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/send/" in path
    refused(alice.run("send", ROOM, text="there"), 3)
    server.syncs.append(news(**{ROOM: room(timeline=[plain("much more", "$1")], limited=True)}))
    good(alice.run("rooms"))
    assert len(server.sent("/send/")) == 2 and "[not confirmed]" in str(alice.waiting())
    server.honest()
    a_day_later(alice)
    said = good(alice.run("rooms"))[2]
    assert "second time" in said and len(server.sent("/send/")) == 2 and "[held]" in str(alice.waiting()), said

    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/send/" in path
    refused(alice.run("send", ROOM, text="there"), 3)
    server.honest()
    a_day_later(alice)
    server.syncs.append({"rooms": {"leave": {ROOM: room(timeline=membership("leave", ALICE), limited=True)}}})
    good(alice.run("rooms"))
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB), encryption())}))
    said = good(alice.run("rooms"))[2]
    assert len(server.sent("/send/")) == 1 and "second time" in alice.run("waiting")[1], said


def agreed_once():
    """A yes to a message that may be there twice is one for this try. If its answer is lost too, there is the next question after another day and gap."""
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/send/" in path
    refused(alice.run("send", ROOM, text="there"), 3)
    gap = news(**{ROOM: room(timeline=[plain("much more", "$1")], limited=True)})
    a_day_later(alice)
    server.syncs.append(gap)
    assert "second time" in good(alice.run("rooms"))[2] and len(server.sent("/send/")) == 1
    (name_of_it,) = alice.waiting()
    # This time the server has it, and only the answer is lost.
    server.cut = lambda path: False
    server.change = lambda path, status, answer: None if "/send/" in path else (status, answer)
    refused(alice.run("retry", name_of_it, "--anyway"), 3)
    assert len(server.sent("/send/")) == 2
    # Within the hour the server knows the name, so that the next call may try again.
    good(alice.run("rooms"))
    assert len(server.sent("/send/")) == 3
    server.honest()
    a_day_later(alice)
    server.syncs.append(gap)
    said = good(alice.run("rooms"))[2]
    assert "second time" in said and len(server.sent("/send/")) == 3 and "[held]" in str(alice.waiting()), said
    good(alice.run("retry", name_of_it, "--anyway"))
    assert len(server.sent("/send/")) == 4 and not alice.waiting()


def a_day_later(alice):
    """For what waits."""
    kept = alice.state()
    for draft in kept["drafts"]:
        draft["went_out"] -= 24 * 3600 * 1000
    with open(alice.folder + "/state", "w") as file:
        json.dump(kept, file)


def unprinted_drop():
    """A message is given up only after its text was printed."""
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/send" in path
    refused(alice.run("send", ROOM, text="precious"), 3)
    [name_of_it] = alice.waiting()
    with open("/dev/full", "w") as full:
        done = subprocess.run([PROGRAM, "drop", name_of_it], stdout=full, stderr=subprocess.PIPE, env=alice.environment)
    assert done.returncode == 1 and "precious" in good(alice.run("waiting", name_of_it))[1], done
    assert "precious" in good(alice.run("drop", name_of_it))[1] and not alice.waiting()


def statuses():
    """0 is sent, 1 is nothing done, 3 goes out by itself, 4 waits for the person."""
    server, alice, bob = scene(BOB)
    alice.agrees = False
    said = refused(alice.run("send", ROOM, text="x"), 4)
    [name_of_it] = alice.waiting()
    server.cut = lambda path: True
    refused(alice.run("agree", *question_in(said)), 3)
    refused(alice.run("retry", name_of_it), 3)
    refused(alice.run("send", ROOM, text="y"), 3)
    server.honest()
    assert good(alice.run("send", ROOM, text="z"))[1] == f"sent to {ROOM}\n" and len(server.messages()) == 3
    for arguments in (["send", "nowhere"], ["send"], ["retry", "xxxx"], ["drop", "xxxx"], ["read", "nowhere"], ["agree"]):
        refused(alice.run(*arguments, text="x"), 1)
    server.change = lambda path, status, answer: (403, {}) if "/send/" in path else (status, answer)
    refused(alice.run("send", ROOM, text="refused"), 4)
    server.honest()
    good(alice.run("drop", *alice.waiting()))

    # Only the printing fails.
    with open("/dev/full", "w") as full:
        done = subprocess.run([PROGRAM, "send", ROOM], input=b"loud", stdout=full, stderr=subprocess.PIPE, env=alice.environment)
    assert done.returncode == 0 and b"the message is sent, but" in done.stderr and not alice.waiting(), done
    assert all(f"\n{status} " in alice.run("help")[1] or f"{status} " in alice.run("help")[1] for status in (0, 1, 3, 4))


def named_unread():
    """After a message went out, the members who can't read it are named, whatever the reason."""
    for failing in ({}, {"failures": {"chat.test": {}}}):
        server, alice, bob = scene(BOB)
        server.syncs[0] = news(**{ROOM: room(*joined(ALICE, BOB, CAROL), encryption())})
        server.change = lambda path, status, answer: (status, {**answer, **failing}) if "/keys/query" in path else (status, answer)
        _, _, said = good(alice.run("send", ROOM, text="x"))
        assert f"these members have no device that can read it: {CAROL}" in said and said.count("no device that can read it") == 1, said
        assert reads(bob, server) == "x"
    server, alice, bob = scene(BOB)
    assert "can read it" not in good(alice.run("send", ROOM, text="x"))[2]


def missed_messages():
    """`listen` begins with what other calls took in and nobody has read, each message once."""
    server, alice, bob = scene(BOB)
    writer = Writer(server, bob, ROOM)
    old, late = writer.event("while you were away", "$1"), writer.event("just now", "$2")
    server.syncs[0]["to_device"] = {"events": [writer.letter()]}
    server.syncs[0]["rooms"]["join"][ROOM]["timeline"]["events"] = [old]
    good(alice.run("rooms"))
    server.syncs.append(news(**{ROOM: room(timeline=[late])}))
    server.chunk = [late, old, plain("read long ago", "$0")]
    _, shown, _ = alice.run("listen", limit=2)
    assert shown.count("while you were away") == shown.count("just now") == 1 and "long ago" not in shown, shown
    assert shown.index("away") < shown.index("just now")
    assert alice.run("listen", limit=2)[1] == "" and " new" not in good(alice.run("rooms"))[1]
    # The history has it no more, or gives no answer.
    for lost, count in ((lambda path, status, answer: (status, {"chunk": []}) if "/messages" in path else (status, answer), "1 new message"),
                        (lambda path, status, answer: (500, {}) if "/messages" in path else (status, answer), "2 new messages")):
        server.syncs.append(news(**{ROOM: room(timeline=[plain("gone", f"$gone{len(server.requests)}")])}))
        good(alice.run("rooms"))
        server.change = lost
        _, shown, said = alice.run("listen", limit=2)
        assert "gone" not in shown and f"{count} in {ROOM}" in said and "read the room" in said, said
        server.honest()


def broken_line():
    """`listen` goes on by itself after the connection was lost."""
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    lost = []
    server.cut = lambda path: "/sync" in path and len(lost) < 2 and not lost.append(path)
    server.syncs.append(news(**{ROOM: room(timeline=[plain("back again")])}))
    _, shown, said = alice.run("listen", limit=20)
    assert shown.count("back again") == 1 and len(lost) == 2 and said.count("server") >= 2, (shown, said)


def noticed_copy():
    """An old copy of the state is noticed by a message that it does not know of. Nothing is encrypted with a key that was used."""
    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="zero"))
    shutil.copy(alice.folder + "/state", alice.folder + "/backup")
    good(alice.run("send", ROOM, text="one"))
    zero, one = server.messages()
    assert zero["session_id"] == one["session_id"]
    own = lambda content, event_id: {"type": "m.room.encrypted", "sender": ALICE, "event_id": event_id, "origin_server_ts": TIME, "content": content}
    # The state knows its own messages.
    server.syncs.append(news(**{ROOM: room(timeline=[own(zero, "$0"), own(one, "$1")])}))
    assert "OLD COPY" not in good(alice.run("send", ROOM, text="two"))[2]
    assert server.messages()[-1]["session_id"] == one["session_id"]
    for is_in_history in (False, True):
        shutil.copy(alice.folder + "/backup", alice.folder + "/state")
        server.requests.clear()
        if is_in_history:
            server.chunk = [own(one, "$1"), own(zero, "$0")]
            said = good(alice.run("read", ROOM))[2]
            good(alice.run("send", ROOM, text="three"))
        else:
            server.syncs.append(news(**{ROOM: room(timeline=[own(zero, "$0"), own(one, "$1")])}))
            said = good(alice.run("send", ROOM, text="three"))[2]
        assert "OLD COPY" in said and "unsent drafts" in said, said
        assert server.messages()[-1]["session_id"] != one["session_id"] and reads(bob, server) == "three"


def copy_without_session():
    """A copy from before the room's present session is noticed too, and the next letter has a key of its own. Of another device's message nothing is made."""
    server, alice, bob = scene(BOB, rotation_period_msgs=1)
    good(alice.run("send", ROOM, text="zero"))
    shutil.copy(alice.folder + "/state", alice.folder + "/backup")
    good(alice.run("send", ROOM, text="one"))
    shutil.copy(alice.folder + "/backup", alice.folder + "/state")
    own = {"type": "m.room.encrypted", "sender": ALICE, "event_id": "$1", "origin_server_ts": TIME, "content": server.messages()[-1]}
    for sender, device in ((ALICE, "OTHERDEV"), (BOB, "ALICEDEV")):
        server.syncs.append(news(**{ROOM: room(timeline=[{**own, "sender": sender, "content": {**own["content"], "device_id": device}}])}))
        assert "OLD COPY" not in good(alice.run("rooms"))[2]
    server.syncs.append(news(**{ROOM: room(timeline=[own])}))
    server.requests.clear()
    said = good(alice.run("send", ROOM, text="two"))[2]
    assert "OLD COPY" in said and server.sent("/keys/claim") and reads(bob, server) == "two", said


def logged_out():
    """`logout` ends the login and leaves no key, but not while messages wait. If the server can't be asked, everything stays."""
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    server.cut = lambda path: True
    refused(alice.run("send", ROOM, text="wait"), 3)
    assert "would be lost" in refused(alice.run("logout"), 1)
    before = alice.state()
    said = refused(alice.run("logout", "--lose-waiting"), 1)
    assert "Nothing is removed" in said and alice.folder in said and alice.state() == before, said
    server.honest()
    assert not server.sent("/logout") or alice.state() == before
    server.requests.clear()
    shown = good(alice.run("logout", "--lose-waiting"))[1]
    assert "1 waiting message" in shown and "ALICEDEV" in shown and "can't be read here again" in shown, shown
    assert [path for path, _ in server.requests] == ["/_matrix/client/v3/logout"] and "state" not in os.listdir(alice.folder)
    assert "log in first" in refused(alice.run("rooms"), 1)
    good(alice.run("login", server.address, "alice", text="made-up\n"))


def ended_login():
    """If the server has ended the login, the way on is said, and `logout` works."""
    server, alice, bob = scene(BOB)
    server.change = lambda path, status, answer: (401, {"errcode": "M_UNKNOWN_TOKEN", "error": "Unknown token"})
    for arguments in (["rooms"], ["send", ROOM]):
        said = refused(alice.run(*arguments, text="x"), 1)
        assert "has ended this login" in said and "`matrix logout`" in said and "`matrix waiting`" in said, said
    good(alice.run("logout"))
    assert "state" not in os.listdir(alice.folder)

    # What waits then does not go out by itself any more.
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    server.change = lambda path, status, answer: (401, {"errcode": "M_UNKNOWN_TOKEN", "error": "Unknown token"})
    said = refused(alice.run("send", ROOM, text="too late"), 4)
    [name_of_it] = alice.waiting()
    assert "tries again" not in said and f"`matrix waiting {name_of_it}`" in said, said
    assert "too late" in good(alice.run("waiting", name_of_it))[1]


def newer_state():
    """The state of a newer version is not called damaged, and stays as it is. A damaged one is."""
    server, alice, bob = scene(BOB)
    good(alice.run("rooms"))
    whole = alice.state()
    for tree, word in (({**whole, "version": 6, "drafts": "new"}, "newer version"), ({**whole, "drafts": "?"}, "is damaged"),
                       ({"version": None}, "is damaged")):
        with open(alice.folder + "/state", "w") as file:
            json.dump(tree, file)
        for arguments in (["rooms"], ["waiting"], ["logout"]):
            said = refused(alice.run(*arguments), 1)
            assert word in said and (word == "is damaged") == ("damaged" in said) and alice.state() == tree, said


def older_state():
    """A state of the first version goes on: who is in a room and holds the key of its session is agreed to, everybody else is asked about, and what waits stays."""
    server, alice, bob, carol = scene(BOB, CAROL)
    other, dave = "!other:chat.test", "@dave:chat.test"
    server.syncs[0]["rooms"]["join"][other] = room(*joined(ALICE, CAROL), encryption())
    server.syncs[0]["rooms"]["join"][ROOM] = room(*joined(ALICE, BOB, dave), encryption(), name("family"))
    server.devices[dave] = [Device(dave, "DAVDEV")]
    good(alice.run("send", ROOM, text="one"))
    server.syncs.append(news(**{ROOM: room(*membership("leave", dave))}))
    good(alice.run("rooms"))
    server.cut = lambda path: "/send" in path
    refused(alice.run("send", ROOM, text="two"))
    refused(alice.run("send", ROOM, text="three"))
    server.honest()
    old = alice.state()
    for field in ("agreements", "called", "warnings", "withheld", "began"):
        del old[field]
    old["version"] = 1
    old["drafts"][1]["stage"] = {"is_unread": False, "may_come_twice": False, "newcomers": [CAROL]}
    with open(alice.folder + "/state", "w") as file:
        json.dump(old, file)
    alice.agrees = False
    server.requests.clear()
    assert len(alice.waiting()) == 2 and "[held]" in list(alice.waiting().values())[1]
    said = good(alice.run("rooms"))[2]
    assert reads(bob, server) == "two" and len(server.messages()) == 1 and question_in(said) is None, said
    assert "nobody is left there" in good(alice.run("waiting"))[1]
    server.requests.clear()
    good(alice.run("retry", list(alice.waiting())[0]))
    assert reads(bob, server) == "three" and alice.state()["version"] > 1
    said = refused(alice.run("send", other, text="first"), 4)
    assert f"    {CAROL}, device CARDEV" in said and BOB not in said, said
    # Dave had the key too, and had left before.
    server.syncs.append(news(**{ROOM: room(*joined(dave))}))
    assert f"    {dave}\n" in refused(alice.run("send", ROOM, text="four"), 4)


def unreadable():
    """Why a message can't be read is said: its key may still come, or was refused, or is from before the login."""
    server, alice, bob = scene(BOB)
    now = round(time.time() * 1000) + 60000
    writer, others = Writer(server, bob, ROOM), [vodozemac.GroupSession() for _ in range(3)]
    events = []
    for number, group in enumerate(others):
        writer.group = group
        events.append(writer.event("secret", f"${number}", time=now + number if number else TIME))
    refusal = {"algorithm": MEGOLM, "room_id": ROOM, "session_id": others[1].session_id, "sender_key": bob.identity, "code": "m.unverified"}
    server.syncs[0]["to_device"] = {"events": [{"type": "m.room_key.withheld", "sender": BOB, "content": refusal}]}
    good(alice.run("rooms"))
    server.chunk = events[::-1]
    before, withheld, later = good(alice.run("read", ROOM))[1].splitlines()
    assert "before this login" in before and "matrix.sh restore" in before and "not verified" in withheld and "does not have its key" in later, (before, withheld, later)
    assert "yet" not in before + withheld


def unsaved_login():
    """If the state of a new login can't be saved, the device does not stay with the server, or its name is said."""
    for is_lost in (False, True):
        server, alice = scene()
        good(alice.run("logout"))
        server.requests.clear()
        server.cut = lambda path: is_lost and "/logout" in path
        done = subprocess.run([PROGRAM, "login", server.address, "alice"], input=b"made-up\n", capture_output=True, env=alice.environment, preexec_fn=small_files)
        assert done.returncode == 1 and b"can't be saved" in done.stderr and len(server.sent("/logout")) == 1, done
        assert (b"Remove the device ALICEDEV" if is_lost else b"login is ended again") in done.stderr, done
        assert not server.sent("/keys/upload") and "state" not in os.listdir(alice.folder)


def half_done_login():
    """Once a login is on the disk, it is one, whatever fails then. The same holds for a logout."""
    server, alice = scene()
    good(alice.run("logout"))
    server.change = lambda path, status, answer: (500, {}) if "/sync" in path else (status, answer)
    done = good(alice.run("login", server.address, "alice", text="made-up\n"))
    assert "logged in as" in done[1] and "logged in all the same" in done[2], done
    server.honest()
    good(alice.run("rooms"))
    with open("/dev/full", "w") as full:
        done = subprocess.run([PROGRAM, "logout"], stdout=full, stderr=subprocess.PIPE, env=alice.environment)
    assert done.returncode == 0 and b"you are logged out, but" in done.stderr and "state" not in os.listdir(alice.folder), done

    # The state is in place, but the disk may lose it: the login is ended, and nothing of it stays.
    said = refused(alice.with_bad_disk(unsynced_folder, "login", server.address, "alice", text="made-up\n"), 1)
    assert "login is ended again" in said and "state" not in os.listdir(alice.folder), said


def busy_folder():
    """While `listen` runs, a message is not kept, and that is said. What waits can be looked at."""
    server, alice, bob = scene(BOB)
    server.cut = lambda path: "/send" in path
    refused(alice.run("send", ROOM, text="waits"))
    server.change = lambda path, status, answer: time.sleep(3) or (status, answer) if "/sync" in path else (status, answer)
    listening = subprocess.Popen([PROGRAM, "listen"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=alice.environment)
    try:
        time.sleep(1)
        said = refused(alice.run("send", ROOM, text="lost"), 1)
        assert "another matrix program runs" in said and "not sent and not kept" in said, said
        [line] = alice.waiting().values()
        assert "waits" in line
    finally:
        listening.terminate()
        listening.wait()


def invited_and_removed():
    """An invitation and the end of a membership are one line each, and the last words before the end are shown."""
    server, alice, mallory = scene(MALLORY)
    good(alice.run("rooms"))
    invitation = {"invite_state": {"events": [state("m.room.member", {"membership": "invite"}, ALICE, sender=MALLORY)]}}
    gone = room(timeline=[plain("goodbye", sender=MALLORY), state("m.room.member", {"membership": "ban"}, ALICE, sender=MALLORY)])
    server.syncs.append({"rooms": {"invite": {"!trap:chat.test": invitation}, "leave": {ROOM: gone, "!unknown:chat.test": gone}}})
    _, shown, said = alice.run("listen", limit=2)
    assert "goodbye" in shown and shown.count("goodbye") == 1, shown
    assert said.count(f"{MALLORY} invites you to !trap:chat.test") == said.count(f"{MALLORY} removed you from {ROOM}") == 1 and "unknown" not in said, said
    # Whoever leaves knows it.
    server, alice = scene()
    good(alice.run("rooms"))
    server.syncs.append({"rooms": {"leave": {ROOM: room(timeline=[state("m.room.member", {"membership": "leave"}, ALICE)])}}})
    assert "longer" not in good(alice.run("rooms"))[2] and "removed" not in good(alice.run("rooms"))[2]


def lasting_warning():
    """A warning comes again until one call shows it in a terminal, or `listen` does. A timer's call does not use it up."""
    def in_terminal(*arguments):
        ours, theirs = pty.openpty()
        done = subprocess.run([PROGRAM, *arguments], stdout=subprocess.DEVNULL, stderr=theirs, env=alice.environment)
        os.close(theirs)
        said = b""
        try:
            while part := os.read(ours, 65536):
                said += part
        except OSError:
            pass
        os.close(ours)
        assert done.returncode == 0
        return said.decode()

    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="one"))
    for is_listening in (False, True):
        server.devices[BOB].append(Device(BOB, f"NEW{is_listening}"))
        server.syncs.append({"device_lists": {"changed": [BOB]}})
        warning = f"device NEW{is_listening} of {BOB} is new"
        assert all(good(alice.run("rooms"))[2].count(warning) == 1 for _ in range(2))
        said = alice.run("listen", limit=2)[2] if is_listening else in_terminal("rooms")
        assert said.count(warning) == 1, said
        assert warning not in good(alice.run("rooms"))[2] and warning not in in_terminal("rooms")


def grave_warning():
    """If more warnings wait than are kept, one that a device shows other keys is not among those that are lost."""
    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="x"))
    server.devices[BOB] += [Device(BOB, f"N{number}") for number in range(220)]
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    assert "more warnings" in good(alice.run("rooms"))[2]
    server.devices[BOB][0] = Device(BOB, "BOBDEV")
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    said = good(alice.run("rooms"))[2]
    assert f"device BOBDEV of {BOB} shows OTHER keys" in said and "more warnings" in said, said


def own_memory():
    """The kernel keeps what belongs to a process from its own user if it writes no core file of it."""
    server, alice = scene()
    with subprocess.Popen([alice.program, "login", server.address, "alice"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=alice.environment | {"MATRIX_CLIENT_FOLDER": alice.folder + "-new"}) as waiting:
        while open(f"/proc/{waiting.pid}/stat").read().split(") ")[1][0] != "S":
            time.sleep(0.01)
        owner = os.stat(f"/proc/{waiting.pid}/mem").st_uid
        waiting.kill()
    assert owner == 0, owner


SCENARIOS = [both_ways, chosen_room, chosen_way, plain_room, repeated_message, forgotten_message, late_message, short_lived_keys, bounded_steps,
             encryption_in_history, unread_message, deep_event, encrypted_meanwhile, banned_meanwhile, dropped_message, refused_message, steady_names,
             late_member, late_reader, partial_history, unsaved_acceptance, worn_out_key, loud_warning, claimed_key, false_front, squatted_session,
             always_refused, first_label, old_copy, comings_and_goings, many_letters, no_disk, not_confirmed, proposed_command, pasted_name,
             named_newcomers, back_again, older_session, tried_after_agreement, forged_keys, many_keys, repeated_pages, offline, refused_at_once, empty_cell, large_answer,
             large_page, killed_at_first_use, unsure_disk, unsaved_word, no_receipt, new_device, named_lists, unseen_list, list_of_another_login, left_since, same_people, shown_list, false_names, moved_name, moved_back,
             oldest_first, yes_to_many, left_room, left_unread, uncounted, walked_history, locked_history, damaged_history, stopped_history, saved_history, shown_draft, forgotten_name, echo_without_id, remembered_gap, agreed_once, unprinted_drop, statuses, named_unread, missed_messages, broken_line, noticed_copy, copy_without_session,
             logged_out, ended_login, newer_state, older_state, unreadable, unsaved_login, half_done_login, busy_folder, invited_and_removed, lasting_warning,
             grave_warning, own_memory]

if __name__ == "__main__":
    wanted = sys.argv[2:]
    for scenario in SCENARIOS:
        if not wanted or scenario.__name__ in wanted:
            scenario()
            print(f"{scenario.__name__}: as expected", flush=True)
