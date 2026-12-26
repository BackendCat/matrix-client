"""Measure a restore, its repeat, and a read after restart. Usage: tests/many_keys.py PROGRAM [COUNT]"""

import json
import resource
import sys
import time

import vodozemac as v

from backups import LABEL, ROOM, good, restore, scene
from made_up import text_of


def measured(operation, call):
    begin = time.monotonic()
    result = good(call())
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    print(f"{operation} took {time.monotonic() - begin:.2f} s, peak so far {peak} KiB", flush=True)
    return result[1]


def exercise(total):
    server, alice, bob, owner, vault, backup, reader = scene()
    expected = {text_of(reader.export_at(0))}
    for _ in range(total - 1):
        session = v.InboundGroupSession(v.GroupSession().session_key)
        expected.add(text_of(session.export_at(0)))
        backup.add(ROOM, session.session_id, backup.entry(session, bob.identity, bob.signing))
    raw = json.dumps({"rooms": backup.rooms}, separators=(",", ":")).encode()
    print(f"{total} keys in {len(raw)} bytes", flush=True)
    server.change = lambda path, status, reply: (status, raw if "/room_keys/keys?" in path else reply)
    assert f"{total} room keys restored" in measured("restore", lambda: restore(alice, vault, limit=1200))
    assert f"{total} were here already" in measured("repeat", lambda: restore(alice, vault, limit=1200))
    assert LABEL in measured("read", lambda: alice.run("read", ROOM, limit=300))
    saved = alice.state()["archive"]
    assert len(saved) == len(expected) == total
    for entry in saved:
        assert entry["room"] == ROOM and entry["identity"] == bob.identity and entry["signing"] == bob.signing
        expected.remove(entry["session"])
    assert not expected


if __name__ == "__main__":
    exercise(int(sys.argv[2]) if len(sys.argv) > 2 else 50000)
