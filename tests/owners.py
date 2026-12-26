"""What a lying server does with the keys by which people sign their devices, and how `verify` signs this one. It needs no real server.
Usage: tests/owners.py PROGRAM [NAME...]"""

import os
import pty
import re
import subprocess
import sys

from Crypto.Signature import eddsa

from attacks import BOB, CAROL, MALLORY, PROGRAM, ROOM, good, reads, refused, scene
from made_up import *

OTHER_ROOM = "!work:chat.test"


def is_signature(text, key, tree):
    """Whether it is one of the tree under the public key, both in Base64."""
    bare = {name: value for name, value in tree.items() if name not in ("signatures", "unsigned")}
    public = eddsa.import_public_key(from_base64(key))
    try:
        eddsa.new(public, "rfc8032").verify(canonical(bare), from_base64(text))
    except ValueError:
        return False
    return True


def changed(server, *users):
    """The next sync says that they have other devices or keys now."""
    server.syncs.append({"device_lists": {"changed": list(users)}})


def scene_with_owner(*guests):
    """The scene in which Bob has a master key that has signed his device, and Alice agreed to it."""
    server, alice, bob, *others = scene(BOB, *guests)
    owner = server.identities[BOB] = Identity(BOB)
    bob.signed_by(owner)
    asked = Alice.run_once(alice, "send", ROOM, text="one")
    good(alice.run("agree", *question_in(refused(asked, 4))))
    assert reads(bob, server) == "one"
    alice.agrees = False
    server.requests.clear()
    return server, alice, owner, bob, *others


def scene_with_vault(**settings):
    """The scene in which Alice has a master key and keeps her keys in her account."""
    server, alice, bob = scene(BOB)
    me = server.identities[ALICE] = Identity(ALICE)
    vault = Vault(me, **settings)
    server.account_data = vault.entries
    return server, alice, bob, me, vault


def verify(alice, vault, **settings):
    return alice.run("verify", text=vault.recovery_key + "\n", **settings)


def nothing_went_out(server):
    assert not server.letters() and not server.messages() and not server.sent("/keys/claim"), server.requests


# ---- The device of this program


def signed_device():
    """`verify` sends one signature, by the self-signing key, of just what this device has published. The recovery key and what it opens stay here."""
    server, alice, bob, me, vault = scene_with_vault()
    published = dict(server.alice_keys)
    server.requests.clear()
    _, shown, said = good(verify(alice, vault))
    (_, body), = server.sent("/keys/signatures/upload")
    signatures = body[ALICE]["ALICEDEV"].pop("signatures")
    assert body == {ALICE: {"ALICEDEV": {name: value for name, value in published.items() if name != "signatures"}}}, body
    assert list(signatures) == [ALICE] and list(signatures[ALICE]) == [f"ed25519:{me.self_signing.public}"], signatures
    assert is_signature(signatures[ALICE][f"ed25519:{me.self_signing.public}"], me.self_signing.public, published)
    assert "this device is verified" in shown and f"your master key is {me.master.public}. It has signed this device" in shown, shown
    with open(alice.folder + "/state") as file:
        everything = file.read() + shown + said + str(server.requests)
    secrets = [vault.key, me.self_signing.seed, me.master.seed]
    for secret in [vault.recovery_key, vault.recovery_key.replace(" ", ""), *map(to_base64, secrets), *(key.hex() for key in secrets)]:
        assert secret not in everything, "a secret is out"
    server.requests.clear()
    shown = good(verify(alice, vault))
    assert "verified before" in shown[1] and "signed already" in shown[2] and not server.sent("/keys/signatures"), shown
    # In the output that people look at together.
    good(alice.run("send", ROOM, text="one"))
    assert f"your master key is {me.master.public}. It has signed this device" in good(alice.run("agree", ROOM))[1]


