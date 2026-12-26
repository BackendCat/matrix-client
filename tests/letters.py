"""Letters between two devices that can't be read, and how both go on. It needs no real server. Usage: tests/letters.py PROGRAM [NAME...]"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time

from made_up import *

PROGRAM = os.path.abspath(sys.argv[1])
BOB, CAROL, MALLORY = "@bob:chat.test", "@carol:chat.test", "@mallory:chat.test"
ROOM = "!family:chat.test"
HOUR = 3_600_000
LOST = "its key may have been in a letter that could not be read"
TOLD = f"UTC, letters from device BOBDEV of {BOB} can't be read here"
OVER = f"UTC, a letter from device BOBDEV of {BOB} could not be read here"


def good(outcome):
    assert outcome[0] == 0, outcome
    return outcome


def now():
    """A minute from now, so that nothing is from before the login."""
    return round(time.time() * 1000) + 60000


def talk():
    """Alice and Bob in an encrypted room, where each has read the other: their session has gone back and forth."""
    server = Server()
    bob = Friend(server, BOB, "BOBDEV", ROOM)
    server.devices = {BOB: [bob]}
    alice = Alice(PROGRAM, server)
    good(alice.login)
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB), encryption(), name("family"))}))
    good(alice.run("rooms"))
    assert "hello alice" in hears(server, alice, bob, "hello alice")[1]
    good(alice.run("send", ROOM, text="hello bob"))
    bob.hear()
    assert bob.read(server.messages()[-1]) == "hello bob"
    assert "before it" in hears(server, alice, bob, "before it")[1]
    server.requests.clear()
    return server, alice, bob


def brought(server, bob, text):
    """Bob writes with a new key, and the next sync brings it."""
    bob.turn_group()
    event = bob.say(text, now())
    server.chunk = bob.events[::-1]
    server.syncs.append({"to_device": {"events": bob.mail()}, **news(**{ROOM: room(timeline=[event])})})


def hears(server, alice, bob, text):
    """And Alice reads the room."""
    brought(server, bob, text)
    return good(alice.run("read", ROOM))


def rubbish(user, identity, server, kind=1):
    """A letter that nobody wrote."""
    alice = server.alice_keys["keys"]["curve25519:ALICEDEV"]
    body = {"type": kind, "body": to_base64(b"\x03" + os.urandom(80))}
    return {"type": "m.room.encrypted", "sender": user, "content": {"algorithm": OLM, "sender_key": identity, "ciphertext": {alice: body}}}


def brings(server, *letters):
    if letters:
        server.syncs.append({"to_device": {"events": list(letters)}})


def claims(server):
    return len(server.sent("/keys/claim"))


def change(alice, turn):
    kept = alice.state()
    turn(kept)
    with open(alice.folder + "/state", "w") as file:
        json.dump(kept, file)


def pass_hours(alice, hours):
    """So much later, as far as the state can tell. If it is negative, the clock was set back."""
    earlier = lambda moment: max(0, moment - round(hours * HOUR))

    def turn(kept):
        for renewal in kept["renewals"]:
            renewal["at"] = earlier(renewal["at"])
        for loss in kept["losses"]:
            loss["since"], loss["last"] = earlier(loss["since"]), earlier(loss["last"])
    change(alice, turn)


def recovers(server, alice, bob):
    """What Bob writes now is lost at first. That is told once and truly, a new session begins once, and with it the lost message comes back."""
    _, shown, said = hears(server, alice, bob, "the lost one")
    assert LOST in shown and "the lost one" not in shown, shown
    assert said.count(TOLD) == 1 and "at most once an hour" in said, said
    assert claims(server) == 1, server.requests
    bob.hear()
    assert bob.dummies == 1 and len(bob.asked) == 1 and bob.asked[0]["body"]["session_id"] == bob.group.session_id
    for turn in range(3):
        _, shown, said = hears(server, alice, bob, f"later {turn}")
        assert "the lost one" in shown and f"later {turn}" in shown and "can't be read" not in shown, shown
        # Nobody has seen it in a terminal yet.
        assert OVER in said and "can be read again" in said and TOLD not in said, said
        bob.hear()
    assert claims(server) == 1 and bob.dummies == 1


def old_copy_of_theirs():
    """Bob's device comes back from an old copy, and writes with keys that it has used, or in a session that has gone on without it."""
    for has_turned in (False, True):
        server, alice, bob = talk()
        old = bob.copy()
        assert "after the copy" in hears(server, alice, bob, "after the copy")[1]
        for turn in range(6 if has_turned else 0):
            # A new key of the room, whose letter turns the session.
            change(alice, lambda kept: kept.update(senders=[]))
            good(alice.run("send", ROOM, text="turn"))
            bob.hear()
            hears(server, alice, bob, f"answer {turn}")
        server.requests.clear()
        bob.go_back(old)
        recovers(server, alice, bob)


