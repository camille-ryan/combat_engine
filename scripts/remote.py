"""Run an expensive instrument on the desktop instead of here.

`audit wide` has cost **207 hours** across 459 runs and `drivers` another
76 across both its shapes -- about three quarters of everything this suite
has ever spent, off `check.py --history`. Both are wall-clock the tree
cannot be touched during, which is the real price: `CLAUDE.md`'s whole
"batch the gate, not the proof" section exists because a sweep freezes
work for half an hour.

**The desktop is about 2x slower, and getting that number right took
three attempts.** Measured 2026-11-27 with **both boxes idle**, five runs
a side:

```
                        this Mac   desktop
single-core py loop        0.38s     0.90s    2.4x slower
pooled, 24 CPU jobs    33.73 j/s 17.92 j/s    1.9x slower in AGGREGATE
read 925 files             0.15s     0.02s    desktop FASTER
spread over 5 runs         1.02x     1.00x    no throttling either side
```

So the module's original premise -- *"12 cores against this machine's
4+6"* -- was still wrong, and wrong in the way `CLAUDE.md` describes for
`reroll_after`: it compared a core **count** against core **speed**, and a
core is not a unit of work. Twelve slower threads lose to ten faster ones
on aggregate.

**But the first correction was wrong too, and by more.** It recorded 6.7x
single-core and 5.1x aggregate. Those were measured **while this module's
own wide sweep saturated all twelve threads of the box being
benchmarked** -- load average 12.16, four `audit` workers at 97% -- so the
figure was inflated about threefold by the measurer. Do not benchmark a
machine while running a job on it; and note that the per-instrument
figures taken from that same run (`ruff` 450s, `refs` 18.2s) are inflated
for the same reason and are not quoted here any more.

**It is the cores, and no configuration will close it.** Asked whether the
box might be on a spinning disk: ruled out three ways -- the benchmark
that shows the gap does no file I/O at all, the desktop is *faster* at
reading 925 files, and `rotational -> 1` on every device is a WSL2
artifact of virtualised block devices rather than evidence about the
hardware. An i7-8700K (6c/12t, 3.7GHz, 2017) doing that loop in 0.90s is
performing exactly as it should; a seven-year-old Intel core is simply
~2.4x slower than a current Apple core on single-threaded Python, which is
most of what these instruments are.

**So the trade is ~2x wall-clock for a tree that stays editable.** That is
a reasonable deal for a background check and a bad one for a gate you are
waiting on. The desktop is a different tree, so the Mac stays
editable throughout -- which is what `CLAUDE.md`'s whole "batch the gate"
section is organised around. That makes this worth having as a
**non-blocking second opinion you do not wait on**, and makes it the
wrong tool for:

* **the gate before a push** -- ~55 minutes locally against ~110 here, and
  you are waiting on the verdict either way;
* **`impact.py --record`** -- 1.3-3.0 hours locally, so roughly 2.5-6
  here. Possible, unlike the earlier estimate implied, but it is the one
  job that must not be interrupted: a recording writes `logs/impact.json`
  only at the **end**, so there is no resume and the whole run is the cost
  of a drop. Over ssh that is a worse bet than a local freeze.

Both of those bullets said "several hours" and "a day" when they were
derived from the 5x figure. Recomputed rather than left, because a stale
number in a recommendation is how the tool gets used for the wrong job.

## The transport is backwards on purpose

The desktop pulls; nothing is pushed to it. That is not a preference, it
is forced: the desktop's Windows OpenSSH `DefaultShell` is `wsl.exe`,
which does not accept `-c`, so **every** tool that runs a remote command
fails there -- `scp` exits 255 and `git ls-remote` reports
`bad line length character: I`, which is both of them reading wsl's
"Invalid command line argument" banner as protocol data.

What does work is an interactive session, so this module drives the
desktop by piping a shell script into `ssh -T` and reading its stdout.
Everything that moves bytes is therefore **desktop-initiated**: it pulls
the branch and the compendium from this Mac over Tailscale.

Changing `DefaultShell` to `bash.exe` would fix all of it in one registry
write, and was declined deliberately -- Camille uses that SSH path for
remote dev and `bash.exe` is Microsoft's deprecated shim, so a Windows
update removing it would break the dev workflow to save this module some
awkwardness. Asked directly, 2026-11-27:

    "I use ssh to the desktop for remote dev frequently. Will this impact
    that workflow?"

So the awkwardness stays here, where it is cheap.

## Six things make a remote verdict mean the same as a local one

A verdict from another machine is worth nothing unless it was measured on
the same code against the same data. Each of these refuses rather than
warns, because a soft failure here produces a *green* that certifies
nothing -- the shape `CLAUDE.md` calls out for the old nightly's skips.

1. **A clean tree.** A sweep on a dirty tree certifies no sha, remote or
   not, and the remote cannot even see uncommitted work -- it pulls
   commits.
2. **The same sha.** Checked after the pull, not assumed from it.
3. **The same `game.db`, table by table.** This is the one with teeth and
   the one nothing else would catch: the database is git-ignored and
   built, so the desktop has its *own*. Compared **per table**, not with
   one digest over the whole file -- `#1611` is why. A single hash said
   only "different"; per-table said *which*, which named the cause in one
   step. Without this check the remote could audit 23,896 rows against
   different numbers and report clean, and on its first build it would
   have: 16 of 37 tables differed, 15 of them the ones carrying a `spec`.
4. **The word lists exist there.** Checked before the build rather than
   after, because `sanitise` reads `/usr/share/dict/words` and `web2a` and
   silently writes different spec text without them -- with the row counts
   intact, so nothing shallower notices.
5. **The same Python minor.** The desktop first resolved 3.14.5 against
   this Mac's 3.13.14, because `requires-python` only says `>=3.13`. Two
   interpreters are two measurements.
6. **The same packages.** `uv pip freeze` on both sides, compared by name
   and version, with editable installs dropped -- this repo is one and
   its path differs per machine. Two `drivers` runs died over there for
   declared dependencies the desktop did not have, each after a full
   launch and a collect, and the first printed `red so far: none` beside
   `EXIT 1`. `--sync --venv` brings them into line instead of refusing.
   #1629.

(Six, not four. The heading said four and the list grew; the first two
added themselves on the first real run and the sixth on the first week of
real use, which is the honest account of how much a second machine has to
agree about.)

## What it must never do

**Commit, merge, push, or write a baseline.** `CLAUDE.md` gives rebuild,
wide sweep, map record, baseline writes, merge and push a single owner,
and a second machine does not get to be a second owner. The desktop
produces *files*; this Mac reads the per-field diff and commits. The
remote repo is left detached at the sha it ran, so it cannot be mistaken
for a place work happens.

## And the ledger is kept separate

`check.py --history` medians drive the cadence advice in `CLAUDE.md` --
"a 35-minute run once before a push" is read off them. Folding a 12-core
Linux box's timings into the same series would quietly move every one of
those numbers while appearing to be the same measurement. Remote runs are
recorded with `where="desktop"` so the two never average together.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import heavy

ROOT = Path(__file__).resolve().parent.parent

#: Where the work goes, and how it gets back. **Every one reads an
#: environment variable and falls back to today's value**, so nothing
#: changes unless one is set.
#:
#: Camille, asked directly, 2026-11-27, having noticed these were
#: hardcoded in a tracked file: env vars with the current values as
#: defaults.
#:
#: The coupling that prompted it is worth naming: `HERE` carried a
#: **tailnet hostname and a username**, and `HERE_REPO` an absolute path
#: under one home directory. That breaks silently if the tailnet is
#: re-keyed or either machine renamed, and it only ever worked from one
#: Mac. No names-rule problem -- nothing printed is in here -- but
#: machine identity in git is still the wrong place for it.
#:
#: Load-bearing in one direction only, which makes the failure mode kind:
#: `HERE` is what the **desktop** uses to pull from this Mac, so a wrong
#: value fails at `git fetch` or `scp` rather than producing a subtly
#: wrong run.

#: The desktop, as `~/.ssh/config` names it (Tailscale behind the alias).
HOST = os.environ.get("CE_REMOTE_HOST", "desktop")
#: Where its clone lives. Not a worktree of anything here -- a separate
#: clone, so nothing it does can reach this tree.
THERE = os.environ.get("CE_REMOTE_REPO", "~/proj/combat_engine")
#: How the desktop reaches this Mac. The Tailscale DNS name rather than
#: the 100.x address, because the address is only stable per node and the
#: name survives a re-key.
HERE = os.environ.get(
    "CE_LOCAL_SSH", "camille@camilles-macbook-air.tail9115a7.ts.net")
#: This checkout, as the desktop must address it to fetch from it.
#: Defaults to the directory this script lives in, which is almost always
#: right and is one fewer thing to keep in step.
HERE_REPO = os.environ.get("CE_LOCAL_REPO", str(ROOT))

#: Where a remote run leaves its log and its exit code.
RUNS = os.environ.get("CE_REMOTE_RUNS", "~/.combat-engine-runs")

#: What is worth sending. Off `check.py --history` medians, not off
#: `Instrument.heavy` -- that flag means "starts a server" (`api`,
#: `browser`) and says nothing about cost.
#:
#: **Three instruments are deliberately absent and must stay absent**,
#: each because its verdict is a property of the host rather than of the
#: tree. Measured on the first completed remote sweep:
#:
#: * **`leaks`** reads `/usr/share/dict/words` and `web2a` *directly, at
#:   runtime*, so a clean run there is not evidence about anything here.
#:   #1611.
#: * **`api` and `browser`** both start a server, and both failed with
#:   *"the server did not come up"* — the desktop already runs a
#:   `uvicorn` of Camille's, so the port is taken. A red that is about
#:   somebody else's process is the kind that teaches people to ignore
#:   red.
#:
#: And one to distrust rather than exclude: **`leaks-modules`** reported
#: `ok` there with the reason *"no modules under modules/, so there is
#: nothing to check against -- this machine"*. That is the same
#: degradation `#1207` fixed in `leaks` itself — an instrument passing
#: because its subject is absent — and it passes remotely for exactly
#: that reason. Its verdict from a remote run means nothing.
#:
#: `check.py --all` runs all of them, so a remote **sweep** inherits
#: these; the exclusions below only bind a single named instrument. Read
#: a remote sweep's `api`, `browser` and `leaks-modules` lines as
#: unmeasured rather than as results.
WORTH_IT = {
    "sweep": "uv run scripts/check.py --all",
    "audit": "uv run scripts/audit.py",
    "drivers": "uv run scripts/drivers.py",
    "replay": "uv run scripts/replay.py verify",
    "selfplay": "uv run scripts/selfplay.py",
    "train": "uv run --extra train scripts/train.py",
}

#: The two host files `etl/sanitise.py` reads. Checked before a build,
#: because without them the sanitiser silently writes **different spec
#: text** -- 15 of 37 tables, measured, with row counts intact so nothing
#: shallower notices. #1611.
DICTS = ("/usr/share/dict/words", "/usr/share/dict/web2a")

#: **No `PYTHONSAFEPATH`, and getting rid of it was the fix.**
#:
#: `scripts/types.py` used to shadow the stdlib `types` module. It happened
#: to work on the Mac -- stdlib `types` is in `sys.modules` before anything
#: asks -- and on this desktop the import order differs, so `enum` picked
#: up our file and `uv run scripts/build.py` died with a circular import
#: inside `re`. Setting `PYTHONSAFEPATH=1` stopped Python prepending the
#: script's directory and fixed that.
#:
#: It also broke **nine** sibling modules that `scripts/` imports by bare
#: name -- `audit`, `blocked`, `fight`, `impact`, `refs`, `scorecard`,
#: `spec`, `types`, `vocab` -- and the first real remote sweep died on
#: `ModuleNotFoundError: No module named 'vocab'`. The two needs are not
#: reconcilable through `PYTHONPATH`: an entry that makes `scripts/`
#: importable is an entry that shadows `types` again, because PYTHONPATH
#: is searched before the stdlib.
#:
#: So the module was renamed to `scripts/typecheck.py`, which removes the
#: shadow at the cause. Nothing imported it as a module -- all five
#: `types` imports in `drivers.py` are the stdlib's `SimpleNamespace` --
#: so the whole change was its filename, one `Instrument` argv, and four
#: prose mentions.
_PRELUDE = f"""set -u
cd {THERE}
export PATH="$HOME/.local/bin:$PATH"
export PYTHONUNBUFFERED=1
"""

#: Digest one table at a time, ordered by every column.
#:
#: **Per table and not one digest over the database**, which is the whole
#: lesson of `#1611`: a single hash said only "different", where this said
#: *which* -- `common_word` plus exactly the tables carrying a `spec`
#: column -- and that named the cause in one step. `impact._game_db_digest`
#: stays the right tool for "did a rebuild move anything"; this is the
#: tool for "are these two the same database, and if not, where".
_TABLE_DIGESTS = """
import hashlib, sqlite3
con = sqlite3.connect("file:data/game.db?mode=ro", uri=True)
for t in [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]:
    cols = [r[1] for r in con.execute('pragma table_info("%s")' % t)]
    h = hashlib.sha256()
    h.update((t + ":" + ",".join(cols) + chr(10)).encode())
    order = ", ".join('"%s"' % c for c in cols)
    for row in con.execute('SELECT * FROM "%s" ORDER BY %s' % (t, order)):
        h.update(repr(tuple(row)).encode())
    print("TD", t, h.hexdigest()[:16])