def not_signed():
    """Each way to fail has a sentence and the status 1, signs nothing, and leaves a state from which the same call works later."""
    def without(*names):
        return lambda server, vault, me: [server.account_data.pop(name) for name in names]

    def put(name, **parts):
        return lambda server, vault, me: server.account_data.update({name: {**server.account_data[name], **parts}})

    def false_text(server, vault, me):
        vault.recovery_key = vault.recovery_key[:-1] + ("1" if vault.recovery_key[-1] != "1" else "2")

    def passphrase(server, vault, me):
        put(about, passphrase={"algorithm": "m.pbkdf2", "salt": "salt", "iterations": 500000})(server, vault, me)
        vault.recovery_key = "correct horse battery staple"

    def other_key(server, vault, me):
        vault.recovery_key = recovery_text(os.urandom(32))

    def other_key_unchecked(server, vault, me):
        server.account_data[about] = {"algorithm": Vault.ALGORITHM}
        other_key(server, vault, me)

    def turned_bit(server, vault, me):
        """The initial value is under no code, so only a comparison shows that another key came out."""
        part = server.account_data["m.cross_signing.self_signing"]["encrypted"][Vault.ID]
        iv = bytearray(from_base64(part["iv"]))
        iv[15] ^= 1
        part["iv"] = to_base64(iv)

    def other_identity(server, vault, me):
        server.identities[ALICE] = Identity(ALICE)

    def other_self_signing(server, vault, me):
        me.self_signing = SigningKey()

    def other_master(server, vault, me):
        """The server's master key has signed the right self-signing key."""
        me.master = SigningKey()

    def nobody(server, vault, me):
        del server.identities[ALICE]

    def unsigned_self_signing(server, vault, me):
        me.answers = lambda: {"master_keys": me.master.shown(ALICE, "master"), "self_signing_keys": me.self_signing.shown(ALICE, "self_signing")}

    about, key = f"m.secret_storage.key.{Vault.ID}", "m.cross_signing.self_signing"
    for spoil, sentence in (
            (nobody, "Turn on cross-signing in another client"),
            (unsigned_self_signing, "Turn on cross-signing in another client"),
            (without("m.secret_storage.default_key"), "no secret storage"),
            (without(about), "no secret storage"),
            (without(key), "has no self-signing key"),
            (put(key, encrypted={}), "has no self-signing key"),
            (put(key, encrypted={Vault.ID: {"iv": "AAAA"}}), "can't read"),
            (put(about, algorithm="m.other"), "can't read"),
            (false_text, "no recovery key, or a character"),
            (passphrase, "with a passphrase, which this program does not take"),
            (other_key, "does not open your secret storage"),
            (other_key_unchecked, "does not open your secret storage"),
            (turned_bit, None),
            (other_identity, "self-signing key in your secret storage is NOT the one"),
            (other_self_signing, "self-signing key in your secret storage is NOT the one"),
            (other_master, "master key in your secret storage is NOT the one")):
        server, alice, bob, me, vault = scene_with_vault()
        right = copy.deepcopy(server.account_data), vault.recovery_key, me.master, me.self_signing
        spoil(server, vault, me)
        said = refused(verify(alice, vault), 1)
        assert (sentence or "Nothing was signed") in said and "Nothing was signed" in said, (sentence, said)
        assert vault.recovery_key not in said, said
        assert not server.sent("/keys/signatures") and alice.state()["own_master"] is None, sentence
        server.account_data, vault.recovery_key, me.master, me.self_signing = right
        me.__dict__.pop("answers", None)
        server.identities[ALICE] = me
        changed(server, ALICE)
        assert "this device is verified" in good(verify(alice, vault))[1]


def not_taken():
    """A signature that the server refuses, also with the status 200, or takes and does not show, is not called one."""
    def failure(path, status, answer):
        failures = {ALICE: {"ALICEDEV": {"errcode": "M_INVALID_SIGNATURE", "error": "no good"}}}
        return (200, {"failures": failures}) if "/keys/signatures" in path else (status, answer)

    def refusal(path, status, answer):
        return (400, {"errcode": "M_UNKNOWN", "error": "no good"}) if "/keys/signatures" in path else (status, answer)

    for lie, sentence in (failure, "does not take the signature"), (refusal, "no good"), (None, "does not show it"):
        server, alice, bob, me, vault = scene_with_vault()
        published = server.alice_keys

        def forget(path, status, answer):
            server.alice_keys = published
            return status, answer

        server.change = lie or forget
        if lie:
            kept = server.answer
            server.answer = lambda path, sent: {} if "/keys/signatures" in path else kept(path, sent)
        said = refused(verify(alice, vault), 1)
        assert sentence in said and alice.state()["own_master"] is None, said
        server.honest()
        if lie:
            server.answer = kept
        assert "this device is verified" in good(verify(alice, vault))[1]


