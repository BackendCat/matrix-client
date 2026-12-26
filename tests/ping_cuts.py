"""Kill the bot at its writes. Count accepted events across two restarts."""
import os
from pathlib import Path
import random
import runpy
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile


def cut_bot(point, script, *args):
    # Run the example unchanged. Use real SQLite transactions and the real CLI.
    def cut(here):
        if here == point:
            os.kill(os.getpid(), signal.SIGKILL)

    class Connection(sqlite3.Connection):
        def execute(self, sql, *values):
            self.operation = sql.split(" VALUES")[0].split(" SET")[0].split("(")[0]
            result = super().execute(sql, *values)
            if sql.startswith("CREATE"):
                cut(self.operation)
            elif self.in_transaction:
                cut("before " + self.operation)
            return result

        def __exit__(self, *exc):
            result = super().__exit__(*exc)
            cut("after " + self.operation)
            return result

    connect, run = sqlite3.connect, subprocess.run
    sqlite3.connect = lambda path: connect(path, factory=Connection)

    def call(argv, **kwargs):
        result = run(argv, **kwargs)
        assert result.returncode == 0, result.returncode
        cut("after " + argv[1])
        return result

    subprocess.run = call
    sys.argv = [script, *args]
    runpy.run_path(script, run_name="__main__")


def check(point):
    from histories import Alice, CLOSED, PROGRAM, World
    world = World(random.Random(19))
    client = Alice(PROGRAM, world)
    try:
        assert client.run("send", CLOSED, text="ready")[0] == 0
        world.bob_says("!ping")
        before = len(world.names)
        with tempfile.TemporaryDirectory() as records:
            env = dict(client.environment, MATRIX_PING_FOLDER=records)
            script = Path(__file__).resolve().parents[1] / "examples/ping.py"
            args = [script, PROGRAM, CLOSED, "--once"]
            killed = subprocess.run([sys.executable, __file__, "--cut", point, *args],
                                    capture_output=True, timeout=45, env=env)
            assert killed.returncode == -signal.SIGKILL, (point, killed)
            uncertain = point == "after INSERT OR IGNORE INTO replies"
            for _ in range(2):
                poll = subprocess.run([sys.executable, *args], capture_output=True, timeout=45, env=env)
                if uncertain:
                    assert poll.returncode and b"Reply uncertain" in poll.stderr, poll
                else:
                    assert poll.returncode == 0, poll
                assert len(world.names) - before == int(not uncertain), point
            print(point, "->", "stopped with no reply" if uncertain else "one reply", flush=True)
    finally:
        world.server.shutdown()
        world.server.server_close()
        shutil.rmtree(client.folder)


if sys.argv[1] == "--cut":
    cut_bot(*sys.argv[2:])
else:
    for table in ("replies", "last"):
        check("CREATE TABLE IF NOT EXISTS " + table)
    check("after events")
    for write in ("INSERT INTO last", "INSERT OR IGNORE INTO replies", "UPDATE replies", "INSERT OR REPLACE INTO last"):
        for when in ("before", "after"):
            check(when + " " + write)
    check("after send")
