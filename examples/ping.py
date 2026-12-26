"""Poll one quiet room. Usage: python3 ping.py /absolute/path/to/matrix '!room:id' [--once]"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

if len(sys.argv) < 3:
    raise SystemExit(__doc__)
program, room, *options = sys.argv[1:]
if not os.path.isabs(program) or not room.startswith("!") or options not in ([], ["--once"]):
    raise SystemExit(__doc__)
os.umask(0o077)
login = Path(os.environ["MATRIX_CLIENT_FOLDER"]).resolve()
folder = Path(os.environ["MATRIX_PING_FOLDER"]).resolve()
if folder.is_relative_to(login) or login.is_relative_to(folder):
    raise SystemExit("Keep the reply records separate from the login.")
lock = (folder / "ping.lock").open("a")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
db = sqlite3.connect(folder / "ping.sqlite")
db.execute("CREATE TABLE IF NOT EXISTS replies(room, event, state, PRIMARY KEY(room, event))")
db.execute("CREATE TABLE IF NOT EXISTS last(room PRIMARY KEY, event)")


def call(*args, text=""):
    result = subprocess.run([program, *args], input=text.encode(), stdout=subprocess.PIPE, timeout=90)
    if result.returncode:
        raise SystemExit(f"{args[0]} exited {result.returncode}. Check waiting and history before restarting.")
    return result.stdout


def poll():
    # History survives read marks. Split at LF only, even in Unicode text.
    events = [json.loads(row) for row in call("events", room, "100").split(b"\n") if row]
    if any(e["room"] != room for e in events):
        raise SystemExit("Unexpected room")
    previous = db.execute("SELECT event FROM last WHERE room=?", (room,)).fetchone()
    if not previous and len(events) == 100:
        print("First poll covers only the latest 100 messages.", file=sys.stderr)
    if previous and previous[0] not in {e["event"] for e in events}:
        raise SystemExit("History gap. Inspect the room before continuing.")
    if not previous and events:
        with db:
            db.execute("INSERT INTO last VALUES (?,?)", (room, events[0]["event"]))
    own = {e["body"] for e in events if e["origin"] == "own" and e["kind"] == "text"}
    for (event,) in db.execute("SELECT event FROM replies WHERE room=? AND state='pending'", (room,)).fetchall():
        if reply(event) not in own:
            raise SystemExit(f"Reply uncertain for {event!a}. Check waiting and history. An older login copy can erase an unsent draft. No automatic resend.")
        finish(event)
    for e in events:
        if e["kind"] not in ("text", "other"):
            print("Cannot read", ascii(e["event"]), ascii(e["kind"]), file=sys.stderr)
        # A ping carries no authority. Never run commands or return private data.
        if e["origin"] != "unverified" or e["kind"] != "text" or e["body"] != "!ping":
            continue
        event = e["event"]
        with db:
            inserted = db.execute("INSERT OR IGNORE INTO replies VALUES (?,?,'pending')", (room, event))
        if inserted.rowcount:
            call("send", room, text=reply(event))
            finish(event)
    if events:
        with db:
            db.execute("INSERT OR REPLACE INTO last VALUES (?,?)", (room, events[-1]["event"]))


def reply(event):
    return "pong " + hashlib.sha256((room + "\0" + event).encode()).hexdigest()


def finish(event):
    with db:
        db.execute("UPDATE replies SET state='sent' WHERE room=? AND event=?", (room, event))


while True:
    poll()
    if options:
        break
    time.sleep(10)