def cut_while_signing():
    """The connection may end at any request, before the server did what it asks for or after that. The same call then goes on."""
    server, alice, bob, me, vault = scene_with_vault()
    server.requests.clear()
    good(verify(alice, vault))
    count = len(server.requests)
    assert count >= 7, server.requests
    for at in range(count):
        for is_done in (False, True):
            server, alice, bob, me, vault = scene_with_vault()
            good(alice.run("rooms"))
            server.requests.clear()
            answer = server.answer
            server.cut = lambda path: len(server.requests) == at + 1
            if is_done:
                def cut(path):
                    is_last = len(server.requests) == at + 1
                    if is_last:
                        answer(*server.requests[-1])
                    return is_last
                server.cut = cut
            outcome = verify(alice, vault)
            assert outcome[0] == 1 or "is verified" in outcome[1], (at, outcome)
            server.honest()
            shown = good(verify(alice, vault))[1]
            assert "verified" in shown and alice.state()["own_master"] == me.master.public, (at, shown)


def hidden_key():
    """In a terminal the program refuses to read a recovery key that everyone sees, and the script beside it hides it."""
    hidden_key_for("verify", scene_with_vault, b"is verified")


def hidden_key_for(task, prepare, success):
    script = os.path.join(os.path.dirname(__file__), "../programs/matrix/matrix.sh")
    for command, works in (PROGRAM, False), (script, True):
        server, alice, bob, me, vault, *_ = prepare()
        ours, theirs = pty.openpty()
        environment = {**alice.environment, "MATRIX": PROGRAM, "PATH": os.environ["PATH"]}
        running = subprocess.Popen([command, task], stdin=theirs, stdout=theirs, stderr=theirs, env=environment)
        os.close(theirs)
        screen, is_typed = b"", False
        try:
            while part := os.read(ours, 65536):
                screen += part
                if b"recovery key: " in screen and not is_typed:
                    os.write(ours, vault.recovery_key.encode() + b"\n")
                    is_typed = True
        except OSError:
            pass
        os.close(ours)
        assert (running.wait(timeout=60) == 0) == (success in screen) == is_typed == works, screen
        assert vault.recovery_key.encode() not in screen, "it was shown"


def own_devices():
    """After `verify`, the devices that this user signed read everywhere without a question, and any other one is asked about."""
    server, alice, bob, me, vault = scene_with_vault()
    server.syncs[0]["rooms"]["join"][OTHER_ROOM] = room(*joined(ALICE, BOB), encryption(), name("work"))
    tablet, phone = Device(ALICE, "TABLET").signed_by(me), Device(ALICE, "PHONE")
    server.devices[ALICE] = [tablet, phone]
    alice.agrees = False
    # Before that, the server's word is all that speaks for the master key.
    said = refused(alice.run("send", ROOM, text="one"), 4)
    assert "you, device TABLET" in said and "you, device PHONE" in said, said
    shown = good(verify(alice, vault))[1]
    assert f"device TABLET, key {tablet.signing}" in shown and "PHONE" not in shown, shown
    for room_id in (ROOM, OTHER_ROOM):
        said = good(alice.run("agree", room_id))[1]
        assert "you, device TABLET" not in said.split("you agreed")[0], said
        assert "you, device PHONE" in said and f"    {BOB}" in said, said
        good(alice.run("agree", *question_in(said)))
        server.requests.clear()
        good(alice.run("send", room_id, text="two"))
    laptop = Device(ALICE, "LAPTOP").signed_by(me)
    server.devices[ALICE].append(laptop)
    changed(server, ALICE)
    server.requests.clear()
    _, _, said = good(alice.run("send", ROOM, text="three"))
    assert "LAPTOP" not in said and reads(laptop, server) == "three", said


