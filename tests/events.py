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