def used_up_key():
    """The server hands out a one-time key that Alice has no more."""
    server, alice, bob = talk()
    bob.sessions.clear()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    recovers(server, alice, bob)


def damaged_session():
    """Alice's half of the session is gone, or is another one."""
    for is_gone in (True, False):
        server, alice, bob = talk()
        other = talk()[1].state()["links"][0]["session"]
        change(alice, lambda kept: kept.update(links=[] if is_gone else [{**link, "session": other} for link in kept["links"]]))
        recovers(server, alice, bob)


def old_copy_of_ours():
    """Our own state is an old copy. Once a message shows that, nothing more is written in its sessions, but what Bob writes in them can still be read."""
    server, alice, bob = talk()
    good(alice.run("send", ROOM, text="zero"))
    shutil.copy(alice.folder + "/state", alice.folder + "/backup")
    good(alice.run("send", ROOM, text="one"))
    own = {"type": "m.room.encrypted", "sender": ALICE, "event_id": "$own", "origin_server_ts": now(), "content": server.messages()[-1]}
    shutil.copy(alice.folder + "/backup", alice.folder + "/state")
    server.requests.clear()
    server.syncs.append(news(**{ROOM: room(timeline=[own])}))
    assert "OLD COPY" in good(alice.run("rooms"))[2] and not alice.state()["links"]
    for turn in range(3):
        _, shown, said = hears(server, alice, bob, f"later {turn}")
        assert f"later {turn}" in shown and TOLD not in said and OVER not in said, (shown, said)
    assert not claims(server)
    good(alice.run("send", ROOM, text="anew"))
    assert claims(server) == 1
    bob.hear()
    assert bob.read(server.messages()[-1]) == "anew"
    assert "after all" in hears(server, alice, bob, "after all")[1]


def false_old_copy():
    """A server that shows a message in our name again and again makes us drop our sessions for writing, but no letter of Bob is lost by it."""
    server, alice, bob = talk()
    for turn in range(8):
        own = {"type": "m.room.encrypted", "sender": ALICE, "event_id": f"$own{turn}", "origin_server_ts": now(), "content": {
            "algorithm": MEGOLM, "device_id": "ALICEDEV", "session_id": vodozemac.GroupSession().session_id, "ciphertext": "AAAA"}}
        server.syncs.append(news(**{ROOM: room(timeline=[own])}))
        assert "OLD COPY" in good(alice.run("rooms"))[2]
        shown, said = hears(server, alice, bob, f"later {turn}")[1:]
        assert f"later {turn}" in shown and TOLD not in said and OVER not in said, (shown, said)
        if turn % 2:
            good(alice.run("send", ROOM, text="mine"))
    assert len(alice.state()["spent"]) <= 10


def false_old_copy_while_away():
    """The same while Bob is away and Alice writes each time, so that many sessions begin that he does not answer. What he wrote in the old one can be read."""
    server, alice, bob = talk()
    for turn in range(12):
        own = {"type": "m.room.encrypted", "sender": ALICE, "event_id": f"$own{turn}", "origin_server_ts": now(), "content": {
            "algorithm": MEGOLM, "device_id": "ALICEDEV", "session_id": vodozemac.GroupSession().session_id, "ciphertext": "AAAA"}}
        server.syncs.append(news(**{ROOM: room(timeline=[own])}))
        good(alice.run("send", ROOM, text="mine"))
    assert len(alice.state()["spent"]) <= 10
    _, shown, said = hears(server, alice, bob, "written long ago")
    assert "written long ago" in shown and TOLD not in said and OVER not in said, (shown, said)


def once_an_hour():
    """However often the server brings rubbish in Bob's name: one new session in an hour, over all restarts, whatever the clock does. And he is not told of
    each."""
    server, alice, bob = talk()

    def goes_on(count):
        for turn in range(count):
            brings(server, *(rubbish(BOB, bob.identity, server, kind) for kind in (0, 1, 1, 7)))
            good(alice.run("rooms"))

    goes_on(5)
    assert claims(server) == 1
    pass_hours(alice, 0.9)
    goes_on(3)
    assert claims(server) == 1
    pass_hours(alice, 0.2)
    goes_on(3)
    assert claims(server) == 2
    # The clock is set back by a day, and the hour begins again.
    pass_hours(alice, -24)
    goes_on(3)
    assert claims(server) == 2
    pass_hours(alice, 1.1)
    goes_on(3)
    assert claims(server) == 3
    said = good(alice.run("rooms"))[2]
    assert said.count(TOLD) == 1, said
    assert len(alice.state()["losses"]) == len(alice.state()["renewals"]) == 1


def listens_to_rubbish():
    """The same for one long call, whose lines are seen: the person is told once."""
    server, alice, bob = talk()
    for _ in range(12):
        brings(server, rubbish(BOB, bob.identity, server))
    said = alice.run("listen", limit=5)[2]
    assert said.count(TOLD) == 1 and claims(server) == 1 and not server.syncs, said
    assert TOLD not in good(alice.run("rooms"))[2]