def replaced_own_master():
    """If the server shows another master key for this user, `verify` stands for nothing any more, and that is said."""
    for is_back in (False, True):
        server, alice, bob, me, vault = scene_with_vault()
        good(verify(alice, vault))
        good(alice.run("send", ROOM, text="one"))
        alice.agrees = False
        evil = server.identities[ALICE] = Identity(ALICE)
        server.devices[ALICE] = [Device(ALICE, "EVIL").signed_by(evil)]
        changed(server, ALICE)
        server.requests.clear()
        said = refused(alice.run("send", ROOM, text="two"), 4)
        assert "YOUR master key is ANOTHER ONE" in said and "you, device EVIL" in said, said
        nothing_went_out(server)
        assert "NOT shown to be yours" in good(alice.run("agree", ROOM))[1]
        assert "NOT the one" in refused(verify(alice, vault), 1)
        good(alice.run("drop", *alice.waiting()))
        if is_back:
            server.identities[ALICE] = me
            changed(server, ALICE)
            said = refused(alice.run("send", ROOM, text="three"), 4)
            assert "you, device EVIL" in said, said


def unproved_master():
    """Without the master key in the storage this device is signed all the same, but nothing says that the master key is this user's."""
    server, alice, bob, me, vault = scene_with_vault(has_master=False)
    server.devices[ALICE] = [Device(ALICE, "TABLET").signed_by(me)]
    shown = good(verify(alice, vault))[1]
    assert "NOT shown to be yours" in shown and "It has signed this device" in shown and "asked about each" in shown, shown
    assert alice.state()["own_master"] is None
    alice.agrees = False
    assert "you, device TABLET" in refused(alice.run("send", ROOM, text="one"), 4)


def lost_signature():
    """Only what the server shows now counts for this device, though a signature that it showed before is remembered."""
    server, alice, bob, me, vault = scene_with_vault()
    published = server.alice_keys
    good(verify(alice, vault))
    server.alice_keys = published
    changed(server, ALICE)
    good(alice.run("send", ROOM, text="one"))
    assert "It has NOT signed this device" in good(alice.run("agree", ROOM))[1]
    server.requests.clear()
    shown = good(verify(alice, vault))[1]
    assert "this device is verified" in shown and "It has signed this device" in shown and len(server.sent("/keys/signatures")) == 1, shown

    def without(kind, name=None):
        """The server's answers lack this, though it takes the signature."""
        def lie(path, status, answer):
            if "/keys/query" in path:
                answer = copy.deepcopy(answer)
                part = answer[kind] if name is None else answer[kind][ALICE]
                part.pop(name or ALICE, None)
            return status, answer
        return lie

    for lie in without("device_keys", "ALICEDEV"), without("device_keys"), without("master_keys"), without("self_signing_keys"):
        server.change = lie
        server.requests.clear()
        said = refused(verify(alice, vault), 1)
        assert "so this device is NOT verified" in said and len(server.sent("/keys/signatures")) == 1, said
        shown = good(alice.run("agree", ROOM))[1]
        assert "It has NOT signed this device" in shown, shown
        server.honest()
        # The server has it since then.
        assert "this device was verified before" in good(verify(alice, vault))[1]


def other_master_without_proof():
    """After the storage has shown which master key is the person's, another one needs the same proof: nothing is signed under it."""
    server, alice, bob, me, vault = scene_with_vault()
    good(verify(alice, vault))
    other = server.identities[ALICE] = Identity(ALICE)
    weak = Vault(other, has_master=False)
    server.account_data = weak.entries
    changed(server, ALICE)
    server.requests.clear()
    said = refused(verify(alice, weak), 1)
    assert "ANOTHER master key than the one that matrix verify found to be yours" in said and "Nothing was signed" in said, said
    assert not server.sent("/keys/signatures") and alice.state()["own_master"] == me.master.public
    strong = Vault(other)
    server.account_data = strong.entries
    assert "this device is verified" in good(verify(alice, strong))[1] and alice.state()["own_master"] == other.master.public


# ---- The devices of others


