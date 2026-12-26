"""A login of a released version goes on with this one. It needs no real server. Usage: tests/upgrades.py PROGRAM RELEASED"""

import os
import sys

from attacks import BOB, CAROL, ROOM, good, reads, refused
from letters import brings, rubbish
from made_up import *

NEW, OLD = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])


def begun():
    """A login of the old program in a room with Bob, who has a master key and two devices. Bob and both are agreed to, and one message waits."""
    server = Server()
    owner = server.identities[BOB] = Identity(BOB)
    phone, pc = Device(BOB, "BOBDEV").signed_by(owner), Device(BOB, "BOBPC")
    server.devices = {BOB: [phone, pc]}
    alice = Alice(OLD, server)
    assert alice.login[0] == 0, alice.login
    server.syncs.append(news(**{ROOM: room(*joined(ALICE, BOB), encryption(), name("family"))}))
    good(alice.run("send", ROOM, text="one"))
    assert reads(phone, server) == reads(pc, server) == "one"
    server.cut = lambda path: "/send" in path
    refused(alice.run("send", ROOM, text="two"))
    server.honest()
    server.requests.clear()
    alice.agrees = False
    return server, alice, owner, phone, pc


def goes_on():
    """Nobody is asked about again, what waited arrives, and the keys of people are asked for before anything goes out."""
    server, alice, owner, phone, pc = begun()
    before = alice.state()
    alice.program = NEW
    assert len(alice.waiting()) == 1
    said = good(alice.run("rooms"))[2]
    after = alice.state()
    if "agreements" in before:
        assert after["agreements"] == before["agreements"], after["agreements"]
    assert reads(phone, server) == reads(pc, server) == "two" and question_in(said) is None, said
    is_new_version = after["version"] > before["version"]
    assert after["version"] >= before["version"] and after["owners"][0]["master"] == owner.master.public and after["own_master"] is None
    paths = [path for path, _ in server.requests]
    asked = {user for path, body in server.requests[:[("/send/" in path) for path in paths].index(True)] if "/keys/query" in path for user in body["device_keys"]}
    # Since 0.3.0 the state has them.
    assert asked == (set() if "owners" in before else {ALICE, BOB}), asked
    keys = lambda state: {(device["user"], device["id"], str(device["object"]["keys"])) for device in state["devices"]}
    assert keys(before) <= keys(after)
    alice.program = OLD
    if is_new_version:
        refused(alice.run("rooms"))
        assert alice.state() == after


def goes_back():
    """Since 0.3.1 the version of the state is the same, so that one can go back to it, whatever there is of lost letters. What it does not know, it forgets."""
    server, alice, owner, phone, pc = begun()
    old = alice.state()
    if old["version"] < 4:
        return
    alice.program = NEW
    server.change = lambda path, status, answer: None if "/sendToDevice/" in path else (status, answer)
    brings(server, rubbish(BOB, phone.identity, server))
    good(alice.run("rooms"))
    kept = alice.state()
    assert kept["losses"] and kept["renewals"] and kept["errands"] and kept["letter_warnings"], kept
    server.honest()
    for program in (OLD, NEW):
        server.requests.clear()
        alice.program = program
        warned = "can't be read here" in good(alice.run("rooms"))[2]
        assert warned == ("letter_warnings" in old), program
        server.requests.clear()  # The preceding call can have sent a dummy to repair Olm.
        alice.agrees = True
        good(alice.run("send", ROOM, text=f"by {program}"))
        assert reads(phone, server) == f"by {program}"
        for field in ("losses", "renewals", "errands", "letter_warnings"):
            assert (field in alice.state()) == (program == NEW or field in old), field


def no_master_is_agreed_to():
    """A device that Bob signs later comes with a question about his master key, which nobody has seen before. A login of 0.3.0 has its answer."""
    server, alice, owner, phone, pc = begun()
    if "owners" in alice.state():
        return
    alice.program = NEW
    server.devices[BOB].append(Device(BOB, "BOBTAB").signed_by(owner))
    server.syncs.append({"device_lists": {"changed": [BOB]}})
    said = good(alice.run("rooms"))[2]
    row = f"{BOB}, with every device that they sign, master key {owner.master.public}. They have a master key now"
    assert row in said and f"    {BOB}, device BOBTAB, key " in said and "BOBPC" not in said, said
    assert not server.messages() and not server.letters()
    good(alice.run("agree", *question_in(said)))
    assert reads(phone, server) == "two" and {device for _, device, _ in server.letters()} >= {"BOBTAB"}


def signs_itself():
    """The old login can be signed as a new one can."""
    server, alice, owner, phone, pc = begun()
    alice.program = NEW
    me = server.identities[ALICE] = Identity(ALICE)
    vault = Vault(me)
    server.account_data = vault.entries
    assert "this device is verified" in good(alice.run("verify", text=vault.recovery_key + "\n"))[1]
    assert alice.state()["own_master"] == me.master.public


def restored_keys():
    """An older program cannot silently lose restored keys by saving a state it only partly understands."""
    from backups import good, restore, scene
    server, alice, bob, owner, vault, backup, reader = scene()
    good(restore(alice, vault))
    before = alice.state()
    alice.program = OLD
    refused(alice.run("rooms"))
    assert alice.state() == before


for scenario in (goes_on, goes_back, no_master_is_agreed_to, signs_itself, restored_keys):
    scenario()
    print(f"{scenario.__name__}: as expected", flush=True)