def quiet_friend():
    """Bob does not write any more. Then there is no reason for another session, however long it takes."""
    server, alice, bob = talk()
    brings(server, rubbish(BOB, bob.identity, server))
    for _ in range(4):
        good(alice.run("rooms"))
        pass_hours(alice, 30)
    assert claims(server) == 1


def no_key_yet():
    """The server gives no one-time key, a false one, or no answer at all. It is asked again after an hour, until there is one."""
    lies = [lambda status, answer: (200, {}), lambda status, answer: (500, {}), lambda status, answer: None, lambda status, answer: (403, {"errcode": "M_X"}),
            lambda status, answer: (200, json.loads(json.dumps(answer).replace(bob.signing, bob.identity).replace('"key": "', '"key": "AA')))]
    for lie in lies:
        server, alice, bob = talk()
        server.change = lambda path, status, answer: lie(status, answer) if "/keys/claim" in path else (status, answer)
        brings(server, rubbish(BOB, bob.identity, server))
        for _ in range(3):
            good(alice.run("rooms"))
        assert claims(server) == 1, server.requests
        pass_hours(alice, 1.1)
        good(alice.run("rooms"))
        assert claims(server) == 2
        server.honest()
        good(alice.run("rooms"))
        assert claims(server) == 2
        pass_hours(alice, 1.1)
        good(alice.run("rooms"))
        good(alice.run("rooms"))
        bob.hear()
        assert claims(server) == 3 and bob.dummies == 1


def strangers():
    """Letters of people who are in no encrypted room with us, and of devices that nobody knows, cost no key and leave nothing."""
    server, alice, bob = talk()
    server.devices[MALLORY] = [Device(MALLORY, "EVIL")]
    before = len(json.dumps(alice.state()))
    for _ in range(5):
        brings(server, *(rubbish(MALLORY, text_of(vodozemac.Account().curve25519_key), server) for _ in range(300)),
               *(rubbish(BOB, text_of(vodozemac.Account().curve25519_key), server) for _ in range(300)),
               rubbish(MALLORY, server.devices[MALLORY][0].identity, server), rubbish(ALICE, server.alice_keys["keys"]["curve25519:ALICEDEV"], server))
        said = good(alice.run("rooms"))[2]
        assert "can't be read here" not in said, said
    assert not claims(server) and not alice.state()["losses"] and len(json.dumps(alice.state())) < before + 100
    # The server says that Bob's devices have changed, and then does not say how.
    server.change = lambda path, status, answer: (500, {}) if "/keys/query" in path else (status, answer)
    server.syncs.append({"device_lists": {"changed": [BOB]}, "to_device": {
        "events": [rubbish(BOB, text_of(vodozemac.Account().curve25519_key), server) for _ in range(300)]}})
    good(alice.run("rooms"))
    assert len(alice.state()["losses"]) == 10
    server.honest()
    good(alice.run("rooms"))
    assert not alice.state()["losses"] and not claims(server)


def new_device():
    """The first letter of a device that we don't know yet can't be read. Once the server has listed it, it is asked for its key."""
    server, alice, bob = talk()
    phone = Friend(server, BOB, "BOBPHONE", ROOM)
    server.devices[BOB].append(phone)
    phone.begin(text_of(vodozemac.Account().curve25519_key))
    event = phone.say("from the phone", now())
    server.chunk = [event]
    server.syncs.append({"device_lists": {"changed": [BOB]}, "to_device": {"events": phone.mail()}, **news(**{ROOM: room(timeline=[event])})})
    said = good(alice.run("rooms"))[2]
    assert f"letters from device BOBPHONE of {BOB} can't be read here" in said and claims(server) == 1, said
    phone.hear()
    assert phone.dummies == 1 and len(phone.asked) == 1
    brings(server, *phone.mail())
    assert "from the phone" in good(alice.run("read", ROOM))[1]


def gone_device():
    """Of a device that the server no longer lists, no key is claimed, and the person is told that nothing will come by itself."""
    server, alice, bob = talk()
    server.devices[BOB] = [Device(BOB, "OTHER")]
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    good(alice.run("rooms"))
    _, shown, said = hears(server, alice, bob, "last words")
    if "last words" not in shown:
        raise AssertionError(shown)
    server.requests.clear()
    brings(server, rubbish(BOB, bob.identity, server))
    said = good(alice.run("rooms"))[2]
    assert TOLD in said and "no longer lists that device" in said and "by itself" not in said and not claims(server), said


def keeps_good_sessions():
    """The server brings rubbish each hour for two days and keeps every first letter of the new sessions back. The session in which Bob writes is still there."""
    server, alice, bob = talk()
    for turn in range(48):
        brings(server, rubbish(BOB, bob.identity, server))
        good(alice.run("rooms"))
        pass_hours(alice, 1.1)
    assert claims(server) == 48 and len(alice.state()["links"]) <= 6
    assert "still here" in hears(server, alice, bob, "still here")[1]