"""


def _packages(text: str) -> dict[str, str]:
    """`uv pip freeze` output as `{name: version}`, lower-cased.

    Editable installs are **dropped**, not compared: this very repo is
    one, and it resolves to a different absolute path on each machine, so
    including it would make the sets differ on every run forever.
    """
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-e "):
            continue
        if " @ " in line:          # a path or URL install, not a version
            continue
        if "==" not in line:
            continue
        name, _, ver = line.partition("==")
        out[name.strip().lower().replace("_", "-")] = ver.strip()
    return out


def models() -> str:
    """Where the desktop serves its models, from either machine. `""` for no idea.

    ssh is asked, because only its config knows what `HOST` stands for. `CE_MODELS_URL`
    says otherwise, for a day the desktop's main server is not the one to use. #2463.
    """
    if said_so := os.environ.get("CE_MODELS_URL", "").strip():
        return said_so.rstrip("/")
    if sys.platform != "darwin":
        return "http://127.0.0.1:11434"
    said = subprocess.run(["ssh", "-G", HOST], capture_output=True, text=True).stdout
    name = re.search(r"^hostname (\S+)$", said, re.M)
    return f"http://{name[1]}:11434" if name and name[1] != HOST else ""


def _ssh(script: str) -> str:
    """Run a shell script on the desktop, by stdin. Returns its output.

    **The output and not an exit code, deliberately.** What `ssh` returns
    here is the status of the *session*, not of the command inside it, so
    a remote instrument that failed and an ssh that dropped are the same
    number. Returning it would invite exactly that confusion; a launched
    run's real status is read from the `.rc` file it writes instead.

    **stdin and not an argument**, for the reason in the module docstring:
    the desktop's SSH shell cannot take a command. `ssh -T` to avoid a
    pty, so the output is not line-wrapped or echoed back.

    NULs are stripped because the Windows side emits UTF-16 for anything
    its own shell prints, and one of those bytes in the middle of a digest
    comparison is a silent mismatch.
    """
    done = subprocess.run(
        ["ssh", "-T", "-o", "BatchMode=yes", HOST],
        input=_PRELUDE + script, capture_output=True, text=True,
    )
    return (done.stdout + done.stderr).replace("\x00", "")


#: Put in front of anything that changes the desktop's tree, because a sweep
#: may be reading it. Held for that one script; the job takes its own. #1874.
_ALONE = f"""
mkdir -p ~/{heavy.LOCKS.name}
exec 9>>~/{heavy.LOCKS.name}/cpu.lock
if ! flock -w 1 9; then
  echo "HEAVY BUSY $(cat ~/{heavy.LOCKS.name}/cpu.lock)"; exit 0