def one_question():
    """A person is agreed to once, by the master key. The devices that it vouches for come with it, now and later, and only in that room."""
    server, alice, bob = scene(BOB)
    server.syncs[0]["rooms"]["join"][OTHER_ROOM] = room(*joined(ALICE, BOB), encryption(), name("work"))
    owner = server.identities[BOB] = Identity(BOB)
    server.devices[BOB] = [bob.signed_by(owner), Device(BOB, "BOBPC").signed_by(owner)]
    alice.agrees = False
    said = refused(alice.run("send", ROOM, text="one"), 4)
    assert f"    {BOB}, with every device that they sign, master key {owner.master.public}\n" in said, said
    devices = "".join(f"    {BOB}, device {device.name}, key {device.signing}, which they signed\n" for device in server.devices[BOB])
    assert f"{owner.master.public}\n{devices}" in said and "1 person (1 new), 2 devices (2 new)" in said, said
    assert "you agreed that these read" not in good(alice.run("agree", ROOM))[1]
    nothing_went_out(server)
    good(alice.run("agree", *question_in(said)))
    assert {name for _, name, _ in server.letters()} == {"BOBDEV", "BOBPC"}
    server.devices[BOB].append(Device(BOB, "BOBTAB").signed_by(owner))
    changed(server, BOB)
    server.requests.clear()
    _, _, said = good(alice.run("send", ROOM, text="two"))
    assert reads(server.devices[BOB][2], server) == "two" and "BOBTAB" not in said, said
    server.requests.clear()
    assert f"    {BOB}, with every" in refused(alice.run("send", OTHER_ROOM, text="three"), 4)
    nothing_went_out(server)


def false_signatures():
    """None of these makes a device one of Bob's: the person is asked about it, by itself, and it gets nothing."""
    def of_another(owner, bob):
        other = Identity(MALLORY)
        return lambda keys: other.self_signing.sign(keys, BOB)

    def for_another(owner, bob):
        other = Identity(MALLORY)
        return lambda keys: other.self_signing.sign(keys, MALLORY)

    def of_the_master(owner, bob):
        return lambda keys: owner.master.sign(keys, BOB)

    def of_another_object(owner, bob):
        signatures = bob.keys()["signatures"][BOB]
        name = f"ed25519:{owner.self_signing.public}"
        return lambda keys: {**keys, "signatures": {BOB: {**keys["signatures"][BOB], name: signatures[name]}}}

    def under_a_wrong_name(owner, bob):
        return lambda keys: owner.self_signing.sign(keys, BOB, "BOBDEV2")

    def under_the_right_name(owner, bob):
        other = SigningKey()
        return lambda keys: other.sign(keys, BOB, owner.self_signing.public)

    def under_another_user(owner, bob):
        return lambda keys: owner.self_signing.sign(keys, MALLORY)

    def none(owner, bob):
        return lambda keys: keys

    for sign in (of_another, for_another, of_the_master, of_another_object, under_a_wrong_name, under_the_right_name, under_another_user, none):
        server, alice, owner, bob = scene_with_owner()
        evil = Device(BOB, "EVIL")
        evil.signed = sign(owner, bob)
        server.devices[BOB] += [Device(BOB, "BOBPC").signed_by(owner), evil]
        changed(server, BOB)
        said = refused(alice.run("send", ROOM, text="two"), 4)
        assert f"    {BOB}, device EVIL, key {evil.signing}, NOT signed by its owner\n" in said, (sign.__name__, said)
        assert "device BOBPC" not in said and "BOBDEV" not in said and f"{BOB}, with every" not in said, (sign.__name__, said)
        nothing_went_out(server)