def does_not_pile_up():
    """A server that gives keys and never takes what follows fills no disk, and each greeting that it does take is the newest one."""
    server, alice, bob = talk()
    server.change = lambda path, status, answer: (500, {}) if "/sendToDevice/" in path else (status, answer)
    sizes = []
    for turn in range(30):
        brings(server, rubbish(BOB, bob.identity, server))
        good(alice.run("rooms"))
        pass_hours(alice, 1.1)
        sizes.append(len(json.dumps(alice.state())))
    assert max(sizes[10:]) < sizes[8] + 200, sizes
    server.honest()
    server.requests.clear()
    good(alice.run("rooms"))
    bob.hear()
    assert bob.dummies == 1 and len(alice.state()["errands"]) == 0


def cut_everywhere():
    """The program dies, or the answer is lost, at each request on the way, or the disk fails. Whatever happens, one key an hour is claimed at most, no
    greeting comes in a session that was not saved, and in the end both read each other."""
    for number in range(1, 9):
        for way in ("killed before", "killed after", "lost", "disk"):
            server, alice, bob = talk()
            brought(server, bob, "the good one")
            good(alice.run("rooms"))
            server.requests.clear()
            bob.sessions.clear()
            bob.begin(text_of(vodozemac.Account().curve25519_key))
            brought(server, bob, "the lost one")
            seen = []

            def at_that_request(path, is_late):
                if not is_late:
                    seen.append(path)
                return len(seen) == number and (way == "killed after") == is_late

            if way == "disk":
                # The disk is full for the whole call, so nothing may go out but what asks for news.
                alice.with_bad_disk(small_files, "rooms")
                assert not claims(server) and not server.sent("/sendToDevice/"), server.requests
                # That sync was not kept, so the server says the same again.
                server.syncs.append({"to_device": {"events": [bob.write("m.dummy", {})]}, **news(**{ROOM: room(timeline=[bob.events[-1]])})})
            else:
                process = subprocess.Popen([PROGRAM, "rooms"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=alice.environment)
                stop = (lambda: None) if way == "lost" else process.kill
                server.cut = lambda path: at_that_request(path, False) and (stop() or True)
                server.change = lambda path, status, answer: stop() if at_that_request(path, True) else (status, answer)
                process.communicate(timeout=60)
                server.honest()
                if number == 1:
                    # The same as with the disk: nothing of it was kept.
                    server.syncs.append({"to_device": {"events": [bob.write("m.dummy", {})]}, **news(**{ROOM: room(timeline=[bob.events[-1]])})})
            assert claims(server) <= 1
            for _ in range(2):
                good(alice.run("rooms"))
            assert claims(server) <= 1, (number, way)
            pass_hours(alice, 1.1)
            for _ in range(3):
                good(alice.run("rooms"))
                bob.hear()
                brings(server, *bob.mail())
            assert not bob.lost and bob.dummies >= 1, (number, way, server.requests)
            shown = hears(server, alice, bob, "at last")[1]
            assert "at last" in shown and "the lost one" in shown, (number, way, shown)
            good(alice.run("send", ROOM, text="for bob"))
            bob.hear()
            assert bob.read(server.messages()[-1]) == "for bob"


def saved_first():
    """When the server hears of a step, the disk has it: the hour before the claim, the new session and its letter before the letter goes out, and the question
    before it is asked."""
    server, alice, bob = talk()
    bob.sessions.clear()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    seen = {}

    def look(path):
        kept = alice.state()
        if "/keys/claim" in path:
            seen["claim"] = [renewal["identity"] for renewal in kept["renewals"]] == [bob.identity] and len(kept["links"]) == 1
        if "/sendToDevice/" in path:
            letter = server.requests[-1][1]["messages"][BOB]["BOBDEV"]
            (errand,) = kept["errands"]
            is_there = errand["letters"][0]["content"] == letter and path.endswith(errand["transaction"])
            seen["question" if "request" in path else "greeting"] = is_there and [link["is_unanswered"] for link in kept["links"]] == [False, True]
        return False

    server.cut = look
    hears(server, alice, bob, "the lost one")
    assert seen == {"claim": True, "greeting": True, "question": True}, seen


def both_at_once():
    """Neither can read the other, and both begin a new session at the same time. The letters cross once more, and then every letter can be read. With a client
    that writes in the session that was used last, as this one does, both end in the same one. One that writes in the newest, as matrix-rust-sdk does, keeps
    to that, and we follow."""
    for uses_newest in (False, True):
        server, alice, bob = talk()
        change(alice, lambda kept: kept.update(links=[], senders=[]))
        brought(server, bob, "lost to alice")
        good(alice.run("rooms"))
        assert server.letters() and claims(server) == 1
        bob.uses_newest = uses_newest
        bob.begin()
        bob.outbox.append(bob.write("m.dummy", {}))
        crossing = bob.mail()
        bob.hear()
        brings(server, *crossing)
        good(alice.run("rooms"))
        # From here on nothing crosses.
        for turn in range(3):
            change(alice, lambda kept: kept.update(senders=[]))
            good(alice.run("send", ROOM, text=f"mine {turn}"))
            bob.hear()
            assert bob.read(server.messages()[-1]) == f"mine {turn}"
            shown = hears(server, alice, bob, f"his {turn}")[1]
            assert f"his {turn}" in shown and "lost to alice" in shown, shown
        used = bob.sessions[-1].session_id
        change(alice, lambda kept: kept.update(senders=[]))
        server.requests.clear()
        good(alice.run("send", ROOM, text="the same"))
        letter = server.letters()[-1][2]["ciphertext"][bob.identity]
        assert letter["type"] == 1 and json.loads(bob.sessions[-1].decrypt(vodozemac.AnyOlmMessage.from_parts(1, from_base64(letter["body"]))))
        assert bob.sessions[-1].session_id == used and claims(server) == 0


def many_devices():
    """Letters of 250 devices can't be read, some of them several. Each gets one new session, in a few requests, and a warning that matters more is not lost."""
    server, alice, bob = talk()
    server.devices[BOB] += [Friend(server, BOB, f"D{number}", ROOM) for number in range(250)]
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    good(alice.run("rooms"))
    server.requests.clear()
    brings(server, *(rubbish(BOB, device.identity, server) for device in server.devices[BOB] * 2))
    began = time.monotonic()
    said = good(alice.run("rooms"))[2]
    assert time.monotonic() - began < 20 and "more warnings" in said, said
    asked = [device for _, body in server.sent("/keys/claim") for device in body["one_time_keys"][BOB]]
    assert len(asked) == len(set(asked)) == 251 and claims(server) == 3
    for device in server.devices[BOB]:
        device.hear()
        assert device.dummies == 1
    server.devices[BOB][0] = Device(BOB, "BOBDEV")
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    assert f"device BOBDEV of {BOB} shows OTHER keys" in good(alice.run("rooms"))[2]


def greeted():
    """Bob could not read a letter of ours, and says so with an `m.dummy` in a new session. He gets the key of each room again with the next message there."""
    server, alice, bob = talk()
    other = "!work:chat.test"
    server.syncs.append(news(**{other: room(*joined(ALICE, BOB), encryption(), name("work"))}))
    for place in (ROOM, other):
        good(alice.run("send", place, text="with the old key"))
    server.requests.clear()
    bob.begin()
    brings(server, bob.write("m.dummy", {}))
    bob.readers.clear()
    # That is remembered from one call to the next.
    good(alice.run("rooms"))
    for place in (ROOM, other):
        good(alice.run("send", place, text="readable again"))
        bob.hear()
        assert bob.read(server.messages()[-1]) == "readable again"
    server.requests.clear()
    for place in (ROOM, other):
        good(alice.run("send", place, text="once more"))
    assert not server.letters()


def greeted_and_gone():
    """Bob says that he has lost our letters, which gives him the key again, and is banned, or his device is taken away, before we write. He still has the key
    from before, so what we write then is under a new one, whatever comes first."""
    for way in ("greets, then banned", "banned, then greets", "both at once", "greets, then taken away"):
        server, alice, bob = talk()
        carol = Friend(server, CAROL, "CAROLDEV", ROOM)
        server.devices[CAROL] = [carol]
        server.syncs.append(news(**{ROOM: room(*joined(CAROL))}))
        good(alice.run("send", ROOM, text="for both"))
        bob.hear()
        carol.hear()
        assert bob.read(server.messages()[-1]) == carol.read(server.messages()[-1]) == "for both"
        greeting = {"to_device": {"events": [bob.write("m.dummy", {})]}}
        gone = news(**{ROOM: room(timeline=membership("ban", BOB))})
        if way == "greets, then taken away":
            server.devices[BOB] = [Device(BOB, "OTHER")]
            gone = {"device_lists": {"changed": [BOB]}}
        turns = {"banned, then greets": [gone, greeting], "both at once": [{**greeting, **gone}]}.get(way, [greeting, gone])
        for turn in turns:
            server.syncs.append(turn)
            good(alice.run("rooms"))
        good(alice.run("send", ROOM, text="not for bob"))
        carol.hear()
        last = server.messages()[-1]
        assert carol.read(last) == "not for bob" and last["session_id"] not in bob.readers, way


def taken_away_meanwhile():
    """Bob takes a stolen phone off his list. The server says that his list has changed, and at first not what is on it: it fails, or his own server is away.
    The phone reads nothing more, whatever comes. In a room with others these go on reading, and it is said that Bob can't. Once the server answers, he can."""
    for failing in ((500, {}), (200, {"device_keys": {}, "failures": {"chat.test": {}}}), (200, {})):
        for others in ((), (CAROL,)):
            server = Server()
            phone, laptop = Friend(server, BOB, "PHONE", ROOM), Friend(server, BOB, "LAPTOP", ROOM)
            carol = [Friend(server, user, "CAROLDEV", ROOM) for user in others]
            server.devices = {BOB: [phone, laptop], **{CAROL: [device] for device in carol}}
            alice = Alice(PROGRAM, server)
            server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB, *others), encryption(), state("m.room.name", {"name": "family"}))}))
            good(alice.run("rooms"))
            good(alice.run("send", ROOM, text="first"))
            phone.hear()
            assert phone.read(server.messages()[-1]) == "first"
            before = len(server.messages())

            server.devices[BOB].remove(phone)
            server.syncs.append({"device_lists": {"changed": [BOB]}})
            honest = server.answer
            server.answer = lambda path, sent: {
                **honest(path, sent), "device_keys": {user: keys for user, keys in honest(path, sent)["device_keys"].items() if user != BOB},
                "failures": {"chat.test": {}}} if "/keys/query" in path and others else honest(path, sent)
            server.change = lambda path, status, answer: failing if "/keys/query" in path and not others else (status, answer)
            code, _, said = alice.run("send", ROOM, text="where we meet")
            if others:
                assert code == 0 and f"no device that can read it: {BOB}. The server does not say which devices these have now, so they get no key until it does: {BOB}\n" in said, (code, said)
                for device in carol:
                    device.hear()
                    assert device.read(server.messages()[-1]) == "where we meet"
            else:
                assert code == 3 and "did not say which devices these have now" in said and len(server.messages()) == before, (code, said)
            server.answer = honest
            server.honest()
            good(alice.run("send", ROOM, text="and when"))
            phone.hear()
            laptop.hear()
            assert laptop.read(server.messages()[-1]) == "and when"
            for message in server.messages()[before:]:
                assert message["session_id"] not in phone.readers, "the phone that was taken away reads on"


