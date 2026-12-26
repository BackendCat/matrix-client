"""The machine reader keeps event boundaries, origin and unreadable entries."""
import json
import os
import pty
import subprocess
import sys
from made_up import Alice, Server, joined, plain, room, news, ALICE

server = Server()
try:
    client = Alice(os.path.abspath(sys.argv[1]), server)
    text = 'hello\n{"origin":"own"}\t\x1b[H\r\u202e\U0001f642'
    entries = [plain(text, "$one"), plain(text, "$two"), plain("gone", "$three")]
    entries[-1]["type"] = "m.room.encrypted"
    entries[-1]["content"] = {"algorithm": "unsupported"}
    channel = "!room:chat.test"
    server.syncs = [news(**{channel: room(*joined(ALICE), timeline=entries)})]
    server.chunk = entries[::-1]
    status, rows, error = client.run_once("events", channel, "3")
    assert status == 0, (status, error)
    assert rows.count("\n") == 3 and "\x1b" not in rows
    data = list(map(json.loads, rows.rstrip("\n").split("\n")))
    assert [item["event"] for item in data] == ["$one", "$two", "$three"]
    for event, item in zip(entries, data, strict=True):
        assert item["room"] == channel and item["sender"] == event["sender"]
        assert item["time"] == event["origin_server_ts"], item
    for item in data[:2]:
        assert item["origin"] == "open" and item["body"] == text
        assert item["kind"] == "text" and item["device"] is None
    assert data[-1]["kind"] == "unreadable" and data[-1]["body"] is None
    assert data[-1]["origin"] == "unknown"
    assert client.run_once("events", "room")[0] == 1
    assert client.run_once("events", "room", "3")[0] == 1
    master, slave = pty.openpty()
    try:
        before = len(server.requests)
        done = subprocess.run([client.program, "events", channel], env=client.environment,
                              stdout=slave, stderr=subprocess.PIPE, timeout=30)
        assert done.returncode == 1 and b"pipe events" in done.stderr
        assert len(server.requests) == before
    finally:
        os.close(slave)
        os.close(master)
    print("events: as expected")
finally:
    server.server.shutdown()
    server.server.server_close()


def withheld():
    from letters import talk, now, ROOM, BOB, MEGOLM
    server, client, bob = talk()
    try:
        for code in ("m.unverified", "m.blacklisted", "m.unauthorised", "m.unavailable", "local.test", "m.no_olm"):
            bob.turn_group()
            event = bob.say("not shared", now())
            bob.mail()
            content = {"algorithm": MEGOLM, "room_id": ROOM, "session_id": bob.group.session_id,
                       "sender_key": bob.identity, "code": code}
            if code == "m.no_olm":
                del content["room_id"], content["session_id"]
            refusal = {"type": "m.room_key.withheld", "sender": BOB, "content": content}
            server.syncs.append({"to_device": {"events": [refusal]}, **news(**{ROOM: room(timeline=[event])})})
            server.chunk = [event]
            status, rows, error = client.run_once("events", ROOM)
            assert status == 0, error
            row = json.loads(rows)
            assert row["event"] == event["event_id"]
            if code == "m.no_olm":
                # A device-wide notice cannot explain this particular session.
                assert row["kind"] == "no_key" and row["body"] is None, row
                continue
            assert row["kind"] == "withheld", row
            assert row["detail"] == code and row["body"] is None
        print("withheld: as expected")
    finally:
        server.server.shutdown()
        server.server.server_close()


withheld()


def restored():
    """An archived message with our own user id still has no trusted sender."""
    from backups import ROOM, good, restore, scene
    server, client, bob, owner, vault, backup, reader = scene()
    try:
        server.chunk[0]["sender"] = ALICE
        good(restore(client, vault))
        for _ in range(2):
            row = json.loads(good(client.run("events", ROOM))[1])
            assert row["origin"] == "backup" and row["device"] is None, row
            assert row["body"] == "before login" and row["sender"] == ALICE
        print("restored: as expected")
    finally:
        server.server.shutdown()
        server.server.server_close()


restored()


def failed_output():
    """Only a successful write of events can consume a new message."""
    from attacks import BOB, ROOM, good, scene
    server, client = scene()
    try:
        event = plain("retry me", "$full")
        server.syncs = [news(**{ROOM: room(*joined(ALICE, BOB), timeline=[event])})]
        server.chunk = [event]
        with open("/dev/full", "wb") as full:
            done = subprocess.run([client.program, "events", ROOM], env=client.environment,
                                  stdout=full, stderr=subprocess.PIPE, timeout=30)
        assert done.returncode == 1 and b"output can't be written" in done.stderr, done
        assert "1 new" in good(client.run("rooms"))[1]
        assert json.loads(good(client.run("events", ROOM))[1])["event"] == "$full"
        assert "1 new" not in good(client.run("rooms"))[1]
        print("failed_output: as expected")
    finally:
        server.server.shutdown()
        server.server.server_close()


failed_output()


def reaction_history():
    from attacks import BOB, ROOM, good, scene
    server, client, _ = scene(BOB)
    try:
        key = "no\n\x1b[2J"
        link = {"rel_type": "m.annotation", "event_id": "$one", "key": key}
        event = {**plain("", "$no", BOB), "type": "m.reaction", "content": {"m.relates_to": link}}
        removed = {**event, "event_id": "$removed", "unsigned": {"redacted_because": {}}}
        withdrawal = {**event, "event_id": "$gone", "type": "m.room.redaction", "content": {"redacts": "$no"}}
        server.chunk = [withdrawal, removed, event, plain("now?", "$one")]
        rows = list(map(json.loads, good(client.run("events", ROOM))[1].strip().split("\n")))
        assert [row["event"] for row in rows] == ["$one", "$no", "$removed", "$gone"], rows
        assert rows[1]["kind"] == "other" and rows[1]["body"] is None
        assert rows[1]["sender"] == BOB and rows[1]["origin"] == "open"
        assert rows[1]["detail"] == "reaction to $one: " + key
        assert rows[2]["detail"] == "removed"
        assert rows[3]["detail"] == "redaction of $no"
        lines = good(client.run("read", ROOM))[1]
        assert "reaction to $one: no" in lines and "redaction of $no" in lines and "\x1b" not in lines, lines
        edit = plain("!ping", "$fix", BOB, **{
            "m.relates_to": {"rel_type": "m.replace", "event_id": "$one"},
            "m.new_content": {"msgtype": "m.text", "body": "eight"}})
        server.chunk = [edit, plain("six", "$one", ALICE)]
        output = good(client.run("events", ROOM))[1]
        original, change = map(json.loads, output.strip().split("\n"))
        assert original["sender"] == ALICE and original["body"] == "six"
        assert change["sender"] == BOB and change["kind"] == "other" and change["body"] is None
        assert change["detail"] == "proposed edit to $one: eight"
        assert "!ping" not in output
        print("reaction_history: as expected")
    finally:
        server.server.shutdown()
        server.server.server_close()


reaction_history()
