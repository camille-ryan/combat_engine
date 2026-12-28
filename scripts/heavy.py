#!/usr/bin/env python
"""One heavy job at a time on this Mac, on the desktop, and on its card. #1874.

    uv run scripts/heavy.py                         who has what
    uv run scripts/heavy.py run cpu -- <command>    run it holding this machine
    uv run scripts/heavy.py run gpu -- <command>    ...holding the desktop's card

From Python, before the work starts: `heavy.take("cpu", "what this is")`.

A taken lock stops the new job with exit `BUSY` and says who has it. It never
waits: who goes first is a person's call.

**On this Mac `cpu` is refused as well when memory or disk is short**, with the
same exit. It is Camille's own machine: on 2026-12-24 our jobs filled its memory,
then its disk, and Camille had to close other programs to go on. #2142.

**On the desktop both locks are refused when little memory is free.** A model that
is all on the card can still hold 8 GB of ordinary memory, and the practice days
beside it hold the cpu, each with its own lock. #2115.

**The lock is an `flock` on a file in the home directory**, so every worktree
sees one lock, and the kernel frees it when the last process holding it dies.
There is no pid to go stale and nothing to clear by hand.

* **A child is covered by holding its parent's open file, not by being told
  so.** `passing()` hands the file on. So `check.py` does not refuse its own
  `audit`, and an `audit` that outlives a killed `check.py` still holds it.
* **`cpu` is per machine.** A job on the desktop takes it there, because it
  outlives whatever here launched it.
* **`gpu` lives on the desktop.** From this Mac an ssh session holds it, fed a
  line every `BEAT` seconds. The job holds a pipe to that session's keeper, so
  the job's death ends it; silence for `LAPSE` seconds ends it too, which is
  what stops a dropped network leaving the card locked.

A free `gpu` lock is not a free card: a model stays loaded after its last
request, and other programs take no lock. The bare command prints the memory.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import json
import os
import select
import shlex
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
HOST = os.environ.get("CE_REMOTE_HOST", "desktop")
#: Not overridable: a lock somebody can point elsewhere is not one lock.
LOCKS = Path.home() / ".combat-engine-locks"
NAMES = ("cpu", "gpu")
#: `EX_TEMPFAIL`. Its own code, so a caller can tell "refused" from "failed".
BUSY = 75
#: Fights in one run before it counts as heavy: about five minutes at 6s each.
FIGHTS = 40
#: What this Mac must have free before a heavy job: memory in per cent, disk in GB.
MEMORY, DISK = 35, 5
#: What the desktop must have free, in MB: 2.8 GB was left when its jobs had to stop.
SPARE = 3000
#: Free memory in MB, then the largest program's MB and name. Runs in the desktop's shell.
_SPARE = ("$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)"
          " $(ps -eo rss=,comm= --sort=-rss | awk 'NR==1 {print int($1/1024), $2}')")
BEAT = 15
LAPSE = 60

_AWAY = sys.platform == "darwin"
_held: dict[str, int] = {}


def _var(name: str) -> str:
    return f"CE_HEAVY_{name.upper()}"


def _mark(fd: int) -> str:
    s = os.fstat(fd)
    return f"{fd}:{s.st_dev}:{s.st_ino}"


def _covered(name: str) -> bool:
    """Do we already hold it, ourselves or through whoever started us?

    The descriptor is checked against the file it was opened on, so a
    variable left behind without its file proves nothing.
    """
    if name in _held:
        return True
    was = os.environ.get(_var(name), "")
    try:
        fd = int(was.split(":")[0])
        if _mark(fd) != was:
            return False
        if stat.S_ISREG(os.fstat(fd).st_mode):
            here = (LOCKS / f"{name}.lock").stat()
            if (here.st_dev, here.st_ino) != (os.fstat(fd).st_dev,
                                              os.fstat(fd).st_ino):
                return False
    except (ValueError, OSError):
        return False
    _keep(name, fd)
    return True


def _keep(name: str, fd: int) -> None:
    _held[name] = fd
    os.environ[_var(name)] = _mark(fd)

    # A forked pool worker must not hold it: orphaned by a kill, it would sit
    # idle and keep the lock for ever. `subprocess` does not run this.
    def drop() -> None:
        if _held.pop(name, None) is not None:
            os.environ.pop(_var(name), None)
            os.close(fd)

    os.register_at_fork(after_in_child=drop)


def passing() -> tuple[int, ...]:
    """What to give `subprocess` as `pass_fds`, so a child is covered."""
    return tuple(_held.values())


def _record(what: str) -> str:
    return json.dumps({
        "pid": os.getpid(), "host": os.uname().nodename, "tree": ROOT.name,
        "what": what, "since": time.strftime("%Y-%m-%d %H:%M:%S")})


def who(text: str, path: Path | None = None) -> str:
    try:
        r = json.loads(text)
    except ValueError:
        return "somebody who left no record"
    said = (f"{r['what']}\n  from {r['tree']} on {r['host']},"
            f" pid {r['pid']}, since {r['since']}")
    if path is None or r["host"] != os.uname().nodename:
        return said
    try:
        os.kill(r["pid"], 0)
    except ProcessLookupError:
        pids = subprocess.run(["lsof", "-t", str(path)], capture_output=True,
                              text=True).stdout.split() \
            if shutil.which("lsof") else []
        said += ("\n  that process is gone, but one it started is still"
                 " running" + (f": pid {', '.join(pids)}" if pids else ""))
    except PermissionError:
        pass
    return said


def _refuse(name: str, who: str) -> None:
    where = ("the desktop's graphics card" if name == "gpu"
             else f"this machine ({os.uname().nodename})")
    print(f"BUSY: a heavy job already has {where}, so this one did not"
          f" start.\n  {who}", file=sys.stderr, flush=True)
    raise SystemExit(BUSY)


def room() -> tuple[int, int]:
    """This Mac's free memory in per cent, as macOS counts it, and free disk in GB."""
    said = subprocess.run(["sysctl", "-n", "kern.memorystatus_level"],
                          capture_output=True, text=True, check=True).stdout
    return int(said), shutil.disk_usage(Path.home()).free // 10**9