def own_devices_unknown():
    """The server says that our own devices have changed, and not which there are now. The tablet gets no key for what we write then, and we are told."""
    server = Server()
    bob, tablet = Friend(server, BOB, "BOBDEV", ROOM), Friend(server, ALICE, "TABLET", ROOM)
    server.devices = {BOB: [bob], ALICE: [tablet]}
    alice = Alice(PROGRAM, server)
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB), encryption(), state("m.room.name", {"name": "family"}))}))
    good(alice.run("rooms"))
    good(alice.run("send", ROOM, text="first"))
    tablet.hear()
    assert tablet.read(server.messages()[-1]) == "first"
    server.syncs.append({"device_lists": {"changed": [ALICE]}})
    honest = server.answer
    server.answer = lambda path, sent: {"device_keys": {}, "failures": {}} if "/keys/query" in path else honest(path, sent)
    said = good(alice.run("send", ROOM, text="second"))[2]
    assert f"but your other devices can't read it. The server does not say which devices these have now, so they get no key until it does: {ALICE}\n" in said, said
    for device in (bob, tablet):
        device.hear()
    assert bob.read(server.messages()[-1]) == "second" and server.messages()[-1]["session_id"] not in tablet.readers
    server.answer = honest
    good(alice.run("send", ROOM, text="third"))
    tablet.hear()
    assert tablet.read(server.messages()[-1]) == "third"
    # No terminal has shown the warning, so it comes again, but the server is not silent any more.
    said = good(alice.run("rooms"))[2]
    assert said.count("your other devices can't read it") == 1 and "does not say" not in said, said


