#!/usr/bin/env python
"""Every check once, shared between this Mac and the desktop.

    uv run scripts/both.py desktop     send its half and come back at once
    uv run scripts/both.py here        run this half: about 40 minutes
    uv run scripts/both.py read        both halves, and whether anything is missing

Camille, 2026-12-24, on running each check on one machine instead of two:

> *"yes. It's also acceptable to send the necessary files to the desktop, but
> you have two machines and I'm not currently needing either for other things,
> so make good use of your resources."*

`HERE` is written down and the desktop gets **whatever is left**, so a check
added to `check.py` is run by somebody without this file being touched. `read`
says so if any check has no result, or if the two halves ran on different
commits. A dirty tree is refused, since a sha could not say what ran.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import check
import heavy
import remote

ROOT = Path(__file__).resolve().parent.parent

#: What stays here. The leak checks read the compendium, which the desktop lacks;
#: the rest are quick, or start a server, or split well over a few processes.
HERE = ("ruff", "types", "refs", "seams", "docs", "leaks", "specs", "cited",
        "todo", "questions", "drivers", "replay", "fight", "intake", "play",
        "leaks-modules", "play-god", "api", "browser")
#: `drivers.py` holds one core, so this many run side by side. Camille works on this
#: Mac too. #2142.
HANDS = 2
#: The rules are dealt into this many runs. A run keeps what its rules leave behind: a
#: third of them in one run grew to 2.8 GB, by `top`; `ps` showed 0.5. In 24 runs each
#: began at 0.9 and ended at up to 1.6. #2651.
PIECES = 48
#: Run side by side, a list for each process. `browser` goes last and alone: its
#: clicks are timed.
TOGETHER = (
    ("ruff", "types", "refs", "seams", "docs", "specs", "cited", "todo",
     "questions", "fight", "intake", "play", "play-god", "replay"),
    ("leaks", "leaks-modules"),
    ("api",),
)
#: Files no commit holds that a check reads: the cards, the names, and the adventures' text.
SEND = ("data/game.db", "localization/names.json", "localization/product_identity.txt")


def _sha() -> str:
    if remote._local("git", "status", "--porcelain").strip():
        raise SystemExit("the tree has changes in it: commit them first")
    return remote._local("git", "rev-parse", "HEAD").strip()


def _theirs() -> list[str]:
    return [c.name for c in check.CHECKS if not c.paused and c.name not in HERE]


def _logs(sha: str) -> Path:
    return ROOT / "logs" / f"both-{sha[:9]}"


def desktop() -> int:
    _sha()
    src = f"{remote.HERE}:{remote.HERE_REPO}"
    out = remote._ssh(remote._ALONE + "set -e\n" + "".join(
        f'rsync -aL -e "ssh -o BatchMode=yes" "{src}/{f}" "{f}"\n' for f in SEND) + f"""
rsync -aL -e "ssh -o BatchMode=yes" --exclude '._*' --include '*/' \\
  --include '*.json' --include '*.md' --include '*.txt' --exclude '*' \\
  "{src}/modules/" modules/
