"""Checks that README.md shows the program's code and its calls as they are. A block that stands below a line
`<!-- example: FILE FIRST-LAST -->` has to be these lines of the file."""

import pathlib
import re
import sys

root = pathlib.Path(__file__).parent.parent
readme = (root / "README.md").read_text()

blocks = re.findall(r"<!-- example: (\S+) (\d+)-(\d+) -->\n```\w*\n(.*?)```\n", readme, re.DOTALL)
if len(blocks) != 1:
    sys.exit(f"README.md has {len(blocks)} blocks from files, and 1 is expected")
for name, first, last, shown in blocks:
    lines = (root / name).read_text().splitlines(keepends=True)
    if "".join(lines[int(first) - 1 : int(last)]) != shown:
        sys.exit(f"README.md does not show {name} as it is")

usage = (root / "programs/matrix/src/arguments.rs").read_text().split('USAGE: &str = "', 1)[1].split('";', 1)[0]
calls = re.findall(r"^(?:usage:)? *matrix (.+?)(?:  .*)?$", usage, re.M)
missing = [call for call in calls if f"`{call}`" not in readme]
if len(calls) != 14 or missing:
    sys.exit(f"README.md does not have these calls: {missing}")
print("README.md shows the code and the calls as they are")