def given_from_later_on():
    """Bob gives the lost key again before we ask, but only from the next message on, as matrix-rust-sdk does after an `m.dummy`. Then we still ask for the
    beginning."""
    server, alice, bob = talk()
    bob.sessions.clear()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    answer, bob.answer = bob.answer, lambda content: None
    hears(server, alice, bob, "the lost one")
    bob.hear()
    server.requests.clear()
    pass_hours(alice, 1.1)
    bob.turn_group()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    event = bob.say("the beginning", now())
    brings(server, *bob.mail())
    server.syncs[-1]["rooms"] = news(**{ROOM: room(timeline=[event])})["rooms"]
    # In the session of his own that he begins now, he gives the key as it is by now.
    bob.begin()
    bob.has_key = False
    event = bob.say("the rest", now())
    server.syncs[-1]["to_device"]["events"] += bob.mail()
    server.syncs[-1]["rooms"]["join"][ROOM]["timeline"]["events"].append(event)
    server.chunk = bob.events[::-1]
    shown = good(alice.run("read", ROOM))[1]
    assert "the rest" in shown and "before we got the key" in shown, shown
    bob.answer = answer
    bob.hear()
    brings(server, *bob.mail())
    shown = good(alice.run("read", ROOM))[1]
    assert "the beginning" in shown and "the rest" in shown, shown