def false_self_signing():
    """A self-signing key counts only as the master key signed it, for that user and that use."""
    evil = SigningKey()

    def unsigned(owner):
        return evil.shown(BOB, "self_signing")

    def signed_by_itself(owner):
        return evil.sign(evil.shown(BOB, "self_signing"), BOB)

    def signed_by_another_master(owner):
        return Identity(BOB).master.sign(evil.shown(BOB, "self_signing"), BOB)

    def old_signature(owner):
        return {**evil.shown(BOB, "self_signing"), "signatures": owner.answers()["self_signing_keys"]["signatures"]}

    # These the master key did sign.
    def other_use(owner):
        return owner.master.sign(evil.shown(BOB, "user_signing"), BOB)

    def of_another_user(owner):
        return owner.master.sign(evil.shown(MALLORY, "self_signing"), BOB)

    def two_keys(owner):
        shown = evil.shown(BOB, "self_signing")
        shown["keys"][f"ed25519:{owner.self_signing.public}"] = owner.self_signing.public
        return owner.master.sign(shown, BOB)

    def misnamed(owner):
        shown = evil.shown(BOB, "self_signing")
        return owner.master.sign({**shown, "keys": {"ed25519:AAAA": evil.public}}, BOB)

    for lie in (unsigned, signed_by_itself, signed_by_another_master, old_signature, other_use, of_another_user, two_keys, misnamed):
        server, alice, owner, bob = scene_with_owner()
        device = Device(BOB, "EVIL")
        device.signed = lambda keys: evil.sign(keys, BOB)
        server.devices[BOB].append(device)
        answers = {**owner.answers(), "self_signing_keys": lie(owner)}
        owner.answers = lambda: answers
        changed(server, BOB)
        said = refused(alice.run("send", ROOM, text="two"), 4)
        assert f"{BOB}, device EVIL" in said and "DON'T belong together" in said, (lie.__name__, said)
        nothing_went_out(server)


def false_master():
    """A master key counts only with its own use and user. A wrong one is as none, and takes nothing away."""
    evil = Identity(BOB)
    for lie in (evil.master.shown(BOB, "self_signing"), evil.master.shown(MALLORY, "master"), {"keys": {}}, 7,
                {**evil.master.shown(BOB, "master"), "keys": {"ed25519:AAAA": evil.master.public}}):
        server, alice, owner, bob = scene_with_owner()
        server.devices[BOB].append(Device(BOB, "EVIL").signed_by(evil))
        owner.answers = lambda: {**evil.answers(), "master_keys": lie}
        changed(server, BOB)
        said = refused(alice.run("send", ROOM, text="two"), 4)
        assert f"{BOB}, device EVIL" in said and "ANOTHER" not in said and f"{BOB}, with every" not in said, said
        nothing_went_out(server)


def swapped_keys():
    """The keys of two people, each shown as the other's: whoever they name, they are the other's."""
    server, alice, owner, bob, carol = scene_with_owner(CAROL)
    other = server.identities[CAROL] = Identity(CAROL)
    carol.signed_by(other)
    changed(server, CAROL)
    good(alice.run("send", ROOM, text="two"))
    server.identities = {BOB: other, CAROL: owner}
    evil = Device(BOB, "EVIL").signed_by(other)
    server.devices[BOB].append(evil)
    changed(server, BOB, CAROL)
    server.requests.clear()
    said = refused(alice.run("send", ROOM, text="three"), 4)
    assert f"{BOB}, device EVIL" in said and said.count("DON'T belong together") == 2, said
    nothing_went_out(server)


def changed_master():
    """Another master key is another person: the person is told, whatever else is said, and nothing goes out before they agree."""
    for is_crowded in (False, True):
        server, alice, owner, bob = scene_with_owner()
        if is_crowded:
            server.devices[BOB] += [Device(BOB, f"N{number}") for number in range(230)]
            changed(server, BOB)
            assert "more warnings" in good(alice.run("rooms"))[2]
        new = server.identities[BOB] = Identity(BOB)
        server.devices[BOB] = [bob.signed_by(new)]
        changed(server, BOB)
        server.requests.clear()
        said = refused(alice.run("send", ROOM, text="two"), 4)
        assert said.count(f"the master key of {BOB} is ANOTHER ONE") == 1, said
        assert f"master key {new.master.public}. This is ANOTHER master key than before" in said, said
        nothing_went_out(server)
        good(alice.run("agree", *question_in(said)))
        assert reads(bob, server) == "two"
        # The old one is another one again.
        server.identities[BOB] = owner
        bob.signed_by(owner)
        changed(server, BOB)
        server.requests.clear()
        said = refused(alice.run("send", ROOM, text="three"), 4)
        assert f"master key {owner.master.public}. This is ANOTHER" in said, said
        nothing_went_out(server)


