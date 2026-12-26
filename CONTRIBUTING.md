# Contributing

## Before a change

- Open an issue first for a change of a promise: a clause in a `src/` folder, or a definition in a `specs/` folder. A weaker clause, or a
  precondition, breaks callers' proofs. A stronger clause breaks none.
- A new feature brings its rows for [docs/guarantees.md](docs/guarantees.md), and is held against those that are there.
- The README's list of what is proved is the list. Do not add a sentence that no clause, theorem or test backs, and none that suggests
  that secrecy is proved.

## Setting up

You need x86-64 Linux, [Bazelisk](https://bazel.build/install/bazelisk) as `bazel`, a C compiler, CMake, Docker, OpenSSL and Python 3.13. Rattle has to be in
`.cache/upstream`, at commit `3237c1496bb7566637d2bacf51c67d8c984d4e56` and with its compiler in `rattle/build/rattle`.
[rattle-prebuilt](https://github.com/BackendCat/rattle-prebuilt#on-your-computer) says how to unpack one that is already built.

## Checks

```sh
bazel build //...                 # with all proofs. The first time: minutes, up to 14 GiB of memory
tests/refused/code.sh             # plants bugs, which the proved build has to refuse
python3 tests/readme.py           # the README shows the code and the calls as they are

python3 -m venv .scratch/python
. .scratch/python/bin/activate
CMAKE_POLICY_VERSION_MINIMUM=3.5 python3 -m pip install --require-hashes -r tests/requirements.txt
cp bazel-bin/programs/matrix/matrix .scratch/matrix
tests/run.sh .scratch/matrix      # or with the names of some scenarios
```

- `tests/attacks.py` has a made-up server that lies, and members that attack. It needs no container.
- `tests/owners.py` does the same for the keys by which people sign their devices, and for `verify`.
- `tests/backups.py PROGRAM [NAME...]` checks both directions against vodozemac on loopback. `tests/many_keys.py PROGRAM` measures a restore of 50,000 keys.
- The patches in `tests/refused/program/` change what no proof covers in the terminal program, and those in `tests/refused/library/` in the library. Apply one
  with `patch -p1 -d programs/matrix`, or `-d matrix_client`, in a copy, build it and run the case that the patch names. It has to fail there and pass without the patch.
- `tests/letters.py` has a friend whose letters can't be read, for each reason that we know, and a server that brings rubbish in his name.
- `tests/histories.py PROGRAM [SEED [SECONDS]]` plays long histories by chance for a minute: lost answers, a failing disk, kills, nights, gaps and unreadable letters. A failure
  names the seed and the number of the history.
- `tests/comings.py PROGRAM [SEED [COUNT]]` lets people and devices come, go and lose their letters by chance. Nobody who is not there may get the key of a
  message. A failure names the seed.
- `tests/lives.py PROGRAM [SEED [COUNT [OLDER...]]]` plays whole lives: people and devices come and go in two rooms, with crashes, a full disk, two calls at
  once and an old copy of the folder. With other releases named, a quarter of the calls is theirs. Name none before 0.4.0: they refuse the login, and then the test fails. `tests/refused/lives.py` plants faults that it has to find.
- `tests/with_mautrix.py` signs devices with mautrix on the real server, and lets each side check the other's signatures.
- `tests/upgrades.py PROGRAM RELEASED` goes on with a login of a released version. It is not in `run.sh`, since it needs the program from that release.
- `tests/scenarios.py` uses a real server (tuwunel) in a container, reachable from this computer only, with matrix-nio as the other person. `cut_off_everywhere`
  and `nonsense` take many minutes.
- `tools/unproved.sh programs/matrix` builds in a second, without proofs, for a first try. It needs Rattle's library compiled once, and the sources of ratchet
  at v0.4.1 and of passhash at v0.3.0 in `.cache/ratchet` and `.cache/passhash`. Never use such a program for more than a test: without proofs, even safe code can corrupt memory.

Never try anything on somebody else's server, and never put a token, a key or a message of a real account into a test or an issue.

## Rules

- A new function gets its `requires` and `ensures`. Everything that draws no random bytes is `#[total]`: no `partial`, no `unproved`.
- A proof has no hole (`?`) and no `axiom`.
- A new planted bug is a patch in `tests/refused/code/PACKAGE/`, with a text that the refusal has to say.
- A new way for the server or a member to do harm gets a scenario in which it fails.
- Code that is taken from others names its source, which has to be under MIT or Apache-2.0. Never port from Element, Synapse or Signal's libraries, which are under
  AGPL or GPL.
- A release is a tag `v*`: `.github/workflows/release.yml` makes its archive, tests it, signs where it was made and leaves a draft. The version is in
  `MODULE.bazel` and in the README.
- Comments say why, not what. Text in code and documents is plain ASCII, except for AnTT's own symbols and real output.
- One change in one commit, with a one-line message that says what it does.
