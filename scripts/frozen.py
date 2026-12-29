#!/usr/bin/env python
"""An older AI, playing beside today's. #2006.

    uv run scripts/selfplay.py --monsters-ai a25d69ba      it plays the monsters
    uv run scripts/selfplay.py --party-ai a25d69ba         it plays the party

    frozen.load("a25d69ba").doctrine.DoctrinePolicy()

The commit's `policy/` and `engine/expect.py` under a name of their own, so each
AI keeps its own remembered prices. Everything else is today's: the rules, the
monsters and the heroes. Only the choices are old.

`YARDSTICK` is the one a change is measured against, one side at a time. It is
replaced only when

* a rules change stops it running, or
* one side beats it so often that days say nothing: under 10 or over 90 of 100 lost.

Before that, the old and the new play the same days, so results can be joined up.
"""

from __future__ import annotations

import importlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
#: Before #1988, #2003, #2004, #2006, #2013 and #2014.
YARDSTICK = "a25d69ba"
HOME = "src/combat_engine/"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                          text=True).stdout


def _files(commit: str) -> dict[str, str]:
    """Its parts, by the name each gets: all of `policy/` as it was then, and the odds."""
    had = _git("ls-tree", "--name-only", commit, f"{HOME}policy/").split()
    return {Path(f).stem: f for f in had if f.endswith(".py")} | {
        "expect": f"{HOME}engine/expect.py"}


def _source(commit: str, name: str, path: str, package: str) -> str:
    text = _git("show", f"{commit}:{path}")
    if name == "expect":
        text = re.sub(r"^(\s*from )\.(\w)", r"\1combat_engine.engine.\2", text, flags=re.M)
        text = re.sub(r"^(\s*from )\. import", r"\1combat_engine.engine import", text,
                      flags=re.M)
    text = text.replace("combat_engine.engine.expect", f"{package}.expect")
    return text.replace("combat_engine.policy", package)


def whole(package: str) -> Any:
    """An AI with its parts loaded, so `ai.threat` and `ai.doctrine` are there."""
    for name in ("threat", "doctrine"):
        importlib.import_module(f"{package}.{name}")
    return importlib.import_module(package)


def load(commit: str) -> Any:
    """That commit's `policy` package."""
    sha = _git("rev-parse", "--verify", f"{commit}^{{commit}}").strip()
    package = f"ai_{sha[:12]}"
    home = ROOT / "logs" / "frozen"
    if not (home / package).is_dir():
        home.mkdir(parents=True, exist_ok=True)
        made = Path(tempfile.mkdtemp(dir=home, prefix="."))
        for name, path in _files(sha).items():
            (made / f"{name}.py").write_text(_source(sha, name, path, package))
        try:
            os.rename(made, home / package)
        except OSError:  # another process got there first, with the same files
            if not (home / package).is_dir():
                raise
    if str(home) not in sys.path:
        sys.path.insert(0, str(home))
    return whole(package)
