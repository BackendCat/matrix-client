"""Measure a restore, its repeat, and a read after restart. Usage: tests/many_keys.py PROGRAM [COUNT]"""

import json
import resource
import sys
import time

import vodozemac as v

from backups import LABEL, ROOM, good, restore, scene


def measured(operation, call):
    begin = time.monotonic()
    result = good(call())
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    print(f"{operation} took {time.monotonic() - begin:.2f} s, peak so far {peak} KiB", flush=True)
    return result[1]


def exercise(total):
    server, alice, bob, owner, vault, backup, reader = scene()
    for _ in range(total - 1):
        session = v.InboundGroupSession(v.GroupSession().session_key)
        backup.add(ROOM, session.session_id, backup.entry(session, bob.identity, bob.signing))
    raw = json.dumps({"rooms": backup.rooms}, separators=(",", ":")).encode()
    print(f"{total} keys in {len(raw)} bytes", flush=True)
    server.change = lambda path, status, reply: (status, raw if "/room_keys/keys?" in path else reply)
    assert f"{total} room keys restored" in measured("restore", lambda: restore(alice, vault, limit=1200))
    assert f"{total} left unchanged" in measured("repeat", lambda: restore(alice, vault, limit=1200))
    assert len(alice.state()["archive"]) == total
    assert LABEL in measured("read", lambda: alice.run("read", ROOM, limit=300))


if __name__ == "__main__":
    exercise(int(sys.argv[2]) if len(sys.argv) > 2 else 50000)
