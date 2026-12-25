"""A stand-in for the pileorder CLI: records its calls, writes scripted results, prints a scripted status.

Driven by files in the job folder (its working directory): `stub_results.jsonl` and `stub_review.csv` are copied to
`out/` on `export`; `stub_status.json` is printed on `status --json`; `stub_fail` makes the named command fail,
with exit code 1 or the one after its name (`run 4`).
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

here = Path.cwd()
args = sys.argv[1:]
with (here / "calls.txt").open("a") as fh:
    fh.write(" ".join(args) + "\n")

fail = here / "stub_fail"
if fail.is_file():
    name, _, code = fail.read_text().strip().partition(" ")
    if name == args[0]:
        print(f"Error: {args[0]} broke on purpose", file=sys.stderr)
        sys.exit(int(code or 1))

if args[0] in ("run", "sample"):
    print(f"{args[0]} done")
elif args[0] == "export":
    (here / "out").mkdir(exist_ok=True)
    for name in ("results.jsonl", "review.csv"):
        if (here / f"stub_{name}").is_file():
            shutil.copy(here / f"stub_{name}", here / "out" / name)
elif args[0] == "status":
    print((here / "stub_status.json").read_text())
