"""What a player says about the game while playing it, with a picture. #2348.

Kept on this machine only, under `logs/feedback/` of the main checkout. The words, the
picture and the copies beside it hold printed names, so none of it goes in an issue.
`scripts/feedback.py` lists the notes that nobody has filed yet.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import re
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from combat_engine.db import ROOT

from .restart import only_here

router = APIRouter()

#: A picture of a big screen is two or three.
BIGGEST = 30_000_000
KINDS = {"data:image/png;base64": "png", "data:image/svg+xml;base64": "svg"}


def _main_checkout() -> Path:
    """Where the notes are read. A worktree's `.git` is a file that says where that is."""
    git = next((d / ".git" for d in (ROOT, *ROOT.parents) if (d / ".git").exists()), None)
    if git is None:
        return ROOT
    if git.is_dir():
        return git.parent
    return Path(git.read_text().removeprefix("gitdir:").strip()).parents[2]


NOTES = Path(os.environ.get("CE_FEEDBACK") or _main_checkout() / "logs" / "feedback")


def _version() -> str:
    asked = subprocess.run(["git", "rev-parse", "--short=8", "HEAD"], cwd=ROOT,
                           capture_output=True, text=True, check=False)
    return asked.stdout.strip()


#: What was running, so it is asked once and not after the folder has moved on.
VERSION = _version()


class Feedback(BaseModel):
    words: str = Field("", max_length=20_000)
    picture: str = Field("", max_length=BIGGEST)
    #: Which page it was, with its address.
    screen: str = Field("", max_length=2000)
    #: What the page knows: the fight, the story, the hero, what was picked or asked.
    about: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list, max_length=50)


def _copies(about: dict[str, Any], where: Path, name: str) -> list[str]:
    """The fight's log and the story's save as they are now: both move on. The log is on
    disk whenever the board is the player's, and writing it from here could write it twice."""
    from .session import SESSIONS
    from .story import KEPT

    found: list[tuple[Path, str]] = []
    fight = SESSIONS.get(str(about.get("fight", "")))
    if fight is not None and fight.transcript is not None:
        found.append((fight.transcript.path, "fight.jsonl"))
    story = str(about.get("story", ""))
    if re.fullmatch(r"\w[\w-]*", story):
        found.append((KEPT / f"{story}.json", "story.json"))
    kept = []
    for path, kind in found:
        with contextlib.suppress(OSError):
            shutil.copyfile(path, where / f"{name}.{kind}")
            kept.append(f"{name}.{kind}")
    return kept


@router.post("/api/feedback")
def keep_feedback(request: Request, body: Feedback) -> dict[str, str]:
    only_here(request)
    if not body.words.strip() and not body.picture:
        raise HTTPException(400, "there is nothing to keep")
    now = datetime.now().astimezone()
    name = f"{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    NOTES.mkdir(parents=True, exist_ok=True)
    picture = ""
    head, _, data = body.picture.partition(",")
    if head in KINDS:
        with contextlib.suppress(binascii.Error):
            raw = base64.b64decode(data, validate=True)
            picture = f"{name}.{KINDS[head]}"
            (NOTES / picture).write_bytes(raw)
    note = {
        "note": name, "at": now.isoformat(timespec="seconds"), "issue": None,
        "words": body.words.strip(), "picture": picture, "screen": body.screen,
        "version": VERSION, "about": body.about, "errors": body.errors,
        "copies": _copies(body.about, NOTES, name),
    }
    # Last, and whole: a note that can be read has all its files.
    part = NOTES / f"{name}.part"
    part.write_text(json.dumps(note, indent=1, ensure_ascii=False))
    part.rename(NOTES / f"{name}.json")
    return {"note": name}
