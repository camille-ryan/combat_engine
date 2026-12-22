"""A worktree per content agent, furnished so its gates can see their subject.

`#1223` measured the problem this solves: agents in a wave share an import
graph, so **one transiently-written prose marker took down four other
agents' probes** for several minutes, each reading a tree it had not
touched and could not fix. A worktree each gives every agent a private
import graph, so a half-written row is nobody else's problem until merge.

Camille approved it, conditioned on the machine:

> *"3 is fine as long as we're conscious of machine limitations."*

So this exists to make the setup correct rather than to encourage it. The
threshold is in `content/CLAUDE.md`: two or three agents share the tree,
above that take one each.

## Why a script rather than four commands in a file

Because the setup has three traps and **two of the four worktrees on this
machine were already wrong** when this was written -- set up by hand,
months apart, by someone who knew the rules.

1. **Never share `.venv`.** `#1207`: the first `uv run` from a worktree
   re-points the shared editable install at the worktree's `src`, and
   several instruments call `uv run` internally, so this needs no
   deliberate act. From that moment the *main* checkout imports branch
   code.

2. **`data/` and `localization/` are git-ignored, so a worktree has
   neither** -- and `db.ROOT` is derived from `db.__file__`, so an own
   `.venv` moves `ROOT` to the worktree and `localization/names.json` is
   looked up there. An own venv is therefore **necessary and not
   sufficient**: it fixes the import and breaks the vocabulary.

   Measured on `ce-deals`, a live worktree on a real branch:

   ```
   ROOT = /Users/camille/proj/ce-deals
   names.json exists: False
   leaks.py --cited  exit 0, "nothing to check against"
   ```

   Three weeks of commits gated by a leak gate that checked nothing. It
   predates `edc57145`, so it carries the *old* silent-zero behaviour --
   which is the third trap, below.

3. **Install the worktree, not `.` .** Running
   `uv pip install -e .` from the main checkout while pointing `--python`
   at the worktree's venv installs the **main** tree into it, and `ROOT`
   comes back as the main checkout. That is `#1207`'s hazard arriving by
   a different route, and it looks like success. This script passes the
   worktree's absolute path.

## What `--check` asks

The five questions a furnished worktree has to answer yes to, and a
`FAIL` on any of them means that tree's gates are not measuring what they
say. The last is the load-bearing one: an instrument that cannot see its
own subject is not a check, and the only absolute rule in this project is
the one that was passing by not being asked.

`--check` takes no arguments and walks every worktree git knows about, so
a tree set up by hand before this script existed is audited by it too.
That is how the two bad ones above were found.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Furnished by symlink into the main checkout, never copied. Each is
#: git-ignored, so a fresh worktree has none of them, and each is wanted by
#: a different gate: `data/game.db` by `audit` and every row that reads a
#: number, `localization/` by all five `leaks.py` walks, `modules/` by
#: `leaks.py --modules`.
#:
#: **`data/` is a link and not a copy on purpose**, and the root
#: `CLAUDE.md` is the reason: ETL work happens on master, so a worktree
#: must never rebuild. `scripts/build.py` refuses from one.
LINKED = ("data", "localization", "modules", "resources",
          "compendium.sqlite")

#: Where a wave's worktrees go. The existing convention on this machine --
#: two of the four live worktrees are already here.
WAVES = ROOT / ".claude" / "worktrees"

#: The commit that made `leaks.py` report `NOTHING_IN_SCOPE` instead of
#: exiting 0 with no vocabulary. A worktree branched before it carries the
#: silent no-op however well it is furnished, which is not something
#: furnishing can fix -- so `--check` reports it as a stale tree rather
#: than a setup fault.
LEAKS_FIX = "edc57145"


def _run(*cmd: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def _worktrees() -> list[Path]:
    """Every worktree git knows about, main checkout excluded."""
    out = _run("git", "worktree", "list", "--porcelain", cwd=ROOT).stdout
    paths = [Path(line.split(" ", 1)[1]) for line in out.splitlines()
             if line.startswith("worktree ")]
    return [p for p in paths if p.resolve() != ROOT]


def _venv_python(wt: Path) -> Path:
    return wt / ".venv" / "bin" / "python"


def _probe(wt: Path) -> dict[str, object]:
    """Ask the worktree's own interpreter where it thinks it lives.

    **Through `.venv/bin/python` and never `uv run`**, which is the whole
    point: `uv run` from a worktree is the act that re-points the shared
    install. Nothing in this file shells out to `uv run`.
    """
    py = _venv_python(wt)
    if not py.exists():
        return {"venv": False}
    code = (
        "import json;from combat_engine.db import ROOT,NAMES,GAME;"
        "print(json.dumps({'root':str(ROOT),'names':NAMES.exists(),"
        "'game':GAME.exists()}))"
    )
    done = _run(str(py), "-c", code, cwd=wt)
    if done.returncode != 0:
        return {"venv": True, "import": False, "why": done.stderr.strip()[-200:]}
    try:
        return {"venv": True, "import": True, **json.loads(done.stdout)}
    except json.JSONDecodeError:
        return {"venv": True, "import": False, "why": done.stdout.strip()[-200:]}


def _gate_live(wt: Path) -> tuple[bool, int]:
    """Does `leaks.py --cited` in this tree actually check anything?

    `--cited` rather than the wide walk because it is the narrow question
    with no waiver list and it runs in seconds. Exit 3 is
    `NOTHING_IN_SCOPE` -- it ran and could see nothing, which is the
    answer this is looking for.
    """
    py = _venv_python(wt)
    if not py.exists():
        return False, -1
    done = _run(str(py), "scripts/leaks.py", "--cited", cwd=wt)
    return done.returncode != 3, done.returncode


def _stale_leaks(wt: Path) -> bool:
    """Is this tree's `leaks.py` from before the silent-zero fix?

    Read off the file rather than off the branch point, because the
    question is what the code in *this* tree does. `ce-deals` answers yes.
    """
    path = wt / "scripts" / "leaks.py"
    if not path.exists():
        return True
    return "NOTHING_IN_SCOPE" not in path.read_text(errors="ignore")


def check(only: Path | None = None) -> int:
    """Audit every worktree. Exit 1 if any one's gates are not live."""
    trees = [only] if only else _worktrees()
    if not trees:
        print("no worktrees. Nothing to check.")
        return 0

    bad = 0
    for wt in trees:
        print(f"\n{wt}")
        if not wt.exists():
            print("  GONE     the directory is missing; git worktree prune")
            bad += 1
            continue

        facts = _probe(wt)
        if not facts.get("venv"):
            print("  FAIL     no .venv -- it is sharing the main one, or"
                  " nothing is installed. #1207")
            bad += 1
            continue
        if not facts.get("import"):
            print(f"  FAIL     its python cannot import the package:"
                  f" {facts.get('why')}")
            bad += 1
            continue

        here = Path(str(facts["root"])).resolve() == wt.resolve()
        print(f"  {'ok  ' if here else 'FAIL'}     db.ROOT ="
              f" {facts['root']}")
        if not here:
            print("           it installed the MAIN tree, so this venv"
                  " imports master's code")
            bad += 1

        for field, what in (("names", "localization/names.json"),
                            ("game", "data/game.db")):
            got = bool(facts.get(field))
            print(f"  {'ok  ' if got else 'FAIL'}     {what}")
            if not got:
                bad += 1

        # **Staleness is read first, because it decides whether the exit
        # code below means anything.** The first draft of this printed
        # `ok  leaks.py --cited ran (exit 0)` for four stale trees -- and
        # on a tree predating the fix, exit 0 is *precisely* the blind
        # behaviour, so the one line claiming the gate was live was
        # reporting the fault as a pass. `_gate_live` cannot tell a clean
        # run from a no-op by the code alone; nothing can, which is why
        # `edc57145` exists.
        stale = _stale_leaks(wt)
        if stale:
            print(f"  FAIL     its leaks.py predates {LEAKS_FIX}, so it"
                  f" exits 0 with no vocabulary rather than saying so")
            bad += 1

        live, code = _gate_live(wt)
        if stale:
            print(f"  ?        leaks.py --cited exit {code} -- says nothing"
                  f" either way on this tree, see above")
        else:
            print(f"  {'ok  ' if live else 'FAIL'}     leaks.py --cited"
                  f" ran (exit {code})")
            if not live:
                print("           exit 3 is NOTHING_IN_SCOPE: the leak gate"
                      " is not measuring anything in this tree")
                bad += 1

    print()
    if bad:
        print(f"{bad} problem(s) across {len(trees)} worktree(s)."
              " A gate that cannot see its subject is not a check.")
        return 1
    print(f"{len(trees)} worktree(s), every gate live.")
    return 0


