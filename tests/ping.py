"""The example answers once, stops on an uncertain send and warns about gaps."""
import fcntl
import hashlib
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from histories import Alice, BOB, CLOSED, PROGRAM, World
from questions import question_in

example = Path(__file__).resolve().parents[1] / "examples/ping.py"


def poll():
    return subprocess.run([sys.executable, example, PROGRAM, CLOSED, "--once"], env=client.environment,
                          capture_output=True, timeout=60)


def sent():
    return len(world.messages())


world = World(random.Random(19))
client = Alice(PROGRAM, world)
records = tempfile.TemporaryDirectory()
client.environment["MATRIX_PING_FOLDER"] = records.name
try:
    world.write(CLOSED, BOB, "m.room.message", {"msgtype": "m.text", "body": "!ping"})
    world.bob_says("hello\n!ping")
    assert poll().returncode == 0 and not sent()
    world.bob_says("!ping")
    with (Path(records.name) / "ping.lock").open("a") as locked:
        fcntl.flock(locked, fcntl.LOCK_EX)
        assert poll().returncode != 0 and not sent()
    event = world.log[-1][1]["event_id"]
    state = Path(client.folder) / "state"
    before = state.read_bytes()
    first = poll()
    assert first.returncode and b"send exited 4" in first.stderr and not sent(), first
    assert b"erase unsent drafts" in first.stderr
    # Only the separate reply record survives an old copy of the login.
    current = state.read_bytes()
    assert len(client.waiting()) == 1
    state.write_bytes(before)
    assert not client.waiting()
    stopped = poll()
    assert stopped.returncode and b"Reply uncertain" in stopped.stderr and not sent()
    assert event.encode() in stopped.stderr and b"unsent draft" in stopped.stderr, stopped
    state.write_bytes(current)
    assert b"Reply uncertain" in poll().stderr and not sent()
    assert client.run("agree", *question_in(first.stderr.decode()))[0] == 0
    assert sent() == 1
    expected = "pong " + hashlib.sha256((CLOSED + "\0" + event).encode()).hexdigest()
    assert world.bob.read(world.messages()[0]) == expected
    # The answer arrived before the bot saved its success. Restart twice.
    for _ in range(2):
        assert poll().returncode == 0 and sent() == 1
    db = sqlite3.connect(Path(records.name) / "ping.sqlite")
    assert db.execute("SELECT state FROM replies").fetchall() == [("sent",)]
    db.close()
    world.bob_says("!ping")
    assert poll().returncode == 0 and sent() == 2
    for i in range(101):
        world.bob_says(str(i))
    world.bob_says("!ping")
    assert b"History gap" in poll().stderr and sent() == 2
    print("ping: as expected")
finally:
    world.server.shutdown()
    world.server.server_close()
    records.cleanup()
    shutil.rmtree(client.folder)