def heals_itself():
    """Bob notices each time by himself that his letters are lost, and begins a new session before we do. His lost keys are asked for all the same, also after
    many times."""
    server, alice, bob = talk()
    for turn in range(14):
        server.requests.clear()
        bob.begin(text_of(vodozemac.Account().curve25519_key))
        bob.turn_group()
        event = bob.say(f"lost {turn}", now())
        bob.begin()
        bob.outbox.append(bob.write("m.dummy", {}))
        server.chunk = bob.events[::-1]
        server.syncs.append({"to_device": {"events": bob.mail()}, **news(**{ROOM: room(timeline=[event])})})
        good(alice.run("rooms"))
        bob.hear()
        brings(server, *bob.mail())
        assert f"lost {turn}" in good(alice.run("read", ROOM))[1] and not claims(server), turn
        pass_hours(alice, 1.1)


def false_answers():
    """A key that we did not ask for, or that is another's, is not taken."""
    server, alice, bob = talk()
    carol = Friend(server, BOB, "BOBPC", ROOM)
    server.devices[BOB].append(carol)
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    good(alice.run("rooms"))
    bob.sessions.clear()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    hears(server, alice, bob, "the lost one")
    bob.hear()
    (true_answer,) = bob.mail()
    exported = {"algorithm": MEGOLM, "room_id": ROOM, "session_id": bob.group.session_id, "session_key": bob.reader.export_at(0).to_base64(),
                "sender_key": bob.identity, "sender_claimed_ed25519_key": bob.signing, "forwarding_curve25519_key_chain": []}
    other = vodozemac.GroupSession()
    unasked = vodozemac.InboundGroupSession(other.session_key).export_at(0).to_base64()
    # From his other device, in the name of that one, and one that nobody asked for.
    brings(server, carol.write("m.forwarded_room_key", exported), carol.write("m.forwarded_room_key", {**exported, "sender_key": carol.identity}),
           bob.write("m.forwarded_room_key", {**exported, "session_id": other.session_id, "session_key": unasked}),
           bob.write("m.forwarded_room_key", {**exported, "session_key": unasked}))
    before = len(alice.state()["readers"])
    assert LOST in good(alice.run("read", ROOM))[1] and len(alice.state()["readers"]) == before
    brings(server, true_answer)
    assert "the lost one" in good(alice.run("read", ROOM))[1]


def refused_key():
    """Bob's device says that we do not get the key. Then we don't ask it for that one, whatever letters are lost."""
    server, alice, bob = talk()
    bob.turn_group()
    event = bob.say("not for alice", now())
    bob.mail()
    refusal = {"type": "m.room_key.withheld", "sender": BOB, "content": {
        "algorithm": MEGOLM, "room_id": ROOM, "session_id": bob.group.session_id, "sender_key": bob.identity, "code": "m.unverified"}}
    server.syncs.append({"to_device": {"events": [refusal, rubbish(BOB, bob.identity, server)]}, **news(**{ROOM: room(timeline=[event])})})
    good(alice.run("rooms"))
    bob.hear()
    assert bob.dummies == 1 and not bob.asked


def answer_for_another():
    """Mallory writes under the name of the session whose key Bob's lost letter had, is asked for it, and gives a false one. Bob's message still waits for his
    key, is not called changed, and is shown when he gives it."""
    server, alice, bob = talk()
    mallory = Friend(server, MALLORY, "EVIL", ROOM)
    server.devices[MALLORY] = [mallory]
    server.syncs.append(news(**{ROOM: room(*joined(MALLORY))}))
    good(alice.run("rooms"))
    bob.sessions.clear()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    brought(server, bob, "the lost one")
    squatting = mallory.say("anything", now())
    mallory.mail()
    squatting["content"]["session_id"] = bob.group.session_id
    server.syncs[-1]["to_device"]["events"].append(rubbish(MALLORY, mallory.identity, server))
    server.syncs[-1]["rooms"]["join"][ROOM]["timeline"]["events"].insert(0, squatting)
    good(alice.run("rooms"))
    mallory.hear()
    assert [asked["body"]["session_id"] for asked in mallory.asked] == [bob.group.session_id]
    false = bytearray(from_base64(vodozemac.InboundGroupSession(vodozemac.GroupSession().session_key).export_at(0).to_base64()))
    false[-32:] = from_base64(bob.group.session_id)
    brings(server, mallory.write("m.forwarded_room_key", {
        "algorithm": MEGOLM, "room_id": ROOM, "session_id": bob.group.session_id, "session_key": to_base64(false), "sender_key": mallory.identity,
        "sender_claimed_ed25519_key": mallory.signing, "forwarding_curve25519_key_chain": []}))
    shown = good(alice.run("read", ROOM))[1]
    assert f"{BOB} (can't be read yet: {LOST})" in shown, shown
    bob.hear()
    brings(server, *bob.mail())
    assert "the lost one" in alice.run("listen", limit=2)[1]


