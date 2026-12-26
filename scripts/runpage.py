#!/usr/bin/env python
"""A small live page that shows how a learning run is going. #2257.

    uv run --extra train scripts/runpage.py desktop:work/policy-night/logs/nudge.jsonl
    uv run --extra train scripts/runpage.py desktop:work/half/logs/half.jsonl --night half
    uv run --extra train scripts/runpage.py logs/other.jsonl --pairs 50,500,200

Then open http://127.0.0.1:8780. It only reads: the run's file, once a minute, and only
what is new in it. `host:path` is read over ssh, with the path from the home folder there.

**A step's scores stay hidden until all its pairs are played**, as in `nudge.py --read`,
and it is `nudge.py` that reads them, so the two can't disagree.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import gzip
import html
import json
import shlex
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import nudge
import selfplay

TITLES = ("Does the run see a mistake made on purpose?",
          "Which settings are off? All of them tried at once",
          "The better settings together, against today's",
          "The same four settings moved half as far, against today's")
#: What each setting decides, in words.
WORDS = {
    "is_power": "how much any attack counts, before its damage",
    "hp_swing": "how much damage counts",
    "is_charge": "how much a charge counts, before its damage",
    "healing_given": "how much healing counts",
    "is_action_point": "how readily it spends an action point",
    "reach_gained": "how much it wants to be where it can attack",
    "threat_conceded": "how much it minds a free swing from a foe",
    "reserve_cost": "how hard it holds back a daily power",
    nudge.NOTHING: "nothing: this one is here to show what luck looks like",
}
#: Speed is taken over this long, in seconds, once there is enough of it.
WINDOW, ENOUGH = 1800, 300
#: No new pair for this long, and the page says the run may have stopped.
QUIET = 900


class Unread(Exception):
    """The file could not be read, with the reason in words."""


def fetch(source: str, have: int) -> tuple[float, float, float, int, bytes]:
    """When the file began, when it last changed, the time there, its size, what is new."""
    host, colon, path = source.partition(":")
    if not colon:
        p = Path(source)
        if not p.exists():
            raise Unread(f"There is no file {source}.")
        st = p.stat()
        with p.open("rb") as f:
            f.seek(have)
            new = f.read()
        return getattr(st, "st_birthtime", st.st_mtime), st.st_mtime, time.time(), st.st_size, new
    # Sent as input: the desktop's ssh shell takes no command on its line.
    ask = (f"cd ~; f={shlex.quote(path)}; [ -f \"$f\" ] || echo '@@ none';"
           f" echo \"@@ $(stat -c '%W %Y %s' \"$f\") $(date +%s)\";"
           f" tail -c +{have + 1} \"$f\" | gzip -c | base64 -w0; echo; echo '@@ end'\nexit\n")
    try:
        got = subprocess.run(
            ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host],
            input=ask.encode(), capture_output=True, timeout=45, check=False)
    except subprocess.TimeoutExpired:
        raise Unread(f"{host} can't be reached.") from None
    lines = got.stdout.replace(b"\0", b"").decode(errors="replace").splitlines()
    if "@@ none" in lines:
        raise Unread(f"{host} answers, but the run's file isn't there.")
    if "@@ end" not in lines:
        raise Unread(f"{host} can't be reached.")
    at = next(n for n, line in enumerate(lines) if line.startswith("@@ "))
    began, changed, size, now = (int(x) for x in lines[at].split()[1:])
    return began, changed, now, size, gzip.decompress(base64.b64decode(lines[at + 1]))


class Run:
    """What has been read of a run so far."""

    def __init__(self, source: str) -> None:
        self.source, self.lock = source, threading.Lock()
        self.fresh()
        self.wrong, self.read_at = "", 0.0

    def fresh(self) -> None:
        self.have, self.rows = 0, []
        self.began = self.changed = self.now = 0.0
        self.seen: deque[tuple[float, int]] = deque(maxlen=200)

    def look(self) -> None:
        try:
            began, changed, now, size, new = fetch(self.source, self.have)
        except (Unread, OSError, ValueError, StopIteration) as why:
            with self.lock:
                self.wrong = str(why) if isinstance(why, Unread) else "The last read failed."
            return
        with self.lock:
            self.wrong, self.read_at = "", time.time()
            if size < self.have:        # a new run in the same file
                self.fresh()
                return
            whole = new[: new.rfind(b"\n") + 1]     # the last line may be half written
            self.have += len(whole)
            for line in whole.splitlines():
                try:
                    self.rows.append(json.loads(line))
                except ValueError:
                    continue
            self.began, self.changed, self.now = began, changed, now
            self.seen.append((now, len(self.rows)))

    def speed(self) -> float:
        """Pairs an hour: over the last half hour, or since the start if we just came.

        0 while the run is too young to tell.
        """
        late = [s for s in self.seen if s[0] >= self.now - WINDOW]
        if late and late[-1][0] - late[0][0] >= ENOUGH:
            (t, n), (u, m) = late[0], late[-1]
        else:
            t, n, u, m = self.began, 0, self.now, len(self.rows)
        return 3600 * (m - n) / (u - t) if u - t >= ENOUGH else 0.0


# -- the page -----------------------------------------------------------------


def total(step: int) -> int:
    return nudge.PAIRS[step] * len(selfplay.LEVELS)


def ended(rows: list[dict]) -> tuple[int, str] | None:
    """The last step played and why the run ends there, or nothing while it goes on."""
    for step in nudge.PAIRS:
        if sum(r["step"] == step for r in rows) < total(step):
            return None
        if why := nudge.stops(rows, step):
            return step, why
    return max(nudge.PAIRS), ""


def long(hours: float) -> str:
    m = round(hours * 60)
    return f"{m} minutes" if m < 90 else f"{m // 60} h {m % 60:02} min"


def clock(t: float) -> str:
    return time.strftime("%H:%M", time.localtime(t))


def apart(good: list[dict], step: int) -> str:
    """A step that plays one AI against another."""
    mid, off = nudge._range(nudge._apart(good))
    who = "With the mistake" if step == 1 else "With the new settings"
    way = "better" if mid > 0 else "worse"
    if step == 1:
        said = "So the run can see a mistake this big." if mid + off < 0 else \
            "That is not clear enough."
    else:
        said = "**Better**, by more than luck." if mid - off > 0 else "Not shown to be better."
    rows = "".join(
        "<tr><td>Level {}</td><td class=n>{:+.1f}</td><td class=n>&plusmn; {:.1f}</td></tr>".format(
            lv, *nudge._range(nudge._apart([r for r in good if r["level"] == lv])))
        for lv in selfplay.LEVELS)
    lost = [100 * sum(r["days"][n]["lost"] for r in good) / len(good) for n in (0, 1)]
    return (f"<p>{who} the heroes score <b>{abs(mid):.1f} points {way}</b>, give or take"
            f" {off:.1f}. {said.replace('**Better**', '<b>Better</b>')}</p>"
            f"<p>Days lost, of 100: {lost[0]:.0f}, and {lost[1]:.0f} with today's AI.</p>"
            f"<table><tr><th>Heroes</th><th class=n>Points</th><th class=n>Give or take</th></tr>"
            f"{rows}</table>")


def settings(good: list[dict]) -> str:
    """A step that tries every setting at once: a dot and its margin for each."""
    found = nudge.fit(good)
    on = nudge.going_on(found)
    far = max(abs(f) + 1.96 * e for f, e in found.values()) * 1.05
    wide, left, high = 760, 160, 30

    def x(v: float) -> float:
        return left + (v / far + 1) / 2 * (wide - left - 10)

    marks, rows = [], []
    for n, (k, (f, e)) in enumerate(found.items()):
        y, off = 34 + n * high, 1.96 * e
        name = html.escape(k)
        tip = html.escape(f"{k}: {f:+.2f}, give or take {off:.2f}. {WORDS.get(k, '')}")
        marks.append(
            f"<g><title>{tip}</title>"
            f"<rect x=0 y={y - high / 2} width={wide} height={high} fill=transparent />"
            f"<text x={left - 12} y={y + 4} text-anchor=end>{name}</text>"
            f"<line class=off x1={x(f - off):.1f} x2={x(f + off):.1f} y1={y} y2={y} />"
            f"<circle class=dot cx={x(f):.1f} cy={y} r=5 /></g>")
        goes = ("double" if on[k] > 0 else "half") + " goes on" if k in on else "no"
        rows.append(f"<tr><td>{name}<br><small>{html.escape(WORDS.get(k, ''))}</small></td>"
                    f"<td class=n>{f:+.2f}</td><td class=n>&plusmn; {off:.2f}</td>"
                    f"<td>{goes}</td></tr>")
    tall = 34 + len(found) * high
    chart = (f"<svg viewBox='0 0 {wide} {tall}' role=img aria-label='Each setting, double"
             f" less half, with its margin'><text x={x(-far):.0f} y=12>better at half</text>"
             f"<text x={x(far):.0f} y=12 text-anchor=end>better at double</text>"
             f"<line class=zero x1={x(0):.1f} x2={x(0):.1f} y1=18 y2={tall} />"
             f"{''.join(marks)}</svg>")
    f, e = found[nudge.NOTHING]
    fine = abs(f) <= nudge.LUCK * e
    says = (f"{len(on)} of {len(nudge.SETTINGS)} settings are off by more than luck."
            if on else "No setting is off by more than luck.")
    return (f"<p><b>{says}</b> The one that does nothing is"
            f" {'within luck, as it should be' if fine else '<b>not</b> within luck'}.</p>{chart}"
            "<p class=dim>The dot is the score at double less the score at half. The line is how"
            " far luck can move it, 95 times in 100. Whether a setting goes on is judged more"
            " strictly, because so many are looked at together.</p>"
            "<table><tr><th>Setting</th><th class=n>Double less half</th><th class=n>Give or take"
            f"</th><th>Off by more than luck?</th></tr>{''.join(rows)}</table>")


def body(run: Run) -> str:
    with run.lock:
        rows, now, read_at, wrong = list(run.rows), run.now, run.read_at, run.wrong
        changed, speed = run.changed, run.speed()
    if not read_at:
        said = wrong or "Reading the run for the first time."
        return f"<p class=warn>&#9888; {html.escape(said)}</p>"
    end = ended(rows)
    out = []
    if wrong:
        out.append(f"<p class=warn>&#9888; {html.escape(wrong)} What you see is from the last"
                   f" good read, at {clock(read_at)}.</p>")
    count = {s: sum(r["step"] == s for r in rows) for s in nudge.PAIRS}
    at = next((s for s in nudge.PAIRS if count[s] < total(s)), None)
    if end:
        out.append(f"<p class=big>The run is over.</p><p>It ended after step"
                   f" {list(nudge.PAIRS).index(end[0]) + 1}"
                   + (f": {html.escape(end[1])}.</p>" if end[1] else ", the last one.</p>"))
    elif at:
        head, more = "", "The speed is not known yet."
        if speed > 0:
            left = (total(at) - count[at]) / speed
            rest = sum(total(s) - count[s] for s in nudge.PAIRS) / speed
            head = f": about {long(left)} left"
            more = f"Done around {clock(now + left * 3600)}. Speed: {speed:.0f} pairs an hour."
            if rest > left:
                more += f" If every step is played, the run ends around {clock(now + rest * 3600)}."
        out.append(f"<p class=big>Step {list(nudge.PAIRS).index(at) + 1} of {len(nudge.PAIRS)}"
                   f"{head}</p><p>{more}</p>")
        if now - changed > QUIET:
            out.append("<p class=warn>&#9888; No new pair for"
                       f" {long((now - changed) / 3600)}. The run may have stopped.</p>")
    for n, step in enumerate(nudge.PAIRS, 1):
        some = [r for r in rows if r["step"] == step]
        broke, all_ = sum("broke" in r for r in some), total(step)
        out.append(f"<section><h2>Step {n}. {html.escape(TITLE[step])}</h2>"
                   f"<progress max={all_} value={min(len(some), all_)}></progress>"
                   f"<p>{len(some):,} of {all_:,} pairs played, {100 * len(some) / all_:.0f}%."
                   f"{f' {broke or None} broke.' if some else ''}</p>")
        good = nudge.whole(rows, step)
        if good:
            out.append(settings(good) if good[0]["draw"] else apart(good, step))
        elif end and step > end[0]:
            out.append("<p class=dim>Not played: the run ended before it.</p>")
        elif some:
            out.append("<p class=dim>&#128274; Its scores are hidden until every pair is in."
                       " Early scores swing a lot, and looking at them makes it tempting to"
                       " stop or go on because of luck.</p>")
        else:
            out.append("<p class=dim>Not started. It is only played if the step before"
                       " allows it.</p>")
        out.append("</section>")
    out.append(f"<p class=dim>Last read at {clock(read_at)}. A <b>pair</b> is the same day played"
               " twice, with two versions of the heroes' AI. A day is three fights. It scores 100"
               " if all four heroes live, half as much for each one dead, and 0 if it is lost.</p>")
    return "".join(out)


PAGE = """<!doctype html><html lang=en><meta charset=utf-8><title>Learning run</title>
<meta name=viewport content="width=device-width">
<style>
:root{color-scheme:light;--bg:#fff;--ink:#191919;--dim:#666;--blue:#257de0;--track:#cce3fd;
--line:#ddd;--warn:#fbb315}
@media(prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#191919;--ink:#efefef;
--dim:#9c9c9c;--blue:#338ced;--track:#0f4a96;--line:#383838}}
body{background:var(--bg);color:var(--ink);font:16px/1.5 system-ui;max-width:800px;
margin:2rem auto;padding:0 1rem}
h1{font-size:1.1rem;color:var(--dim);font-weight:500}h2{font-size:1.1rem;margin:0 0 .6rem}
.big{font-size:1.7rem;font-weight:600;margin:.3rem 0}
section{border-top:1px solid var(--line);padding:1.2rem 0}
progress{appearance:none;width:100%;height:10px;border:0;border-radius:4px;overflow:hidden;
background:var(--track)}
progress::-webkit-progress-bar{background:var(--track)}
progress::-webkit-progress-value{background:var(--blue);border-radius:0 4px 4px 0}
progress::-moz-progress-bar{background:var(--blue)}
.dim,small{color:var(--dim)}.dim{font-size:.9rem}
.warn{border-left:4px solid var(--warn);padding:.4rem .8rem}
table{border-collapse:collapse;width:100%;font-size:.92rem}
td,th{text-align:left;padding:.35rem .5rem;border-bottom:1px solid var(--line);
vertical-align:top}.n{text-align:right;font-variant-numeric:tabular-nums}
svg{width:100%}svg text{fill:var(--ink);font-size:13px}
.zero{stroke:var(--dim)}.off{stroke:var(--blue);stroke-width:2}
.dot{fill:var(--blue);stroke:var(--bg);stroke-width:2}
</style><h1>Learning run</h1><main>BODY</main>
<p class=warn id=gone hidden>&#9888; The program behind this page isn't running any more.</p>
<script>setInterval(async()=>{const g=document.getElementById('gone');try{
const r=await fetch('/body');if(!r.ok)throw 0;
document.querySelector('main').innerHTML=await r.text();g.hidden=true}
catch{g.hidden=false}},20000)</script></html>"""

TITLE: dict[int, str] = {}


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("file", help="the run's pairs: a path, or host:path")
    ap.add_argument("--pairs", help="pairs a level for each step, as 134,1267,800"
                                    " (without it, the sizes in nudge.py)")
    ap.add_argument("--night", choices=nudge.NIGHTS, default="settings", help="which night")
    ap.add_argument("--title", action="append", default=[], help="a step's title, in order")
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--every", type=int, default=60, help="seconds between reads")
    args = ap.parse_args()
    nudge.PAIRS = dict(nudge.NIGHTS[args.night])
    if args.pairs:
        nudge.PAIRS = {n: int(p) for n, p in enumerate(args.pairs.split(","), 1)}
    TITLE.update({s: TITLES[s - 1] if s <= len(TITLES) else "" for s in nudge.PAIRS})
    TITLE.update(zip(nudge.PAIRS, args.title, strict=False))
    run = Run(args.file)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path not in ("/", "/body"):
                self.send_error(404)
                return
            text = body(run)
            if self.path == "/":
                text = PAGE.replace("BODY", text)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(text.encode())

        def log_message(self, format: str, *args: object) -> None:
            pass

    def keep_reading() -> None:
        while True:
            run.look()
            if run.read_at and not run.wrong and ended(run.rows):
                return      # nothing more will come
            time.sleep(max(10, args.every))

    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        print(f"port {args.port} is taken: give another with --port")
        return 1
    threading.Thread(target=keep_reading, daemon=True).start()
    print(f"open http://127.0.0.1:{args.port} (stop with ctrl-c)", flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