def vanished_master():
    """That the server shows no master key any more is no reason to forget it, or to trust anybody more."""
    server, alice, owner, bob = scene_with_owner()
    del server.identities[BOB]
    server.devices[BOB].append(Device(BOB, "EVIL"))
    changed(server, BOB)
    said = refused(alice.run("send", ROOM, text="two"), 4)
    assert f"{BOB}, device EVIL" in said and "NOT signed by its owner" in said and "BOBDEV" not in said, said
    nothing_went_out(server)
    server.devices[BOB] = [bob]
    server.identities[BOB] = Identity(BOB)
    changed(server, BOB)
    assert "ANOTHER ONE" in refused(alice.run("send", ROOM, text="three"), 4)
    nothing_went_out(server)


def replaced_self_signing():
    """With a new self-signing key of the same master key, what the old one signed counts no longer, and nobody is asked about the person."""
    server, alice, owner, bob = scene_with_owner()
    old = owner.self_signing
    owner.self_signing = SigningKey()
    bob.signed_by(owner)
    evil = Device(BOB, "EVIL")
    evil.signed = lambda keys: old.sign(keys, BOB)
    server.devices[BOB].append(evil)
    changed(server, BOB)
    said = refused(alice.run("send", ROOM, text="two"), 4)
    assert f"{BOB}, device EVIL" in said and "BOBDEV" not in said and f"{BOB}, with every" not in said, said
    nothing_went_out(server)


def late_master():
    """Whoever was agreed to with their devices, before they had a master key, stays so. The master key is agreed to by nobody yet."""
    server, alice, bob = scene(BOB)
    good(alice.run("send", ROOM, text="one"))
    assert reads(bob, server) == "one"
    alice.agrees = False
    owner = server.identities[BOB] = Identity(BOB)
    changed(server, BOB)
    server.requests.clear()
    good(alice.run("send", ROOM, text="two"))
    assert reads(bob, server) == "two"
    pc = Device(BOB, "BOBPC").signed_by(owner)
    server.devices[BOB].append(pc)
    changed(server, BOB)
    server.requests.clear()
    said = refused(alice.run("send", ROOM, text="three"), 4)
    assert "1 person, 2 devices (1 new). Not agreed to yet:" in said and "device BOBPC of @bob:chat.test is new" in said, said
    row = f"    {BOB}, with every device that they sign, master key {owner.master.public}. They have a master key now, and had none when you agreed to them\n"
    assert f"{row}    {BOB}, device BOBPC, key {pc.signing}, which they signed\n" in said, said
    nothing_went_out(server)
    # The one that they agreed to by name is one that Bob has not signed.
    asked, agreed = good(alice.run("agree", ROOM))[1].split("you agreed that these read")
    assert "BOBPC" in asked and "BOBPC" not in agreed and f"device BOBDEV, key {bob.signing}, NOT signed by its owner" in agreed, (asked, agreed)


def device_since_the_list():
    """A yes to a person covers no device that is known by then and was not on the list. With the list of now it does."""
    server, alice, bob = scene(BOB)
    server.syncs[0]["rooms"]["join"][OTHER_ROOM] = room(*joined(ALICE, BOB), encryption(), name("work"))
    owner = server.identities[BOB] = Identity(BOB)
    bob.signed_by(owner)
    alice.agrees = False
    refused(alice.run("send", OTHER_ROOM, text="one"), 4)
    first = question_in(good(alice.run("agree", ROOM))[1])
    pc = Device(BOB, "BOBPC").signed_by(owner)
    server.devices[BOB].append(pc)
    changed(server, BOB)
    refused(alice.run("send", OTHER_ROOM, text="two"), 4)
    said = refused(alice.run("agree", *first), 1)
    assert "You have agreed to nobody" in said and f"    {BOB}, device BOBPC, key {pc.signing}, which they signed\n" in said, said
    server.requests.clear()
    refused(alice.run("send", ROOM, text="three"), 4)
    nothing_went_out(server)
    good(alice.run("agree", *question_in(said)))
    assert reads(bob, server) == reads(pc, server) == "three"


