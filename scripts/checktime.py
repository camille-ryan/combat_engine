"""How much of each day went into checks, and how much into work.

    uv run scripts/checktime.py [DAYS]

Read off the Claude sessions' own records for this repo on this computer, all
sessions added up. Checks a session waits for count, those in the background do
not. Rough: a tool call counts whole, and a pause of over 15 minutes is no work.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = re.compile(
    r"(check|drivers|audit|both|browser|api_smoke|replay|winrate|lint|leaks|remote"
    r"|impact|specs|refs|play)\.py|half\.sh|ruff")
PAUSE = 900


def read(path: Path, days: dict[str, dict[str, float]]) -> None:
    """Add one session's record to the days."""
    last, asked = None, {}
    for line in path.open(errors="ignore"):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("isSidechain") or "timestamp" not in row:
            continue
        now = datetime.fromisoformat(row["timestamp"]).astimezone()
        gap = (now - last).total_seconds() if last else 0
        last, day = now, days[now.date().isoformat()]
        said = (row.get("message") or {}).get("content")
        parts = [p for p in said if isinstance(p, dict)] if isinstance(said, list) else []
        done = [asked.pop(p.get("tool_use_id"), False)
                for p in parts if p.get("type") == "tool_result"]
        if done:
            day["checks" if any(done) else "work"] += max(0, min(gap, 3600))
        elif row.get("type") == "assistant":
            day["work"] += max(0, min(gap, PAUSE))
        for p in parts:
            if p.get("type") == "tool_use":
                command = str((p.get("input") or {}).get("command", ""))
                asked[p["id"]] = p["name"] == "Bash" and bool(CHECK.search(command))


def main() -> int:
    want = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    main_tree = Path(str(ROOT).split("/.claude/worktrees/")[0])
    home = Path.home() / ".claude" / "projects"
    days: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for path in home.glob(re.sub(r"[^A-Za-z0-9]", "-", str(main_tree)) + "*/*.jsonl"):
        read(path, days)
    for day in sorted(days)[-want:]:
        checks, work = (days[day][k] / 3600 for k in ("checks", "work"))
        if checks + work:
            print(f"{day}  checks {checks:5.1f} h  work {work:5.1f} h  "
                  f"checks are {100 * checks / (checks + work):.0f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
