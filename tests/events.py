"""The machine reader keeps event boundaries, origin and unreadable entries."""
import json
import os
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
    for item in data[:2]:
        assert item["origin"] == "open" and item["body"] == text
        assert item["kind"] == "text" and item["device"] is None
    assert data[-1]["kind"] == "unreadable" and data[-1]["body"] is None
    assert data[-1]["origin"] == "unknown"
    assert client.run_once("events", "room")[0] == 1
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