sha256sum {" ".join(SEND)}
echo ALL SENT
""")
    remote._idle(out)
    here = remote._local("shasum", "-a", "256", *SEND)
    if "ALL SENT" not in out or not all(line in out for line in here.splitlines()):
        print(out, file=sys.stderr)
        return 1
    print("# sent: the cards, the names and the adventures' text")
    remote.launch("sweep", ["--only", ",".join(_theirs())])
    return 0


def _run(name: str, argv: list[str], logs: Path) -> subprocess.Popen[bytes]:
    with (logs / name).open("wb") as out:
        return subprocess.Popen(argv, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                                pass_fds=heavy.passing())


def here() -> int:
    sha = _sha()
    heavy.take("cpu", f"both.py here, {sha[:9]}")
    logs = _logs(sha)
    logs.mkdir(parents=True, exist_ok=True)
    for old in logs.iterdir():
        old.unlink()
    py, bad = sys.executable, []

    def finish(jobs: dict[str, subprocess.Popen[bytes]]) -> None:
        bad.extend(name for name, job in jobs.items() if job.wait())

    listed = subprocess.run([py, "scripts/drivers.py", "--list"], cwd=ROOT,
                            capture_output=True, text=True, check=True).stdout
    rules = re.findall(r"^  ([a-z_0-9]+)", listed, re.M)

    def piece(n: int) -> None:
        name = f"drivers-{n:02}"
        finish({name: _run(name, [
            py, "scripts/drivers.py", *rules[n::PIECES]], logs)})

    with ThreadPoolExecutor(HANDS) as hands:
        list(hands.map(piece, range(PIECES)))
    finish({names[0]: _run(names[0], [
        py, "scripts/check.py", "--all", "--only", ",".join(names)], logs)
        for names in TOGETHER})
    finish({"browser": _run("browser", [
        py, "scripts/check.py", "--only", "browser"], logs)})
    if _sha() != sha:
        bad.append("the tree moved while it ran")
    (logs / "done").write_text(f"{len(rules)} rules\n{' '.join(bad)}\n")
    return read()


#: A check's line in `check.py`'s table.
_LINE = re.compile(r"^  (ok|FAIL|SKIP|DRIFT|\S+) +([a-z][a-z-]*) +[\d.]+s", re.M)


def read() -> int:
    sha, got, notes = _sha(), {}, []
    logs = _logs(sha)
    if not (logs / "done").exists():
        notes.append("this Mac's half has not finished on this commit")
    else:
        held = failed = 0
        for path in sorted(logs.iterdir()):
            text = path.read_text(errors="replace")
            if path.name.startswith("drivers-"):
                found = re.search(r"^(\d+) printed rules hold, (\d+) do not", text, re.M)
                if found is None:
                    failed += 1
                    notes.append(f"{path.name} stopped before its count")
                    continue
                held, failed = held + int(found[1]), failed + int(found[2])
                notes += [line.strip()[:200] for line in text.splitlines()
                          if re.match(r" +(FAIL|RAISE) ", line)]
            else:
                got |= {name: said for said, name in _LINE.findall(text)}
        got["drivers"] = "FAIL" if failed or not held else "ok"
        print(f"rules: {held} hold, {failed} do not")
        if (why := (logs / "done").read_text().splitlines()[1:]) and why[0].strip():
            notes.append(f"ended with an error: {why[0]}")
    # Its table is printed at the end, so an unfinished half reads as missing.
    far = remote._ssh(f"cat {remote.RUNS}/sweep-{sha[:9]}.log")
    got |= {name: said for said, name in _LINE.findall(far) if name in _theirs()}
    want = [c.name for c in check.CHECKS if not c.paused]
    for name in want:
        print(f"  {got.get(name, 'MISSING'):8} {name:14} "
              f"{'here' if name in HERE else 'desktop'}")
    for note in notes:
        print(f"  ! {note}")
    # `check.py` does not fail on DRIFT either: old type findings, none of them new.
    wrong = [n for n in want if got.get(n) not in ("ok", "DRIFT")]
    print(f"{len(want) - len(wrong)} of {len(want)} checks ok on {sha[:9]}"
          + (f"; look at: {', '.join(wrong)}" if wrong else ""))
    return 1 if wrong or notes else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("half", choices=("desktop", "here", "read"))
    lost = [n for n in HERE if n not in {c.name for c in check.CHECKS}]
    said = sorted([n for names in TOGETHER for n in names] + ["drivers", "browser"])
    if lost or said != sorted(HERE):
        raise SystemExit(f"both.py's own lists disagree: {lost or 'HERE and TOGETHER'}")
    return {"desktop": desktop, "here": here, "read": read}[ap.parse_args().half]()


if __name__ == "__main__":
    raise SystemExit(main())