def add(name: str, base: str, branch: str = "") -> int:
    """Create and furnish one worktree, and refuse to report success blind."""
    wt = WAVES / name
    if wt.exists():
        print(f"{wt} already exists.", file=sys.stderr)
        return 2

    WAVES.mkdir(parents=True, exist_ok=True)
    branch = branch or f"wave-{name}"
    print(f"worktree  {wt}  on {branch} from {base}")
    done = _run("git", "worktree", "add", "-b", branch, str(wt), base, cwd=ROOT)
    if done.returncode != 0:
        print(done.stderr.strip(), file=sys.stderr)
        return 1

    for leaf in LINKED:
        src = ROOT / leaf
        if not src.exists():
            print(f"  skip     {leaf}/ is absent from the main checkout")
            continue
        (wt / leaf).symlink_to(src)
        print(f"  link     {leaf}/ -> {src}")

    print("  venv     .venv (its own -- never shared, #1207)")
    if _run("uv", "venv", "--quiet", str(wt / ".venv"), cwd=ROOT).returncode:
        print("  uv venv failed", file=sys.stderr)
        return 1

    # **The worktree's absolute path, not `.`** -- see the module docstring.
    # A relative `.` here installs whatever directory this process happens
    # to be in, which is the main checkout, and the result looks like
    # success until something reads `db.ROOT`.
    print("  install  -e <the worktree>, editable")
    done = _run("uv", "pip", "install", "-q",
                "--python", str(_venv_python(wt)), "-e", str(wt), cwd=ROOT)
    if done.returncode != 0:
        print(done.stderr.strip()[-400:], file=sys.stderr)
        return 1

    print("\nverifying -- a worktree whose gates are blind is worse than none")
    return check(only=wt)


