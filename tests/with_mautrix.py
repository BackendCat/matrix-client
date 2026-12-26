"""Cross-signing against mautrix and a real server: each side has to take the signatures of the other. And the backup of room keys on that server. Usage: tests/with_mautrix.py PROGRAM [NAME...]"""

import asyncio
import json
import sys

import vodozemac
from mautrix.client import Client
from mautrix.client.state_store import MemoryStateStore
from mautrix.crypto import OlmMachine
from mautrix.crypto.cross_signing_key import CrossSigningSeeds
from mautrix.crypto.store import MemoryCryptoStore
from mautrix.types import EventType, MessageType, TextMessageEventContent, TOFUSigningKey, TrustState

from made_up import SigningKey, text_of
from other_side import SERVER, Nio, Program, must, quoted, run
from questions import question_in
from scenarios import PROGRAM, lose_sessions, person


class SharedRooms(MemoryStateStore):
    async def find_shared_rooms(self, user):
        return [room for room, members in self.members.items() if user in members]


class Keys(MemoryCryptoStore):
    async def put_cross_signing_key(self, user, usage, key):
        """The one of mautrix fails at the second time."""
        known = self._cross_signing_keys.setdefault(user, {})
        known[usage] = TOFUSigningKey(key=key, first=known[usage].first if usage in known else key)


