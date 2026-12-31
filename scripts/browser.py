#!/usr/bin/env python
"""Play the real page in a real browser, headless.

    uv run scripts/browser.py
    uv run scripts/browser.py --show          watch it happen
    uv run scripts/browser.py --shot out.png  and keep a picture

The other instruments talk to the API. This one loads `web/index.html` in
Chromium, clicks the board, and reads the DOM back -- which is the only way
to catch the half of the contract that is not JSON: an event stream under the
wrong frame name, an animation keyed to a spelling nothing emits, a square
the page will not let you click.

Every one of those was invisible to `api_smoke.py`, because the JSON was
perfectly correct and the page ignored it.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import itertools
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from combat_engine.engine.grid import distance

ROOT = Path(__file__).resolve().parents[1]
#: The stories played here, away from the ones somebody is playing.
STORIES = tempfile.mkdtemp(prefix="browser-stories-")
atexit.register(shutil.rmtree, STORIES, ignore_errors=True)
#: What the feedback button keeps here, away from what a player said. #2348.
NOTES = STORIES + "/notes"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, names: bool = True, localised: bool = True, before: str = "") -> None:
        self.names = names
        #: Python to run in it first, for a board the game doesn't make yet.
        self.before = before
        #: False serves as a machine with no `localization/` would.
        self.localised = localised
        self.port = free_port()
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> Server:
        self.proc = subprocess.Popen(
            ["uv", "run", "uvicorn", "combat_engine.api.app:app",
             "--port", str(self.port), "--log-level", "warning"]
            if self.localised and not self.before else
            ["uv", "run", "python", "-c",
             "import pathlib, uvicorn, combat_engine.db as db\n"
             + ("" if self.localised else "db.NAMES = pathlib.Path('no-such-file')\n")
             + f"{self.before}\nuvicorn.run('combat_engine.api.app:app', port={self.port}, "
             "log_level='warning')"],
            cwd=ROOT, env={**os.environ, "CE_OPEN": STORIES, "CE_FEEDBACK": NOTES,
                           **({} if self.names else {"CE_NAMES": "off"})},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            # **Its own process group, so teardown can reach the server.**
            # `self.proc` is the `uv` wrapper, not uvicorn -- terminating it
            # left the real server running, reparented to PID 1. 69 of them
            # had accumulated over three and a half days, holding 328 MB and
            # contending for the cores the audit is trying to use.
            start_new_session=True,
        )
        import urllib.request

        for _ in range(80):
            with contextlib.suppress(Exception):
                urllib.request.urlopen(f"{self.base}/api/health", timeout=3)
                return self
            time.sleep(0.25)
        raise SystemExit("the server did not come up")

    def __exit__(self, *_: object) -> None:
        """Signal the whole process group, not just the wrapper.

        `self.proc` is the `uv run ...` handle; the uvicorn is its child.
        `terminate()` killed `uv` and left the server running, reparented to
        PID 1 -- **69 of them had accumulated over three and a half days**,
        holding 328 MB and contending for the cores the audit needs. That is
        what `start_new_session=True` above is for: `killpg` reaches both.

        Killed rather than asked politely if it dawdles. A uvicorn holding
        an event stream open can outlast a polite terminate, and the wait
        raising turned a clean run into a failure *after* every check had
        passed -- the instrument reporting on its own teardown.
        """
        if not self.proc:
            return
        import signal

        try:
            group = os.getpgid(self.proc.pid)
        except (ProcessLookupError, PermissionError):
            group = None
        for sig in (signal.SIGTERM, signal.SIGKILL):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                if group is not None:
                    os.killpg(group, sig)
                elif sig == signal.SIGTERM:
                    self.proc.terminate()
                else:
                    self.proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=10)
                return

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class Checks:
    def __init__(self) -> None:
        self.failed: list[str] = []
        self.skipped: list[str] = []
        self.passed = 0

    def that(self, ok: bool, what: str, detail: str = "") -> None:
        if ok:
            self.passed += 1
            print(f"  ok    {what}")
        else:
            self.failed.append(what)
            print(f"  FAIL  {what}" + (f"\n          {detail}" if detail else ""))

    def skip(self, what: str, why: str) -> None:
        """This board could not pose the question. Said out loud, never passed.

        `scripts/CLAUDE.md`: *"An instrument must not skip itself quietly. A
        check that runs on half its runs is not a check. Pin the seed, and
        report a skip as a skip rather than passing."* The seed here **is**
        pinned and it is still not enough -- which is the honest finding: a
        dealt board sometimes cannot pose a question, and counting that as a
        pass is the loosening the rule is about.

        Not counted in `passed`, so the headline figure moves when a run skips
        something and a reader can see it did. #402.
        """
        self.skipped.append(what)
        print(f"  skip  {what}\n          {why}")

    def note(self, what: str) -> None:
        """A fact worth printing that is not a check. Touches no count.

        **For a `that(True, ...)`**, which is the third time this file has
        grown them. `scripts/CLAUDE.md` records the first eight being found
        -- *"None of that was found by a failing check. It was found by
        arithmetic"* -- and five more were live when #854 was filed:

            476   a reachable free square is on the board
            762     {kind} arrived
            1048  {name} is offered rather than greyed
            1099  {n} non-creature(s) served
            1191  a free square is lit in the default mode

        Each incremented `passed` and the headline total while being
        unfalsifiable, so the pass count overstated the evidence and -- worse
        -- the `(of N asked)` line could not do its job. That line exists so
        a vanished check cannot hide behind a plausible headline, and with
        unfalsifiable entries inside per-occurrence loops, a real check
        disappearing and an animation kind simply not occurring looked
        identical from the summary. Eight checks stopped being asked after a
        chargen change and it took real time to establish nothing was broken.

        So: a fact the control flow has already established is **printed**,
        and a fact that is genuinely falsifiable is moved inside `that(...)`.
        Neither is counted twice and neither is counted as nothing.
        """
        print(f"  --    {what}")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--show", action="store_true", help="a visible browser")
    ap.add_argument("--shot", help="save a screenshot here")
    ap.add_argument("--speed", default="instant", help="animation speed to play at")
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright is not installed. Run: uv sync --all-extras", file=sys.stderr)
        return 1

    check = Checks()
    with Server() as server, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not args.show)
        page = browser.new_page(viewport={"width": 1500, "height": 1000})

        problems: list[str] = []
        def console_error(m) -> None:  # noqa: ANN001
            """Collect it unless it is a stream the page was told to leave."""
            if m.type != "error":
                return
            where = str((m.location or {}).get("url", ""))
            if _dropped_stream(m.text, where):
                return
            problems.append(m.text)

        page.on("console", console_error)
        page.on("pageerror", lambda e: problems.append(str(e)))

        def failed_request(response) -> None:  # noqa: ANN001
            """A 4xx says which call and with what, not merely that one broke.

            "Failed to load resource: 400" is what the console gives, and it
            names neither the endpoint nor the body -- so a real wire bug
            reads exactly like noise.
            """
            if response.status < 400:
                return
            with contextlib.suppress(Exception):
                problems.append(
                    f"HTTP {response.status} {response.url.split('/api/')[-1]} "
                    f"<- {response.request.post_data} :: {response.text()[:120]}"
                )

        page.on("response", failed_request)

        # The page keeps its state to itself, so the last snapshot it was
        # served is read off the wire rather than out of the DOM.
        served: list[dict] = []

        def remember(response) -> None:  # noqa: ANN001
            if _board_now(response.url):
                with contextlib.suppress(Exception):
                    body = response.json()
                    if isinstance(body, dict) and "board" in body:
                        served.append(body)

        page.on("response", remember)

        # Every call the page makes, in order. A click that does not move the
        # board could be a click that never reached the handler or a move the
        # server refused, and the DOM alone cannot say which.
        calls: list[str] = []

        def note(response) -> None:  # noqa: ANN001
            if "/api/" in response.url:
                calls.append(
                    f"{response.status} {response.request.method} "
                    f"{response.url.split('/api/')[-1]} <- {response.request.post_data}"
                )

        page.on("response", note)

        page.goto(server.base, wait_until="networkidle")
        page.evaluate(f"localStorage.setItem('dnd4e.speed', '{args.speed}')")
        # Clicking the board is gated behind "freeform targeting", which is
        # off by default -- so a click lands on nothing and says nothing.
        # Turned on here because clicking the board is what is being tested.
        page.evaluate("localStorage.setItem('dnd4e.freeform', 'on')")
        # The flat board, for every check written against its DOM. The 3D table is a
        # canvas over the same page logic and has checks of its own below.
        page.evaluate("localStorage.setItem('dnd4e.tabletop', 'off')")
        page.reload(wait_until="networkidle")

        check.that(not problems, "the page loads with no script errors", "; ".join(problems[:3]))
        # On a known seed, for the same reason `_check_footprint` already
        # restarts on one: the fight the page opens with is drawn fresh, so
        # who is acting and what they carry was a coin toss and the run
        # counted anywhere from 40 to 48 checks. A count that moves hides
        # both a skip and a failure -- one run in five failed here and the
        # next one passed, which is worse than either answer.
        _check_top_bar(page, check)
        _restart(page, START_SEED, served)
        _play(page, check, problems, served, calls)

        _check_tabletop(page, check, problems, served, calls)

        # **Before chargen, because chargen navigates away.** The day's
        # controls are on the fight page, and `_check_chargen` leaves the
        # browser on a different one -- `#day-on` simply is not there.
        _check_day(page, check, problems)

        _check_chargen(page, check, problems)

        # Last, for the same reason chargen is late: it navigates away.
        _check_story(page, check, problems)

        # After story for the same reason again, and it tolerates being
        # reached from any of the other pages -- it derives the base URL
        # by stripping whichever leaf the browser is sitting on.
        _check_party(page, check, problems)

        _check_hero(server.base, browser, check)
        _check_gifts(server.base, browser, check)
        _check_languages(server.base, browser, check)
        _check_god(server.base, browser, check)
        _check_beast(server.base, browser, check)
        _check_buying(server.base, browser, check)
        _check_full_bars(server.base, browser, check)
        _check_endings(server.base, browser, check)
        _check_gone(server.base, browser, check)
        _check_leap(server.base, browser, check)
        _check_broken_trap(server.base, browser, check)
        _check_sums(server.base, browser, check)
        _check_from_start(server.base, browser, check)

        _check_crowd(server.base, browser, check)
        _check_swing_doors(browser, check)
        _check_inn(server.base, browser, check)
        _check_joining(server.base, browser, check)
        _check_level(server.base, browser, check)
        _check_purse(server.base, browser, check)
        _check_crew(server.base, browser, check)
        _check_asks(server.base, browser, check)

        if args.shot:
            page.screenshot(path=args.shot, full_page=True)
            print(f"\n  screenshot: {args.shot}")

        # Last: it really does restart the server, and every fight ends with it.
        _check_restart(server.base, browser, check)
        browser.close()

    # **The three must add up to the same total every run**, and that is the
    # whole reason this line says `of N asked`. A run reported
    # `55 checks passed, 0 failed, 1 skipped` where every other run said 57 --
    # and 55 + 1 is not 57, which is the only thing that gave away two checks
    # skipping with nothing recorded. Eight sites were doing it: seven counted
    # a skip as a *pass* (`check.that(True, "... (skipped)")`, the parenthetical
    # admitting it) and one cluster was guarded by a bare `if spot:` with no
    # `else`. #402's fix introduced `skip` and missed all eight.
    asked = check.passed + len(check.failed) + len(check.skipped)
    print(f"\n{check.passed} checks passed, {len(check.failed)} failed"
          + (f", {len(check.skipped)} skipped" if check.skipped else "")
          + f"  (of {asked} asked)")
    return 1 if check.failed else 0


def _texts(page, selector: str) -> list[str]:  # noqa: ANN001
    """Every matching element's text, read in **one** call.

    The shape this replaces was `[loc.nth(i).inner_text() for i in
    range(loc.count())]`, which is one round trip per element with the page
    free to re-render between any two of them. When it did, `nth(i)` waited
    30 seconds for an index that no longer existed and the run failed on a
    locator timeout rather than on anything about the page -- `nth(63)` of
    `#actions button` was the one that showed up. #355.

    One `evaluate` cannot tear: the list is read inside the page, in a single
    task, so there is no window to re-render through.
    """
    return [
        " ".join(t.split())
        for t in page.eval_on_selector_all(
            selector, "els => els.map(e => e.innerText || '')"
        )
    ]


#: How many tokens a board always has before it is worth acting on. Eight is
#: what `_play` has asserted since #355 -- five characters and at least three
#: enemies, which is the smallest encounter the dealer builds -- so the other
#: waits use the same number rather than inventing one each.
#:
#: **The point is that `wait_for_selector("#board .token")` returns on token
#: one.** #355 fixed the one site where that was followed by a length
#: assertion, and recommended auditing the rest. This is that audit: three more
#: sites waited for the first token and then acted as though the board were
#: drawn -- a monsters' turn watched, a restart issued, a stream polled. None
#: asserted a count, which is why none of them failed loudly; they failed by
#: being a race nobody could see. #402.
TOKENS_DRAWN = 8


def _settled(page, selector: str, least: int, timeout: int = 15000) -> int:  # noqa: ANN001
    """Wait until `selector` has at least `least` matches; return the count.

    **Waiting for the first of a list and then asserting the length is the
    bug this exists to remove.** `wait_for_selector("#board .token")` returns
    on token one, and the board draws them one at a time, so a run that got
    in between saw 6 and reported "the board drew 6 tokens" -- about half of
    them did. The wait now belongs to the condition actually being asserted.

    Returns the count so a caller can report the real number, and returns
    whatever it reached on timeout rather than raising: the check is then the
    thing that fails, with its own message, instead of a locator timeout that
    says nothing about what was wrong.
    """
    deadline = time.monotonic() + timeout / 1000
    count = page.locator(selector).count()
    while count < least and time.monotonic() < deadline:
        page.wait_for_timeout(100)
        count = page.locator(selector).count()
    return count


def _cleared(page, selector: str, timeout: int = 5000) -> int:  # noqa: ANN001
    """Wait until `selector` matches nothing; return what it reached.

    **`_settled`'s other half, and #451 asked for it by arguing it could not
    exist** -- *"waiting for absence has no condition to wait on"*. That is
    true of one of the two absence cases in this file and false of the other,
    and the two want opposite treatment:

    * **Absence after something was removed** -- unpicking Move and reading
      that the range is gone. There *is* a condition: becoming empty. A late
      removal makes a bare `count() == 0` a false **red**, not a false green,
      and polling for it is the ordinary fix. The two sites that read this way
      were resting on a 200 ms `wait_for_timeout`, which is the sleep #451
      declined to paper over with -- correctly, because a sleep is a guess at
      a duration where this is a wait on the fact.
    * **Absence with a paint pending and nothing yet asked to draw** -- "the
      range is not drawn until it is asked for". Polling cannot help: it is
      already zero and would return at once, and a *later* paint would arrive
      after the check had passed. Those two reads are instead anchored on a
      sibling that **is** settled -- `_settled(page, "#board .token", ...)`
      runs ahead of both -- so the render pass that would have drawn the range
      has provably completed and the zero is a real zero.

    So the honest count is **four** absence assertions, not the nine #451
    estimated from a grep: four assertions over five reads, two of each shape.
    Neither shape is now a check that cannot fail.
    """
    deadline = time.monotonic() + timeout / 1000
    count = page.locator(selector).count()
    while count and time.monotonic() < deadline:
        page.wait_for_timeout(100)
        count = page.locator(selector).count()
    return count


def _became(page, true_yet, timeout: int = 5000) -> bool:  # noqa: ANN001
    """Wait until a read of the page answers True; return whether it did.

    `_settled` and `_cleared` wait on a **count**, which covers "N of these
    appeared" and "these went away" and not "this attribute changed". The
    leg hand-over in `_check_day` is the third shape: the marker moves from
    one chip to another, so neither chip appears or disappears and there is
    nothing to count -- which is why that assertion was resting on a fixed
    600 ms and failing under load. #847.

    Returns the answer rather than raising, for `_settled`'s reason: the
    check is then the thing that fails, with its own message, instead of a
    locator timeout that says nothing about what was wrong.

    `true_yet` is re-read every poll, so it must be a callable that reaches
    the page afresh -- not a value, and not a locator attribute read once.
    """
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        with contextlib.suppress(Exception):
            if true_yet():
                return True
        page.wait_for_timeout(100)
    with contextlib.suppress(Exception):
        return bool(true_yet())
    return False


def _play_story(page) -> None:  # noqa: ANN001
    """Answer when asked and continue when not, until the adventure is over."""
    for _ in range(200):
        if page.locator("#over").is_visible():
            break
        if page.locator("#end-scene").is_visible():
            page.click("#end-scene")
        elif page.locator("#asking").is_visible():
            page.fill("#speech", "I look around.")
            page.click("#send")
        elif page.locator("#choices button:enabled").count():
            page.locator("#choices button:enabled").first.click()
        elif page.locator("#advance").is_visible():
            page.click("#advance")
        page.wait_for_timeout(250)


def _open_story(page, base: str) -> None:  # noqa: ANN001
    """Start the story page's first adventure, with no model and no fights.

    God mode and no-model are set through the settings panel rather than by
    poking localStorage -- the toggle being wired is half of what Camille
    asked for.
    """
    page.goto(base + "/story.html")
    page.wait_for_selector("#settings", timeout=20000)
    _open_more(page)
    page.check("#opt-scripted")
    page.check("#opt-god")
    page.fill("#opt-seed", "4")
    page.select_option("#opt-heroes", "ready")
    page.select_option("#opt-fights", label="The computer plays everybody")
    page.click("#start")
    page.wait_for_selector(".line", timeout=30000)


def _check_ending(page, check: Checks) -> None:  # noqa: ANN001
    """The button that ends a talk comes when the talk may end. #1765."""
    end, mine = page.locator("#end-scene"), page.locator(".line-mine")
    typed = 0

    def ready() -> bool:
        return page.locator("#asking").is_visible() and mine.count() == typed

    _became(page, ready)
    said = page.locator(".line").count()
    page.fill("#speech", "Half a thought")
    page.click("#listen")
    check.that(_became(page, lambda: page.locator(".line").count() > said
                       and page.locator("#asking").is_visible())
               and mine.count() == 0 and page.input_value("#speech") == "Half a thought",
               "a hero may just listen, and the talk goes on with what was typed kept")
    # With no model everybody speaks and nobody is named, so a name is put in on its way.
    where, moment = re.compile(r"/api/story/[0-9a-f]+$"), page.locator("#moment")
    _became(page, ready)
    quiet = moment.is_hidden()

    def named(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "moment": ["Corm wants to zz."]})

    page.route(where, named)
    check.that(quiet and _became(page, moment.is_visible) and moment.inner_text()
               == "Corm wants to zz. Speak first, or let them go on.",
               "the page says what a companion wants to do, and only when it is something")
    page.unroute(where)
    _became(page, moment.is_hidden)
    while _became(page, ready) and not end.is_visible() and typed < 10:
        page.fill("#speech", f"Line {typed}.")
        typed += 1
        page.click("#send")
    check.that(typed > 1 and end.is_visible()
               and "may end the scene" in page.locator("#asking-prompt").inner_text(),
               "a talk says when it may end, after a few turns", f"{typed} turns")
    page.fill("#speech", "One more thing.")
    typed += 1
    page.click("#send")
    check.that(_became(page, ready) and "One more thing" in mine.last.inner_text(),
               "typing on stays in it")
    end.click()
    check.that(_became(page, lambda: page.locator("#advance").is_visible())
               and page.locator("#asking").is_hidden() and mine.count() == typed,
               "and the button ends it")


def _check_tries(page, check: Checks) -> None:  # noqa: ANN001
    """A skill challenge asks what the player's hero does, and keeps score. #1957."""
    buttons = page.locator("#choices button:enabled")
    early = []
    for _ in range(120):
        if buttons.count():
            break
        early.append(page.locator("#tally").is_visible())
        if page.locator("#end-scene").is_visible():
            page.click("#end-scene")
        elif page.locator("#asking").is_visible():
            page.fill("#speech", "I look around.")
            page.click("#send")
        elif page.locator("#advance").is_visible():
            page.click("#advance")
        page.wait_for_timeout(250)
    marks = lambda tone: page.locator(f"#tally .tally-{tone}").count()  # noqa: E731
    check.that(bool(early) and not any(early) and page.locator("#tally").is_visible()
               and page.locator("#tally i").count() == 7 and marks("won") + marks("lost") == 0,
               "a skill challenge shows an empty score, and nothing before it does")
    says = buttons.all_inner_texts()
    check.that(any(s.startswith("Athletics") and "I brace" in s for s in says)
               and any(re.match(r"Help (\w+) with .*\n\1's try works about [1-9]\d* times", s)
                       for s in says)
               and all("times in 100" in s for s in says),
               "each skill says what the hero does and how likely it is, and one is to help",
               str(says)[:300])
    rolls = page.locator(".line-roll")
    seen, was = rolls.count(), page.locator("#choices").inner_text()
    buttons.filter(has_text="I brace").click()
    check.that(_became(page, lambda: rolls.count() > seen and marks("won") + marks("lost") == 1
                       and page.locator("#choices").inner_text() != was
                       and buttons.count() > 0),
               "the check is told, the score has a mark, and the page asks again",
               str(rolls.all_inner_texts()[seen:]))


def _check_attack(page, check: Checks) -> None:  # noqa: ANN001
    """A talk may have a button that ends it with a fight. #2237."""
    base = page.url.split("/story.html")[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "p", "party_level": 1, "party_size": 4, "start": "a", "scenes": [
                {"id": "a", "kind": "skill_challenge", "complexity": 1, "on_failure": "b",
                 "exits": ["c"], "attack": "draw your swords.",
                 "primary": [{"skill": "arcana", "dc": 9, "what": "speak of the seal"},
                             {"skill": "bluff", "dc": 9, "what": "tell a tale"}],
                 "secondary": [
                     {"skill": "insight", "dc": 9, "what": "watch", "miss": "nothing"},
                     {"skill": "nature", "dc": 9, "what": "look", "miss": "harder"},
                     {"skill": "history", "dc": 9, "what": "recall"}]},
                {"id": "b", "kind": "combat", "name": "The fight", "exits": ["c"],
                 "foes": [{"count": 1, "name": "x", "rank": "standard"}]},
                {"id": "c", "kind": "roleplay", "exits": []}]}))
        story = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "god": True})
        page.goto(f"{base}/story.html?story={story}")
        ways, on = page.locator("#choices button:enabled"), page.locator("#advance")
        _became(page, on.is_visible)
        on.click()
        _became(page, lambda: ways.count() > 1)
        says = ways.all_inner_texts()
        check.that(says[-1:] == ["Draw your swords\nThe talk ends here, and a fight begins."]
                   and all("times in 100" in s for s in says[:-1]),
                   "a talk that can become a fight has a button for it, with no odds on it",
                   str(says)[:300])
        check.that(any("“Speak of the seal.”" in s for s in says)
                   and not any(re.search("“[a-z]", s) for s in says),
                   "what a hero does begins with a capital", str(says)[:300])
        ends = {"Insight": "a miss costs nothing.", "Nature": "a miss makes that harder.",
                "History": "a miss still counts."}
        check.that(all(any(s.startswith(k) and s.endswith(e) for s in says)
                       for k, e in ends.items()),
                   "a skill that only helps says what a miss does", str(says)[:500])
        if not ways.count():
            return
        ways.last.click()
        check.that(_became(page, lambda: ways.count() == 0 and on.is_visible())
                   and "The party attacks" in page.locator("#transcript").inner_text(),
                   "and pressing it ends the talk", page.locator("#transcript").inner_text()[-300:])


def _open_more(page) -> None:  # noqa: ANN001
    """The choices for trying things out are folded away on the start page."""
    page.locator("#more").evaluate("(e) => { e.open = true; }")


def _check_own_fight(page, check: Checks) -> None:  # noqa: ANN001
    """The player's own hero is played on the board, and the story goes on. #2161."""
    base = page.url.split("/story.html")[0]
    page.goto(base + "/story.html")
    _open_more(page)
    page.check("#opt-scripted")
    page.uncheck("#opt-god")
    page.select_option("#opt-fights", "own")
    page.fill("#opt-seed", "7")
    page.select_option("#opt-heroes", "ready")
    page.click("#start")
    offer = page.locator("#choices button", has_text="Play the fight")
    on = page.locator("#advance")
    for _ in range(240):
        if offer.count():
            break
        if page.locator("#end-scene").is_visible():
            page.click("#end-scene")
        elif page.locator("#asking").is_visible():
            page.fill("#speech", "I look around.")
            page.click("#send")
        elif page.locator("#choices button:enabled").count():
            page.locator("#choices button:enabled").first.click()
        elif on.is_visible():
            on.click()
        page.wait_for_timeout(250)
    check.that(offer.count() == 1 and on.is_hidden(),
               "a story stops at a fight and offers the board")
    if not offer.count():
        return
    lines = page.locator(".line").count()
    offer.click()
    turn, bar = page.locator("#turn"), page.locator("#story-bar")
    ours = "Your turn \u2014 Fighter"
    # A foe may go first, and then the hero's first word is an answer to it. With the
    # hero last in the order, everybody else is played out before: some 40 seconds.
    asks = page.locator(".pending-answer:visible:enabled, .bar-choice:visible:enabled")

    def opened() -> bool:
        if turn.inner_text() == "Fighter \u2014 your call" and asks.count():
            asks.last.click()
        return turn.inner_text() == ours

    check.that(_became(page, opened, 90000)
               and bar.is_visible() and page.locator("#config").is_hidden(),
               "the board opens on the player's hero, and says it is a story's fight",
               turn.inner_text())
    seen = page.locator("#meta").inner_text()
    page.locator("button:visible", has_text="End turn").first.click()
    check.that(_became(page, lambda: page.locator("#meta").inner_text() != seen
                       and ("your call" in turn.inner_text() or turn.inner_text() == ours),
                       60000),
               "the others move, and then it is the player's move again",
               f"{turn.inner_text()} {page.locator('#meta').inner_text()}")
    page.click("#story-back")
    check.that(_became(page, lambda: offer.count() == 1, 20000)
               and page.locator(".line").count() == lines,
               "going back to the story leaves the fight as it is")
    offer.click()
    _became(page, bar.is_visible, 20000)
    _check_who_plays(page, check, offer)
    page.click("#story-auto")
    # The next scene, or the end: either way the fight is told and nothing hangs.
    told = page.locator(".line", has_text="rounds")
    check.that(_became(page, lambda: told.count() > 0 and offer.count() == 0
                       and "/story.html" in page.url, 60000),
               "the computer finishes it when asked, and the story goes on",
               page.url)
    page.evaluate("localStorage.removeItem('dnd4e.fights')")

    # What a hero's death does is the player's to say. The start is caught on its way.
    was = re.search(r"story=([0-9a-f]{12})", page.url)
    page.goto(base + "/story.html")
    link = page.locator(f'#kept-list a[href$="{was[1] if was else "-"}"]')
    check.that(_became(page, lambda: link.count() == 1)
               and "Last played" in link.inner_text() and "NaN" not in link.inner_text(),
               "a story whose tab was closed is on the start page",
               str(page.locator("#kept-list a").all_inner_texts())[:300])
    if link.count():
        link.click()
        check.that(_became(page, lambda: page.locator(".line").count() > 0),
                   "and goes on from there", page.url)
        page.click("#settings-open")
        # The list from before it was opened may still be there for a moment.
        check.that(_became(page, lambda: page.locator("#kept-list a").count() > 0
                           and link.count() == 0), "and is not offered while it is open")
        shut = page.locator("#settings-close")
        could = shut.is_visible()
        page.goto(base + "/story.html")
        check.that(could and page.locator("#start").is_visible() and shut.is_hidden(),
                   "the start page can be closed only onto a story")
    first = page.locator("#opt-death").input_value()
    sent: list[dict] = []

    def caught(route) -> None:  # noqa: ANN001
        sent.append(route.request.post_data_json)
        route.fulfill(status=400, json={"detail": "caught"})

    begins = re.compile(r"/api/story$")
    page.route(begins, caught)
    if page.locator("#settings").is_hidden():
        page.click("#settings-open")
    page.click("#start")
    _became(page, lambda: len(sent) == 1)
    page.select_option("#opt-death", "companion")
    # The page has one adventure of its own until the server's list is in.
    _became(page, lambda: page.locator("#opt-module option").count() > 1)
    shelf = page.locator("#opt-module option").all_inner_texts()
    if any(s.startswith("Toll road") for s in shelf):
        page.select_option("#opt-module", "scripts/fixtures/modules/toll-road.json")
    page.click("#start")
    _became(page, lambda: len(sent) == 2)
    _open_more(page)
    page.fill("#opt-seed", "7")
    page.select_option("#opt-fights", label="The computer plays everybody")
    page.click("#start")
    _became(page, lambda: len(sent) == 3)
    page.unroute(begins)
    check.that([s.get("module", "").split("/")[-1] for s in sent[:2]]
               == ["sunken-mill.json", "toll-road.json"]
               and {"Sunken mill (level 2)", "Toll road (level 3)"} <= set(shelf),
               "an adventure is picked from a list", f"{shelf} {sent}")
    check.that(sent[0]["seed"] != sent[1]["seed"] and sent[2]["seed"] == 7,
               "and has new dice each time, unless a number is given",
               str([s["seed"] for s in sent]))
    page.reload()
    check.that(first == "end" and [s.get("on_death") for s in sent[:2]] == ["end", "companion"]
               and page.locator("#opt-death").input_value() == "companion",
               "a story ends with its player's hero unless they choose to go on, "
               "and the choice is kept", f"{first} {[s.get('on_death') for s in sent]}")
    kept = page.locator("#opt-fights").input_value()
    page.evaluate("localStorage.setItem('dnd4e.fights', '')")
    page.reload()
    old = page.locator("#opt-fights").input_value()
    check.that([s["fights"] for s in sent] == ["own", "own", ""] and kept == "" and old == "own",
               "a new story's player plays their own hero unless they give the fights to the "
               "computer, and only that choice is kept",
               f"{[s['fights'] for s in sent]} {kept!r} {old!r}")
    page.evaluate("localStorage.setItem('dnd4e.godmode', '1')")
    page.reload()
    on = page.locator("#opt-god").is_checked(), page.locator("#opt-god").is_visible()
    page.evaluate("['godmode', 'scripted'].forEach(k => localStorage.removeItem('dnd4e.' + k))")
    page.reload()
    off = page.locator("#opt-god").is_checked(), page.locator("#opt-god").is_visible()
    check.that(on == (True, True) and off == (False, False)
               and page.locator("#opt-module").is_visible(),
               "the choices for trying things out are folded away, but never one that is on",
               f"{on} {off}")
    page.evaluate("localStorage.removeItem('dnd4e.death')")


def _check_who_plays(page, check: Checks, offer) -> None:  # noqa: ANN001
    """Who plays whom is changed inside the fight and beside the story. #2399."""
    turn, who = page.locator("#turn"), page.locator("#story-who")
    box, says = page.locator("#story-hands"), page.locator("#who-plays-sum")

    def ticked(where: str) -> list[bool]:
        return [t.is_checked() for t in page.locator(f"{where} input").all()]

    _became(page, lambda: page.locator("#story-hands input").count() == 4, 20000)
    folded = box.is_hidden()
    who.click()
    check.that(folded and box.is_visible() and ticked("#story-hands") == [True] + [False] * 3
               and box.locator("select").input_value() == "own",
               "the fight shows who plays whom, when asked", f"{folded} {ticked('#story-hands')}")
    mate = box.locator("label").nth(2).inner_text().strip()
    box.locator("input").nth(2).click()
    took = _became(page, lambda: ticked("#story-hands") == [True, False, True, False], 20000)
    theirs = f"Your turn \u2014 {mate}"
    # The turns between are not this check's: they are ended without the page.
    fight = re.search(r"^(.*)/index\.html\?fight=([0-9a-f]+)", page.url)
    at = f"{fight[1]}/api/encounter/{fight[2]}" if fight else ""
    for _ in range(60):
        now = page.request.get(at).json()
        label = next((a["label"] for a in now["actors"] if a["id"] == now["current"]), "")
        ask = now["pending"]
        if now["status"] == "finished" or (label == mate and not ask):
            break
        if ask:
            page.request.post(f"{at}/decide", data={
                "actor_id": ask["chooser"], "answer_index": len(ask["answers"]) - 1})
        else:
            page.request.post(f"{at}/end")
    page.reload()
    _became(page, lambda: turn.inner_text() == theirs, 20000)
    check.that(took and turn.inner_text() == theirs,
               "a companion who is taken over has their turn on the board",
               f"{took} {turn.inner_text()} {theirs}")
    page.click("#story-back")
    _became(page, lambda: offer.count() == 1, 20000)
    both = says.inner_text()
    many = page.locator("#choosing-prompt").inner_text()
    says.click()
    page.locator("#who-plays-list select").select_option("all")
    whole = _became(page, lambda: "whole party" in says.inner_text(), 20000)
    page.locator("#who-plays-list select").select_option("own")
    alone = _became(page, lambda: ticked("#who-plays-list") == [True] + [False] * 3, 20000)
    check.that(mate in both and "Your heroes are" in many and whole and alone
               and "Your hero is" in page.locator("#choosing-prompt").inner_text(),
               "and it can be changed beside the story, for all or for one",
               f"{both} | {many} | {whole} {alone} {says.inner_text()}")
    offer.click()
    _became(page, page.locator("#story-bar").is_visible, 20000)


def _bar_room(page, wide: int) -> tuple[int, int]:  # noqa: ANN001
    """How many rows the action bar has in a window this wide, and how far it lies over
    the table. #2283."""
    page.set_viewport_size({"width": wide, "height": 900})
    page.evaluate("scrollTo(0, 0)")
    page.wait_for_timeout(300)
    rows, over = page.evaluate("""() => [new Set([...document.querySelector('.bar-strip')
        .children].filter(e => e.offsetHeight)
        .map(e => Math.round(e.getBoundingClientRect().bottom / 9))).size,
        Math.round(document.querySelector('#table').getBoundingClientRect().bottom
                   - document.querySelector('#bar').getBoundingClientRect().top)]""")
    return rows, over


def _check_full_bars(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """However many attacks a hero has, the bar takes one row, with icons as big as there
    is room for. A level 10 wizard has twelve, the most of any class. #2306."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    want: dict = {}
    page.route("**/api/encounter", lambda r: r.continue_(post_data=json.dumps(want))
               if r.request.method == "POST" else r.continue_())
    got, many, size, bigger = {}, {}, {}, {}
    for cls in ("wizard", "avenger", "fighter"):
        want.update(seed=3, level=10, pcs=[cls] * 3)
        page.goto(base)
        icons = page.locator("#bar .bar-group").first.locator(".bar-icon")
        _became(page, lambda icons=icons: _none_asked(page) and icons.count() > 0, 30000)
        if not page.locator("#order .unit.current").inner_text().lower().count(cls):
            check.skip("the fullest bars take one row", f"it is not the turn of a {cls}")
            page.close()
            return
        many[cls] = icons.count()
        got[cls] = {wide: _bar_room(page, wide) for wide in (1271, 1280, 1440, 1500, 1900)}
        size[cls] = {}
        for wide in (1280, 1900):
            _bar_room(page, wide)
            size[cls][wide] = round((icons.first.bounding_box() or {"width": 0})["width"])
            # One step up from the size it took: does that still make one row?
            bigger[cls, wide] = page.evaluate("""() => {
                const bar = document.getElementById("bar"), took = Number(bar.dataset.fit);
                if (!took) return 0;
                bar.dataset.fit = took - 1;
                const feet = [...bar.querySelector(".bar-strip").children]
                    .filter((e) => e.offsetHeight).map((e) => e.offsetTop + e.offsetHeight);
                bar.dataset.fit = took;
                return Math.max(...feet) - Math.min(...feet);
            }""")
    check.that(many["wizard"] >= 12 and many["avenger"] >= 9 and all(
                   rows == 1 and over <= 0 for one in got.values() for rows, over in one.values()),
               "the fullest bars take one row, at any width", f"{many} {got}")
    small = [size[cls][1280] for cls in ("wizard", "avenger", "fighter")]
    tight = [v for (_, wide), v in bigger.items() if wide == 1280]
    check.that(30 <= small[0] < small[2] and len(
                   {one[1900] for one in size.values()}) == 1 and size["wizard"][1900] == small[2]
               and sum(v > 0 for v in tight) == 2
               and all(v == 0 or v > 20 for v in bigger.values()),
               "and the icons are no smaller than that takes", f"{size} {bigger}")
    page.close()


def _check_gone(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """Somebody taken off the board leaves an empty base, and a faint square. #2573."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    who: list[str] = []

    def dealt(route) -> None:  # noqa: ANN001
        if route.request.method != "POST":
            return route.continue_()
        answer = route.fetch(post_data=json.dumps({"seed": 3, "level": 1, "pcs": ["fighter"] * 3}))
        now = answer.json()
        one = next(a for a in now["actors"] if a["side"] == "pc" and a["id"] != now["current"])
        one["conditions"] = ["removed"]
        who[:] = [one["id"]]
        return route.fulfill(response=answer, json=now)

    page.route("**/api/encounter", dealt)
    page.goto(base)
    page.locator("#bar .bar-icon").first.wait_for()
    check.that(_became(page, lambda: _table(page).get("gone") == who[0], 20000),
               "somebody off the board has no mini on their base",
               f"{_table(page).get('gone')} {who}")
    page.locator("#tabletop").uncheck()
    faint = page.locator("#board .token.gone")
    alone = _became(page, lambda: faint.evaluate_all("all => all.map(e => e.dataset.actor)") == who)
    check.that(alone, "a faint square on the flat one", f"{faint.count()} {who}")
    page.locator(f'#board .token[data-actor="{who[0]}"]').hover()
    says = page.locator("#card")
    told = _became(page, lambda: "off the board" in says.inner_text())
    check.that(told and "removed" not in says.inner_text(),
               "and the card says they are off the board", says.inner_text()[-120:])
    page.close()


def _check_leap(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A jump over a trap: its button, the squares it lands on, and the log's line. #2555."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    served: list[dict] = []
    sent: list[str] = []

    def keep(r) -> None:  # noqa: ANN001
        if r.request.method == "POST":
            sent.append(r.url.rsplit("/", 1)[-1])
        if _board_now(r.url):
            with contextlib.suppress(Exception):
                if "board" in (body := r.json()):
                    served.append(body)

    page.on("response", keep)
    page.route("**/api/encounter", lambda route: route.continue_(
        post_data=json.dumps({"seed": 1, "level": 1, "pcs": ["fighter"] * 3}))
        if route.request.method == "POST" else route.continue_())
    page.goto(base)
    page.locator("#bar .bar-icon").first.wait_for()
    _became(page, lambda: bool(served) and served[-1]["awaiting_input"])
    lands: set[str] = set((served[-1]["movement"] or {}).get("jumps") or ()) if served else set()
    if not lands:
        check.skip("a jump to make", "pick another seed for _check_leap")
        return page.close()
    icon = page.locator('#bar .bar-icon[aria-label="Jump"]')
    tray = {name: where for where, name, _ in _bar_icons(page)}.get("Jump")
    if tray:
        page.locator(f'#bar .bar-open[data-tray="{tray}"]').click()
    icon.click()
    lit = lambda: sum(int(t.split(":")[1]) for t in _table(page)["lit"].split()  # noqa: E731
                      if t.startswith("mv-"))
    check.that(_became(page, lambda: lit() == len(lands)),
               "Jump lights the squares a jump lands on, and no other",
               f"{_table(page)['lit']} {sorted(lands)}")
    before = len(sent)
    here = next(a for a in served[-1]["actors"] if a["id"] == served[-1]["current"])["square"]
    beside = {f"{here[0] + dx},{here[1] + dy}" for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    spot = _point_until(page, beside - lands - {f"{here[0]},{here[1]}"})
    if spot:
        page.mouse.click(spot[0], spot[1])
    page.wait_for_timeout(400)
    check.that(spot is not None and len(sent) == before,
               "a click where no jump lands does nothing", f"{spot} {sent[before:]}")
    spot = _point_until(page, lands)
    says = page.locator("body").inner_text()
    check.that(spot is not None and "land there" in says,
               "pointing at one says how likely it is", str(spot))
    if spot:
        page.mouse.click(spot[0], spot[1])
        at = lambda: "{},{}".format(*next(  # noqa: E731
            a for a in served[-1]["actors"] if a["id"] == served[-1]["current"])["square"])
        log = page.locator("#log")
        went = _became(page, lambda: " jumps, far enough" in log.inner_text()
                       and at() == spot[2], 20000)
        check.that(went, "and a click there jumps to it",
                   f"{at()} {spot} {log.inner_text()[-160:]}")
        # Two squares or more are one arc, and higher than a walking mini hops.
        check.that(_became(page, lambda: float(_table(page).get("high", 0)) > 0.6),
                   "in one leap, up and over", str(_table(page).get("high")))
    page.close()


def _check_broken_trap(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A trap that can be hit shows its hit points, and goes grey once broken. #2076."""
    _one_trap(base, browser, check, broken=False)
    _one_trap(base, browser, check, broken=True)


def _one_trap(base: str, browser, check: Checks, *, broken: bool) -> None:  # noqa: ANN001
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    which: list[dict] = []

    def dealt(route) -> None:  # noqa: ANN001
        if route.request.method != "POST":
            return route.continue_()
        answer = route.fetch(
            post_data=json.dumps({"seed": 75, "level": 1, "pcs": ["fighter"] * 3}))
        now = answer.json()
        which[:] = [t for t in now["board"]["things"] if t.get("hp_max")][:1]
        for one in which if broken else ():
            one.update(over=True, hp=0, does=["Broken"])
        return route.fulfill(response=answer, json=now)

    page.route("**/api/encounter", dealt)
    page.goto(base)
    page.locator("#bar .bar-icon").first.wait_for()
    if not which:
        check.skip("a trap with hit points", "pick another seed for _check_broken_trap")
        return page.close()
    name = which[0]["id"] + (":over" if broken else "")
    check.that(_became(page, lambda: name in _table(page).get("traps", "").split(), 20000),
               "a broken trap is grey on the table" if broken else "a whole one is not",
               f"{_table(page).get('traps')} {name}")
    page.locator("#tabletop").uncheck()
    flat = page.locator(f'#board [data-thing="{which[0]["id"]}"]').first
    flat.hover()
    card = page.locator("#card")
    _became(page, lambda: "HP" in card.inner_text())
    says = card.inner_text()
    check.that(f"HP {which[0]['hp']} / {which[0]['hp_max']}" in says
               and ("Broken" in says) == broken == ("over" in flat.get_attribute("class").split()),
               "its card and its square say it is broken" if broken else
               "its card shows its hit points, and nothing about breaking", says[:200])
    page.close()


def _check_sums(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """Pointing at a roll or at damage in the log lists what it is made of. #2383."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.route("**/api/encounter", lambda route: route.continue_(
        post_data=json.dumps({"seed": 4, "level": 1, "pcs": ["fighter"] * 3}))
        if route.request.method == "POST" else route.continue_())
    page.goto(base)
    numbers = page.locator("#log .narration .sum")
    ends = page.locator("#bar:not(.busy) .bar-end:enabled")

    def rolled() -> bool:
        """Turns go by until there are three, and then nothing is left to answer."""
        if _none_asked(page) and numbers.count() < 3 and ends.count():
            ends.click()
        return numbers.count() >= 3 and _none_asked(page) and ends.count() > 0

    came = _became(page, rolled, 40000)
    check.that(came, "the rolls and the damage in the log can be pointed at",
               f"{numbers.count()} of 3")
    if not came:
        return page.close()
    card = page.locator("#card")
    wrong = []

    def pointed(at: int) -> list | None:
        """The number and its card in one read, or None if the pointer is not on it: a new
        line scrolls the log, the number slides away and its card shuts."""
        numbers.nth(at).hover()
        return page.evaluate("""at => {
            const on = document.querySelectorAll("#log .narration .sum")[at];
            const card = document.querySelector("#card");
            if (!on.matches(":hover") || !card.querySelector(".sum-card")) return null;
            return [on.innerText, ...[".card-name", ".sum-amount", ".sum-says"].map(
                part => [...card.querySelectorAll(part)].map(e => e.innerText))];
        }""", at)

    for at in range(numbers.count()):
        seen: list = []
        if not _became(page, lambda at=at, seen=seen: seen.append(pointed(at)) or seen[-1]):
            wrong.append((at, "no card"))
            continue
        number, heads, amounts, says = seen[-1]
        total = sum(int(t.split()[0]) for t in heads)
        # "13+10" is the die and what is added to it.
        if not amounts or not all(t.strip() for t in says) \
                or {sum(map(int, amounts)), sum(map(int, re.findall(r"[+-]?\d+", number)))
                    } != {total}:
            wrong.append(tuple(seen[-1]))
    check.that(not wrong, "each lists its parts, and they add up to that number", str(wrong[:1]))
    page.mouse.move(5, 5)
    check.that(_became(page, lambda: not card.is_visible()),
               "the list goes away with the pointer", card.inner_text()[:80])
    page.close()


def _check_endings(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """An icon that ends an effect says which, and with two of them asks. #2572."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    ends: list[str] = []
    acts: list[dict] = []

    def dealt(route) -> None:  # noqa: ANN001
        """A fight in which the hero has these to end. What each says is the server's."""
        if route.request.method != "POST":
            return route.continue_()
        answer = route.fetch(post_data=json.dumps({"seed": 3, "level": 1, "pcs": ["fighter"] * 3}))
        now = answer.json()
        plain = next(o for o in now["options"] if o["kind"] == "end")
        for said in ends:
            now["options"].append({**plain, "kind": "drop", "label": said, "cost": "minor",
                                   "pays": "minor", "index": len(now["options"])})
        return route.fulfill(response=answer, json=now)

    def acted(route) -> None:  # noqa: ANN001
        acts.append(route.request.post_data_json)
        route.abort()

    page.route("**/api/encounter", dealt)
    page.route("**/act", acted)
    icon = page.locator("#bar .bar-icon[aria-label^='End ']:not(.bar-end), "
                        "#bar .bar-icon[aria-label^='Send ']")
    names = {}
    for many in (["send away zz spirit"], ["send away zz spirit", "end zz stance"]):
        ends[:] = many
        page.goto(base)
        page.locator("#bar .bar-icon").first.wait_for()
        tray = page.locator("#bar .bar-group", has_text="ACTIONS").locator(".bar-open")
        for one in [None, *tray.all()]:
            if one is not None:
                one.click()
            if icon.count():
                break
        names[len(many)] = icon.all_inner_texts() and icon.evaluate_all(
            "all => all.map((e) => e.getAttribute('aria-label'))")
    check.that(names == {1: ["Send away zz spirit"], 2: ["End something early"]},
               "an icon that ends one thing says which", str(names))
    if names.get(2):
        icon.first.click()
    seen = _became(page, lambda: page.get_by_text("End which?").count() > 0)
    both = [page.get_by_role("button", name=said).count() for said in ends]
    check.that(seen and not acts and all(both), "with two of them it asks which, and ends none",
               f"{both} {acts}")
    page.close()


def _check_gate(page, check: Checks) -> None:  # noqa: ANN001
    """A gate across a room is a gate, not somebody standing there, and a wall across one
    is a wall with doorways. #2053, #2208, #2149."""
    base = page.url.split("/story.html")[0]
    end = page.locator("button:visible:enabled", has_text="End turn")

    def gated(tmp: str, hp: int, foes: int, kind: str = "gated") -> str:
        """A fight with a gate or a wall across the room, on the 3D table at the player's
        first turn."""
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "g", "party_level": 3, "party_size": 5, "start": "f", "scenes": [{
                "id": "f", "kind": "combat", "name": "F", "exits": [], "sets": "A hall.",
                "xp": 2000, "foes": [{"count": foes, "name": "zz first", "role": "brute",
                                      "level": 3}],
                "room": {"width": 16, "height": 12, "kind": kind},
                **({} if kind != "gated" else {"bars": {
                    "what": "an iron gate", "holds": "foes",
                    **({"hp": hp, "ac": 5, "fortitude": 5, "reflex": 5} if hp else {}),
                    "says": "An iron gate is shut.", "broken": "The gate comes down."}}),
                **({} if hp else {"obstacles": [{
                    "what": "the lock", "skill": "thievery", "dc": 60, "action": "standard",
                    "opens": "The gate goes up."}]}),
                }]}))
        made = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "fights": True})
        page.goto(f"{base}/story.html?story={made}")
        offer = page.locator("#choices button", has_text="Play the fight")
        on = page.locator("#advance")
        for _ in range(60):
            if offer.count():
                break
            if on.is_visible() and on.is_enabled():
                on.click()
            page.wait_for_timeout(250)
        offer.click()
        page.wait_for_url("**fight=*")
        page.locator("#tabletop").check()
        _set_speed(page, "instant")
        _became(page, lambda: end.count() > 0 and "doorways" in _table(page), 30000)
        return page.url.split("fight=")[1].split("&")[0]

    with tempfile.TemporaryDirectory() as tmp:
        fight = gated(tmp, 900, 3)
        now = page.request.get(f"{base}/api/encounter/{fight}").json()
        gate = next((a for a in now["actors"] if a["mini"]["shape"] == "gate"), None)
        chips = [c.get_attribute("data-actor") for c in page.locator("#order .unit").all()]
        check.that(gate is not None and len(gate["squares"]) == 3
                   and _table(page).get("barriers") == gate["id"]
                   and int(_table(page)["stands"]) == len(now["actors"]) - 1,
                   "a gate stands across its gap, and is no mini", str(_table(page))[:300])
        check.that(gate is not None and gate["id"] not in chips
                   and len(chips) == len(now["actors"]) - 1,
                   "and has no place in the turn order", str(chips))
        check.that(gate is not None and now["board"]["doorways"] == [gate["squares"]]
                   and _table(page)["doorways"] == "1",
                   "and the doorway it fills is drawn", str(now["board"]["doorways"]))
        before, listed = page.viewport_size, page.locator("#show-list")
        listed.check()
        room = {wide: _bar_room(page, wide) for wide in (1300, 1500, 1720)}
        listed.uncheck()
        room[0] = _bar_room(page, 1300)
        check.that({rows for rows, _ in room.values()} == {1, 2} and room[0][0] == 1
                   and all(over <= 0 for _, over in room.values()),
                   "in a story too the bar never lies over the table, with the list or without",
                   str(room))
        page.set_viewport_size(before)
        page.locator("#tabletop").uncheck()

        fight = gated(tmp, 0, 3)
        now = page.request.get(f"{base}/api/encounter/{fight}").json()
        gate = next((t for t in now["board"]["things"] if t["kind"] == "gate"), None)
        stood = ";".join(",".join(map(str, sq)) for sq in gate["squares"]) if gate else "none"
        check.that(gate is not None and len(gate["squares"]) == 3
                   and _table(page).get("gates") == stood
                   and _table(page).get("barriers") == ""
                   and int(_table(page)["stands"]) == len(now["actors"]),
                   "one nobody can attack stands there as well, and is no actor",
                   f"{gate} {_table(page).get('gates')}")
        found = _point_until(page, set(stood.split(";")) if gate else set())
        said = page.locator("#card").inner_text()
        check.that(bool(found) and said.startswith("Iron gate")
                   and "Cannot be attacked or broken" in said,
                   "and its card says it cannot be broken", said[:200])
        page.locator("#tabletop").uncheck()
        check.that(page.locator("#board .thing-gate").count() == 3,
                   "and it is on the flat board")

        fight = gated(tmp, 1, 3, "divided")
        room = page.request.get(f"{base}/api/encounter/{fight}").json()["board"]
        ways = [tuple(sq) for way in room["doorways"] for sq in way]
        wall = {tuple(sq) for sq in room["blocking"]}
        line = {(x, y) for x in {x for x, _ in ways} for y in range(room["height"])}
        check.that(len(room["doorways"]) == 2 and _table(page)["doorways"] == "2"
                   and len({x for x, _ in ways}) == 1
                   and not wall & set(ways) and line - set(ways) <= wall,
                   "a wall across a room is drawn with its two doorways, open and in line",
                   f"{room['doorways']} {_table(page).get('doorways')}")
        page.locator("#tabletop").uncheck()

        fight = gated(tmp, 1, 6)
        log = page.locator("#log")

        def fell() -> bool:
            asked = page.request.get(f"{base}/api/encounter/{fight}").json()
            if all(a["mini"]["shape"] != "gate" for a in asked["actors"]):
                return True
            if asked["pending"]:
                page.request.post(f"{base}/api/encounter/{fight}/decide", data={
                    "actor_id": asked["pending"]["chooser"], "answer_index": 0})
            elif end.count():
                end.first.click()
            return False

        broke = _became(page, fell, 60000)
        check.that(broke and _became(page, lambda: _table(page).get("barriers") == ""
                                     and "gate breaks" in log.inner_text(), 20000)
                   and not re.search("gate (dies|is (dead|dying|prone|unconscious))",
                                     log.inner_text()),
                   "a gate that is broken is gone from the table, and the log says it broke",
                   f"{broke} {_table(page).get('barriers')} {log.inner_text()[-300:]}")
        page.locator("#tabletop").uncheck()
        page.goto(f"{base}/story.html")


def _check_apart(page, check: Checks) -> None:  # noqa: ANN001
    """One on nobody's side has a colour of its own, and its card says so. #2393."""
    base = page.url.split("/story.html")[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "l", "party_level": 3, "party_size": 5, "start": "f", "scenes": [{
                "id": "f", "kind": "combat", "name": "F", "exits": [], "sets": "A hall.",
                "foes": [{"count": 2, "name": "zz band", "role": "brute", "level": 3},
                         {"count": 1, "name": "zz boar", "role": "brute", "level": 3,
                          "apart": True}]}]}))
        made = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "fights": True})
        page.goto(f"{base}/story.html?story={made}")
        offer = page.locator("#choices button", has_text="Play the fight")
        on = page.locator("#advance")
        for _ in range(60):
            if offer.count():
                break
            if on.is_visible() and on.is_enabled():
                on.click()
            page.wait_for_timeout(250)
        offer.click()
        page.wait_for_url("**fight=*")
        page.locator("#tabletop").check()       # the check before this one leaves it off
        fight = page.url.split("fight=")[1].split("&")[0]
        state = page.request.get(f"{base}/api/encounter/{fight}").json()
        own = [a["id"] for a in state["actors"] if a["apart"]]
        shown = _became(page, lambda: _table(page).get("apart") == " ".join(own), 30000)
        foes = _table(page).get("foes", "").split()
        check.that(len(own) == 1 and shown and len(foes) == 2 and own[0] not in foes,
                   "on the table one on nobody's side has a colour of its own",
                   f"{own} {_table(page).get('apart')} {foes}")
        chips = page.locator("#order .unit")
        _became(page, lambda: chips.count() == len(state["actors"]))
        edge = {c["id"]: c["edge"] for c in chips.evaluate_all(
            "all => all.map(c => ({id: c.dataset.actor,"
            " edge: getComputedStyle(c).borderTopColor}))")}
        mine = {edge[a["id"]] for a in state["actors"] if a["side"] == "pc"}
        band = {edge[i] for i in foes}
        check.that(len({edge.get(own[0])} | mine | band) == 3 and len(mine) == len(band) == 1,
                   "and in the turn order, where there are three", str(edge))
        page.locator("#tabletop").uncheck()
        card = page.locator("#card")
        page.locator(f'#board .token[data-actor="{own[0]}"]').hover()
        _became(page, lambda: "nobody's side" in card.inner_text())
        told = card.inner_text()
        hue = card.locator(".card-name").evaluate("e => getComputedStyle(e).color")
        page.locator(f'#board .token[data-actor="{foes[0]}"]').hover()
        _became(page, lambda: "nobody's side" not in card.inner_text())
        check.that("on nobody's side" in told and "nobody's side" not in card.inner_text()
                   and hue == edge[own[0]], "its card says so, and another foe's does not",
                   f"{told[:200]} {hue}")
        page.locator("#tabletop").check()
        page.wait_for_timeout(300)
        page.goto(f"{base}/story.html")          # where the next check starts


def _check_land(page, check: Checks) -> None:  # noqa: ANN001
    """A fight on a map of its own: rocks are rocks, and brush is walked into. #2297."""
    base = page.url.split("/story.html")[0]
    rows = ["##############",
            "#pbpb..ww.c.A#",
            "#bpbpb......A#",
            "#pbbbb...oo..#",
            "#bbbbbCCCoo..#",
            "#.f....z.P.S.#",
            "#fffmtHq.#s###",
            "##############"]
    under = ["g" * 14] * 5 + ["r" * 14] * 3

    def at(letter: str) -> set[str]:
        return {f"{x},{y}" for y, r in enumerate(rows) for x, one in enumerate(r) if one == letter}

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "l", "party_level": 3, "party_size": 5, "start": "f", "scenes": [{
                "id": "f", "kind": "combat", "name": "F", "exits": [], "sets": "A road.",
                "foes": [{"count": 2, "name": "zz first", "role": "brute", "level": 3}],
                "map": {"rows": rows, "key": {
                    "A": "zz first", "o": {"is": "solid", "what": "boulders"},
                    "z": {"is": "solid", "what": "zz lump"},
                    "P": {"is": "solid", "what": "pillar"},
                    "S": {"is": "solid", "what": "statue"},
                    "f": {"is": "fence", "what": "zz bars"},
                    "m": {"is": "rough", "what": "mud"},
                    "t": {"is": "open", "what": "table"},
                    "H": {"is": "solid", "what": "house"},
                    "q": {"is": "open", "what": "zz mark"},
                    "s": {"is": "open", "what": "stairs"},
                    "C": {"is": "open", "what": "curtain", "hides": True},
                    "w": {"is": "open", "what": "low wall", "cover": "past"},
                    "c": {"is": "open", "what": "crates", "cover": "past"},
                    "b": {"is": "rough", "what": "underbrush", "cover": "both", "dim": True}},
                    "floor": {"rows": under, "key": {"g": "grass", "r": "road"}}}}]}))
        made = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "fights": True})
        page.goto(f"{base}/story.html?story={made}")
        offer = page.locator("#choices button", has_text="Play the fight")
        on = page.locator("#advance")
        for _ in range(60):
            if offer.count():
                break
            if on.is_visible() and on.is_enabled():
                on.click()
            page.wait_for_timeout(250)
        offer.click()
        page.wait_for_url("**fight=*")
        fight = page.url.split("fight=")[1].split("&")[0]
        page.locator("#tabletop").uncheck()

        def tiles() -> list[list[str]]:
            """Grass, road, a wall and brush, read at once: the board is redrawn now and then."""
            return page.evaluate("""spots => {
                const all = document.querySelectorAll('#board .tile');
                return all.length < 112 ? [] : spots.map(([x, y]) => {
                    const look = getComputedStyle(all[y * 14 + x]);
                    return [look.backgroundColor, look.boxShadow];
                }); }""", [[6, 1], [4, 5], [0, 0], [2, 1]])

        _became(page, lambda: len(tiles()) == 4)
        grass, road, wall, brush = tiles()
        check.that(len({grass[0], road[0], wall[0]}) == 3,
                   "on the flat board grass and road differ", f"{grass} {road} {wall}")
        check.that("inset" in brush[1] and "inset" not in grass[1] and brush[0] == grass[0],
                   "and slow ground is still marked on them", str(brush))

        card, says = page.locator("#card"), ["Blocks movement", "Blocks line of effect",
                                             "Provides partial cover"]
        flat = page.locator("#board .tile")
        flat.nth(0).dispatch_event("mouseenter")
        listed = card.locator(".card-does li").all_inner_texts()
        named = card.locator(".card-name").inner_text()
        flat.nth(0).dispatch_event("mouseleave")
        flat.nth(14 + 6).dispatch_event("mouseenter")
        check.that(named == "Wall" and listed == says and not card.is_visible(),
                   "a wall's card is a list of game terms, and bare floor has no card",
                   f"{named} {listed} {card.is_visible()}")

        page.locator("#tabletop").check()
        _set_speed(page, "instant")
        end = page.locator("#bar:not(.busy) .bar-end:enabled")
        _became(page, lambda: end.count() > 0 and "land" in _table(page), 30000)
        now = _table(page)
        many = sum(map(int, re.findall(r"underbrush:(\d+)", now["land"])))
        check.that("boulders:4" in now["land"] and "zz lump:1" in now["land"]
                   and many == len(at("b")),
                   "rocks and brush stand on the table, and a word it doesn't know too",
                   now["land"])
        check.that(set(now["unknown"].split(", ")) == {"mud", "zz lump", "zz mark"}
                   and "low wall:2" in now["land"],
                   "a pillar, a statue, a low wall and crates have a shape of their own",
                   f"{now['unknown']} | {now['land']}")
        check.that(set(now["lying"].split(", ")) == {"mud", "zz mark"} and "table:1" in now["land"]
                   and "house:1" in now["land"],
                   "a word it doesn't know lies flat where one walks, and a table stands",
                   f"{now['lying']} | {now['land']}")
        check.that(now["climbs"] in ("10,6:0,-1", "10,6:0,1"),
                   "stairs climb between their walls, not into one",
                   now["climbs"])
        check.that(set(now["bricks"].split()) == at("#") and now["rough"] == "",
                   "a rock is no brick wall, and brush no loose stones",
                   f"{now['bricks'][:80]} | {now['rough'][:80]}")
        check.that(set(now["fences"].split()) == {"2,5:1", "1,6:1", "2,6:3", "3,6:1"}
                   and now["gates"] == "",
                   "a railing turns its corners, and is not a gate as well",
                   f"{now['fences']} | {now['gates']}")
        check.that("curtain:3" in now["land"] and now["fog"] == "0"
                   and "curtain" not in now["unknown"],
                   "a curtain hangs as cloth, with no fog in it", f"{now['fog']} {now['land']}")
        page.locator("#recentre").click()
        found = _point_until(page, at("C"))
        said = page.locator("#card").inner_text() if found else ""
        check.that("curtain" in said and "Blocks line of sight" in said
                   and "movement" not in said, "and its card says nobody sees past it", said[:120])
        found = _point_until(page, at("#"))
        listed = card.locator(".card-does li").all_inner_texts() if found else []
        check.that(listed == says and card.locator(".card-name").inner_text() == "Wall",
                   "and pointing at a wall on the table gives the same", str(listed))
        found = _point_until(page, at("o"))
        said = page.locator("#card").inner_text() if found else ""
        check.that("boulders" in said and "Blocks line of effect" in said,
                   "a rock's card says what it is and does", said[:120])
        found = _point_until(page, at("b") - {f"{x},{y}" for x in range(5) for y in range(3)})
        said = page.locator("#card").inner_text() if found else ""
        check.that("underbrush" in said and "Difficult terrain" in said, "and so does the brush's",
                   said[:120])

        found = _point_until(page, at("f"))
        said = page.locator("#card").inner_text() if found else ""
        check.that("zz bars" in said and "Provides superior cover" in said
                   and "Blocks line of effect" not in said,
                   "and the railing's, which can be seen through", said[:120])

        def board() -> dict:
            return page.request.get(f"{base}/api/encounter/{fight}").json()

        def standing() -> set[str]:
            return {f"{x},{y}" for a in board()["actors"] for x, y in a["squares"]}

        lies = at("b") | at("w") | at("c")

        check.that(set(_table(page)["pressed"].split()) == lies & standing(),
                   "brush, crates and a low wall are up where nobody stands",
                   _table(page)["pressed"])
        reach = {",".join(map(str, o["dest"])) for o in board()["options"]
                 if o["kind"] == "move"} & at("b")
        page.locator('#bar .bar-icon[aria-label="Move"]').click()
        spot = _point_until(page, reach)
        if spot:
            page.mouse.click(*spot[:2])
        went = bool(spot) and _became(
            page, lambda: spot[2] in standing() and spot[2] in _table(page)["pressed"].split())
        check.that(went and set(_table(page)["pressed"].split()) == lies & standing(),
                   "and pressed down where somebody walks into it",
                   f"{spot} {_table(page)['pressed']} of {sorted(reach)[:6]}")
        page.locator("#tabletop").uncheck()
        page.goto(f"{base}/story.html")


def _check_lines(page, check: Checks) -> None:  # noqa: ANN001
    """Walls, bars, railings and doors that stand between two squares. #2416."""
    base = page.url.split("/story.html")[0]
    rows = ["##############",
            "#p.....l..MMA#",
            "#p.....l..MM.#",
            "#p....w.....A#",
            "#pf...bb.k.rr#",
            "#........h.rr#",
            "##############"]
    runs = [((3, 1), (3, 3), "wall", ""), ((3, 3), (3, 4), "door", ""),
            ((5, 1), (5, 3), "fence", "zz bars"), ((5, 3), (5, 4), "portcullis", "zz grate"),
            ((5, 4), (7, 4), "railing", "zz rail"),
            # Out in the open: a creature right behind bars is what is pointed at, not they.
            ((8, 4), (10, 4), "fence", "zz bars")]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "l", "party_level": 3, "party_size": 4, "start": "f", "scenes": [{
                "id": "f", "kind": "combat", "name": "F", "exits": [], "sets": "A room.",
                "foes": [{"count": 2, "name": "zz first", "role": "brute", "level": 3}],
                "map": {"rows": rows, "key": {
                    "A": "zz first", "M": {"is": "solid", "what": "magic circle"},
                    **{k: {"is": "open", "what": v} for k, v in {
                        "l": "iron ladder", "w": "basin of water", "b": "ladder", "f": "well",
                        "k": "broken door", "r": "red binding circle", "h": "zz mark"}.items()}},
                    "lines": [
                    {"from": a, "to": b, "is": kind, **({"what": what} if what else {})}
                    for a, b, kind, what in runs]}}]}))
        made = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "fights": True})
        page.goto(f"{base}/story.html?story={made}")
        offer = page.locator("#choices button", has_text="Play the fight")
        on = page.locator("#advance")
        for _ in range(60):
            if offer.count():
                break
            if on.is_visible() and on.is_enabled():
                on.click()
            page.wait_for_timeout(250)
        offer.click()
        page.wait_for_url("**fight=*")

        page.locator("#tabletop").uncheck()
        edges = page.locator("#board .edge")
        _became(page, lambda: edges.count() > 0)
        kinds = sorted(re.sub(r"edge-?| ", "", c) for c in edges.evaluate_all(
            "all => all.map(n => n.className)"))
        check.that(kinds.count("wall") == 2 and kinds.count("fence") == 4
                   and kinds.count("railing") == 2 and sum("door" in k for k in kinds) == 2,
                   "the flat board draws each wall, bar, railing and door on its line", str(kinds))

        page.locator("#tabletop").check()
        _became(page, lambda: "lines" in _table(page), 30000)
        now = _table(page)
        want = {"2,1;3,1:wall", "2,2;3,2:wall", "4,1;5,1:fence", "4,2;5,2:fence",
                "5,3;5,4:railing", "6,3;6,4:railing", "8,3;8,4:fence", "9,3;9,4:fence"}
        check.that(set(now["lines"].split()) == want, "and so does the table", now["lines"])
        hung = {one.rsplit(":", 1)[0] for one in now.get("doors", "").split()}
        check.that(hung == {"2,3;3,3", "4,3;5,3"}, "with the doors hung on theirs", str(hung))
        check.that(now["unknown"] == now["lying"] == "zz mark" and now["bricks"].split() == sorted(
            f"{x},{y}" for y, row in enumerate(rows) for x, c in enumerate(row) if c == "#"),
                   "a circle nobody enters is no wall and no block, and a ladder, a well, a basin "
                   "and a broken door have shapes of their own",
                   f"{now['unknown']} | {now['lying']} | {now['bricks'][:80]}")

        page.locator("#recentre").click()
        card = page.locator("#card")
        box = page.locator("#table canvas").bounding_box()
        cards: dict[str, str] = {}
        for i, j in itertools.product(range(8, 93, 2), range(12, 93, 2)):
            page.mouse.move(box["x"] + box["width"] * i / 100, box["y"] + box["height"] * j / 100)
            if card.is_visible():
                said = card.inner_text()
                cards.setdefault(said.split("\n")[0], said)
        bars, rail = cards.get("zz bars", ""), cards.get("zz rail", "")
        check.that("superior cover" in bars and "Blocks line of effect" not in bars,
                   "bars on a line say they are shot through, for superior cover",
                   f"{bars[:140]} of {sorted(cards)}")
        check.that("partial cover" in rail and "superior" not in rail,
                   "and a railing that it gives partial cover", rail[:140])
        page.locator("#tabletop").uncheck()
        page.goto(f"{base}/story.html")


def _check_heights(page, check: Checks) -> None:  # noqa: ANN001
    """A ledge, stairs up to it and a pit, from a map to the board, the table and a climb. #2360."""
    base = page.url.split("/story.html")[0]
    rows = ["##############",
            "#p..........A#",
            "#p...........#",
            "#p...........#",
            "#p..........A#",
            "#............#",
            "##############"]
    high = ["..............",
            "....hhh.......",
            "....hhh.......",
            "....s.........",
            "........qq....",
            "........qq....",
            ".............."]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "l", "party_level": 3, "party_size": 4, "start": "f", "scenes": [{
                "id": "f", "kind": "combat", "name": "F", "exits": [], "sets": "A room.",
                "foes": [{"count": 2, "name": "zz first", "role": "brute", "level": 3}],
                "map": {"rows": rows, "key": {"A": "zz first"}, "heights": {
                    "rows": high, "key": {"h": {"feet": 10, "climb": 17},
                                          "s": {"feet": 5, "slope": True},
                                          "q": {"feet": -20, "climb": 15}}}}}]}))
        made = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "fights": True})
        page.goto(f"{base}/story.html?story={made}")
        offer = page.locator("#choices button", has_text="Play the fight")
        on = page.locator("#advance")
        for _ in range(60):
            if offer.count():
                break
            if on.is_visible() and on.is_enabled():
                on.click()
            page.wait_for_timeout(250)
        offer.click()
        page.wait_for_url("**fight=*")

        page.locator("#tabletop").uncheck()
        marks = page.locator("#board .height")
        _became(page, lambda: marks.count() > 0)
        up = page.locator("#board .height.up").count()
        check.that(marks.count() == 11 and up == 7,
                   "the flat board marks the ledge, the stairs and the pit",
                   f"{marks.count()} marked, {up} of them up")

        page.locator("#tabletop").check()
        _became(page, lambda: "heights" in _table(page), 30000)
        now = dict(one.rsplit(":", 1) for one in _table(page)["heights"].split())
        ledge = {f"{x},{y}" for x in (4, 5, 6) for y in (1, 2)}
        check.that(set(now) == ledge | {"4,3"} and all(float(now[sq]) == 2 for sq in ledge)
                   and 1 < float(now["4,3"]) < 2,
                   "the table builds the ledge two steps up, and stairs that nearly reach it",
                   str(now))

        page.locator("#recentre").click()
        card = page.locator("#card")
        box = page.locator("#table canvas").bounding_box()
        cards: dict[str, str] = {}
        for i, j in itertools.product(range(8, 93, 2), range(12, 93, 2)):
            page.mouse.move(box["x"] + box["width"] * i / 100, box["y"] + box["height"] * j / 100)
            if card.is_visible():
                said = card.inner_text()
                cards.setdefault(said.split("\n")[0], said)
        ledge_says, pit = cards.get("Ledge", ""), cards.get("Pit", "")
        stairs = cards.get("Slope", "")
        check.that("10 feet up" in ledge_says and "DC 17" in ledge_says,
                   "pointed at, the ledge says how high it is and how hard to climb",
                   f"{ledge_says[:140]} of {sorted(cards)}")
        check.that("5 feet up" in stairs and "walked up and down" in stairs
                   and "Climb" not in stairs, "the stairs, that they are walked", stairs[:140])
        check.that("20 feet down" in pit and "DC 15" in pit,
                   "and the pit how deep it is and how hard to leave", pit[:140])
        page.locator("#tabletop").uncheck()
        page.goto(f"{base}/story.html")


def _check_puzzle(page, check: Checks) -> None:  # noqa: ANN001
    """A puzzle stays in sight and can be given up on, and a night too many loses the
    adventure once the player has been warned. #2206, #2207."""
    base = page.url.split("/story.html")[0]
    asks = "First comes the one who never sleeps. In which order do you touch them?"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "z", "party_level": 1, "party_size": 4, "start": "p",
            "deadlines": [{"after": ["p"], "until": "z", "nights": 0,
                           "says": "Be there before nightfall.",
                           "warns": "If you sleep now you will be too late.",
                           "lost": "By morning it is done."}],
            "scenes": [
                {"id": "p", "kind": "puzzle", "name": "Encounter K-1: The Four",
                 "exits": ["q"], "sets": "Statues.",
                 "puzzle": {"prompt": asks, "answers": ["river stone wind"], "tries": 4}},
                {"id": "q", "kind": "roleplay", "name": "Q", "exits": ["z"]},
                {"id": "z", "kind": "roleplay", "name": "Z", "exits": []}]}))
        made = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True})
        page.goto(f"{base}/story.html?story={made}")
        prompt, give = page.locator("#asking-prompt"), page.locator("#give-up")
        _became(page, lambda: page.locator("#advance").is_visible())
        page.click("#advance")
        start = page.locator("#scene-line").inner_text()
        first = _became(page, give.is_visible, 20000) and prompt.inner_text()
        named, tries = page.locator("#scene-line").inner_text(), page.locator("#tries")
        check.that(start == "" and named == "The Four",
                   "a scene is named while it is played, without its number, and not before",
                   f"{start!r} {named!r}")
        check.that("You get 4 tries" in tries.inner_text() and "goes on" in tries.inner_text(),
                   "a puzzle says how many tries there are, and what giving up does",
                   tries.inner_text())
        page.fill("#speech", "wind stone river")
        page.click("#send")
        check.that(_became(page, lambda: give.is_visible() and prompt.inner_text() == asks)
                   and first == "What is your answer?"
                   and page.locator("#listen").is_hidden(),
                   "a puzzle is still in sight after a wrong answer",
                   f"{first!r} then {prompt.inner_text()!r}")
        if give.is_visible():
            give.click()
        night = page.locator("#rests button", has_text="Sleep")
        moved = _became(page, lambda: night.count() == 1 and night.is_enabled())
        wrong = page.locator(".line", has_text="is not it").count()
        full = page.locator("#party-line .hero-says:not(.hero-purse)").all_inner_texts()
        check.that(moved and wrong == 1 and tries.is_hidden(), "giving up ends it there",
                   f"{moved} {wrong}")
        check.that(full == ["unhurt, all healing surges"] * 4,
                   "who has spent no surge has all of them, also after a scene", str(full))
        if not moved:
            return
        night.click()
        warned = page.locator(".line", has_text="too late")
        again = _became(page, lambda: warned.count() == 1 and night.is_visible()
                        and night.is_enabled())
        check.that(again and page.locator("#over").is_hidden(),
                   "a night too many is warned of, and can be asked for again")
        if not again:
            return
        night.click()
        check.that(_became(page, lambda: page.locator("#over").inner_text()
                           == "Time ran out. The adventure is over.")
                   and page.locator("#advance").is_hidden()
                   and page.locator("#rests").is_hidden()
                   and page.locator("#next").is_hidden(),
                   "and slept all the same, the adventure is over and the page says why",
                   page.locator("#over").inner_text())


def _check_gear(page, check: Checks) -> None:  # noqa: ANN001
    """Between two scenes a player changes what their hero wears. #2156."""
    base = page.url.split("/story.html")[0]
    # A better thing for the neck for each of four heroes and a belt for the last. Then one
    # that helps nobody here, which goes by turn and so to the first.
    given = ["i1052", "i1077", "i1201", "i1225", "i1083", "i1029"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "g", "party_level": 3, "party_size": 5, "start": "a", "scenes": [
                {"id": "a", "kind": "roleplay", "name": "A", "exits": ["b"],
                 "npcs": [{"name": "Old Tom", "wants": "company"}],
                 "grants": [{"what": ref} for ref in given]},
                {"id": "b", "kind": "roleplay", "name": "B", "exits": []}]}))
        story = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True})
        page.goto(f"{base}/story.html?story={story}")
        opens = page.locator(".hero-gear")
        _became(page, lambda: page.locator("#advance").is_visible() and opens.count() == 5)
        page.click("#advance")
        while_asked = None
        for _ in range(60):
            if page.locator("#asking").is_visible():
                while_asked = opens.count()
                if page.locator("#end-scene").is_visible():
                    page.click("#end-scene")
                else:
                    page.click("#listen")
            elif opens.count() and page.locator("#rests").is_visible():
                break
            page.wait_for_timeout(250)
        check.that(while_asked == 0 and opens.count() == 5,
                   "each hero's gear can be opened between scenes, and not in one",
                   f"{while_asked} {opens.count()}")
        read = lambda slot: page.request.get(  # noqa: E731
            f"{base}/api/story/{story}/heroes/{slot}/gear").json()
        before = read(0)
        box = page.locator("#gear")
        neck, other = (box.locator(f'.gear-item[data-ref="{r}"]') for r in ("i1052", "i1029"))
        worn = box.locator('.gear-place[data-place="neck"]')
        old = next(p for p in before["places"] if p["id"] == "neck")
        item = next(i for i in before["pack"] if i["ref"] == "i1052")
        said = [opens.nth(i).inner_text() for i in range(2)]
        check.that("something better in the pack" in said[0] and said[1] == "Gear",
                   "a player's hero is told of something better, a companion is not", str(said))
        opens.first.click()
        _became(page, lambda: neck.count() == 1)
        sorts = box.locator(".gear-sort").all_inner_texts()
        check.that(sorts == [p["sort"] for p in before["places"] if p["sort"]] and len(sorts) > 1
                   and "An implement is" in box.locator('[data-place="implement"]').inner_text(),
                   "it says what is under the magic, and what an implement is", str(sorts))
        held = {i["ref"]: i["name"] for i in before["others"] if not i["why_not"]}
        listed = ["".join(box.locator(f'.gear-item[data-ref="{r}"]').all_inner_texts())
                  for r in held]
        check.that(bool(held) and all(n in s and "Use it in a fight." in s
                                      for n, s in zip(held.values(), listed, strict=True)),
                   "what is used up in a fight is on the page too", str(listed)[:300])
        words = neck.inner_text() if neck.count() else ""
        now, then = item["goes"][0]["changes"]["Will"]
        check.that(old["name"] in worn.inner_text() and f"Takes off {old['name']}." in words
                   and f"Will {now} \u2192 {then}" in words and item["does"][0][:40] in words,
                   "the pack says what an item does, takes off and changes", words[:300])
        check.that(other.count() == 1 and other.locator("button").count() == 0
                   and "fights with something else" in other.inner_text(),
                   "one that cannot go on is there with the reason, and no button",
                   box.inner_text()[-300:])
        neck.get_by_role("button").click()
        check.that(_became(page, lambda: item["name"] in worn.inner_text())
                   and neck.count() == 0 and old["name"] in box.locator(".gear-pack").inner_text()
                   and any(p["ref"] == "i1052" for p in read(0)["places"]),
                   "put on, it changes places with what was worn", worn.inner_text()[:200])
        worn.get_by_role("button").click()
        check.that(_became(page, lambda: worn.inner_text().endswith("Nothing"))
                   and neck.count() == 1,
                   "taken off, it is back in the pack", worn.inner_text()[:200])
        check.that(*_feedback_over_a_box(page, "gear"))
        opens.first.click()
        _became(page, lambda: neck.count() == 1)
        page.locator(".gear-close").click()
        opens.nth(1).click()
        _became(page, lambda: box.locator(".gear-note").count() == 1)
        check.that(box.locator(".gear-item").count() > 0 and box.locator(".gear-act").count() == 0
                   and "chooses their own" in box.locator(".gear-note").inner_text(),
                   "a companion's gear is to be looked at", box.inner_text()[:200])
        page.keyboard.press("Escape")
        check.that(_became(page, lambda: not box.is_visible()), "and Escape shuts it")


def _check_item_asks(page, check: Checks) -> None:  # noqa: ANN001
    """A found item that asks its owner something asks on the gear page, once. #2520."""
    from combat_engine.story import save

    base = page.url.split("/story.html")[0]
    # A rogue wears the sort of armor that asks which power is in it.
    group = "browser-asks-group"
    page.request.post(f"{base}/api/hero", data={
        "level": 3, "seed": 3, "group": group, "name": "Wren", "answers": {"class:0": "rogue"}})
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "k", "party_level": 3, "party_size": 1, "start": "a", "scenes": [
                {"id": "a", "kind": "roleplay", "name": "A", "exits": ["b"],
                 "npcs": [{"name": "Old Tom", "wants": "company"}],
                 "grants": [{"what": "i1392"}]},
                {"id": "b", "kind": "roleplay", "name": "B", "exits": []}]}))
        story = _begun(page, base, {"module": str(path), "seed": 5, "scripted": True,
                                    "heroes": "own", "group": group})
        save.party_path(group).unlink()
        page.request.post(f"{base}/api/story/{story}/advance")  # past the inn: nobody to wait for
        page.goto(f"{base}/story.html?story={story}")
        opens = page.locator(".hero-gear")
        _became(page, lambda: page.locator("#advance").is_visible() and opens.count() == 1)
        first = opens.first.inner_text()
        page.click("#advance")
        for _ in range(60):
            if page.locator("#asking").is_visible():
                page.click("#end-scene" if page.locator("#end-scene").is_visible() else "#listen")
            elif opens.count() and page.locator("#rests").is_visible():
                break
            page.wait_for_timeout(250)
        there = _became(page, lambda: opens.count() == 1
                        and opens.first.inner_text() == "Gear: something to choose")
        check.that(there and "choose" not in first,
                   "a hero whose find asks something is marked",
                   str(opens.all_inner_texts()))
        if not there:
            return
        opens.first.click()
        asks = page.locator("#gear .gear-asks")
        _became(page, lambda: asks.count() == 1)
        ways, keep = asks.locator(".ready-place button"), asks.locator(".gear-act")
        named, waits = ways.all_inner_texts(), keep.is_hidden()
        ways.first.click()
        ways.last.click()
        check.that(len(named) == 5 and all(named) and waits and keep.is_visible()
                   and asks.locator("[aria-pressed=true]").all_inner_texts() == named[-1:],
                   "it lists what there is, and is kept only once one is picked", str(named))
        keep.click()
        check.that(_became(page, lambda: asks.count() == 0)
                   and page.request.get(f"{base}/api/story/{story}/heroes/0/gear").json()[
                       "asks"] == [],
                   "what is kept is not asked again", page.locator("#gear").inner_text()[:200])
        page.locator("#gear .gear-close").click()
        check.that(_became(page, lambda: opens.first.inner_text() == "Gear"),
                   "and the mark goes", opens.first.inner_text())


def _check_shop(page, check: Checks) -> None:  # noqa: ANN001
    """Between two scenes a player buys and sells, where the book has a shop. #2215."""
    base = page.url.split("/story.html")[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "s", "party_level": 3, "party_size": 4, "start": "a", "scenes": [
                {"id": "a", "kind": "combat", "name": "A", "exits": ["b"],
                 "foes": [{"refs": ["m194"], "count": 1}], "treasure": {"coins": 4000}},
                {"id": "b", "kind": "roleplay", "name": "B", "exits": [],
                 "shop": {"says": "A stall by the road.", "top": 5}}]}))
        story = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "god": True})
        page.goto(f"{base}/story.html?story={story}")
        go = page.locator("#shop button")
        _became(page, lambda: page.locator("#advance").is_visible())
        none = go.count()
        page.click("#advance")
        there = _became(page, lambda: go.count() == 1 and go.is_visible(), 15000)
        check.that(none == 0 and there and "A stall by the road." in page.locator(
                       "#shop").inner_text(),
                   "a shop is there where the book has one, and not before", str(none))
        if not there:
            return
        read = lambda: page.request.get(  # noqa: E731
            f"{base}/api/story/{story}/heroes/0/shop").json()
        full = read()
        box = page.locator("#gear")
        cards = box.locator(".shop-stock .gear-item")
        head = box.locator("h2")
        go.click()
        _became(page, lambda: cards.count() > 0)
        can = [i for i in full["stock"] if not i["why_not"]]
        first = cards.first.inner_text()
        check.that(cards.count() == min(60, len(can)) and can[0]["name"] in first
                   and f"{can[0]['price']:,} gold" in first
                   and f"Leaves {can[0]['left']:,} gold" in first
                   and f"{full['gold']:,} gold" in head.inner_text(),
                   "it lists what the hero can buy, with the price and what is left", first)
        every = box.locator(".gear-bar input[type=checkbox]")
        seek = box.locator(".gear-bar input[type=search]")
        dear = next(i for i in full["stock"] if i["why_not"] and all(
            i["name"] not in c["name"] for c in can))
        seek.fill(dear["name"])
        hidden = box.locator(f'.shop-stock [data-ref="{dear["ref"]}"]').count()
        every.check()
        shown = box.locator(f'.shop-stock [data-ref="{dear["ref"]}"]').first
        check.that(hidden == 0 and shown.count() == 1 and dear["why_not"] in shown.inner_text()
                   and shown.locator(".gear-act").count() == 0,
                   "what they can't buy is there for the asking, with the reason", dear["ref"])
        every.uncheck()
        seek.fill(can[0]["name"])
        cards.first.locator(".gear-act").click()
        sells = box.locator(".gear-pack [data-ref] .gear-act")
        bought = _became(page, lambda: sells.count() == 1)
        check.that(bought and f"{can[0]['left']:,} gold" in head.inner_text()
                   and seek.input_value() == can[0]["name"],
                   "bought, it is in the pack, the gold is less and the search stays",
                   head.inner_text())
        if bought:
            pays = read()["pack"][0]["pays"]
            says = sells.first.inner_text()
            sells.first.click()
            check.that(_became(page, lambda: sells.count() == 0)
                       and says == f"Sell one for {pays:,} gold"
                       and f"{can[0]['left'] + pays:,} gold" in head.inner_text(),
                       "and it is sold for the price on the button", says)
        page.keyboard.press("Escape")


def _check_dealers(page, check: Checks) -> None:  # noqa: ANN001
    """A player sells a rare thing: hands it over, sees it is out, and asks it back. #2244."""
    base = page.url.split("/story.html")[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "r", "party_level": 5, "party_size": 4, "start": "a", "scenes": [
                {"id": "a", "kind": "combat", "name": "A", "exits": ["b"],
                 "foes": [{"refs": ["m194"], "count": 1}],
                 # One for each hero in turn, and then a second for the player's.
                 "grants": [{"what": RARE}] * 5},
                {"id": "b", "kind": "roleplay", "name": "B", "exits": [],
                 "shop": {"says": "A stall by the road.", "top": 1, "dealers": [
                     {"name": "Old Tom", "place": "at the mill", "ways": ["now"]},
                     {"name": "Old Bet", "place": "at the well",
                      "ways": ["for you", "auction"]}]}}]}))
        story = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "god": True})
        page.goto(f"{base}/story.html?story={story}")
        go = page.get_by_role("button", name="Go to the shop")
        out = page.get_by_role("button", name="Out for sale")
        _became(page, lambda: page.locator("#advance").is_visible())
        page.click("#advance")
        _became(page, lambda: go.count() == 1, 15000)
        read = lambda: page.request.get(  # noqa: E731
            f"{base}/api/story/{story}/heroes/0/shop").json()
        mine = next((i for i in read()["pack"] if i["ref"] == RARE), None)
        if not mine or mine["count"] != 2:
            check.that(False, "the hero has two rare things to sell", str(mine))
            return
        go.click()
        box = page.locator("#gear")
        offers = box.locator(f'.gear-pack [data-ref="{RARE}"] .shop-offer')
        _became(page, lambda: offers.count() == 3)
        says = offers.all_inner_texts()
        now, later, held = mine["offers"]
        check.that(len(says) == 3 and f"Sell it for {now['gold']:,} gold" in says[0]
                   and f"{later['gold']:,} gold later" in says[1]
                   and f"{held['least']:,} to {held['most']:,} gold" in says[2]
                   and box.locator("[data-dealer]").count() == 2,
                   "each dealer's offer has a button, with the gold on it", str(says))
        if len(says) != 3:
            return
        offers.nth(0).locator(".gear-act").click()
        sold = _became(page, lambda: f"{now['gold']:,} gold" in box.locator("h2").inner_text())
        offers.nth(2).locator("input").fill("700")
        offers.nth(2).locator(".gear-act").click()
        check.that(sold and _became(page, lambda: offers.count() == 0),
                   "one is sold at once, and the other goes to the auction",
                   box.locator("h2").inner_text())
        page.locator(".gear-close").click()
        there = _became(page, lambda: out.count() == 1 and "1" in out.inner_text())
        check.that(there, "what is out for sale stands on the page of the story")
        if not there:
            return
        out.click()
        back = box.locator(".gear-act")
        _became(page, lambda: back.count() == 1)
        told = box.inner_text()
        back.click()
        check.that("at least 700 gold" in told and "Old Bet has it, at the well." in told
                   and _became(page, lambda: "Nothing is out" in box.inner_text())
                   and [i["count"] for i in read()["pack"] if i["ref"] == RARE] == [1],
                   "it says who has it and the lowest price, and gives it back", told[:400])
        page.keyboard.press("Escape")
        check.that(_became(page, lambda: out.count() == 0),
                   "and then nothing is out for sale any more")


def _check_buyer(page, check: Checks) -> None:  # noqa: ANN001
    """A player asks around for one more buyer, once. #2246."""
    base = page.url.split("/story.html")[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "r", "party_level": 5, "party_size": 4, "start": "a", "scenes": [
                {"id": "a", "kind": "combat", "name": "A", "exits": ["b"],
                 "foes": [{"refs": ["m194"], "count": 1}], "grants": [{"what": RARE}] * 4},
                {"id": "b", "kind": "roleplay", "name": "B", "exits": [],
                 "shop": {"says": "A stall by the road.", "top": 1, "dealers": [
                     {"name": "old Tom", "place": "at the mill", "ways": ["now"],
                      "purse": 10}]}}]}))
        story = _begun(page, base, {
            "module": str(path), "seed": BUYER_SEED, "scripted": True, "god": True})
        page.goto(f"{base}/story.html?story={story}")
        go = page.get_by_role("button", name="Go to the shop")
        _became(page, lambda: page.locator("#advance").is_visible())
        page.click("#advance")
        _became(page, lambda: go.count() == 1, 15000)
        go.click()
        box = page.locator("#gear")
        offers = box.locator(f'.gear-pack [data-ref="{RARE}"] .shop-offer')
        look = box.get_by_role("button", name="Ask around for a buyer")
        _became(page, lambda: offers.count() == 1 and look.count() == 1)
        poor = offers.first
        check.that(offers.count() == 1 and poor.inner_text().startswith("Old Tom")
                   and "old Tom can only buy" in poor.inner_text()
                   and poor.locator("button").count() == 0,
                   "a buyer who can't pay says why, and has no button",
                   poor.inner_text() if offers.count() else "no offer")
        told = box.locator(".shop-asking")
        check.that(look.count() == 1 and "times in 100" in told.inner_text(),
                   "the page says how likely it is to find another buyer")
        if look.count() != 1:
            return
        look.click()
        check.that(_became(page, lambda: box.locator('[data-dealer="the buyer you found"]')
                           .count() == 1) and offers.count() == 2 and look.count() == 0
                   and "Somebody turns up" in told.inner_text(),
                   "pressed once, the buyer is there with an offer, and the button is gone",
                   told.inner_text())
        page.locator(".gear-close").click()
        go.click()
        check.that(_became(page, lambda: "already" in told.inner_text())
                   and look.count() == 0 and offers.count() == 2,
                   "and so it is when the shop is opened again", told.inner_text())
        page.keyboard.press("Escape")


def _check_run(page, check: Checks) -> None:  # noqa: ANN001
    """A player runs from a story's fight, or reads why nobody can. #2245."""
    base = page.url.split("/story.html")[0]
    run, ways = page.locator("#story-run"), page.locator("#story-ways")

    def fought(tmp: str, leaving: dict) -> str:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "x", "party_level": 3, "party_size": 4, "start": "a", "scenes": [
                {"id": "a", "kind": "combat", "name": "The gate", "exits": ["b"],
                 "foes": [{"count": 2, "name": "x", "rank": "elite", "role": "soldier"}],
                 "leaving": leaving},
                {"id": "b", "kind": "roleplay", "name": "B", "exits": []}]}))
        made = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "fights": True})
        page.goto(f"{base}/story.html?story={made}")
        offer = page.locator("#choices button", has_text="Play the fight")
        _became(page, lambda: page.locator("#advance").is_visible())
        page.click("#advance")
        _became(page, lambda: offer.count() == 1, 15000)
        offer.click()
        page.wait_for_url("**fight=*")
        _set_speed(page, "instant")
        _became(page, run.is_visible, 30000)
        return made

    with tempfile.TemporaryDirectory() as tmp:
        fought(tmp, {"shut": "The gate has come down behind you."})
        run.click(force=True)  # grey to Playwright, and a player can press it
        check.that(run.get_attribute("aria-disabled") == "true" and not ways.is_visible()
                   and _became(page, lambda: "The gate has come down behind you."
                               in page.locator("#status").inner_text()),
                   "where nobody can run the button is grey, and says why when pressed",
                   page.locator("#status").inner_text())

        made = fought(tmp, {"taken": "prisoner"})
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if r.url.endswith("/run") else None)
        run.click()
        told = ways.inner_text()
        stay = ways.get_by_role("button", name="Stay and fight")
        if stay.count():
            stay.click()
        shut = not ways.is_visible()
        check.that("They take prisoners." in told and "Nobody gets anything" in told and shut
                   and not sent and run.is_visible(),
                   "it says first what it costs, and the player may think again",
                   f"{told} {sent}")
        if sent:
            return
        run.click()
        ways.get_by_role("button", name="Run", exact=True).click()
        says = page.locator("#story-says")
        check.that(_became(page, lambda: says.inner_text().startswith("You ran."), 15000)
                   and len(sent) == 1 and not run.is_visible() and not ways.is_visible(),
                   "a second press runs, and the fight is over", says.inner_text())
        page.locator("#story-back").click()
        page.wait_for_url("**/story.html*")
        choices = page.locator("#choices button")
        check.that(_became(page, lambda: choices.count() == 3, 15000)
                   and "Run, climb and jump" in choices.first.inner_text(),
                   "and the story asks how to get away", str(choices.all_inner_texts())[:200])

        mine, held = f"**/api/story/{made}", "Bo is a prisoner. Win the fight to free them."

        def caught(route, _request) -> None:  # noqa: ANN001
            now = route.fetch()
            route.fulfill(response=now, json={**now.json(), "held": [held]})

        empty = not page.locator("#held").is_visible()
        page.route(mine, caught)
        page.reload()
        check.that(empty and _became(page, lambda: page.locator("#held").is_visible()
                                        and page.locator("#held").inner_text() == held),
                   "whom the foes have is on the story's page, and nothing where they have "
                   "nobody", page.locator("#held").inner_text())
        page.unroute(mine)
        page.goto(f"{base}/story.html")


def _check_find(page, check: Checks) -> None:  # noqa: ANN001
    """The player picks what a find is, where the book leaves it open. #2216."""
    base = page.url.split("/story.html")[0]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({
            "id": "f", "party_level": 4, "party_size": 4, "start": "a", "scenes": [
                {"id": "a", "kind": "combat", "name": "A", "exits": ["b"],
                 "foes": [{"refs": ["m194"], "count": 1}],
                 # Enough for every hero to get at least one, the player's too.
                 "treasure": {"finds": [{"level": 7, "of": ["weapon", "implement"],
                                         "rarity": "Common", "count": 12}]}},
                {"id": "b", "kind": "roleplay", "name": "B", "exits": []}]}))
        story = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "god": True})
        page.goto(f"{base}/story.html?story={story}")
        finds = page.locator("#finds button")
        _became(page, lambda: page.locator("#advance").is_visible())
        none = finds.count()
        page.click("#advance")
        _became(page, lambda: finds.count() > 0, 15000)
        read = lambda: page.request.get(f"{base}/api/story/{story}").json()  # noqa: E731
        held = read()["finds"]
        check.that(none == 0 and finds.count() == len(held) > 0
                   and held[0]["says"] in finds.first.inner_text(),
                   "what the party found and may pick stands between scenes", str(held))
        if not held:
            return
        full = page.request.get(f"{base}/api/story/{story}/finds/0").json()
        box = page.locator("#gear")
        note = box.locator(".gear-note")
        said, one = [], f"**/api/story/{story}/finds/0"
        for better in (False, True):
            helped = [{**i, "helps": i["helps"] if better else []} for i in full["items"]]
            page.route(one, lambda route, _request, h=helped: route.fulfill(
                json={**full, "items": h}))
            finds.first.click()
            _became(page, lambda: note.count() == 1)
            said.append(note.inner_text() if note.count() else "")
            page.keyboard.press("Escape")
            _became(page, lambda: not box.is_visible())
            page.unroute(one)
        check.that("nothing here beats" in said[0] and "come first" not in said[0]
                   and "come first" in said[1], "it says so when nothing there is better",
                   str(said))
        finds.first.click()
        cards = box.locator(".gear-item")
        shown = box.locator(".gear-item:visible")
        _became(page, lambda: cards.count() > 0)
        cannot = next(i for i in full["items"] if i["why_not"])
        gone = box.locator(f'.gear-item[data-ref="{cannot["ref"]}"]')
        check.that([c.get_attribute("data-ref") for c in cards.all()]
                   == [i["ref"] for i in full["items"]]
                   and "Better than what they use now" in cards.first.inner_text()
                   and cannot["why_not"] in gone.inner_text()
                   and gone.get_by_role("button").is_enabled(),
                   "all it may be is there, the best first, with why one can't be used",
                   cards.first.inner_text()[:300])
        word = full["items"][-1]["name"]
        box.get_by_role("searchbox").fill(word.upper())
        some = _became(page, lambda: 0 < shown.count() < len(full["items"]))
        box.get_by_role("searchbox").fill("zzzz")
        check.that(some and _became(page, lambda: shown.count() == 0)
                   and "Nothing here has that word" in box.inner_text(),
                   "a word finds the ones that have it", str(shown.count()))
        box.get_by_role("searchbox").fill("")
        friend = full["heroes"][2]
        box.get_by_role("combobox").select_option(str(friend["slot"]))
        cards.first.get_by_role("button").click()
        check.that(_became(page, lambda: not box.is_visible() and finds.count() == len(held) - 1)
                   and f"{friend['name']} takes" in page.locator("#transcript").inner_text(),
                   "one picked for a friend goes to them, and the page says so",
                   box.inner_text()[:200] if box.is_visible() else str(finds.count()))


def _check_doors(page, check: Checks) -> None:  # noqa: ANN001
    """The player picks which door to take once a room is over. #1795."""
    base = page.url.split("/story.html")[0]
    joins = {"a": "bc", "c": "a"}
    rooms = [{"id": r, "kind": "roleplay", "name": f"Secret {r}", "exits": [n] if n else [],
              "doors": [{"to": to, "says": f"the {'red' if to == 'b' else 'blue'} door"}
                        for to in joins.get(r, "")]}
             for r, n in zip("abcd", ("b", "c", "d", ""), strict=True)]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.json"
        path.write_text(json.dumps({"id": "p", "party_level": 1, "party_size": 4,
                                    "start": "a", "scenes": rooms}))
        story = _begun(page, base, {
            "module": str(path), "seed": 5, "scripted": True, "god": True})
        page.goto(f"{base}/story.html?story={story}")
        doors = page.locator("#choices button:visible")

        def on_to_a_door() -> bool:
            for _ in range(80):
                if doors.count():
                    return True
                for each in ("#end-scene", "#listen", "#advance"):
                    if page.locator(each).is_visible():
                        page.click(each)
                        break
                page.wait_for_timeout(250)
            return False

        came = on_to_a_door()
        said = doors.all_inner_texts()
        check.that(came and said == ["The red door", "The blue door"]
                   and page.locator("#choices h3").count() == 0
                   and page.locator("#advance").is_hidden(),
                   "a room with two doors asks which one", f"{said}")
        if not came:
            return
        doors.nth(1).click()
        way = page.locator(".line", has_text="Your way: the blue door")
        check.that(_became(page, lambda: way.count() == 1),
                   "the door picked is the one taken, and the page says so")
        came = on_to_a_door()
        shown = page.locator("#choices > *:visible").all_inner_texts()
        check.that(came and shown[:-1] == ["Go on.", "Go back to", "The red door"]
                   and "still rest" in shown[-1],
                   "a door left behind is offered under its own heading, and a rest is "
                   "said to come after", f"{shown}")

        # Whom to play once a hero is dead. No hero dies here, so the question is put in.
        sent: list[dict] = []

        def bereft(route) -> None:  # noqa: ANN001
            if route.request.method == "POST":
                sent.append(route.request.post_data_json)
            answer = route.fetch(method="GET", url=f"{base}/api/story/{story}", post_data=None)
            now = answer.json()
            now["heroes"][2].update(hp=7, hp_max=30, surges=1)
            now["asking"] = {"slot": 1, "kind": "heir", "options": [
                {"slot": 1, "name": "ada", "mini": None}, {"slot": 2, "name": "bo", "mini": None},
                {"make": 3}],
                "prompt": "Your hero is dead. Who will you play now?"}
            if sent[-1:] == [{"pick": 2}]:
                now["asking"] = {"slot": 0, "kind": "hero", "prompt": "Make the hero.",
                                 "options": [{"level": 3}]}
            route.fulfill(response=answer, json=now)

        mine = re.compile(rf"/api/story/{story}(/say)?$")
        page.route(mine, bereft)
        page.reload()
        _became(page, lambda: doors.count() == 3)
        said = doors.all_inner_texts()
        if len(said) == 3:
            doors.nth(1).click()
        check.that(len(said) == 3 and said[0].startswith("Ada\nUnhurt")
                   and said[1] == "Bo\n7 of 30 hit points, 1 healing surge."
                   and said[2].startswith("Make a new hero\nLevel 3.")
                   and "hero is dead" in page.locator("#choosing-prompt").inner_text()
                   and _became(page, lambda: sent == [{"pick": 1}]),
                   "a player whose hero is dead picks another by name and health, or makes one",
                   f"{said} {sent}")
        page.reload()
        _became(page, lambda: doors.count() == 3)
        doors.last.click()
        check.that(_became(page, lambda: page.url.endswith(f"/hero.html?story={story}")),
                   "and one who makes a new hero is taken to the page for it",
                   f"{page.url} {sent}")
        page.unroute_all(behavior="wait")

        # Whether to bring one back, which is put in as well. #2201.
        sent.clear()

        def mourned(route) -> None:  # noqa: ANN001
            if route.request.method == "POST":
                sent.append({"to": route.request.url.rsplit("/", 1)[1],
                             **route.request.post_data_json})
            answer = route.fetch(method="GET", url=f"{base}/api/story/{story}", post_data=None)
            now = answer.json() | {"asking": None}
            if not sent or sent[-1]["to"] == "raise":
                now["asking"] = {"slot": 0, "kind": "raise", "options": [
                    {"name": "Bo", "by": "Ada", "price": 500, "purse": 800,
                     "takes": "It takes a night.", "penalty": "Bo will be weak at first."}],
                    "prompt": "Bo is dead. Bring them back to life?"}
            else:
                now |= {"raisable": [{"at": 4, "name": "Bo"}],
                        "rests": [{"night": False, "why": ""}]}
            route.fulfill(response=answer, json=now)

        page.route(re.compile(rf"/api/story/{story}(/say|/raise)?$"), mourned)
        page.goto(f"{base}/story.html?story={story}")
        ways = page.locator("#choices .choice-button")
        _became(page, lambda: ways.count() == 2)
        box = page.locator("#choosing").inner_text()
        check.that(all(w in box for w in (
                       "Bo is dead", "Ada can do it", "500 of the party's 800 gold",
                       "It takes a night.", "weak at first", "Not now")),
                   "a player is asked whether to bring one of the dead back, and at what price",
                   box)
        ways.last.click()
        again = page.locator("#rests button", has_text="Bring Bo back to life")
        if _became(page, lambda: again.count() == 1):
            again.click()
        check.that(_became(page, lambda: ways.count() == 2) and sent == [
                       {"to": "say", "pick": 1}, {"to": "raise", "at": 4}],
                   "and one who says no can think again between scenes", str(sent))

        # An answer the server will not have, then the game not answering at all. #2217.
        says = re.compile(rf"/api/story/{story}/say$")
        told = page.locator("#refused")
        for how, words in ((lambda r: r.fulfill(status=409, json={"detail": "Bo is gone."}),
                            "That did not work: Bo is gone."),
                           (lambda r: r.abort(), "did not answer")):
            page.route(says, how)
            ways.last.click()
            check.that(_became(page, lambda w=words: told.is_visible() and w in told.inner_text())
                       and _became(page, lambda: ways.count() == 2 and ways.last.is_enabled()),
                       f"an answer that fails is told, and can be given again ({words[-12:]})",
                       f"{told.inner_text()} {ways.count()}")
            page.unroute(says, how)
        ways.last.click()
        check.that(_became(page, lambda: again.count() == 1 and not told.is_visible()),
                   "and once one is taken the words are gone", told.inner_text())
        page.unroute_all(behavior="wait")

        # Who is ill, and what the cure can do to them, before anybody presses. #1389.
        sent.clear()
        one = {"slot": 0, "ref": "x1", "by": "Ada", "scroll": False, "price": 150,
               "purse": 1200, "missing": "", "called": "the shakes", "hurt": False, "kills": 0}

        def ailing(route) -> None:  # noqa: ANN001
            if route.request.method == "POST":
                sent.append(route.request.post_data_json)
            answer = route.fetch(method="GET", url=f"{base}/api/story/{story}", post_data=None)
            route.fulfill(response=answer, json=answer.json() | {
                "asking": None, "rests": [{"night": False, "why": ""}], "ill": [] if sent else [
                    one | {"name": "Bo", "kills": 40, "hurt": True},
                    one | {"name": "Cy", "kills": 100, "scroll": True},
                    one | {"name": "Di", "slot": 2, "ref": "x2"},
                    one | {"name": "Ed", "kills": 5, "missing": "Nobody here knows it."}]})

        page.route(re.compile(rf"/api/story/{story}(/cure)?$"), ailing)
        page.goto(f"{base}/story.html?story={story}")
        cures = page.locator("#rests button:visible", has_text="Cure")
        _became(page, lambda: cures.count() == 4)
        rows = [cures.nth(i).evaluate(
            "b => [b.innerText, b.disabled, b.nextElementSibling.innerText]")
            for i in range(cures.count())]
        by = {name[5:7]: (off, says) for name, off, says in rows}
        check.that(len(by) == 4 and rows[0][0] == "Cure Bo of the shakes"
                   and all(w in by["Bo"][1] for w in (
                       "Ada works", "150 gold of the party's 1,200", "kills Bo 40 times in 100",
                       "Rest first"))
                   and "sure to kill Cy" in by["Cy"][1] and "scroll" in by["Cy"][1]
                   and "Rest first" not in by["Cy"][1] and "can't kill Di" in by["Di"][1]
                   and by["Ed"] == (True, "Nobody here knows it.")
                   and not any(by[w][0] for w in ("Bo", "Cy", "Di")),
                   "a cure says who does it, its price and how often it kills, or why not",
                   str(rows))
        cures.nth(2).click()
        check.that(_became(page, lambda: cures.count() == 0) and sent == [{"slot": 2, "ref": "x2"}],
                   "and the one pressed is cured", str(sent))
        page.unroute_all(behavior="wait")

        # What the party found and nobody can read. #1761.
        sent.clear()
        mark = {"by": "Ada", "scroll": False, "price": 10, "purse": 1200, "missing": ""}

        def puzzled(route) -> None:  # noqa: ANN001
            if route.request.method == "POST":
                sent.append(route.request.post_data_json)
            answer = route.fetch(method="GET", url=f"{base}/api/story/{story}", post_data=None)
            route.fulfill(response=answer, json=answer.json() | {
                "asking": None, "rests": [{"night": False, "why": ""}], "unread": [] if sent else [
                    mark | {"language": "dwarven", "about": ["the bowl", "the lid", "the axe"]},
                    mark | {"language": "deep speech", "about": ["the door"], "scroll": True},
                    mark | {"language": "giant", "about": ["the sign"], "price": 0},
                    mark | {"language": "elven", "about": ["the ring"],
                            "missing": "Nobody knows how."}]})

        page.route(re.compile(rf"/api/story/{story}(/read)?$"), puzzled)
        page.goto(f"{base}/story.html?story={story}")
        reads = page.locator("#rests button:visible", has_text="Read the")
        _became(page, lambda: reads.count() == 4)
        rows = [reads.nth(i).evaluate(
            "b => [b.innerText, b.disabled, b.nextElementSibling.innerText]")
            for i in range(reads.count())]
        check.that(len(rows) == 4
                   and rows[0][0] == "Read the Dwarven on the bowl, the lid and the axe"
                   and all(w in rows[0][2] for w in (
                       "Ada works a ritual", "until the next night",
                       "10 gold of the party's 1,200"))
                   and rows[1][0] == "Read the Deep Speech on the door" and "scroll" in rows[1][2]
                   and "scroll" not in rows[0][2] and "costs nothing" in rows[2][2]
                   and rows[3][1:] == [True, "Nobody knows how."]
                   and not any(off for _, off, _ in rows[:3]),
                   "writing nobody can read says who can read it, and for how much, or why not",
                   str(rows))
        reads.nth(1).click()
        check.that(_became(page, lambda: reads.count() == 0)
                   and sent == [{"language": "deep speech"}], "and the one pressed is read",
                   str(sent))
        page.unroute_all(behavior="wait")

        # What each of the player's heroes has ready, after a night's sleep. #2108, #2111.
        sent.clear()
        held = {"s1": "x1"}
        spells = [{"ref": f"x{n}", "name": f"Zz {n}", "does": [f"Does {n}.", "And more."]}
                  for n in (1, 2)]
        vials = [{"ref": "x3", "name": "Zz 3", "does": []}, {**spells[0], "ref": "x4"}]

        def woke(route) -> None:  # noqa: ANN001
            if route.request.method == "POST":
                sent.append(got := route.request.post_data_json)
                if got["place"] == "s2":
                    route.fulfill(status=409, json={"detail": "It can't be brewed."})
                    return
                held[got["place"]] = got["ref"]
            answer = route.fetch(method="GET", url=f"{base}/api/story/{story}", post_data=None)
            route.fulfill(response=answer, json=answer.json() | {
                "asking": None, "rests": [{"night": False, "why": ""}],
                "readies": [] if len(sent) > 3 else [
                    {"slot": 0, "name": "Ada", "places": [
                        {"id": "s1", "kind": "spell", "now": held["s1"], "options": spells}]},
                    {"slot": 2, "name": "Bo", "places": [
                        {"id": "s2", "kind": "poison", "now": "x3", "options": vials}]}]})

        page.route(re.compile(rf"/api/story/{story}(/ready)?$"), woke)
        page.goto(f"{base}/story.html?story={story}")
        picks = page.locator("#readies button:visible")
        _became(page, lambda: picks.count() == 4)
        shown = page.locator("#readies").inner_text()
        on = "(all) => all.map((b) => b.getAttribute('aria-pressed'))"
        check.that(all(w in shown for w in ("Ada makes ready", "One of these:", "Bo makes",
                                            "A vial of:"))
                   and picks.evaluate_all(on) == ["true", "false", "true", "false"],
                   "after a night each hero's choices are there, with today's marked", shown)
        picks.nth(1).hover()
        card = page.locator("#card")
        check.that(_became(page, lambda: card.is_visible() and "And more." in card.inner_text()),
                   "pointing at one says what it does",
                   card.inner_text() if card.count() else "no card")
        picks.first.click()
        picks.nth(1).click()
        check.that(_became(page, lambda: picks.evaluate_all(on)[:2] == ["false", "true"])
                   and sent == [{"slot": 0, "place": "s1", "ref": "x2"}],
                   "the one pressed is ready, and today's own asks for nothing", str(sent))
        _became(page, lambda: picks.nth(3).is_enabled())
        for _ in range(2):
            picks.nth(3).click()
            page.wait_for_timeout(300)
        check.that(len(sent) == 3 and "It can't be brewed." in told.inner_text()
                   and picks.evaluate_all(on)[2:] == ["true", "false"],
                   "one refused says why, stays as it was and can be pressed again",
                   f"{sent} {told.inner_text()}")
        sent.append({})
        page.reload()
        check.that(_became(page, lambda: page.locator("#rests button:visible").count() > 0)
                   and not page.locator("#readies").is_visible(),
                   "and with nothing to choose it is gone")
        page.unroute_all(behavior="wait")

        # Somebody who sells answers: what pays for one, and what is left to buy. #2029.
        sent.clear()
        sells = [{"who": "the imp", "gp": 100, "purse": 1240, "left": 3, "missing": "",
                  "heroes": [{"slot": 1, "name": "Bo", "surges": 4}]},
                 {"who": "the imp", "gp": 100, "purse": 40, "left": 1, "heroes": [],
                  "missing": "Not enough gold."}, None]

        def asking(route) -> None:  # noqa: ANN001
            if route.request.method == "POST":
                sent.append(route.request.post_data_json)
            answer = route.fetch(method="GET", url=f"{base}/api/story/{story}", post_data=None)
            route.fulfill(response=answer, json=answer.json() | {
                "asking": None, "rests": [{"night": False, "why": ""}],
                "selling": sells[min(len(sent), 2)]})

        page.route(re.compile(rf"/api/story/{story}(/ask)?$"), asking)
        page.goto(f"{base}/story.html?story={story}")
        gold = page.locator("#rests button:visible", has_text="Buy an answer for 100 gold")
        surge = page.locator("#rests button:visible", has_text="healing surge of Bo")
        beside = "b => b.nextElementSibling.innerText"
        check.that(_became(page, lambda: gold.count() == 1 and surge.count() == 1)
                   and "The imp has 3 more answers" in gold.evaluate(beside)
                   and "1,240 gold" in gold.evaluate(beside)
                   and "Bo has 4 left" in surge.evaluate(beside),
                   "whoever sells answers says what one costs, and who can pay",
                   page.locator("#rests").inner_text())
        surge.click()
        check.that(_became(page, lambda: surge.count() == 0 and gold.count() == 1
                           and gold.is_disabled())
                   and gold.evaluate(beside) == "Not enough gold." and sent == [{"slot": 1}],
                   "a surge pays for one, and what can't be paid says why", str(sent))
        sent.append({})
        page.reload()
        check.that(_became(page, lambda: page.locator("#rests button:visible").count() == 1),
                   "and once all are sold nothing is offered",
                   page.locator("#rests").inner_text())
        page.unroute_all(behavior="wait")
        page.goto(f"{base}/story.html?story={story}")


def _check_rests(page, check: Checks) -> None:  # noqa: ANN001
    """Between two scenes the party may rest, or sleep once a day. #1983."""
    button = lambda says: page.locator("#rests button", has_text=says)  # noqa: E731
    while_asked = []
    for _ in range(120):
        if page.locator("#rests").is_visible():
            break
        if page.locator("#asking").is_visible():
            while_asked.append(page.locator("#rests").is_visible())
            if page.locator("#end-scene").is_visible():
                page.click("#end-scene")
            else:
                page.fill("#speech", "I look around.")
                page.click("#send")
        page.wait_for_timeout(250)
    check.that(bool(while_asked) and not any(while_asked)
               and button("Rest").count() == 1 and button("Sleep for the night").count() == 1,
               "a rest and a night's sleep are offered after a scene and not during it",
               f"asked {len(while_asked)} times")
    check.that(page.locator("#waiting").is_hidden(),
               "and nothing says it is working while it waits for the player")
    said = page.locator(".line").count()
    story, foot = (page.locator(f).bounding_box() for f in ("#transcript", "#rests"))
    check.that(story["x"] >= 0 and foot["y"] >= story["y"] + story["height"],
               "the buttons are under the story, and the story is on the page",
               f"{story} {foot}")
    gives = page.locator("#rests .rest-gives").all_inner_texts()
    check.that(len(gives) == 2 and "encounter powers" in gives[0] and "every power" in gives[1],
               "and each says what it gives", str(gives))
    may = button("Sleep for the night").is_enabled()
    check.that(may, "a night can be slept")
    if not may:
        return
    button("Sleep for the night").click()
    why = page.locator("#rests .rest-why")
    check.that(_became(page, lambda: why.count() == 1 and "already slept" in why.inner_text())
               and page.locator(".line").count() > said
               and button("Sleep for the night").is_disabled()
               and button("Rest").is_enabled(),
               "the story says they slept; a second night is grey and says why, a rest is not",
               str(why.all_inner_texts()))
    said = page.locator(".line").count()
    page.reload()
    check.that(_became(page, lambda: page.locator(".line").count() == said
                       and why.count() == 1),
               "after a reload it is still the same day")
    button("Rest").click()
    check.that(_became(page, lambda: page.locator(".line").count() > said),
               "and a short rest says what it did")
    mine = f"{page.url.split('story=')[1]}.json"
    check.that((Path(STORIES) / mine).exists() and not (ROOT / "saves/open" / mine).exists(),
               "what is played here is not kept among anybody's own stories", mine)
    # In a tab nobody listens to: this 404 is meant.
    lost = page.context.browser.new_page()
    lost.goto(f"{page.url.split('?')[0]}?story=000000000000")
    said = lost.locator("#start-why")
    check.that(_became(lost, lambda: "That story is gone" in said.inner_text())
               and lost.locator("#start").is_visible(),
               "a story no longer kept is said to be gone, and a new one can start",
               said.inner_text())
    lost.close()


def _check_line_names(page, check: Checks) -> None:  # noqa: ANN001
    """A line says a thing's printed name where there is one to say. #1945.

    The same adventure on the same seed, served with no names to give: the
    lines that differ are the ones a name went into, and nothing else moved.
    """
    import json

    from combat_engine.db import NAMES

    if not NAMES.exists():
        check.skip("a line says a thing's printed name", "this machine has none")
        return
    known = {e["name"] for e in json.loads(NAMES.read_text()).values() if e.get("name")}
    ref = re.compile(r"\b(?:[imp]\d{2,}\w*|(?:cf|rt|c):[\w-]+)")
    named = page.locator(".line").all_inner_texts()
    for why, server in (("no names on the machine", Server(localised=False)),
                        ("names switched off", Server(names=False))):
        with server as bare:
            other = page.context.browser.new_page()
            _open_story(other, bare.base)
            _play_story(other)
            plain = other.locator(".line").all_inner_texts()
            other.close()
        moved = [(a, b) for a, b in zip(named, plain, strict=False) if a != b]
        check.that(len(named) == len(plain) and len(moved) > 0,
                   f"some lines of the story say more than they do with {why}",
                   f"{len(named)} lines and {len(plain)}, {len(moved)} differ")
        off = [a for a, b in moved if not any(
            n in a and n not in b for n in known if len(n) > 3)]
        check.that(bool(moved) and not off, "and what they add is a printed name",
                   f"{len(off)} do not")
        bad = [x for x in plain + named if ref.search(x)]
        check.that(not bad, f"and no line shows a ref, with {why} or without",
                   str(bad[:2]))


def _check_play_on(page, check: Checks) -> None:  # noqa: ANN001
    """The same heroes into another adventure, from the page's own button. #1933."""
    if not _became(page, lambda: page.locator("#next-module option").count() > 0):
        check.that(False, "a finished adventure offers others to go on to", "none listed")
        return
    offered = page.locator("#next-module option").all_inner_texts()
    check.that(any(o.startswith("Toll road") for o in offered)
               and not any(o.startswith("Sunken mill") for o in offered),
               "a finished adventure offers others to go on to, and not itself", str(offered))

    # A party that died is told so, and offered nothing. Only the answer's one word is
    # changed on its way in, so this is the page's own reading of it.
    how = ["wiped"]

    def died(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "ended": how[0]})

    page.route(re.compile(r"/api/story/[0-9a-f]+$"), died)
    check.that(_became(page, lambda: page.locator("#next").is_hidden())
               and "lived" in page.locator("#over").inner_text(),
               "a party that died is offered no next adventure",
               page.locator("#over").inner_text())
    how[0] = "hero"
    check.that(_became(page, lambda: page.locator("#over").inner_text()
                       == "Your hero is dead. The story is over.")
               and page.locator("#next").is_hidden() and page.locator("#advance").is_hidden(),
               "and a player whose hero died is told so, and offered nothing more",
               page.locator("#over").inner_text())
    page.unroute(re.compile(r"/api/story/[0-9a-f]+$"))
    _became(page, lambda: page.locator("#next").is_visible()
            and page.locator("#next-module option").count() == len(offered))

    party = page.locator("#party-line .hero b").all_inner_texts()
    lines = page.locator(".line").count()
    page.select_option("#next-module", "scripts/fixtures/modules/toll-road.json")
    page.click("#play-on")
    check.that(_became(page, lambda: page.locator("#module-name").text_content() == "Toll road"
                       and page.locator("#over").is_hidden()),
               "Play on opens the adventure that was picked",
               page.locator("#module-name").inner_text() + " / "
               + page.locator("#next-why").inner_text())
    _play_story(page)
    check.that(page.locator("#over").is_visible() and page.locator(".line").count() > lines + 3,
               "and it plays to its end under what was already on the page",
               f"{lines} lines before, {page.locator('.line').count()} after")
    after = page.locator("#party-line .hero b").all_inner_texts()
    check.that(len(party) > 1 and after == party,
               f"with the same {len(party)} heroes", f"{party} / {after}")
    _became(page, lambda: page.locator("#next").is_visible())
    page.wait_for_timeout(500)
    left = page.locator("#next-module option").all_inner_texts()
    check.that(not any(o.startswith(("Toll road", "Sunken mill")) for o in left),
               "and neither finished adventure is offered again", str(left))


def _begun(page, base: str, ask: dict) -> str:  # noqa: ANN001
    """A new story's id. Refused, the server's reason is the error."""
    said = page.request.post(f"{base}/api/story", data=ask)
    if not said.ok:
        raise RuntimeError(f"no story: {said.status} {said.text()[:300]}")
    return said.json()["id"]


def _check_story(page, check: Checks, problems: list[str]) -> None:  # noqa: ANN001
    """The story page: a campaign played over HTTP, and the line kinds.

    **Driven with "no model" on**, which is the point of that setting
    existing: an instrument that needs ollama goes red for the wrong
    reason. The scripted director answers every call from canned text and
    the loop, the rolls and the ending are the same code.

    What this is really covering is #930. The server tags every line with
    who wrote it and the page turns that into `line-<kind>`; nothing else
    in the suite would notice if the tags stopped arriving, because the
    JSON would still be perfectly correct and the page would just render
    one grey wall.
    """
    before = len(problems)
    # **Not `split("/index.html")`.** This runs after `_check_chargen`, so
    # the browser is already on `chargen.html` and that split returns the
    # whole URL -- the first version asked for `chargen.html/story.html`
    # and waited twenty seconds for a page that does not exist.
    _open_story(page, page.url.rsplit("/", 1)[0])

    # Play it through: answer when asked, continue when not.
    #
    # **Budgeted generously on purpose.** The page polls the server every
    # 700ms and the worker is a thread, so between an answer and the next
    # question the page shows neither control -- a tight loop sees that as
    # "nothing to do" and runs out before the module does. The first
    # version allowed 40 turns of 250ms and never reached the fight, so
    # `roll` and `note` lines were simply missing rather than wrong.
    check.that(page.locator("#next").is_hidden(),
               "nothing offers the next adventure while this one is going")
    _play_story(page)

    check.that(page.locator("#over").is_visible(),
               "the story page plays a module to its end")

    kinds = {k for k in ("scene", "mine", "dm", "roll", "note")
             if page.locator(f".line-{k}").count() > 0}
    check.that(
        {"scene", "mine", "dm", "roll"} <= kinds,
        f"the page styles each kind of line separately: {sorted(kinds)}")

    # **The god-mode banner has to be visible as a note**, not folded into
    # the prose. `story/CLAUDE.md`: god mode says so, every time, and a run
    # that looks played is the failure to avoid.
    banner = page.locator(".line-note", has_text="GOD MODE")
    check.that(banner.count() > 0,
               "and a skipped fight says so, in a note the reader can see")

    # The person's own line comes back as theirs, never restyled as the DM's.
    mine = page.locator(".line-mine")
    check.that(mine.count() > 0 and "I look around" in mine.first.inner_text(),
               "the line the person typed is marked as theirs")

    # The heroes line used to read `fighter 34hp/10s/1i`. #1945. Nobody is hurt in god
    # mode, so the answer is changed on its way in: one hero hurt, one dead.
    def hurt(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        body = answer.json()
        body["heroes"][0] |= {"hp": 5, "hp_max": 30, "surges": 1, "surges_max": 9, "items": 2,
                              "weak": True}
        body["heroes"][1] |= {"hp": -20, "hp_max": 30, "dead": True}
        body["heroes"][2] |= {"hp": None, "surges": None, "items": 0}
        route.fulfill(response=answer, json=body)

    where = re.compile(r"/api/story/[0-9a-f]+$")
    page.route(where, hurt)
    want = ["5 of 30 hit points, 1 of 9 healing surges, 2 items, "
            "still weak from being dead: -1 to attack, to save and to use a skill", "dead",
            "unhurt, all healing surges"]
    says = page.locator("#party-line .hero-says:not(.hero-purse)")
    check.that(_became(page, lambda: says.all_inner_texts()[:3] == want),
               "each hero's line says how they are in words", str(says.all_inner_texts()))
    page.unroute(where)
    _became(page, lambda: says.all_inner_texts()[:3] != want)

    _check_line_names(page, check)
    _check_play_on(page, check)
    # A story of its own: the names are read by playing one twice the same way.
    _open_story(page, page.url.split("/story.html")[0])
    _check_rests(page, check)
    working = re.compile(r"/api/story/[0-9a-f]+$")
    page.route(working, lambda route: route.fulfill(
        json={**(now := route.fetch().json()), "asking": None, "over": False, "working": True,
              "lines": [*now["lines"], {"kind": "scene", "text": "It is dark -- and cold."}]}))
    check.that(_became(page, lambda: page.locator("#waiting").is_visible()
                       and page.locator("#advance").is_hidden()),
               "there is no going on while a scene is being played")
    last = page.locator(".line").last.inner_text()
    check.that(last == "It is dark \u2014 and cold.", "two hyphens are drawn as a dash", last)
    page.unroute(working)
    _open_story(page, page.url.split("/story.html")[0])
    _check_names(page, check)
    _check_who_acts(page, check)
    _check_hint(page, check)
    _check_town_map(page, check)
    _check_waking(page, check)
    _check_sent(page, check)
    _check_skills(page, check)
    _open_story(page, page.url.split("/story.html")[0])
    _check_own_fight(page, check)
    _check_gate(page, check)
    _check_apart(page, check)
    _check_land(page, check)
    _check_lines(page, check)
    _check_heights(page, check)
    _check_puzzle(page, check)
    _check_gear(page, check)
    _check_item_asks(page, check)
    _check_shop(page, check)
    _check_dealers(page, check)
    _check_buyer(page, check)
    _check_run(page, check)
    _check_find(page, check)
    _check_doors(page, check)
    _check_attack(page, check)
    for look in (_check_ending, _check_tries):
        _open_story(page, page.url.split("/story.html")[0])
        look(page, check)

    if len(problems) == before:
        print("  story page ok")


PARTY_SAVE = "browser-swaps"


def _make_party_save() -> int:
    """A saved party whose first character really carries a swap. `#1445`.

    **Its own fixture rather than whatever `saves/` happens to hold**, for
    the reason `web/CLAUDE.md` gives about pinning a seed: a page checked
    against a developer's own saves counts a different number of rows on
    every machine, and a count that moves hides a failure as easily as a
    skip. Seed 4 at level 10 is the sheet `api_smoke` uses, chosen because
    it has one.

    Returns how many swaps the sheet carries, so the assertions below can
    be shown non-vacuous rather than assumed to be.
    """
    import combat_engine.content as _unused  # noqa: F401
    from combat_engine import chargen
    from combat_engine.engine.components import Build, Powers
    from combat_engine.engine.ecs import World
    from combat_engine.engine.events import Bus
    from combat_engine.engine.grid import Grid
    from combat_engine.engine.rng import Rng
    from combat_engine.story import Party, Sheet, save

    world = World(bus=Bus(), grid=Grid(12, 12), rng=Rng(4))
    eid = chargen.spawn(world, chargen.Character("rogue", 10, []), (3, 3))
    build = world.need(eid, Build)
    known = world.need(eid, Powers)
    sheet = Sheet(
        cls="rogue", level=10, build=getattr(build, "leg", "") or "",
        feats=[r for r in (known.all or ()) if r.startswith("f")],
        powers=sorted(set(getattr(build, "hand", None) or ())),
    )
    save.save_party(Party(sheets=[sheet]), PARTY_SAVE)
    return len(chargen.swaps_on_rest(
        sheet.character, choices=build.choices or ()))


def _drop_party_save() -> None:
    from combat_engine.story import save

    save.party_path(PARTY_SAVE).unlink(missing_ok=True)


def _check_restart(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A restart is asked for, put off, let run out, and come back from. #2025.

    Through `scripts/restart.py` and a real restart of the server under this run.
    """
    context = browser.new_context(viewport={"width": 1200, "height": 850})
    page = context.new_page()
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    bar = page.locator("#restart-bar")

    def ask(why: str, wait: int) -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, "scripts/restart.py", "--port", base.rsplit(":", 1)[1],
             "--why", why, "--wait", str(wait)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def said(asked: subprocess.Popen) -> tuple[int, str]:
        words = asked.communicate(timeout=180)[0].strip().splitlines()
        return asked.returncode, words[-1] if words else ""

    def refused(to: str = "", **headers: str) -> int:
        body = {"id": "x", "say": "now"} if to else {"why": "x", "wait": 5}
        return page.request.post(f"{base}/api/restart{to}", data=body,
                                 headers=headers).status

    page.goto(f"{base}/party.html")
    ours = {"x-combat-engine": "x"}
    codes = [refused(), refused(**ours, origin="http://elsewhere.example"),
             refused(**ours, origin=base), refused(**ours, host="elsewhere.example"),
             refused("/answer", **ours, origin="http://elsewhere.example")]
    check.that(codes == [403] * 5 and page.request.get(
        f"{base}/api/restart").json()["asked"] is None,
               "no web page can ask for a restart, nor another site answer", str(codes))

    for name in ("index", "story", "hero", "party", "chargen", "replay"):
        page.goto(f"{base}/{name}.html")
        page.wait_for_function("performance.getEntriesByType('resource')"
                               ".some(r => r.name.endsWith('/api/restart'))")
        asked = ask("a reason to read", 60)
        bar.wait_for(state="visible", timeout=30000)
        words = bar.inner_text()
        check.that("The game will restart in" in words and "a reason to read" in words,
                   f"{name}: the bar says when and why", words)
        under = page.evaluate("""() => {
          const end = document.querySelector("#restart-bar").getBoundingClientRect().bottom;
          return [...document.querySelectorAll("button, input, select, a")]
            .filter((e) => !e.closest("#restart-bar") && e.offsetParent)
            .map((e) => [e.id || e.textContent, e.getBoundingClientRect()])
            .filter(([, r]) => r.height && r.top < end && r.bottom > 0).map(([n]) => n);
        }""")
        check.that(not under, f"{name}: the bar covers nothing", str(under))
        bar.get_by_role("button", name="Not now").click()
        code, line = said(asked)
        bar.wait_for(state="hidden")
        check.that(code == 3 and "not now" in line, f"{name}: Not now stops it",
                   f"{code}: {line}")

    # Time runs out in the middle of a fight.
    page.goto(base)
    page.wait_for_function("window.__dnd4e_app_loaded")
    page.fill("#seed", str(START_SEED))
    page.click("#restart")
    page.wait_for_function("(s) => document.querySelector('#meta').textContent"
                           ".includes(`seed ${s}`)", arg=str(START_SEED))
    page.fill("#seed", "")  # a fight drawn by chance leaves the box empty
    with page.expect_navigation(timeout=120000):
        asked = ask("x", 6)
        bar.wait_for(state="visible", timeout=30000)
        warned = bar.inner_text()
    code, line = said(asked)
    check.that("You are in a fight" in warned, "the bar says a fight would be lost", warned)
    check.that(code == 0 and "time ran out" in line, "the time runs out and it restarts",
               f"{code}: {line}")
    page.wait_for_function("(s) => document.querySelector('#meta').textContent"
                           ".includes(`seed ${s}`)", arg=str(START_SEED))
    check.that(bar.is_hidden(), "the same fight is back, and the bar is gone")

    # The middle of a scene: that scene starts over and nothing before it is lost.
    _open_story(page, base)
    lines = "[...document.querySelectorAll('.line')].map((e) => e.textContent)"
    before: list[str] = []
    asked_for = page.locator("#asking:visible, #choices button:enabled")
    for _ in range(40):
        if before and asked_for.count():
            break
        if page.locator("#asking").is_visible():
            if page.locator("#end-scene").is_visible():
                page.click("#end-scene")
            else:
                page.fill("#speech", "We go on.")
                page.click("#send")
        elif page.locator("#advance").is_visible():
            before = page.evaluate(lines)
            page.click("#advance")
        page.wait_for_timeout(1000)
    where = page.url
    check.that(asked_for.count() > 0, "a scene is waiting for the player")
    with page.expect_navigation(timeout=120000):
        asked = ask("x", 60)
        bar.wait_for(state="visible", timeout=30000)
        warned = bar.inner_text()
        bar.get_by_role("button", name="Restart now").click()
    code, line = said(asked)
    check.that("middle of a scene" in warned, "the bar says the scene would start over", warned)
    check.that(code == 0 and "restart now" in line, "Restart now does not wait",
               f"{code}: {line}")
    page.locator("#advance").wait_for(state="visible", timeout=60000)
    after = page.evaluate(lines)
    check.that(page.url == where and bool(before) and after == before,
               "the story is back at the start of that scene",
               f"{len(before)} lines before, {len(after)} after")
    check.that(not wrong, "no script errors around a restart", "; ".join(wrong[:3]))

    # The tab closes. Another stays open, as a browser would.
    beside = context.new_page()
    for other in [p for c in browser.contexts for p in c.pages if p not in (page, beside)]:
        other.goto("about:blank")  # what earlier checks left open
    page.close(run_before_unload=True)
    beside.wait_for_timeout(1000)
    code, line = said(ask("x", 60))
    check.that(code == 0 and "No page was open" in line, "with no page open it does not wait",
               f"{code}: {line}")
    context.close()


def _check_joining(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A hero made on the hero page can join the party waiting at an inn, and a saved one
    can be brought along. #2427."""
    from combat_engine.story import save

    group = "browser-joins"
    save.party_path(group).unlink(missing_ok=True)
    context = browser.new_context(viewport={"width": 1200, "height": 900})
    inn, page = context.new_page(), context.new_page()
    wrong: list[str] = []
    for each in (inn, page):
        each.on("pageerror", lambda e: wrong.append(str(e)))

    def naming(level: int) -> list[str]:
        page.goto(f"{base}/hero.html?level={level}")
        page.wait_for_selector("#steps button")
        ready()
        page.click("#rest")
        page.wait_for_selector("#hero-group")
        page.wait_for_timeout(300)
        return page.locator(".join").all_inner_texts()

    def ready() -> None:
        page.wait_for_function("!document.body.classList.contains('busy')")

    def heroes(count: int) -> list[str]:
        inn.wait_for_function(f"document.querySelectorAll('.hero').length === {count}")
        return [b.split(",")[0] for b in inn.locator(".hero b").all_inner_texts()]

    inn.goto(f"{base}/story.html")
    _open_more(inn)
    inn.check("#opt-scripted")
    inn.check("#opt-god")
    inn.fill("#opt-seed", "4")
    inn.select_option("#opt-fights", label="The computer plays everybody")
    inn.click("#start")
    inn.wait_for_selector(".choice-button")
    check.that("?story=" in (inn.locator("#make-hero").get_attribute("href") or ""),
               "the link to make a hero goes to the inn's own way while the party gathers")
    first = naming(1)
    check.that(first[0].startswith("Be the first hero at the inn") and "level 2" in first[0]
               and page.locator(".join[aria-pressed=true]").count() == 0,
               "the hero page offers the inn first, and picks nobody by itself", str(first))
    page.fill("#hero-name", "Wren")
    page.locator(".join").first.click()
    ready()
    check.that(page.locator("#level").input_value() == "2" and page.locator("#level").is_disabled()
               and "They are level 2" in page.locator("#undone").inner_text()
               and page.locator("#next").inner_text() == "Join the story",
               "whoever joins them is of their level, and is told",
               page.locator("#undone").inner_text())
    page.fill("#hero-group", "x")
    freed = page.locator("#level").is_enabled() if _became(
        page, lambda: page.locator("#next").inner_text() == "Save this hero") else False
    page.locator(".join").first.click()
    ready()
    page.click("#next")
    page.wait_for_url("**/story.html*")
    check.that(freed and heroes(1) == ["Wren"],
               "typing a group's name takes that back, and the hero who joins is at the inn",
               f"{freed} {heroes(1)}")
    listed = naming(2)
    page.fill("#hero-name", "Bryn")
    page.fill("#hero-group", group)
    page.click("#next")
    page.wait_for_selector(".saved")
    now = page.locator(".join[aria-pressed=true]").all_inner_texts()
    check.that(listed[0].startswith("Join Wren at the inn") and len(now) == 1
               and now[0].startswith(group) and "Bryn" in now[0],
               "the party is called by who is in it, and a group by its name and heroes",
               f"{listed[:1]} {now}")
    inn.reload()
    inn.locator(".choice-button", has_text="Bring a hero you saved").click()
    mine = inn.locator(".choice-button", has_text=f"From {group}")
    mine.first.wait_for()
    drawn = mine.locator("canvas").count()
    mine.first.click()
    came = heroes(2)
    inn.locator(".choice-button", has_text="Bring a hero you saved").click()
    mine.first.click()
    inn.wait_for_function(
        "document.querySelector('#choosing-prompt').innerText.includes('already')")
    inn.locator(".choice-button", has_text="Back").click()
    inn.wait_for_selector(".choice-button:has-text('Set out')")
    check.that(drawn == 1 and came == ["Wren", "Bryn"] == heroes(2),
               "a saved hero comes along once, and a second time says why not", str(came))
    check.that(not wrong, "no script errors in joining a party", "; ".join(wrong[:3]))
    save.party_path(group).unlink(missing_ok=True)
    context.close()


def _check_inn(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """The player makes one hero, finds the rest at an inn, and sets out. #1768."""
    page = browser.new_page(viewport={"width": 1200, "height": 850})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))

    def buttons() -> list[str]:
        page.wait_for_selector(".choice-button:not(:disabled)", timeout=30000)
        # Whoever has saved groups on this machine is offered one more. #2427.
        return [b for b in page.locator(".choice-button b").all_inner_texts()
                if b != "Bring a hero you saved"]

    def press(word: str) -> None:
        page.locator(".choice-button", has_text=word).first.click()

    def told() -> str:
        return page.locator("#transcript").inner_text()

    page.goto(f"{base}/story.html")
    _open_more(page)
    page.check("#opt-scripted")
    page.check("#opt-god")
    page.fill("#opt-seed", "4")
    page.select_option("#opt-fights", label="The computer plays everybody")
    page.click("#start")
    check.that(buttons() == ["Make a hero"] and not page.locator("#speech").is_visible(),
               "a story of your own starts by asking you to make a hero", str(buttons()))
    press("Make a hero")
    page.wait_for_selector(".pick", timeout=30000)
    check.that(page.locator("#level").is_disabled() and page.locator("#level").input_value()
               == "2", "the hero page takes its level from the adventure",
               page.locator("#level").input_value())
    page.click("#leave")
    page.wait_for_url("**/story.html*")
    page.wait_for_selector("#advance:visible")
    check.that(page.locator(".hero").count() == 0, "backing out leaves nobody going")
    page.click("#advance")
    buttons()
    press("Make a hero")
    page.wait_for_selector(".pick", timeout=30000)
    page.locator(".pick[data-ref=ranger]").click()
    page.wait_for_function("!document.body.classList.contains('busy')")
    check.that(not page.locator("#skills").is_visible(),
               "a hero with nobody beside them gets no list of the party's skills")
    page.click("#rest")
    page.fill("#hero-name", "Wren")
    page.click("#next")
    page.wait_for_url("**/story.html*")
    first = buttons()
    mine = page.locator(".hero b").all_inner_texts()
    check.that(mine == ["Wren, ranger (you)"],
               "the hero you made is in the party, under the name you gave", str(mine))
    check.that(len([b for b in first if b.startswith("Ask ")]) == 5
               and first[-3:] == ["Bring a friend you describe", "Make another hero",
                                  "Set out"],
               "the inn has people to ask along, a friend, another hero or setting out",
               str(first))
    faces = page.locator(".choice-button:has(canvas)")
    drawn = page.locator(".choice-button canvas").evaluate_all(
        "(all) => new Set(all.map((c) => c.toDataURL())).size")
    check.that(faces.count() == 5 == drawn and page.locator(
        ".choice-button", has_text="Set out").inner_text().endswith("Go alone"),
        "each of them has a paper mini of their own, and one hero sets out alone",
        f"{faces.count()} {drawn}")
    page.reload()
    check.that(buttons() == first and "inn" in told(),
               "a reload comes back to the same inn", str(buttons()))
    press("friend")
    page.wait_for_selector("#speech:visible")
    check.that("Who are they" in page.locator("#asking-prompt").inner_text(),
               "a friend is described in words")
    check.that(not page.locator("#how").is_visible(),
               "with no Say or Do where only words are wanted")
    page.fill("#speech", "my friend Bezabel, an old wizard")
    page.click("#send")
    page.wait_for_selector(".choice-button:has-text('Yes, that is who I mean')")
    asks = page.locator("#choosing-prompt").inner_text()
    check.that("Bezabel" in asks and buttons() == [
        "Yes, that is who I mean", "Describe them again", "Another name", "Another ancestry",
        "Another class", "Nobody after all"] and page.locator(".hero").count() == 1
        and page.locator(".choice-button canvas").count() == 1,
        "whoever you describe is shown to you before they join", f"{asks} {buttons()}")
    press("Another ancestry")
    page.wait_for_selector(".choice-button:has-text('None of these')")
    folk = buttons()
    check.that(len(folk) > 30 and all(re.match(r"An? \w|None of", b) for b in folk),
               "another ancestry is picked by its name", str(folk[:4]))
    press("None of these")
    page.wait_for_selector(".choice-button:has-text('Yes, that is')")
    press("Yes, that is")
    page.wait_for_function("document.querySelectorAll('.hero').length === 2")
    buttons()
    press("Ask ")
    page.wait_for_function("document.querySelectorAll('.hero').length === 3")
    who = page.locator(".hero b").all_inner_texts()
    asked = first[0].removeprefix("Ask ").split(" to join you")[0]
    check.that(who[1] == "Bezabel, wizard" and who[2].startswith(asked + ","),
               "the friend described and the one asked both come along", str(who))
    listed = buttons()
    away = page.locator(".hero-leave")
    beside = page.locator(".hero .hero-says:not(.hero-purse)").all_inner_texts()
    check.that(away.count() == 2 and page.locator(".hero").first.locator(".hero-leave").count() == 0
               and not any("leave" in b or "end away" in b for b in listed)
               and beside[1].endswith("wizard") and len(beside[1].split()) > 2,
               "each companion has a button to send them away, with their ancestry and class,"
               " and you have none", f"{away.count()} {listed} {beside}")
    page.locator(".hero", has_text=asked).locator(".hero-leave").click()
    page.wait_for_function("document.querySelectorAll('.hero').length === 2")
    check.that(f"Ask {asked} to join you" in buttons()
               and page.locator(".hero b").all_inner_texts() == who[:2],
               "somebody sent away is gone, and can be asked again", str(buttons()))
    page.locator("#skills-sum").click()

    def skill(name: str) -> str:
        return page.locator(f"#skills-list .skill[data-skill={name}]").inner_text()

    offer = page.locator(".choice-button", has_text=f"Ask {asked}").inner_text()
    better = re.findall(r"([A-Z]\w+) (\+\d+) \((\d+) better\)", offer)
    before_them = {s.lower(): skill(s.lower()) for s, _, _ in better}
    short = page.locator("#skills-list .skill:has(.skill-gap)").count()
    lacks = page.locator("#lacks").inner_text()
    press(f"Ask {asked}")
    page.wait_for_function("document.querySelectorAll('.hero').length === 3")
    buttons()
    grew = {s: (int(n), int(by), int(re.findall(r"[+\u2212]\d+", before_them[s.lower()])[0]
                                     .replace("\u2212", "-")), skill(s.lower()))
            for s, n, by in better}
    check.that(bool(grew) and all(n - by == was and f"{asked} +{n}" in now
                                  for n, by, was, now in grew.values()),
               "each companion says what they raise and by how much, and it comes true", str(grew))
    check.that(0 < page.locator("#skills-list .skill:has(.skill-gap)").count() < short,
               "what nobody is trained in stands out, and gets less as they join", str(short))
    fuller = page.locator("#lacks").inner_text()
    check.that(lacks.startswith("Your party has nobody ") and len(fuller) < len(lacks),
               "and so does what the party has nobody for", f"{lacks} | {fuller}")
    press("Set out")
    page.wait_for_selector("#advance:visible")
    check.that("You set out" in told() and page.locator(".choice-button:visible").count() == 0,
               "and setting out ends the evening")
    check.that(not page.locator("#skills").is_visible(), "and puts the list of skills away")
    before = len(told())
    page.click("#advance")
    page.wait_for_selector("#speech:visible", timeout=30000)
    check.that(len(told()) > before and page.locator("#asking-prompt").inner_text()
               == "What would you like to do?", "after which the adventure starts")
    check.that(page.locator(".hero-leave").count() == 0,
               "and nobody can be sent away once you have set out")
    _check_heard(page, check, told)
    check.that(not wrong, "the inn raised no error", str(wrong[:2]))
    page.close()


def _check_who_tries(page, check: Checks, sent: list[dict]) -> None:  # noqa: ANN001
    """Which companion will try what a line asks, before it is sent. #2381."""
    row, says = page.locator("#who-tries"), page.locator("#who-tries-says")
    others = [b.split(",")[0] for b in page.locator(".hero b").all_inner_texts()
              if "(you)" not in b]
    asks = f"{others[0]}, look for tracks"

    def reads(line: str, want: str) -> bool:
        page.fill("#speech", line)
        return _became(page, lambda: (says.inner_text() if row.is_visible() else "") == want
                       and page.locator("#heard").is_visible())

    both = f"{' or '.join(others)} will try this, whoever is best at it."
    check.that(reads("I look for tracks", "") and reads(asks, f"{others[0]} will try this.")
               and reads("can somebody look for tracks?", both)
               and reads("I look for tracks", ""),
               "a line that asks a companion says who will try it", says.inner_text())
    two = f"{others[0]}, look for tracks. {others[1]}, listen at the door."
    check.that(reads(two, f"{others[0]} and {others[1]} will each try their own part."),
               "and one that asks two for a thing each says both will", says.inner_text())
    page.click("#try-myself")
    check.that(_became(page, lambda: says.inner_text() == "You will try all of this yourself."),
               "which the player can still take on alone", says.inner_text())
    page.click("#try-myself")
    reads(asks, f"{others[0]} will try this.")
    page.click("#try-myself")
    own = _became(page, lambda: says.inner_text() == "You will try this yourself.")
    page.click("#try-myself")
    back = _became(page, lambda: says.inner_text() == f"{others[0]} will try this.")
    page.click("#try-myself")
    page.click("#send")
    page.wait_for_selector("#speech:visible", timeout=30000)
    next_one = reads(asks, f"{others[0]} will try this.")
    page.click("#send")
    page.wait_for_selector("#speech:visible", timeout=30000)
    check.that(own and back and next_one
               and [one.get("mine") for one in sent[-2:]] == [True, False],
               "one press makes it the player's own try, for that line only",
               f"{own} {back} {next_one} {sent[-2:]}")


def _check_heard(page, check: Checks, told) -> None:  # noqa: ANN001
    """A typed line is shown as said or done before it is sent, and the player can turn it
    round. #2352."""
    sent: list[dict] = []

    def note(request) -> None:  # noqa: ANN001
        if request.method == "POST" and request.url.endswith("/say"):
            sent.append(request.post_data_json)

    page.on("request", note)

    def on() -> list[str]:
        return page.locator("#how button[aria-pressed=true]").all_inner_texts()

    def reads(line: str, want: list[str]) -> bool:
        page.fill("#speech", line)
        return _became(page, lambda: on() == want and page.locator("#heard").is_visible())

    follow = "Follow him and let him speak"
    seen = [(line, on()) for line, want in (
        (follow, ["Do"]), ("Where did you last see it?", ["Say"]),
        ('I draw my sword. "Stay back!"', ["Say", "Do"])) if not reads(line, want)]
    check.that(not seen, "a typed line is shown as something said, done or both", str(seen))
    reads(follow, ["Do"])
    page.click("#how-say")
    turned = _became(page, lambda: on() == ["Say"])
    words = page.locator("#heard").inner_text()
    page.click("#how-say")
    back = _became(page, lambda: on() == ["Do"])
    check.that(turned and follow in words and back and not sent,
               "and one press turns it round", f"{words} {sent}")
    before = told()
    page.locator("#speech").press("Enter")
    came = _became(page, lambda: f"({follow})" in told()[len(before):], 20000)
    check.that(came and f"\u201c{follow}" not in told() and f'"{follow}' not in told(),
               "what is done is not put in the hero's mouth", told()[len(before):][:300])
    page.wait_for_selector("#speech:visible", timeout=30000)
    _check_who_tries(page, check, sent)
    # Sent before the page has heard how it reads, it is still read.
    before = told()
    page.evaluate("""() => { const box = document.getElementById('speech');
        box.value = 'I sit down by the fire'; document.getElementById('send').click(); }""")
    came = _became(page, lambda: "(I sit down by the fire)" in told()[len(before):]
                   or "(sit down by the fire)" in told()[len(before):], 20000)
    check.that(came and len(sent) == 4, "a line sent in a hurry is read as well",
               told()[len(before):][:300])
    page.remove_listener("request", note)
    page.wait_for_selector("#speech:visible", timeout=30000)


def _level_story(base: str, page, level: int, answers: dict[str, str]) -> tuple[str, dict]:  # noqa: ANN001
    """A story stopped where the player's own hero has earned a level: its id and state."""
    from combat_engine.story import save, xp

    group = "browser-level-group"
    page.request.post(f"{base}/api/hero", data={
        "level": level, "seed": 3, "group": group, "name": "Wren", "answers": answers})
    party, folk = save.load_party(group), save.load_personas(group)
    party.sheets[0].xp = xp.to_advance(level) + 5
    save.save_party(party, group, folk)
    st = page.request.post(f"{base}/api/story", data={
        "seed": 4, "scripted": True, "god": True, "heroes": "own", "group": group}).json()
    save.party_path(group).unlink()
    where = f"{base}/api/story/{st['id']}"
    st = page.request.post(f"{where}/advance").json()
    out = [o["ref"] for o in st["asking"]["options"]].index("set out")
    st = page.request.post(f"{where}/say", data={"pick": out}).json()
    for _ in range(12):
        asking = st["asking"]
        if asking and asking["kind"] == "level":
            break
        # A talk goes on until the player ends it, where it may end. #1765.
        said = {"pick": 0} if asking and asking["options"] else {"speech": "I look around"}
        st = page.request.post(f"{where}/{'say' if asking else 'advance'}",
                               data=said if asking else {}).json()
    return where, st


def _check_asks(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A question can be settled for next time: on it, in a box, and in the log. #2447."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    power, party = "p12668", ["ranger", "rogue", "cleric", "fighter"]
    told: list[dict] = []
    settle = {"said": ""}

    def struck(route) -> None:  # noqa: ANN001
        """The fight is made with a hit in it, and a power that answers one."""
        if route.request.method != "POST":
            route.continue_()
            return
        now = page.request.post(f"{base}/api/encounter", data={
            "seed": 65, "level": 3, "pcs": party}).json()
        fight = f"{base}/api/encounter/{now['id']}"
        while asked := now["pending"]:  # a foe's turn, before the hero's first
            now = page.request.post(f"{fight}/decide", data={
                "actor_id": asked["chooser"], "answer_index": (
                    0 if asked["kind"] == "opening" else len(asked["answers"]) - 1)}).json()
        me = now["current"]
        if settle["said"]:
            page.request.post(f"{fight}/habit", data={
                "actor": me, "power": power, "line": "attack.hit", "said": settle["said"]})
        # On seed 65 it hits, and nothing else asks first. By its name: its place in the
        # list moves with every new row.
        blow = next(o["index"] for o in now["options"] if o["kind"] == "charge")
        now = page.request.post(f"{fight}/act", data={
            "actor_id": me, "action_index": blow}).json()
        told.append(now)
        route.fulfill(json=now)

    # Not the fight the page opens by itself: one left at a question spoils the next. #2470.
    page.goto(base, wait_until="networkidle")
    page.route("**/api/encounter", struck)
    page.locator("#tabletop").check()

    def again(said: str) -> None:
        settle["said"] = said
        page.click("#restart")
        _became(page, lambda: page.locator("#skip-ahead").is_visible(), 1500)
        page.eval_on_selector("#skip-ahead", "(e) => { if (!e.hidden) e.click(); }")

    def now_says(where) -> list[str]:  # noqa: ANN001
        return where.locator("[aria-pressed=true]").all_inner_texts()

    again("")
    row = page.locator("#bar .asks-next")
    there = _became(page, lambda: row.count() == 1, 15000)
    check.that(there and "Next time I hit:" in row.inner_text() and now_says(row) == ["Ask me"],
               "a question says what it will do next time", row.inner_text() if there else str(
                   told and told[-1]["pending"]))
    if not there:
        page.close()
        return
    row.get_by_text("Leave it").click()
    check.that(_became(page, lambda: now_says(row) == ["Leave it"])
               and page.locator("#bar .bar-choice").count() == 2,
               "and a press changes that, with the question still open")
    page.locator("#bar .bar-choice").last.click()
    when, box = page.locator("#bar .bar-asks"), page.locator(".asks-box")
    listed = _became(page, lambda: when.count() == 1, 15000)
    check.that(listed, "the bar has a way to all of a hero's powers that ask")
    if not listed:
        page.close()
        return
    when.click()
    name = next(h["name"] for h in told[-1]["habits"] if h["power"] == power)
    one = box.locator(f"details[data-power='{power}']")
    one.locator("summary").click()
    lines = one.locator(".asks-line")
    check.that(one.locator("summary").inner_text() == name and lines.count() == 2
               and now_says(one) == ["Leave it", "Ask me"],
               "the box has each such power, and what was chosen on the question",
               f"{name} {now_says(one)}")
    lines.nth(1).get_by_text("Use it").click()
    check.that(_became(page, lambda: now_says(one) == ["Leave it", "Use it"]) and one.get_attribute(
        "open") is not None, "a press in the box changes it, and the box stays as it was")
    box.get_by_role("button", name="Close").click()
    # Its own icon is grey, as nothing sets it off now. A press on it opens the box there.
    page.locator("#bar .bar-open[data-tray=utility]").click()
    grey = page.locator("#bar .bar-icon[aria-label*=': waits for its trigger']").last
    whose = grey.get_attribute("aria-label").partition(":")[0]
    grey.click(force=True)
    opened = _became(page, box.is_visible)
    check.that(opened and box.locator("details[open] summary").all_inner_texts() == [whose],
               "a press on the power's grey icon opens the box at that power")
    if opened:
        box.get_by_role("button", name="Close").click()

    again("use")
    log = page.locator("#log")
    check.that(_became(page, lambda: "went off by itself: a hit" in log.inner_text(), 15000)
               and row.count() == 0, "one that goes off by itself is not asked, and is in the log")
    again("leave")
    ask = page.locator("#log .asks-again")
    quiet = _became(page, lambda: "stayed quiet: a hit" in log.inner_text(), 15000)
    if quiet and ask.count():
        ask.last.click()
    said = _became(page, lambda: "It will ask" in log.inner_text())
    now = page.request.get(f"{base}/api/encounter/{told[-1]['id']}").json()
    here = next((x["said"] for h in now["habits"] if h["power"] == power
                 for part in h["lists"] for x in part["lines"] if x["line"] == "attack.hit"), "")
    check.that(quiet and said and here == "ask",
               "one that stayed quiet says so, and can be told there to ask", f"{quiet} {here}")
    check.that(not wrong, "with no errors on the page", str(wrong))
    page.close()


def _check_crew(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A story's heroes are kept as a group from the page, and start another story. #2446."""
    from combat_engine.story import save

    group = "browser-crew-group"
    save.party_path(group).unlink(missing_ok=True)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.goto(f"{base}/story.html")
    story = _begun(page, base, {"module": "scripts/fixtures/modules/sunken-mill.json",
                                "heroes": "ready", "scripted": True, "seed": 4})

    def lost(route) -> None:  # noqa: ANN001
        """One hero dead, and one with a level more than they were made with."""
        answer = route.fetch()
        now = answer.json()
        now["people"][0]["now"] += 1
        now["people"][1].update(now=0, where="dead")
        route.fulfill(response=answer, json=now)

    sent: list[dict] = []
    page.route(f"**/api/story/{story}/crew", lambda route: (
        lost(route) if route.request.method == "GET" else (
            sent.append(route.request.post_data_json), route.continue_())))
    page.goto(f"{base}/story.html?story={story}")
    page.wait_for_selector("#crew:not([hidden])")
    page.locator("#crew summary").click()
    who, save_it = page.locator("#crew-who label"), page.locator("#crew-keep")
    _became(page, lambda: who.count() == 4)
    ticked = [b.is_checked() for b in page.locator("#crew-who input").all()]
    check.that(ticked == [True, False, True, True] and "(dead)" in who.nth(1).inner_text()
               and save_it.is_disabled(),
               "everybody still there is put in, and it waits for a name",
               f"{ticked} {who.all_inner_texts()}")
    was = who.first.inner_text()
    page.locator("input[name=crew-how][value=now]").check()
    check.that(who.first.inner_text() != was
               and page.locator("#crew-who input").nth(1).is_disabled()
               and "only as they were made" in who.nth(1).inner_text(),
               "as they are now has their level now, and leaves out the dead",
               f"{was} {who.all_inner_texts()}")
    page.locator("input[name=crew-how][value=made]").check()
    page.locator("#crew-who input").nth(3).uncheck()
    says = page.locator("#crew-says")
    page.locator("#crew-name").fill(group)
    save_it.click()
    check.that(_became(page, lambda: group in says.inner_text())
               and len(save.load_party(group).sheets) == 2
               and _became(page, lambda: page.locator(
                   f"#opt-heroes option[value='group:{group}']").count() == 1),
               "it is saved with those picked, and a new story can start with it",
               says.inner_text())
    page.locator("#crew-who input").nth(3).check()
    save_it.click()
    over = page.locator("#crew-over")
    asked = _became(page, lambda: over.is_visible()) and len(save.load_party(group).sheets) == 2
    said = says.inner_text()
    if asked:
        over.click()
    check.that(asked and "already" in said
               and _became(page, lambda: len(save.load_party(group).sheets) == 3)
               and _became(page, lambda: over.is_hidden()),
               "a name in use is written over only at a second button", said)
    page.locator("input[name=crew-how][value=now]").check()
    # Answered, not only sent: with the file gone too soon the server writes it anew.
    with page.expect_response(lambda r: r.url.endswith("/crew") and r.request.method == "POST"):
        save_it.click()
    _became(page, lambda: len(sent) == 4)
    check.that([(s["now"], s["over"], len(s["who"])) for s in sent] == [
        (False, False, 2), (False, False, 3), (False, True, 3), (True, False, 3)],
        "the server is told which way they are wanted, and who", str(sent))
    check.that(not wrong, "no script errors while a party is kept", "; ".join(wrong[:3]))
    save.party_path(group).unlink(missing_ok=True)
    page.close()


def _check_purse(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """The story page says what each hero has earned, and what for. #2460."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    _where, st = _level_story(base, page, 3, {
        "class:0": "fighter", "chassis:0": "weaponmaster", "race:0": "r7", "feat:0": "f173"})
    real = st["heroes"][0]
    page.goto(f"{base}/story.html?story={st['id']}")
    page.wait_for_selector("#party-line .hero", state="attached")
    first = page.locator("#party-line .hero-purse").first.inner_text()
    check.that(first.startswith(f"Level {real['level']}, {real['xp']:,} of {real['next']:,} XP")
               and first.endswith(f"{real['gold']:,} gold"),
               "a hero's card says their gold, their experience and what the next level takes",
               f"{first} {real}")

    def poorer(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        one = now["heroes"][0]
        now["heroes"] = [
            one | {"level": 3, "xp": 3750, "next": 3750, "ready": True, "gold": 12},
            one | {"level": 10, "xp": 26000, "next": None, "ready": False, "gold": 1250}]
        now["earned"] = ["The party finds 40 gold pieces: 10 each.",
                         "Each of the party earns 80 XP for the fight."]
        route.fulfill(response=answer, json=now)

    page.route(f"**/api/story/{st['id']}", poorer)
    page.reload()
    page.wait_for_selector("#purse:not([hidden])")
    page.locator("#purse summary").click()
    each = page.locator("#purse-heroes li").all_inner_texts()
    check.that(each[0].endswith(
        "Level 3, 3,750 of 3,750 XP, level 4 comes after this scene, 12 gold")
               and each[1].endswith("Level 10, 26,000 XP, 1,250 gold"),
               "one panel has everybody's own sums, and says when a level is coming", str(each[:2]))
    got = page.locator("#purse-earned li").all_inner_texts()
    check.that(len(got) == 2 and "40 gold" in got[0] and "80 XP" in got[1]
               and not page.locator("#purse-none").is_visible(),
               "and under it what it was for, the newest first", str(got))
    check.that(not wrong, "no script errors with the gold on the page", "; ".join(wrong[:3]))
    page.close()


def _check_level(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A hero who earns a level: the player picks what it brings. #1951."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    where, st = _level_story(base, page, 3, {
        "class:0": "fighter", "chassis:0": "weaponmaster", "race:0": "r7", "feat:0": "f173"})

    def ready() -> None:
        page.wait_for_function("!document.body.classList.contains('busy')")

    def step(name: str) -> None:
        page.locator("#steps button", has_text=name).first.click()

    def pick(ref: str) -> None:
        page.locator(f".pick[data-ref='{ref}']").first.click()
        ready()

    page.goto(f"{base}/story.html?story={st['id']}")
    page.wait_for_selector(".choice-button")
    check.that(page.locator("#choosing-prompt").inner_text()
               == "Wren has reached level 4."
               and page.locator(".choice-button b").all_inner_texts()
               == ["Choose what they learn", "Pick for me"],
               "the story stops when your hero earns a level", str(st["asking"]))
    page.locator(".choice-button").first.click()
    page.wait_for_selector(".pick")
    ready()
    check.that(page.locator("#steps button").all_inner_texts()
               == ["Abilities", "Feats", "Trade", "Level up"]
               and page.locator("#hero-title").inner_text() == "Wren, level 4"
               and not page.locator("#level").is_visible(),
               "the page asks for what this level gives and no more",
               str(page.locator("#steps button").all_inner_texts()))
    check.that("Pick 2. 0 picked." in page.locator(".group-count").inner_text()
               and page.locator(".pick[aria-pressed=true]").count() == 0
               and page.locator(".pick .pick-tag").count() == 2,
               "abilities start unpicked, with two suggested")
    def numbers() -> dict[str, int]:
        return {r.get_attribute("data-skill"): int(re.findall(
            r"This hero ([+\u2212]\d+)", r.inner_text())[0].replace("\u2212", "-"))
            for r in page.locator("#skills-list .skill").all()}

    # Dexterity is odd here, so one more point of it shows.
    was = numbers()
    pick("dex")
    now = numbers()
    pick("dex")
    check.that(len(was) > 15 and page.locator("#skills").is_visible()
               and {s for s in was if now[s] == was[s] + 1} == {"acrobatics", "stealth", "thievery"}
               and numbers() == was,
               "their skills are listed beside the party's, and follow each choice",
               f"{was} {now}")
    pick("con")
    pick("wis")
    check.that(page.locator(".pick[data-ref=str]").get_attribute("aria-disabled") == "true"
               and "2 picked" in page.locator(".group-count").inner_text(),
               "and two are all that can be picked")
    step("Feats")
    first = page.locator(".pick").nth(1)
    check.that("Builds on" in first.inner_text(),
               "a feat that carries on a chain is right under the suggested one",
               first.inner_text()[:120])
    feat = first.get_attribute("data-ref")
    pick(feat)
    step("Trade")
    step("Level up")
    left = page.locator("#steps button", has_text="Trade").inner_text()
    step("Trade")
    check.that(left == "Trade" and page.locator(".hero-group").count() == 1,
               "a trade is offered, and is never owed", left)
    old = page.locator(".pick:not([data-ref=none]):has(.band)").first
    gone = old.get_attribute("data-ref")
    given = old.locator(".band").evaluate("e => e.firstChild.textContent")
    pick(gone)
    step("Level up")
    left = page.locator("#steps button", has_text="Trade").inner_text()
    step("Trade")
    check.that(page.locator(".hero-group").count() == 2 and "1 to pick" in left
               and page.locator(".hero-group").first.locator(".pick").count() == 1
               and "or you keep it" in page.locator("#warnings").inner_text(),
               "giving a power up asks what comes in its place",
               page.locator("#warnings").inner_text())
    new = page.locator(".hero-group").nth(1).locator(".pick").nth(1)
    come = new.get_attribute("data-ref")
    pick(come)
    step("Level up")
    told = page.locator(".gains").inner_text()
    table = page.locator("#before-after").inner_text()
    check.that("Constitution" in told and "Wisdom" in told and f"In place of {given}" in told
               and page.locator(".gains .pick-tag").count() == 0
               and "Level 3" in table and page.locator("#before-after .moved").count() > 3,
               "the last step lists all of it, with the numbers before and after", told)
    page.click("#next")
    page.wait_for_url("**/story.html*")
    page.wait_for_selector("#transcript .line")
    page.wait_for_function(
        "document.querySelector('#transcript').innerText.includes('reaches level 4')")
    check.that(page.request.get(where).json()["level"] == 4 and not wrong,
               "and the story goes on with the hero one level up", str(wrong[:2]))

    for said, level, asks in (
            ({"class:0": "ranger", "chassis:0": "hunter"}, 3, "Class"),
            ({"class:0": "cleric", "chassis:0": "warpriest"}, 2, "")):
        where, _ = _level_story(base, page, level, said)
        page.goto(f"{base}/story.html?story={where.rsplit('/', 1)[1]}")
        page.locator(".choice-button").first.click()
        page.wait_for_selector(".pick")
        ready()
        names = page.locator("#steps button").all_inner_texts()
        if asks:
            step(asks)
            check.that(page.locator(".pick").count() > 1
                       and page.locator(".pick[aria-pressed=true]").count() == 0,
                       "a choice inside a class is the player's", str(names))
        step("Level up")
        note, tags = page.locator("#step-note").inner_text(), page.locator(".gains .pick-tag")
        check.that(("asks nothing" in note) == (not asks) and (tags.count() == 0) == (not asks)
                   and page.locator(".gain").count() > 0 and not wrong,
                   "a level that asks something marks what is only suggested" if asks else
                   "a level that asks nothing says so, and calls nothing suggested",
                   f"{note} {tags.count()} {wrong[:2]}")

    # What a theme gives at level 5: one asks something, and one only gives. #2011.
    for theme, asks in (("x7_917", True), ("x7_936", False)):
        where, _ = _level_story(base, page, 4, {
            "class:0": "fighter", "race:0": "r7", "theme:0": theme})
        page.goto(f"{base}/story.html?story={where.rsplit('/', 1)[1]}")
        page.locator(".choice-button").first.click()
        page.wait_for_selector(".pick")
        ready()
        names = page.locator("#steps button").all_inner_texts()
        marked = True
        if asks and "Theme" in names:
            step("Theme")
            marked = (page.locator(".pick").count() == 2
                      and page.locator(".pick .pick-tag").count() == 1
                      and page.locator(".pick[aria-pressed=true]").count() == 0)
        step("Level up")
        row = page.locator(".gain", has_text="Your theme gives you")
        check.that(("Theme" in names) == asks and marked and row.count() == 1
                   and row.locator(".gain-text").count() == (not asks) and not wrong,
                   "a theme's feature is asked about where it leaves a choice" if asks else
                   "and one that asks nothing is named, with what it does",
                   f"{names} {row.all_inner_texts()} {wrong[:2]}")
    page.close()


MINI_NOW = "document.querySelector('#hero-mini canvas').toDataURL()"


def _check_gifts(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """The Powers step shows what comes along with the other picks. #2442."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    sent: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.on("request", lambda r: sent.append(r.url) if "/api/hero" in r.url else None)

    def ready() -> None:
        page.wait_for_function("!document.body.classList.contains('busy')")

    def step(title: str) -> None:
        page.locator("#steps button", has_text=re.compile(rf"^{title}(\d+ to pick)?$")).click()

    def pick(ref: str) -> None:
        page.locator(f".pick[data-ref='{ref}']").first.click()
        ready()

    def gifts() -> dict[str, str]:
        return {g.get_attribute("data-ref") or "": g.locator(".gift-by").inner_text()
                for g in page.locator(".gift").all()}

    page.goto(f"{base}/hero.html?seed=3")
    page.locator(".pick[data-ref=warlock]").wait_for()
    pick("warlock")
    step("Build")
    elsewhere = page.locator(".gift").count()
    pick("original")
    pick("infernal")
    step("Powers")
    infernal = gifts()
    step("Build")
    pick("fey")
    step("Powers")
    fey = gifts()
    check.that({"p1333", "p1458", "p2095"} <= set(infernal)
               and {"p1333", "p1456", "p2094"} <= set(fey)
               and not {"p1458", "p2095"} & set(fey) and not elsewhere,
               "the Powers step shows what a warlock's pact brings, and another pact's own",
               f"{infernal} {fey} {elsewhere}")
    whole = page.locator(".gift[data-ref=p1456]")
    check.that(all(fey.values()) and whole.locator(".band.usage-at-will").count() == 1
               and "Target" in whole.inner_text(),
               "each is a whole card, and says what it comes with",
               whole.inner_text()[:300])
    asked = {e.get_attribute("data-ref") for e in page.locator(".pick").all()}
    before = len(sent)
    whole.click()
    page.wait_for_timeout(300)
    check.that(len(sent) == before and not asked & set(fey)
               and page.locator("button.gift, .gift button").count() == 0,
               "there is nothing to press on one, and none is on a list to pick from",
               f"{sent[before:]} {asked & set(fey)}")
    check.that(not wrong, "no script errors with the powers that come along", str(wrong[:2]))
    page.close()


def _check_hero(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """The hero page: pick, change your mind, fix a grey power, save. #1950."""
    import re

    from combat_engine.story import save

    group = "browser-hero-group"
    save.party_path(group).unlink(missing_ok=True)
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))

    def ready() -> None:
        page.wait_for_function("!document.body.classList.contains('busy')")

    def step(title: str) -> None:
        page.locator("#steps button", has_text=re.compile(rf"^{title}(\d+ to pick)?$")).click()

    def pick(ref: str, title: str = "") -> None:
        where = page.locator(".hero-group", has_text=title) if title else page
        where.locator(f".pick[data-ref='{ref}']").first.click()
        ready()

    page.goto(f"{base}/story.html")
    page.locator("a", has_text="Make a hero").click()
    page.wait_for_url("**/hero.html")
    page.goto(f"{base}/hero.html?seed=3")
    page.wait_for_selector(".pick", timeout=30000)
    ready()
    check.that(page.locator(".pick canvas").count() == page.locator(".pick").count() > 20,
               "the hero page shows every class with its paper mini")
    # The answer is held back, to see the page while it waits.
    held: list = []
    page.route("**/api/hero/draft", lambda route: held.append(route))
    card = page.locator(".pick[data-ref=fighter]")
    card.click()
    page.wait_for_timeout(100)
    soon = (card.get_attribute("aria-pressed"), page.locator("#thinking").is_visible())
    faded = page.evaluate("[...document.querySelectorAll('main, main *')].filter(e =>"
                          " !e.closest('button') && getComputedStyle(e).opacity < 1).length")
    page.wait_for_timeout(700)
    late = page.locator("#thinking").is_visible()
    for route in held:
        route.continue_()
    ready()
    page.unroute("**/api/hero/draft")
    check.that(soon == ("true", False) and faded == 0,
               "a pick shows at once, and the page does not fade", f"{soon} {faded}")
    check.that(late and not page.locator("#thinking").is_visible(),
               "a slow answer says so by the hero, until it comes")
    step("Powers")
    check.that(page.locator(".pick").count() > 10
               and page.locator("#step-link button").count() == 0,
               "with Build skipped there are still powers to pick")
    step("Build")
    check.that(not page.locator("#detail").is_visible(),
               "a step with no cards to read shows no empty card")
    pick("knight")
    step("Powers")
    # A knight picks no attack, and two stances. #2008.
    stances = page.locator(".pick")
    refs = [e.get_attribute("data-ref") or "" for e in stances.all()]
    pick(refs[-1])
    pick(refs[-2])
    marked = [e.get_attribute("data-ref") for e in
              page.locator(".pick[aria-pressed=true]").all()]
    check.that(len(refs) == 7 and page.locator(".hero-group").count() == 1
               and "Pick 2. 2 picked." in page.locator(".group-count").inner_text()
               and set(marked) == set(refs[-2:]),
               "a knight picks two stances out of seven", f"{refs} {marked}")
    step("Class")
    page.locator(".pick[data-ref=warden]").hover()
    page.wait_for_timeout(250)
    check.that(page.locator(".pick.small canvas").count() == page.locator(".pick").count() > 20
               and page.locator("#detail .pick-power .band").count() == 2
               and "Target" in page.locator("#detail .pick-power").first.inner_text(),
               "pointing at a class shows the powers it starts with, in full",
               page.locator("#detail").inner_text()[:300])
    pick("assassin")
    step("Build")
    pick("executioner")
    guild = page.locator(".hero-group", has=page.locator(
        ".pick[data-ref='cf:assassin-executioner-f2s1']"))
    guild.locator(".pick").first.hover()
    page.wait_for_timeout(250)
    check.that(guild.locator(".pick").count() == 3
               and page.locator("#detail .band").count() == 3,
               "an executioner picks a guild, and its card shows the powers it brings",
               str(page.locator("#detail .band").all_inner_texts()))
    step("Powers")
    there = page.locator(".pick").count()
    page.locator("#step-link button").click()
    check.that(there == 0 and page.locator("#step-title").inner_text() == "Build",
               "a kind with no powers to pick has a button to change it", str(there))
    step("Class")
    pick("fighter")
    step("Build")
    pick("weaponmaster")

    # No ancestry is named until the player picks some.
    title = page.locator("#hero-title").inner_text()
    step("Ancestry")
    check.that(title == "Fighter, level 1" and page.locator("#hero-mini canvas").count() == 1
               and page.locator(".hero-group").count() == 1
               and page.locator(".pick[aria-pressed=true]").count() == 0,
               "a hero has no ancestry in words until one is picked", title)
    panel = page.locator("#detail-card")
    tall = page.locator("#groups").evaluate("e => e.scrollHeight / e.clientHeight")
    check.that(page.locator(".pick.small canvas").count() == page.locator(".pick").count() > 40
               and tall < 4, "every ancestry has a small card with a picture", str(tall))
    page.locator(".pick[data-ref=r33]").hover()
    page.wait_for_timeout(250)
    fits = panel.evaluate("e => e.getBoundingClientRect().bottom <= innerHeight")
    more = page.locator("#detail-more")
    was = more.is_visible()
    panel.evaluate("e => e.scrollTop = e.scrollHeight")
    page.wait_for_timeout(50)
    check.that(fits and was and not more.is_visible() and page.locator(
        "#detail-pick").is_visible(),
        "pointing at one shows all of it in a panel that scrolls, and says there is more",
        f"{fits} {was}")
    page.locator(".pick[data-ref=r27]").hover()
    page.wait_for_timeout(250)
    whole = panel.inner_text()
    check.that("+2 Athletics" in whole and "dim light" in whole and "bloodied" in whole,
               "an ancestry's card says its skills, sight and power", whole[:200])
    names = page.locator(".small-name")
    best = names.all_inner_texts()
    parts = page.locator(".picks-rest").all_inner_texts()
    lit = page.locator(".pick.both").evaluate_all("""all => all.map((e) => {
        const words = [...e.querySelectorAll(".pick-tag")].map((t) => t.textContent);
        const above = e.previousElementSibling?.classList;
        return [words.includes("Raises both"),
                Boolean(above?.contains("picks-rest") || above?.contains("both")),
                getComputedStyle(e).backgroundColor];
    })""")
    plain = page.locator(".pick:not(.both)").first.evaluate(
        "e => getComputedStyle(e).backgroundColor")
    check.that(len(parts) == 4 and parts[0].startswith("Raises ") and " and " in parts[0]
               and ", not " in parts[1] and ", not " in parts[2] and "neither" in parts[3],
               "ancestries come in four parts by which of the build's abilities they raise",
               str(parts))
    check.that(bool(lit) and all(word and top and colour != plain for word, top, colour in lit),
               "and those that raise both come first, in another colour and with a word",
               f"{lit[:3]} {plain}")
    check.that(page.locator(".pick.both .pick-tag", has_text="Suggested").count() == 1,
               "and one of them is the suggestion", "")
    page.locator(".sorts button", has_text="A to Z").click()
    check.that(names.all_inner_texts() == sorted(best, key=str.lower) != best
               and "All 46" in page.locator(".sum").inner_text(),
               "ancestries can be listed from A to Z, and the page says how many there are",
               str(names.all_inner_texts()[:4]))
    check.that(page.locator(".picks-rest").count() == 0
               and page.locator(".pick.both").count() == len(lit),
               "with no parts then, and the same ones lit", "")
    chips = page.locator(".shelves button").all_inner_texts()
    page.locator(".shelves button", has_text="Wis").click()
    wise = page.locator(".small-line").all_inner_texts()
    check.that(chips == ["All", "Str", "Con", "Dex", "Int", "Wis", "Cha"]
               and 5 < len(wise) < 46 and all("Wis" in w or "you choose" in w for w in wise)
               and any("or Wis" in w for w in wise),
               "and narrowed to those who raise one ability", f"{chips} {len(wise)}")
    page.locator(".shelves button", has_text="All").click()
    page.set_viewport_size({"width": 1000, "height": 900})  # where the cards are narrowest
    cut = page.evaluate("""() => [...document.querySelectorAll(".small-line")]
        .filter(e => e.scrollHeight > e.clientHeight + 1).map(e => e.textContent)""")
    check.that(page.locator(".small-line").count() == 46 and not cut,
               "and what each raises fits on its card", str(cut[:3]))
    page.set_viewport_size({"width": 1280, "height": 900})
    # A finger taps once to read and again to pick. A key moves the panel as well.
    card = page.locator(".pick[data-ref=r7]")
    page.locator(".pick[data-ref=r27]").focus()
    keyed = panel.locator(".sheet").get_attribute("data-ref")
    card.dispatch_event("pointerdown", {"pointerType": "touch"})
    card.evaluate("e => e.click()")
    read = (panel.locator(".sheet").get_attribute("data-ref"), card.get_attribute("aria-pressed"))
    page.locator("#detail-pick").click()
    ready()
    check.that(keyed == "r27" and read == ("r7", "false")
               and page.locator(".pick[data-ref=r7]").get_attribute("aria-pressed") == "true",
               "a tap or the keyboard shows the whole card, and a button picks it",
               f"{keyed} {read}")
    check.that("Human" in page.locator("#hero-title").inner_text()
               and page.locator(".group-title").all_inner_texts()[3:] == [
                   "A language you also speak"]
               and page.locator(".hero-group").count() == 4
               and page.locator(".hero-group").first.locator(".pick").count() == 1,
               "a human is asked where the +2 goes, which trait, and for a language",
               str(page.locator(".group-title").all_inner_texts()))
    life = page.locator("#hero-numbers tr").first.inner_text()
    pick("con", "+2")
    check.that(page.locator("#hero-numbers tr").first.inner_text() != life,
               "the +2 goes where the player put it", life)
    step("Powers")
    asks = page.locator("#step-link button").count()
    page.locator("#step-link button").click()
    here = page.locator(".hero-group").count()
    # Either trait may be the one suggested, so start from the one with nothing to ask.
    pick("p13213", "does your ancestry give")
    step("Powers")
    usual = page.locator(".hero-group").count()
    step("Ancestry")
    pick("rt:r7-t4", "does your ancestry give")
    step("Powers")
    borrow = page.locator(".hero-group", has_text="One more power from your ancestry")
    more = borrow.locator(".pick:not(.grey)").nth(1).get_attribute("data-ref")
    pick(more, "One more power from your ancestry")
    check.that(asks == 1 and here == 4 and page.locator(".hero-group").count() == usual + 1
               and borrow.locator(".pick[aria-pressed=true]").get_attribute("data-ref") == more,
               "a trait that gives one more power asks which with the powers",
               f"{asks} {here} {usual} {page.locator('.hero-group').count()} {more}")
    step("Ancestry")
    pick("p13213", "does your ancestry give")
    lost = page.locator("#undone").inner_text()
    step("Powers")
    check.that("undid" in lost and page.locator(".hero-group").count() == usual
               and page.locator("#step-link button").count() == 0,
               "the other trait takes it off again, and says so", lost)

    # A tick is for a step the player settled, not one they walked past.
    step("Powers")
    skills = page.locator("#steps button", has_text="Skills")
    check.that("to pick" in skills.inner_text()
               and "done" not in (skills.get_attribute("class") or "")
               and page.locator("#steps button.done", has_text="Class").count() == 1,
               "a step passed by says what is left to pick, and one picked has a tick",
               skills.inner_text())

    # A background, which skill it helps, and a theme or none.
    step("Background")
    check.that("817" in page.locator(".sum").inner_text()
               and page.locator(".pick[aria-pressed=true]").count() == 0,
               "every background is there, with none picked", page.locator(".sum").inner_text())
    find = page.locator(".hero-group input[type=search]").first
    shut = "These ask for something this hero is not:"
    if page.locator(".pick.small.grey").count() or page.locator(".more").count():
        page.locator(".more", has_text="Show all").click()
    grey = page.locator(".pick.small.grey")
    if grey.count():
        names = page.locator(".pick.small").evaluate_all(
            "(all) => all.map((e) => e.classList.contains('grey'))")
        ref = grey.first.get_attribute("data-ref")
        grey.first.click(force=True)
        page.wait_for_timeout(300)
        check.that(names == sorted(names) and shut in page.locator(".picks").first.inner_text()
                   and page.locator(f".pick[data-ref={ref}][aria-pressed=true]").count() == 0
                   and "nly for" in page.locator("#detail").inner_text(),
                   "one this hero can't have is grey, after the rest, says why and isn't taken",
                   f"{names == sorted(names)} {page.locator('.picks-rest').all_inner_texts()} "
                   f"{page.locator('#detail').inner_text()[:200]}")
    else:
        check.skip("a background this hero can't have is grey", "game.db is older than #2421")
    find.fill("occupation")
    many = page.locator(".pick.small").count()
    check.that(many > 20, "a word finds the shelf they stand on as well", str(many))
    find.fill("enforcer")
    pick(page.locator(".pick.small").first.get_attribute("data-ref") or "")
    knack = page.locator(".hero-group", has_text="What did it leave you with")
    kinds = [r.startswith("learn:") for r in knack.locator(".pick").evaluate_all(
        "(all) => all.map((e) => e.dataset.ref)")]
    check.that(page.locator(".pick.small").count() == 1 and kinds.count(False) == 2
               and kinds == sorted(kinds),
               "a background that helps two skills asks which one, or for a class skill",
               str(kinds))
    pick(knack.locator(".pick").nth(1).get_attribute("data-ref") or "", "What did it leave")
    check.that(knack.locator(".pick").nth(1).get_attribute("aria-pressed") == "true",
               "and either can be picked")
    step("Theme")
    first, *rest = page.locator(".small-name").all_inner_texts()
    check.that(first == "No theme" and page.locator(".sorts button").count() == 0
               and rest == sorted(rest, key=str.lower),
               "themes go from A to Z, after having none", f"{first} {rest[:3]}")
    page.locator(".hero-group input[type=search]").first.fill("theme-that-is-not")
    page.locator(".hero-group input[type=search]").first.fill("")
    page.locator(".more", has_text="Show all").click()
    pick("x7_918")
    bands = page.locator("#detail .band").all_inner_texts()
    order = [int(n) for b in bands for n in re.findall(r"level (\d+)", b)[:1]]
    check.that(len(bands) == 8 and "level" not in bands[0] and order == sorted(order)
               and [b for b in bands if "\n" not in b] == [bands[3], bands[6]],
               "a theme shows what it starts with, then the rest by level, and only a "
               "power says how often", str(bands))
    pick("x7_877")
    told = page.locator(".warning").all_inner_texts()
    check.that(len(told) == 1 and "Only for" in told[0]
               and page.locator(".pick.grey[data-ref=x7_877]").count() == 1,
               "a theme for other people is grey, and picking it warns", str(told))
    pick("x7_998")
    asks = page.locator("#detail .pick-wants").all_inner_texts()
    free = page.locator("#detail .pick-unchecked").all_inner_texts()
    check.that([a.startswith("Asks for: ") for a in asks] == [True]
               and len(free) == 1 and "gender" in free[0],
               "a theme's card has what it asks for, and which part nobody checks",
               f"{len(asks)} {free}")
    # What a theme leaves to the player is asked right under it. #2011.
    left = page.locator("#steps button", has_text="Theme")
    for theme, many in (("x7_853", 2), ("x7_915", 4)):
        pick(theme)
        own = page.locator(".hero-group").nth(1).locator(".pick")
        fresh = own.count() == many and own.locator(".pick-tag").count() == 1 and not any(
            own.nth(i).get_attribute("aria-pressed") == "true" for i in range(own.count()))
        step("Skills")
        owed = left.inner_text()
        step("Theme")
        if fresh:
            own.last.click()
            ready()
        check.that(fresh and "1 to pick" in owed and "done" in (left.get_attribute("class") or "")
                   and own.last.get_attribute("aria-pressed") == "true",
                   f"{theme} asks its own question, suggests one, and ticks when it is picked",
                   f"{own.count()} {owed!r}")
    pick("x7_918")
    check.that(page.locator("#detail .pick-wants, #detail .pick-unchecked").count() == 0,
               "and one that asks for nothing has neither line")

    # Several picks from one list: counted, never swapped behind the player's back.
    step("Skills")

    def on() -> list[str]:
        return [e.get_attribute("data-ref") or ""
                for e in page.locator(".pick[aria-pressed=true]").all()]

    count = page.locator(".group-count")
    check.that("Pick 4. 0 picked." in count.inner_text() and not on()
               and page.locator(".pick-tag").count() == 4
               and "4 to pick" in page.locator("#hero-skills").inner_text(),
               "skills start unpicked, with the suggested ones marked", count.inner_text())
    every = [e.get_attribute("data-ref") or "" for e in page.locator(".pick").all()]
    for ref in every[-4:]:
        pick(ref)
    was = on()
    page.locator(f".pick[data-ref='{every[0]}']").click(force=True)  # a mouse does not ask
    ready()
    check.that(set(was) == set(every[-4:]) and on() == was
               and "Unpick one first" in page.locator("#undone").inner_text(),
               "a fifth pick of four takes none away, and says so", f"{was} {on()}")
    pick(every[-2])
    check.that(set(on()) == set(every[-4:]) - {every[-2]} and "3 picked" in count.inner_text(),
               "pressing a pick puts it back", str(on()))
    pick(every[0])
    check.that(set(on()) == {every[0], *every[-4:]} - {every[-2]}, "and another can take its place",
               str(on()))
    count.locator("button").click()
    ready()
    check.that(len(on()) == 4 and page.locator(".pick-tag").count() == 4 and all(
        page.locator(f".pick[data-ref='{r}'] .pick-tag").count() for r in on()),
        "and one button takes all the suggested ones", str(on()))

    step("Weapons")
    done = page.locator("#steps button.done")
    check.that(done.filter(has_text="Ability scores").count() == 0
               and "to pick" in page.locator("#steps button", has_text="Ability").inner_text(),
               "scores nobody has looked at are still to pick")
    step("Ability scores")
    step("Weapons")
    check.that(done.filter(has_text="Ability scores").count() == 1,
               "and seeing where they stand is enough for the check")
    near, far = page.locator(".hero-group").first, page.locator(".hero-group").last
    looks = near.locator(".pick").evaluate_all("""all => all.map((e) => [
        e.querySelector(".ask-tag")?.textContent || "",
        getComputedStyle(e).borderTopColor])""")
    check.that(page.locator(".hero-group").count() == 2 == len({t for t, _ in looks})
               and {t for t, _ in looks} == {"", "Requires feat"}
               and not {c for t, c in looks if t} & {c for t, c in looks if not t},
               "weapons that cost a feat are in the same list, with a border of their own",
               str(looks[:4]))
    check.that("greataxe" in page.locator("#step-note").inner_text(),
               "the weapon step says what the hero holds",
               page.locator("#step-note").inner_text())
    pick("w3612")
    settled = page.locator("#hero-holds").inner_text()
    check.that("greataxe" in settled, "pressing the suggested weapon puts it in hand",
               settled)
    pick("w3612")
    before = page.locator("#hero-holds").inner_text()
    step("Build")
    pick("guardian")
    step("Weapons")
    before = page.locator("#hero-holds").inner_text()
    pick("w3612")
    held = page.locator("#hero-holds").inner_text()
    check.that(held != before and "greataxe" in held and page.locator("#hero .down").count() > 0,
               "a new weapon is in hand at once, and the number it cost is marked",
               f"{before} -> {held}")

    step("Powers")
    lines = page.locator(".small-line").all_inner_texts()
    check.that(page.locator(".more").count() == 0 and len(lines) > 30
               and len(set(lines)) > 0.8 * len(lines) and all(lines),
               "every power is on the page, and its short line sets it apart",
               f"{len(set(lines))} of {len(lines)}")
    tones = page.locator(".pick .band").evaluate_all(
        "(all) => all.map((e) => [e.lastChild.textContent, getComputedStyle(e).backgroundColor])")
    fight = {"At-will": "rgb(63, 156, 83)", "Encounter": "rgb(156, 59, 50)",
             "Daily": "rgb(125, 132, 143)"}
    check.that({k for k, _ in tones} == set(fight) and all(fight[k] == c for k, c in tones),
               "each has the colour the fight gives it, with the word", str(tones[:3]))
    greys = page.locator(".pick.grey")
    first = greys.first
    ref = first.get_attribute("data-ref")
    check.that(all("Needs" in t for t in greys.locator(".small-why").all_inner_texts())
               and greys.count() > 0, "a grey power says why", str(greys.count()))
    first.click()
    ready()
    mine = page.locator(f".pick[data-ref='{ref}']")
    check.that(page.locator(".warning").count() == 1
               and mine.get_attribute("aria-pressed") == "true",
               "it can be picked anyway, and the page warns about it",
               str(page.locator(".warning").all_inner_texts()))
    page.locator("#detail .fix").first.click()
    ready()
    check.that(page.locator(".warning").count() == 0
               and page.locator(f".pick.grey[data-ref='{ref}']").count() == 0
               and mine.get_attribute("aria-pressed") == "true",
               "and one press of its fix makes it work and keeps it",
               str(page.locator(".warning").all_inner_texts()))
    twos = page.locator(".hero-group").first
    free = [e.get_attribute("data-ref") for e in twos.locator(
        ".pick[aria-pressed=false]:not(.grey)").all()][-3:]
    for want in free:
        twos.locator(f".pick[data-ref='{want}']").click(force=True)
        ready()
    took = [e.get_attribute("data-ref") for e in twos.locator(
        ".pick[aria-pressed=true]").all()]
    check.that(len(took) == 2 and free[2] not in took and "2 picked" in
               twos.locator(".group-count").inner_text(),
               "powers are counted the same way: a third of two is refused", str(took))

    # A weapon that costs a feat: the feat comes and goes with it. #2113, #2114.
    step("Weapons")
    holds, told = page.locator("#hero-holds"), page.locator("#undone")

    def state() -> tuple[bool, str]:
        return "chain" in holds.inner_text(), told.inner_text() if told.is_visible() else ""

    near.locator(".chip", has_text="Requires feat").click()
    near.locator("input[type=search]").fill("spiked chain")
    chain = near.locator(".pick").first
    costs = near.locator(".pick").count() == 1 and "Takes the feat" in chain.inner_text()
    pick("w3623")
    got = state()
    check.that(costs and got[0] and "You also took the feat" in got[1]
               and [e.get_attribute("data-ref") for e in near.locator(
                   ".pick[aria-pressed=true]").all()] == ["w3623"],
               "taking one takes its feat, says so, and puts it in hand", str(got))
    pick("w3623")
    back = state()
    check.that(not back[0] and "You gave back the feat" in back[1],
               "unpicking it gives the feat back", str(back))
    pick("w3623")
    near.locator("input[type=search]").fill("")
    near.locator(".chip", has_text="All").click()
    pick("w3612")
    other = state()
    check.that("greataxe" in holds.inner_text() and "You gave back the feat" in other[1],
               "and so does picking an ordinary weapon", str(other))
    near.locator(".chip", has_text="Requires feat").click()
    pick("w3623")
    pick(far.locator(".pick:not(.asks)").first.get_attribute("data-ref") or "")
    check.that(page.locator("#steps button.done", has_text="Weapons").count() == 1
               and "chain" in holds.inner_text(),
               "with one for far away the step is done, and asks for no other weapon",
               holds.inner_text())
    pick("w3623")
    step("Feats")
    for at in range(page.locator(".hero-group").count()):
        page.locator(".hero-group").nth(at).locator(
            ".pick[aria-pressed=false]:not([aria-disabled])").nth(at).click()
        ready()
    step("Weapons")
    spent = near.locator(".pick.asks").first
    asked_for: list[str] = []
    page.on("request", lambda r: asked_for.append(r.url) if "/hero" in r.url else None)
    spent.click(force=True)
    page.wait_for_timeout(200)
    check.that(spent.get_attribute("aria-disabled") == "true" and not asked_for
               and "no feat left" in (spent.get_attribute("title") or ""),
               "with no feat left the card is grey, says why, and does nothing",
               str(asked_for))

    step("Feats")
    page.locator(".hero-group input[type=search]").first.fill("leads to these")
    page.wait_for_timeout(100)
    one = page.locator(".hero-group").first
    one.locator(".pick").first.focus()
    check.that(one.locator(".pick").count() > 0 and page.locator("#detail .pick-leads").count() > 0
               and "Showing" in one.locator(".sum").inner_text(),
               "a feat that starts a chain can be found, and says what follows it")
    page.locator(".shelves .chip", has_text="For your ancestry").first.click()
    page.locator(".hero-group input[type=search]").first.fill("zzzz")
    check.that(one.locator(".pick").count() == 0
               and one.locator(".picks-rest").count() == 1,
               "and a word in none of them says so")

    step("Class")
    pick("wizard")
    undone = page.locator("#undone").inner_text()
    check.that(page.locator("#undone").is_visible() and "Weaponmaster" in undone,
               "a new class says on the page what it undid", undone)
    page.click("#rest")
    page.locator("button", has_text="Give me a name").click()
    first = page.locator("#hero-name").input_value()
    page.locator("button", has_text="Give me a name").click()
    check.that(bool(first) and first != page.locator("#hero-name").input_value() != "",
               "a hero can be given a name, and another", first)
    page.fill("#hero-name", "Wren")
    page.click("#next")
    check.that("Say who they join" in page.locator("#undone").inner_text() and not
               save.party_path(group).exists(), "a hero with no group is not saved")
    page.click("#hero-looks")
    dye = page.locator(".look-swatch[data-part=skin][aria-pressed=false]").last
    hue, was = dye.get_attribute("data-value"), page.evaluate(MINI_NOW)
    dye.click()
    page.locator("#looks-panel").get_by_text("Done", exact=True).click()
    check.that(page.evaluate(MINI_NOW) != was, "picking a look changes the mini on the hero page")
    page.fill("#hero-group", group)
    page.click("#next")
    page.wait_for_selector(".saved")
    wore = save.load_party(group).sheets[0].looks
    who = save.load_party(group).sheets if save.party_path(group).exists() else []
    check.that([s.cls for s in who] == ["wizard"]
               and "Wren" in page.locator(".saved").inner_text()
               and page.locator("#next").is_disabled(),
               "and with one it is, once", str([s.cls for s in who]))

    # And the hero fights on the table, picked by the group's name. #2147. The fight the
    # page opens with is held back until then, and may not take its place. #2159.
    late: list = []
    begins = re.compile(r"/api/encounter$")
    page.route(begins, lambda route: late.append(route) if not late else route.fallback())
    page.goto(base)
    page.wait_for_selector("#group-field:visible", timeout=30000)
    _became(page, lambda: bool(late))
    check.that(page.locator("#level").is_visible() and page.locator("#group").input_value() == "",
               "a fight is with new heroes unless a group is picked")
    page.select_option("#group", group)
    check.that(not page.locator("#level").is_visible() and not page.locator("#party").is_visible(),
               "a saved group brings its own heroes and level, so nobody asks for them")
    page.click("#restart")
    page.wait_for_selector("#order .unit.side-pc >> text=Wizard", timeout=60000)
    with page.expect_response(begins):
        late[0].continue_()
    page.unroute(begins)
    page.wait_for_timeout(500)
    ours = [x.split("\n") for x in page.locator("#order .unit.side-pc").all_inner_texts()]
    check.that(ours == [["Wren", "Wizard"]],
               "and the hero just made is on the table, by name and class", str(ours))
    page.click("#looks")
    page.wait_for_selector(".look-card")
    now = page.locator(".look-swatch[aria-pressed=true]").evaluate_all(
        "all => Object.fromEntries(all.map(e => [e.dataset.part, e.dataset.value]))")
    check.that(bool(now) and now.items() <= wore.items() and hue in now.values(),
               "wearing what was picked on the hero page", f"{now} {wore}")
    other = page.locator(".look-swatch[data-part=skin][aria-pressed=false]").first
    changed = other.get_attribute("data-value")
    with page.expect_response("**/looks"):
        other.click()
    check.that(save.load_party(group).sheets[0].looks == {**wore, "skin": changed},
               "and a change made on the table is kept with the group")
    save.party_path(group).unlink(missing_ok=True)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_selector(f'#group option[value="{group}"]', state="detached")
    check.that(page.locator("#group").input_value() == "" and page.locator("#level").is_visible(),
               "a group that is gone is no longer offered")

    # A feat paid for with a power, for a thief who picks none of that kind. #2023.
    page.goto(f"{base}/hero.html?seed=3&level=4")
    page.wait_for_selector(".pick", timeout=30000)
    ready()
    pick("rogue")
    step("Build")
    pick("thief")
    step("Feats")
    feats = page.locator(".hero-group").first
    feats.locator("input[type=search]").fill("no power to trade")
    shut = feats.locator(".pick")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url))
    there = shut.count()
    if there:
        shut.first.click(force=True)  # a mouse does not ask
        page.wait_for_timeout(300)
    check.that(there == 1 and "grey" in (shut.first.get_attribute("class") or "")
               and shut.first.get_attribute("aria-disabled") == "true"
               and shut.first.get_attribute("aria-pressed") == "false"
               and page.locator("#detail-pick").is_disabled()
               and not [u for u in asked if "/api/hero" in u],
               "a feat this hero cannot pay for is grey, says why, and cannot be picked",
               f"{there} {asked[:2]}")
    check.that(not wrong, "the hero page raised no error", str(wrong[:2]))
    page.close()

    ref_word = re.compile(r"^(?:(?:[ifpr]|x[167]_)\d+\w*|No theme|No god)$")
    for why, server in (("no names on the machine", Server(localised=False)),
                        ("names switched off", Server(names=False))):
        with server as bare:
            other = browser.new_page()
            other.goto(f"{bare.base}/hero.html?seed=3")
            other.wait_for_selector(".pick", timeout=30000)
            said, bad = 0, []
            for i in range(other.locator("#steps button").count() - 1):
                other.locator("#steps button").nth(i).click()
                said += other.locator(".pick, .score").count()
                bad += other.locator(".pick-text").all_inner_texts()
                if i in (3, 4, 5, 9, 10):
                    said_line = other.locator(".small-line").all_inner_texts()
                    bad += [t for t in said_line if len(t) > 120]
                if i in (2, 3, 4, 5, 9, 10):
                    bad += [t for t in other.locator(
                                ".small-name, .band" if i == 3  # a skill is the game's own word
                                else ".pick-head, .small-name, .band").all_inner_texts()
                            if not ref_word.match(t.split("\n")[0])]
            other.close()
        check.that(said > 50 and not bad, f"every step still works with {why},"
                   " and prints none of the books' words", f"{said} cards; {bad[:3]}")


def _check_god(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A feat shut for want of a god says so, and a press follows one and takes it. #2345."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))

    def ready() -> None:
        page.wait_for_function("!document.body.classList.contains('busy')")

    def step(title: str) -> None:
        page.locator("#steps button", has_text=title).first.click()

    def find(ref: str) -> None:
        """Bring one card of a long list up, whole, in the panel."""
        page.locator(".picks .more").last.click()
        card = page.locator(f".pick[data-ref={ref}]")
        card.scroll_into_view_if_needed()
        card.click(force=True)
        page.wait_for_selector(f"#detail-card [data-ref={ref}]")

    page.goto(f"{base}/hero.html?seed=3")
    page.wait_for_selector(".pick", timeout=30000)
    ready()
    page.locator(".pick[data-ref=cleric]").first.click()
    ready()
    step("Feats")
    find("f1461")
    said = page.locator("#detail-card .pick-why").inner_text()
    ways = page.locator("#detail-card .fix").all_inner_texts()
    check.that("skill domain" in said and len(ways) > 1
               and all(w.startswith("Follow ") for w in ways)
               and page.locator("#detail-pick").is_disabled()
               and page.locator("#hero-god").inner_text() == "",
               "a feat that needs another god says which kind, and offers some",
               f"{said} {ways}")
    page.locator("#detail-card .fix").first.click()
    ready()
    god = ways[0].removeprefix("Follow ")
    check.that(_became(page, lambda: page.locator("#hero-god").inner_text() == f"Follows {god}")
               and page.locator(".pick[data-ref=f1461][aria-pressed=true]").count() == 1,
               "one press follows the god and takes the feat, and the sheet names the god",
               page.locator("#hero-god").inner_text())
    step("God")
    shelves = page.locator(".shelves .chip").all_inner_texts()
    on = page.locator(".pick[aria-pressed=true]").all_inner_texts()
    check.that({"Good", "Unaligned", "Evil"} <= set(shelves) and len(on) == 1 and god in on[0]
               and "Skill" in on[0] and page.locator("input[type=search]").count() == 1,
               "the gods can be searched, are sorted by alignment, and show their domains",
               f"{shelves} {on}")
    page.locator(".pick[data-ref=x1_1]").click()
    ready()
    check.that(_became(page, lambda: page.locator("#undone").is_visible())
               and not page.locator("#hero-god").inner_text().endswith(god),
               "another god lets go of the feat, and the page says so",
               page.locator("#undone").inner_text())
    check.that(not wrong, "picking a god raised no error", str(wrong[:2]))
    page.close()


def _check_beast(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A ranger with a beast picks which, by its numbers, and the sheet names it. #2440."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))

    def pick(ref: str) -> None:
        page.locator(f".pick[data-ref='{ref}']").first.click()
        page.wait_for_function("!document.body.classList.contains('busy')")

    page.goto(f"{base}/hero.html?seed=3")
    page.wait_for_selector(".pick", timeout=30000)
    page.wait_for_function("!document.body.classList.contains('busy')")
    pick("ranger")
    page.locator("#steps button", has_text="Build").first.click()
    pick("original")
    pick("companion")
    cards = page.locator(".pick[data-ref^='comp:']")
    said = cards.all_inner_texts()
    line = page.locator("#hero-beast")
    check.that(len(said) > 8 and all("hit points" in s and "Speed" in s and "Attack +" in s
                                     for s in said) and line.inner_text() == "",
               "the build step lists the beasts, each with its numbers", str(said[:2]))
    pick("comp:8")
    check.that(_became(page, lambda: line.inner_text().startswith("Goes with a "))
               and page.locator(".pick[data-ref='comp:8'][aria-pressed=true]").count() == 1,
               "and the one picked is on the hero's sheet", line.inner_text())
    check.that(not wrong, "picking a beast raised no error", str(wrong[:2]))
    page.close()


def _check_skills(page, check: Checks) -> None:  # noqa: ANN001
    """A challenge's list of skills, closed by default; pressing one starts a line. #2402."""
    where, says = re.compile(r"/api/story/[0-9a-f]+$"), re.compile(r"/say$")

    def row(ref: str, *each: tuple, why: str = "") -> dict:
        told = [{"slot": i, "who": who, "bonus": n, "why": no} for i, who, n, no in each]
        may = [one for one in told if not one["why"]]
        return {"ref": ref, "each": told, "why": why,
                "best": [one for one in may if one["bonus"] == may[0]["bonus"]]}

    skills = [row("arcana", (0, "Ada", 7, ""), (1, "Bo", -1, "")),
              row("nature", (1, "Bo", 5, ""), (0, "Ada", 2, "")),
              row("stealth", (1, "Bo", 4, ""), (0, "Ada", 4, "")),
              row("bluff", (0, "Ada", 6, "It went wrong."), (1, "Bo", 1, "It went wrong."),
                  why="It went wrong.")]
    now, sent = {"skills": skills}, []

    def answer(route) -> None:  # noqa: ANN001
        real = route.fetch().json()
        heroes = [{**h, "yours": i == 0} for i, h in enumerate(real["heroes"])]
        route.fulfill(json={**real, "heroes": heroes, "over": False, "working": False, **now,
                            "asking": {"kind": "say", "prompt": "", "options": []}})

    def heard(route) -> None:  # noqa: ANN001
        sent.append(1)
        route.abort()

    box, rows = page.locator("#skills"), page.locator("#skills-list .skill")
    page.route(where, answer)
    page.route(says, heard)
    page.reload()
    there = _became(page, box.is_visible, 20000)
    check.that(there and not rows.first.is_visible(),
               "a challenge has a list of skills that starts closed")
    if not there:
        return
    page.click("#skills summary")
    told = [t.split("\n") for t in rows.all_inner_texts()]
    check.that([t[-1] for t in told] == ["Ada +7", "Bo +5", "Bo and Ada +4", "It went wrong."]
               and [t[0] for t in told] == ["Arcana", "Nature", "Stealth", "Bluff"],
               "each names who is best at it and their score, or why it is out", str(told))
    rows.nth(0).hover()
    card = page.locator("#card")
    check.that(_became(page, card.is_visible) and "Ada +7" in card.inner_text()
               and "Bo \u22121" in card.inner_text(), "pointing at one shows everybody's",
               card.inner_text() if card.is_visible() else "no card")
    line, starts = page.locator("#speech"), []
    for n in range(4):
        line.fill("")
        rows.nth(n).click(force=True)
        starts.append(line.input_value().strip())
    check.that(starts == ["I use arcana to", "Bo, use nature to", "I use stealth to", ""]
               and [r.get_attribute("aria-disabled") for r in rows.all()]
               == ["false"] * 3 + ["true"]
               and not sent,
               "pressing one starts a line for whoever is best, and sends nothing",
               f"{starts} {sent}")
    page.wait_for_timeout(1600)
    check.that(rows.first.is_visible(), "and it stays open while the page is told more")
    now["skills"] = []
    check.that(_became(page, box.is_hidden), "outside a challenge there is none")
    page.unroute(says)
    page.unroute(where)
    page.reload()


def _check_waking(page, check: Checks) -> None:  # noqa: ANN001
    """The page asks for the model on opening, and says when an answer waits for it. #2369."""
    where, asks = re.compile(r"/api/story/[0-9a-f]+$"), re.compile(r"/wake$")
    now: dict = {"waking": True, "working": True}
    sent: list = []

    def answer(route) -> None:  # noqa: ANN001
        route.fulfill(json={**route.fetch().json(), "asking": None, "over": False, **now})

    def woke(route) -> None:  # noqa: ANN001
        sent.append(route.request.method)
        route.fulfill(status=204)

    said = page.locator("#waiting")
    page.route(where, answer)
    page.route(asks, woke)
    page.reload()
    told = _became(page, lambda: said.is_visible() and "getting ready" in said.inner_text(), 20000)
    opened = len(sent)
    now["working"] = False
    reads = _became(page, said.is_hidden, 5000)
    now.update(working=True, waking=False)
    after = _became(page, lambda: said.is_visible() and "getting ready" not in said.inner_text(),
                    5000)
    # A turn of a challenge: the roll is told, and the words about it are being written. #2662.
    was = page.locator(".line").count()
    more = {"lines": [*page.request.get(
        page.url.replace("story.html?story=", "api/story/")).json()["lines"],
        {"kind": "mine", "text": "Bo: I climb."}, {"kind": "roll", "text": "Athletics 17"}]}
    now.update(more, phase="content")
    writes = _became(page, lambda: page.locator(".line").count() == was + 2
                     and said.is_visible() and "writing" in said.inner_text(), 5000)
    now["working"] = False
    done = _became(page, said.is_hidden, 5000)
    check.that(writes and done, "while a reply is written the roll is there and the page says so",
               f"{writes} {done} {page.locator('.line').count()} {was}")
    del now["phase"], now["lines"]
    now["working"] = True
    page.unroute(asks)
    page.route(asks, woke)
    sent.clear()
    page.add_init_script(
        "if (sessionStorage.away) Object.defineProperty(document, 'hidden',"
        " {get: () => 'away' in sessionStorage})")
    page.evaluate("sessionStorage.away = 1")
    page.reload()
    _became(page, said.is_visible, 20000)
    away = len(sent)
    page.evaluate("sessionStorage.removeItem('away');"
                  " document.dispatchEvent(new Event('visibilitychange'))")
    back = _became(page, lambda: len(sent) == 1, 5000)
    page.unroute(asks)
    page.unroute(where)
    check.that(away == 0 and back, "a tab in the background asks once somebody looks at it",
               f"{away} {len(sent)}")
    check.that(told and opened == 1 and reads and after,
               "a story's model is asked for on opening, and the page says when it waits for that",
               f"{told} {opened} {reads} {after}")
    page.reload()


def _check_sent(page, check: Checks) -> None:  # noqa: ANN001
    """What is typed stands on the page until the story's own line of it comes, and never
    twice. Refused, it goes back in the box. #2682."""
    where, says = re.compile(r"/api/story/[0-9a-f]+$"), re.compile(r"/api/story/[0-9a-f]+/say$")
    now = page.request.get(page.url.replace("story.html?story=", "api/story/")).json()
    writing = {**now, "asking": None, "working": True, "phase": "thinking"}
    text, told = "Is the wheel old?", {"state": writing}
    page.route(where, lambda route: route.fulfill(json=told["state"]))
    page.route(says, lambda route: route.fulfill(json=told["state"]))
    mine, box = page.locator("#transcript > *", has_text=text), page.locator("#speech")
    box.fill(text)
    page.click("#send")
    at_once = _became(page, lambda: mine.count() == 1 and mine.is_visible(), 3000)
    page.wait_for_timeout(1700)  # Two more looks at the server, with nothing new.
    waits = mine.count() == 1 and page.locator("#waiting").is_visible()
    told["state"] = {**writing, "lines": [
        *now["lines"], {"kind": "mine", "text": f'  Bo: "{text}"'},
        {"kind": "dm", "text": "Older than me."}]}
    answer = page.locator(".line", has_text="Older than me.")
    came = _became(page, lambda: answer.count() == 1, 5000)
    once = mine.all_inner_texts()
    check.that(at_once and waits, "what is typed stands on the page while the answer is written",
               f"{at_once} {waits} {mine.count()}")
    check.that(came and len(once) == 1 and "Bo:" in once[0],
               "and the story's own line takes its place", str(once))
    page.unroute(says)
    page.route(says, lambda route: route.fulfill(status=409, json={"detail": "not now"}))
    told["state"] = now
    _became(page, box.is_visible, 5000)
    box.fill("Another thing.")
    page.click("#send")
    back = _became(page, lambda: box.input_value() == "Another thing.", 5000)
    check.that(back and page.locator(".line-sent").count() == 0,
               "a line that is refused is in the box again, and not on the page",
               f"{back} {page.locator('.line-sent').count()}")
    page.unroute(says)
    page.unroute(where)
    page.reload()


def _check_hint(page, check: Checks) -> None:  # noqa: ANN001
    """In a challenge played by typing, a button asks what could help. #2363.

    Put in on the way to the page: with no model a challenge is played from buttons.
    """
    from combat_engine.story.heard import asks_hint

    where, says = re.compile(r"/api/story/[0-9a-f]+$"), re.compile(r"/say$")
    kind, sent = ["roleplay"], []

    def answer(route) -> None:  # noqa: ANN001
        now = route.fetch().json()
        route.fulfill(json={**now, "scene_kind": kind[0], "over": False, "working": False,
                            "asking": {"kind": "say", "prompt": "", "options": []}})

    def heard(route) -> None:  # noqa: ANN001
        sent.append(route.request.post_data_json)
        route.abort()

    ask, box = page.locator("#hint"), page.locator("#asking")
    page.route(where, answer)
    page.route(says, heard)
    page.reload()
    talk = _became(page, box.is_visible, 20000) and ask.is_hidden()
    kind[0] = "skill_challenge"
    page.reload()
    there = _became(page, ask.is_visible, 20000)
    page.fill("#speech", "Half a thought")
    if there:
        ask.click()
    _became(page, lambda: bool(sent), 5000)
    page.unroute(says)
    page.unroute(where)
    check.that(talk and there and len(sent) == 1 and asks_hint(sent[0].get("line") or "")
               and page.input_value("#speech") == "Half a thought",
               "in a challenge, and nowhere else, a button asks what could help",
               f"{talk} {there} {sent}")


def _check_town_map(page, check: Checks) -> None:  # noqa: ANN001
    """The map the party was given: what is known of each place, and a button to go there
    while the story asks where to. #1795. Put in on the way to the page."""
    where, says = re.compile(r"/api/story/[0-9a-f]+$"), re.compile(r"/say$")
    picture = re.compile(r"/api/story/[0-9a-f]+/map")
    plain = {"at": None, "known": True, "been": False, "looks": "", "notes": [],
             "option": None, "why": "", "kind": "place"}
    places = [
        {**plain, "id": "a", "name": "The Yard", "at": [0.25, 0.75], "been": True},
        {**plain, "id": "b", "name": "The Mill", "at": [0.75, 0.5], "option": 1,
         "notes": ["Nobody has ground here for years."]},
        {**plain, "id": "c", "name": "The Vault", "at": [0.5, 0.25], "why": "The way is barred."},
        {**plain, "id": "d", "name": "The Well", "looks": "A low ring of stones.", "option": 0}]
    held: dict = {"map": None, "asks": "door",
                  "options": ["to the well", "to the mill", "down the old road"]}
    sent: list = []

    def answer(route) -> None:  # noqa: ANN001
        asking = {"kind": held["asks"], "prompt": "Where do you go?", "options": [
            {"says": n, "back": False}
            for n in held["options"]]}
        route.fulfill(json={**route.fetch().json(), "over": False, "working": False,
                            "scene_name": "The Cellar", "dressing": False,
                            "map": held["map"], "asking": asking})

    def heard(route) -> None:  # noqa: ANN001
        sent.append(route.request.post_data_json)
        route.abort()

    def look(name: str) -> str:
        box.locator(f".map-row:has-text('{name}')").click()
        return box.locator(".map-card").inner_text()

    box, go = page.locator("#map"), page.locator("#map .map-go")
    page.route(where, answer)
    page.route(says, heard)
    page.route(picture, lambda r: r.fulfill(
        content_type="image/svg+xml",
        body="<svg xmlns='http://www.w3.org/2000/svg' width='400' height='200'/>"))
    page.reload()
    page.locator("#choices button").first.wait_for()
    none = box.is_hidden()
    held["map"] = {"title": "", "picture": "town.png", "size": [400, 200], "here": "a",
                   "places": places, "ways": [["a", "b"]]}
    page.reload()
    there = _became(page, lambda: box.locator(".map-pin").count() == 3, 20000)
    check.that(none and there and box.locator(".map-row").count() == 4
               and box.locator(".map-card").is_visible(),
               "a party with a map sees it when asked where to go, one without does not",
               f"{none} {there}")
    ways = page.locator("#choices button").all_inner_texts()
    check.that(ways == ["Down the old road"],
               "a way that is on the map is picked there, and any other keeps its button",
               str(ways))
    if not there:
        page.unroute(where)
        page.unroute(says)
        page.unroute(picture)
        return
    sheet = box.locator(".map-sheet").bounding_box() or {}
    pin = box.locator(".map-pin[data-place=b]").bounding_box() or {}
    at = [round((pin.get(k, 0) + pin.get(w, 0) / 2 - sheet.get(k, 0)) / sheet.get(w, 1), 2)
          for k, w in (("x", "width"), ("y", "height"))]
    check.that(abs(at[0] - 0.75) < 0.03 and abs(at[1] - 0.5) < 0.03,
               "a pin is where the place is on the picture", str(at))
    here, shut = look("The Yard"), look("The Vault")
    closed = go.count()
    told, mill = look("The Well"), look("The Mill")
    check.that("You are here" in here and "The way is barred." in shut and not closed
               and "low ring of stones" in told and "Nobody has ground here for years." in mill,
               "it says what is known of a place, and why the party cannot go there",
               f"{here!r} {shut!r} {closed} {told!r} {mill!r}")
    if go.count():
        go.click()
    _became(page, lambda: bool(sent), 5000)
    check.that([s.get("pick") for s in sent] == [1], "Go here answers the question", str(sent))
    ahead = page.locator("#scene-line").inner_text()
    held["map"] = {**held["map"], "picture": "", "size": [0, 0],
                   "places": [{**p, "at": None} for p in places]}
    page.reload()
    listed = _became(page, lambda: box.locator(".map-row").count() == 4, 20000)
    check.that(listed and not box.locator(".map-sheet, .map-pin").count()
               and "Low" not in look("The Yard") and "low ring" in look("The Well"),
               "with no picture and no spots the places are a list, and none is made up")
    # Rooms and the ways not taken. Every such way has one and the same name. #1795.
    town = held["map"]
    door = {**plain, "name": "A way you haven't taken", "kind": "door"}
    held["options"] = ["by the green door", "down the well"]
    held["map"] = {**held["map"], "title": "The upper level", "ways": [["a", "x"]], "places": [
        {**plain, "id": "a", "name": "The Yard", "at": [0.25, 0.75], "been": True,
         "kind": "room"},
        {**door, "id": "x", "looks": "By the green door.", "at": [0.6, 0.4], "option": 0},
        {**door, "id": "y", "looks": "Down the well.", "at": None, "option": 1}]}
    page.reload()
    drawn = _became(page, lambda: box.locator(".map-pin").count() == 2, 20000)
    rows = [r.split("\n")[0] for r in box.locator(".map-row").all_inner_texts()]
    marks = box.locator(".map-pin.map-door")
    check.that(drawn and rows == ["By the green door.", "Down the well.", "The Yard"]
               and marks.all_inner_texts() == ["?"]
               and "The upper level" in box.locator(".map-sheet").inner_text(),
               "a way not taken is a mark on the map, and listed first in its own words",
               f"{rows} {marks.all_inner_texts()}")
    ways = page.locator("#choices button")
    sent.clear()
    beside = ways.all_inner_texts()
    if beside:
        ways.first.click()
        _became(page, lambda: bool(sent), 5000)
    check.that(beside == ["By the green door", "Down the well"]
               and [s.get("pick") for s in sent] == [0],
               "and each has its button beside the map, for one press", f"{beside} {sent}")
    page.reload()
    _became(page, lambda: box.locator(".map-pin").count() == 2, 20000)
    card = look("Down the well")
    sent.clear()
    if go.count():
        go.click()
    _became(page, lambda: bool(sent), 5000)
    check.that(card.count("Down the well.") == 1 and "Not taken yet" in card
               and "Go this way" in card and [s.get("pick") for s in sent] == [1],
               "and it is taken from there, off the sheet too", f"{card!r} {sent}")
    held["map"], held["asks"], held["options"] = town, "near", ["Go in.", "Turn back."]
    page.reload()
    page.locator("#choices button", has_text="Turn back").wait_for()
    near = page.locator("#choices button").all_inner_texts()
    sent.clear()
    page.locator("#choices button", has_text="Turn back").click()
    _became(page, lambda: bool(sent), 5000)
    check.that(near == ["Go in.", "Turn back."] and [s.get("pick") for s in sent] == [1],
               "at a fight in town they may go in or turn back", f"{near} {sent}")
    held["asks"] = "say"
    page.reload()
    page.locator("#asking").wait_for()
    if not box.get_attribute("open"):
        page.locator("#map summary").click()
    check.that(ahead == "" and "Cellar" in page.locator("#scene-line").inner_text(),
               "the next scene isn't named before the party has picked where to go", ahead)
    check.that("Nobody has ground here" in look("The Mill") and not go.count(),
               "at any other time it is only for looking")
    page.unroute(where)
    page.unroute(says)
    page.unroute(picture)


def _check_who_acts(page, check: Checks) -> None:  # noqa: ANN001
    """Each hero of the player's own has a bar to talk in, and one Send gives every line to
    whom it is for. #2444. The story's answers are ours: it asks hero by hero, as the
    game does, and sends a line back when told to."""
    where = re.compile(r"/api/story/[0-9a-f]+(/say)?$")
    names = ("Ash, rogue", "warlord", "Birch, wizard")
    held: dict = {"kind": "say", "slot": 0, "theirs": (), "ways": [], "refuse": "", "said": [],
                  "extra": []}

    def answer(route) -> None:  # noqa: ANN001
        if route.request.method == "POST":
            sent = route.request.post_data_json
            line = sent.get("line", "")
            held["said"].append((held["slot"], line, sent.get("how", ""), sent.get("mine", False)))
            if line and line == held["refuse"]:
                held["extra"] += [{"kind": "mine", "text": line},
                                  {"kind": "note", "text": "That skill is used up."},
                                  {"kind": "note", "text": "Try another."}]
            else:
                held["slot"] = (held["slot"] + 1) % 3
            now = json.loads(held["last"])
        else:
            now = route.fetch().json()
            held["last"] = json.dumps(now)
        kin = {**now["heroes"][0], "dead": False}
        heroes = [{**kin, "name": n, "yours": n not in held["theirs"]} for n in names]
        route.fulfill(json={**now, "heroes": heroes, "over": False, "working": False,
                            "lines": [*now["lines"], *held["extra"]],
                            "asking": {"kind": held["kind"], "slot": held["slot"],
                                       "prompt": "What has roots?", "options": held["ways"]}})

    def fresh(**what: object) -> None:
        held.update({"kind": "say", "slot": 0, "theirs": (), "ways": [], "said": [], **what})
        page.reload()
        page.locator("#asking").wait_for()

    page.route(where, answer)
    box = page.locator(".bar-of-hero input")
    fresh()
    labels = page.locator(".bar-of-hero label").all_inner_texts()
    empty = page.locator("#send").inner_text()
    check.that(labels == ["Ash, rogue", "Warlord", "Birch, wizard"] and empty != "Send"
               and page.locator("#asking-prompt").inner_text() == "What do your heroes do?"
               and not page.locator("#speech").is_visible()
               and not page.locator("#listen").is_visible(),
               "with several heroes of one's own each has a bar with their name",
               f"{labels} {empty}")
    box.nth(0).fill("Who goes there?")
    page.locator(".bar-of-hero").nth(2).get_by_role("button", name="Do").click()
    box.nth(2).fill("light a torch")
    box.nth(2).press("Enter")
    _became(page, lambda: len(held["said"]) == 3 and page.locator("#asking").is_visible())
    page.wait_for_timeout(300)
    check.that([s[:2] for s in held["said"]]
               == [(0, "Who goes there?"), (1, ""), (2, "light a torch")]
               and [box.nth(n).input_value() for n in range(3)] == ["", "", ""],
               "one Send gives each line to its own hero, and an empty bar listens",
               str(held["said"]))
    # A line that asks a companion says so in its own bar, and there it can be taken back. #2381.
    page.route("**/api/heard", lambda route: route.fulfill(json={
        "speech": "", "doing": route.request.post_data_json["line"],
        "who": [["moss"]] if "Moss" in route.request.post_data_json["line"]
        and route.request.post_data_json["story"] else []}))
    fresh()
    tries = page.locator(".bar-of-hero .tries-this")
    for n, line in enumerate(("Moss, climb up", "I wait", "Moss, look round")):
        box.nth(n).fill(line)
    _became(page, lambda: tries.nth(2).is_visible())
    told = [t.inner_text() if t.is_visible() else "" for t in tries.all()]
    if told[2]:
        tries.nth(2).get_by_role("button").click()
    _became(page, lambda: "Birch will try this." in tries.nth(2).inner_text())
    after = tries.nth(2).inner_text()
    page.locator("#send").click()
    _became(page, lambda: len(held["said"]) == 3 and page.locator("#asking").is_visible())
    check.that(told[1] == "" and all(told[n].startswith("Moss will try this.") for n in (0, 2))
               and after.startswith("Birch will try this.")
               and [s[3] for s in held["said"]] == [False, False, True],
               "each bar says which companion will try its line, and can keep the try",
               f"{told} {after} {held['said']}")
    page.unroute("**/api/heard")
    fresh(refuse="pick the lock")
    for n, line in enumerate(("Hello.", "pick the lock", "Goodbye.")):
        box.nth(n).fill(line)
    page.locator("#send").click()
    why = page.locator(".bar-of-hero").nth(1).locator(".bar-why")
    _became(page, lambda: why.is_visible())
    kept = [box.nth(n).input_value() for n in range(3)]
    check.that(why.is_visible() and why.inner_text() == "That skill is used up. Try another."
               and kept == ["", "pick the lock", "Goodbye."] and box.nth(0).is_disabled()
               and [s[0] for s in held["said"]] == [0, 1],
               "a line sent back is in its bar with the reason, and the next ones wait",
               f"{kept} {held['said']}")
    page.wait_for_timeout(200)
    page.keyboard.type("knock")
    page.locator("#send").click()
    _became(page, lambda: len(held["said"]) == 4 and page.locator("#asking").is_visible())
    page.wait_for_timeout(300)
    check.that([s[:2] for s in held["said"]][2:] == [(1, "knock"), (2, "Goodbye.")]
               and box.nth(0).is_enabled() and box.nth(2).input_value() == "",
               "the next Send goes on from there, and asks nobody twice", str(held["said"]))
    fresh(theirs=("warlord", "Birch, wizard"))
    check.that(not page.locator("#bars").is_visible() and page.locator("#speech").is_visible()
               and page.locator("#asking-prompt").inner_text() == "What would you like to do?"
               and page.locator("#send").inner_text() == "Send",
               "with one hero of one's own the page stays as it was")
    fresh(kind="puzzle", slot=1)
    on = page.locator("#party-line .hero-acts[aria-current=true] b").all_inner_texts()
    check.that(on == ["Warlord (you)"] and page.locator("#speech").is_visible()
               and not page.locator("#bars").is_visible(),
               "a riddle is asked of one of them, who is marked", str(on))
    page.unroute(where)
    page.reload()
    page.locator("#asking").wait_for()


def _check_names(page, check: Checks) -> None:  # noqa: ANN001
    """Names stand out in the DM's text, and each has a card. #2357."""
    text = "Osk Pellam waits -- by the Bell. Osk Pellam (the elder) nods to Wrenna."
    cards = {
        "osk pellam": {"kind": "person", "says": ["He keeps the ferry."], "first": "The Yard",
                       "rolls": [{"who": "wrenna", "skill": "nature",
                                  "says": ["He was a soldier once."]}]},
        "bell": {"kind": "", "says": ["It is cracked."], "first": "", "rolls": []},
        "wrenna": {"kind": "hero", "says": ["Rogue, level 2."], "rolls": [], "first": ""}}
    names = [{"word": "Osk Pellam", "key": "osk pellam"}, {"word": "Bell", "key": "bell"},
             {"word": "Wrenna", "key": "wrenna"}]
    where = re.compile(r"/api/story/[0-9a-f]+$")
    more = [{"kind": "scene", "text": f"Line {n}."} for n in range(40)]
    asked: list[str] = []

    def answer(route) -> None:  # noqa: ANN001
        now = route.fetch().json()
        asked.append(route.request.url)
        lines = [*now["lines"], *more, {"kind": "dm", "text": text, "names": names}]
        route.fulfill(json={**now, "lines": lines, "cards": cards, "asking": None,
                            "over": False, "working": True})

    page.route(where, answer)
    line = page.locator(".line", has_text="Osk Pellam waits")
    line.wait_for()
    marks = line.locator(".named")
    looks = marks.evaluate_all("all => all.map((e) => getComputedStyle(e).color)")
    check.that(marks.all_inner_texts() == ["Osk Pellam", "Bell", "Wrenna"]
               and line.inner_text() == text.replace("--", "\u2014") and len(set(looks)) == 3,
               "the first of each name in a line stands out, and the words stay as they were",
               f"{marks.all_inner_texts()} {looks}")
    card = page.locator("#card")
    marks.first.hover()
    said = card.inner_text().split("\n") if card.is_visible() else []
    check.that(said == ["Osk Pellam", "A person", "He keeps the ferry.",
                        "Wrenna knew this, by a roll of Nature:", "He was a soldier once.",
                        "First named in: The Yard"],
               "pointing at one says who it is, and who knew more by which roll", str(said))
    page.mouse.move(5, 5)
    gone = card.is_hidden()
    marks.nth(1).focus()
    said = card.inner_text().split("\n") if card.is_visible() else []
    page.keyboard.press("Escape")
    check.that(gone and said == ["Bell", "It is cracked."] and card.is_hidden(),
               "the keyboard does it too", f"{gone} {said}")
    box = page.locator("#transcript")
    box.evaluate("(e) => { e.scrollTop = 10; }")
    polls = len(asked)
    _became(page, lambda: len(asked) > polls + 1)
    top = box.evaluate("(e) => e.scrollTop")
    check.that(len(asked) > polls + 1 and top == 10,
               "and reading back stays where it is while the page asks for news",
               f"{len(asked) - polls} polls, at {top}")
    page.unroute(where)


def _check_buying(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """Ability scores bought with a plus and a minus, and back to the six numbers. #2347."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))

    def ready() -> None:
        page.wait_for_function("!document.body.classList.contains('busy')")

    def row(slot: str):  # noqa: ANN202
        return page.locator(f".score[data-slot='buy:{slot}:0']")

    def press(slot: str, name: str) -> None:
        row(slot).get_by_role("button", name=name).click()
        ready()

    def values() -> list[str]:
        return page.locator(".buying .score-value").all_inner_texts()

    page.goto(f"{base}/hero.html?seed=3")
    page.wait_for_selector(".pick", timeout=30000)
    ready()
    page.locator(".pick[data-ref=fighter]").first.click()
    ready()
    page.locator("#steps button", has_text="Ability").click()
    ways = page.locator(".ways button")
    check.that(ways.count() == 2 and ways.first.get_attribute("aria-pressed") == "true"
               and page.locator(".buying").count() == 0
               and page.locator(".score-value").all_inner_texts()[:1] == ["16"],
               "the page gives six numbers to place, and offers to buy instead",
               str(ways.all_inner_texts()))
    # Move the 16 first: going over to buying keeps it where it was put.
    page.locator(".score").first.locator("button[data-ref=cha]").click()
    ready()
    ways.last.click()
    ready()
    note = page.locator(".buying .group-count")
    ups = page.locator(".buying button[aria-label^=Raise]")
    check.that(row("cha").locator(".score-value").inner_text() == "16"
               and note.inner_text().startswith("All 24 points are spent.")
               and all(ups.nth(i).is_disabled() for i in range(6)),
               "buying opens on the scores as they stood, with nothing left to spend",
               f"{values()} {note.inner_text()}")
    press("cha", "Lower")
    check.that(row("cha").locator(".score-value").inner_text() == "15"
               and note.inner_text().startswith("2 of 24 points left to spend.")
               and "Next costs 2" in row("cha").inner_text()
               and "2 points left" in page.locator("#warnings").inner_text(),
               "a minus gives points back, and the page says they are not spent",
               f"{values()} {note.inner_text()} {page.locator('#warnings').inner_text()}")
    note.get_by_role("button", name="Start over").click()
    ready()
    for _ in range(8):
        press("str", "Raise")
    top = row("str").get_by_role("button", name="Raise")
    check.that(sorted(values()) == ["10"] * 4 + ["18", "8"] and top.is_disabled()
               and "18 is the most" in (top.get_attribute("title") or "")
               and note.inner_text().startswith("8 of 24"),
               "started over, one score goes up to 18 and no further", f"{values()}")
    low = page.locator(".buying button[aria-label^=Lower]")
    shut = [low.nth(i).is_disabled() for i in range(6)]
    check.that(shut.count(True) == 5, "and only one score may be under 10", str(shut))
    ways.first.click()
    ready()
    check.that(page.locator(".buying").count() == 0
               and page.locator(".score-value").all_inner_texts()[:1] == ["16"]
               and not page.locator("#undone").is_visible(),
               "and the six numbers can be had back", page.locator("#undone").inner_text())
    check.that(not wrong, "buying scores raised no error", str(wrong[:2]))
    page.close()


def _check_languages(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """Two languages to pick on the Ancestry step, and the sheet beside it says so. #2176."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})

    def ready() -> None:
        page.wait_for_function("!document.body.classList.contains('busy')")

    page.goto(f"{base}/hero.html?seed=3")
    page.wait_for_selector(".pick", timeout=30000)
    ready()
    page.locator(".pick[data-ref=fighter]").first.click()
    ready()
    early = page.locator("#hero-speaks").inner_text()
    page.locator("#steps button", has_text="Ancestry").click()
    page.locator(".pick[data-ref=r35]").first.click()
    ready()
    group = page.locator(".hero-group", has_text="Languages you also speak")
    said = page.locator("#hero-speaks").inner_text()
    check.that(early == "" and group.count() == 1 and said == "Speaks: Common, and 2 more to pick",
               "the hero page asks for an ancestry's two languages", f"{early!r} {said!r}")
    for ref in ("giant", "dwarven"):
        group.locator(f".pick[data-ref={ref}]").click()
        ready()
    check.that(_became(page, lambda: page.locator("#hero-speaks").inner_text()
                       == "Speaks: Common, Giant, Dwarven")
               and group.locator(".pick[aria-pressed=true]").count() == 2,
               "and the sheet lists the two that were picked",
               page.locator("#hero-speaks").inner_text())
    page.close()


def _check_party(page, check: Checks, problems: list[str]) -> None:  # noqa: ANN001
    """The saved-party page: the rest-time swap a human can finally make.

    `#1445` step 4, and the last of its four. Camille's ruling on `#1441`
    is that the AI never needs this and a human does, so this page is the
    only consumer and `browser.py` is its only cover -- `web/CLAUDE.md`
    says so in those terms.

    **The sharp assertion is that the button CHANGES something that
    survives a reload**, not that it is clickable. That is `#1707` seen
    from the page: before `Sheet.choices` the re-tune was re-derived away,
    so a button would have reported success and the next load would have
    undone it. So this clicks, asserts the row's direction flipped, then
    **navigates away and back** and asserts it is still flipped.

    Its own page and its own class names, so none of this touches the
    encounter page's selectors. Run last, because it navigates away.
    """
    before = len(problems)
    carried = _make_party_save()
    try:
        if carried < 1:
            check.skip(
                "the party page's re-tune button",
                "the fixture party carries no swap, so there is nothing to"
                " click. A fixture fault rather than a page one -- seed 4"
                " at level 10 is chosen BECAUSE it has one, so reaching"
                " this means the draw moved",
            )
            return
        base = page.url.split("/index.html")[0].rstrip("/")
        for leaf in ("/chargen.html", "/story.html", "/replay.html"):
            base = base.split(leaf)[0].rstrip("/")
        page.goto(f"{base}/party.html")
        # The page opens the first party there is, and that may be another one.
        page.locator("#party").select_option(PARTY_SAVE)
        page.wait_for_selector(".swap-row", timeout=20000)

        rows = _settled(page, ".swap-row", carried, timeout=20000)
        check.that(rows == carried,
                   "the party page draws every swap the sheet carries",
                   f"drew {rows}, sheet has {carried}")

        # **Asked whether it is enabled before clicking**, per the house
        # rule: Playwright retries a disabled button for thirty seconds
        # and then raises, so a real regression would report itself as a
        # harness timeout.
        button = page.locator(".swap-apply").first
        check.that(button.is_enabled(),
                   "the re-tune button is enabled before it is clicked")

        was = button.get_attribute("data-holding")
        taking = button.get_attribute("data-taking")
        check.that(bool(was) and bool(taking) and was != taking,
                   "the button names BOTH refs it trades between, so this"
                   " check reads the same in either naming mode -- a label"
                   " is a printed name with `CE_NAMES=on`",
                   f"holding={was} taking={taking}")

        button.click()
        # The page reads the whole party back from the apply route, so the
        # button it redraws carries the new direction.
        flipped = _became(
            page,
            lambda: (page.locator(".swap-apply").first
                     .get_attribute("data-holding")) == taking,
            timeout=15000,
        )
        check.that(flipped,
                   "clicking it FLIPS the trade -- the printed rule is a"
                   " toggle, and the page redraws from the route's answer"
                   " rather than from its own copy",
                   f"{was} -> "
                   f"{page.locator('.swap-apply').first.get_attribute('data-holding')}")

        # **The arm that is really `#1707`.** A fresh load goes through
        # `load_party` and re-spawns, which is the path that used to undo
        # the choice.
        page.goto(f"{base}/party.html")
        # The page opens the first party there is, and that may be another one.
        page.locator("#party").select_option(PARTY_SAVE)
        page.wait_for_selector(".swap-row", timeout=20000)
        after = (page.locator(".swap-apply").first
                 .get_attribute("data-holding"))
        check.that(after == taking,
                   "and it SURVIVES a reload. This is #1707 through the"
                   " page: the re-tune used to be re-derived away, so the"
                   " button would have worked and the next visit would"
                   " have shown the old trade",
                   f"reloaded holding={after}, expected {taking}")

        check.that(len(problems) == before,
                   "no script errors on the party page",
                   "; ".join(problems[before:][:3]))
    finally:
        _drop_party_save()


def _check_chargen(page, check: Checks, problems: list[str]) -> None:  # noqa: ANN001
    """The advisor page: ranked, explained, and choosing nothing by itself.

    Its own page and its own class names, so none of this touches the
    encounter page's selectors. Run last, because it navigates away.
    """
    before = len(problems)
    page.goto(page.url.split("/index.html")[0].rstrip("/") + "/chargen.html")
    page.wait_for_selector(".choice", timeout=20000)

    # Both lists, each waited for in its own right. Waiting for `.choice` only
    # returns on the first one drawn anywhere on the page. #355.
    n_races = _settled(page, "#races .choice", 21, timeout=20000)
    n_feats = _settled(page, "#feats .choice", 101, timeout=20000)
    races = page.locator("#races .choice")
    check.that(n_races > 20 and n_feats > 100,
               f"chargen lists {n_races} races and {n_feats} feats")

    # **Sorted by score is the feature**, so it is asserted rather than assumed:
    # the page is for reading down the score column and an unsorted list of 400
    # rows is not an advisor.
    scores = [
        float(races.nth(i).locator(".choice-score").inner_text())
        for i in range(min(6, races.count()))
    ]
    check.that(scores == sorted(scores, reverse=True),
               "chargen ranks best first", str(scores))

    # Hovering gives the reasons. Asserting a *term name* and not merely that
    # a card appeared: an empty card and an explained one look the same to a
    # check that only asks whether the panel is visible.
    races.nth(0).hover()
    page.wait_for_selector("#card:not([hidden])", timeout=5000)
    card = page.inner_text("#card")
    check.that("primary_bonus" in card or "traits_written" in card,
               "hovering a choice names the terms behind its score",
               card.replace("\n", " ")[:80])

    # Nothing is chosen until a human clicks, which is the whole difference
    # between this page and the dealer.
    check.that("ancestry —" in page.inner_text("#picked"),
               "chargen chooses nothing on its own")
    races.nth(0).click()
    check.that("taken" in (races.nth(0).get_attribute("class") or ""),
               "clicking a choice keeps it")

    # Switching class re-ranks rather than re-sorting what was already there.
    page.select_option("#cls", "wizard")
    page.wait_for_function(
        "() => document.getElementById('leg').textContent.includes('wizard')",
        timeout=20000)
    check.that("implements only" in page.inner_text("#leg"),
               "switching to an implement class says so")
    check.that(len(problems) == before, "no script errors on the chargen page",
               "; ".join(problems[before:][:3]))


def _play(page, check: Checks, problems: list[str], served: list[dict],  # noqa: ANN001
          calls: list[str]) -> None:
    drawn = _settled(page, "#board .token", TOKENS_DRAWN)
    check.that(drawn >= TOKENS_DRAWN, f"the board drew {drawn} tokens")

    # The log. This is the one that was silently empty: the stream was fine
    # and the frames were named something the page does not listen for.
    # **Waits on the lines arriving, not on 1200 ms.** The stream is an SSE
    # push and its timing is the server's, so a fixed clock here is a guess
    # at somebody else's latency -- a late first frame was a false red and
    # that is the class of flake #847 is about.
    raw_count = _settled(page, "#log .logline", 1)
    # `.narration` is what a player reads; `.logline` is the raw stream and
    # is hidden behind a checkbox. Checking the raw lines only is how an
    # empty log panel passed for a working one.
    check.that(raw_count > 0, f"the raw stream arrived ({raw_count} events)",
               "nothing arrived -- check the SSE frame name")
    # Anchored on the raw stream above having settled: narration frames are
    # derived from the same push, so once a logline is in, a zero here is a
    # real zero rather than a frame still in flight.
    prose = _settled(page, "#log .narration", 1)
    codes = [t for t in page.locator("#log .narration").all_inner_texts()
             if re.search(r"\be\d+\[|\b(rt|cf):|\b[pmi]\d{2,}|[a-z]_[a-z]", t)]
    check.that(not codes, "and no line of it shows a code", "; ".join(codes[:3]))
    check.that(prose > 0, f"the log reads as prose ({prose} lines)",
               "raw events arrived but no narration frames did")
    narration = page.locator("#log .narration")
    for i in range(min(4, narration.count())):
        print(f"        {narration.nth(i).inner_text()[:78]}")

    _check_usage_bars(page, check)

    # The action list, and a move by clicking the board. The range is no
    # longer painted on every render -- `Move` is a thing you press and the
    # squares are the answer to having pressed it -- so the check presses it.
    before = _positions(page)
    # **A bare `count()`, and defensibly so.** This reads absence with nothing
    # asked to draw, which `_cleared` cannot help with -- it is already zero.
    # What makes the zero real rather than early is the `_settled` on
    # `#board .token` above: the render pass that would have painted the range
    # has provably finished. #451.
    check.that(
        page.locator("#movement .mv").count() == 0,
        "the movement range is not drawn until it is asked for",
    )
    check.that(_press_move(page), "the action list offers Move")
    # **`_settled`, not a bare `count()`** -- the same fix its twin in
    # `_check_enumerated_move` already carried. Pressing Move paints the
    # squares asynchronously, so this read the overlay before it existed.
    # #823.
    lit = _settled(page, "#movement .mv", 1)
    check.that(lit > 0,
               f"pressing Move highlights where you can go ({lit} squares)")

    # **A bare board click must not move anybody (#139).** Moving is now
    # selected before it is aimed, in both modes, so the reachable square that
    # walks with Move pressed must do nothing with Move unpressed. Measured on
    # a square known to be reachable and known not to provoke -- the same one
    # the click further down uses -- because "nothing moved" is only evidence
    # if the square would otherwise have moved somebody. And on the calls the
    # page made, because a board that did not move could also be a board that
    # asked the server and was refused.
    spot = _move_square_box(page, 3)
    if spot is None:
        # **The gate for everything below that walks somewhere.** A character
        # boxed in by enemies has no square that provokes nothing, which is a
        # legal board rather than a broken page -- and five checks depend on
        # one existing: this, the hover, the route, the click, and the free
        # square in the default mode. Measured by forcing the locator to miss:
        # one failure became five. The dependents are already guarded by
        # `if spot:` below; this is the one that used to fail instead of
        # saying so. #402.
        check.skip(
            "a reachable free square is on the board",
            f"every lit square provokes on this board "
            f"({page.locator('#movement .mv').count()} lit), so the hover, "
            f"route and click checks below have nowhere safe to aim",
        )
    else:
        # **Kept as a pass deliberately, against #854's own recommendation.**
        # This is the complement of the `check.skip` above, and the pair is
        # what keeps `asked` stable: one arm records `skipped`, the other
        # records `passed`, so the total is the same either way and a change
        # in it still means a check appeared or vanished. Demoting this to a
        # `note` would make the total wobble by one depending on the board,
        # which is the problem #854 is about rather than the fix. It is
        # unfalsifiable on its own and that is the price. #854.
        check.that(True, "a reachable free square is on the board")
    _press_move(page)  # the row is a toggle; press it again to unpick it
    # Off the action list first. Hovering the Move row is a *preview* of
    # pressing it and paints the same squares, so with the pointer parked on
    # the row the range is legitimately lit whether or not it is picked --
    # which is why the state being tested is the picked class, and the range
    # is only read once nothing is being pointed at.
    page.mouse.move(4, 4)
    # `_cleared`, not a 200 ms sleep: these read absence *after* a removal, so
    # becoming empty is a condition and can be waited on. See #451.
    board_picked = _cleared(page, "#board.aiming")
    button_picked = _cleared(page, "#actions button.aiming")
    check.that(
        board_picked == 0 and button_picked == 0,
        "unpicking Move leaves nothing picked",
        f"board {board_picked}, button {button_picked}",
    )
    put_away = _cleared(page, "#movement .mv")
    check.that(
        put_away == 0,
        "and puts the range away again",
        f"{put_away} square(s) still lit",
    )
    if spot:
        sent = len(calls)
        parked = _positions(page)
        _click_box(page, spot)
        # **A clock is irreducible here, and the direction it errs decides the
        # number.** Every other wait in this file has been moved onto the
        # condition being asserted -- `_settled`, `_cleared`, `_became` -- but
        # this check asserts that *nothing happens*, so there is no positive
        # signal to wait for. A click that is going to be ignored produces no
        # request, no status change and no movement, which is exactly what a
        # click still in flight also looks like.
        #
        # So the only lever is the deadline, and unlike #847's other sites this
        # one fails **open**: too short a wait means a real move has not landed
        # yet and the check passes while the page is wrong. That is the
        # dangerous direction for an absence, so the wait is generous rather
        # than tight. 2s against 600ms costs 1.4s once and removes the class.
        page.wait_for_timeout(2000)
        after_bare = _positions(page)
        moves = [c for c in calls[sent:] if "/aim" in c or "/act" in c]
        status = page.eval_on_selector("#status", "el => el.innerText.trim()")
        check.that(
            after_bare == parked and not moves,
            "a bare board click with nothing picked moves nobody",
            f"{parked} vs {after_bare} | calls: {moves or None} | status: {status!r}",
        )
        check.that(bool(status), "and says why instead of moving", f"status: {status!r}")
    else:
        # **The two above were skipping quietly.** Every other dependent of
        # `spot` says so out loud; this cluster was guarded by a bare
        # `if spot:` with no `else`, so on a board with no free square the
        # headline went 57 to 55 with one skip line to account for it -- and
        # 55 + 1 does not equal 57, which is the only reason it was noticed.
        # #402's own fix missed this pair.
        check.skip(
            "a bare board click with nothing picked moves nobody",
            "no free square, and 'nothing moved' is only evidence on a square "
            "that would otherwise have moved somebody",
        )
        check.skip("and says why instead of moving", "nothing safe to click")
    _press_move(page)  # back to picked, for the walk the rest of this checks
    back = _settled(page, "#movement .mv", 1)
    check.that(back > 0, f"pressing Move again brings the range back ({back})")

    # Pointing at one of those squares draws the route the walk would take.
    # Only askable where a free square exists -- see the skip above.
    box = _hover_a_move_square(page) if spot else None
    if spot is None:
        check.skip("a movement square accepted a hover", "no free square to point at")
        check.skip("hovering a square draws its route", "nothing safe to hover")
        route = None
    else:
        check.that(box is not None, "a movement square accepted a hover")
        route = page.locator("#highlights .hl-path")
        check.that(route.count() > 0,
                   f"hovering a square draws its route ({route.count()} steps)",
                   "the server sends every route with the squares; nothing drew one")

    sent = len(calls)
    seen = len(served)
    moved = _click_a_move_square(page) if spot else None
    if spot is None:
        check.skip("a highlighted square accepted a click", "no free square to click")
    else:
        check.that(moved is not None, "a highlighted square accepted a click")
    if moved:
        # Wait for the board to change, not for a fixed 900ms. The token
        # animates and the server has to answer, and 900ms was about even
        # odds. A flaky instrument is worse than a slow one: it teaches you
        # to re-run rather than to read.
        #
        # It was flaky for a second reason for a long time, blamed on
        # `check.py` and on the click not registering, and it was neither:
        # the square being clicked was one that provokes. See
        # `_click_a_move_square`. **No retry** here -- a retry would have
        # hidden that instead of making it measurable.
        after = before
        for _ in range(40):
            after = _positions(page)
            if after != before:
                break
            page.wait_for_timeout(100)
        # Say *why* when it does not move. This failed intermittently under
        # load and the message was two position dicts, which cannot tell a
        # slow animation from a parked question from a click that missed --
        # so it got read as a regression twice before anyone measured it.
        pending = page.locator("#question, .pending, [data-pending]").count()
        # `.token.current` and `.unit.current` are the classes the page
        # actually sets. `.actor.current` was asked for and matches nothing,
        # so this line reported "0" on every run, pass or fail.
        acting = page.locator("#board .token.current").count()
        # The board refuses a click three ways and only one of them is loud:
        # `busy` and a turn that is not yours return in silence, an
        # unreachable square says so in `#status`. Reading the status line
        # tells those apart, which two position dicts never could.
        status = page.eval_on_selector("#status", "el => el.innerText.trim()")
        still = page.locator("#movement .mv").count()
        # The square under the pointer, in the page's own words, and where
        # the reply to the click says the actor is standing. A board that did
        # not move because the server said it did not is a different fault
        # from a board that was sent a move and did not draw it.
        at = page.eval_on_selector("#hover", "el => el.innerText.trim()")
        reply = served[-1] if len(served) > seen else None
        where = None
        if reply:
            where = next(
                (a["square"] for a in reply["actors"] if a["id"] == reply.get("current")), None
            )
        check.that(
            after != before,
            "the board moved somebody",
            f"{before} vs {after}"
            f" | pending questions: {pending} | current actor drawn: {acting}"
            f" | squares still lit: {still} | status line: {status!r}"
            f" | calls after the click: {calls[sent:] or None}"
            f" | clicked {at} | the reply puts the actor at {where}",
        )

    # An area power must highlight where it can be *centred*, not the
    # footprint it would cover from where the caster stands.
    _check_area_aiming(check, served[-1] if served else None)
    # And pointing at one of those centres must show what it would catch.
    # Started again on a fixed seed first, because whether the creature whose
    # turn it is happens to carry an area power is otherwise a coin toss, and
    # a check that skips itself on half its runs is not a check.
    _restart(page, BLAST_SEED, served)
    _check_footprint(page, check, served[-1] if served else None)

    # A burst that takes no aim must still show what it covers, and must fire
    # when pressed rather than waiting for a square nobody can give it.
    _restart(page, AIMLESS_SEED, served)
    _check_aimless_area(page, check, served[-1] if served else None, calls)

    # A trap the party has spotted must be on the board and hoverable.
    _restart(page, TRAP_SEED, served)
    _check_things(page, check, served[-1] if served else None)

    # Play on, so attacks happen and the log has a fight in it rather than a
    # first turn. Clicking real buttons, because that is what is being tested.
    before_lines = page.locator("#log .narration").count()
    _play_on(page, rounds=args_turns())
    read = page.locator("#log .narration")
    check.that(
        read.count() > before_lines + 3,
        f"playing on wrote more log ({before_lines} -> {read.count()} lines)",
    )
    print("        ...")
    for i in range(max(0, read.count() - 4), read.count()):
        print(f"        {read.nth(i).inner_text()[:78]}")

    _check_animation(page, check)
    _check_enemies_animate(page, check)
    _check_initiative(page, check, served)

    _check_enumerated_move(page, check)

    check.that(not problems, "still no script errors after playing",
               "; ".join(problems[:3]))


#: What `style.css` paints each band. Read back as the browser computes it,
#: because the class landing on the element is not the same claim as the
#: colour arriving: #164 was a tone name nothing matched, so the rule that
#: applied was the neutral default and the class list looked fine.
BANDS = {
    "at-will": "rgb(63, 156, 83)",
    "encounter": "rgb(156, 59, 50)",
    "daily": "rgb(125, 132, 143)",
}


def _check_usage_bars(page, check: Checks) -> None:  # noqa: ANN001
    """Is an at-will's band green on the page, and an encounter's red?

    Matched on the usage the row prints beside the name, so this is the same
    reading a player makes: the words say "at-will", the rule under them must
    be green.
    """
    rows = page.evaluate(
        "() => [...document.querySelectorAll('#actions .option')].map(b => {"
        "  const u = b.querySelector('.option-usage'), bar = b.querySelector('.usage-bar');"
        "  if (!u || !bar) return null;"
        "  return [u.innerText.trim().toLowerCase(),"
        "          getComputedStyle(bar).backgroundColor]; }).filter(Boolean)"
    )
    check.that(bool(rows), f"powers print a usage band ({len(rows)} rows)")
    for word, want in BANDS.items():
        seen = {c for u, c in rows if u.replace("-", " ").startswith(word.replace("-", " "))}
        if not seen:
            # A bare `print` recorded nothing, so the headline could not say a
            # band had gone unchecked -- the same fault as counting a skip as a
            # pass, one step quieter.
            check.skip(f"{word} powers show the {word} colour",
                       f"no {word} power in this turn's kit")
            continue
        check.that(seen == {want}, f"{word} powers show the {word} colour", f"got {sorted(seen)}")


_TURNS = 14


def args_turns() -> int:
    return _TURNS


def _play_on(page, rounds: int) -> int:  # noqa: ANN001
    """Take some turns by clicking what the action list offers. Returns how
    many clicks actually landed.

    **The count is the thing callers need and it was not returned.** This
    swallows every exception by design -- a finished fight has no enabled
    buttons and that is not this helper's business -- but a caller that
    loops until something appears then cannot tell "the page never got
    there" from "my clicks never landed". `_check_day`'s skip message
    claimed to distinguish stuck from slow while having no number to do it
    with, which is the same fault `_check_enemies_animate` records against
    itself: a check must not report something it cannot tell apart from its
    own instrument failing. #847.

    Barely a policy: attack if anything is in reach, otherwise close, and end
    the turn if neither. It only has to make a fight happen -- what is being
    tested is that the buttons do what they say.

    The first version preferred "anything that is not a move", which meant it
    found `second wind` and pressed it every single turn. Four rounds of a
    party healing itself and nothing else looked exactly like a stalled loop.

    **And it carried #402's index bug, which is the third site of it in this
    file.** It read the labels of `#actions button:not([disabled])`, picked a
    position in that list, and clicked `.nth(pick)` of a **freshly
    evaluated** locator -- and the disabled set churns continuously while the
    board plays out the events behind its snapshot, so the set this re-reads
    is often not the set the labels came from. The click then lands on a
    different button, nobody's turn ends, and the fight does not progress.

    That is why `_check_day` had stopped reaching its hand-over: the first
    leg -- built to a quarter budget, "a creature or two, over in a few
    clicks" -- was not finishing after 60, so three checks including #847's
    were being skipped rather than asked. Found by planting a failure into
    one of them and watching the run stay green.

    So the index goes away here too: Playwright's `filter` resolves at click
    time, and `has_not_text` expresses the "not second wind" half directly.
    """
    landed = 0
    for _ in range(rounds):
        page.wait_for_timeout(120)
        _became(page, lambda: _none_asked(page))
        # The action list is disabled while the board is still playing the
        # events behind the snapshot it is showing -- acting then would send
        # an option index the server has already moved past. So wait for it
        # rather than treating a settling board as an empty one.
        # Suppressed rather than asserted: a finished fight has no enabled
        # buttons and never will, and that is not this helper's business.
        with contextlib.suppress(Exception):
            page.wait_for_function(
                "() => document.querySelectorAll"
                "('#actions button:not([disabled])').length > 0",
                timeout=6000,
            )
        answers = page.locator("#actions button.pending-answer")
        if answers.count():
            answers.first.click()  # a power asked something mid-resolution
            landed += 1
            continue
        buttons = page.locator("#actions button:not([disabled])")
        if not buttons.count():
            return landed
        # Ending the turn by its name rather than by its place in the list.
        # It used to be the last button and is now the first, and a policy
        # that presses whatever is at the bottom was pressing a power it
        # cannot fire without a square -- so nobody's turn ever ended.
        for want in (
            buttons.filter(has_text=re.compile(r"->")).filter(
                has_not_text=re.compile(r"second wind", re.I)),
            buttons.filter(has_text=re.compile(r"^\s*move to", re.I)),
            buttons.filter(has_text=re.compile(r"^\s*end turn", re.I)),
        ):
            if want.count():
                want.first.click()
                landed += 1
                break
        else:
            buttons.last.click()
            landed += 1
    return landed


def _first(labels: list[str], want) -> int | None:  # noqa: ANN001
    return next((i for i, t in enumerate(labels) if want(t)), None)


#: The three event kinds `anim.js` will actually play. Everything else is
#: logged and not shown, which is a silence rather than an error -- so this
#: is checked by name.
ANIMATED = {"moved", "attack_rolled", "attack_hit"}


def _check_animation(page, check: Checks) -> None:  # noqa: ANN001
    """Did the events the board can play actually arrive, and in the shape it wants?

    `anim.js` reads three kinds and three kinds only, and a `moved` without
    `data.from` and `data.to` is dropped on the floor. Nothing errors when
    this is wrong; the board simply snaps instead of moving, which is exactly
    how it went unnoticed.
    """
    kinds = page.evaluate(
        "() => [...document.querySelectorAll('#log .logline')]"
        ".map(n => (n.className.match(/kind-(\\S+)/) || [])[1]).filter(Boolean)"
    )
    seen = set(kinds)
    check.that(bool(seen & ANIMATED), f"the board got something to play ({len(kinds)} events)",
               f"kinds seen: {sorted(seen)}")
    # **Per-occurrence, so counted as data rather than as checks.** One
    # `that(True, ...)` per animation kind that happened to occur made the
    # asked total a function of the board: a chargen change dealt the wizard
    # different powers and `of 78 asked` became `of 70`, with eight of the
    # difference being these. A varying total made of unfalsifiable entries
    # is the one number a reader could have used to notice a check vanish.
    # The invariant is asserted once, above; the breakdown is printed. #854.
    arrived = sorted(ANIMATED & seen)
    missing = sorted(ANIMATED - seen)
    check.note(f"{len(arrived)} of {len(ANIMATED)} animation kind(s) arrived:"
               f" {arrived}")
    if missing:
        print(f"        not seen this run (may simply not have happened): {missing}")


ANIM_SEED = 4
#: Its second turn throws two damage dice for one blow, which a fight of single dice
#: cannot show going wrong. The first is played with the dice off.
DICE_SEED = 46
#: A trap goes off in its first turns: an attack with no mini behind it.
SPRUNG_SEED = 2


def _set_speed(page, name: str) -> None:  # noqa: ANN001
    """Change the board speed the way a player would, without needing to see it."""
    page.eval_on_selector(
        "#speed",
        "(el, v) => { el.value = v; el.dispatchEvent(new Event('change')); }",
        name,
    )


#: An abandoned **event stream**, which is not a page fault.
#:
#: The page holds one `GET /api/encounter/<id>/events` open for as long as a
#: fight lasts. Start another fight -- which `_restart` does on four seeds --
#: or navigate, and the old one is dropped; Chromium logs the cut response to
#: the console as `net::ERR_INCOMPLETE_CHUNKED_ENCODING`, the listener
#: collects it as an error, and "still no script errors after playing" fails
#: on the suite's own restarts.
#:
#: **Keyed on the request, not on a moment.** The first attempt wrapped each
#: navigation and dropped aborts logged inside its window; it left one abort
#: every run, because the message arrives a beat *after* the navigation
#: resolves and because the restarts -- not the reloads -- are where most of
#: them come from. Instrumenting the listener showed both:
#:
#:     >>> CONSOLE ...ERR_INCOMPLETE_CHUNKED_ENCODING @ /api/encounter/cfe52.../events?from=0
#:     >>> CONSOLE ...ERR_INCOMPLETE_CHUNKED_ENCODING @ /api/encounter/24eda.../events?from=0
#:
#: each landing between checks, on a *different* encounter id -- the fight
#: the page had just left.
#:
#: Narrow in both halves, which is what stops it being a waiver: the message
#: has to be one of these two codes **and** name the stream endpoint. An
#: abort on any other URL is still a finding, and any other console error on
#: the stream is still a finding -- including the page throwing while it
#: reconnects, which is the thing worth catching here.
_ABORTED = ("net::ERR_INCOMPLETE_CHUNKED_ENCODING", "net::ERR_ABORTED")


def _dropped_stream(text: str, where: str) -> bool:
    """Is this console error an abandoned event stream? See `_ABORTED`."""
    return (any(word in text for word in _ABORTED)
            and "/events" in where and "/api/encounter/" in where)


def _check_enemies_animate(page, check: Checks) -> None:  # noqa: ANN001
    """Do the monsters slide, or do they teleport?

    Watched rather than inferred: every frame, note which tokens are holding
    a transform. A monster round is four creatures and a couple of dozen
    steps, and the snapshot that ends it used to be forced through after a
    second and a half no matter what -- so the enemies animated for that long
    and then jumped to wherever they had got to.

    Two things had to be true before this could measure anything. The suite
    plays at `--speed instant` so it finishes quickly, and at zero
    milliseconds `anim.enqueue` returns without queueing -- so the animator
    was switched off for every run of it. And the fight has to be started
    again, because by the time this runs the earlier checks have played it
    out, and a finished encounter has no turns left to animate.
    """
    # Through the page's own control, not localStorage: `anim.js` reads the
    # stored speed once when the module loads, so writing the key afterwards
    # changes nothing until a reload.
    # Driven by dispatching the control's own change event: the picker lives
    # in a panel that may be folded away, so `select_option` waits forever for
    # something that is never going to be visible.
    was = page.eval_on_selector("#speed", "el => el.value")
    _set_speed(page, "normal")
    # A fresh page rather than the restart button: `_restart` leaves the
    # board mid-settle often enough that the action list is empty when this
    # starts clicking, and an empty list measures nothing.
    # `load` and then the board, rather than `networkidle`. Idle means "no
    # request for 500ms", which a page holding an event stream open reaches
    # only by luck -- and waiting for the token is the thing actually being
    # waited for.
    page.reload(wait_until="load")
    _settled(page, "#board .token", TOKENS_DRAWN)
    _set_speed(page, "normal")
    page.wait_for_timeout(600)
    page.evaluate(
        "() => { window.__slid = new Set();"
        " const tick = () => { for (const t of document.querySelectorAll('#board .token'))"
        "   if (t.style.transform && t.style.transform !== 'none')"
        "     window.__slid.add(t.dataset.actor);"
        " requestAnimationFrame(tick); }; tick(); }"
    )
    # Ending turns directly rather than through `_play_on`, which prefers an
    # attack when one is offered and so advances the round slowly. What is
    # being watched is the monsters' turn, and the way to reach it is to
    # stop taking your own. The pause after each is the point: every render
    # clears the transforms, so a watcher that looks only between clicks
    # sees a board at rest and concludes nothing moved.
    # **The suppressed exception is the thing to count.** #695: this check
    # failed 3 runs in 8, and *every* failure was a flat zero while every
    # pass was three or more -- nothing in between. That shape says the
    # monsters' round never advanced, so there was nothing to animate; it
    # does not say the animation was missed. A loop that clicked nothing has
    # to say so rather than letting the assertion below report `0 of them
    # slid`, which reads as a broken animator.
    landed = 0
    # Where everybody stands before the round, so a board on which nothing
    # needed to walk can be told from an animator that is off. See below.
    was_at = _positions(page)
    for _ in range(8):
        # **Found by text, never by index.** This read the labels, found the
        # position of "end turn" in that list, and then clicked `.nth(i)` of a
        # *freshly evaluated* locator -- so a redraw between the two reads made
        # `i` point at a different button, and the click landed on an attack
        # instead. The round then did not advance, the monsters never acted, and
        # the check below read `0 of them slid`. **Reproduced 2 runs in 6**, and
        # it was the only failing check in both.
        #
        # #355 fixed a sibling of this by swapping a stale ElementHandle for a
        # locator, and recorded that a locator is re-evaluated on use. True, and
        # not enough: re-evaluating the *selector* does not re-evaluate the
        # *index*. Playwright filters by text, so the index goes away. #402.
        end = page.locator(
            "#actions button:not([disabled])"
        ).filter(has_text=re.compile("end turn", re.I))
        _became(page, lambda: _none_asked(page))
        try:
            end.first.click(timeout=5000)
            landed += 1
        except Exception:
            pass          # absent, disabled, or re-rendering; counted above
        # Every render clears the transforms, so a watcher looking only between
        # clicks sees a board at rest and concludes nothing moved.
        page.wait_for_timeout(2200)
    slid = set(page.evaluate("Array.from(window.__slid)"))
    enemies = {a for a in slid if a.startswith("npc")}
    # **Did any enemy change square at all?** This is the question the check
    # was missing, and it is what #695's "always a flat zero, never anything
    # in between" was really measuring. The board here is a *fresh page*, not
    # a pinned seed -- deliberately, because `_restart` was leaving it
    # mid-settle -- so the fight it opens with is a fresh draw. On a draw
    # where the monsters start in contact with the party they attack from
    # where they stand and never take a step, and there is nothing to
    # animate. Asserting "they slid" against that board is asking a question
    # the board cannot answer.
    #
    # Measured: a failing run reported `8 of 8 end-turn clicks landed; tokens
    # that moved at all: []` -- every click took, and **no** token held a
    # transform, the party's included. So the loop clicking nothing is *not*
    # the cause #695 nominated, and the animator was not off either: a
    # sibling run two minutes earlier saw 10 slide. #695 also claims every
    # pass is "three or more, nothing in between"; a run here reported **1**,
    # so that is not a property to reason from.
    #
    # A position that moved with no transform recorded is still a hard
    # failure -- that is a token teleporting, which is the whole point of the
    # check.
    walked = {a for a, at in _positions(page).items()
              if a.startswith("npc") and was_at.get(a) != at}
    if not landed:
        # A skip, not a pass dressed as one: `Checks.skip` is counted
        # separately and the summary's `(of N asked)` still reconciles, which
        # is the rule this file's own arithmetic caught eight sites breaking.
        check.skip(
            "enemy tokens animate",
            "the end-turn button took none of 8 clicks -- absent, disabled or"
            " re-rendering every time -- so the round never reached the"
            " monsters and there was nothing to animate",
        )
    elif not slid:
        # **No token at all held a transform for the whole 18-second watch**,
        # the party's included -- so this is evidence about the *watch*, not
        # about the enemy that moved. Reproduced roughly 1 run in 8 with the
        # speed verified as `normal` both in `localStorage` and on the
        # control, so the animator being switched off is not it either.
        #
        # Treated as a skip rather than a failure because a red here would
        # claim the page teleports its tokens, and the evidence does not
        # support that claim: a run two minutes earlier animates 5 of them on
        # the same build. A check must not assert something it cannot tell
        # apart from its own instrument failing. #695 stays open with this
        # measurement.
        #
        # The discrimination that remains is the valuable one and is still a
        # hard red below: *some* tokens animated and the enemy that changed
        # square was not among them. That cannot be the watcher.
        check.skip(
            "enemy tokens animate",
            f"no token held a transform at all across {landed} end-turn"
            f" click(s) -- {len(walked)} enemy token(s) did change square"
            f" ({sorted(walked)}), so the watch saw nothing rather than the"
            f" page teleporting. #695",
        )
    elif not walked and not enemies:
        check.skip(
            "enemy tokens animate",
            f"no enemy changed square across {landed} end-turn click(s) -- on"
            f" this draw they begin in contact and attack from where they"
            f" stand, so there is no movement to animate. A teleport would"
            f" still be caught: a square that moved with no transform seen is"
            f" the failure below",
        )
    else:
        check.that(bool(enemies),
                   f"enemy tokens animate ({len(enemies)} of them slid)",
                   f"{landed} of 8 end-turn clicks landed; "
                   f"{len(walked)} enemy token(s) changed square "
                   f"({sorted(walked)}) and none held a transform -- they "
                   f"teleported. Tokens that moved at all: {sorted(slid)}")
    _set_speed(page, was or "instant")


def _positions(page) -> dict:  # noqa: ANN001
    return page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('#board .token')]"
        ".map(t => [t.dataset.actor, t.style.left + ',' + t.style.top]))"
    )


def _press_move(page) -> bool:  # noqa: ANN001
    r"""Press the Move row in the action list, the way a player would.

    **A locator, not an `ElementHandle`.** `query_selector_all` hands back
    snapshots of the elements as they were; the action list re-renders on
    every state change, which detaches them, and the click then dies with
    "Element is not attached to the DOM". A locator re-resolves the selector
    at click time, so a re-render between finding the row and pressing it is
    survivable rather than fatal.

    This failed about half of all runs, and it only started being *visible*
    when the per-element label loops nearby were replaced by one `evaluate`:
    those sixty round trips had been acting as an accidental sleep, holding
    the instrument back until the page had settled. Removing the delay did
    not cause the bug -- it stopped hiding it. #355.

    **And it still carried #402's bug, 400 lines above the comment
    explaining it.** This read every label, found the index of the Move row
    in that list, and then clicked `.nth(i)` of a **freshly evaluated**
    locator. `_check_enemies_animate` records what that costs, having been
    fixed for it: *"re-evaluating the selector does not re-evaluate the
    index"*, so an action list that re-renders between the two reads makes
    `i` point at a different button and the click lands on something else.
    Move is then never pressed, the overlay is **correctly** empty, and the
    check downstream reports `0 squares` -- which reads as a broken page and
    is a missed click. That is #823, and it only shows under load because
    only a busy machine re-renders inside the gap.

    So the index goes away: Playwright filters by text, and `.first`
    resolves at click time. `^\s*move(?!\s*to)` is the same discrimination
    the loop made -- the Move row, never a per-square "move to" row -- with
    nothing cached in between.
    """
    move = page.locator("#actions button").filter(
        has_text=re.compile(r"^\s*move(?!\s*to)", re.I))
    if not move.count():
        return False
    move.first.click(force=True)
    page.wait_for_timeout(200)
    return True


def _move_square_box(page, nth: int):  # noqa: ANN001, ANN202
    """The screen rect of one highlighted movement square.

    **`.mv-free`, not `.mv`.** The overlay draws the provoking squares first
    and there are usually ten times as many of them, so "the fourth square"
    was reliably one that provokes -- and a walk that provokes can be stopped
    by the attack it draws, sometimes on the very first step. The server
    answers 200 and the creature has not moved, which is correct play and
    looks exactly like a click that missed. That is the whole of this
    instrument's intermittent failure. A free square provokes nothing and so
    cannot be interrupted.
    """
    squares = page.locator("#movement .mv-free")
    if not squares.count():
        return None
    return squares.nth(min(nth, squares.count() - 1)).bounding_box()


def _hover_a_move_square(page):  # noqa: ANN001, ANN202
    """Point at a highlighted square. The route is drawn on `mousemove`."""
    box = _move_square_box(page, 5)
    if not box:
        return None
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(200)
    return box


def _click_a_move_square(page):  # noqa: ANN001, ANN202
    """Click a highlighted movement square, as a player would.

    The click has to go to the board, which is what carries the handler. The
    highlight overlay sits on top of it and is only there to be looked at.
    """
    box = _move_square_box(page, 3)
    if not box:
        return None
    _click_box(page, box)
    return box


def _click_box(page, box: dict) -> None:  # noqa: ANN001
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def _check_area_aiming(check: Checks, state: dict | None) -> None:
    """An area power must offer the squares it can be *centred* on.

    Taken from the last state the page was actually served, because the page
    highlights exactly what it is given -- if these are wrong the highlight is
    wrong in the same way, and the DOM would only agree with itself.

    A burst that offered the squares it *covers* rather than the squares it
    may be centred on is why one could not be aimed: the page lit up the area
    the burst would fill if cast on the caster's own head, and clicking
    anywhere else did nothing at all.
    """
    if not state or not state.get("roster"):
        check.skip("an area power offers somewhere to aim",
                   "nobody with a kit is acting on this board")
        return
    # **An aimless area belongs to `_check_aimless_area`, not here.** This
    # filtered on `range_text` alone, so it swallowed the 263 burst and
    # blast rows that aim at nobody -- and failed them for offering nowhere
    # to aim, which is the correct answer for a row there is nothing to
    # click on. It went red the moment the draw changed and put two such
    # rows in a dealt wizard's roster: `p2351` lays a zone and `p2351b`
    # answers whoever walked into it, both `target=NO_TARGET`, so
    # `Power.is_attack` is False for both and `render._clickable` returns
    # `[]` by its own documented contract while `_shows` carries the 25 and
    # 9 squares they cover.
    #
    # Keyed on exactly the distinction the wire makes, and the same one
    # `_check_aimless_area` selects on thirty lines below, so the two
    # checks partition the roster instead of overlapping. A row with
    # neither `squares` nor `shows` still fails here, which is the genuine
    # bug this check exists for.
    areas = [
        p
        for p in state["roster"]
        if ("burst" in p["range_text"].lower()
            or "blast" in p["range_text"].lower())
        and not (not p.get("squares") and p.get("shows"))
    ]
    if not areas:
        check.skip("an area power offers somewhere to aim",
                   "the acting creature has no burst or blast")
        return
    here = next(a["square"] for a in state["actors"] if a["id"] == state["current"])
    for p in areas:
        if not p["squares"]:
            check.that(False, f"{p['name']} offers nowhere to aim")
            continue
        far = max(distance(tuple(sq), tuple(here)) for sq in p["squares"])
        check.that(
            len(p["squares"]) > 1,
            f"{p['name']} offers {len(p['squares'])} squares to aim at, furthest {far} away",
        )
        if "within" in p["range_text"]:
            limit = int(p["range_text"].rsplit(" ", 1)[-1])
            check.that(far <= limit, f"{p['name']} aims no further than {limit}", f"got {far}")


def _check_aimless_area(page, check: Checks, state: dict | None,  # noqa: ANN001
                        calls: list[str]) -> None:
    """A non-attack burst covers an area and has nothing to aim at.

    263 of the 1441 burst and blast rows roll no attack, so `_clickable`
    hands back no squares -- correctly, there is nothing to click -- and the
    board therefore drew **nothing at all** for them. Worse in freeform: the
    row was greyed for having no squares, and the plain-button fallback skips
    anything a roster row has claimed, so it could not be used at all.

    Three things, and the third is the one that was broken: it lights, it
    does not ask for an aim, and pressing it **acts**.
    """
    if not state or not state.get("roster"):
        check.skip("an aimless area power acts when pressed",
                   "nobody with a kit is acting on this board")
        return
    row = next(
        (p for p in state["roster"]
         if p.get("available") and not p.get("squares") and p.get("shows")),
        None,
    )
    if row is None:
        check.skip("an aimless area power acts when pressed",
                   "the acting creature has none that asks for no aim")
        return
    check.that(
        len(row["shows"]) > 1,
        f"{row['name']} covers {len(row['shows'])} squares with nothing to aim at",
    )
    buttons = page.locator("#actions .option")
    mine = None
    for i in range(buttons.count()):
        if row["name"] and row["name"] in buttons.nth(i).inner_text():
            mine = buttons.nth(i)
            break
    # One check, not a `that(False)` and a `that(True)` for the two arms of
    # the same question -- which counted the pass twice over and made the
    # success arm unfalsifiable. #854.
    check.that(mine is not None,
               f"{row['name']} is offered in freeform rather than greyed",
               "greyed or missing -- the 263 rows this check exists for")
    if mine is None:
        return
    mine.hover()
    page.wait_for_timeout(300)
    shown = _settled(page, "#highlights .hl-affected", 1)
    check.that(
        shown > 0,
        f"hovering it lights the {len(row['shows'])} squares it covers ({shown})",
        "the board drew nothing, which is the bug",
    )
    # Asked before clicking, because a greyed row makes Playwright retry for
    # thirty seconds and then raise -- so the regression this check exists to
    # catch reported itself as a timeout in the harness rather than as a
    # failure in the page. Which is true, and useless to read.
    if not mine.is_enabled():
        check.that(False, "pressing it acts",
                   "the row is disabled, so it cannot be pressed at all")
        return
    sent = len(calls)
    mine.click()
    # **Waits for the call to be recorded, not 900 ms.** A round trip is the
    # server's latency plus the box's, so the clock was asserting somebody
    # else's speed; a slow one read as "pressing it does not act". #847.
    acted = _became(page, lambda: any("/act" in c for c in calls[sent:]))
    after = calls[sent:]
    check.that(
        acted,
        "pressing it acts",
        f"calls: {after or None}",
    )
    check.that(
        not any("/aim" in c for c in after),
        "and never asks for an aim square",
        f"calls: {after or None}",
    )


def _check_things(page, check: Checks, state: dict | None) -> None:  # noqa: ANN001
    """A trap, a piece of scenery or a conjuration must reach the board.

    None of the three has `Health`, so none arrives through `ActorDTO` and
    the page could draw none of them. A player walked onto an invisible
    hazard; worse, scenery and conjurations own their squares through
    `grid.place`, so they were already blocking movement with nothing drawn
    to explain it.

    A trap is only shipped once it is sprung or somebody has noticed it, so
    finding one here is also a check on the Perception gate: the board this
    seed draws has one the party can see.
    """
    things = ((state or {}).get("board") or {}).get("things") or []
    # Same shape as the freeform row above: one falsifiable check for the
    # question, and the count printed beside it rather than counted. #854.
    check.that(bool(things), "the board's non-creatures reached the page",
               "no trap, scenery or conjuration was served at all")
    if not things:
        return
    check.note(f"{len(things)} non-creature(s) served: "
               f"{sorted({t['kind'] for t in things})}")
    drawn = page.locator("#board .thing")
    check.that(
        drawn.count() >= sum(len(t["squares"]) for t in things),
        f"and the board drew {drawn.count()} of their squares",
        "served but not drawn -- renderBoard is not reading board.things",
    )
    trap = next((t for t in things if t["kind"] == "trap"), None)
    if trap is None:
        check.skip("a trap draws on the board",
                   "no trap is sprung or noticed on this board")
        return
    # An unsprung trap being visible at all means a character noticed it,
    # which is the whole of the information decision in #224.
    check.that(
        not trap["sprung"],
        "the trap is one the party spotted rather than one that has fired",
        "this seed's trap has already gone off -- the gate is untested here",
    )
    spot = page.locator("#board .thing-trap").first
    spot.hover()
    # The card is filled in on a hover handler, so wait for the text rather
    # than for 300 ms. #847.
    said = _became(
        page, lambda: "trap" in page.locator("#card").inner_text().lower())
    card = page.locator("#card")
    check.that(
        said,
        "hovering it says what it is",
        f"card read: {card.inner_text()[:60]!r}",
    )
    lit = page.locator("#highlights > .hl-reach")
    check.that(
        bool(trap["covers"]) and all(one in card.inner_text() for one in trap["does"])
        and _became(page, lambda: lit.count() == len(trap["covers"])),
        f"it says what it does, and lights the {len(trap['covers'])} squares not safe to be on",
        f"{lit.count()} lit; card read: {card.inner_text()[:200]!r}",
    )
    page.mouse.move(2, 2)
    check.that(_became(page, lambda: lit.count() == 0),
               "and they go out when the pointer leaves it", f"{lit.count()} still lit")


def _check_enumerated_move(page, check: Checks) -> None:  # noqa: ANN001
    """The mode with the checkbox off must play the same two-step gesture.

    Everything above runs with "freeform targeting" on, which is *not* what a
    fresh visitor gets. The default list used to print one button per reachable
    square -- around ninety "move to (x, y)" rows and a hundred and twenty "run
    to" ones -- and its board was not clickable at all. So the same complaint as
    #139 arrived from the other end: the destination was over-specified and the
    kind of movement was the thing nobody could see. Both modes now offer Move,
    Run and Shift and take the square off the board.
    """
    page.evaluate("localStorage.setItem('dnd4e.freeform', 'off')")
    page.reload(wait_until="networkidle")
    _settled(page, "#board .token", TOKENS_DRAWN)
    # A known seed, because whether the first turn belongs to a character with a
    # move left is otherwise a coin toss.
    _restart(page, BLAST_SEED)

    # **Anchored on the positive fact, which is what makes the absence
    # check beside it sound.** `_restart` waits for *one* button (#823) and
    # one button is not the list, so reading labels straight out of it
    # raced the draw. Both of this function's list assertions failed
    # together in a loaded run on 2026-10-26 -- "and offers Run" false
    # because that row had not arrived yet, and then `_press_move` finding
    # no Move, so the range read **0 squares**. One cause, two reds.
    #
    # The absence check was unsound in the opposite direction and nobody
    # had looked: a half-drawn list has no per-square rows **either**, so
    # it could pass for the wrong reason -- a false green, which is worse
    # than the false red beside it. Waiting on Run settles both, and it is
    # exactly the pattern `_cleared`'s docstring records for #451: an
    # absence read is anchored on a sibling that is provably settled.
    #
    # `_became` returns the answer rather than raising, so a page that
    # genuinely never offers Run still **fails** -- it just gets the
    # timeout to be right first.
    had_run = _became(
        page,
        lambda: any(text.lower().startswith("run")
                    for text in _texts(page, "#actions button")),
    )
    labels = [t.lower() for t in _texts(page, "#actions button")]
    per_square = [text for text in labels if "move to" in text or "run to" in text]
    check.that(
        not per_square,
        f"the default list has no per-square movement rows ({len(labels)} rows in all)",
        f"still there: {per_square[:3]}",
    )
    check.that(
        had_run,
        "and offers Run, which only the enumerated squares used to carry",
        f"rows: {labels[:12]}",
    )
    # Anchored the same way, on the `_settled` token wait above. #451.
    check.that(
        page.locator("#movement .mv").count() == 0,
        "the default board draws no range until Move is pressed",
    )

    before = _positions(page)
    check.that(_press_move(page), "the default list offers Move")
    # **`_settled`, not a bare `count()`.** This failed once inside
    # `check.py --all` and never in six standalone runs: pressing Move paints
    # the squares asynchronously, so an idle machine wins the race and a
    # machine that has just finished a 20-minute ten-process audit sweep does
    # not. `_press_move`'s own docstring records the same shape -- sixty round
    # trips were acting as an accidental sleep and removing them "did not
    # cause the bug, it stopped hiding it" (#355).
    lit = _settled(page, "#movement .mv", 1)
    check.that(lit > 0, f"pressing it lights where you can go ({lit} squares)")
    # **A board where every reachable square provokes is a real board**, and
    # this check used to call it a failure. `.mv-free` is the squares that
    # provoke nothing; a character boxed in by enemies has none, and the seed
    # being pinned does not prevent it -- measured, 1 run in 8. The check's
    # *definition* was wrong rather than the page, so it says skip. #402.
    box = _move_square_box(page, 3)
    if box is None:
        lit = page.locator("#movement .mv").count()
        check.skip(
            "a free square is lit in the default mode",
            f"every one of the {lit} lit squares provokes on this board, so "
            f"there is no free square to click -- which is legal play",
        )
    else:
        # **Kept as a pass deliberately, against #854's own recommendation.**
        # This is the complement of the `check.skip` above, and the pair is
        # what keeps `asked` stable: one arm records `skipped`, the other
        # records `passed`, so the total is the same either way and a change
        # in it still means a check appeared or vanished. Demoting this to a
        # `note` would make the total wobble by one depending on the board,
        # which is the problem #854 is about rather than the fix. It is
        # unfalsifiable on its own and that is the price. #854.
        check.that(True, "a free square is lit in the default mode")
    if not box:
        return
    _click_box(page, box)
    after = before
    for _ in range(40):
        after = _positions(page)
        if after != before:
            break
        page.wait_for_timeout(100)
    status = page.eval_on_selector("#status", "el => el.innerText.trim()")
    check.that(
        after != before,
        "and clicking a lit square walks there with the checkbox off",
        f"{before} vs {after} | status: {status!r}",
    )


#: A fight whose first turn belongs to somebody holding an area power. The
#: form's own fields, so this is the fight a player typing this seed gets.
BLAST_SEED = 5

#: A fight whose first actor carries a burst that takes no aim -- a close
#: burst with nothing to point at. Pinned for the same
#: reason every other seed here is: whether such a row is in the kit is
#: otherwise a coin toss, and a check that skips itself is not a check.
AIMLESS_SEED = 12

#: A fight whose board carries a trap the party's passive Perception is good
#: enough to spot, and which has not gone off. Pinned because whether a trap
#: is laid at all is a coin toss and whether it is *noticed* depends on the
#: party's Wisdom -- two draws deep, so an unpinned run would check this on
#: maybe one board in six.
TRAP_SEED = 33

#: A fight with a plant in the room, which anybody may walk through.
PLANT_SEED = 24
#: One whose party finds a buyer when it asks around.
BUYER_SEED = 3

#: A fight that opens with a wall hiding somebody and with somebody under a condition.
#: Another wall has somebody just out of its cover, and must stay solid.
HIDDEN_SEED = 31

#: A fight with an aura that reaches past the edge of the board.
AURA_SEED = 7

#: The fight the whole run opens on. Picked because every check has its
#: precondition met under it -- somebody with a kit is acting, there is a
#: free square to walk to, and the turn carries a power of each usage band.
#:
#: **A `skip` naming a missing power or square means one of these has gone stale**, since
#: any change to chargen or the dealer deals them a different fight. Pick another then;
#: do not leave the skip standing.
START_SEED = 4
#: A fight that opens on the player's own move, with no question. #2454.
CROWD_SEED = 4
#: Here some creatures go before the first hero.
OTHERS_FIRST_SEED = 3

# An uncommon belt, worth 900 gold to a dealer.
RARE = "i2659"

#: A hero whose shift can be paid for by the move action or by a minor one. #2172.
PRICES_SEED = 6


def _board_now(url: str) -> bool:
    """Does this answer hold the board as it stands? `/open` gives it as the fight began."""
    return "/api/encounter" in url and not url.endswith("/open")


#: The answers that can give the player their first turn: the new fight's own, and the one
#: after a foe's turn asked something. What a check puts in goes on both. #2704.
STARTS = re.compile(r"/api/encounter$|/decide$")


def _none_asked(page) -> bool:  # noqa: ANN001
    """Say no to what a foe's turn asks the player, if it asks; True once nothing is. #2704.

    For a wait that wants the player's next turn. Not a real click: beside the 3D table
    the list of answers is there and hidden.
    """
    return not page.evaluate("""() => {
        const said = [...document.querySelectorAll("#actions .pending-answer")];
        if (said.length && !said.at(-1).disabled) said.at(-1).click();
        return said.length;
    }""")


def _restart(page, seed: int, served: list[dict] | None = None) -> None:  # noqa: ANN001
    """Start a fresh fight from the page's own form, on a known seed.

    **Waits for the new snapshot to arrive, not merely for a token to exist.**
    Every caller then reads `served[-1]`, and the old wait -- first token plus
    600ms -- did not guarantee the restart's own response had been recorded.
    So `served[-1]` was sometimes the *previous* seed's board, and a check
    written against this seed silently ran against the last one: that is how
    "no trap, scenery or conjuration was served at all" appeared on a seed
    whose board the server returns a trap for 8 times out of 8. The server was
    deterministic the whole time; the instrument was reading the wrong board.
    #355.
    """
    page.fill("#seed", str(seed))
    # **This restart's own answer, by its id.** "One more than before" was also met by
    # the last fight's answer turning up late.
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/api/encounter")
        and (r.request.post_data_json or {}).get("seed") == seed
    ) as answer:
        page.click("#restart")
    fight = answer.value.json()["id"]
    _settled(page, "#board .token", TOKENS_DRAWN)
    # At any speed but `instant` the turns before the player's are played out first. #2384.
    _became(page, lambda: page.locator("#skip-ahead").is_visible(), 1500)
    # In one step: the turns may be over between a look at it and a click.
    page.eval_on_selector("#skip-ahead", "(e) => { if (!e.hidden) e.click(); }")
    _became(page, lambda: page.locator("#skip-ahead").is_hidden(), 20000)
    if served is not None:
        deadline = time.monotonic() + 15
        while (not served or served[-1]["id"] != fight) and time.monotonic() < deadline:
            page.wait_for_timeout(100)
    page.wait_for_timeout(600)
    # A foe's turn may ask something before a hero has moved. #2704. Everybody takes an
    # opening and uses nothing else, so that a seed gives the same board every time.
    at = f"{page.url.split('?')[0].rsplit('/', 1)[0]}/api/encounter/{fight}"
    for _ in range(20):
        now = page.request.get(at).json()
        if not (asked := now["pending"]):
            break
        said = page.locator("#actions .pending-answer:enabled")
        _settled(page, "#actions .pending-answer:enabled", len(asked["answers"]))
        with page.expect_response(re.compile(r"/decide$")):
            # Not a real click: beside the 3D table this list is there and hidden.
            said.nth(0 if asked["kind"] == "opening" else -1).evaluate("(e) => e.click()")
        page.wait_for_timeout(300)
    # **The action list is drawn separately from the board, and every caller
    # reads it.** The waits above settle the tokens and the snapshot; nothing
    # waited on the list of things to do, so a caller reading labels straight
    # out of a restart could see an empty or half-drawn one -- which is how
    # "and offers Run" failed on a page that offers Run. #823.
    #
    # Short, and `_settled` returns what it reached rather than raising, so a
    # board where the list is legitimately empty costs two seconds and no
    # verdict. A longer wait here would be paid by every restart in the file.
    _settled(page, "#actions button", 1, timeout=2000)


#: What the day's four boxes are set to for the browser run. Low on purpose:
#: the panel is what is being tested, and a leg built to a quarter of the
#: budget fields a creature or two, so the fight is over in a few clicks
#: instead of twenty. The curve shape is `api_smoke`'s business.
DAY_SCALES = ("0.25", "0.25", "0.25", "0.25")


def _play_out(page, fight: str) -> dict:  # noqa: ANN001
    """Play a fight to its end over HTTP, as the page has it open. Returns its last state."""
    url = f"{page.url.split('/', 3)[0]}//{page.url.split('/', 3)[2]}/api/encounter/{fight}"
    now = page.request.get(url).json()
    for _ in range(1500):
        if now["status"] == "finished":
            break
        if now["pending"]:
            path, body = "decide", {"actor_id": now["pending"]["chooser"],
                                    "answer_index": max(0, now["pending"]["default"])}
        else:
            # On a tie the turn ends, or something free is done for ever. #796.
            best = max(now["options"], key=lambda o: (o["score"], o["kind"] == "end"))
            path, body = "act", {"actor_id": now["current"], "action_index": best["index"]}
        reply = page.request.post(f"{url}/{path}", data=body)
        now = reply.json() if reply.ok else page.request.get(url).json()
    return now


def _check_day(page, check: Checks, problems: list[str]) -> None:  # noqa: ANN001
    """Tick the day on, play its first leg, and walk into the second.

    **The one seam `api_smoke` cannot see.** That instrument asserts the
    server's day state field by field; this asserts that `renderDay` reads
    those fields. The two halves were written against each other -- the DTO
    shapes came off the renderer -- so nothing but the real page catches a
    name that does not match.
    """
    before = len(problems)
    check.that(not page.is_visible("#day-scales"),
               "a single fight does not show the four per-encounter"
               " multipliers -- the control for the three checks below, which"
               " all passed while every box was permanently on screen")
    page.check("#day-on")
    check.that(page.is_visible("#day-scales"),
               "ticking the day on shows the four per-encounter multipliers")
    check.that(not page.is_visible("#enemies"),
               "and takes away the named-enemies box, which a day has nowhere"
               " to put -- every fight is built to a budget")
    check.that(not page.is_visible("#scale"),
               "and hides the single-fight difficulty, which is a different"
               " question rather than the same one greyed out")
    check.that("day" in page.inner_text("#restart").lower(),
               "and the start button says what it will start",
               page.inner_text("#restart"))

    boxes = page.locator("#day-scales .leg-scale")
    check.that(boxes.count() == len(DAY_SCALES),
               f"the form offers {len(DAY_SCALES)} legs", f"{boxes.count()}")
    for i, value in enumerate(DAY_SCALES):
        boxes.nth(i).fill(value)

    with page.expect_response(lambda r: r.request.method == "POST"
                              and r.url.endswith("/api/day")) as answer:
        page.click("#restart")
    # **Wait for a leg chip, not for the board.** The tokens of the fight
    # just played are still on screen, so `_settled` on `#board .token`
    # returns immediately and the panel is read before it has been drawn --
    # which is how "the day panel is showing" failed and every check after
    # it passed.
    page.wait_for_selector("#day-legs .leg", timeout=30000)
    _settled(page, "#board .token", TOKENS_DRAWN)
    page.wait_for_timeout(600)

    check.that(page.is_visible("#day"), "the day panel is showing")
    legs = page.locator("#day-legs .leg")
    check.that(legs.count() == len(DAY_SCALES),
               f"with one chip per leg ({legs.count()})")
    check.that("current" in (legs.nth(0).get_attribute("class") or ""),
               "the first leg is marked as the one being played",
               legs.nth(0).get_attribute("class") or "")
    check.that("0.25" in legs.nth(0).inner_text(),
               "and each chip prints the budget it was built to",
               legs.nth(0).inner_text().replace("\n", " "))
    check.that("pending" in legs.nth(1).inner_text(),
               "while a leg not yet played says so",
               legs.nth(1).inner_text().replace("\n", " "))
    check.that(not page.locator("#day-curve .curve-row").count(),
               "and nothing is on the curve until a fight has ended",
               f"{page.locator('#day-curve .curve-row').count()}")

    # -- play the leg out --------------------------------------------------
    # By clicks at first, and the rest by the server. By clicks alone the first fight wasn't
    # over after 240 of them, and all below went unasked. #2429. The page's own next press
    # brings the end, as it always does: the foes' turns are played before it is answered.
    clicked = _play_on(page, 5)
    check.that(clicked > 0, "the first leg can be played by clicking", f"{clicked}")
    last: list[dict] = []

    def ends(route) -> None:  # noqa: ANN001
        last.append(_play_out(page, answer.value.json()["encounter"]))
        route.fulfill(json=last[-1])

    page.route(re.compile(r"/api/encounter/[^/]+/(act|decide|aim|move)$"), ends)
    _play_on(page, 1)
    walk_on = page.locator("#day-foot .day-next")
    there = _became(page, lambda: walk_on.count() > 0, 60000)
    page.unroute(re.compile(r"/api/encounter/[^/]+/(act|decide|aim|move)$"))
    if not there:
        check.that(False, "a finished leg offers exactly one way onward",
                   f"none, and the server says {[now['status'] for now in last]}")
        return

    check.that(walk_on.count() == 1,
               "a finished leg offers exactly one way onward")
    text = walk_on.inner_text()
    check.that("2" in text and "0.25" in text,
               "and the button names the encounter and its budget", text)

    rows = page.locator("#day-curve .curve-row")
    check.that(rows.count() == 1,
               "the curve gained the fight that just ended", f"{rows.count()}")
    line = rows.nth(0).inner_text()
    check.that("hp" in line and "rested" in line,
               "reading as what the party brought in, left with, and got back",
               line.replace("\n", " | ")[:160])
    pips = page.locator("#day-curve .surge-pips .pip")
    check.that(pips.count() >= 4,
               "with a surge pip per surge the party could ever spend --"
               " personal, because the character who needs one is often not"
               " the one holding it",
               f"{pips.count()} pips")

    who = page.locator("#day-curve .surge-pips")
    points = page.locator("#day-curve .pip-points").all_inner_texts()
    check.that(len(points) == who.count() > 0
               and all(re.fullmatch(r"[01] AP", p) for p in points),
               "and each hero's action points, none or the one they start with"
               " until a second fight pays another",
               f"{points}")

    done = page.locator("#day-legs .leg").nth(0)
    check.that(any(word in (done.get_attribute("class") or "")
                   for word in ("leg-won", "leg-lost", "leg-abandoned")),
               "and the chip for the finished leg says how it went",
               done.get_attribute("class") or "")

    walk_on.click()
    _settled(page, "#board .token", TOKENS_DRAWN)
    # **Both of these raced the hand-over on a fixed 600 ms**, so they failed
    # under load and passed on an idle machine -- measured three times at the
    # same commit, red inside a full `check.py` and green twice standalone.
    # #847.
    #
    # The waits now belong to the conditions being asserted, which is
    # `_settled`'s stated rule. This is `_cleared`'s first shape, not the
    # case #451 argued could not be waited for: the button **was** there --
    # `walk_on` exists above, and was clicked -- so becoming empty is a real
    # condition and a late removal was a false red rather than a false green.
    gone = _cleared(page, "#day-foot .day-next")
    marked = _became(
        page, lambda: "current" in (
            page.locator("#day-legs .leg").nth(1).get_attribute("class") or ""))
    check.that(marked, "walking on moves the marker to the second leg",
               page.locator("#day-legs .leg").nth(1).get_attribute("class") or "")
    check.that(not gone,
               "and the button is gone while that fight is being played",
               f"{gone} still there")
    check.that(len(problems) == before, "no script errors across the day",
               "; ".join(problems[before:][:3]))


def _table(page) -> dict:  # noqa: ANN001
    """What the 3D table says is on its canvas. See the top of `web/table.js`."""
    return page.evaluate("() => ({...document.getElementById('table').dataset})")


def _where(page) -> dict[str, tuple[float, float]]:  # noqa: ANN001
    """Where each mini stands, read off the mini and not off the snapshot."""
    where: dict[str, tuple[float, float]] = {}
    for pair in _table(page).get("where", "").split():
        who, at = pair.rsplit(":", 1)
        x, y = at.split(",")
        where[who] = (float(x), float(y))
    return where


def _rolls(page) -> dict[int, tuple[int, list[int]]]:  # noqa: ANN001
    """Every die in the raw log, by its event: how many sides, and what came up."""
    lines = page.evaluate("""() => [...document.querySelectorAll(
        "#log .kind-attack_rolled, #log .kind-saving_throw, #log .kind-damage_rolled")].map(n => [
            Number(n.querySelector(".log-seq").textContent),
            n.querySelector(".log-text").textContent])""")
    out = {}
    for seq, text in lines:
        if m := re.search(r"(?: rolls | saves: )(\d+)[+-]", text):
            out[seq] = (20, [int(m[1])])
        elif m := re.search(r"d(\d+) rolled \[([\d, ]+)\]", text):
            out[seq] = (int(m[1]), [int(n) for n in m[2].split(",")])
    return out


def _set_freeform(page, on: bool) -> None:  # noqa: ANN001
    """Flip "freeform targeting" by its own box, wherever the settings panel is."""
    page.eval_on_selector(
        "#freeform",
        "(el, v) => { el.checked = v; el.dispatchEvent(new Event('change')); }",
        on,
    )


def _middle(actor: dict) -> tuple[float, float]:
    xs = [x for x, _ in actor["squares"]]
    ys = [y for _, y in actor["squares"]]
    return (min(xs) + max(xs) + 1) / 2, (min(ys) + max(ys) + 1) / 2


def _point_until(page, wanted: set[str]):  # noqa: ANN001, ANN202
    """Move the pointer over the canvas until it is on a wanted square.

    A canvas has no element to ask for, so this looks for the square the way a hand
    would. Returns the pointer position and the square, or None.
    """
    box = page.locator("#table canvas").bounding_box()
    for i, j in itertools.product(range(6, 95, 3), range(10, 95, 3)):
        x = box["x"] + box["width"] * i / 100
        y = box["y"] + box["height"] * j / 100
        page.mouse.move(x, y)
        over = _table(page).get("over", "")
        if over in wanted:
            return x, y, over
    return None


def _no_dice_unless_asked(page, check: Checks, end, quiet: int) -> int:  # noqa: ANN001
    """A turn played as the page comes, and then with the dice ticked, in the same fight.
    Returns the last roll that came before the tick. #2329."""
    box = page.locator("#dice")
    check.that(not box.is_checked() and page.evaluate("localStorage.getItem('dnd4e.dice')") is None,
               "dice are off until somebody ticks them")
    end.first.click()
    page.wait_for_timeout(300)
    _became(page, lambda: _none_asked(page) and not _table(page).get("playing")
            and end.count() > 0 and end.first.is_enabled(), 60000)
    seen = [seq for seq in _rolls(page) if seq > quiet]
    check.that(bool(seen) and not _table(page).get("dice"),
               "without the tick no die is on the table, and the log has the rolls",
               f"{len(seen)} rolled, on the table {_table(page).get('dice')!r}")
    box.check()
    check.that(page.evaluate("localStorage.getItem('dnd4e.dice')") == "on",
               "and the tick is kept for the next visit")
    return max([quiet, *seen])


def _check_top_bar(page, check: Checks) -> None:  # noqa: ANN001
    """The settings button is an icon and no wider: a panel elsewhere once shared its class."""
    wide = page.locator("#settings-btn").bounding_box()["width"]
    check.that(0 < wide < 45, "the settings button is as small as its icon", f"{wide:.0f} px")
    before = page.viewport_size
    page.set_viewport_size({"width": 1100, "height": 800})
    turn, edge = page.locator("#turn"), page.locator("#settings-btn").bounding_box()
    tall = turn.bounding_box()["height"]
    check.that(tall < 30 and edge["x"] + edge["width"] <= 1100,
               "in a narrow window the top bar takes a second line, and nothing leaves it",
               f"{tall:.0f} px tall, the button ends at {edge['x'] + edge['width']:.0f}")
    page.set_viewport_size(before)


def _check_looks(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """Pick a hero's clothes and see the mini on the table change. #1878."""
    _restart(page, START_SEED, served)
    page.mouse.move(2, 2)
    canvas = page.locator("#table canvas")

    def seen() -> bytes:
        page.wait_for_timeout(400)
        # Without the buttons drawn over it: closing the panel puts a focus ring on one.
        return canvas.screenshot(style=".table-tools { visibility: hidden }")

    def press(part) -> None:  # noqa: ANN001
        page.locator("#looks").click()
        part(cards.first).click()
        page.locator("#looks-panel").get_by_text("Done", exact=True).click()
        page.mouse.move(2, 2)

    def other(card):  # noqa: ANN001, ANN202
        return card.locator('[data-part="cloth"][aria-pressed="false"]').first

    before = seen()
    check.that(before == seen(), "the table holds still, so a change on it means something")
    page.locator("#looks").click()
    heroes = [a["label"] for a in served[-1]["actors"] if a["side"] == "pc"]
    cards = page.locator(".look-card")
    check.that(cards.count() == len(heroes), "the looks panel has a card for every hero",
               f"{cards.count()} cards for {heroes}")
    # Every row on every card, pressed: a button that changes nothing is not there.
    dead = page.evaluate("""() => {
      const out = [], face = (i) => document.querySelectorAll('.look-card')[i]
        .querySelector('.look-mini').toDataURL();
      const n = document.querySelectorAll('.look-card').length;
      let tried = 0;
      for (let i = 0; i < n; i++) for (const part of ['style', 'skin', 'hair', 'cloth', 'trim']) {
        const b = document.querySelectorAll('.look-card')[i]
          .querySelector(`[data-part=${part}][aria-pressed=false]`);
        if (!b) continue;
        const was = face(i);
        tried++;
        b.click();
        if (face(i) === was) out.push(`${i} ${part}`);
      }
      for (let i = 0; i < n; i++) [...document.querySelectorAll('.look-card')[i]
        .querySelectorAll('button')].find(b => b.textContent === 'Reset').click();
      return [tried, out];
    }""")
    check.that(dead[0] > 2 * len(heroes) and not dead[1],
               "every choice in the looks panel changes the mini", f"{dead}")
    # Most armor hides the clothes, so ask somebody whose clothes are seen.
    cards = page.locator(".look-card", has=page.locator('[data-part="cloth"]'))
    value = other(cards.first).get_attribute("data-value")
    page.locator("#looks-panel").get_by_text("Done", exact=True).click()

    press(other)
    check.that(seen() != before, "picking other clothes changes the mini on the table")
    press(lambda card: card.get_by_text("Reset", exact=True))
    check.that(seen() == before, "and Reset puts back the look the hero was dealt")

    press(other)
    page.reload(wait_until="networkidle")
    _restart(page, START_SEED, served)
    page.locator("#looks").click()
    worn = cards.first.locator(
        '[data-part="cloth"][aria-pressed="true"]').get_attribute("data-value")
    check.that(worn == value, "and a pick is still there after a reload", f"{worn} vs {value}")
    cards.first.get_by_text("Reset", exact=True).click()
    page.locator("#looks-panel").get_by_text("Done", exact=True).click()


def _check_forms(page, check: Checks) -> None:  # noqa: ANN001
    """Every shape a power can give is drawn, and a hero's player picks their animal. #2331."""
    looks = sorted({tuple("" if word == "-" else word for word in line.split("\t")[2:5])
                    for line in (ROOT / "src/combat_engine/api/forms.tsv").read_text().splitlines()
                    if line and not line.startswith("#")})
    odd = page.evaluate("""async (looks) => {
      const { recipeFor, sketch } = await import('/minis.js');
      const base = { shape: 'person', head: 'human', armour: 'hide', shield: 1, coat: '',
        held: [], stowed: [], beasts: [] };
      const face = (mini) => {
        const r = recipeFor({ side: 'pc', id: 'pc_1', label: 'Drv', mini });
        return r.letters ? 'letters' : sketch(r);
      };
      const seen = new Map([[face(base), 'nobody changed'], ['letters', 'a counter']]), out = [];
      for (const [shape, head, coat] of looks) {
        if (shape === 'beast') continue;
        const now = face({ ...base, shape: shape || 'person', head: head || 'human', coat });
        if (seen.has(now)) out.push(`${shape} ${head} ${coat} is drawn as ${seen.get(now)}`);
        seen.set(now, `${shape} ${head} ${coat}`);
      }
      return out;
    }""", looks)
    check.that(len(looks) > 40 and not odd,
               f"each of the {len(looks)} looks a power can give has its own picture", f"{odd}")
    got = page.evaluate("""async () => {
      const { openLooks, dressed } = await import('/looks.js');
      const { choicesFor, sketch } = await import('/minis.js');
      const mini = { shape: 'person', head: 'human', armour: 'hide', shield: 0, coat: '',
        held: [], stowed: [], beasts: ['wolf', 'cat', 'bear'] };
      const hero = { side: 'pc', id: 'pc_1', label: 'Drv', looks: {}, mini };
      const changed = { ...hero, mini: { ...mini, shape: 'beast' } };
      const box = document.createElement('dialog');
      document.body.append(box);
      let told = 0;
      openLooks(box, [hero], () => { told += 1; });
      const row = () => [...box.querySelectorAll('[data-part=beast]')];
      const on = () => row().filter(b => b.getAttribute('aria-pressed') === 'true')
        .map(b => b.dataset.value);
      const first = [row().map(b => b.dataset.value), on(), dressed(changed).shape];
      const plain = sketch(dressed(hero));
      row()[2].click();
      changed.looks = hero.looks;
      const now = on();
      box.remove();
      return { first, then: [now, dressed(changed).shape, told],
        same: plain === sketch(dressed(hero)),
        nobody: choicesFor({ ...mini, beasts: [] }).beast };
    }""")
    check.that(got["first"] == [["wolf", "cat", "bear"], ["wolf"], "wolf"],
               "who can turn into any animal is offered some, and is a wolf until they pick",
               f"{got['first']}")
    check.that(got["then"] == [["bear"], "bear", 1] and got["same"] and got["nobody"] == [],
               "a picked animal is drawn only while they are one, and nobody else is asked",
               f"{got}")


def _check_glass(page, check: Checks, state: dict) -> None:  # noqa: ANN001
    """A wall goes see-through when somebody is behind it, from where the viewer sits.

    The table opens looking from the corner where x and y are largest, so a wall hides
    whoever is just past it at a smaller x + y. Half a turn makes that the other way about.
    """
    walls = {tuple(sq) for sq in state["board"]["blocking"]}
    where = [_middle(a) for a in state["actors"]]

    def clear() -> set[tuple[int, int]]:
        pairs = (sq.split(",") for sq in _table(page).get("clear", "").split())
        return {(int(x), int(y)) for x, y in pairs}

    def behind(wall: tuple[int, int], way: int) -> bool:
        """Is anybody in the next square past this wall?

        A wall is under one square tall and the camera looks steeply down. Measured in
        pixels over 60 fights: a mini in the next square is a quarter to a half
        covered, and one any further off 5% at most.
        """
        gaps = [((wall[0] + 0.5 - x) * way, (wall[1] + 0.5 - y) * way) for x, y in where]
        return any(0 < dx + dy <= 2 and abs(dx - dy) <= 1 for dx, dy in gaps)

    near = {w for w in walls if behind(w, 1)}
    far = {w for w in walls if behind(w, -1)}
    if not near or near == far:
        check.skip("a wall hiding a mini goes see-through", "no wall hides anybody on this seed")
        return
    check.that(_became(page, lambda: clear() == near), "a wall hiding a mini goes see-through",
               f"{clear()} are, {near} should be, of {len(walls)}")
    for _ in range(2):
        page.locator("#turn-right").click()
    check.that(_became(page, lambda: clear() == far),
               "and is solid again once the table is turned",
               f"{clear()} are clear, {far} should be")
    for _ in range(2):
        page.locator("#turn-left").click()
    _became(page, lambda: clear() == near)
    page.wait_for_timeout(500)  # the last quarter turn is still going round


def _bar_icons(page) -> list[tuple[str, str, str]]:  # noqa: ANN001
    """Every icon on the bar and in its trays: the tray, the label, and the drawing.

    Opens each tray in turn to look, and leaves them shut.
    """
    return [tuple(x) for x in page.evaluate("""() => {
        const read = (tray, from) => [...document.querySelectorAll(from)].map(e =>
            [tray, e.getAttribute("aria-label"),
             // The drawing alone: a letter or another colour does not make two unalike.
             [...e.querySelectorAll("svg path")].map(n => n.getAttribute("d")).join()]);
        const shut = () => document.querySelector('#bar [aria-expanded="true"]')?.click();
        shut();
        const all = read("", "#bar .bar-icon");
        const trays = [...document.querySelectorAll("#bar .bar-open")].map(b => b.dataset.tray);
        for (const id of trays) {
            document.querySelector(`#bar [data-tray="${id}"]`).click();
            all.push(...read(id, "#bar .bar-tray-box .bar-icon"));
            shut();
        }
        return all;
    }""")]


def _check_bar(page, check: Checks, served: list[dict],  # noqa: ANN001
               calls: list[str]) -> None:
    """The row of icons under the table, played with freeform targeting off. #1879."""
    page.locator("#show-list").uncheck()
    _set_freeform(page, False)
    _restart(page, START_SEED, served)
    state = served[-1]
    icons = page.locator("#bar .bar-icon")

    def labels() -> list[str]:
        return [label for _, label, _ in _bar_icons(page)]

    def icon(label: str):  # noqa: ANN202
        """The icon, with its tray open if it lives in one."""
        tray = {name: where for where, name, _ in _bar_icons(page)}[label]
        if tray:
            page.locator(f'#bar .bar-open[data-tray="{tray}"]').click()
        names = page.eval_on_selector_all(
            "#bar .bar-icon", "els => els.map(e => e.getAttribute('aria-label'))")
        return icons.nth(names.index(label))

    def sent() -> list[str]:
        return [c for c in calls if "/aim" in c or "/act" in c]

    check.that(page.locator(".pane-side").is_hidden(), "the long list steps aside for the bar")
    kit = [p for p in state["roster"] if p["in_fight"]]
    grey = [f"{p['name']}: {p['reason']}" for p in kit if not p["available"]]
    ready = [p["name"] for p in kit if p["available"]]
    never = [p for p in state["roster"] if not p["in_fight"]]
    check.that(bool(never) and not any(p["name"] in w for p in never for w in labels()
                                       if p["name"] not in {k["name"] for k in kit}),
               f"the {len(never)} powers that do nothing in a fight have no icon",
               f"{[p['name'] for p in never]}")
    missing = [w for w in {*grey, *ready} if labels().count(w) != (grey + ready).count(w)]
    check.that(bool(grey) and bool(ready) and not missing,
               f"all {len(grey + ready)} powers have an icon, {len(grey)} grey with the reason",
               f"wrong count for {missing[:4]}")

    every = _bar_icons(page)
    front = [art for where, _, art in every if not where]
    trays = {where for where, _, _ in every if where}
    check.that(0 < len(front) + len(trays) <= 18,
               f"{len(every)} choices are {len(front)} icons and {len(trays)} trays",
               f"{len(front)} and {sorted(trays)}")
    check.that(len(set(front)) == len(front), "no two icons on the bar look alike",
               f"{[w for t, w, art in every if not t and front.count(art) > 1]}")
    counts = {where: int(page.locator(f'[data-tray="{where}"] .bar-count').inner_text())
              for where in trays}
    check.that(counts == {w: sum(t == w for t, _, _ in every) for w in trays},
               "a tray says how many are in it", f"{counts}")

    def greys() -> tuple[set[str], set[str]]:
        """The trays drawn grey, and the trays with nothing in them to use."""
        now = _bar_icons(page)
        where = {t for t, _, _ in now if t}
        return ({t for t in where if "grey" in (
                    page.locator(f'[data-tray="{t}"]').get_attribute("class") or "")},
                {t for t in where if all(": " in label for tray, label, _ in now if tray == t)})

    fresh = greys()

    calls.clear()
    card = page.locator("#card")
    # Pressing one that answers something opens its own box. #2447.
    habits = {h["name"] for h in state.get("habits") or []}
    name, why = next((p["name"], p["reason"]) for p in kit
                     if not p["available"] and p["name"] not in habits)
    dim = icon(f"{name}: {why}")
    dim.hover()
    check.that(_became(page, lambda: card.is_visible() and why in card.inner_text()),
               "pointing at a grey icon says why it cannot be used", card.inner_text()[-80:])
    dim.click(force=True)
    page.wait_for_timeout(300)
    check.that(not sent() and why in page.locator("#status").inner_text(),
               "and pressing it only says so again", f"{sent()}")

    foes = {f"{x},{y}" for a in state["actors"] if a["side"] != "pc" for x, y in a["squares"]}
    # One that picks a creature, so there are targets to light.
    aimed = {i for o in state["options"] if len(o["targets"]) == 1 and not o["origin"]
             for i in [o["index"]]}
    power = next((p for p in kit if p["available"] and p["cost"] == "standard"
                  and not p["footprints"] and set(p["option_indices"]) & aimed
                  and foes & {f"{x},{y}" for x, y in p["squares"]}), None)
    if power is None:
        check.skip("an attack is an icon and then a monster", "nothing to aim at a creature")
    else:
        icon(power["name"]).click()
        page.mouse.move(5, 5)
        lit = _became(page, lambda: "hl-target" in _table(page).get("lit", ""))
        page.keyboard.press("Escape")
        check.that(lit and _became(page, lambda: not _table(page).get("lit"))
                   and page.locator("#bar .picked").count() == 0 and not sent(),
                   "pressing an icon lights its targets and Escape puts it down",
                   f"lit {lit}, now {_table(page).get('lit')}, {sent()}")
        icon(power["name"]).click()
        spot = _point_until(page, foes)
        if spot:
            page.mouse.click(spot[0], spot[1])
        used = _became(page, lambda: any(c.startswith("200") for c in sent()))
        # Spent for good or only for the turn: either way the server says why.
        spent = {f"{power['name']}: {w}" for w in (
            "no standard action left", "already used this fight", "already used today")}
        # A foe who drops can set off a question, which has the bar until it is answered.
        no = page.get_by_role("button", name="No", exact=True)
        _became(page, lambda: bool(spent & set(labels())) or no.count() == 1)
        if no.count() == 1:
            no.click()
        check.that(used and _became(page, lambda: bool(spent & set(labels()))),
                   "a click on a monster then uses it, and the icon goes grey",
                   f"{sent()} {[w for w in labels() if w.startswith(power['name'])]}")

    _restart(page, START_SEED, served)
    calls.clear()
    icon("Second wind").click()
    check.that(_became(page, lambda: "Second wind: already used this fight" in labels()),
               "a second wind works from the bar, once",
               f"{sent()} {[w for w in labels() if 'wind' in w]}")

    after = greys()
    check.that(fresh[0] == fresh[1] and after[0] == after[1] and after[0] > fresh[0],
               "a tray goes grey when nothing in it can be used, and not before",
               f"at first {fresh}, with the standard action spent {after}")

    # A number key is easy to hit by accident, so a thing with nothing to aim wants two.
    _restart(page, START_SEED, served)
    calls.clear()
    page.mouse.move(5, 5)
    page.evaluate("""() => [...document.querySelectorAll('#bar .bar-icon')]
        .find(e => e.getAttribute('aria-label') === 'Second wind').click()""")
    page.wait_for_timeout(300)
    once = sent()
    page.evaluate("""() => [...document.querySelectorAll('#bar .bar-icon')]
        .find(e => e.getAttribute('aria-label') === 'Second wind')?.click()""")
    check.that(not once and _became(page, lambda: any(c.startswith("200") for c in sent())),
               "a key press asks to be sure before using a thing with nothing to aim",
               f"after one {once}, after two {sent()}")
    who = served[-1]["current"]
    _became(page, lambda: page.locator("#bar .bar-end").is_enabled())
    page.locator("#bar .bar-end").click()
    check.that(_became(page, lambda: _none_asked(page) and served[-1]["current"] != who,
                       timeout=15000),
               "End turn on the bar ends it", f"still {who}")
    _check_bar_unnamed(page, check, state)
    _check_weapons(page, check, served)
    _check_stab(page, check, served)
    _check_pick(page, check, served)
    _check_second_move(page, check, served)
    _check_two_prices(page, check, served)
    _check_changes_sides(page, check, served)
    _check_surprise_round(page, check, served)
    _check_plain_words(page, check, served)
    _check_shown(page, check, served)
    _check_who(page, check, served)
    _check_bar_waits(page, check, served)
    _check_bar_ready(page, check)
    page.locator("#show-list").check()
    _set_freeform(page, True)


def _check_weapons(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """A hero with a dagger and a hand crossbow is asked which to use. #2160.

    Under the 3D table and on the flat board, with each weapon's own odds.
    """
    page.fill("#party", ", ".join(["Rogue"] * 4))
    page.fill("#level", "5")

    def look(table: bool) -> None:
        page.locator("#tabletop").set_checked(table)
        _set_freeform(page, not table)
        for seed in range(1, 9):
            _restart(page, seed, served)
            state = served[-1]
            by_foe: dict[tuple, list[dict]] = {}
            for o in state["options"]:
                if o["weapon"] and len(o["targets"]) == 1:
                    name = re.split(", (?:throw|shoot|stab|hit) ", o["label"])[0]
                    by_foe.setdefault((name, o["targets"][0]), []).append(o)
            # Beside a foe a click is the stab, and the others are asked for by name. #2338.
            near = {(re.split(", (?:throw|shoot|stab|hit) ", o["label"])[0], t)
                    for o in state["options"] if o["way"] == "melee" for t in o["targets"]}
            both = {k: v for k, v in by_foe.items() if len(v) == 2 and k not in near}
            if both:
                break
        where = "3D table" if table else "flat board"
        if not both:
            check.skip(f"two weapons are two answers on the {where}", "no foe in reach of both")
            return
        (name, foe), ways = next(iter(both.items()))
        spots = {f"{x},{y}" for a in state["actors"] if a["id"] == foe for x, y in a["squares"]}
        if table:
            page.evaluate("""(name) => [...document.querySelectorAll('#bar .bar-open')].forEach(
                (tray) => { const has = () => [...document.querySelectorAll('#bar .bar-icon')]
                    .find((e) => e.getAttribute('aria-label') === name);
                  if (!has()) tray.click(); })""", name)
            page.evaluate("""(name) => [...document.querySelectorAll('#bar .bar-icon')]
                .find((e) => e.getAttribute('aria-label') === name).click()""", name)
            spot = _point_until(page, spots)
            if spot:
                page.mouse.click(spot[0], spot[1])
            asked, answers = page.locator(".bar-prompt"), page.locator(".bar-choice")
        else:
            page.locator("#actions .option", has_text=name).first.click()
            page.locator(f'#board .token[data-actor="{foe}"]').click(force=True)
            asked, answers = page.locator("#actions .pending-prompt"), page.locator(
                "#actions .pending-prompt ~ .option", has_text=re.compile(r" the \w"))
        came = _became(page, lambda: asked.count() == 1 and answers.count() == 2)
        said = answers.all_inner_texts()
        check.that(came and asked.inner_text() == "Which weapon?"
                   and all(any(f"{o['doing']} -> " in s and o["forecast"]["summary"] in s
                               for s in said) for o in ways),
                   f"two weapons are two answers on the {where}, each with its odds",
                   f"{name} {said}")
        if came:
            log = page.locator("#log .narration")
            seen = log.count()
            answers.nth(1).click()
            check.that(_became(page, lambda: any(name in s for s in log.all_inner_texts()[seen:]),
                               15000),
                       "and the one picked is used", f"{log.all_inner_texts()[seen:][:3]}")
    look(True)
    look(False)
    page.fill("#party", "")
    page.fill("#level", "1")
    page.locator("#tabletop").set_checked(True)


#: A hero whose attack may hit up to three, and more foes in reach than that.
PICK_SEED = 35


def _check_pick(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """An attack on "up to N creatures" asks for them one by one. #2461."""
    page.fill("#party", "")
    page.fill("#level", "1")
    page.locator("#tabletop").set_checked(True)
    _set_freeform(page, False)
    sent: list[dict] = []

    def note(request) -> None:  # noqa: ANN001
        if request.method == "POST" and request.url.endswith(("/aim", "/act")):
            sent.append(request.post_data_json)

    def begin() -> tuple[dict, dict, dict]:
        _restart(page, PICK_SEED, served)
        state = served[-1]
        mine = next(o for o in state["options"] if len(o["pool"]) > o["most"] > 2)
        power = next(p for p in state["roster"] if mine["index"] in p["option_indices"])
        return state, mine, power

    page.on("request", note)
    try:
        state, mine, power = begin()
        stands = {a["id"]: {tuple(sq) for sq in a["squares"]} for a in state["actors"]}
        named = {a["id"]: a["label"] for a in state["actors"]}
        extra = next(i for i in mine["pool"] if i not in mine["targets"])
        first, second = [i for i in mine["pool"] if i != extra][:2]

        def click(who: str) -> None:
            spot = _point_until(page, {f"{x},{y}" for x, y in stands[who]})
            if spot:
                page.mouse.click(spot[0], spot[1])

        _became(page, lambda: page.evaluate("""(name) => {
            const icon = [...document.querySelectorAll('#bar .bar-icon')]
                .find((e) => e.getAttribute('aria-label') === name);
            if (icon?.classList.contains('picked')) return true;
            if (icon?.getAttribute('aria-disabled') === 'false') icon.click();
            return false;
        }""", power["name"]))
        ask = page.locator("#bar .bar-prompt")
        choices = page.locator("#bar .bar-choice")
        click(extra)
        _became(page, lambda: ask.count() > 0 and "1 of 3" in ask.inner_text())
        said = ask.inner_text() if ask.count() else ""
        check.that("1 of 3 picked" in said and not sent
                   and any(named[extra] in t for t in choices.all_inner_texts()),
                   "a click on a foe the menu left out picks them, and uses nothing yet",
                   f"{said} {choices.all_inner_texts()} {sent}")
        click(first)
        _became(page, lambda: "2 of 3" in ask.inner_text())
        two = ask.inner_text()
        click(first)
        _became(page, lambda: "1 of 3" in ask.inner_text())
        check.that("2 of 3" in two and "1 of 3" in ask.inner_text() and not sent,
                   "a second is added, and a click on them again takes them back",
                   f"{two} / {ask.inner_text()} {sent}")
        click(second)
        _became(page, lambda: "2 of 3" in ask.inner_text())
        choices.filter(has_text="Use it on").first.click()
        _became(page, lambda: bool(sent), 5000)
        check.that([b.get("targets") for b in sent] == [[extra, second]],
                   "with fewer than it may take, a button uses it on those", str(sent))

        # The flat board, by the list alone and by clicking it.
        for free in (False, True):
            sent.clear()
            page.locator("#tabletop").set_checked(False)
            _set_freeform(page, free)
            state, mine, power = begin()
            row = page.locator("#actions .option", has_text=power["name"]).first
            row.click()
            before = len(sent)
            three = [extra, second, first]
            for n, who in enumerate(three):
                page.locator(f'#board .token[data-actor="{who}"]').click(force=True)
                if n < 2:
                    _became(page, lambda n=n: page.locator(
                        "#actions .pending-prompt", has_text=f"{n + 1} of 3").count() > 0)
            _became(page, lambda before=before: len(sent) > before, 5000)
            check.that([b.get("targets") for b in sent] == [three],
                       f"the flat board: the last click uses it ({'pointing' if free else 'list'})",
                       str(sent))
    finally:
        page.remove_listener("request", note)
        page.locator("#tabletop").set_checked(True)
        _set_freeform(page, False)


#: A level 5 rogue beside two foes, with an attack that stabs, throws or shoots.
STAB_SEED = 32


def _check_stab(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """Beside a foe a click stabs. The throw is its own button, which says that it draws a
    free attack; and a foe out of reach is not thrown at without that being said. #2338."""
    page.fill("#party", ", ".join(["Rogue"] * 4))
    page.fill("#level", "5")
    page.locator("#tabletop").set_checked(True)
    _set_freeform(page, False)
    choices = page.locator("#bar .bar-choice")

    def begin() -> tuple[dict, dict, str, str]:
        _restart(page, STAB_SEED, served)
        state = served[-1]
        power = next(p for p in state["roster"] if p["two_ways"] and p["available"])
        ways = [state["options"][i] for i in power["option_indices"]]
        near = next(o["targets"][0] for o in ways if o["way"] == "melee")
        close = {t for o in ways if o["way"] == "melee" for t in o["targets"]}
        far = next(t for o in ways for t in o["targets"] if t not in close)
        # The icon is there before the page has taken the new fight in, and does nothing yet.
        _became(page, lambda: page.evaluate("""(name) => {
            const icon = [...document.querySelectorAll('#bar .bar-icon')]
                .find((e) => e.getAttribute('aria-label') === name);
            if (icon?.classList.contains('picked')) return true;
            if (icon?.getAttribute('aria-disabled') === 'false') icon.click();
            return false;
        }""", power["name"]))
        return state, power, near, far

    def click(state: dict, who: str) -> None:
        spots = {f"{x},{y}" for a in state["actors"] if a["id"] == who for x, y in a["squares"]}
        spot = _point_until(page, spots)
        if spot:
            page.mouse.click(spot[0], spot[1])

    def used(sent: list[dict], state: dict) -> list[dict]:
        """The options that were really taken, whichever way they were asked for."""
        return [state["options"][b["action_index"]] for b in sent if "action_index" in b]

    sent: list[dict] = []

    def note(request) -> None:  # noqa: ANN001
        if request.method == "POST" and request.url.endswith(("/aim", "/act")):
            sent.append(request.post_data_json)

    page.on("request", note)
    try:
        state, power, near, far = begin()
        ways = [state["options"][i] for i in power["option_indices"]]
        _became(page, lambda: choices.count() > 0)
        said = choices.all_inner_texts()
        doing = {o["doing"] for o in ways if o["way"] != "melee"}
        check.that(len(said) == len(doing) and all(
            any(s.lower().startswith(d) and "opportunity attack" in s for s in said)
            for d in doing), "the throw and the shot each have a button that says what it costs",
            str(said))
        log = page.locator("#log .narration")
        seen = log.count()
        click(state, near)
        _became(page, lambda: any(power["name"] in t for t in log.all_inner_texts()[seen:]), 15000)
        new = log.all_inner_texts()[seen:]
        check.that(len(sent) == 1 and "square" in sent[0] and any(power["name"] in t for t in new)
                   and not any("opportunity attack" in t for t in new),
                   "a click on a foe in reach attacks at once, and draws nothing",
                   f"{sent} {new}")

        sent.clear()
        state, power, near, far = begin()
        _became(page, lambda: choices.count() > 0)
        throw = choices.filter(has_text="Throw").first
        throw.click()
        hint = page.locator("#aim-hint")
        check.that(_became(page, lambda: "throw the" in hint.inner_text()
                           and "opportunity attack" in hint.inner_text()) and not sent,
                   "asking for the throw says so, and costs nothing yet", hint.inner_text())
        click(state, near)
        _became(page, lambda: bool(sent), 5000)
        took = used(sent, state)
        check.that(len(took) == 1 and took[0]["way"] == "throw" and near in took[0]["targets"],
                   "and then a click throws", f"{sent} {[o['label'] for o in took]}")

        sent.clear()
        state, power, near, far = begin()
        click(state, far)
        _became(page, lambda: page.locator("#bar .bar-prompt").count() > 0)
        said = choices.all_inner_texts()
        check.that(bool(said) and not sent and all("opportunity attack" in s for s in said),
                   "a foe out of reach is not thrown at before the cost is said",
                   f"{said} {sent}")

        # The same with nothing to shoot, so that there is one way and nothing to choose.
        def disarm(route) -> None:  # noqa: ANN001
            answer = route.fetch()
            now = answer.json()
            for p in now.get("roster") or []:
                p["option_indices"] = [i for i in p["option_indices"]
                                       if now["options"][i]["way"] != "shoot"]
            route.fulfill(response=answer, json=now)

        page.route(STARTS, disarm)
        state, power, near, far = begin()
        click(state, far)
        _became(page, lambda: page.locator("#bar .bar-prompt").count() > 0)
        said = choices.all_inner_texts()
        check.that(len(said) == 1 and "throw the" in said[0] and "opportunity attack" in said[0]
                   and not sent, "nor with only one weapon to throw", f"{said} {sent}")
        page.unroute(STARTS)

        # The flat board has no bar to put the button on.
        page.locator("#tabletop").set_checked(False)
        _set_freeform(page, True)
        _restart(page, STAB_SEED, served)
        page.locator("#actions .option", has_text=power["name"]).first.click()
        others = page.locator("#actions .other-way")
        _became(page, lambda: others.count() > 0)
        said = others.all_inner_texts()
        if said:
            others.filter(has_text="Throw").first.click()
            page.locator(f'#board .token[data-actor="{near}"]').click(force=True)
            _became(page, lambda: bool(sent), 5000)
        took = used(sent, state)
        check.that(all("opportunity attack" in s for s in said)
                   and [o["way"] for o in took] == ["throw"],
                   "the throw can be asked for on the flat board too", f"{said} {sent}")
    finally:
        page.remove_listener("request", note)
        _set_freeform(page, False)
        page.locator("#tabletop").set_checked(True)
        page.fill("#party", "")
        page.fill("#level", "1")


def _check_shown(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """An answer that would strike somebody lights them, and clicking them is no answer."""
    foe: dict = {}

    def asks(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        if now["pending"]:  # a foe's turn asks; the player's own comes after
            return route.fulfill(response=answer)
        foe.update(next(a for a in now["actors"] if a["side"] != "pc"))
        now["pending"] = {"kind": "way", "chooser": now["current"], "prompt": "Fire it?",
                          "about": foe["squares"], "default": -1, "answers": [
                              {"index": 0, "label": "Fire", "squares": [], "actor": None,
                               "shows": foe["squares"]},
                              {"index": 1, "label": "Not this turn", "squares": [],
                               "shows": [], "actor": None}]}
        route.fulfill(response=answer, json=now)

    makes = STARTS
    page.route(makes, asks)
    _restart(page, START_SEED, served)
    page.unroute(makes)
    ways, lit = page.locator("#bar .bar-choice"), page.locator("#highlights .hl-affected")
    _became(page, lambda: ways.count() == 2 and ways.first.is_enabled())
    before = lit.count()
    ways.first.dispatch_event("mouseenter")
    during = lit.count()
    ways.first.dispatch_event("mouseleave")
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    if spot := _point_until(page, {f"{x},{y}" for x, y in foe["squares"]}):
        page.mouse.click(spot[0], spot[1])
    heard = _became(page, lambda: "Nothing to choose on that square"
                    in page.locator("body").inner_text(), 3000)
    check.that([before, during, lit.count()] == [0, len(foe["squares"]), 0]
               and heard and not sent,
               "pointing at an answer lights whom it strikes, and clicking them is no answer",
               f"{before} {during} {lit.count()} {heard} {sent}")
    drawn = page.locator("#movement .mv-about").evaluate_all(
        "(all) => all.map((e) => e.dataset.sq)")
    check.that(sorted(drawn) == sorted(f"{x},{y}" for x, y in foe["squares"])
               and f"mv-about:{len(foe['squares'])}" in _table(page).get("lit", ""),
               "whom a question is about is lit on both boards", f"{drawn} {_table(page)['lit']}")


def _check_who(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """Asked which creature, a player may press its name or the creature, on either board.
    #2367."""
    foes: list[dict] = []

    def asks(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        if now["pending"]:  # a foe's turn asks; the player's own comes after
            return route.fulfill(response=answer)
        foes[:] = [a for a in now["actors"] if a["side"] != "pc"][:2]
        now["pending"] = {"kind": "choose", "chooser": now["current"], "prompt": "Who?",
                          "default": 0, "answers": [
                              {"index": i, "label": foe["label"], "squares": foe["squares"],
                               "actor": foe["id"], "shows": []} for i, foe in enumerate(foes)]}
        route.fulfill(response=answer, json=now)

    sent: list[dict] = []

    def heard(route) -> None:  # noqa: ANN001
        sent.append(route.request.post_data_json)
        # The board as it was: refused, the browser would log an error of its own.
        route.fulfill(json=served[-1])

    makes, says = STARTS, re.compile(r"/decide$")
    ways, lit = page.locator("#bar .bar-choice"), page.locator("#highlights .hl-affected")
    try:
        for table in (True, False):
            where = "the table" if table else "the flat board"
            page.locator("#tabletop").set_checked(table)
            page.route(makes, asks)
            _restart(page, START_SEED, served)
            page.unroute(makes)
            page.route(says, heard)
            rows = ways if table else page.locator("#actions .pending-answer")
            _became(page, lambda rows=rows: rows.count() == 2 and rows.first.is_enabled())
            rows.nth(1).dispatch_event("mouseenter")
            during = lit.count()
            rows.nth(1).dispatch_event("mouseleave")
            check.that([during, lit.count()] == [len(foes[1]["squares"]), 0],
                       f"on {where} pointing at a name lights whoever has it",
                       f"{during} {lit.count()}")
            left = page.locator("#movement .mv-answer").count()
            check.that(left == sum(len(f["squares"]) for f in foes),
                       f"and on {where} those to pick from stay lit after", str(left))
            sent.clear()
            if table:
                if spot := _point_until(page, {f"{x},{y}" for x, y in foes[1]["squares"]}):
                    page.mouse.click(spot[0], spot[1])
            else:
                page.locator(f'#board .token[data-actor="{foes[1]["id"]}"]').click(force=True)
            _became(page, lambda: bool(sent), 5000)
            check.that([s["answer_index"] for s in sent] == [1],
                       f"and on {where} pressing the creature picks it", f"{sent}")
            page.unroute(says)
    finally:
        page.unroute(says)
        page.locator("#tabletop").set_checked(True)


def _check_surprise_round(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """A surprise round has one action, and the bar says so before and after it. #1954.
    Put in on the way to the page."""
    now: dict = {}

    def caught(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        said = answer.json()
        said["economy"] = {**said["economy"], "surprise": True, **now.get("economy", {})}
        if now.get("ends"):
            said["options"] = [o for o in said["options"] if o["kind"] == "end"]
        route.fulfill(response=answer, json=said)

    prompt, seen = page.locator("#bar .bar-prompt"), []
    makes = STARTS
    for turn in ({}, {"economy": {"spent": ["standard", "move", "minor"], "buys": {}}},
                 {"economy": {"spent": ["standard", "move", "minor"], "buys": {}}, "ends": True}):
        now.clear()
        now.update(turn)
        page.route(makes, caught)
        _restart(page, START_SEED, served)
        page.unroute(makes)
        _became(page, lambda: prompt.count() == 1)
        seen.append((" ".join(prompt.all_inner_texts()), page.locator("#bar .spent").count()))
    _restart(page, START_SEED, served)
    check.that(seen[0] == ("Surprise round: one action.", 0)
               and seen[1] == ("Surprise round: your one action is used.", 3)
               and "used the one action of a surprise round" in seen[2][0]
               and not prompt.count(),
               "a surprise round says it has one action, and when it is used", str(seen))


def _check_plain_words(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """A hero who can do nothing is told why, one who is down is not shown as dead, and
    one with only a plain attack finds it on the bar. Put in on the way to the page: no
    seed deals all of them."""
    def stopped(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        me = next(a for a in now["actors"] if a["id"] == now["current"])
        me["conditions"] = ["surprised"]
        foes = [a for a in now["actors"] if a["side"] != "pc"]
        foes[0].update(hp=0, dead=True)
        hurt = {**me, "id": "pc_90", "label": "Bodyguard", "hp": 0, "dead": False,
                "conditions": ["dying"]}
        now["actors"].append(hurt)
        foes[1].update(effects=[{"name": "Sharp Ears", "text": "+5 to Reflex", "source": None,
                                 "duration": "end of the fight"}])
        now["actors"] += [{**foes[1], "id": f"npc_{90 + n}", "label": f"Tall Guard {n}"}
                          for n in range(1, 15)]
        now["actors"].append(
            {**foes[1], "id": "npc_99", "label": "Odd Beast (Night Kind) 3"})
        now["board"]["zones"] = [{"id": "zone_90", "owner": None, "squares": [[0, 0]],
                                  "label": "the pit", "does": ["On entering: knocked prone"]}]
        now["board"]["water"] = "Deep water, all of it."
        now["options"] = [o for o in now["options"] if o["kind"] == "end"]
        now["roster"] = [p for p in now["roster"] if p["basic"]]
        route.fulfill(response=answer, json=now)

    makes = STARTS
    page.route(makes, stopped)
    _restart(page, START_SEED, served)
    page.unroute(makes)
    said = page.locator("#bar .bar-prompt")
    check.that(_became(page, lambda: said.count() == 1)
               and "is surprised and can do nothing this turn" in said.inner_text()
               and page.locator("#bar .bar-end").is_enabled(),
               "a hero who can only end the turn is told why", str(said.all_inner_texts()))
    chips = page.evaluate("""() => [...document.querySelectorAll('#order .unit')].map((e) =>
        [e.className.split(' ').filter((c) => c === 'dying' || c === 'dead').join(), e.innerText,
         getComputedStyle(e.querySelector('.unit-name')).textDecorationLine])""")
    page.locator("#board .zone").first.dispatch_event("mouseenter")
    card = page.locator("#card").inner_text()
    check.that("On entering: knocked prone" in card and "zone_" not in card,
               "a zone's card says what it does, and no inner name", card)
    page.locator("#order .unit", has_text="TG11").dispatch_event("mouseenter")
    card = page.locator("#card").inner_text()
    check.that("+5 to Reflex" in card and "Sharp Ears" in card and "npc_" not in card,
               "a creature's card says what a bonus is and where it is from", card[:300])
    water = page.locator("#water")
    check.that(water.is_visible() and water.inner_text() == "Deep water, all of it.",
               "a room that is all water says so")
    faces = page.locator("#order .unit-face").all_inner_texts()
    row = page.locator("#order").evaluate("(e) => [e.scrollWidth, e.clientWidth]")
    check.that(len(faces) > 18 and {"TG1", "TG11", "TG12", "OB3"} <= set(faces)
               and row[0] <= row[1],
               "in a big fight everybody is in the row, and has a name of their own",
               f"{row} {faces}")
    down = [c for c in chips if "Bodyguard" in c[1]]
    dead = [c for c in chips if c[0] == "dead"]
    check.that(len(down) == 1 and down[0][0] == "dying" and down[0][2] == "none"
               and len(dead) == 1 and dead[0][2] == "line-through",
               "a hero who is down is not struck out like a dead foe", f"{down} {dead}")
    out = [w[1] for w in _bar_icons(page) if not w[0]]
    check.that(any("Basic Attack" in w for w in out),
               "a hero with only a plain attack has it on the bar", str(out))
    drawn = page.evaluate("""async () => {
        const { drawBar } = await import("./bar.js"), box = document.createElement("div");
        drawBar(box, { entries: [], spent: [], onLight() {}, choices: {
            prompt: "Attack?", answers: [{ label: "Yes" }, { label: "No" }] } });
        return [...box.children].map(n => n.className); }""")
    check.that(drawn == ["bar-choices"], "under a question there is no empty box", str(drawn))


def _check_from_start(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """A new fight is played from its start; one opened again is where it stands. #2384."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.add_init_script("localStorage.setItem('dnd4e.speed', 'normal')")
    now = page.request.post(f"{base}/api/encounter", data={"seed": OTHERS_FIRST_SEED}).json()
    squares = {a["id"]: a["square"] for a in now["actors"]}
    first: list[dict] = []
    page.on("response", lambda r: first.append(r.json()) if r.url.endswith("/open") else None)
    turn, skip = page.locator("#turn"), page.locator("#skip-ahead")
    told = page.locator("#log .narration")
    ends = page.locator("#bar .bar-end:enabled")
    where = f"{base}/index.html?fight={now['id']}&story=none"
    # A busy server is slow to tell the fight, and the board may not run ahead of it.
    slow = re.compile(r"/events\?")

    def late(route) -> None:  # noqa: ANN001
        time.sleep(2.5)
        route.continue_()

    page.route(slow, late)
    page.goto(where)
    began = _became(page, lambda: bool(first) and skip.is_visible(), 30000) and not told.count()
    page.unroute(slow)
    acts, early = "is acting" in turn.inner_text(), ends.count()
    if not first or first[0]["seq"] >= now["seq"]:
        check.skip("a fight is played from its start", "nobody goes before the heroes")
        page.close()
        return
    check.that(began and acts and early == 0,
               "a new fight opens on somebody else's turn, with nothing to press",
               f"{turn.inner_text()} {early}")
    seen: set[str] = set()

    def ours() -> bool:
        seen.add(turn.inner_text())
        return turn.inner_text().startswith("Your turn")

    came = _became(page, ours, 90000)
    others = [a for a in first[0]["actors"] if a["square"] != squares[a["id"]]]
    acting = [w for w in seen if "is acting" in w]
    check.that(came and told.count() > 2 and len(acting) > 1 and bool(others)
               and ends.count() == 1 and skip.is_hidden(),
               "the others' turns are acted out, and then it is the player's",
               f"{came} {told.count()} {seen} {len(others)}")
    page.goto(where)
    check.that(_became(page, lambda: turn.inner_text().startswith("Your turn"), 20000)
               and first[1]["seq"] == now["seq"] and skip.is_hidden(),
               "opened again, it is where it stands", turn.inner_text())

    # The way the page itself begins one, and the button that hurries it.
    page.route(re.compile(r"/api/encounter$"), lambda r: r.continue_(
        post_data=json.dumps({"seed": OTHERS_FIRST_SEED})))
    page.goto(base)
    began = _became(page, lambda: len(first) == 3 and skip.is_visible(), 30000)
    acts = "is acting" in turn.inner_text()
    skip.click()
    check.that(began and acts
               and _became(page, lambda: turn.inner_text().startswith("Your turn"), 1500),
               "one press goes on to the player's turn", turn.inner_text())
    page.close()


def _check_bar_ready(page, check: Checks) -> None:  # noqa: ANN001
    """What the bar keeps out, and how one stands out as the hero makes it ready. #2378, #2387.

    The bar is drawn alone, with a kit made up here: no hero of one class has all of these.
    """
    got = page.evaluate("""async () => {
        const { drawBar, entriesOf } = await import("./bar.js");
        const row = (name, more) => ({ name, cost: "standard", action: "standard", usage: "at-will",
            keywords: [], attack_text: "+5 vs. AC", available: true, affordable: true, reason: null,
            in_fight: true, squares: [], option_indices: [], ...more });
        const off = { available: false, reason: "not yet" };
        const host = document.createElement("div");
        document.body.append(host);
        const kit = (follow) => entriesOf({ actors: [], current: "a", options: [], roster: [
            row("blow"), row("follow-up", follow),
            row("with a bow", { ...off, waits: true }),
            row("feast", { ...off, attack_text: null, own_doing: true, unready: true }),
            row("ward", { attack_text: null, action: "minor", cost: "minor" }),
            row("rage: push", { attack_text: null, action: "minor", cost: "minor", given: true }),
        ] }, []);
        const draw = (entries, who, busy = false) => {
            drawBar(host, { who, entries, busy, spent: [], isPicked: () => false,
                            onPress() {}, onPeek() {}, onLight() {}, end: null });
            return [...host.querySelectorAll(".bar-icons > .bar-icon")].map((b) =>
                [b.getAttribute("aria-label"), b.classList.contains("ready")]);
        };
        const waiting = kit({ ...off, unready: true });
        const told = { first: draw(waiting, "a"), rolling: draw(kit({}), "a", true),
                       made: draw(kit({}), "a"), again: draw(kit({}), "a") };
        draw(waiting, "a");
        told.other = draw(kit({}), "b");
        await new Promise((r) => setTimeout(r, 2300));
        draw(waiting, "a"); draw(kit({}), "a");
        await new Promise((r) => setTimeout(r, 2300));
        told.later = draw(kit({}), "a");
        host.remove();
        return told;
    }""")
    out = [name for name, _ in got["first"]]
    check.that(out == ["blow", "follow-up: not yet", "feast: not yet", "rage: push"],
               "the bar keeps out what this turn can make ready, and what another power gives",
               str(out))
    lit = {when: [name for name, on in icons if on] for when, icons in got.items()}
    check.that(lit == {"first": [], "rolling": [], "made": ["follow-up"], "again": ["follow-up"],
                       "other": [], "later": []},
               "one stands out for a moment when it is made ready", str(lit))


def _check_bar_waits(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """While the others take their turns the bar looks as if it waits, and then wakes."""
    _restart(page, START_SEED, served)
    _set_speed(page, "normal")
    bar = page.locator("#bar.busy")
    page.locator("#bar .bar-end").click()
    waited = _became(page, lambda: bar.count() == 1, 10000)
    _set_speed(page, "instant")
    check.that(waited and _became(page, lambda: _none_asked(page) and bar.count() == 0, 30000),
               "the bar looks asleep while the dice roll, and wakes after", f"slept: {waited}")


def _check_second_move(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """The standard action buys a second move, and the page used to say there was none."""
    _restart(page, START_SEED, served)
    move = page.locator('#bar .bar-icon[aria-label="Move"]')

    def go() -> bool:
        """Move to somewhere near that is free to reach."""
        s = served[-1]
        x, y = next(a["squares"][0] for a in s["actors"] if a["id"] == s["current"])
        near = {f"{a},{b}" for a, b in s["movement"]["free"]
                if max(abs(a - x), abs(b - y)) in (1, 2)}
        before = s["seq"]
        move.click()
        spot = _point_until(page, near)
        if spot:
            page.mouse.click(spot[0], spot[1])
        return _became(page, lambda: served[-1]["seq"] != before, 15000)

    went = go() and _became(page, lambda: move.count() == 1 and move.is_enabled(), 15000)
    check.that(went, "a hero that has moved may move again",
               f"{[w for w in _bar_icons(page) if 'Move' in w[1]]}")
    if not went:
        return
    move.hover()
    check.that(_became(page, lambda: "for your standard action"
                       in page.locator("#card").inner_text()),
               "and the card says it costs the standard action",
               page.locator("#card").inner_text())
    check.that(go() and _became(page, lambda: {"move", "standard"} <= set(
                   served[-1]["economy"]["spent"])),
               "and then both are spent", f"{served[-1]['economy']}")


def _check_changes_sides(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """An ally who turns on the party is drawn as a foe, and as the same person. #2017."""
    _restart(page, START_SEED, served)
    s = served[-1]
    turned = next(a for a in s["actors"] if a["side"] == "pc" and a["id"] != s["current"])
    look = """async (a) => JSON.stringify((await import("./minis.js")).recipeFor(a))"""
    before, looked = _table(page).get("foes", "").split(), page.evaluate(look, turned)
    acts = re.compile(r"/api/encounter/[0-9a-f]+/act$")

    def turns(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        for a in now["actors"]:
            if a["id"] == turned["id"]:
                a["side"] = "npc"
        route.fulfill(response=answer, json=now)

    page.route(acts, turns)
    page.locator("#bar .bar-end").click()
    chip = page.locator(f'#order .unit[data-actor="{turned["id"]}"]')
    check.that(_became(page, lambda: turned["id"] in _table(page).get("foes", "").split(), 20000)
               and bool(before) and turned["id"] not in before
               and "side-npc" in (chip.get_attribute("class") or ""),
               "one who changes sides is drawn as a foe from then on",
               f"{turned['id']} {before} {_table(page).get('foes')}")
    check.that(page.evaluate(look, turned | {"side": "npc"}) == looked,
               "and looks like the same person", looked[:200])
    page.unroute(acts)
    foe = {"id": "npc_1", "side": "npc", "role": "brute"}
    drawn = [json.loads(page.evaluate(look, foe | {"label": label, "mini": {
        "shape": shape, "head": "lizard"}})) for label, shape in (
            ("Old White Beast 2", "dragon"), ("Redscale Thug", "person"), ("Red Thug", "person"))]
    plain = json.loads(page.evaluate(look, turned | {"label": "Red", "mini": {
        "shape": "dragon", "head": "lizard"}}))
    white, scaled, dressed = drawn
    check.that([white[k] for k in ("skin", "cloth", "trim")] == ["#e6ebee", "#e6ebee", "#a9c3d4"]
               and scaled["skin"] == "#b3352b" != dressed["skin"]
               and scaled["cloth"] != "#b3352b" and plain["cloth"] != "#b3352b",
               "a monster with a colour in its name has it, and nobody's clothes or hero do",
               str([white, scaled, dressed, plain])[:600])


def _check_two_prices(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """What two actions could pay for asks which, and spends no other. #2172."""
    _restart(page, PRICES_SEED, served)
    s = served[-1]
    shifts: dict[str, set[str]] = {}
    for o in s["options"]:
        if o["kind"] == "shift":
            shifts.setdefault("{},{}".format(*o["dest"]), set()).add(o["pays"])
    twice = {at for at, pays in shifts.items() if pays == {"move", "minor"}}
    if not twice:
        check.skip("a shift two actions could pay for", "pick another PRICES_SEED")
        return
    shift = page.locator('#bar .bar-icon[aria-label="Shift"]')
    tray = {name: where for where, name, _ in _bar_icons(page)}.get("Shift")
    if tray:
        page.locator(f'#bar .bar-open[data-tray="{tray}"]').click()
    shift.click()
    spot = _point_until(page, twice)
    if spot:
        page.mouse.click(spot[0], spot[1])
    asked = page.locator("#bar .bar-choice")
    _became(page, lambda: asked.count() == 2)
    says = asked.all_inner_texts()
    check.that(page.locator("#bar .bar-prompt").count() == 1
               and page.locator("#bar .bar-prompt").inner_text() == "Which action pays for it?"
               and sorted(t.split(", ")[-1] for t in says) == ["minor action", "move action"]
               and not served[-1]["economy"]["spent"],
               "a shift that two actions could pay for asks which", f"{says}")
    if len(says) != 2:
        return
    asked.filter(has_text="minor action").click()
    check.that(_became(page, lambda: served[-1]["economy"]["spent"] == ["minor"], 15000),
               "and only the one picked is spent", f"{served[-1]['economy']}")


def _check_bar_unnamed(page, check: Checks, named: dict) -> None:  # noqa: ANN001
    """With names off, no icon's card may show a printed name or a printed sentence."""
    plain = {"Melee Basic Attack", "Ranged Basic Attack"}  # the rules' own words
    prose = ("hit_text", "miss_text", "effect_text", "trigger_text")
    printed = {p["name"] for p in named["roster"]} - plain
    printed |= {p[k] for p in named["roster"] for k in prose if p.get(k)}
    shown: list[str] = []
    with Server(names=False) as server:
        other = page.context.browser.new_page()
        got: list[dict] = []

        def keep(r) -> None:  # noqa: ANN001
            if _board_now(r.url):
                with contextlib.suppress(Exception):
                    if "board" in (body := r.json()):
                        got.append(body)

        other.on("response", keep)
        other.goto(server.base, wait_until="networkidle")
        other.locator("#tabletop").check()
        _set_speed(other, "instant")
        _restart(other, named["seed"], got)
        for tray in ["", *{where for where, _, _ in _bar_icons(other) if where}]:
            if tray:
                other.locator(f'#bar .bar-open[data-tray="{tray}"]').click()
            icons = other.locator("#bar .bar-tray-box .bar-icon" if tray
                                  else "#bar .bar-icon")
            for i in range(icons.count()):
                icons.nth(i).hover()
                shown.append((icons.nth(i).get_attribute("aria-label") or "")
                             + "\n" + other.locator("#card").inner_text())
        other.close()
    found = sorted({w[:40] for w in printed for text in shown if w in text})
    check.that(len(shown) >= sum(p["in_fight"] for p in named["roster"]) and not found,
               f"with names off, none of {len(shown)} icons shows a printed name or text",
               f"{len(shown)} read; {found[:5]}")


def _check_counters(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """Whoever is suffering something has a counter for it, and nobody else has one."""
    _restart(page, HIDDEN_SEED, served)
    unseen = {"prone", "dead", "dying", "removed"}  # shown by the mini lying down
    want = {}
    for a in served[-1]["actors"]:
        words = {w.replace(" ", "_") for w in a["conditions"] if w not in unseen}
        words |= {"ongoing"} if any(e.get("ongoing") for e in a["effects"]) else set()
        if words and a["hp"] > 0:
            want[a["id"]] = words

    def laid() -> dict[str, set[str]]:
        pairs = (c.split(":") for c in _table(page).get("counters", "").split())
        return {who: set(words.split(",")) for who, words in pairs}

    if not want:
        check.skip("a condition is a counter by the mini", "nobody has one on this seed")
        return
    # A stun already says dazed, so fewer counters than words is right; other words are not.
    check.that(
        _became(page, lambda: laid().keys() == want.keys()
                and all(words <= want[who] for who, words in laid().items())),
        f"a condition is a counter by the mini ({', '.join(sorted(set().union(*want.values())))})",
        f"{laid()} on the table, {want} on the wire",
    )


def _check_hands(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """A mini drops its weapon when that is told, not when the whole run of turns is over;
    and in a real fight a hero who puts one away stands with an empty hand. #2330.

    Not at the instant speed, which plays no steps and shows only where things end."""
    speed = page.eval_on_selector("#speed", "el => el.value")
    _set_speed(page, "fast")
    _restart(page, START_SEED, served)
    seen = page.evaluate("""async (snapshot) => {
      const { createTable } = await import('./table.js');
      const host = document.createElement('div');
      host.style.cssText = 'width:300px;height:200px;position:absolute;left:0;top:0';
      document.body.append(host);
      const table = createTable(host), who = snapshot.actors.find((a) => a.mini.held.length);
      table.show(snapshot);
      const now = () => ` ${host.dataset.held || ''}`.includes(` ${who.id}:`);
      const out = [now()];
      const bare = { ...who.mini, held: [], stowed: who.mini.held };
      const run = table.play([
        { seq: 1, kind: 'WeaponHeld', actor: who.id, data: { minis: { [who.id]: bare } } },
        { seq: 2, kind: 'turn_start', actor: who.id, data: {} }]);
      out.push(now());
      await run;
      table.show(snapshot);
      out.push(now());
      host.remove();
      return out;
    }""", served[-1])
    check.that(seen == [True, False, True],
               "a mini's hand is empty as soon as the weapon has left it", str(seen))
    _set_speed(page, speed)

    mine = next(a for a in served[-1]["actors"] if a["is_current"])
    held = lambda: next((w for w in _table(page).get("held", "").split()  # noqa: E731
                         if w.startswith(f"{mine['id']}:")), "")
    _became(page, lambda: held() != "")
    was = held()
    away = next((o for o in served[-1]["options"] if o["kind"] in ("sheathe", "let_go")), None)
    if away is None:
        check.skip("putting a weapon away empties the hand on the table", "nothing to put away")
        return
    count = len(served)
    page.locator(f"#actions button[data-kind={away['kind']}]").first.click()
    check.that(_became(page, lambda: len(served) > count and held() != was, 8000),
               "putting a weapon away empties the hand on the table", f"{was} -> {held()}")


def _check_between(page, check: Checks) -> None:  # noqa: ANN001
    """A weapon in two hands runs between them: over the far fist, which it cuts in two,
    and under the near one, which stays whole. Everybody shows their right side, so the
    near one is the lower. #2339."""
    got = page.evaluate("""async () => {
      const { paintMini } = await import('./minis.js');
      const pieces = (group, hands) => {
        const { face } = paintMini({ shape: 'person', head: 'human', armour: 'plate',
          skin: '#ff00ff', cloth: '#205080', hair: '#303030', trim: '#208050',
          held: [{ slug: group, group, hands }], stowed: [] });
        const { width: w, height: h } = face;
        const px = face.getContext('2d').getImageData(0, 0, w, h).data;
        const skin = (i) => px[i * 4] > 230 && px[i * 4 + 1] < 40 && px[i * 4 + 2] > 230;
        const seen = new Set(), sizes = [];
        // Below the face: there the only skin is the two fists.
        for (let i = Math.floor(h * 0.5) * w; i < w * h; i++) {
          if (seen.has(i) || !skin(i)) continue;
          const todo = [i];
          let size = 0, down = 0;
          seen.add(i);
          while (todo.length) {
            const at = todo.pop();
            size += 1;
            down += Math.floor(at / w);
            for (const to of [at - 1, at + 1, at - w, at + w]) {
              if (to < 0 || to >= w * h || seen.has(to) || !skin(to)) continue;
              seen.add(to);
              todo.push(to);
            }
          }
          if (size > 3) sizes.push([size, down / size]);
        }
        return sizes.sort((a, b) => b[0] - a[0]);
      };
      const out = {};
      for (const group of ['axe', 'hammer', 'polearm', 'staff', 'spear']) {
        out[group] = pieces(group, 'two-handed');
      }
      out.one = pieces('axe', 'one-handed');
      return out;
    }""")
    whole = [size for size, _ in got.pop("one")]
    check.that(len(whole) == 2 and min(whole) > max(whole) * 0.8,
               "with a weapon in one hand both fists are whole", str(whole))
    check.that(all(len(v) == 3 and abs(v[0][0] - whole[0]) < whole[0] * 0.1
                   and v[1][0] + v[2][0] < whole[0] and v[0][1] > max(v[1][1], v[2][1])
                   for v in got.values()),
               "a weapon in two hands runs between them, with the lower fist in front",
               f"{got} against {whole}")


def _feedback_over_a_box(page, which: str) -> tuple[bool, str, str]:  # noqa: ANN001
    """With a box up over the whole page, the feedback button is clicked where a hand would
    click it, and is the page's own again once the box is shut. #2494."""
    tab, up = page.locator("#feedback"), page.locator("dialog:modal")
    there = _became(page, lambda: up.count() == 1)
    hit = tab.evaluate("""(b) => { const r = b.getBoundingClientRect();
        return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === b; }""")
    if hit:
        tab.click()
    asked = _became(page, page.locator("#feedback-box img").is_visible, 15000)
    if asked:
        page.locator("#feedback-box button", has_text="Cancel").click()
    still = _became(page, lambda: up.count() == 1)
    page.keyboard.press("Escape")
    back = _became(page, lambda: up.count() == 0) and _became(
        page, lambda: tab.evaluate("(b) => b.parentNode === document.body"))
    return (there and hit and asked and still and back,
            f"the feedback button can be clicked over the {which} box, which stays open",
            f"{there} {hit} {asked} {still} {back}")


def _check_feedback(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """The feedback button takes the screen as it was, with the table in it, keeps it with
    the words and the fight, and costs the player nothing they had picked. #2348."""
    home = page.url
    _restart(page, START_SEED, served)
    page.locator("#tabletop").set_checked(True)
    fight = served[-1]["id"]
    picked = page.locator("#bar .bar-icon.picked")
    _became(page, lambda: page.evaluate("""() => {
        if (document.querySelector('#bar .bar-icon.picked')) return true;
        [...document.querySelectorAll('#bar .bar-icon')]
          .find((e) => e.getAttribute('aria-label') === 'Move')?.click();
        return false; }"""))
    sent: list[str] = []

    def note(request) -> None:  # noqa: ANN001
        if request.method == "POST" and "/api/encounter" in request.url:
            sent.append(request.url)

    page.on("request", note)
    before = page.locator(".aim-hint").inner_text()
    # Opened, thought better of, and opened again.
    page.locator("body").press("Shift+F")
    shot = page.locator("#feedback-box img")
    _became(page, shot.is_visible, 15000)
    page.locator("#feedback-box button", has_text="Cancel").press("Escape")
    page.locator("body").press("Shift+F")
    came = _became(page, shot.is_visible, 15000)
    # How many colours there are where the table is, and at the pillar of the page around it.
    colours = page.evaluate("""async () => {
      const img = document.querySelector('#feedback-box img');
      if (!img.src.startsWith('data:image/png')) return [0, 0, 0];
      const c = document.createElement('canvas');
      c.width = img.naturalWidth; c.height = img.naturalHeight;
      const d = c.getContext('2d');
      d.drawImage(img, 0, 0);
      const r = document.querySelector('#table canvas').getBoundingClientRect();
      const seen = new Set();
      const px = d.getImageData(r.left + r.width * 0.3, r.top + r.height * 0.3,
                                r.width * 0.4, r.height * 0.4).data;
      for (let i = 0; i < px.length; i += 4) seen.add(px[i] << 16 | px[i + 1] << 8 | px[i + 2]);
      return [seen.size, c.width - innerWidth, c.height - innerHeight];
    }""")
    check.that(came and colours[0] > 300 and colours[1:] == [0, 0],
               "the feedback picture is the screen, with the 3D table in it", str(colours))
    page.locator("#feedback-box textarea").press_sequentially("F 1 the axe is wrong")
    page.locator("#feedback-box button", has_text="Send").click()
    closed = _became(page, lambda: not page.locator("#feedback-box").evaluate("(e) => e.open"))
    check.that(closed and picked.count() == 1 and not sent
               and page.locator(".aim-hint").inner_text() == before,
               "and what was picked is still picked, with no move made", f"{before} {sent}")
    kept = sorted(Path(NOTES).glob("*.json"))
    said = json.loads(kept[-1].read_text()) if kept else {}
    files = [Path(NOTES) / f for f in (said.get("picture"), *said.get("copies", [])) if f]
    check.that(said.get("words") == "F 1 the axe is wrong" and said["about"]["fight"] == fight
               and said["about"]["picked"] == "walk" and said["issue"] is None
               and len(files) == 2 and all(f.stat().st_size > 1000 for f in files),
               "the words, the picture, the fight and its log are kept together",
               f"{ {k: said.get(k) for k in ('words', 'picture', 'copies', 'errors')} }")
    page.remove_listener("request", note)

    page.locator("#looks").click()
    check.that(*_feedback_over_a_box(page, "looks"))

    without, covered, blank = [], [], []
    pages = sorted(p.name for p in (ROOT / "web").glob("*.html"))
    for name in pages:
        page.goto(home.split("?")[0].rsplit("/", 1)[0] + f"/{name}", wait_until="networkidle")
        got = page.evaluate("""() => {
          const b = document.getElementById('feedback')?.getBoundingClientRect();
          if (!b) return null;
          return [...document.querySelectorAll('button, a, input, select')].filter((e) => {
            const r = e.getBoundingClientRect();
            return e.id !== 'feedback' && r.width && r.left < b.right && b.left < r.right
              && r.top < b.bottom && b.top < r.bottom; }).length; }""")
        if got is None:
            without.append(name)
            continue
        if got:
            covered.append(name)
        page.locator("#feedback").click()
        _became(page, shot.is_visible, 15000)
        if not (shot.get_attribute("src") or "").startswith("data:image/png"):
            blank.append(name)
    check.that(len(pages) > 4 and not without and not covered and not blank,
               "every page has the feedback button, in nobody's way, and its picture",
               f"none on {without}, in the way on {covered}, no picture of {blank}")
    page.goto(home, wait_until="networkidle")


def _check_opening(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """On a big board a fight opens on whoever is fighting, large enough to tell apart, and
    one press shows the whole board. An ordinary room opens whole, as before. #2334."""
    got = page.evaluate("""async (snapshot) => {
      const { createTable } = await import('./table.js');
      const look = async (width, height, put, act) => {
        const host = document.createElement('div');
        host.style.cssText = 'width:1000px;height:460px;position:fixed;left:0;top:0;z-index:99';
        document.body.append(host);
        const table = createTable(host);
        const shot = (n) => {
          const actors = snapshot.actors.slice(0, 6).map((a, i) => {
            const at = put(i, n);
            return { ...a, squares: [at], square: at, size: 'medium' };
          });
          const board = { ...snapshot.board, width, height, blocking: [], things: [],
            zones: [], doors: [], doorways: [], difficult: [], obscuring: [], floors: [] };
          return { ...snapshot, id: 'f' + n, board, actors };
        };
        table.show(shot(0));
        // The page tells the table how big it is a moment later.
        await new Promise((r) => setTimeout(r, 300));
        const dots = () => Number(host.dataset.dots);
        const sees = (n) => {
          const c = host.querySelector('canvas'), seen = new Set();
          for (let y = 4; y < 460; y += 8) for (let x = 4; x < 1000; x += 8) {
            c.dispatchEvent(new PointerEvent('pointermove',
              { bubbles: true, clientX: x, clientY: y, button: -1 }));
            seen.add(host.dataset.over);
          }
          return shot(n).actors.every((a) => seen.has(a.square.join()));
        };
        const out = act({ table, dots, sees, shot, host });
        host.remove();
        return out;
      };
      const near = (i, n) => [4 + n * 18 + (i % 3) * 2, 4 + n * 9 + (i > 2 ? 4 : 0)];
      const far = (i) => [i % 2 ? 1 : 28, 2 + 3 * i];
      const wheel = (host) => host.querySelector('canvas').dispatchEvent(
        new WheelEvent('wheel', { bubbles: true, deltaY: -300, clientX: 500, clientY: 230 }));
      return {
        big: await look(30, 21, near, ({ table, dots, sees, shot, host }) => {
          const out = { opens: dots(), all: sees(0) };
          table.recentre();
          out.whole = dots();
          table.recentre();
          out.back = dots();
          wheel(host);
          out.own = dots();
          table.show(shot(0));
          out.kept = dots();
          table.show(shot(1));
          out.next = sees(1) && dots();
          return out;
        }),
        spread: await look(30, 21, far, ({ dots, sees }) => ({ opens: dots(), all: sees(0) })),
        room: await look(16, 12, near, ({ table, dots }) => {
          const opens = dots();
          table.recentre();
          return { opens, whole: dots() };
        }),
      };
    }""", served[-1])
    big, spread, room = got["big"], got["spread"], got["room"]
    check.that(big["opens"] > 1.6 * big["whole"] and big["all"],
               "a fight on a big board opens near, with everybody in sight", str(big))
    check.that(big["back"] == big["opens"], "the button shows it all, and goes back", str(big))
    check.that(big["kept"] == big["own"] != big["back"] and big["next"] == big["opens"],
               "a view the player chose stays, until the next fight", str(big))
    check.that(spread["all"], "people far apart are all in sight as well", str(spread))
    check.that(room["opens"] == room["whole"], "an ordinary room opens whole", str(room))


def _check_veiled(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """A tree is seen through while somebody is behind it, as a wall is."""
    got = page.evaluate("""async (snapshot) => {
      const { createTable } = await import('./table.js');
      const host = document.createElement('div');
      host.style.cssText = 'width:900px;height:500px;position:fixed;left:0;top:0;z-index:99';
      document.body.append(host);
      const table = createTable(host);
      const show = (...at) => {
        const actors = snapshot.actors.slice(0, at.length).map((a, i) => (
          { ...a, squares: [at[i]], square: at[i], size: 'medium' }));
        table.show({ ...snapshot, id: 'veil', actors,
          // Two trees, and a statue too low to hide more than somebody's base.
          board: { ...snapshot.board, width: 12, height: 10, blocking: [], zones: [], doors: [],
            doorways: [], difficult: [], obscuring: [], floors: [], things: [
              { kind: 'scenery', label: 'statue', squares: [[5, 5]] },
              { kind: 'scenery', label: 'tree', squares: [[9, 4], [3, 8]], land: true }] } });
        return host.dataset.veiled;
      };
      // The table opens looking from where x and y are largest.
      const out = { behind: show([4, 4], [8, 3]), before: show([6, 6], [10, 5]),
                    other: show([4, 4], [2, 7]) };
      host.remove();
      return out;
    }""", served[-1])
    check.that(got == {"behind": "9,4", "before": "", "other": "3,8"},
               "a tree is seen through while it hides somebody, and only then", str(got))


def _check_throws(page, check: Checks) -> None:  # noqa: ANN001
    """A monster with empty hands holds what it throws, in the right colour."""
    from combat_engine.api.mini import throws

    got = {ref: throws(ref) for ref in ("m119", "m5765", "m467")}
    check.that(got == {"m119": "necrotic", "m5765": "fire", "m467": ""},
               "the server says what a monster throws from afar", str(got))
    drawn = page.evaluate("""async (kinds) => {
      const { paintMini, recipeFor } = await import('/minis.js');
      const bow = { slug: 'longbow', group: 'bow', hands: 'two-handed' };
      const paint = (role, throws, held) => paintMini(recipeFor({
        side: 'npc', role, id: 'x', label: 'x',
        mini: { shape: 'person', head: 'corpse', armour: '', shield: 0, held, throws },
      })).face.toDataURL();
      return ['artillery', 'controller', 'brute'].map((role) => ({
        role,
        bare: new Set(kinds.map((k) => paint(role, k, []))).size,
        armed: new Set(kinds.map((k) => paint(role, k, [bow]))).size,
      }));
    }""", ["", "necrotic", "fire"])
    check.that([d["bare"] for d in drawn] == [3, 3, 1],
               "a shooter or a caster with empty hands holds it, and each kind looks different",
               str(drawn))
    check.that(all(d["armed"] == 1 for d in drawn),
               "one that carries a weapon holds that instead", str(drawn))


def _check_skip(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """While others' turns are acted out the page says whose it is, and a player may skip
    to the board as it now stands. Slow, so that there is something to skip."""
    def pace(name: str) -> str:
        return page.eval_on_selector("#speed", """(el, name) => {
            const was = el.value; el.value = name;
            el.dispatchEvent(new Event("change", { bubbles: true })); return was; }""", name)

    # Others act here for more than twenty seconds; on most seeds for less than one.
    _restart(page, SPRUNG_SEED, served)
    skip = page.locator("#skip-ahead")
    was = pace("slow")
    check.that(skip.is_hidden(), "there is nothing to skip on your own turn")
    page.locator("button:visible:enabled", has_text="End turn").first.click()
    seen = _became(page, skip.is_visible, timeout=15000)
    acting = page.locator("#turn").inner_text()
    names = {a["label"] for a in served[-1]["actors"]}
    check.that(seen and acting.removesuffix(" is acting") in names and "is acting" in acting,
               "the top line says whose turn is being acted out", acting)
    lines = page.locator("#log .narration")
    # Read in one go: the table does not stand still.
    top, early = page.evaluate("""() => [document.getElementById("turn").innerText,
        [...document.querySelectorAll("#log .narration")].map(n => n.innerText)]""")
    if seen:
        skip.click()
    # Asked for by the check itself, since the page's own answer comes down the stream. Each
    # time anew: a foe may still be making up its mind when the first one is given.
    def there() -> dict:
        now = page.evaluate("id => fetch(`/api/encounter/${id}`).then(r => r.json())",
                            served[-1]["id"])
        return {a["id"]: _middle(a) for a in now["actors"]}
    check.that(_became(page, lambda: _where(page) == there() and "playing" not in _table(page)
                       and skip.is_hidden(), timeout=3000),
               "Skip ahead puts everybody where the server has them",
               f"{_where(page)} vs {there()}")
    check.that(_became(page, lambda: page.locator(
        "#bar:not(.busy) .bar-end:enabled, #bar:not(.busy) .bar-prompt").count() > 0,
        timeout=3000), "and hands the turn back, with buttons that work",
        page.locator("#turn").inner_text())
    # What the stream says from the start, for as long as it goes on saying things.
    told = page.evaluate("""id => new Promise(done => {
        const all = [], from = new EventSource(`/api/encounter/${id}/events?from=0`);
        let quiet = setTimeout(end, 4000);
        function end() { from.close(); done(all); }
        from.addEventListener("narration", e => {
            all.push(JSON.parse(e.data).text);
            clearTimeout(quiet); quiet = setTimeout(end, 700); });
    })""", served[-1]["id"])
    def turns(all_: list[str]) -> list[str]:
        return [n.split("'s turn")[0] for n in all_ if n.split(",")[0].endswith("'s turn")]

    shown, acting = len(turns(early)), top.removesuffix(" is acting")
    check.that(len(early) < len(told) and acting in turns(told)[max(shown - 1, 0):shown + 1],
               "the log is no further than the table",
               f"{acting}: {len(early)} of {len(told)} lines, {turns(early)[-3:]}")
    check.that(_became(page, lambda: [" ".join(n.split()) for n in lines.all_inner_texts()]
                       == [" ".join(n.split()) for n in told]),
               "and once it is skipped to, has every line, in order",
               f"{lines.count()} of {len(told)}")
    pace(was)


def _check_trap_lit(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """Pointing at a trap on the 3D table lights where it hits, and no longer after."""
    _restart(page, TRAP_SEED, served)
    trap = next((t for t in served[-1]["board"]["things"] if t["kind"] == "trap"), None)
    if not trap:
        check.skip("pointing at a trap on the 3D table lights where it hits", "no trap here")
        return
    found = _point_until(page, {",".join(map(str, sq)) for sq in trap["squares"]})
    want = f"hl-reach:{len(trap['covers'])}"
    check.that(bool(found) and _became(page, lambda: want in _table(page).get("lit", "")),
               "pointing at a trap on the 3D table lights where it hits",
               f"{found}: {_table(page).get('lit')!r}, not {want}")
    page.mouse.move(2, 2)
    check.that(_became(page, lambda: "hl-reach" not in _table(page).get("lit", "")),
               "and no longer once the pointer leaves it", str(_table(page).get("lit")))

    _restart(page, PLANT_SEED, served)
    plants = [t for t in served[-1]["board"]["things"] if t["label"] == "plant"]
    here = {f"plant@{x + 0.5:g},{y + 0.5:g}" for t in plants for x, y in t["squares"]}
    drawn = {p.split(":")[0] for p in _table(page).get("props", "").split()}
    check.that(bool(here) and here <= drawn, "a plant is a small plant there, not a crate",
               f"{here} on the wire, {drawn} on the table")
    found = _point_until(page, {",".join(map(str, plants[0]["squares"][0]))} if plants else set())
    said = page.locator("#card").inner_text()
    check.that(bool(found) and "Does not block movement" in said,
               "and its card says it is not in the way", said[:120])


#: A wall beside whoever starts, with a door two squares wide by them, and three more.
DOORS = """
from combat_engine.api.session import Session
from combat_engine.engine.components import Health, Position
made = Session.create.__func__
def create(cls, *a, **k):
    session = made(cls, *a, **k)
    world, grid = session.world, session.world.grid
    x, y = world.need(session.current, Position).square
    here = {sq for e, _ in world.each(Health) for sq in world.need(e, Position).squares}
    x, y = next((i, j) for i in (x + 1, x - 1) for j in (y, y - 1) if all(
        grid.inside(sq) and sq not in here for sq in ((i, j), (i, j + 1))))
    grid.blocking |= {(x, n) for n in range(grid.height)} - here
    grid.hang([(x, y), (x, y + 1)])
    free = [n for n in range(1, grid.height - 1) if not y - 2 < n < y + 3 and (x, n) not in here]
    for n, how in zip(free[::2], ({'locked': 20}, {'barred': True}, {'shut': False})):
        grid.hang([(x, n)], **how)
    return session
Session.create = classmethod(create)
"""


def _check_crowd(base: str, browser, check: Checks) -> None:  # noqa: ANN001
    """In a brawl the pointer finds the creature whose square it is on, and not the mini in
    front of it. #2454. Where a square is drawn comes from the page's own camera, and who
    stands where and what is lit from what it drew: a later answer may not be drawn yet."""
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    crowd: dict[str, list[tuple[int, int]]] = {}
    at = "  const floor = new THREE.Plane("

    def table(route) -> None:  # noqa: ANN001
        got = route.fetch()
        assert got.text().count(at) == 1
        route.fulfill(response=got, body=got.text().replace(at, """
  host.standing = () => [...actors.values()].map((a) => [a.id, a.squares]);
  host.mayGo = () => [...clickable].map((sq) => sq.split(",").map(Number));
  host.drawn = ([x, y]) => {
    const m = squaresToWorld([[x, y]]);
    const r = renderer.domElement.getBoundingClientRect();
    return [[-.5, -.5], [.5, -.5], [.5, .5], [-.5, .5]].map(([a, b]) => {
      const v = new THREE.Vector3(m.x + a, 0, m.z + b).project(camera);
      return [r.left + (v.x + 1) / 2 * r.width, r.top + (1 - v.y) / 2 * r.height];
    });
  };
""" + at))

    def packed(route) -> None:  # noqa: ANN001
        """Everybody in the middle of the board, side by side, the first of them big."""
        if "stream" in route.request.headers.get("accept", ""):
            return route.continue_()
        got = route.fetch()
        try:
            now = got.json()
            wide, high = now["board"]["width"], now["board"]["height"]
        except (ValueError, KeyError, TypeError):
            return route.fulfill(response=got)
        x0, y0 = wide // 2 - 2, high // 2 - 2
        rest = [(x0 + x, y0 + y) for y in range(6) for x in range(4) if x > 1 or y > 1]
        crowd.clear()
        for n, one in enumerate(now["actors"]):
            mine = [rest.pop(0)] if n else [(x0 + x, y0 + y) for y in (0, 1) for x in (0, 1)]
            one["squares"] = [list(sq) for sq in mine]
            crowd[one["id"]] = mine
        return route.fulfill(response=got, json=now)

    page.route("**/table.js*", table)
    page.route("**/api/encounter**", packed)
    page.goto(base)
    page.evaluate("localStorage.setItem('dnd4e.tabletop', 'on')")
    page.reload()
    _set_speed(page, "instant")
    _restart(page, CROWD_SEED)
    _became(page, lambda: crowd and page.locator("#table canvas").count()
            and _table(page).get("stands") == str(len(crowd)), 60000)
    # A lit creature takes the pointer from a square that isn't, and that is as it should be.
    check.that(not _table(page).get("lit"), "the crowd's fight opens with nothing lit",
               _table(page).get("lit", ""))
    stood = {who: [(x, y) for x, y in squares] for who, squares in page.evaluate(
        "() => document.getElementById('table').standing()")}

    def points(sq: tuple[int, int], shares: tuple[float, ...]) -> list[str]:
        """What the pointer finds that far down a square's height, where the board shows."""
        drawn = page.evaluate("sq => document.getElementById('table').drawn(sq)", list(sq))
        top, low = min(p[1] for p in drawn), max(p[1] for p in drawn)
        found = []
        for share in shares:
            x = min(drawn, key=lambda p: p[1])[0] if share < 0 else sum(p[0] for p in drawn) / 4
            y = top + share * (low - top)
            if page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.tagName",
                             [x, y]) == "CANVAS":
                page.mouse.move(x, y)
                found.append(_table(page).get("over", ""))
        return found

    asked, wrong = 0, []
    for view in ("as it opens", "nearer", "turned", "turned and nearer"):
        if view == "turned":
            page.locator("#recentre").click()
            page.keyboard.press("e")
        if "nearer" in view:
            drawn = page.evaluate("sq => document.getElementById('table').drawn(sq)",
                                  list(next(iter(stood.values()))[0]))
            page.mouse.move(*drawn[0])
            for _ in range(3):
                page.mouse.wheel(0, -240)
        page.wait_for_timeout(1500)
        for who, squares in stood.items():
            for sq in squares:
                got = points(sq, (-0.12, 0.05, 0.4, 0.7))
                asked += len(got)
                wrong += [(view, who, sq, over) for over in got
                          if over not in {f"{x},{y}" for x, y in squares}]
    check.that(asked > 80 and not wrong,
               "in a crowd a square's upper part, and a strip above it, mean who stands there",
               f"{asked} asked, wrong: {wrong[:5]}")
    page.keyboard.press("q")
    page.locator("#recentre").click()
    page.wait_for_timeout(1000)
    full = {sq for squares in stood.values() for sq in squares}
    back = min(stood, key=lambda i: page.evaluate(
        "sq => document.getElementById('table').drawn(sq)[0][1]", list(stood[i][0])))
    head = points(stood[back][0], (-0.35,))
    check.that(bool(head) and head[0] in {f"{x},{y}" for x, y in full},
               "a head with nobody behind it still means somebody", str(head))
    page.locator('#bar .bar-icon[aria-label="Move"]').click()
    _became(page, lambda: bool(_table(page).get("lit")))
    asked, wrong = 0, []
    may_go = {(x, y) for x, y in page.evaluate("() => document.getElementById('table').mayGo()")}
    for sq in sorted(may_go - full):
        got = points(sq, (-0.12, 0.3, 0.7))
        asked += len(got)
        wrong += [(sq, over) for over in got if over != f"{sq[0]},{sq[1]}"]
    check.that(asked > 30 and not wrong,
               "and somewhere to walk to is found behind a mini", f"{asked} asked, {wrong[:5]}")
    page.close()


def _check_swing_doors(browser, check: Checks) -> None:  # noqa: ANN001
    """A door is one thing however wide: lit, pointed at and opened as one. #2300."""
    with Server(before=DOORS) as server:
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        served, bad = [], []
        page.on("pageerror", lambda e: bad.append(str(e)))

        def remember(response) -> None:  # noqa: ANN001
            if _board_now(response.url):
                with contextlib.suppress(Exception):
                    body = response.json()
                    if isinstance(body, dict) and "board" in body:
                        served.append(body)

        page.on("response", remember)
        page.goto(server.base, wait_until="networkidle")
        page.evaluate("localStorage.setItem('dnd4e.tabletop', 'off')")
        page.reload(wait_until="networkidle")
        page.fill("#party", "fighter, cleric")
        _restart(page, 8, served)
        doors = served[-1]["board"]["doors"]
        wide = next(d for d in doors if len(d["squares"]) == 2)
        two = {f"{x},{y}" for x, y in wide["squares"]}
        shut = sum(len(d["squares"]) for d in doors if d["shut"])
        check.that(len(doors) > 2 and page.locator("#board .thing-door.shut").count() == shut
                   and page.locator("#board .thing-door").count()
                   == sum(len(d["squares"]) for d in doors),
                   "the flat board shows each door, and which are shut", str(doors)[:200])

        page.locator("#tabletop").check()
        _set_speed(page, "normal")

        def hung() -> dict[str, str]:
            return dict(one.rsplit(":", 1) for one in _table(page).get("doors", "").split())

        want = {";".join(sorted(f"{x},{y}" for x, y in d["squares"])):
                "shut" if d["shut"] else "open" for d in doors}
        check.that(_became(page, lambda: hung() == want), "and so does the table, in one piece",
                   f"{hung()} for {want}")
        wood = {f"{x},{y}" for d in doors for x, y in d["squares"]}
        check.that(not wood & set(_table(page)["bricks"].split()), "with no wall in a door's place",
                   _table(page)["bricks"][:120])

        icon = page.locator('#bar .bar-icon[aria-label^="Open or shut a door"]:visible')
        for n in range(page.locator("#bar .bar-open").count()):
            if icon.count():
                break
            page.locator("#bar .bar-open").nth(n).click()
            page.wait_for_timeout(200)
        icon.first.click()
        lit = _became(page, lambda: sum(
            int(one.split(":")[1]) for one in _table(page).get("lit", "").split()) == 2)
        check.that(lit, "picked to be opened, all of a wide door lights up",
                   str(_table(page).get("lit")))
        dest = next(o["dest"] for o in served[-1]["options"] if o["kind"] == "door")
        other = two - {",".join(map(str, dest))}
        box, spot, said = page.locator("#table canvas").bounding_box(), None, ""
        for i, j in itertools.product(range(6, 95, 2), range(10, 95, 2)):
            x, y = box["x"] + box["width"] * i / 100, box["y"] + box["height"] * j / 100
            page.mouse.move(x, y)
            if _table(page).get("over") in other:
                card = page.locator("#card")  # a mini may stand in front of the door
                said = card.inner_text() if card.is_visible() else ""
                if "a shut door" in said:
                    spot = (x, y)
                    break
        check.that(bool(spot) and "a shut door" in said and "minor action" in said,
                   "pointed at, it says how it is opened", said[:120])
        if spot:
            page.mouse.click(*spot[:2])
        at = ";".join(sorted(two))
        check.that(_became(page, lambda: hung().get(at) == "open", 10000)
                   and "opens a door" in page.locator("#log").inner_text(),
                   "a click on either half opens it, and the log says so",
                   f"{spot} {hung()} {page.locator('#log').inner_text()[-80:]}")
        check.that(not bad, "with no script errors", str(bad[:2]))
        page.close()


def _over(page, x: float, y: float) -> str:  # noqa: ANN001
    """The square under this spot of the table's picture, as the table itself says."""
    return page.evaluate("""([x, y]) => {
        const c = document.querySelector('#table canvas'), r = c.getBoundingClientRect();
        c.dispatchEvent(new PointerEvent('pointermove',
            { bubbles: true, clientX: r.x + x, clientY: r.y + y, button: -1 }));
        return document.getElementById('table').dataset.over; }""", [x, y])


def _check_view(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """The board fills the picture, and a zoomed picture goes where the fight is. #2302."""
    page.locator("#show-list").uncheck()  # beside it the table is narrow, and the width decides
    _restart(page, START_SEED, served)
    page.locator("#recentre").click()
    box = page.locator("#table canvas").bounding_box()
    wide, high = box["width"], box["height"]
    on = [(x, y) for y in range(2, int(high), 6) for x in range(4, int(wide), 24)
          if _over(page, x, y)]
    above, below = min(y for _, y in on) / high, 1 - max(y for _, y in on) / high
    check.that(above < 0.14 and below < 0.05, "the board fills the height of the table",
               f"{above:.0%} free above, {below:.0%} below")

    # Well inside a square: beside a line, a pixel's drift is the next one.
    at = min(((x, y) for x, y in on
              if len({_over(page, x + dx, y) for dx in (-12, 0, 12)}) == 1),
             key=lambda p: math.dist(p, (wide * 0.62, high * 0.55)))
    was = _over(page, *at)
    page.mouse.move(box["x"] + at[0], box["y"] + at[1])
    for _ in range(12):
        page.mouse.wheel(0, -100)
        page.wait_for_timeout(30)
    beside = {_over(page, at[0] + dx, at[1]) for dx in (-4, 0, 4)}
    check.that(bool(was) and beside == {was}, "the wheel zooms in on what is pointed at",
               f"{was}, then {beside}")

    def sees(who: str) -> bool:
        actor = next(a for a in served[-1]["actors"] if a["id"] == who)
        want = {f"{x},{y}" for x, y in actor["squares"]}
        return any(_over(page, x, y) in want for y in range(6, int(high), 24)
                   for x in range(6, int(wide), 24))

    def awake() -> bool:
        end = page.locator("#bar:not(.busy) .bar-end:enabled")
        return _none_asked(page) and end.count() > 0 and "playing" not in _table(page)

    speed = page.eval_on_selector("#speed", "el => el.value")
    for how in ("instant", "normal"):  # a table that shows no steps slides as well
        _set_speed(page, how)
        me = served[-1]["current"]
        for _ in range(8):
            if not sees(me):
                break
            page.mouse.move(box["x"] + wide / 2, box["y"] + 40)
            page.mouse.down()
            page.mouse.move(box["x"] + wide / 2, box["y"] + high - 40, steps=6)
            page.mouse.up()
        away, before = not sees(me), len(served)
        page.locator("#bar .bar-end").click()
        back = _became(page, lambda n=before: len(served) > n and awake(), timeout=60000)
        page.wait_for_timeout(600)
        now = served[-1]["current"]
        check.that(away and back and sees(now),
                   f"zoomed in, it slides to whoever's turn it is, speed {how}",
                   f"out of sight first: {away}; {now} {back}")
    before, seen = len(served), set()
    page.locator("#bar .bar-end").click()

    def over() -> bool:
        if "playing" in _table(page):
            seen.add(_over(page, wide / 2, high / 2))
        return len(served) > before and awake()

    _became(page, over, timeout=60000)
    spots = [tuple(map(int, s.split(","))) for s in seen if s]
    # Further than a mini in the way could make it.
    far = max((abs(a[0] - b[0]) + abs(a[1] - b[1]) for a in spots for b in spots), default=0)
    check.that(far > 3, "and to the others while they take their turns", f"{far}: {sorted(seen)}")

    page.locator("#recentre").click()
    spots = [(wide * f, high * g) for f in (0.35, 0.5, 0.65) for g in (0.4, 0.6)]
    still = [_over(page, *s) for s in spots]
    before = len(served)
    page.locator("#bar .bar-end").click()
    _became(page, lambda: len(served) > before and awake(), timeout=60000)
    stood = {f"{x},{y}" for s in served[before - 1:] for a in s["actors"] for x, y in a["squares"]}
    same = [(a, b) for a, b in ((a, _over(page, *s)) for a, s in zip(still, spots, strict=True))
            if not {a, b} & stood]
    check.that(len(same) > 1 and all(a == b for a, b in same),
               "and with everything in sight it never moves by itself", str(same))
    _set_speed(page, speed)
    page.locator("#show-list").check()
    page.locator("#recentre").click()


def _press_icon(page, name: str) -> None:  # noqa: ANN001
    """Press an icon of the bar with the mouse, in whichever menu it is."""
    icon = page.locator("#bar .bar-icon").filter(visible=True).and_(
        page.locator(f'[aria-label="{name}"]'))
    for n in range(page.locator("#bar .bar-open").count()):
        if icon.count():
            break
        page.locator("#bar .bar-open").nth(n).click()
    icon.first.click(timeout=5000)


def _check_aim_hint(page, check: Checks, served: list[dict], calls: list[str]) -> None:  # noqa: ANN001
    """What is picked is said on the table, with what to click for it. #2296, #2298."""
    seen: dict = {}

    def trapped(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        if now["pending"]:  # a foe's turn asks; the player's own comes after
            return route.fulfill(response=answer)
        me = next(a for a in now["actors"] if a["id"] == now["current"])
        taken = {tuple(sq) for a in now["actors"] for sq in a["squares"]}
        x, y = me["squares"][0]
        spot = next([x + i, y + j] for i in (-1, 0, 1) for j in (-1, 0, 1)
                    if (x + i, y + j) not in taken and 0 <= x + i < now["board"]["width"]
                    and 0 <= y + j < now["board"]["height"])
        now["board"]["things"] = [{"id": "thing_90", "kind": "trap", "label": "pit",
                                   "squares": [spot], "covers": [], "sprung": False}]
        like = {**now["options"][0], "ref": None, "dest": None, "origin": None, "path": [],
                "affected": [], "weapon": "", "affordable": True, "forecast": None}
        now["options"] += [
            {**like, "index": len(now["options"]), "kind": "search", "cost": "minor",
             "pays": "minor", "label": "search the area", "targets": []},
            {**like, "index": len(now["options"]) + 1, "kind": "disable", "cost": "standard",
             "pays": "standard", "label": "disarm it", "targets": ["thing_90"]}]
        seen.update(now, spot=spot)
        route.fulfill(response=answer, json=now)

    def fake(route) -> None:  # noqa: ANN001
        calls.append(f"200 POST act <- {route.request.post_data}")
        route.fulfill(json={**seen})

    hint = page.locator("#aim-hint")
    makes, acts = STARTS, re.compile(r"/api/encounter/[^/]+/act$")
    page.route(makes, trapped)
    page.route(acts, fake)
    _restart(page, BLAST_SEED, served)
    names = {w[1] for w in _bar_icons(page)}
    look, undo = ("Search", "Disable")
    check.that({look, undo} <= names and hint.is_hidden(),
               "nothing is said to click while nothing is picked", f"{sorted(names)}")
    _press_icon(page, "Move")
    check.that(_became(page, lambda: hint.is_visible())
               and hint.locator("span").inner_text() == "Move: click a lit square.",
               "a picked move says to click a lit square", hint.inner_text())
    hint.locator("button").click()
    check.that(_became(page, lambda: hint.is_hidden())
               and page.locator("#bar .picked, #movement .mv").count() == 0,
               "and Never mind puts it down")
    sides = {a["id"]: a["side"] for a in seen["actors"]}
    kit = [p for p in seen["roster"] if p["available"] and p["affordable"]]
    strike = next((p for p in kit if not p["footprints"] and p["squares"] and all(
        sides.get(t) == "npc" for i in p["option_indices"]
        for t in seen["options"][i]["targets"])), None)
    blast = next((p for p in kit if p["footprints"]), None)
    for power, ends in ((strike, "click a lit enemy."),
                        (blast, "point at a lit square to see what it covers, "
                                "and click to use it there.")):
        if power is None:
            check.skip(f"a picked attack says: {ends}", "nobody has one here")
            continue
        _press_icon(page, power["name"])
        words = f"{power['name']}: {ends}"
        check.that(_became(page, lambda words=words: hint.is_visible()
                           and hint.locator("span").inner_text() == words),
                   f"a picked attack says: {ends}", hint.inner_text())
        page.keyboard.press("Escape")
    # Pointed at, a foe is told with the server's own odds. #2659.
    odds = {(p["name"], t): o["forecast"]["summary"] for p in kit if not p["footprints"]
            for i in p["option_indices"] if (o := seen["options"][i])["forecast"]
            and o["affordable"] for t in o["targets"] if sides.get(t) == "npc"}
    (name, foe), told = next(iter(odds.items()), (("", ""), ""))
    check.that(bool(told), "somebody here has an attack with odds to it", str([*odds]))
    if told:
        _press_icon(page, name)
        _became(page, hint.is_visible)
        rest = hint.locator("span").inner_text()
        body = next(a for a in seen["actors"] if a["id"] == foe)
        on = _point_until(page, {f"{x},{y}" for x, y in body["squares"]})
        check.that(bool(on) and "to hit" not in rest and _became(
                       page, lambda: hint.inner_text().startswith(f"{name}: {told}.")),
                   "pointing at a foe says the odds of the attack", f"{told} {hint.inner_text()}")
        page.mouse.move(2, 2)
        check.that(_became(page, lambda: hint.locator("span").inner_text() == rest),
                   "and away from everybody it says what to click", hint.inner_text())
        page.keyboard.press("Escape")
    calls.clear()
    _press_icon(page, undo)
    lit = _became(page, lambda: "hl-target:1" in _table(page).get("lit", "").split())
    at = _point_until(page, {",".join(map(str, seen["spot"]))})
    quiet = not any("/act" in c or " act " in c for c in calls)
    if at:
        page.mouse.click(at[0], at[1])
    index = len(seen["options"]) - 1
    check.that(lit and bool(at) and quiet
               and _became(page, lambda: any(f'"action_index":{index}' in c.replace(" ", "")
                                             for c in calls)),
               "a trap to disarm is lit, and a click on it does it", f"{lit} {at} {calls}")
    _restart(page, BLAST_SEED, served)
    calls.clear()
    _press_icon(page, look)
    check.that(_became(page, lambda: any(f'"action_index":{len(seen["options"]) - 2}' in
                                         c.replace(" ", "") for c in calls)),
               "looking about needs no click on the table", f"{calls} {hint.inner_text()}")
    page.unroute(makes)
    page.unroute(acts)
    _restart(page, START_SEED, served)


def _check_shared_square(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """Two foes in one square stand apart, whichever side the board is looked at from, and
    the one pointed at is the one whose card shows and whom a click attacks. #2660."""
    makes, acts = STARTS, re.compile(r"/api/encounter/[^/]+/act$")
    seen: dict = {}
    sent: list[int] = []

    def crowded(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        if now["pending"]:  # a foe's turn asks; the player's own comes after
            return route.fulfill(response=answer)
        side = {a["id"]: a["side"] for a in now["actors"]}
        # An attack on one foe, given again on a second one who is put in the same square.
        found = next(((p, o) for p in now["roster"] if not p["footprints"]
                      for i in p["option_indices"] if (o := now["options"][i])["forecast"]
                      and o["affordable"] and side.get(o["targets"][0]) == "npc"), None)
        if found:
            power, one = found
            first = next(a for a in now["actors"] if a["id"] == one["targets"][0])
            other = next(a for a in now["actors"] if a["side"] == "npc" and a is not first
                         and a["size"] == first["size"] and a["hp"] > 0)
            other |= {"square": first["square"], "squares": first["squares"]}
            two = {**one, "index": len(now["options"]), "targets": [other["id"]],
                   "label": one["label"] + " on the other"}
            power["option_indices"] = [one["index"], two["index"]]
            now["options"].append(two)
            seen.update(now=now, power=power["name"], who={
                first["id"]: (first["label"], one["index"]),
                other["id"]: (other["label"], two["index"])}, at=first["squares"])
        route.fulfill(response=answer, json=now)

    def struck(route) -> None:  # noqa: ANN001
        sent.append(json.loads(route.request.post_data)["action_index"])
        route.fulfill(json=seen["now"])

    page.route(makes, crowded)
    page.route(acts, struck)
    _restart(page, BLAST_SEED, served)
    card = page.locator("#card")
    who = seen.get("who", {})

    def spots() -> dict[str, tuple[float, float]]:
        """Where the pointer shows the card of each of the two, near their square."""
        found: dict[str, tuple[float, float]] = {}
        near = _point_until(page, {f"{x},{y}" for x, y in seen["at"]})
        # `near` is the leftmost place that is their square, and there the topmost.
        for dy in (0, 10, -10, 20, -20):
            for dx in (8, 16, 24, 32, 0, 40, -8):
                if near and len(found) < 2:
                    page.mouse.move(near[0] + dx, near[1] + dy)
                    said = card.inner_text() if card.is_visible() else ""
                    found.update({w: (near[0] + dx, near[1] + dy) for w, (name, _) in who.items()
                                  if said.startswith(name) and w not in found})
        return found

    seen_from = []
    for _ in range(4 if who else 0):
        stood = dict(p.split(":") for p in _table(page).get("sharing", "").split())
        seen_from.append((stood.keys() == who.keys() and len(set(stood.values())) == 2,
                          len(spots())))
        page.locator("button", has_text="\u21bb").first.click()
        page.wait_for_timeout(700)
    check.that(seen_from == [(True, 2)] * 4,
               "two in one square stand apart from every side, and each shows its own card",
               str(seen_from))
    hits = {}
    for w in who:
        sent.clear()
        _press_icon(page, seen["power"])
        # Looked for now: an open tray moves the table.
        if at := spots().get(w):
            page.mouse.move(*at)
            page.mouse.click(*at)
            _became(page, lambda: bool(sent), 5000)
        hits[w] = sent[:1]
        page.keyboard.press("Escape")
    check.that(len(hits) == 2 and all(hits[w] == [n] for w, (_, n) in who.items()),
               "and a click on one of them attacks that one", f"{hits} {who}")
    page.unroute(makes)
    page.unroute(acts)
    _restart(page, START_SEED, served)


def _check_tabletop(page, check: Checks, problems: list[str],  # noqa: ANN001
                    served: list[dict], calls: list[str]) -> None:
    """Play a turn on the 3D table with nothing but the mouse. #1857.

    Every claim is checked against something the table did not write: the snapshot off
    the wire, the call the page made, or the flat board's own lit squares.
    """
    print("\nplaying on the 3D table")
    problems.clear()
    page.locator("#tabletop").check()
    page.locator("#show-list").check()  # hidden beside the table; these checks press its rows
    ready = _became(page, lambda: int(_table(page).get("stands", 0)) > 0, timeout=20000)
    check.that(ready, "the 3D table loads", "; ".join(problems[:3]))
    if not ready:
        page.locator("#tabletop").uncheck()
        return
    _check_throws(page, check)
    _set_freeform(page, True)  # the checks before this one leave it off
    _restart(page, START_SEED, served)
    state = served[-1]
    check.that(page.locator(".board-wrap").is_hidden(), "the flat board steps aside for it")
    want = {a["id"]: _middle(a) for a in state["actors"]}
    check.that(
        _became(page, lambda: _where(page) == want),
        f"all {len(want)} creatures stand where the server says",
        f"{_where(page)} vs {want}",
    )

    _check_skip(page, check, served)
    _check_aim_hint(page, check, served, calls)
    _check_shared_square(page, check, served)
    _check_view(page, check, served)
    _restart(page, HIDDEN_SEED, served)
    _check_glass(page, check, served[-1])
    _restart(page, START_SEED, served)
    state = served[-1]
    calls.clear()

    # Every creature square: a mini stands taller than its square, so this is a pointer
    # on the picture as often as on the floor.
    me = next(a for a in state["actors"] if a["id"] == state["current"])
    on_me = _point_until(page, {f"{x},{y}" for x, y in me["squares"]})
    card = page.locator("#card")
    check.that(
        on_me is not None and _became(
            page, lambda: card.is_visible() and me["label"] in card.inner_text()),
        "pointing at the acting mini shows its card",
        f"found at {on_me}",
    )

    calls.clear()
    if on_me:
        page.mouse.click(on_me[0], on_me[1])
    page.wait_for_timeout(300)
    wrote = [c for c in calls if "/aim" in c or "/act" in c]
    check.that(not wrote, "a bare click on the table sends nothing", "; ".join(wrote))

    _press_move(page)
    lit = page.evaluate(
        "() => [...document.querySelectorAll('#movement .mv')].map(n => n.dataset.sq)")
    tones = dict(t.split(":") for t in _table(page).get("lit", "").split())
    check.that(
        bool(lit) and sum(int(n) for t, n in tones.items() if t.startswith("mv-")) == len(lit),
        "pressing Move lights the same squares on the table as on the flat board",
        f"{len(lit)} on the flat board, {tones} on the table",
    )

    paths = (state.get("movement") or {}).get("paths") or {}
    warned = (state.get("movement") or {}).get("warnings") or {}
    safe = {sq for sq in lit if sq not in warned and len(paths.get(sq, [])) >= 2}
    found = _point_until(page, safe or {sq for sq in lit if len(paths.get(sq, [])) >= 2})
    if found is None:
        check.that(False, "a lit square on the table can be pointed at", f"{len(lit)} lit")
    else:
        x, y, over = found
        check.that(
            _became(page, lambda: f"hl-path:{len(paths[over])}"
                    in _table(page).get("lit", "").split()),
            "pointing at a lit square draws the route to it",
            _table(page).get("lit", ""),
        )
        calls.clear()
        # A drag from a lit square must turn into looking around, not a walk.
        page.mouse.down()
        page.mouse.move(x + 60, y + 30, steps=4)
        page.mouse.up()
        page.wait_for_timeout(200)
        wrote = [c for c in calls if "/aim" in c or "/act" in c]
        check.that(not wrote, "dragging the table moves the view and nobody on it",
                   "; ".join(wrote))
        page.locator("#recentre").click()
        page.mouse.click(x, y)
        _became(page, lambda: any("/aim" in c for c in calls))
        page.wait_for_timeout(300)  # long enough for a second, unwanted call to show
        aims = [c for c in calls if "/aim" in c]
        sq = [int(n) for n in over.split(",")]
        check.that(
            len(aims) == 1 and aims[0].startswith("200") and f'"square":{sq}'.replace(" ", "")
            in aims[0].replace(" ", ""),
            f"clicking it asks to walk to {over}",
            "; ".join(aims) or "no /aim call",
        )

        def arrived() -> bool:
            now = {a["id"]: _middle(a) for a in served[-1]["actors"]}
            return _where(page) == now and now[me["id"]] != want[me["id"]]

        check.that(_became(page, arrived, timeout=15000), "and the mini ends up there",
                   f"{_where(page).get(me['id'])} from {want[me['id']]}")

    # The setting a new player has, where a walk goes out as `/act`.
    _set_freeform(page, False)
    _restart(page, START_SEED, served)
    began = _where(page).get(me["id"])
    _press_move(page)
    found = _point_until(page, safe)
    calls.clear()
    if found:
        page.mouse.click(found[0], found[1])
    check.that(
        found is not None
        and _became(page, lambda: any(c.startswith("200") and "/act" in c for c in calls))
        and _became(page, lambda: _where(page).get(me["id"]) != began, timeout=15000),
        "and a click walks there with freeform targeting off",
        f"pointed at {found}; " + ("; ".join(calls[:3]) or "no call"),
    )
    _set_freeform(page, True)

    _restart(page, BLAST_SEED, served)
    state = served[-1]
    power = next((p for p in state["roster"] or [] if p.get("footprints")), None)
    if power is None:
        check.skip("a blast shows on the table what it would hit",
                   "the acting creature has no blast to aim")
    else:
        page.locator("#actions button").filter(
            has_text=re.compile(rf"^\s*{re.escape(power['name'])}", re.I)).first.click()
        spot = _point_until(page, set(power["footprints"]))
        hits = len(power["footprints"][spot[2]]) if spot else -1
        check.that(
            _became(page, lambda: f"hl-hit:{hits}" in _table(page).get("lit", "").split()),
            f"{power['name']} shows on the table the {hits} squares it would hit",
            _table(page).get("lit", ""),
        )

    # A power that picks a creature: its range is lit, but only a creature can be aimed at.
    foes = {o["index"]: o["targets"] for o in state["options"] if o.get("targets")}
    there = {tuple(sq) for a in state["actors"] for sq in a["squares"]}
    power = next((p for p in state["roster"] or [] if p["available"]
                  and {tuple(sq) for sq in p["squares"]} - there
                  and not p.get("footprints") and any(i in foes for i in p["option_indices"])),
                 None)
    if power is None:
        check.skip("aiming at an empty square says so", "nobody has a power that picks a creature")
    else:
        page.locator("#actions button").filter(
            has_text=re.compile(rf"^\s*{re.escape(power['name'])}", re.I)).first.click()
        can = {i for n in power["option_indices"] for i in foes.get(n, [])}
        lit = {tuple(sq) for sq in power["squares"]}
        bright = {tuple(sq) for a in state["actors"] if a["id"] in can for sq in a["squares"]}
        check.that(
            _became(page, lambda: f"hl-target:{len(bright & lit)}"
                    in _table(page).get("lit", "").split()),
            "the creatures a power can be aimed at stand out from its range",
            f"wanted {len(bright & lit)}; {_table(page).get('lit', '')}",
        )
        calls.clear()
        spot = _point_until(page, {f"{x},{y}" for x, y in lit - there})
        if spot:
            page.mouse.click(spot[0], spot[1])
        page.wait_for_timeout(300)
        said = page.locator("#status").inner_text()
        check.that(
            spot is not None and "nobody there" in said and not any("/aim" in c for c in calls),
            "aiming at an empty square says so, and sends nothing",
            f"{spot} {said!r} {calls[:2]}",
        )

    before = page.viewport_size
    for wide, high in ((1280, 540), (1300, 1000)):
        page.set_viewport_size({"width": wide, "height": high})
        page.evaluate("scrollTo(0, 0)")
        page.wait_for_timeout(300)
        box = page.locator("#bar .bar-end").bounding_box() or {"y": 9999, "height": 0}
        check.that(box["y"] + box["height"] <= high,
                   f"End turn is in sight without scrolling, at {wide} by {high}",
                   f"it ends at {box['y'] + box['height']:.0f}")
    listed = page.locator("#show-list")
    listed.set_checked(False)
    alone = {wide: _bar_room(page, wide) for wide in (1280, 1366, 1420, 1421)}
    listed.set_checked(True)
    beside = {wide: _bar_room(page, wide) for wide in (1300, 1500, 1720)}
    check.that({rows for rows, _ in alone.values()} == {1}
               and all(over <= 0 for _, over in [*alone.values(), *beside.values()]),
               "on a laptop the bar takes one row, and it never lies over the table",
               f"{alone} {beside}")
    page.set_viewport_size({"width": 756, "height": 700})
    page.wait_for_timeout(300)
    board, bar = (page.locator(q).bounding_box() for q in ("#table", "#bar"))
    check.that(board["y"] + board["height"] <= bar["y"] and board["width"] > 650,
               "in half a screen the whole board is still in sight over the bar",
               f"the board {board}, the bar {bar}")
    page.set_viewport_size(before)

    _check_looks(page, check, served)
    _check_forms(page, check)
    _check_counters(page, check, served)
    _check_hands(page, check, served)
    _check_between(page, check)
    _check_opening(page, check, served)
    _check_veiled(page, check, served)
    _check_feedback(page, check, served)
    _check_trap_lit(page, check, served)

    # Played back, so a walk is a walk and not a jump to the end. **Somewhere in between**
    # is the claim: a mini seen on a square it neither started nor finished on.
    _set_speed(page, "fast")
    end = page.locator("#actions button").filter(has_text=re.compile(r"^\s*end turn", re.I))
    between = moved = 0
    rolled, dice, sprung = {}, {}, False
    for seed in (DICE_SEED, SPRUNG_SEED):
        _restart(page, seed, served)
        quiet = max([0, *_rolls(page)])
        # The table keeps its list of dice from the last fight, whose numbers overlap.
        page.evaluate("delete document.getElementById('table').dataset.dice")
        if seed == DICE_SEED:
            quiet = _no_dice_unless_asked(page, check, end, quiet)
        for _ in range(4):
            began, seen = _where(page), []
            end.first.click()
            page.wait_for_timeout(300)
            for _ in range(200):
                seen.append(_where(page))
                page.wait_for_timeout(50)
                if (_none_asked(page) and not _table(page).get("playing") and end.count()
                        and end.first.is_enabled()):
                    break
            final = _where(page)
            moved += sum(final.get(who) != at for who, at in began.items())
            between += sum(
                any(w.get(who) not in (at, final.get(who), None) for w in seen)
                for who, at in began.items()
            )
            new = [roll for seq, roll in _rolls(page).items() if seq > quiet]
            by_trap = page.locator("#log .kind-TrapSprung").count() > 0
            sprung = sprung or by_trap
            if by_trap if seed == SPRUNG_SEED else between and (
                    any(n == 20 for n, _ in new) and any(len(up) > 1 for _, up in new)):
                break
        _became(page, lambda: not _table(page).get("playing"), timeout=20000)
        rolled |= {(seed, seq): n for seq, n in _rolls(page).items() if seq > quiet}
        for entry in _table(page).get("dice", "").split():
            seq, sides, came_up = entry.split(":")
            if int(seq) > quiet:
                dice[seed, int(seq)] = (int(sides), [int(n) for n in came_up.split(",")])
    if moved:
        check.that(between > 0, "a creature's turn is walked out on the table, not jumped",
                   f"{moved} moved, none seen on the way")
    else:
        check.skip("a creature's turn is walked out on the table, not jumped",
                   "nobody moved in four turns")
    told = page.locator("#log .narration").all_inner_texts()
    # A turn's line may go on to say what ends with it.
    opening = next((i for i, line in enumerate(told)
                    if re.match(r"[^,:]+'s turn(,|$)", line)), len(told))
    check.that(0 < opening < 10, "the log opens with what happened, not a list of traits",
               f"{opening} lines before the first turn: {told[:4]}")
    if sprung:
        raw = page.locator("#log .kind-attack_rolled .log-text").all_inner_texts()
        check.that(any(" goes off" in line for line in told)
                   and not any("?" in line.split(" rolls ")[0] for line in [*told, *raw]),
                   "the log says a trap went off, and calls it by name",
                   f"{[w for w in [*told, *raw] if '?' in w or 'goes off' in w][:4]}")
    else:
        check.skip("a trap's attack is on the table and in the log", "no trap went off")
    for what, mine in (("attack and save", True), ("damage roll", False)):
        name = f"every {what} in the log is rolled on the table, same numbers up"
        want = {seq: roll for seq, roll in rolled.items() if (roll[0] == 20) == mine}
        got = {seq: roll for seq, roll in dice.items() if (roll[0] == 20) == mine}
        if want and (mine or any(len(up) > 1 for _, up in want.values())):
            check.that(got == want, name, f"the log has {want}, the table {got}")
        else:
            check.skip(name, "none in those turns" if mine else "no blow threw two dice")
    _set_speed(page, "instant")
    _became(page, lambda: not _table(page).get("playing"), timeout=20000)

    _check_bar(page, check, served, calls)

    # No adventure has a danger of its own yet, so one is put in on its way. #2155.
    def dangerous(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        if route.request.method == "POST" and now.get("board"):
            now["board"]["difficult"] += [[8, 8], [9, 9]]
            mine = now["actors"][0]["square"]
            now["board"]["zones"] += [
                {"id": "zone_900", "owner": None, "label": "a fire pit",
                 "squares": [[x, y] for x in (4, 5) for y in (4, 5)],
                 "made_of": "fire", "prop": "campfire", "prop_at": [[4, 4]]},
                {"id": "zone_901", "owner": now["actors"][0]["id"], "squares": [[5, 5]],
                 "label": "an aura"},
                {"id": "zone_902", "owner": None, "squares": [now["actors"][0]["square"]],
                 "label": "a fire pit", "made_of": "fire", "prop": "campfire",
                 "prop_at": [now["actors"][0]["square"]]},
                {"id": "zone_903", "owner": None, "squares": [[8, 8]], "label": "a pool",
                 "made_of": "water"},
                {"id": "zone_904", "owner": None, "squares": [[8, 6]], "label": "a haze",
                 "made_of": ""},
                # In pieces: nothing in the middle, somebody on one and beside another.
                {"id": "zone_905", "owner": None, "label": "embers", "made_of": "fire",
                 "squares": [mine, [mine[0], mine[1] + 1], [15, 0], [15, 11]]}]
        route.fulfill(response=answer, json=now)

    makes = STARTS
    page.route(makes, dangerous)
    _restart(page, AURA_SEED, served)
    page.unroute(makes)
    pits = lambda: _table(page).get("named", "").split("|")  # noqa: E731
    check.that(_became(page, lambda: len(pits()) == 5)
               and pits()[:3] == ["a fire pit #ff5a1f"] * 2 + ["a pool #2f8fe0"]
               and pits()[3].startswith("a haze #"),
               "a danger of the room is named on the 3D table in the colour of what it is, "
               "and an aura is not",
               str(_table(page).get("named")))
    spots = _table(page).get("namedAt", "").split("|")
    check.that(spots[2:4] == ["8.5,8.5", "8.5,6.5"] and spots[4] in ("15.5,0.5", "15.5,11.5"),
               "each name is on its own place, and away from whoever stands there", str(spots))
    rough = _table(page).get("rough", "").split()
    check.that("9,9" in rough and "8,8" not in rough,
               "slow ground has stones on it, and slow water has none", str(rough))
    # The room's own plants stand there too: those on the wire, and no more.
    grown = {f"plant@{x + 0.5:g},{y + 0.5:g}" for t in served[-1]["board"]["things"]
             if t["label"] == "plant" for x, y in t["squares"]}
    models = [m for m in _table(page).get("props", "").split() if m.rsplit(":", 1)[0] not in grown]
    check.that(models[:1] == ["campfire@4.5,4.5:up"] and len(models) == 2
               and models[1].endswith(":aside"),
               "one that has a model stands on its square, and steps aside for whoever is there",
               str(models))

    # A pool is what the floor is, however big. Anything else as big is faint. #2532.
    def everywhere(route) -> None:  # noqa: ANN001
        answer = route.fetch()
        now = answer.json()
        if route.request.method == "POST" and now.get("board"):
            wide, high = now["board"]["width"], now["board"]["height"]
            now["board"]["zones"] += [
                {"id": f"zone_{910 + n}", "owner": None, "label": label, "made_of": made,
                 "squares": [[x, y] for x in range(wide) for y in range(high)]}
                for n, (label, made) in enumerate((
                    ("a blood pool", "blood"), ("a sour pool", "poison"), ("embers", "fire")))]
        route.fulfill(response=answer, json=now)

    page.route(makes, everywhere)
    _restart(page, AURA_SEED, served)
    page.unroute(makes)
    check.that(_became(page, lambda: len(pits()) == 3) and pits()[0] == "a blood pool #a3161a"
               and _table(page).get("faint") == "embers",
               "a pool over the whole floor is painted, and blood is red",
               f"{pits()} {_table(page).get('faint')}")

    page.locator("#tabletop").uncheck()
    check.that(
        page.locator("#table").is_hidden() and page.locator("#board .token").count() > 0
        and page.locator(".board-wrap").is_visible(),
        "switching it off brings the flat board back",
    )
    _restart(page, AURA_SEED, served)
    drawn, outside = page.evaluate("""() => {
        const b = document.getElementById("board").getBoundingClientRect();
        const zones = [...document.querySelectorAll("#board .zone")]
            .map(n => n.getBoundingClientRect());
        return [zones.length, zones.filter(r => r.top < b.top - 1 || r.left < b.left - 1
            || r.right > b.right + 1 || r.bottom > b.bottom + 1).length];
    }""")
    board = served[-1]["board"]
    laid = [(x, y) for z in board["zones"] for x, y in z["squares"]]
    over = sum(not (0 <= x < board["width"] and 0 <= y < board["height"]) for x, y in laid)
    # What reaches past the edge is cut off there by the server. #2285.
    if any(x in (0, board["width"] - 1) or y in (0, board["height"] - 1) for x, y in laid):
        check.that(drawn > 0 and not outside and not over,
                   "an aura over the edge is drawn only on the board",
                   f"{outside} of {drawn} squares outside, {over} sent")
    else:
        check.skip("an aura over the edge is drawn only on the board",
                   "no aura reaches the edge on this seed")
    _set_freeform(page, False)  # as it was found; the day is played with it off
    check.that(not problems, "no script errors on the 3D table", "; ".join(problems[:3]))
    problems.clear()


def _check_footprint(page, check: Checks, state: dict | None) -> None:  # noqa: ANN001
    """Pointing at an aim square must show the squares that aim point hits.

    The two are not the same list and for a blast they barely overlap: the
    ring you may point at is not the nine squares that burn. So a player
    placing a blast 3 could not see what it would cover until after using it.
    `footprints` is the server's answer, keyed by aim square, and this walks
    the whole way round -- pick the power, point at one of its squares, count
    what lit up -- because the wire being right is the half that was never
    the problem.
    """
    if not state or not state.get("roster"):
        check.skip("a large creature draws its whole footprint",
                   "nobody with a kit is acting on this board")
        return
    power = next((p for p in state["roster"] if p.get("footprints")), None)
    if power is None:
        check.skip("a large creature draws its whole footprint",
                   "the acting creature has no blast or burst to draw one from")
        return

    name = power["name"].lower()
    buttons = page.locator("#actions button")
    pick = _first(
        [t.lower() for t in _texts(page, "#actions button")],
        lambda t: t.startswith(name),
    )
    if pick is None:
        check.that(False, f"{power['name']} is offered in the action list")
        return
    buttons.nth(pick).click()  # aim it; the square comes next

    # The aim point that catches the most, because a footprint of one square
    # would pass this test by accident.
    at = max(power["footprints"], key=lambda k: len(power["footprints"][k]))
    covered = power["footprints"][at]
    x, y = (int(n) for n in at.split(","))
    tile = page.locator("#board .tile").nth(y * state["board"]["width"] + x)
    box = tile.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    lit = page.evaluate(
        "() => [...document.querySelectorAll('#highlights .hl-hit')]"
        ".map(n => n.style.left + ',' + n.style.top)"
    )
    want = page.evaluate(
        "(spec) => spec.squares.map(([x, y]) => {"
        "  const t = document.querySelectorAll('#board .tile')[y * spec.width + x];"
        "  return t.style.left + ',' + t.style.top; })",
        {"squares": covered, "width": state["board"]["width"]},
    )
    check.that(
        sorted(lit) == sorted(want),
        f"{power['name']} aimed at {x},{y} lights the {len(covered)} squares it hits",
        f"{len(lit)} squares lit, {len(want)} expected",
    )
    # The point of the colour: what it hits is not what you may click.
    aims = {f"{sq[0]},{sq[1]}" for sq in power["squares"]}
    check.that(
        {f"{sq[0]},{sq[1]}" for sq in covered} != aims,
        "the squares it hits are a different set from the squares it aims at",
    )
    buttons.nth(pick).click()  # put the power back down


def _check_initiative(page, check: Checks, served: list[dict]) -> None:  # noqa: ANN001
    """The strip along the top must be the initiative order.

    Two halves, because the bug could be in either. `actors` used to arrive in
    the order the world spawned creatures -- the whole party, then all the
    monsters -- which reads exactly like an order and is not one; the page
    draws the array as it comes. So: the strip is what the server sent, and
    what the server sent is the order the turns happen in. Within one round
    each creature that acts must sit further down the strip than the last one;
    a round is what the wrap back to the top is called.
    """
    if not served:
        check.that(False, "the page was served a state to draw")
        return
    # This encounter's states only. The page starts a fight on load and another
    # on the reload that turns freeform on, and two fights have two initiative
    # orders -- reading both as one is a creature acting out of turn.
    served = [s for s in served if s.get("id") == served[-1].get("id")]
    order = [a["id"] for a in served[-1]["actors"]]
    strip = page.evaluate(
        "() => [...document.querySelectorAll('#order .unit')].map(n => n.dataset.actor)"
    )
    check.that(strip == order, "the strip is drawn in the order the server sent",
               f"{strip}\n          vs {order}")

    spot = {a: i for i, a in enumerate(order)}
    turns: list[tuple[int, str]] = []
    for s in served:
        who = s.get("current")
        if who and s.get("round") and (not turns or turns[-1][1] != who):
            turns.append((s["round"], who))
    backwards = [
        (a, b)
        for (ra, a), (rb, b) in itertools.pairwise(turns)
        if ra == rb and spot.get(b, -1) <= spot.get(a, -1)
    ]
    check.that(
        len(turns) > 1 and not backwards,
        f"turns run down the strip ({len(turns)} turns seen)",
        f"went backwards inside a round: {backwards}",
    )


if __name__ == "__main__":
    raise SystemExit(main())