def remove(name: str) -> int:
    wt = WAVES / name if not Path(name).exists() else Path(name)
    if not wt.exists():
        print(f"{wt} does not exist.", file=sys.stderr)
        return 2
    # The venv is not git's to remove and `git worktree remove` refuses
    # while it is there, being untracked content.
    shutil.rmtree(wt / ".venv", ignore_errors=True)
    for leaf in LINKED:
        (wt / leaf).unlink(missing_ok=True)
    done = _run("git", "worktree", "remove", "--force", str(wt), cwd=ROOT)
    if done.returncode != 0:
        print(done.stderr.strip(), file=sys.stderr)
        return 1
    print(f"removed {wt}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--add", metavar="NAME",
                    help="create and furnish a worktree for one agent")
    ap.add_argument("--session", metavar="NAME",
                    help="the same for a whole session, on a branch of that "
                    "name. The `parallel-sessions` skill says how they work "
                    "together")
    ap.add_argument("--base", default="HEAD",
                    help="what to branch from (default HEAD)")
    ap.add_argument("--remove", metavar="NAME", help="tear one down")
    ap.add_argument("--check", action="store_true",
                    help="audit every worktree's gates; the default")
    args = ap.parse_args()

    if args.add:
        return add(args.add, args.base)
    if args.session:
        bad = add(args.session, args.base, args.session)
        if not bad:
            print(f"\nstart it:  cd {WAVES / args.session} && claude\n"
                  f"then type: /rename {args.session}")
        return bad
    if args.remove:
        return remove(args.remove)
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