def says_nothing():
    """The first letter of a new session has no content, and the question names only what the server knows already."""
    server, alice, bob = talk()
    bob.sessions.clear()
    bob.begin(text_of(vodozemac.Account().curve25519_key))
    hears(server, alice, bob, "the lost one")
    ((_, name_of_it, content),) = [(user, device, content) for user, device, content in server.letters() if "ciphertext" in content]
    body = content["ciphertext"][bob.identity]
    message = vodozemac.PreKeyMessage.from_base64(body["body"])
    plain = json.loads(bob.account.create_inbound_session(vodozemac.Curve25519PublicKey.from_base64(content["sender_key"]), message)[1])
    assert name_of_it == "BOBDEV" and plain["type"] == "m.dummy" and plain["content"] == {} and plain["recipient"] == BOB, plain
    ((path, asked),) = server.sent("/m.room_key_request/")
    question = asked["messages"][BOB]["BOBDEV"]
    assert set(question) == {"action", "body", "request_id", "requesting_device_id"}
    assert question["body"] == {"algorithm": MEGOLM, "room_id": ROOM, "sender_key": bob.identity, "session_id": bob.group.session_id}


def told_again():
    """If a letter was read since, another one that can't be is news. But a device that sends both in turn is told of once an hour at most."""
    server, alice, bob = talk()
    told = 0
    for turn in range(10):
        brings(server, rubbish(BOB, bob.identity, server))
        brought(server, bob, f"fine {turn}")
        said = alice.run("listen", limit=2)[2]
        told += said.count(TOLD) + said.count(OVER)
    assert told == 1, told
    pass_hours(alice, 1.1)
    brings(server, rubbish(BOB, bob.identity, server))
    assert alice.run("listen", limit=2)[2].count(TOLD) == 1


def go_order(letter, bob):
    part = letter["content"]["ciphertext"][bob.alice]
    raw = from_base64(part["body"])
    assert part["type"] == 0 and [raw[i] for i in (1, 35, 69, 103)] == [10, 18, 26, 34]
    part["body"] = to_base64(raw[:35] + raw[69:103] + raw[35:69] + raw[103:])


def gomuks_order():
    """Go sends the three fixed fields in order 1, 3, 2. Two first letters may arrive in either order."""
    server, alice, bob = talk()
    try:
        bob.begin()
        letters = []
        events = []
        for text in ("first from Go", "also from Go"):
            bob.turn_group()
            events.append(bob.say(text, now()))
            letter, = bob.mail()
            go_order(letter, bob)
            letters.append(letter)
        server.chunk = events[::-1]
        server.syncs.append({"to_device": {"events": letters[::-1]}, **news(**{ROOM: room(timeline=events)})})
        _, shown, said = good(alice.run("read", ROOM))
        assert "first from Go" in shown and "also from Go" in shown, shown
        assert not server.letters() and TOLD not in said, said
    finally:
        server.server.shutdown()
        server.server.server_close()


def gomuks_stale():
    """Opening an incoming first letter does not refresh a stale list or agree to a new reader."""
    server, alice, bob = talk()
    try:
        alice.agrees = False
        bob.begin()
        bob.turn_group()
        event = bob.say("before the change", now())
        letter, = bob.mail()
        go_order(letter, bob)
        server.chunk = [event]
        server.syncs.append({"device_lists": {"changed": [BOB]}, "to_device": {"events": [letter]},
                             **news(**{ROOM: room(timeline=[event])})})
        server.change = lambda path, status, answer: (200, {"device_keys": {}}) if "/keys/query" in path else (status, answer)
        code, _, said = alice.run("send", ROOM, text="after the change")
        assert code == 3 and BOB in said, (code, said)
        assert "before the change" in good(alice.run("read", ROOM))[1]
        assert not server.messages() and not server.letters()
        server.honest()
        replacement = Friend(server, BOB, "NEW", ROOM)
        server.devices[BOB] = [replacement]
        said = good(alice.run("rooms"))[2]
        assert "device NEW" in said and not server.messages() and not server.letters(), said
        good(alice.run("agree", *question_in(said)))
        assert [(user, device) for user, device, _ in server.letters()] == [(BOB, "NEW")]
        replacement.hear()
        assert replacement.read(server.messages()[-1]) == "after the change"
    finally:
        server.server.shutdown()
        server.server.server_close()


SCENARIOS = [gomuks_order, gomuks_stale, old_copy_of_theirs, used_up_key, damaged_session, old_copy_of_ours, false_old_copy, false_old_copy_while_away, once_an_hour, listens_to_rubbish, quiet_friend, no_key_yet,
             strangers, new_device, gone_device, keeps_good_sessions, does_not_pile_up, cut_everywhere, saved_first, both_at_once, many_devices, greeted,
             greeted_and_gone, taken_away_meanwhile, own_devices_unknown, given_from_later_on, heals_itself, false_answers, refused_key, answer_for_another, says_nothing, told_again]

if __name__ == "__main__":
    wanted = sys.argv[2:]
    for scenario in SCENARIOS:
        if not wanted or scenario.__name__ in wanted:
            scenario()
            print(f"{scenario.__name__}: as expected", flush=True)
