"""Faults that show only over time. `python3 tests/refused/lives.py NUMBER FOLDER` plants one in a copy of this repository. The program, built from it without
proofs, has to fail tests/lives.py. The first three are in the library, the others in the program around it, where no proof looks."""

import sys
from pathlib import Path

SENDING, SYNCING, FOLDER = "matrix_client/src/sending.rt", "matrix_client/src/syncing.rt", "programs/matrix/src/folder.rs"
FAULTS = [
    # Who says that they lost the key of a room is no longer counted among those who have it. If they are removed then, they go on reading.
    (SENDING, "                self.holders[at].has_lost = true;\n", "                self.holders.remove(at);\n                return;\n"),
    # What a limited timeline leaves out is not looked at. Who is removed there goes on reading.
    (SYNCING, "            for event in items_of(events, \"events\") {\n                self.set_state(id, event);",
     "            for event in items_of(events, \"events\") {\n                if part == \"state\" && self.since.is_some() && truth_of(changes.get(\"timeline\").unwrap_or(&Json::Null), \"limited\") == Some(true) {\n"
     "                    continue;\n                }\n                self.set_state(id, event);"),
    # Nobody is told that a sync left messages out.
    (SYNCING, "            self.warn(Warning::Gap { room: String::from(id) });\n            self.note_gap(id);\n        }\n        self.take_messages(id, timeline);\n    }\n\n    /// Keeps",
     "        }\n        self.take_messages(id, timeline);\n    }\n\n    /// Keeps"),
    # A second call doesn't notice the first one.
    (FOLDER, "        if lock.try_lock().is_err() {", "        if lock.try_lock().is_err() && path.as_os_str().is_empty() {"),
    # A full disk is not noticed, and the program goes on.
    (FOLDER, "        self.change(\"saved\", || self.replace(\"state\", bytes))", "        let _ = self.change(\"saved\", || self.replace(\"state\", bytes));\n        Ok(())"),
    # The state is saved late, as by a store that only queues its writes: the last save of a call is lost if the call is killed.
    (FOLDER, "        fs::rename(&new, self.path.join(name))",
     "        let place = self.path.join(name);\n        std::thread::spawn(move || {\n            std::thread::sleep(std::time::Duration::from_millis(3));\n"
     "            let _ = fs::rename(&new, place);\n        });\n        Ok(())"),
]

if __name__ == "__main__":
    number, folder = int(sys.argv[1]), Path(sys.argv[2])
    name, right, wrong = FAULTS[number]
    source = (folder / name).read_text()
    assert source.count(right) == 1, f"fault {number} fits {source.count(right)} times"
    (folder / name).write_text(source.replace(right, wrong))
    for build in (folder / "matrix_client/BUILD.bazel", folder / "programs/matrix/BUILD.bazel"):
        text = build.read_text()
        for rule in ("rattle_library(\n", "rattle_binary(\n"):
            text = text.replace(rule, rule + "    proved = False,\n")
        build.write_text(text)
    print(number, name)