def _short(said: str) -> str:
    free, most, name = said.split(None, 2)
    return (f"{free} MB of the desktop's memory free, {SPARE} needed;"
            f" the most is held by {name}, {most} MB")


def _need_room() -> None:
    if not _AWAY:
        said = subprocess.run(["bash", "-c", f"echo {_SPARE}"], capture_output=True,
                              text=True, check=True).stdout
        if int(said.split()[0]) < SPARE:
            print(f"BUSY: short of memory, so this did not start.\n  {_short(said)}",
                  file=sys.stderr, flush=True)
            raise SystemExit(BUSY)
        return
    memory, disk = room()
    if memory >= MEMORY and disk >= DISK:
        return
    print(f"BUSY: this Mac is short of room, so this did not start.\n  {memory}% of"
          f" memory free, {MEMORY}% needed; {disk} GB of disk free, {DISK} needed",
          file=sys.stderr, flush=True)
    raise SystemExit(BUSY)


def _grab(path: Path, wait: float) -> int | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    until = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= until:
                os.close(fd)
                return None
            time.sleep(0.1)


def take(name: str, what: str) -> None:
    """Hold `name` until this process and its covered children are gone.

    Exits `BUSY` when somebody else has it.
    """
    if name not in NAMES:
        raise ValueError(f"no lock named {name}; there is {', '.join(NAMES)}")
    if _covered(name):
        return
    if name == "gpu" and _AWAY:
        _take_away(name, what)
        return
    _need_room()
    path = LOCKS / f"{name}.lock"
    # Half a second, because `status` takes it for an instant to look.
    fd = _grab(path, 0.5)
    if fd is None:
        _refuse(name, who(path.read_text(), path))
        return
    os.ftruncate(fd, 0)
    os.pwrite(fd, _record(what).encode(), 0)
    _keep(name, fd)
    print(f"# heavy: took {name} for {what}", file=sys.stderr, flush=True)


def card(url: str, what: str) -> None:
    """Hold the desktop's card for a model at `url`, unless it is this Mac's.

    On the desktop the same address is the card, so there it does lock.

    Call it just before the first real request, so a run that finds every
    answer already saved takes nothing.
    """
    at = urlsplit(url)
    if _AWAY and at.port == 11434 and at.hostname in (
            "127.0.0.1", "localhost", "::1"):
        return
    take("gpu", what)


def give(name: str) -> None:
    """Let go of `name` before this process ends, for a job that needs it briefly."""
    fd = _held.pop(name, None)
    if fd is not None:
        os.environ.pop(_var(name), None)
        os.close(fd)


def _take_away(name: str, what: str) -> None:
    r, w = os.pipe()
    keeper = subprocess.Popen(
        [sys.executable, __file__, "_keep", name, _record(what)],
        stdin=r, stdout=subprocess.PIPE, text=True, start_new_session=True)
    os.close(r)
    assert keeper.stdout is not None
    said = keeper.stdout.readline().strip()
    if said != "HELD":
        os.close(w)
        if said.startswith("BUSY "):
            _refuse(name, who(base64.b64decode(said[5:]).decode()))
        if said.startswith("SHORT "):
            print(f"BUSY: short of memory, so this did not start.\n  {_short(said[6:])}",
                  file=sys.stderr, flush=True)
            raise SystemExit(BUSY)
        print(f"BUSY: could not ask the desktop who has its card, so this"
              f" did not start.\n  {said or 'no answer'}", file=sys.stderr)
        raise SystemExit(BUSY)
    _keep(name, w)
    print(f"# heavy: took {name} for {what}", file=sys.stderr, flush=True)