fi
"""


def _idle(out: str) -> None:
    for line in out.splitlines():
        if line.startswith("HEAVY BUSY "):
            print("BUSY: a heavy job already has the desktop, so nothing"
                  " there was touched.\n  "
                  + heavy.who(line.removeprefix("HEAVY BUSY ")),
                  file=sys.stderr)
            raise SystemExit(heavy.BUSY)


def _local(*argv: str) -> str:
    return subprocess.run(argv, cwd=ROOT, capture_output=True,
                          text=True).stdout.strip()


def _tables_here() -> dict[str, str]:
    """This machine's per-table digests, by the same code the remote runs."""
    done = subprocess.run([sys.executable, "-c", _TABLE_DIGESTS],
                          cwd=ROOT, capture_output=True, text=True)
    return _parse_tables(done.stdout)


def _parse_tables(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        bits = line.split()
        if len(bits) == 3 and bits[0] == "TD":
            out[bits[1]] = bits[2]
    return out


def sync(*, rebuild: bool = False, venv: bool = False) -> str:
    """Bring the desktop to this tree's commit and data. Returns the sha.

    Refuses on a dirty tree before doing any work, because everything
    after it would be measuring a commit that is not what is being worked
    on.
    """
    dirty = _local("git", "status", "--porcelain")
    if dirty:
        raise SystemExit(
            "the tree is dirty, so a remote run would certify a sha that is\n"
            "not what you are working on. Commit first.\n" + dirty)
    sha = _local("git", "rev-parse", "HEAD")

    # The desktop fetches from here and detaches. **Detached deliberately**
    # -- a checked-out branch on the remote invites somebody to commit on
    # it, and the remote is not an owner of anything.
    # **Discard the fixtures the remote wrote, before checking out.**
    # A sweep over there rewrites `scripts/fixtures/audited.json` by
    # design, so the next `--sync` met git's "Please commit your
    # changes" and refused -- a correct refusal about a file whose
    # authority is *this* machine, and which `--baseline` is the way to
    # bring back. So the remote's copy is thrown away rather than
    # blocking the sync. Scoped to that directory: anything else dirty
    # over there is somebody editing the remote, which is not a thing
    # the remote is for, and the checkout below will still refuse. #1629.
    out = _ssh(_ALONE + f"""
git checkout --quiet -- scripts/fixtures 2>/dev/null || true
git fetch --quiet "{HERE}:{HERE_REPO}" HEAD 2>&1 | tail -3
git checkout --quiet --detach {sha} 2>&1 | tail -3
echo "SHA $(git rev-parse HEAD)"
if [ ! -f compendium.sqlite ]; then
  echo "FETCHING COMPENDIUM"
  scp -q -o StrictHostKeyChecking=accept-new \
      "{HERE}:{HERE_REPO}/compendium.sqlite" compendium.sqlite \
    && echo "COMPENDIUM OK" || echo "COMPENDIUM FAILED"
fi
""")
    _idle(out)
    if f"SHA {sha}" not in out:
        raise SystemExit(f"the desktop is not at {sha[:9]}:\n{out}")
    if "COMPENDIUM FAILED" in out:
        raise SystemExit(f"could not pull the compendium:\n{out}")

    # **The dictionaries, before the build and not after it.** Without
    # them `sanitise` writes different spec text and the build still
    # succeeds, so checking afterwards would mean paying four minutes to
    # be told what one `test -f` knows. #1611.
    missing = "\n".join(f'test -f {d} || echo "NODICT {d}"' for d in DICTS)
    out = _ssh(missing)
    gone = [ln.split(None, 1)[1] for ln in out.splitlines()
            if ln.startswith("NODICT ")]
    if gone:
        raise SystemExit(
            "the desktop is missing the word lists `etl/sanitise.py` reads:\n"
            + "".join(f"  {g}\n" for g in gone) +
            "Without them the sanitiser decides what is a printed name\n"
            "against nothing, and writes different spec text in 15 tables\n"
            "while the row counts stay intact. See #1611. Fix with:\n"
            "  sudo mkdir -p /usr/share/dict && \\\n"
            "    sudo cp ~/dict-words /usr/share/dict/words && \\\n"
            "    sudo cp ~/dict-web2a /usr/share/dict/web2a")

    if rebuild:
        out = _ssh(_ALONE
                   + "echo BUILDING; uv run scripts/build.py 2>&1 | tail -3")
        _idle(out)
        print(out.strip())
    else:
        out = _ssh('test -f data/game.db || echo "NODB"')
        if "NODB" in out:
            raise SystemExit("the desktop has no data/game.db -- --rebuild")

    want = _tables_here()
    # **A heredoc, not `python -c`.** The script is multi-line, and handing
    # it over as a quoted argument puts literal backslash-n in the source:
    # the first attempt died with `SyntaxError: unexpected character after
    # line continuation character`. Quoted delimiter so the remote shell
    # expands nothing inside it.
    out = _ssh("cat > /tmp/ce_tdig.py <<'PROBE'\n"
               + _TABLE_DIGESTS
               + "\nPROBE\nuv run python /tmp/ce_tdig.py\n")
    got = _parse_tables(out)
    if not got:
        raise SystemExit(f"the desktop returned no table digests:\n{out}")
    differ = sorted(t for t in set(want) | set(got)
                    if want.get(t) != got.get(t))
    if differ:
        raise SystemExit(
            "the desktop's data/game.db is not this one, so any verdict\n"
            "from it would be about different numbers. Tables that differ:\n"
            + "".join(f"  {t:18} here={want.get(t, '-')}"
                      f" desktop={got.get(t, '-')}\n" for t in differ) +
            "\nIf these are the spec tables plus `common_word`, it is the\n"
            "word-list divergence in #1611 and not a stale build.")
    _check_venv(fix=venv)
    print(f"# desktop at {sha[:9]}, all {len(want)} tables match")
    return sha


def _check_venv(*, fix: bool = False) -> None:
    """The sixth axis: the desktop can actually import what it needs.

    **The one thing `--sync` checked nothing about, and the one that
    silently decides whether an instrument can run at all.** `#1629`:
    two `drivers` runs died there for declared dependencies the desktop
    did not have -- `regex` from the `modules` extra, then `pydantic`
    through `api/dto.py` -- each after a full launch and a collect, so
    each cost a ~40 minute round trip that reported nothing. The first
    one printed `red so far: none` beside `EXIT 1`, which reads like a
    clean run to anything that looks only at the summary line.

    **The resolved set, not "a venv exists".** `uv.lock` is tracked and
    both sides share it, so the honest question is whether the installed
    packages agree -- and `uv pip freeze` answers it on both sides with
    no network. Editable installs are dropped by `_packages`, because
    this repo is one and its path differs per machine.

    Reports **what** differs rather than a count, which is the whole
    value: `regex` missing and `pydantic` missing are two different
    errors 40 minutes apart, and a digest comparison would have said
    only "the venvs differ" both times.
    """
    here = _packages(_local("uv", "pip", "freeze"))
    if not here:
        print("# venv: could not read this machine's packages, so the"
              " comparison is SKIPPED rather than passed")
        return
    there = _packages(_ssh("uv pip freeze 2>&1"))
    if not there:
        raise SystemExit(
            "the desktop returned no package list, so nothing can be said\n"
            "about whether an instrument can import what it needs. Run\n"
            "  uv sync --all-extras --all-groups\n"
            "over there, or `--sync --venv` to do it from here.")
    absent = sorted(n for n in here if n not in there)
    moved = sorted(n for n in here
                   if n in there and here[n] != there[n])
    if not absent and not moved:
        print(f"# venv: {len(here)} package(s) match")
        return
    if not fix:
        raise SystemExit(
            "the desktop's venv is not this one, so an instrument there may\n"
            "die on an import after the whole run has been paid for. #1629.\n"
            + "".join(f"  ABSENT  {n} {here[n]}\n" for n in absent)
            + "".join(f"  VERSION {n} here={here[n]}"
                      f" desktop={there[n]}\n" for n in moved)
            + "\nFix from here with `--sync --venv`, which runs\n"
              "`uv sync --all-extras --all-groups` over there.")
    print(f"# venv: {len(absent)} absent, {len(moved)} at another version"
          " -- syncing")
    out = _ssh("uv sync --all-extras --all-groups 2>&1 | tail -4")
    print(out.strip())
    there = _packages(_ssh("uv pip freeze 2>&1"))
    still = sorted(n for n in here
                   if n not in there or here[n] != there[n])
    if still:
        raise SystemExit(
            "the sync ran and the sets still differ, which is a lock or an\n"
            "extra this repo does not declare rather than a stale venv:\n"
            + "".join(f"  {n} here={here[n]}"
                      f" desktop={there.get(n, 'ABSENT')}\n" for n in still))
    print(f"# venv: {len(here)} package(s) match now")


def _hold(pid: int) -> None:
    """Keep a connection open for as long as that job on the desktop lives. #2509.

    Linux there closes soon after its last connection ends, and takes every job with it.
    A process of its own, so it outlives this one; a dropped line is taken up again.
    """
    subprocess.Popen(
        ["sh", "-c", 'for _ in 1 2 3 4 5 6 7 8; do printf "%s\\n" "$1" | '
         'ssh -T -o BatchMode=yes -o ControlPath=none -o ServerAliveInterval=30 "$2" '
         "&& exit; sleep 5; done",
         "hold", f"while kill -0 {pid} 2>/dev/null; do sleep 10; done; exit 0", HOST],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True)


def launch(name: str, extra: list[str]) -> None:
    """Start an instrument on the desktop, detached, and return at once."""
    if name not in WORTH_IT:
        raise SystemExit(
            f"{name} is not one of the instruments worth sending: "
            f"{', '.join(sorted(WORTH_IT))}.\n"
            "The others cost less than the round trip.")
    sha = sync()
    # **A flag the canned command already carries is dropped**, so
    # `remote.py sweep --all` does not run `check.py --all --all`. Since
    # `#1629` made `rest` an `argparse.REMAINDER`, passing the flag is the
    # natural spelling and `sweep` already means `--all` -- harmless to
    # argparse, and a confusing line in `ps` on the far end, which is
    # where somebody checks whether the run is the one they launched.
    base = WORTH_IT[name]
    rest = [a for a in extra if a not in base.split()]
    argv = base + ("" if not rest else " " + " ".join(rest))
    # `nohup ... &` and not `setsid`: `setsid` is absent on macOS and this
    # script is read here, so keeping one spelling that works on both ends
    # avoids a launcher that fails silently and leaves the previous run
    # looking like the new one.
    # **A script file and `setsid`, because the first version lost the
    # run.** It inlined the command into `nohup sh -c '...' &` with
    # nested quoting, and when the piped stdin ended the shell exited and
    # took the background job with it: the run directory was created and
    # no log, no `.rc` and no process ever appeared. `--collect` then said
    # `NO SUCH RUN`, which was at least honest about it.
    #
    # `setsid` is right here where it would be wrong on this Mac -- the
    # desktop is Linux and has it; macOS does not, and a launcher that
    # fails silently leaves the PREVIOUS run looking like the new one.
    #
    # The pid is written down and checked, rather than pattern-matching
    # for a python that looks right -- which is the check that cannot tell
    # a new run from an old one.
    out = _ssh(f"""
mkdir -p {RUNS}
log={RUNS}/{name}-{sha[:9]}.log
if [ -f "$log".pid ] && kill -0 "$(cat "$log".pid)" 2>/dev/null; then
  echo "ALREADY RUNNING $(cat "$log".pid)"; exit 0
fi
rm -f "$log".sh.rc
cat > "$log".job <<'JOB'
if [ "$(git rev-parse HEAD)" != "{sha}" ]; then
  echo "the desktop was moved to another commit before this started"; exit 1
fi
{argv}
JOB
cat > "$log".sh <<'RUNNER'
cd {THERE}
export PATH="$HOME/.local/bin:$PATH"
export PYTHONUNBUFFERED=1
uv run scripts/heavy.py run cpu -- bash "${{0%.sh}}.job"
echo $? > "$0".rc
RUNNER
setsid bash "$log".sh < /dev/null > "$log" 2>&1 &
echo $! > "$log".pid
disown || true
# Until it has the lock: a refused job is alive for its first second too.
for _ in $(seq 30); do
  grep -q "^# heavy: took" "$log" && break
  kill -0 "$(cat "$log".pid)" 2>/dev/null || break
  sleep 1
done
if grep -q "^# heavy: took" "$log"; then
  echo "LAUNCHED pid=$(cat "$log".pid) $log"
else
  echo "LAUNCH FAILED -- it never got the lock"; tail -5 "$log"
fi
""")
    if "LAUNCH FAILED" in out:
        raise SystemExit(out)
    if "ALREADY RUNNING" in out:
        raise SystemExit(f"{name} is already running on the desktop")
    if pid := re.search(r"LAUNCHED pid=(\d+)", out):
        _hold(int(pid[1]))
    print(out.strip())
    print(f"# collect with: uv run scripts/remote.py --collect {name}")


def collect(name: str) -> None:
    """Report a remote run's state, and its verdict once it has one.

    **Finds the run by name, not by current HEAD**, and that is a fix
    rather than a convenience. The first version keyed the log on
    `git rev-parse HEAD`, so the moment anything was committed locally the
    collector reported `NO SUCH RUN` about a sweep running perfectly --
    and committing while it runs is the entire reason to run it remotely.
    A run is identified by what it ran; which sha that was is something to
    **report**, not to assume.

    **Progress comes from the desktop's `logs/instruments.jsonl`, not from
    the log file**, which stays empty for most of a run even with
    `PYTHONUNBUFFERED=1` -- `check.py` prints its table at the end. The
    ledger gains a row per instrument as each finishes, so it is the only
    live signal, and reading it by hand over ssh was the first thing this
    module made me do twice.

    The ledger is parsed **here**, not over there. The first attempt
    embedded a Python heredoc inside an f-string inside a shell script and
    the markers were read as Python -- the same nested-quoting fault that
    broke the digest probe and the launcher. One `cat` and a local loop
    cannot have it.
    """
    out = _ssh(f"""
log=$(ls -1t {RUNS}/{name}-*.log 2>/dev/null | head -1)
if [ -z "$log" ]; then echo "NO SUCH RUN"; exit 0; fi
echo "RUN $(basename "$log")"
if [ -f "$log".sh.rc ]; then echo "EXIT $(cat "$log".sh.rc)";
elif [ -f "$log".pid ] && kill -0 "$(cat "$log".pid)" 2>/dev/null; then
  echo "STILL RUNNING pid=$(cat "$log".pid)";
else echo "NO RC AND NO PROCESS -- the run died"; fi
echo "---- last 40 ----"
tail -40 "$log"
echo "---- baseline moved? ----"
git status --porcelain scripts/fixtures/ | head
""")
    print(out)
    if "NO SUCH RUN" in out:
        return

    sha = ""
    for line in out.splitlines():
        if line.startswith("RUN "):
            sha = line.split("-")[-1].removesuffix(".log")
    if sha:
        ledger = _ssh("cat logs/instruments.jsonl 2>/dev/null | tail -400")
        rows = []
        for line in ledger.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
        # **Compared on the SHORTER of the two, because the lengths
        # differ.** `check.py` records an 8-character sha and the run's
        # filename carries 9, so `stored.startswith(sha[:9])` is False for
        # every row -- which reported `0 instrument(s) recorded` through a
        # whole sweep that was logging fine. A prefix test needs to know
        # which side is the prefix.
        mine = [r for r in rows
                if str(r.get("commit", ""))[:8] == sha[:8]]
        # **A skip is neither red nor ok**, and reading only `ok` called it
        # red: `leaks-modules` printed SKIP in the run log and appeared
        # under "red so far" in the same output, because a machine with no
        # `modules/` has nothing for it to check. `check.py` records
        # `skipped` now; rows written before that do not, hence `.get`.
        red = [r["name"] for r in mine
               if not r.get("ok") and not r.get("skipped")]
        skipped = [r["name"] for r in mine if r.get("skipped")]
        print(f"  {len(mine)} instrument(s) recorded for {sha[:9]}")
        print(f"  red so far: {', '.join(red) if red else 'none'}")
        if skipped:
            print(f"  skipped (nothing in scope here): {', '.join(skipped)}")
        for r in mine[-6:]:
            mark = ("SKIP" if r.get("skipped")
                    else "ok " if r.get("ok") else "RED")
            print(f"    {r.get('name', '?'):14} {r.get('seconds', 0):8.1f}s"
                  f" {mark}")

    # **The state, repeated LAST.** It is printed first, above a 40-line
    # log tail, and this is the only output in the suite shaped that way --
    # `check.py`, `leaks.py`, `drivers.py` and `audit.py` all put their
    # verdict at the end, so `| tail` is the habit the rest of the tools
    # train and it drops exactly this line here.
    #
    # It cost an hour. A remote sweep died after 7 of 31 instruments and
    # every `--collect` was read through `tail -12`, so it kept printing
    # `7 instrument(s) recorded / red so far: types` -- identical to a run
    # in progress -- while three commits landed believing the owed sweep
    # was in hand. The detection above had been right the whole time.
    #
    # One line rather than a reordering, because the state belongs at the
    # top too: somebody running this interactively wants it before the log
    # tail scrolls past. #1739.
    state = next((line for line in out.splitlines()
                  if line.startswith(("EXIT ", "STILL RUNNING",
                                      "NO RC AND NO"))), "state unreadable")
    if "STILL RUNNING" not in out:
        print("# a baseline listed above is the desktop's file. Bring it"
              " back\n# with --baseline and read the per-field diff HERE"
              " before\n# committing it -- the remote is not an owner.")
    # **Genuinely last, after the baseline note**, so `tail -1` carries
    # it. Printing it above that note left it third from the end, which
    # is the same bug with a smaller number.
    print(f"  state: {state}")


def baseline(name: str) -> None:
    """Print a baseline the remote run wrote, for this machine to commit."""
    out = _ssh(f"cat scripts/fixtures/{name}")
    if not out.strip():
        raise SystemExit(f"the desktop has nothing at scripts/fixtures/{name}")
    try:
        json.loads(out)
    except ValueError as exc:
        raise SystemExit(
            f"that did not come back as JSON ({exc}):\n{out[:300]}") from exc
    (ROOT / "scripts" / "fixtures" / name).write_text(out)
    print(f"# wrote scripts/fixtures/{name} from the desktop.\n"
          "# READ THE PER-FIELD DIFF before committing; it is its own commit.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("instrument", nargs="?", help="what to run over there")
    # **`REMAINDER`, so a flag for the instrument reaches it.**
    # `remote.py drivers --tries 40` was rejected with
    # `unrecognized arguments: --tries`: with `nargs="*"` argparse claims
    # any leading dash for itself, so the separator was mandatory and
    # undocumented. `--` still works and is still the clearer spelling.
    # #1629.
    ap.add_argument("rest", nargs=argparse.REMAINDER,
                    help="arguments for it; a leading `--` is optional now")
    ap.add_argument("--sync", action="store_true",
                    help="bring the desktop to this commit first; with no "
                         "instrument named, stop there")
    ap.add_argument("--rebuild", action="store_true",
                    help="rebuild the desktop's game.db during --sync")
    ap.add_argument("--venv", action="store_true",
                    help="bring the desktop's packages into line during "
                         "--sync, instead of refusing")
    ap.add_argument("--collect", metavar="NAME", help="report a run's state")
    ap.add_argument("--baseline", metavar="FILE",
                    help="fetch a fixture the remote wrote")
    args = ap.parse_args()

    if args.collect:
        collect(args.collect)
    elif args.baseline:
        baseline(args.baseline)
    elif args.sync and args.instrument:
        # **Sync THEN launch, which this used to drop on the floor.** The
        # dispatch was a chain of `elif`, so `--sync` won and the named
        # instrument was discarded in silence -- and the run reported
        # **exit 0** after printing a plausible two-line preflight
        # (`venv: 41 package(s) match`, `desktop at <sha>, all 39 tables
        # match`), which reads exactly like a launch. Two drivers suites
        # were "offloaded" that way and neither existed: the newest
        # `drivers-*.log` on the desktop was three days old.
        #
        # `--sync drivers` cannot sensibly mean "sync and ignore the word
        # drivers", so doing both is the only reading, and it is the
        # spelling anybody reaching for an offload writes first.
        sync(rebuild=args.rebuild, venv=args.venv)
        launch(args.instrument, args.rest)
    elif args.sync:
        sync(rebuild=args.rebuild, venv=args.venv)
    elif args.instrument:
        launch(args.instrument, args.rest)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
