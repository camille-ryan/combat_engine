"""A restart the player can put off. #2025.

`scripts/restart.py` asks, every open page shows a bar, and the server restarts
itself unless somebody says no. By replacing its own process: it keeps its port,
its folder and its settings, and runs whatever code is there now.
"""

from __future__ import annotations

import multiprocessing
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

#: This run of the server. A page that sees another one loads itself again.
BOOT = uuid.uuid4().hex
#: A page heard from this lately is open. A browser lets a hidden tab call once a minute.
OPEN = 75.0
#: How long the answer stands before the process goes, so everybody can read it.
READ = 2.5
#: A page on another site cannot send this without asking first, and is never told yes.
HEADER = "x-combat-engine"
HERE = {"127.0.0.1", "localhost", "::1", "[::1]"}

router = APIRouter()
_lock = threading.Lock()
_pages: dict[str, float] = {}


@dataclass
class Asked:
    why: str
    until: float
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    #: `no`, `now`, `time` when it ran out, `nobody` when no page was open.
    said: str = ""
    done: threading.Event = field(default_factory=threading.Event)


_asked: Asked | None = None


class Ask(BaseModel):
    why: str = Field(min_length=1, max_length=200)
    wait: float = Field(60, ge=1, le=600)


class Answer(BaseModel):
    id: str
    say: Literal["no", "now"]


def _only_here(request: Request) -> None:
    """Refuse anybody but this machine, and any page that is not the game's own."""
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if (request.client is None or request.client.host not in HERE
            or host.rsplit(":", 1)[0] not in HERE
            or HEADER not in request.headers
            or (origin is not None and origin.split("://")[-1] != host)):
        raise HTTPException(403, "only this machine may ask for that")


def _broken() -> str:
    """Why the code now on disk would not start, or nothing."""
    tried = subprocess.run([sys.executable, "-c", "import combat_engine.api.app"],
                           capture_output=True, text=True, check=False)
    return "" if tried.returncode == 0 else tried.stderr.strip().splitlines()[-1]


def _open_pages() -> int:
    now = time.monotonic()
    for page in [p for p, at in _pages.items() if now - at > OPEN]:
        del _pages[page]
    return len(_pages)


def _settle(asked: Asked, said: str) -> None:
    with _lock:
        if not asked.said:
            asked.said = said
            asked.done.set()


def _count_down(asked: Asked) -> None:
    asked.done.wait(max(0.0, asked.until - time.monotonic()))
    _settle(asked, "time")
    if asked.said != "no":
        time.sleep(READ)
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])


def _state() -> dict[str, object]:
    asked = _asked
    return {"boot": BOOT, "asked": asked and {
        "id": asked.id, "why": asked.why, "said": asked.said,
        "left": max(0.0, asked.until - time.monotonic()),
    }}


@router.get("/api/restart")
async def restart_state(request: Request) -> dict[str, object]:
    page = request.headers.get("x-page", "")
    if page:
        _only_here(request)
        with _lock:
            _pages[page[:64]] = time.monotonic()
    return _state()


@router.post("/api/restart")
def ask_restart(request: Request, body: Ask) -> dict[str, object]:
    global _asked
    _only_here(request)
    if request.headers.get("origin") is not None:
        raise HTTPException(403, "a page may answer, not ask")
    if multiprocessing.parent_process() is not None:
        raise HTTPException(409, "this server is run by another one; restart that")
    wrong = _broken()
    if wrong:
        raise HTTPException(409, f"the new version does not start: {wrong}")
    with _lock:
        if _asked is not None and _asked.said != "no":
            raise HTTPException(409, "a restart is already being asked for")
        _asked = asked = Asked(body.why, time.monotonic() + body.wait)
        there = _open_pages()
    if not there:
        _settle(asked, "nobody")
    threading.Thread(target=_count_down, args=(asked,), daemon=True).start()
    return _state()


@router.post("/api/restart/answer")
def answer_restart(request: Request, body: Answer) -> dict[str, object]:
    _only_here(request)
    if _asked is None or _asked.id != body.id:
        raise HTTPException(409, "nobody is asking that any more")
    _settle(_asked, body.say)
    return _state()


@router.post("/api/restart/bye")
async def page_closed(page: str) -> None:
    """A tab closing cannot send our header. Nobody else knows a page's id."""
    with _lock:
        _pages.pop(page, None)