def _script(name: str, record: str, room: bool) -> str:
    lock = f"~/{LOCKS.name}/{name}.lock"
    blob = base64.b64encode(record.encode()).decode()
    # The loop and `exit` are one line: `read` eats every line after it.
    look = (f"M=\"{_SPARE}\"; if [ ${{M%% *}} -lt {SPARE} ]; then echo \"SHORT $M\";"
            f" exit; fi\n") if room else ""
    return (f"mkdir -p ~/{LOCKS.name}\n{look}"
            f"exec 9>>{lock}\n"
            f"if ! flock -w 1 9; then echo \"BUSY $(base64 -w0 {lock})\";"
            f" exit; fi\n"
            f"echo {blob} | base64 -d > {lock}\n"
            f"echo HELD\n"
            f"{{ while read -r -t {LAPSE} _; do :; done; exit; }}\n")


def _keeper(name: str, record: str) -> int:
    """Hold a lock on the desktop until our stdin closes."""
    first = True
    while True:
        ssh = subprocess.Popen(
            ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
             "-o", "ServerAliveInterval=15", HOST],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace")
        assert ssh.stdin is not None and ssh.stdout is not None
        with contextlib.suppress(OSError):  # said by the empty reply below
            # Taking it back asks for no room: the job that held it is what fills it.
            ssh.stdin.write(_script(name, record, room=first))
            ssh.stdin.flush()
        last = ""
        for line in ssh.stdout:
            last = line.replace("\0", "").strip() or last
            if last == "HELD" or last.startswith("BUSY "):
                break
        if first:
            print(last, flush=True)
            if last != "HELD":
                ssh.kill()
                return BUSY
            # The caller stops reading here, and its own caller may be
            # waiting for our output to close.
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        elif last == "HELD":
            print(f"# heavy: {name} is held again", file=sys.stderr)
        first = False
        while last == "HELD":
            ready, _, _ = select.select([0], [], [], BEAT)
            if ready and not os.read(0, 1):
                ssh.stdin.close()
                ssh.wait()
                return 0
            try:
                ssh.stdin.write("\n")
                ssh.stdin.flush()
            except OSError:
                break
            if ssh.poll() is not None:
                break
        ssh.kill()
        with contextlib.suppress(OSError):
            ssh.stdin.close()
        if last == "HELD":
            print(f"# heavy: LOST the {name} lock; trying to take it back",
                  file=sys.stderr, flush=True)
        ready, _, _ = select.select([0], [], [], BEAT)
        if ready and not os.read(0, 1):
            return 0


def status() -> int:
    for name in NAMES:
        if name == "gpu" and _AWAY:
            continue
        path = LOCKS / f"{name}.lock"
        fd = _grab(path, 0)
        if fd is None:
            print(f"{name} on {os.uname().nodename}: TAKEN"
                  f"\n  {who(path.read_text(), path)}")
        else:
            os.close(fd)
            print(f"{name} on {os.uname().nodename}: free")
    if not _AWAY:
        return 0
    print("free on this Mac: {}% of memory, {} GB of disk".format(*room()))
    ask = "".join(
        f"L=~/{LOCKS.name}/{n}.lock; if [ ! -f $L ] || flock -n $L true;"
        f" then echo 'FREE {n}'; else echo \"TAKEN {n} $(base64 -w0 $L)\";"
        f" fi\n" for n in NAMES)
    ask += ("echo CARD $(nvidia-smi --query-gpu=memory.used,memory.total"
            " --format=csv,noheader)\n"
            f"echo SPARE {_SPARE}\nexit\n")
    done = subprocess.run(
        ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", HOST],
        input=ask, capture_output=True, text=True, errors="replace")
    heard = False
    for line in done.stdout.replace("\0", "").splitlines():
        kind, _, rest = line.partition(" ")
        if kind == "FREE":
            print(f"{rest} on the desktop: free")
        elif kind == "TAKEN":
            name, _, blob = rest.partition(" ")
            print(f"{name} on the desktop: TAKEN\n  "
                  + who(base64.b64decode(blob).decode()))
        elif kind == "CARD":
            print(f"card memory in use: {rest}, by anything at all")
        elif kind == "SPARE":
            print(_short(rest))
        heard = heard or kind in ("FREE", "TAKEN")
    if not heard:
        print("the desktop did not answer, so its locks are UNKNOWN")
        return 1
    return 0


def main() -> int:
    argv = sys.argv[1:]
    if not argv or argv == ["status"]:
        return status()
    if argv[0] == "_keep":
        return _keeper(argv[1], argv[2])
    if argv[0] == "run" and len(argv) > 3 and argv[1] in NAMES \
            and argv[2] == "--":
        cmd = argv[3:]
        take(argv[1], shlex.join(cmd))
        # `exec`, so no wrapper is left to be killed in the job's place.
        for fd in passing():
            os.set_inheritable(fd, True)
        os.execvp(cmd[0], cmd)
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