class Mautrix:
    """mautrix as a device of this person."""

    def __init__(self, person):
        self.person, self.texts = person, []

    async def log_in(self):
        self.client = Client(base_url=SERVER, state_store=SharedRooms(), sync_store=Keys("", ""))
        await self.client.login(self.person.name, password=self.person.password, device_name="mautrix")
        self.store = Keys(self.person.user, "made-up")
        self.machine = OlmMachine(self.client, self.store, self.client.state_store)
        self.client.crypto = self.machine
        await self.machine.load()
        await self.machine.share_keys(0)
        self.client.add_event_handler(EventType.ROOM_MESSAGE, self.take)
        await self.sync()

    async def take(self, event):
        if event.sender.startswith("@conduit:"):
            return  # The server's own notices to its first user.
        # One that came unencrypted has no trust, and then no comparison holds.
        self.texts.append((event.content.body, event.get("mautrix", {}).get("trust_state")))

    async def make_keys(self):
        """A master key, a self-signing key that signs this device, and a secret storage with both. It gives the recovery key."""
        password = {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": self.person.name}, "password": self.person.password}
        upload = Client.upload_cross_signing_keys
        self.client.upload_cross_signing_keys = lambda keys, auth=None: upload(self.client, keys, password)
        self.seeds = CrossSigningSeeds.generate()
        make = self.machine.ssss.generate_and_upload_key

        async def kept(passphrase=None):
            self.storage_key = await make(passphrase)
            return self.storage_key

        self.machine.ssss.generate_and_upload_key = kept
        return await self.machine.generate_recovery_key(seeds=self.seeds)

    async def make_backup(self):
        """A new version of the backup, which the master key signs. Its private key goes into the secret storage. mautrix itself has no backups."""
        secret = vodozemac.PkDecryption()
        master = SigningKey(self.seeds.master_key)
        auth = master.sign({"public_key": text_of(secret.public_key)}, self.person.user)
        answer = must("POST", "room_keys/version", {"algorithm": "m.megolm_backup.v1.curve25519-aes-sha2", "auth_data": auth}, self.person.token)
        await self.machine.ssss.set_encrypted_account_data("m.megolm_backup.v1", secret.key.to_bytes(), self.storage_key)
        return answer["version"]

    async def sync(self):
        for _ in range(2):
            token = await self.client.sync_store.get_next_batch()
            answer = await self.client.sync(since=token, timeout=0)
            for task in self.client.handle_sync(answer):
                await task
            await self.client.sync_store.put_next_batch(answer["next_batch"])

    async def master_key(self):
        return (await self.machine.get_cross_signing_public_keys(self.person.user)).master_key

    async def trust(self, user, device):
        return await self.machine.resolve_trust(await self.machine.get_or_fetch_device(user, device))

    async def wait_for_text(self, text):
        # The handlers start work that can finish after handle_sync returns.
        async with asyncio.timeout(10):
            while not any(body == text for body, _ in self.texts):
                await asyncio.sleep(0.05)

    async def wait_for_signature(self, user, device):
        async with asyncio.timeout(10):
            while await self.trust(user, device) == TrustState.UNVERIFIED:
                await asyncio.sleep(0.05)

    async def say(self, room, text):
        await self.client.send_message(room, TextMessageEventContent(msgtype=MessageType.TEXT, body=text))

    async def close(self):
        await self.client.api.session.close()


def named(program):
    """The program's own device."""
    with open(program.folder + "/state") as file:
        return json.load(file)["device"]


async def signed_by_our_hand():
    """`verify` with the recovery key that mautrix made. For mautrix this device is then one of its owner, and before that it is not. matrix-nio takes the keys
    with one signature more, and reads."""
    alice, bob, carol = person("alice"), person("bob"), person("carol")
    phone, other, nio = Mautrix(alice), Mautrix(bob), Nio(carol)
    await phone.log_in()
    await other.log_in()
    await nio.log_in()
    ours = Program(alice, PROGRAM)
    ours.log_in()
    assert "Turn on cross-signing" in ours.run("verify", text="x\n", fails=True)
    recovery_key = await phone.make_keys()
    room = bob.create_room("room", [alice, carol], True)
    await other.sync()
    assert await other.trust(alice.user, named(ours)) == TrustState.UNVERIFIED

    said = ours.run("verify", text=recovery_key[:-4] + "\n", fails=True)
    assert "no recovery key" in said, said
    shown = ours.run("verify", text=recovery_key + "\n")
    assert f"your master key is {await phone.master_key()}. It has signed this device" in shown, shown
    assert f"device {phone.client.device_id}, key {phone.machine.account.signing_key}" in shown, shown
    await other.sync()
    await other.wait_for_signature(alice.user, named(ours))
    assert await other.trust(alice.user, named(ours)) == TrustState.CROSS_SIGNED_TOFU
    await phone.sync()
    await phone.wait_for_signature(alice.user, named(ours))
    assert await phone.trust(alice.user, named(ours)) >= TrustState.CROSS_SIGNED_UNTRUSTED

    ours.run("send", "room", text="for all")
    await nio.sync()
    await other.sync()
    await phone.sync()
    assert nio.texts(room) == ["for all"], nio.seen
    await other.wait_for_text("for all")
    await phone.wait_for_text("for all")
    assert other.texts == [("for all", TrustState.CROSS_SIGNED_TOFU)], other.texts
    assert [text for text, _ in phone.texts] == ["for all"], phone.texts
    assert "verified before" in ours.run("verify", text=recovery_key + "\n")
    await nio.client.close()
    await phone.close()
    await other.close()


async def signed_by_their_hand():
    """A person who signs their devices with mautrix is asked about once. The device that they sign later comes with them, one that nobody signed doesn't."""
    alice, bob = person("alice"), person("bob")
    first = Mautrix(bob)
    await first.log_in()
    recovery_key = await first.make_keys()
    ours = Program(alice, PROGRAM)
    ours.log_in()
    room = bob.create_room("room", [alice], True)
    await first.sync()
    done = ours.run_once("send", "room", text="one")
    said = done.stderr.decode()
    assert done.returncode == 4 and f"{bob.user}, with every device that they sign, master key {await first.master_key()}\n" in said, said
    assert f"    {bob.user}, device {first.client.device_id}, key {first.machine.account.signing_key}, which they signed\n" in said and "NOT signed" not in said, said
    ours.run("agree", *question_in(said))
    await first.sync()
    await first.wait_for_text("one")
    assert [text for text, _ in first.texts] == ["one"], first.texts

    second = Mautrix(bob)
    await second.log_in()
    await second.machine.verify_with_recovery_key(recovery_key)
    assert ours.run_once("send", "room", text="two").returncode == 0
    await second.sync()
    await second.wait_for_text("two")
    assert ("two" in [text for text, _ in second.texts]), second.texts

    third = Mautrix(bob)
    await third.log_in()
    done = ours.run_once("send", "room", text="three")
    said = done.stderr.decode()
    assert done.returncode == 4 and f"{bob.user}, device {third.client.device_id}, key {third.machine.account.signing_key}, NOT signed by its owner" in said, said
    assert second.client.device_id not in said and "three" not in str(must("GET", f"rooms/{quoted(room)}/messages?dir=b", token=bob.token)), said

    # Whoever makes new keys is somebody else until the person agrees again.
    await first.make_keys()
    await second.close()
    await third.close()
    done = ours.run_once("retry", next(iter(waiting(ours))))
    said = done.stderr.decode()
    assert done.returncode == 4 and "is ANOTHER ONE than before" in said and await first.master_key() in said, said
    await first.close()


async def lost_letter():
    """Our sessions are gone, and mautrix writes in one of them. After our new session it uses that one. In the other direction it sends us an `m.dummy`."""
    alice, bob = person("alice"), person("bob")
    theirs = Mautrix(bob)
    await theirs.log_in()
    ours = Program(alice, PROGRAM)
    ours.log_in()
    room = bob.create_room("room", [alice], True)
    await theirs.sync()
    for turn in range(2):
        await theirs.say(room, f"before {turn}")
        ours.run("send", "room", text=f"mine {turn}")
        await theirs.sync()
    lose_sessions(ours)
    await theirs.store.remove_outbound_group_session(room)
    await theirs.say(room, "the lost one")
    first = ours.run_once("read", "room")
    assert "in a letter that could not be read" in first.stdout.decode() and "can't be read here. Such letters" in first.stderr.decode(), first
    for turn in range(3):
        await theirs.sync()
        await theirs.store.remove_outbound_group_session(room)
        await theirs.say(room, f"later {turn}")
        shown = ours.run("read", "room")
        assert f"later {turn}" in shown, shown

    # Now mautrix loses its sessions, and tells us so.
    theirs.store._olm_sessions.clear()
    lose_room_session(ours)
    ours.run("send", "room", text="lost to bob")
    for _ in range(3):
        await theirs.sync()
        ours.run("rooms")
        await asyncio.sleep(0.5)
    ours.run("send", "room", text="readable again")
    await theirs.sync()
    await theirs.wait_for_text("readable again")
    texts = [text for text, _ in theirs.texts]
    assert "readable again" in texts and "lost to bob" not in texts, texts
    await theirs.close()


async def kept_in_backup():
    """One device puts its keys into the backup of a real server, and a new one reads with them what was written before it. A new backup gets nothing before
    the person says so."""
    alice, bob = person("alice"), person("bob")
    phone, theirs = Mautrix(alice), Nio(bob)
    await phone.log_in()
    await theirs.log_in()
    recovery_key = await phone.make_keys()
    version = await phone.make_backup()
    room = bob.create_room("room", [alice], True)
    first = Program(alice, PROGRAM)
    first.log_in()
    first.run("verify", text=recovery_key + "\n")
    first.run("send", "room", text="from alice")
    await theirs.sync()
    await theirs.say(room, "from bob")
    assert "from bob" in first.run("read", "room")
    kept = must("GET", f"room_keys/keys?version={version}", token=alice.token)["rooms"]
    assert list(kept) == [room] and len(kept[room]["sessions"]) == 2, kept

    second = Program(alice, PROGRAM)
    second.log_in()
    before = second.run("read", "room")
    assert "from alice" not in before and "from bob" not in before, before
    for restored, known in ((2, 0), (0, 2)):
        assert f"room keys restored: {restored}, here already: {known}." in second.run("restore", text=recovery_key + "\n")
    shown = second.run("read", "room")
    assert shown.count("[encrypted, backup key, sender NOT verified]") == 2 and "from alice" in shown and "from bob" in shown, shown

    later = await phone.make_backup()
    assert "another backup than the one" in first.run_once("rooms").stderr.decode()
    assert must("GET", "room_keys/version", token=alice.token)["count"] == 0
    first.run("backup")
    described = must("GET", "room_keys/version", token=alice.token)
    assert described["version"] == later and described["count"] == 2, described
    third = Program(alice, PROGRAM)
    third.log_in()
    third.run("restore", text=recovery_key + "\n")
    assert "from bob" in third.run("read", "room")
    await phone.close()
    await theirs.client.close()


def lose_room_session(program):
    with open(program.folder + "/state") as file:
        kept = json.load(file)
    with open(program.folder + "/state", "w") as file:
        json.dump({**kept, "senders": []}, file)


def waiting(program):
    return [line.split(" ")[0] for line in program.run("waiting").splitlines() if "[" in line and not line.startswith(" ")]


SCENARIOS = [signed_by_our_hand, signed_by_their_hand, lost_letter, kept_in_backup]

if __name__ == "__main__":
    wanted = sys.argv[2:]
    for scenario in SCENARIOS:
        if not wanted or scenario.__name__ in wanted:
            run(scenario())
            print(f"{scenario.__name__}: as expected", flush=True)