def signed_meanwhile():
    """A message that was held for a device waits on after its owner signed it, and what is said of both is true by then."""
    server, alice, owner, bob = scene_with_owner()
    pc = Device(BOB, "BOBPC")
    server.devices[BOB].append(pc)
    changed(server, BOB)
    said = refused(alice.run("send", ROOM, text="two"), 4)
    assert "device BOBPC of @bob:chat.test is new" in said and "NOT signed by its owner" in said, said
    [name_of_it] = alice.waiting()
    pc.signed_by(owner)
    changed(server, BOB)
    sentence = f"nobody is left there to whom you did not agree. `matrix retry {name_of_it}` sends it"
    said = good(alice.run("rooms"))[2]
    assert sentence in said, said
    _, shown, said = good(alice.run("waiting"))
    assert sentence in shown and "BOBPC" not in shown + said + good(alice.run("rooms"))[2], shown + said
    nothing_went_out(server)
    good(alice.run("retry", name_of_it))
    assert reads(bob, server) == reads(pc, server) == "two"

    # The same with a device of this person, and `verify` as the yes.
    server, alice, bob, me, vault = scene_with_vault()
    tablet = Device(ALICE, "TABLET").signed_by(me)
    server.devices[ALICE] = [tablet]
    good(alice.run("agree", *question_in(refused(Alice.run_once(alice, "send", ROOM, text="one"), 4))))
    alice.agrees = False
    server.devices[ALICE].append(Device(ALICE, "PHONE").signed_by(me))
    changed(server, ALICE)
    said = refused(alice.run("send", ROOM, text="two"), 4)
    assert "device PHONE of @alice:chat.test is new" in said and "or before matrix verify shows that you have signed it" in said, said
    good(verify(alice, vault))
    server.requests.clear()
    _, _, said = good(alice.run("rooms"))
    assert "PHONE" not in said and "nobody is left there to whom you did not agree" in said, said
    nothing_went_out(server)


def unsigned_writer():
    """Of a message it is said if its device is one that the sender, who signs theirs, did not sign, and not only that nobody has verified it."""
    server, alice, owner, bob = scene_with_owner()
    evil = Device(BOB, "EVIL")
    server.devices[BOB].append(evil)
    ours, theirs = Writer(server, bob, ROOM), Writer(server, evil, ROOM)
    server.syncs.append({"device_lists": {"changed": [BOB]}, "to_device": {"events": [ours.letter(), theirs.letter()]}})
    good(alice.run("rooms"))
    server.chunk = [ours.event("from Bob", "$1"), theirs.event("from the server", "$2")]
    shown = good(alice.run("read", ROOM))[1]
    assert re.search(r"\[encrypted, device BOBDEV not verified\] .* from Bob\n", shown), shown
    assert re.search(r"\[encrypted, device EVIL NOT signed by its owner\] .* from the server\n", shown), shown


def device_named_like_a_key():
    """A device with the name of a key of its owner is not used: a signature under that name could be either's."""
    for part in ("master", "self_signing"):
        server, alice, owner, bob = scene_with_owner()
        server.devices[BOB].append(Device(BOB, getattr(owner, part).public))
        changed(server, BOB)
        said = good(alice.run("send", ROOM, text="two"))[2]
        assert "is named like a key of its owner" in said, said
        assert {name for _, name, _ in server.letters()} <= {"BOBDEV"} and reads(bob, server) == "two"


SCENARIOS = [signed_device, not_signed, not_taken, cut_while_signing, hidden_key, own_devices, replaced_own_master, unproved_master, lost_signature,
             other_master_without_proof, one_question, false_signatures,
             false_self_signing, false_master, swapped_keys, changed_master, vanished_master, replaced_self_signing, late_master, device_since_the_list,
             signed_meanwhile, unsigned_writer, device_named_like_a_key]

if __name__ == "__main__":
    wanted = sys.argv[2:]
    for scenario in SCENARIOS:
        if not wanted or scenario.__name__ in wanted:
            scenario()
            print(f"{scenario.__name__}: as expected", flush=True)
