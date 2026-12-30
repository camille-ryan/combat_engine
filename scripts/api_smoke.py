#!/usr/bin/env python
"""Play a whole encounter over HTTP and check what crossed the wire.

    uv run scripts/api_smoke.py
    uv run scripts/api_smoke.py --show

Starts its own server on a spare port, plays a fight to the finish, and
checks the things a browser would notice and a unit of the engine would not:

* the same state twice gives the same option indices, because an index *is*
  the wire id for an action and a click must not land on a different one;
* replaying the event stream from the start hands back every event exactly
  once, which is what a reconnect does;
* the power roster arrives whole and says why each greyed entry cannot be
  used;
* a power that asks a question mid-resolution actually suspends, and carries
  on from where it stopped when answered;
* no engine entity id reaches the wire -- everything is `pc_1` or `npc_2`;
* and with `CE_NAMES=off`, the same game is served with no printed name
  anywhere, which is how a hosted deployment runs.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import itertools
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: The stories played here, away from the ones somebody is playing.
STORIES = tempfile.mkdtemp(prefix="smoke-stories-")
atexit.register(shutil.rmtree, STORIES, ignore_errors=True)
#: What the feedback button keeps here, away from what a player said. #2348.
NOTES = STORIES + "/notes"


def _printed_feature_names() -> set[str]:
    """Every class feature's printed name, normalised for comparison.

    Read straight off `localization/names.json` rather than through the
    package. **This harness imports no `combat_engine` on purpose** -- it is an
    HTTP client and the server is the thing under test, so sharing the server's
    code would let one bug agree with itself. `scripts/leaks.py` reads the same
    file the same way.

    Empty when the file is absent, which makes the check that uses it vacuous
    rather than wrong. It says so where it is used.
    """
    path = ROOT / "localization" / "names.json"
    if not path.is_file():
        return set()
    try:
        table = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return set()
    out = {
        (entry.get("name") or "").strip().lower().replace("-", " ")
        for ref, entry in table.items()
        if ref.startswith("cf:")
    }
    out.discard("")
    return out


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, *, names: bool = True) -> None:
        self.port = free_port()
        self.names = names
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> Server:
        env = {**os.environ, "CE_NAMES": "on" if self.names else "off",
               "CE_OPEN": STORIES, "CE_FEEDBACK": NOTES}
        self.proc = subprocess.Popen(
            [
                "uv", "run", "uvicorn", "combat_engine.api.app:app",
                "--port", str(self.port), "--log-level", "warning",
            ],
            cwd=ROOT,
            env=env,
            # **Its own process group, so teardown can reach the server.**
            # `self.proc` is the `uv` wrapper, not uvicorn -- terminating it
            # left the real server running, reparented to PID 1. 69 of them
            # had accumulated over three and a half days, holding 328 MB and
            # contending for the cores the audit is trying to use.
            start_new_session=True,

            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(80):
            with contextlib.suppress(Exception):
                self.get("/api/health")
                return self
            time.sleep(0.25)
        raise SystemExit("the server did not come up")

    def status(self, path: str, *, method: str = "POST") -> int:
        """The status code alone, for a call that is meant to be refused.

        **The method is a parameter because it has to be.** Asking for a
        missing day with a POST got a 405 from the GET-only route, which is a
        true answer to the wrong question -- it proves routing, not that an
        unknown id is reported as unknown.
        """
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=b"{}" if method == "POST" else None,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as reply:
                return int(reply.status)
        except urllib.error.HTTPError as err:
            return int(err.code)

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

    def get(self, path: str) -> dict:
        return json.load(urllib.request.urlopen(self.base + path, timeout=20))

    def get_status(self, path: str) -> int:
        """The status code, for a route whose refusal is the thing checked.

        `get` raises `HTTPError` on a 404, so asserting that a missing
        thing is refused needs the code rather than the body. Added for
        `#1445`: `save.load_party` raises `SystemExit` on a missing file,
        so "is it a 404 or a dead server" is a real question and not a
        formality.
        """
        try:
            return int(urllib.request.urlopen(
                self.base + path, timeout=20).status)
        except urllib.error.HTTPError as err:
            return int(err.code)

    def post(self, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body or {}).encode(),
            headers={"Content-Type": "application/json"},
        )
        return json.load(urllib.request.urlopen(req, timeout=20))

    def post_status(self, path: str, body: dict | None = None) -> int:
        """The status code of a POST whose refusal is the thing checked.

        The `get_status` argument one verb over: `post` raises on a 4xx,
        so asserting that a bad index or an unswappable feat is *refused*
        needs the code rather than the body. Added for `#1445`'s apply
        route, which has three distinct refusals and would otherwise be
        gated only on its success path.
        """
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body or {}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            return int(urllib.request.urlopen(req, timeout=20).status)
        except urllib.error.HTTPError as err:
            return int(err.code)

    def stream(self, path: str, limit: int = 6000) -> dict[str, list[dict]]:
        """Read the stream, keeping the frame kinds apart.

        Two kinds come down it: `encounter_event` is the raw log and
        `narration` is the sentence a player reads. They share a `seq` -- a
        sentence borrows the seq of the last event it covers -- so lumping
        them together looks exactly like a duplicated event.
        """
        out: dict[str, list[dict]] = {"encounter_event": [], "narration": []}
        kind = None
        idle = 0
        handle = urllib.request.urlopen(self.base + path, timeout=20)
        # The stream never ends -- it is a live feed, and once it has caught
        # up it sends keep-alives forever. Two of those in a row is the
        # signal that the whole log has been delivered.
        for raw in itertools.islice(handle, limit * 6):
            line = raw.decode().rstrip("\n")
            if line.startswith(":"):
                idle += 1
                if idle >= 2 and (out["encounter_event"] or out["narration"]):
                    break
                continue
            if line.startswith("event: "):
                kind = line[7:].strip()
            elif line.startswith("data: ") and kind in out:
                idle = 0
                out[kind].append(json.loads(line[6:]))
        handle.close()
        return out


class Checks:
    """Counts what it asked as well as what passed.

    **It did not, and seventeen checks went missing without a word.** The
    day block loops over three legs and stops early when the party loses
    one, so a run that lost leg 1 asked eleven checks per leg for two legs
    instead of three -- and the summary read `66 checks passed, 0 failed`
    against `83 checks passed, 0 failed` the run before. Nothing in that
    line says coverage fell by a fifth.

    Found the long way round: five runs at 83, then 66, and the cause was
    `choices.py`'s `carries_a_marker: -3.0` -- un-marking three feats made
    them three points more attractive, they were drafted, the party changed
    and it lost the second fight. Legitimate, and invisible.

    `browser.py` had already learned this and says so in its own code: *"a
    skip, not a pass dressed as one -- `Checks.skip` is counted separately
    and the summary's `(of N asked)` still reconciles, which is the rule
    this file's own arithmetic caught eight sites breaking."* This is that
    class, here.
    """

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
        """A check the run could not ask, counted rather than dropped."""
        self.skipped.append(what)
        print(f"  SKIP  {what}\n          {why}")


def play(
    server: Server, check: Checks, *, show: bool,
    seen_labels: set[tuple[str, str]] | None = None,
) -> tuple[str, dict]:
    seen_labels = seen_labels if seen_labels is not None else set()
    # **The party is PINNED, because this instrument must not measure a
    # random line-up.** `#1249` made `/api/encounter` draw its classes when
    # none are named -- the arcade half of Camille's ruling -- so an unpinned
    # post fields a different four every seed, and the roster checks below
    # were calibrated against one party. The first drawn one carried three
    # consumables whose cards print no `Hit:` or `Effect:` label, and
    # `17 of 20 powers say what they do` failed with nothing about the wire
    # changed.
    #
    # `scripts/CLAUDE.md`: *"An instrument must not skip itself quietly. Pin
    # the seed"* -- the same argument applies to the party, which is as much
    # a part of this run's subject as the seed. `#1715` holds the gap the
    # drawn party exposed.
    # A word nobody knows is answered, not a crash. #2171.
    for path, body in (("/api/encounter", {"pcs": ["no-such-class"]}),
                       ("/api/day", {"pcs": ["no-such-class"]}),
                       ("/api/encounter", {"enemies": ["no-such-monster"]})):
        code = server.post_status(path, {"level": 1, "seed": 3, **body})
        check.that(code == 400, f"{path} says so when it does not know {body}", f"{code}")
    state = server.post(
        "/api/encounter",
        {"level": 1, "seed": 3, "pcs": ["fighter", "cleric", "rogue", "wizard"]},
    )
    eid = state["id"]
    check_roster(check, state)  # while somebody is still acting; it empties at the end

    again = server.get(f"/api/encounter/{eid}")
    check.that(
        [o["index"] for o in again["options"]] == [o["index"] for o in state["options"]]
        and [o["label"] for o in again["options"]] == [o["label"] for o in state["options"]],
        "the same state twice gives the same options, in the same order",
    )

    asked = 0
    for _ in range(600):
        if state["status"] == "finished":
            break
        if state.get("pending"):
            asked += 1
            q = state["pending"]
            check.that(
                bool(q["answers"]) and bool(q["prompt"]),
                f"the question '{q['prompt'][:40]}' arrived with answers",
            ) if asked == 1 else None
            if show:
                print(f"        asked: {q['prompt']} -> {q['answers'][0]['label']}")
            state = server.post(f"/api/encounter/{eid}/decide", {"answer_index": 0})
            continue
        options = state["options"]
        if not options:
            break
        # Every label the fight ever offers, kept for `check_option_labels`.
        # **Checking only the state in hand is why a wield label went unseen**:
        # the opening state has no stowed weapon to take up, so a check written
        # against one snapshot passed while the label said `take up w3611`.
        seen_labels.update(
            (o["kind"], o["label"] or "") for o in options
        )
        # **A tie goes to the option that advances the turn.** #796:
        # `max` returns the *first* maximum and the inert row is listed
        # before `end`, so a row worth exactly as much as ending the turn
        # won -- and being `action=FREE` it consumed nothing, so the pose
        # recurred and the same choice was made 282 of 300 actions with the
        # round never leaving 1. This client is the one that hit it;
        # `DoctrinePolicy.act` carries the same tie-break for the same
        # reason.
        best = max(range(len(options)),
                   key=lambda i: (options[i]["score"],
                                  options[i]["kind"] == "end"))
        if show:
            print(f"        {state['current']}: {options[best]['label']}")
        state = server.post(f"/api/encounter/{eid}/act", {"action_index": best})

    check.that(state["status"] == "finished", "the fight reached a finish", str(state["round"]))
    check.that(state["winner"] is not None, "somebody won")
    check.that(asked > 0, "at least one power suspended to ask a question")
    return eid, state


def play_day(server: Server, check: Checks, *, show: bool) -> dict:
    """Play a whole day of fights over HTTP, the way the page does.

    Three legs rather than the default four, because the fights are the cost
    and the third one already shows everything the fourth would: a scale
    below 1, a scale of 1, a scale above it, two rests, and the one milestone
    that two completed encounters buy.

    **Asserted on the party getting worse, not on the day running.** A day
    that fielded three fights and healed the party to full between them would
    pass every structural check here and be the single-encounter engine with
    extra steps -- the carry is the whole point, so `hp` entering leg 2 is
    what this is really about.

    **The seed is pinned to a day the party clears, and that is not the
    check being loosened.** Seed 7 was pinned here and the party lost its
    *second* leg, so the loop broke and eleven checks per remaining leg were
    never asked -- silently, until `Checks.skip` landed (#889). The three
    assertions past leg 1 are the sharpest ones this function has (the
    carry, the rest, and #666's milestone) and **none of them can be asked
    on a day with fewer than two completed legs**: there is no hand-over to
    be lossless about. That is `audit.py`'s pose argument, not a weakening
    -- the question has to exist before it can be answered.

    Measured over 24 seeds at this level and these scales, playing each day
    out over HTTP:

        cleared all three legs   11 of 24
        two of three              6
        one or none               7

    So the party clears a day a little under half the time, and seed 7 sat
    in the bottom third. The distribution is recorded here rather than in a
    commit message because the number is the reason the seed is allowed to
    be chosen, and a later balance change will move it.

    **A later balance change moved it, which is this paragraph's own
    prediction coming true.** `#1094` taught `chargen.meets` to read a
    power source and a given skill, which widens the level-1 feat pool
    from a mean of 231.6 to 244.3 -- and the party got stronger, measured
    at 92 to 98 per cent over 40 seeds at level 5. Re-measured here over
    twelve seeds, each played out over HTTP through this instrument rather
    than through a probe:

        cleared all three legs    8 of 12   seeds 3,4,5,7,8,9,10,11
        lost a leg                4 of 12   seeds 1,2,6,12

    **Seed 1 stopped clearing** -- it is wiped in the *last* leg now -- so
    it is re-pinned to **seed 3**, the lowest that clears. Chosen as the
    first of eight rather than for being the greenest, which is the
    condition `#1025` attaches to re-pinning at all.

    Two honest notes. The carry itself was never lost: `#1025`'s refusal
    ("the pinned seed got far enough to ask the carry at all") passed on
    seed 1 throughout, and what the wipe cost was the final leg's own
    rest-and-snapshot comparison. And the re-measured rate is *higher*
    than the 11-of-24 above, so seed 1 moving sides is one seed inside a
    distribution that improved, not a party that got worse.

    **Widening the sample is also what found a stale assertion**, which is
    the better reason to do it than picking a seed: at seed 12 a character
    dies for good and leg 2's roster is legitimately shorter, so the
    "same party as leg 0" check was asserting against Camille's `#923`
    ruling. See the subsequence check below.

    **And moved again, the other way.** Seeds 1 to 12, played the same way just
    before and just after the batch that brought the 2026-12-22 movement rules:

        before    5 of 12 clear   seeds 3,8,9,10,12
        after     4 of 12 clear   seeds 4,8,9,10

    That batch is what turned seed 3. It is not what took 8 of 12 down to 5: that
    came earlier, and nobody has looked for the cause.

    So it was **seed 4**, the lowest that cleared. Heroes then came to hold only what
    their own pages give (#1923), and it is 4 of 12 again: seeds 9, 10, 11, 12. So it
    was **seed 9**, until heroes stopped taking weapons that do less than their own
    (#2022). Seeds 1 to 12 before and after that work:

        before    4 of 12 clear   seeds 3,4,5,9
        after     7 of 12 clear   seeds 1,2,3,4,5,6,10

    So it was **seed 1**, until heroes got skills and feats of their own kind
    (#2086, #2087). Still 7 of 12 clear, other ones: seeds 2,3,4,5,7,9,11.

    So it was **seed 2**, until the computer's chance to hit and the damage that
    is left were priced as the dice have them (#2168, #2170, #2173). 9 of 12 clear
    before and after: 1,2,3,4,5,7,9,10,11, then 1,3,4,5,7,9,10,11,12.

    So it was **seed 1**, until a blast could be centred on an empty square (#2313).
    10 of 12 clear before and after: all but 2 and 8, then all but 1 and 8.

    So it was **seed 3**, until the AI knew that a shift gives nobody a swing (#2390).
    8 of 12 clear before, all but 1, 9, 10 and 12; 6 after: 2,4,5,6,10,11. On seed 3 the
    last hero and the last foe now kill each other.

    So it was **seed 2**, until the AI knew what a lowered defence is worth (#2634).
    7 of 12 clear now: 1,3,4,5,7,9,10. Seeds 2, 6, 8 and 11 lose the last leg, 12 the first.

    So it is **seed 1**, the lowest that clears.

    **The skip stays armed.** If a future change makes even this seed lose a
    leg, the run says so and names what went unexercised instead of quietly
    testing less -- which is the whole of #889.
    """
    state = server.post("/api/day", {"level": 3, "seed": 1, "scales": [0.75, 1, 1.25]})
    did = state["id"]
    check.that(len(state["legs"]) == 3, "the day laid out the legs it was asked for",
               f"{len(state['legs'])}")
    check.that([leg["scale"] for leg in state["legs"]] == [0.75, 1.0, 1.25],
               "each leg kept its own budget multiplier",
               f"{[leg['scale'] for leg in state['legs']]}")
    check.that(bool(state["encounter"]),
               "and the first fight is already fielded -- the page opens it"
               " straight after this call, so a day with no encounter would"
               " leave the player with a panel and nothing to click")
    check.that(state["legs"][0]["status"] == "fighting"
               and state["legs"][1]["status"] == "pending",
               "the first leg is the one in progress",
               f"{[leg['status'] for leg in state['legs']]}")
    check.that(len(state["legs"][0]["entering"]) >= 4,
               "with the party recorded as it walked in",
               f"{len(state['legs'][0]['entering'])}")
    check.that(all(s["hp"] == s["hp_max"] and s["surges"] == s["surges_max"]
                   for s in state["legs"][0]["entering"]),
               "and the first leg's party is recorded at full -- the control"
               " for the snapshot being taken before the enemies act, since"
               " `Session.create` runs the monsters' turns before returning"
               " and the party was being read after being shot at",
               f"{[(s['hp'], s['hp_max'], s['surges']) for s in state['legs'][0]['entering']]}")
    check.that(state["milestones"] == 0, "no milestone before any fight is done")

    worst = {}
    roll_call: list[str] | None = None
    rested_last: list[str] = []
    for leg_no in range(3):
        eid = state["encounter"]
        check.that(bool(eid), f"leg {leg_no} has a fight to play")
        if not eid:
            break
        fight = server.get(f"/api/encounter/{eid}")
        for _ in range(600):
            if fight["status"] == "finished":
                break
            if fight.get("pending"):
                fight = server.post(f"/api/encounter/{eid}/decide", {"answer_index": 0})
                continue
            options = fight["options"]
            if not options:
                break
            # **A tie goes to the option that advances the turn.** #796:
            # `max` returns the *first* maximum and the inert row is
            # listed before `end`, so a row worth exactly as much as
            # ending the turn won -- and being `action=FREE` it
            # consumed nothing, so the pose recurred and the same
            # choice was made 282 of 300 actions with the round never
            # leaving 1. `DoctrinePolicy.act` carries the same
            # tie-break for the same reason.
            best = max(range(len(options)),
                       key=lambda i: (options[i]["score"],
                                      options[i]["kind"] == "end"))
            if show:
                print(f"        leg {leg_no} {fight['current']}:"
                      f" {options[best]['label']}")
            fight = server.post(f"/api/encounter/{eid}/act", {"action_index": best})
        check.that(fight["status"] == "finished",
                   f"leg {leg_no}'s fight reached a finish", f"{fight['round']}")

        # **The day advances on an ordinary read**, which is the contract the
        # page relies on: it polls `/api/day/{id}` and never reports that a
        # fight ended.
        state = server.get(f"/api/day/{did}")
        done = state["legs"][leg_no]
        check.that(done["status"] in ("won", "lost", "abandoned"),
                   f"reading the day closed leg {leg_no} without being told",
                   f"{done['status']}")
        check.that(done["rounds"] > 0, f"leg {leg_no} recorded its length",
                   f"{done['rounds']}")
        # **A wiped party has no rest to snapshot, and that is a question
        # that cannot be asked rather than one with a wrong answer.**
        # `Day._settle` calls `party.bury()` before the rest -- Camille's
        # ruling, a character past the death floor is out -- and
        # `_from_sheets` then iterates the surviving sheets. So a total
        # party kill makes `rested` **empty** by construction, and the two
        # comparisons below read `4/4/0` and fail on a leg that simply
        # ended badly.
        #
        # That is #889's own argument applied one level down. The skip
        # further below covers the *legs after* the one that ended the day;
        # nothing covered the losing leg's own snapshots, while this
        # function's docstring claimed "the skip stays armed".
        #
        # **Gated on nobody surviving, not on the comparison failing**,
        # which would be circular. A leg lost with survivors still has a
        # real rest and is still asserted.
        standing = [c for c in done["ended"] if c["hp"] > 0]
        if done["entering"] and not standing:
            check.skip(
                f"leg {leg_no}'s three snapshots",
                f"the party was wiped in leg {leg_no} -- `party.bury()`"
                f" empties the sheets before the rest, so `rested` is"
                f" {len(done['rested'])} of {len(done['entering'])} by"
                f" construction and the board-against-sheets comparison has"
                f" nothing to compare; the rest and the carry are"
                f" unexercised for this leg",
            )
        else:
            # **A single casualty is not a wipe, and the equality above could
            # not say so.** This asserted all three snapshots had the same
            # *count*, with a skip for the total wipe only -- and the comment
            # above says why that skip is narrow: "a leg lost with survivors
            # still has a real rest and is still asserted."
            #
            # What it missed is one character dying while the others live.
            # `Party.bury` takes the dead out before the rest, on Camille's
            # ruling -- *"they leave the party [...] the party plays on
            # short-handed"* -- so `rested` is legitimately shorter and the
            # equality is simply the wrong statement.
            #
            # Replaced with the stronger one: `rested` must be `entering`
            # minus **exactly** the characters that died. Identical when
            # nobody does, and it catches a snapshot losing somebody who was
            # still alive, which the count test could not. First exercised by
            # `#1101` -- a persistent kit means spent dailies carry across a
            # day, so the pinned day's leg 2 now kills one character.
            #
            # `down` read the way `Sheet.down` reads it, off the wire's own
            # numbers rather than a second definition.
            buried = [(c["id"], c["label"]) for c in done["ended"]
                      if c["hp"] <= -(c["hp_max"] // 2)]
            survivors = [p for p in
                         [(c["id"], c["label"]) for c in done["entering"]]
                         if p not in buried]
            check.that(len(done["ended"]) == len(done["entering"])
                       and [(c["id"], c["label"]) for c in done["rested"]]
                       == survivors,
                       f"leg {leg_no} has all three snapshots, and `rested` is"
                       f" the party minus exactly the dead",
                       f"{len(done['entering'])}/{len(done['ended'])}"
                       f"/{len(done['rested'])}"
                       + (f", buried {[b[1] for b in buried]}" if buried
                          else ", nobody died"))
        check.that(bool(done["rest_text"]), f"leg {leg_no} says what the rest cost")
        # **The three snapshots must name the same people in the same order.**
        # `entering`/`ended` come off the board and `rested` off the sheets,
        # and the sheets carry no entity id -- `story.harvest` matches them
        # by *position*. Two orders that happen to agree would print one
        # character's hit points under another's name the first time they
        # did not, and nothing else here would notice.
        who = [(c["id"], c["label"]) for c in done["entering"]]
        # `rested` is compared against the **survivors** for the reason above:
        # a buried character is gone from the sheets and present on the board,
        # so `ended` keeps the full roll and `rested` does not.
        gone = [(c["id"], c["label"]) for c in done["ended"]
                if c["hp"] <= -(c["hp_max"] // 2)]
        left = [p for p in who if p not in gone]
        check.that(not standing
                   or ([(c["id"], c["label"]) for c in done["ended"]] == who
                       and [(c["id"], c["label"]) for c in done["rested"]]
                       == left),
                   f"leg {leg_no}'s three snapshots name the same party in the"
                   " same order, board and sheets alike -- minus the dead, in"
                   " the surviving order",
                   f"in {who} / ended"
                   f" {[(c['id'], c['label']) for c in done['ended']]} / rested"
                   f" {[(c['id'], c['label']) for c in done['rested']]}"
                   f" / expected {left}")
        check.that(len(set(c["id"] for c in done["entering"])) == len(who),
                   "and each character has its own wire id rather than two"
                   " sharing one, which positional matching would hide",
                   f"{[c['id'] for c in done['entering']]}")
        names = [label for _, label in who]
        if roll_call is None:
            roll_call = names
        else:
            # **A SUBSEQUENCE of leg 0, not an equality**, and the
            # difference is Camille's `#923` ruling: a character past the
            # death floor leaves the party and the rest play on
            # short-handed (`Party.bury`). So a leg after a fatal one has
            # a *shorter* roster by design, and `who == roll_call` asserts
            # the opposite of what the engine was told to do.
            #
            # It only fails on a seed where somebody actually dies for
            # good, which the pinned one does not -- found by running this
            # instrument over twelve seeds rather than one. At seed 12 the
            # wizard is gone and the old assertion read
            # `[Fighter, Cleric, Rogue] vs [Fighter, Cleric, Rogue,
            # Wizard]` and called the engine wrong.
            #
            # The claim the name makes is still the claim worth making --
            # *one `story.Party` dealt once, not a fresh draw per fight* --
            # and a fresh draw is distinguishable from a burial in two
            # ways this now asserts separately: nobody **new** appears, and
            # those who remain keep their **order**. A fresh
            # draw would change the labels; burial only removes.
            #
            # **By name, because the ids are dealt again each leg.** They count
            # the heroes on that board, so losing anybody but the last moves
            # everyone behind them up one. Comparing ids called that a fresh
            # party; it was only ever right when the last hero died.
            gone = [c for c in roll_call if c not in names]
            newcomers = [c for c in names if c not in roll_call]
            check.that(not newcomers,
                       f"leg {leg_no} introduces nobody new -- it is one"
                       " `story.Party` dealt once and handed to every leg,"
                       " not a fresh draw per fight. A burial may SHORTEN"
                       " the roster (#923) and that is the one difference"
                       " allowed",
                       f"{names} vs {roll_call}"
                       + (f"; buried {gone}" if gone else ""))
            check.that(names == rested_last,
                       "and it is exactly who rested after the leg before, in"
                       " the same order -- which is what tells a burial from a"
                       " re-draw, since a fresh party would be other people",
                       f"{names} against {rested_last}")
        rested_last = [c["label"] for c in done["rested"]]
        check.that(all(s["surges_max"] > 0 for s in done["rested"]),
                   "and every character has a surge track to draw -- the page"
                   " renders one pip per maximum, so a zero would print an"
                   " empty track for a character who has surges",
                   f"{[s['surges_max'] for s in done['rested']]}")
        hurt = sum(s["hp"] for s in done["ended"])
        full = sum(s["hp_max"] for s in done["ended"])
        back = sum(s["hp"] for s in done["rested"])
        check.that(hurt <= back <= full,
                   f"leg {leg_no}'s rest healed and did not overheal",
                   f"ended {hurt}, rested {back}, full {full}")
        # Matched by id, since the dead are in `ended` and not in `rested`.
        had = {c["id"]: c["points"] for c in done["ended"]}
        paid = [c["points"] - had[c["id"]] for c in done["rested"]]
        owed = 1 if leg_no % 2 else 0
        check.that(all(p == owed for p in paid),
                   f"leg {leg_no} pays each living hero {owed} action point(s)"
                   " -- a milestone is every second fight, and pays one each",
                   f"{paid}")
        worst[leg_no] = (back, full, sum(s["surges"] for s in done["rested"]))

        if state["finished"]:
            # **Say that the rest were not asked.** A day ends early when the
            # party loses a leg, which is an ordinary outcome -- but the
            # eleven checks each remaining leg would have run then simply did
            # not happen, and the summary counted only what it reached. That
            # is how a fifth of this instrument's coverage disappeared
            # between two runs with nothing red.
            left = len(state["legs"]) - (leg_no + 1)
            if left > 0:
                check.skip(
                    f"legs {leg_no + 1}..{len(state['legs']) - 1} of the day",
                    f"the day ended at leg {leg_no} -- "
                    f"{(state.get('outcome') or 'the party did not win it').rstrip('.')}."
                    f" {left} leg(s) and their per-leg checks were never"
                    f" asked; the carry, the rest and the milestone are"
                    f" unexercised past this point",
                )
            # **And it FAILS when the carry was never asked at all**, which
            # is the half a skip cannot do. #1025.
            #
            # The carry compares leg `n+1`'s `entering` against leg `n`'s
            # `rested`, and that comparison sits *below* this break -- so a
            # day that ends at leg 0 asks it zero times. The skip above
            # names that honestly and leaves the suite green, and a green
            # suite with this instrument's sharpest assertion unasked is
            # exactly what happened for three commits: 84 checks with one
            # failing became 67 with none, and three unrelated engine
            # commits appeared to fix a bug they had not touched.
            #
            # **The party losing a leg is a legitimate outcome of the
            # fixture, not of the carry.** The seed is pinned (1) against a
            # recorded distribution -- 11 of 24 seeds clear all three legs
            # at this level and these scales -- so a pinned seed that stops
            # reaching leg 1 is a fixture to re-pin, not a question to stop
            # asking. That is the one case where refusing beats skipping,
            # and it is narrow: ending at leg 1 still only skips the rest
            # and the milestone, which the skip above covers.
            check.that(
                leg_no >= 1,
                "the pinned seed got far enough to ask the carry at all --"
                " a seed that stops clearing leg 0 is a fixture to re-pin"
                " against the recorded distribution, not a check to skip",
                f"the day ended at leg {leg_no}:"
                f" {(state.get('outcome') or 'the party did not win it')}",
            )
            break
        check.that(state["awaiting_next"] and not state["encounter"],
                   f"after leg {leg_no} the day waits for the player to walk on"
                   " rather than starting the next fight by itself")
        check.that(state["leg"] == leg_no + 1,
                   "and points at the next leg, which is the one the button"
                   " names and the budget it names",
                   f"{state['leg']}")
        if leg_no == 1:
            check.that(state["milestones"] == 1,
                       "two completed encounters is one milestone -- Camille's"
                       " ruling on #666",
                       f"{state['milestones']}")
        state = server.post(f"/api/day/{did}/next", {})
        check.that(bool(state["encounter"]),
                   f"and walking on fielded leg {leg_no + 1}")
        walked_in = state["legs"][leg_no + 1]["entering"]
        rested = state["legs"][leg_no]["rested"]
        # **Equality, not "no better than".** The snapshots come from two
        # different places -- `rested` off the `story.Sheet`s that outlive the
        # fight, `entering` off the next fight's board -- so matching them
        # exactly is what proves the hand-over is lossless. A `<=` passed
        # while the carry was dropping surges.
        check.that([(c["hp"], c["surges"], c["points"]) for c in walked_in]
                   == [(c["hp"], c["surges"], c["points"]) for c in rested],
                   f"leg {leg_no + 1} walks in exactly as leg {leg_no} rested"
                   " -- the carry is the whole point of a day, and the"
                   " numbers come from the sheets and from the board",
                   f"in {[(c['hp'], c['surges'], c['points']) for c in walked_in]}"
                   f" vs rested {[(c['hp'], c['surges'], c['points']) for c in rested]}")
        check.that(any(c["surges"] < c["surges_max"] for c in walked_in)
                   or all(c["surges"] == c["surges_max"] for c in rested),
                   "and a party that spent surges walks in short of them"
                   " rather than being topped up by the new board",
                   f"{[(c['surges'], c['surges_max']) for c in walked_in]}")

    state = server.get(f"/api/day/{did}")
    check.that(state["finished"], "the day ended", f"{state['outcome']}")
    check.that(bool(state["outcome"]), "and says how")
    check.that(server.status(f"/api/day/{did}/next") == 409,
               "walking on from a finished day is refused rather than"
               " silently starting a fight outside it")
    check.that(server.status(f"/api/day/{did}", method="GET") == 200,
               "a finished day is still readable -- the page keeps polling it")
    check.that(server.status("/api/day/nosuchday", method="GET") == 404,
               "and an unknown day is a 404")
    check.that(server.status("/api/day/nosuchday/next") == 404,
               "as is walking on from one")

    # The thing the day is for. Not asserted as a strict drop -- a short rest
    # buys hp back, so a lucky leg can end better off than the one before --
    # but *something* has to accumulate or the legs are independent fights.
    if len(worst) >= 2:
        first, last = worst[min(worst)], worst[max(worst)]
        check.that(last[2] <= first[2],
                   "surges do not come back across a day, so the party is"
                   " worse off at the end than the start -- the one fact a"
                   " day has that three separate fights do not",
                   f"{first[2]} surges after leg {min(worst)},"
                   f" {last[2]} after leg {max(worst)}")
    return state


def check_stream(server: Server, check: Checks, eid: str) -> list[dict]:
    frames = server.stream(f"/api/encounter/{eid}/events?from=0")
    events = frames["encounter_event"]
    narration = frames["narration"]

    seqs = [e["seq"] for e in events]
    check.that(seqs == sorted(seqs), "the stream arrives in order")
    check.that(len(seqs) == len(set(seqs)), "every event arrives exactly once")
    check.that(
        seqs[:1] == [1] if seqs else False,
        "the first event is seq 1",
        f"got {seqs[:1]} -- the page treats `from` as exclusive, so zero is never shown",
    )
    check.that(
        bool(narration),
        f"the readable log arrived ({len(narration)} sentences)",
        "raw events came but no narration frames -- the page shows those and "
        "hides the raw ones behind a checkbox, so this is an empty log panel",
    )
    check.that(
        all(n.get("text") for n in narration), "every sentence has words in it"
    )
    # A page that is behind the fight was told every line in the round the fight had got to.
    starts = [e["seq"] for e in events if e["kind"] == "round_start"]
    late = [(n["seq"], n["round"]) for n in narration
            if n["round"] != max(1, sum(s <= n["seq"] for s in starts))]
    check.that(len(starts) > 1 and not late,
               "every sentence is told in the round it happened in",
               f"{len(starts)} rounds, {len(late)} wrong, {late[:3]}")
    if narration:
        print(f"        e.g. {narration[min(3, len(narration) - 1)]['text'][:66]}")
    return events


def check_no_engine_ids(check: Checks, state: dict, events: list[dict]) -> None:
    """Nothing on the wire may be an engine entity id."""
    known = {a["id"] for a in state["actors"]}
    on_board = known | {
        one["id"] for kind in ("things", "zones") for one in state["board"][kind]
    }
    check.that(
        all(a["id"].startswith(("pc_", "npc_")) for a in state["actors"]),
        "every creature is a wire id",
    )
    bad = [
        o
        for o in state["options"]
        for t in o["targets"]
        if t not in on_board
    ]
    check.that(not bad, "every option targets a wire id", str(bad[:3]))
    stray = [
        e
        for e in events
        if e["actor"] is not None and e["actor"] not in known
    ]
    check.that(not stray, "every event names a wire id", str(stray[:2]))


#: A ref where a word belongs. `w3611`, `p12609`, `m145a2`, `w:rod`, `cf:...`.
#:
#: **`x_` is matched explicitly, because `\b` cannot find it.** The ETL
#: prefixes `x_` onto a cross-reference it could not resolve, and `_` is a
#: word character -- so there is no word boundary between `x_` and `m6564`
#: and the pattern below slid straight past `x_m6564`. That is precisely the
#: shape #895 is about: a ref inside printed text the page renders. Found
#: while adding the check beneath this one, not by the check itself. #895.
_REFFY = re.compile(
    r"\b(?:x_)?(?:[wpmifr]\d{2,}(?:a\d+)?|w:[a-z-]+|cf:[a-z0-9-]+)\b"
    r"|\bx_[wpmifr]\d{2,}(?:a\d+)?\b"
)


def check_option_labels(check: Checks, seen: set[tuple[str, str]]) -> None:
    """No option's label is a ref, across **every** option the fight offered.

    A different question from "every option targets a wire id", and nobody was
    asking it. `render._option_label` built the `wield` label by string surgery
    on the weapon ref: before #339 that served the printed name straight to the
    page around `wire` (#342), and after it the label read `take up w3611`.
    Either way the tell is an identifier where a word should be.

    **Accumulated over the whole fight rather than read off one state**, which
    is the correction that makes this cover anything. Written against the
    opening state it passed with the broken label still in place -- there is no
    stowed weapon to take up on round one, so the option it exists to check was
    never in the snapshot. The first version of this check was as weak as the
    casing test it was written to replace.

    Reports which kinds were actually seen, because a check that silently
    covered three option kinds out of eight is not a check -- `scripts/CLAUDE.md`
    on an instrument that must not skip itself quietly.
    """
    raw = sorted(f"{kind}: {label}" for kind, label in seen if _REFFY.search(label))
    kinds = sorted({kind for kind, _ in seen})
    check.that(
        not raw,
        f"no option label is a bare ref, over {len(seen)} labels "
        f"of {len(kinds)} kinds ({', '.join(kinds)})",
        str(raw[:3]),
    )


def check_roster(check: Checks, state: dict) -> None:
    roster = state["roster"]
    check.that(bool(roster), "the roster is not empty")

    # What a power *does*, which is the printed rule and not the flavour.
    told = [p for p in roster if p["hit_text"] or p["effect_text"]]
    check.that(
        len(told) >= len(roster) - 1,
        f"{len(told)} of {len(roster)} powers say what they do",
        str([p["name"] for p in roster if not (p["hit_text"] or p["effect_text"])]),
    )
    attacks = [p for p in roster if p["attack_text"]]
    check.that(bool(attacks), "an attack power shows its attack line")
    if told:
        line = told[0]["hit_text"] or told[0]["effect_text"]
        print(f"        e.g. {told[0]['name']}: {line[:52]}")

    # Reach must be on the board. A ranged 20 power on a board sixteen wide
    # otherwise lights up squares that do not exist.
    width, height = state["board"]["width"], state["board"]["height"]
    off = [
        (p["name"], sq)
        for p in roster
        for sq in p["squares"]
        if not (0 <= sq[0] < width and 0 <= sq[1] < height)
    ]
    check.that(not off, "no power reaches off the edge of the board", str(off[:3]))
    greyed = [p for p in roster if not p["available"]]
    check.that(
        all(p["reason"] for p in greyed),
        "every unavailable power says why",
        str([p["name"] for p in greyed if not p["reason"]][:3]),
    )
    # The *property*, not the situation. This used to require that somebody
    # in this one fight had a power out of range at this one moment, which
    # is a fact about the seed and the initiative order rather than about
    # the interface -- and it duly failed the first time the roster shifted
    # under it, with nothing wrong.
    vague = [
        p["name"] for p in greyed
        if "the nearest is" in (p["reason"] or "")
        and not any(ch.isdigit() for ch in p["reason"])
    ]
    check.that(
        not vague,
        "where distance is the answer, the reason is the number",
        str(vague[:3]),
    )

    # **Printed text a row wrote by hand, which reaches the page raw.**
    # `Target(label=)`, `requires_text=` and `trigger=` are handed to
    # `render` as strings, so the convention for a card naming a thing the
    # engine has no entity for -- the pool is the bearer, the label is what
    # the page prints -- served a **ref** to the page for any line naming
    # one. `wire.in_text` resolves them against the localisation at display
    # time; this is the gate that says it is still doing it.
    #
    # A property over whatever this fight rostered rather than an assertion
    # about one row, which is the correction `check_option_labels` records
    # about itself: a check written against one snapshot covered nothing the
    # snapshot happened to omit.
    reffy = sorted(
        f"{p['name']}: {field}={value}"
        for p in roster
        for field in ("targets", "requirement_text")
        if (value := p.get(field)) and _REFFY.search(str(value))
    )
    check.that(
        not reffy,
        f"no printed line on the page is a bare ref, over {len(roster)} rows"
        " x 2 hand-written fields",
        str(reffy[:3]),
    )


SWAP_PARTY = "api-smoke-swaps"


def _make_swap_party() -> int:
    """A saved party holding a character with a real rest-time swap.

    Seed 4 at level 10 is chosen because it **has** one: measured over 8
    seeds and every class, 5 dealt characters carry a `swapped:` record and
    this is one of them. A party without a swap would make every assertion
    below vacuous, which is why the count is returned and asserted rather
    than the route merely being called.

    Returns how many swaps the sheet carries.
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
    # **`need`, not `get`**, per `engine/CLAUDE.md`: a dealt character
    # missing its `Build` or `Powers` is a board fault, not a case to
    # branch on -- and `types` named the unguarded `build.hand` the first
    # draft had after a `getattr` guard that did not cover it.
    build = world.need(eid, Build)
    known = world.need(eid, Powers)
    sheet = Sheet(
        cls="rogue", level=10, build=getattr(build, "leg", "") or "",
        feats=[r for r in (known.all or ()) if r.startswith("f")],
        powers=sorted(set(getattr(build, "hand", None) or ())),
    )
    # **A persona goes in so a WIPE is detectable.** `save_party` takes
    # them as a separate argument and writes them into the same file, so
    # an apply route that saves without them erases who the party are and
    # nothing in the party half would notice. The apply check asserts it
    # survives.
    save.save_party(Party(sheets=[sheet]), SWAP_PARTY,
                    [save.Persona(name="Smoke", voice="flat",
                                  wants="to prove the save kept me")])
    return len(chargen.swaps_on_rest(
        sheet.character, choices=build.choices or ()))


def _drop_swap_party() -> None:
    from combat_engine.story import save

    save.party_path(SWAP_PARTY).unlink(missing_ok=True)


def check_party_swaps(server: Server, check: Checks, *, names: bool) -> None:
    """`/api/party/{name}/swaps`, the rest-time swap a human can read. #1445.

    Camille wanted this reachable by a person and not by the AI (`#1441`),
    so the page is the only consumer and this is its only gate.

    **Both naming modes, because six label fields are a new name surface**
    -- two power names per swap plus the feat and the build -- and the
    chargen advisor above is the precedent for asserting rather than
    trusting it.
    """
    expected = _make_swap_party()
    try:
        check.that(expected > 0,
                   "the fixture party really carries a swap, so the"
                   " assertions below are not vacuous",
                   f"{expected}")
        got = server.get(f"/api/party/{SWAP_PARTY}/swaps")
        swaps = [s for pc in got["party"] for s in pc["swaps"]]
        check.that(len(swaps) == expected,
                   "the route serves every swap the sheet carries",
                   f"served {len(swaps)}, sheet has {expected}")
        check.that(all(s["original"] != s["drawn"] for s in swaps),
                   "no swap trades a card for itself",
                   str([(s["original"], s["drawn"]) for s in swaps][:2]))
        # `holding_drawn` is the toggle the printed rule turns on, so a
        # serialisation that dropped it would read as "a swap exists" and
        # tell the page nothing about which end it is at.
        check.that(all(isinstance(s["holding_drawn"], bool) for s in swaps),
                   "every swap says which way round it sits today")
        if names:
            shown = [s["feat_label"] for s in swaps if s["feat_label"] == s["feat"]]
            check.that(not shown,
                       "with names on, a swap's feat is named rather than"
                       " served as its ref",
                       str(shown[:2]))
        else:
            bare = [
                (field, s[f"{field}_label"])
                for s in swaps
                for field in ("feat", "original", "drawn")
                if s[f"{field}_label"] != s[field]
            ]
            check.that(not bare,
                       "with names off, every swap label is its ref -- six"
                       " label fields, all of them",
                       str(bare[:3]))
        missing = server.get_status("/api/party/no-such-party/swaps")
        check.that(missing == 404,
                   "a party that does not exist is a 404 and not a dead"
                   " server -- save.load_party raises SystemExit",
                   f"{missing}")

        # -- the APPLY route, #1445 step 3 ----------------------------
        #
        # **The FLIP arm is the `#1707` proof, not the re-get**, and that
        # is the opposite of what the first draft of this block claimed.
        # `apply_party_swap` returns `party_swaps(name)`, which re-reads
        # the file and re-spawns -- so the POST's own answer has already
        # been through the path that used to undo the re-tune. Planted by
        # dropping the `choices=` write: the flip arm reds and the re-get
        # arm **passes**, because both reads then agree on the pre-flip
        # value. The re-get is a consistency check; the flip is the
        # correctness one. Kept both, labelled as what each is.
        from combat_engine.story import save as _save

        feat = swaps[0]["feat"]
        was = swaps[0]["holding_drawn"]
        flipped = server.post(f"/api/party/{SWAP_PARTY}/swaps",
                              {"who": 0, "feat": feat})
        now = next(s for pc in flipped["party"] for s in pc["swaps"]
                   if s["feat"] == feat)["holding_drawn"]
        check.that(now is not was,
                   "**the apply route FLIPS the trade, and this is #1707"
                   " through the wire**: the answer comes from"
                   " `party_swaps`, which re-reads the file and re-spawns,"
                   " so a re-tune that did not persist reads back as the"
                   " pre-flip value here. The printed rule is a toggle,"
                   " not a one-way swap",
                   f"{was} -> {now}")

        again = server.get(f"/api/party/{SWAP_PARTY}/swaps")
        reread = next(s for pc in again["party"] for s in pc["swaps"]
                      if s["feat"] == feat)["holding_drawn"]
        check.that(reread is now,
                   "and a FRESH GET agrees with the POST's answer."
                   " CONSISTENCY, not proof: dropping the `choices=`"
                   " write reds the flip arm above and leaves this one"
                   " green, because both reads then return the pre-flip"
                   " value. It would catch a route that answered from"
                   " memory and wrote something else",
                   f"posted {now}, re-read {reread}")

        check.that(len([s for pc in again["party"] for s in pc["swaps"]])
                   == expected,
                   "and no swap went missing across the write -- the"
                   " count the sheet started with",
                   f"{len([s for pc in again['party'] for s in pc['swaps']])}"
                   f" of {expected}")

        kept = _save.load_personas(SWAP_PARTY)
        check.that([p.name for p in kept] == ["Smoke"],
                   "the personas survive the apply route's save."
                   " `save_party` takes them separately and writes them"
                   " into the same file, so omitting them is a silent"
                   " wipe that the party half cannot see",
                   f"{[p.name for p in kept]}")

        back = server.post(f"/api/party/{SWAP_PARTY}/swaps",
                           {"who": 0, "feat": feat})
        restored = next(s for pc in back["party"] for s in pc["swaps"]
                        if s["feat"] == feat)["holding_drawn"]
        check.that(restored is was,
                   "a second rest puts it back where it started -- the"
                   " toggle is symmetric, which the card requires and a"
                   " one-way write would not give",
                   f"{was} -> {now} -> {restored}")

        # -- the three refusals ----------------------------------------
        check.that(server.post_status(
            f"/api/party/{SWAP_PARTY}/swaps", {"who": 99, "feat": feat})
            == 404,
            "a character index the party does not have is a 404")
        check.that(server.post_status(
            f"/api/party/{SWAP_PARTY}/swaps", {"who": 0, "feat": "f1"})
            == 400,
            "a feat that records no swap on this sheet is a 400 --"
            " `retrain_on_rest` raises rather than returning the sheet"
            " unchanged, so this is a real refusal")
        check.that(server.post_status(
            "/api/party/no-such-party/swaps", {"who": 0, "feat": feat})
            == 404,
            "and applying to a party that does not exist is a 404")
    finally:
        _drop_swap_party()


#: The fixture adventure, which is ours and invented, so this instrument
#: never needs a module the user owns.
STORY_FIXTURE = "scripts/fixtures/modules/sunken-mill.json"


def _end_scene(server: Server, check: Checks) -> None:
    """A talk stops when the player says so, not when its turns run out. #1765."""
    def play(stay: int) -> tuple[list[str], dict, bool]:
        """The lines the first scene heard, what came after, and whether an end was
        turned down before it was offered. A line that is lost empties the list."""
        typed = 0
        st = server.post("/api/story", {"module": STORY_FIXTURE, "seed": 7,
                                        "god": True, "scripted": True})
        where, early = f"/api/story/{st['id']}", True
        st = server.post(f"{where}/advance")
        first = st["scene"]
        for n in range(20):
            asked = st["asking"]
            if asked is None or st["scene"] != first:
                break
            if asked["options"] and not stay:
                st = server.post(f"{where}/say", {"pick": 0})
                continue
            if asked["options"]:
                stay -= 1
            else:
                early = early and server.post_status(f"{where}/say", {"pick": 0}) == 400
            st = server.post(f"{where}/say", {"speech": f"Line {n}."})
            typed += 1
        heard = [x["text"] for x in st["lines"] if x["kind"] == "mine"]
        return heard if len(heard) == typed else [], st, early

    short, after, early = play(0)
    longer, later, _ = play(2)
    check.that(early and bool(short) and after["asking"] is None,
               "the player may end a talk where it would have stopped, and not before",
               f"{short} {after['asking']}")
    check.that(len(longer) == len(short) + 2 and len(set(longer)) == len(longer)
               and later["asking"] is None,
               "or types on, and each line is heard once", f"{short} {longer}")


def _play_challenge(server: Server, check: Checks, sid: str) -> None:
    """The player says what their hero does in a skill challenge. #1957."""
    where = f"/api/story/{sid}"

    def go(asking: dict | None) -> dict:
        if asking is None:
            return server.post(f"{where}/advance")
        return server.post(f"{where}/say", {"speech": "I look around.", "doing": ""})

    st = server.get(where)
    for _ in range(60):
        if st["over"] or (st["asking"] or {}).get("kind") == "try":
            break
        st = go(st["asking"])
    asked = st["asking"] or {}
    check.that(asked.get("kind") == "try"
               and st["challenge"] == {"done": 0, "needs": 4, "failed": 0, "limit": 3},
               "a skill challenge asks the player before the first check, and says the score",
               f"{asked.get('kind')} {st['challenge']}")
    if asked.get("kind") != "try":
        return
    check.that({"lead", "assist", "help"} == {o["kind"] for o in asked["options"]}
               and all(0 <= o["odds"] <= 100 for o in asked["options"])
               and all(o["does"] for o in asked["options"]),
               "it offers to lead, to make a try easier and to help, with the odds and the"
               " adventure's own words", str(asked["options"])[:300])
    check.that(server.post_status(f"{where}/say", {"speech": "hello"}) == 400
               and server.post(f"{where}/say", {"pick": 99})["asking"] == asked
               and server.get(where)["challenge"] == st["challenge"],
               "words, or a choice that is not there, roll nothing and are asked again")
    me = asked["options"][0]["who"]
    said: dict[str, str] = {}
    moved = True
    for kind in ("help", "lead", "help", "lead", "lead", "lead", "lead"):
        asked = st["asking"] or {}
        if asked.get("kind") != "try":
            break
        at = next((i for i, o in enumerate(asked["options"]) if o["kind"] == kind), 0)
        one = asked["options"][at]
        was, seen = st["challenge"], len(st["lines"])
        st = server.post(f"{where}/say", {"pick": at})
        line = next((n["text"] for n in st["lines"][seen:] if n["kind"] == "roll"), "")
        said.setdefault(one["kind"], f"{one['leads']} tries {one['ref']}|{line.strip()}")
        now = st["challenge"]
        moved = moved and now is not None and (
            one["kind"] != "lead"
            or now["done"] + now["failed"] == was["done"] + was["failed"] + 1)
    want, line = said.get("lead", "|").split("|", 1)
    check.that(bool(want) and want.startswith(me) and line.startswith(want),
               "the hero who leads is the player's, with the skill they picked", str(said))
    want, line = said.get("help", "|").split("|", 1)
    check.that(bool(want) and not want.startswith(me) and line.startswith(want)
               and me in line, "or another leads, and the player's hero helps", str(said))
    check.that(moved and (st["asking"] or {}).get("kind") != "try",
               "every check is told and moves the score as it happens, until it is over",
               str(st["challenge"]))


def check_story(server: Server, check: Checks, *, show: bool) -> None:
    """Play a campaign over HTTP. `#1769`.

    **Four endpoints existed and no instrument called any of them.**
    `api_smoke` played an encounter and a day; every `story` reference in
    this file was to `story.Party` and `story.harvest`, the engine-side
    types. So the wire layer a story UI needs was both present and
    unexercised -- an integration point with no integration test, which is
    where a seam breaks quietly.

    **Three refusals are asserted because each was a real crash**, found
    one at a time by hand-probing during `#1852` and each reproduced
    before being fixed:

    * a module that is not there -- `module.load` raised `SystemExit`, a
      `BaseException`, so the route's own `except (OSError, ModuleError)`
      could not catch it and the request died;
    * a malformed `saves/<id>.roles.json` -- `_director` calls
      `llm.roles_for` from the advance route, so a file a person writes is
      read on an HTTP path;
    * a party at a version this build cannot read -- which the party
      route's hand-written **existence** check could not cover, because
      the file exists.

    One instrument would have found all three at once. That is the whole
    argument for this function, and it is why the refusals come before the
    happy path here rather than after it.
    """
    # -- the refusals, each one a crash that shipped ---------------------
    code = server.post_status("/api/story", {"module": "no-such-module"})
    check.that(code == 400,
               "a module that is not there answers 400 rather than killing "
               f"the request (got {code})")
    code = server.get_status("/api/story/no-such-story-id")
    check.that(code in (404, 422),
               f"an unknown story id answers 404 or 422, not 500 (got {code})")

    # -- the happy path, which is a page's whole interaction --------------
    # **`scripted`, because an instrument must not need a network.** Its
    # own field docstring calls it *"the path `check.py` runs"*. Left
    # unscripted, `say` reaches the DM and the request times out against a
    # live model -- which is how the first version of this failed.
    made = server.post("/api/story", {"module": STORY_FIXTURE, "seed": 7,
                                      "god": True, "scripted": True})
    sid = str(made.get("id") or "")
    check.that(bool(sid), "starting a campaign returns an id")
    check.that(bool(made.get("scene")) and bool(made.get("scene_kind")),
               "and the state names the scene it opens on and its kind "
               f"({made.get('scene')!r}, {made.get('scene_kind')!r})")
    if show:
        print(f"    story {sid} opens at {made.get('scene')!r}")

    again = server.get(f"/api/story/{sid}")
    check.that(again.get("id") == sid,
               "reading it back gives the same campaign")

    # `advance` parks when the beat loop wants a line, which is the thing a
    # page is built around -- so the assertion is that it parks, not merely
    # that it returns 200.
    state = server.post(f"/api/story/{sid}/advance")
    asking = state.get("asking")
    check.that(bool(state.get("lines")) or bool(asking) or bool(state.get("over")),
               "advancing either writes lines, parks for a line, or ends "
               f"the campaign (lines={len(state.get('lines') or [])}, "
               f"asking={bool(asking)}, over={state.get('over')})")
    if asking:
        check.that(isinstance(asking, dict) and "prompt" in asking,
                   "and when it parks it hands over a prompt to answer")
        said = server.post(f"/api/story/{sid}/say",
                           {"speech": "I look around carefully.", "doing": ""})
        check.that(said.get("id") == sid,
                   "and a typed line is accepted, returning the next state")
        if show:
            print(f"    said a line; now asking={bool(said.get('asking'))}")
    else:
        check.skip("a typed line reaches the campaign",
                   "the first beat did not park for one -- a scripted "
                   "director can resolve a scene without asking, so there "
                   "was nothing to answer")

    _end_scene(server, check)
    _play_challenge(server, check, sid)

    # -- playing on, #1933 -------------------------------------------------
    code = server.post_status(f"/api/story/{sid}/play-on",
                              {"module": "scripts/fixtures/modules/toll-road.json"})
    check.that(code == 409,
               f"an adventure still going refuses to play on, with 409 (got {code})")
    code = server.post_status(f"/api/story/{sid}/play-on", {"module": "no-such-module"})
    check.that(code == 400,
               f"and a next adventure that is not there answers 400 (got {code})")

    # -- the roles file, read on the advance path ------------------------
    # **Written and removed here**, because the fault needs a file that
    # exists and is wrong, which no fixture can carry: a tracked roles file
    # would make every run of this instrument read it.
    roles = ROOT / "saves" / "sunken-mill.roles.json"
    had = roles.read_text() if roles.exists() else None
    roles.parent.mkdir(parents=True, exist_ok=True)
    roles.write_text('{"no-such-role": {"model": "x"}}')
    try:
        # **Not scripted here, deliberately**: `_director` returns early
        # for a scripted run and never reads the roles file, so the only
        # way to reach `roles_for` is the live path. It fails on the
        # malformed file before any model call, so this still needs no
        # network.
        fresh = server.post("/api/story", {"module": STORY_FIXTURE,
                                          "seed": 7, "god": True})
        code = server.post_status(f"/api/story/{fresh.get('id')}/advance")
        check.that(code == 409,
                   "a roles file naming a role that does not exist answers "
                   f"409 rather than killing the request (got {code})")
    finally:
        if had is None:
            roles.unlink(missing_ok=True)
        else:
            roles.write_text(had)


HERO_GROUP = "smoke-hero-group"


def check_hero(server: Server, check: Checks, *, names: bool) -> None:
    """Making a hero over HTTP: every step at once, and nothing hidden. #1950."""
    from combat_engine import chargen
    from combat_engine.engine import Encounter, World
    from combat_engine.engine.components import Gear, Powers, Stats
    from combat_engine.engine.events import Bus
    from combat_engine.engine.grid import Grid
    from combat_engine.engine.rng import Rng
    from combat_engine.engine.types import Ability
    from combat_engine.story import save

    save.party_path(HERO_GROUP).unlink(missing_ok=True)

    def ask(**said: str) -> dict:
        return server.post("/api/hero/draft", {"level": 1, "seed": 3, "answers": {
            k.replace("__", ":"): v for k, v in said.items()}})

    base = {"class__0": "fighter", "chassis__0": "weaponmaster"}
    got = ask(**base)
    steps = {s["key"]: s for s in got["steps"]}
    check.that(
        list(steps) == ["class", "build", "race", "background", "god", "theme",
                        "ability", "skill", "arms", "power", "feat", "item"],
        "a hero is made in twelve steps, weapons before powers", str(list(steps)))

    def options(key: str) -> list[dict]:
        return [o for g in steps[key]["groups"] for s in g["slots"] for o in s["options"]]

    grey = [o for o in options("power") if o["why"]]
    check.that(
        bool(grey) and all(o["why"].startswith("Needs ") for o in grey)
        and any(o["fixes"] for o in grey),
        "a power the hero cannot use is there, and says what it needs",
        str([o["why"] for o in grey][:3]))
    # Every fix is taken, and the power it promised has to work.
    broken = []
    for o in grey:
        slot = next(s["id"] for g in steps["power"]["groups"] for s in g["slots"]
                    if o in s["options"])
        for fix in o["fixes"]:
            said = {k.replace("__", ":"): v for k, v in base.items()} | {slot: o["ref"]}
            said |= {k: v for k, v in fix["answers"].items() if v}
            then = server.post("/api/hero/draft", {"level": 1, "seed": 3, "answers": said})
            still = [p for st in then["steps"] if st["key"] == "power"
                     for g in st["groups"] for s in g["slots"] for p in s["options"]
                     if p["ref"] == o["ref"] and p["why"]]
            if still or then["undone"]:
                broken.append((o["ref"], fix["label"], then["undone"]))
    check.that(bool(grey) and not broken,
               "and every way it offers to fix that does fix it", str(broken[:3]))
    check.that(len(options("feat")) > 300,
               "every feat the hero could take is listed", str(len(options("feat"))))
    chain = [o for o in options("feat") if o["leads"]]
    check.that(bool(chain), "and one that starts a chain says what it leads to")
    # A long list and a printed word: refs only, with names off.
    printed = [o for k in ("power", "feat") for o in options(k)
               if o["text"] or o["label"] != o["ref"]]
    check.that(bool(printed) == names,
               "with their printed words" if names else "with no printed word in any of it",
               str(printed[:1]))

    # The shield a hero carries is their pick, and the numbers follow it.
    worn = {}
    for off in ("none", "light-shield", "empty"):
        then = ask(**base, arms__main__0="w3610", arms__off__0=off)["hero"]
        worn[off] = dict(then["numbers"])["Armor"]
    check.that(worn["none"] == worn["light-shield"] + 1 == worn["empty"] + 2,
               "a heavy shield, a light one or none is worth 2, 1 and 0", str(worn))
    taught = [o["facts"] for o in options("feat") if o["facts"].startswith("You learn")]
    check.that(len(taught) > 10, "a feat that opens gear says which, in our words",
               str(taught[:2]))

    # Nobody who asked for a sword is handed a net by a guess about a feat.
    odd = []
    for seed in range(1, 9):
        guess = server.post("/api/hero/draft", {
            "level": 1, "seed": seed, "answers": {"class:0": "fighter"}})
        main = next(s for st in guess["steps"] for g in st["groups"] for s in g["slots"]
                    if s["id"] == "arms:main:0")
        word = next(o["label"] for o in main["options"] if o["ref"] == main["picked"]).lower()
        if word not in guess["hero"]["holds"]:
            odd.append((seed, word, guess["hero"]["holds"]))
    check.that(not odd, "a guessed fighter holds the weapon the page suggests", str(odd[:3]))

    # What a theme's page asks for, as printed, and the part no sheet can answer.
    asked = [o for o in options("theme") if o["wants"]]
    check.that(len(asked) == (23 if names else 0),
               "a theme that prints what it asks for says so, and only with names on",
               f"{len(asked)} {[o['ref'] for o in asked][:3]}")
    blind = {o["ref"]: o["unchecked"] for o in options("theme") if o["unchecked"]}
    check.that(len(blind) == 5 and "alignment" in blind.get("x7_973", "")
               and "gender" in blind.get("x7_998", "") and "x7_1017" not in blind,
               "and what the game keeps on no hero is said to be unchecked", str(sorted(blind)))

    # A theme's later powers are on the Powers step, in a slot of their own kind.
    grown = server.post("/api/hero/draft", {"level": 3, "seed": 3, "answers": {
        "class:0": "fighter", "chassis:0": "weaponmaster", "theme:0": "x7_918"}})
    mine = {o["ref"]: s["id"] for st in grown["steps"] if st["key"] == "power"
            for g in st["groups"] for s in g["slots"] for o in s["options"]
            if "From your theme" in o["facts"]}
    check.that(sorted(i.rsplit(":", 1)[0] for i in mine.values())
               == ["power:encounter:3", "power:utility:2"],
               "a level 3 hero can pick their theme's two later powers", str(mine))

    # A step the player skips is guessed, and the guess has powers to pick.
    none = []
    for cls in chargen.CLASSES:
        there = {s["key"]: s for s in ask(class__0=cls)["steps"]}["power"]
        if not there["groups"]:
            none.append((cls, there["link"]))
    check.that(none == [("vampire", None)],
               "every class but the one that has none offers powers with Build skipped",
               str(none))

    # A suggestion is the best for the hero, not a dealt one. #2024.
    # Powers are left out: which are offered still hangs on a draw, #2026.
    poor = []
    abilities = {"str": "Strength", "con": "Constitution", "dex": "Dexterity",
                 "int": "Intelligence", "wis": "Wisdom", "cha": "Charisma"}
    for cls, build in ((c, b) for c in chargen.CLASSES for b in chargen.BUILDS.get(c, ())):
        kind = next((k for k in chargen.declared_chassis(cls)
                     if build.name in {leg.name for leg in chargen.legs_for(cls, k)}), "")
        told = {"class:0": cls, "chassis:0": kind, "build:0": build.name}
        drawn = [server.post("/api/hero/draft", {"level": 1, "seed": seed, "answers": told})
                 for seed in (3, 4)]
        groups = [{g["slots"][0]["id"]: g for s in d["steps"] for g in s["groups"]}
                  for d in drawn]
        race = groups[0]["race:0"]
        line = chargen.RACES[race["suggested"][0]]
        heads = [o["heading"] for o in race["slots"][0]["options"]]
        both = [o for o in race["slots"][0]["options"] if o["both"]]
        main, second = abilities[build.primary.value], abilities[build.secondary.value]
        said = {0: f"Raises {main} and {second}", 1: f"Raises {main}, not {second}",
                2: f"Raises {second}, not {main}"}
        ranks = []
        for o in race["slots"][0]["options"]:
            up = chargen.RACES[o["ref"]].taken(build)
            rank = 2 * (build.primary not in up) + (build.secondary not in up)
            ranks.append(rank)
            if o["heading"] != said.get(rank, f"Raises neither {main} nor {second}"):
                poor.append((cls, build.name, o["ref"], o["heading"]))
        if (build.primary not in line.taken(build) or ranks != sorted(ranks)
                or len(both) != ranks.count(0) or not heads[0]
                or (both and race["suggested"][0] != both[0]["ref"])
                or any(groups[0][k]["suggested"] != groups[1][k]["suggested"]
                       for k in groups[0].keys() & groups[1].keys()
                       if k.split(":")[0] in ("race", "background", "skill", "feat"))):
            poor.append((cls, build.name, race["suggested"], ranks[:5]))
    check.that(not poor, "every build is suggested an ancestry that raises its main ability,"
               " from the top of a list in four parts, and no suggestion is a draw", str(poor[:3]))
    differs = []
    for cls in ("fighter", "wizard", "warlord"):
        for seed in range(4):
            told = {"level": 1, "seed": seed, "answers": {"class:0": cls, "race:0": "r1"}}
            shown = server.post("/api/hero/draft", told)
            at = {g["slots"][0]["id"]: g["slots"][0]["picked"]
                  for s in shown["steps"] for g in s["groups"]}
            server.post("/api/hero", {**told, "group": HERO_GROUP, "name": f"Ash {cls} {seed}"})
            kept = save.load_party(HERO_GROUP).sheets[-1]
            if (kept.build, kept.background, kept.feats[0]) != (
                    at["build:0"], at["background:0"], at["feat:0"]):
                differs.append((cls, seed, kept.build, at["build:0"]))
            save.party_path(HERO_GROUP).unlink(missing_ok=True)
    check.that(not differs, "a hero made with steps skipped is the one the page showed",
               str(differs))

    # What an ancestry leaves open is asked, once one is picked.
    human = {"class:0": "fighter", "chassis:0": "weaponmaster", "race:0": "r7",
             "boost:0": "cha", "trait:0": "rt:r7-t4", "feat:0": "f178",
             "opens:f178:0": "w3622"}
    before = {g["slots"][0]["id"] for s in got["steps"] for g in s["groups"]}
    then = server.post("/api/hero/draft", {"level": 1, "seed": 3, "answers": human})
    slots = {g["slots"][0]["id"]: g for s in then["steps"] for g in s["groups"]}
    held = {s["picked"] for i, g in slots.items() if i.startswith("power:at-will")
            for s in g["slots"]}
    twice = {o["ref"]: o["why"] for o in slots["borrow:0"]["slots"][0]["options"]
             if o["ref"] in held}
    check.that(bool(twice) and set(twice.values()) == {"You have this one already."},
               "a power the hero has already is not one more", str(twice))
    borrowed = [o["ref"] for o in slots["borrow:0"]["slots"][0]["options"]
                if not o["why"]][-1]
    check.that(not {"boost:0", "trait:0"} & before and not then["undone"]
               and got["hero"]["title"] == "Fighter, level 1"
               and ("Human" in then["hero"]["title"]) == names,
               "an ancestry is asked about once picked, and not named before",
               f"{got['hero']['title']} {then['hero']['title']}")
    check.that(len(slots["skill:0"]["slots"]) == len(slots["skill:0"]["suggested"]) == 4
               and then["hero"]["unpicked"] == 4,
               "a human picks one more skill, and none is taken as picked", str(
                   slots["skill:0"]["suggested"]))
    near, far = (slots[f"arms:{k}:0"]["slots"][0] for k in ("main", "far"))
    learn = [o["ref"] for s in (near, far) for o in s["options"] if o["asks"]]
    check.that("learn" not in slots and len(learn) == len(set(learn)) > 30
               and near["learnt"] == "w3622" and not far["learnt"],
               "every weapon a feat could teach is on one of the two lists", str(len(learn)))
    server.post("/api/hero", {"level": 1, "seed": 3, "group": HERO_GROUP, "name": "Elm",
                              "answers": human | {"borrow:0": borrowed}})
    sheet = save.load_party(HERO_GROUP).sheets[0]
    save.party_path(HERO_GROUP).unlink()
    stood = []
    for seed in (1, 2, 3):
        world = World(bus=Bus(), grid=Grid(8, 8), rng=Rng(seed))
        eid = chargen.spawn(world, sheet.character, (3, 3))
        Encounter(world).start()
        stood.append((world.need(eid, Stats).scores[Ability.CHA],
                      borrowed in world.need(eid, Powers).all,
                      "p13213" in world.need(eid, Powers).known,
                      "w3622" in [w.ref for w in world.need(eid, Gear).weapons]))
    check.that(len(set(stood)) == 1 and stood[0][1:] == (True, False, True)
               and stood[0][0] == sheet.scores["cha"] + 2,
               "a saved human keeps the +2, the power and the weapon in every fight",
               f"{stood} {sheet.scores}")

    # The books' own correction notes: no date, and the rule they change kept.
    steps = {s["key"]: s for s in ask(class__0="rogue")["steps"]}
    cards = {o["ref"]: o["text"] for o in options("power")}
    dated = [r for r, text in cards.items() if re.search(r"\(\d+/\d+/\d{4}\)", text)]
    check.that(not dated and ("Correction: " in cards["p10165"]) == names,
               "a card shows a changed rule and not the date it changed", str(dated[:3]))
    steps = {s["key"]: s for s in got["steps"]}

    pick = grey[0]["ref"]
    slot = next(s["id"] for g in steps["power"]["groups"] for s in g["slots"]
                if any(o["ref"] == pick for o in s["options"]))
    kept = server.post("/api/hero/draft", {"level": 1, "seed": 3, "answers": {
        "class:0": "fighter", "chassis:0": "weaponmaster", slot: pick}})
    check.that(kept["answers"].get(slot) == pick and len(kept["warnings"]) == 1,
               "a power that will not work can be kept, and the page is told so",
               str(kept["warnings"]))
    moved = server.post("/api/hero/draft", {"level": 1, "seed": 3, "answers": {
        "class:0": "wizard", "chassis:0": "weaponmaster", slot: pick}})
    check.that(len(moved["undone"]) == 2,
               "a new class says which picks it undid", str(moved["undone"]))

    check.that(server.post_status("/api/hero", {"level": 1}) == 400,
               "a hero is not saved without a group")
    for name in ("Ash", "Birch"):
        saved = server.post("/api/hero", {
            "level": 1, "seed": 3, "group": HERO_GROUP, "name": name,
            "answers": {"class:0": "fighter", "chassis:0": "weaponmaster",
                        "arms:main:0": "w3603"}})
    party = save.load_party(HERO_GROUP)
    check.that(
        saved["heroes"] == ["Ash", "Birch"]
        and [s.arms for s in party.sheets] == [["w3603"]] * 2
        and [p.name for p in save.load_personas(HERO_GROUP)] == ["Ash", "Birch"],
        "two heroes saved to one group are both in it, by name, with their weapon",
        str(saved))
    # The group goes to a fight on the table, and its file is only read. #2147.
    before = save.party_path(HERO_GROUP).read_bytes()
    fight = server.post("/api/encounter", {"seed": 5, "level": 9, "group": HERO_GROUP})
    ours = [a for a in fight["actors"] if a["side"] == "pc"]
    check.that([(a["level"], a["hp_max"] > 0) for a in ours] == [(1, True)] * 2
               and (sorted(a["label"] for a in ours) == ["Ash", "Birch"]) == names,
               "a saved group fights under its own names, at its own level",
               str([(a["label"], a["level"]) for a in ours]))
    long = server.post("/api/day", {"seed": 5, "group": HERO_GROUP})
    first = server.get(f"/api/encounter/{long['encounter']}")
    check.that((sorted(a["label"] for a in first["actors"] if a["side"] == "pc")
                == ["Ash", "Birch"]) == names, "and so in a day of fights")
    check.that(save.party_path(HERO_GROUP).read_bytes() == before,
               "and the saved group is as it was")
    many = {n: sum(a["side"] != "pc" for a in server.post("/api/encounter", {
        "seed": 5, "level": 1, "pcs": ["fighter"] * n} if n > 2 else {
        "seed": 5, "group": HERO_GROUP})["actors"]) for n in (2, 4)}
    check.that(0 < many[2] < many[4], "and two heroes do not meet the foes of four", str(many))

    # How a saved hero looks is kept in the group's file, and nothing else there moves. #1900.
    def file() -> list[dict]:
        return json.loads(save.party_path(HERO_GROUP).read_text())["party"]

    def bare(sheets: list[dict]) -> list[dict]:
        return [{k: v for k, v in s.items() if k != "looks"} for s in sheets]

    was = file()
    whose = next(a for a in ours if a["id"] == "pc_2")
    worn = {"hair": "#b0508f", "style": 2, "beard": True}
    sent = {"actor_id": whose["id"], "looks": {**worn, "skin": "url(x)", "hat": "#ffffff"}}
    said = server.post(f"/api/encounter/{fight['id']}/looks", sent)
    check.that(said == {"kept": True} and [s["looks"] for s in file()] == [{}, worn]
               and bare(file()) == bare(was),
               "a look picked on the table is kept with that hero, and junk is not",
               str([s["looks"] for s in file()]))
    again = server.post("/api/encounter", {"seed": 6, "group": HERO_GROUP})
    check.that({a["id"]: a["looks"] for a in again["actors"] if a["side"] == "pc"}
               == {"pc_1": {}, "pc_2": worn}
               and all(a["looks"] is None for a in again["actors"] if a["side"] != "pc"),
               "and is worn in the next fight")
    dealt = server.post("/api/encounter", {"seed": 6})
    check.that(server.post_status(f"/api/encounter/{dealt['id']}/looks",
                                  {"actor_id": "pc_1", "looks": worn}) == 409,
               "a hero nobody saved has nowhere to keep one")
    check.that(server.post_status("/api/encounter", {"group": "no-such-group"}) == 404,
               "a group that is not there is refused")
    save.party_path(HERO_GROUP).unlink(missing_ok=True)


def check_inn(server: Server, check: Checks, *, names: bool) -> None:
    """The inn over HTTP: what each answer may be, and what names off hides. #1768."""
    from combat_engine import chargen
    from combat_engine.story import save, tavern

    opened = {"seed": 4, "scripted": True, "god": True, "heroes": "own"}
    check.that(server.post_status("/api/story", {**opened, "group": "no-such-group"}) == 400,
               "a story with a group nobody saved is refused")
    story = server.post("/api/story", opened)
    where = f"/api/story/{story['id']}"
    st = server.post(f"{where}/advance")
    check.that(st["asking"]["kind"] == "hero" and not st["heroes"],
               "it opens with nobody in it and asks for a hero", str(st["asking"]))
    check.that(server.post_status(f"{where}/say", {"speech": "hello"}) == 409
               and server.post_status(f"{where}/say", {"pick": 0}) == 409,
               "a line or a pick is not a hero")
    draft = server.post("/api/hero/draft", {"level": 9, "seed": 3, "story": story["id"]})
    check.that(draft["level"] == st["asking"]["options"][0]["level"],
               "the hero made for it has the adventure's level, whatever was asked",
               str(draft["level"]))
    st = server.post(f"{where}/hero", {"level": 9, "seed": 3, "name": "Wren",
                                       "answers": {"class:0": "fighter"}})
    check.that(st["asking"]["kind"] == "choose" and st["heroes"][0]["name"] == "Wren, fighter",
               "and joins by name", str(st["heroes"]))
    check.that(server.post_status(f"{where}/say", {"speech": "hello"}) == 400,
               "a line does not answer a choice")
    said = " ".join(o["text"] for o in st["asking"]["options"])
    st = server.post(f"{where}/say", {"pick": 0})
    said += " ".join(line["text"] for line in st["lines"])
    folk = {tavern.race_word(r) for r in chargen.RACES} - {""}
    heard = {w for w in folk if f" {w} " in said}
    check.that(bool(heard) == names,
               "people at the inn are described with their people's name" if names
               else "with names off nobody at the inn has a printed one", str(heard))

    # A saved group goes too, and the inn fills the places left.
    save.party_path(HERO_GROUP).unlink(missing_ok=True)
    for name in ("Ash", "Birch"):
        server.post("/api/hero", {"level": 2, "seed": 3, "group": HERO_GROUP, "name": name})
    story = server.post("/api/story", {**opened, "group": HERO_GROUP})
    st = server.post(f"/api/story/{story['id']}/advance")
    save.party_path(HERO_GROUP).unlink(missing_ok=True)
    check.that([h["name"].split(",")[0] for h in st["heroes"]] == ["Ash", "Birch"]
               and all(h["yours"] for h in st["heroes"])
               and "2 places" in st["asking"]["prompt"].replace("two", "2"),
               "a saved group sets out together, with an inn for the places left",
               f"{st['heroes']} {st['asking']['prompt']}")


def check_heard(server: Server, check: Checks) -> None:
    """A typed line as said or done, and whose word settles it. #2352."""
    def read(line: str, how: str = "") -> tuple[str, str]:
        got = server.post("/api/heard", {"line": line, "how": how})
        return got["speech"], got["doing"]

    follow = "Follow him and let him speak"
    both = read('I draw my sword. "Stay back!"')
    check.that(read(follow) == ("", follow) and read("Where is it?") == ("Where is it?", "")
               and both[0] == "Stay back!" and "sword" in both[1],
               "a typed line is read as said, done or both", f"{read(follow)} {both}")
    check.that(read(follow, "say") == (follow, "") and read("Where is it?", "do")
               == ("", "Where is it?") and read("  ") == ("", ""),
               "and the player's own word on it wins")

    # At the inn the words are wanted whole, even where they read as a deed.
    story = server.post("/api/story", {"seed": 4, "scripted": True, "god": True, "heroes": "own"})
    where = f"/api/story/{story['id']}"
    server.post(f"{where}/advance")
    st = server.post(f"{where}/hero", {"level": 2, "seed": 3, "name": "Wren",
                                       "answers": {"class:0": "fighter"}})
    refs = [o["ref"] for o in st["asking"]["options"]]
    server.post(f"{where}/say", {"pick": refs.index("friend")})
    # The inn takes a hero nobody asked for while it lists who may come. #2427.
    check.that(server.post_status(f"{where}/hero", {"level": 1}) == 409,
               "but no hero comes in while the inn asks about a friend")
    st = server.post(f"{where}/say", {"line": "take my friend Bezabel, an old wizard"})
    check.that(st["asking"]["kind"] == "choose" and "Bezabel" in st["asking"]["prompt"],
               "a friend described in the box is heard, whatever the line starts with",
               str(st["asking"])[:300])


def check_feedback(server: Server, check: Checks) -> None:
    """A note is kept for the game's own page and for nobody else, and the list shows it
    until it has an issue. #2348."""
    def send(**more: str) -> int:
        asked = urllib.request.Request(
            f"{server.base}/api/feedback", method="POST",
            data=json.dumps({"words": "too dark", "about": {"story": "../../x"}}).encode(),
            headers={"content-type": "application/json", **more})
        try:
            with urllib.request.urlopen(asked, timeout=30) as got:
                return got.status
        except urllib.error.HTTPError as no:
            return no.code

    def listed(*args: str) -> str:
        return subprocess.run(["uv", "run", "scripts/feedback.py", *args], cwd=ROOT,
                              capture_output=True, text=True, check=False,
                              env={**os.environ, "CE_FEEDBACK": NOTES}).stdout

    mine = {"x-combat-engine": "page"}
    refused = [send(), send(**mine, origin="http://elsewhere.example")]
    kept = send(**mine)
    notes = list(Path(NOTES).glob("*"))
    check.that(refused == [403, 403] and kept == 200 and len(notes) == 1,
               "a note is kept for this machine's own page only", f"{refused} {kept} {notes}")
    name = notes[0].stem if notes else ""
    before = listed()
    listed("--filed", name, "7")
    after, every = listed(), listed("--all")
    check.that(name in before and "too dark" in before and name not in after
               and f"{name}  #7" in every,
               "the list shows a note until it has an issue", f"{before}{after}{every}")


def check_hosted(check: Checks) -> None:
    """The same game with names off. Nothing printed may come through."""
    with Server(names=False) as server:
        check_party_swaps(server, check, names=False)
        check_hero(server, check, names=False)
        check_inn(server, check, names=False)
        # **The party is PINNED, because this instrument must not measure a
        # random line-up.** `#1249` made `/api/encounter` draw its classes when
        # none are named -- the arcade half of Camille's ruling -- so an unpinned
        # post fields a different four every seed, and the roster checks below
        # were calibrated against one party. The first drawn one carried three
        # consumables whose cards print no `Hit:` or `Effect:` label, and
        # `17 of 20 powers say what they do` failed with nothing about the wire
        # changed.
        #
        # `scripts/CLAUDE.md`: *"An instrument must not skip itself quietly. Pin
        # the seed"* -- the same argument applies to the party, which is as much
        # a part of this run's subject as the seed. `#1715` holds the gap the
        # drawn party exposed.
        state = server.post(
            "/api/encounter",
            {"level": 1, "seed": 3, "pcs": ["fighter", "cleric", "rogue", "wizard"]},
        )
        labels = [a["label"] for a in state["actors"]]
        check.that(
            all(lb.startswith(("m", "c:")) or lb[0].islower() for lb in labels),
            "with names off, every creature is its id",
            str(labels),
        )
        names = [p["name"] for p in state["roster"]]
        check.that(
            all(IS_REF.match(n) for n in names),
            "with names off, every power is its id",
            str([n for n in names if not IS_REF.match(n)]),
        )
        # The printed rule is the publisher's sentences too, so it is absent
        # rather than blanked -- serving an empty "Hit:" is still serving it.
        prose = [
            p["name"]
            for p in state["roster"]
            if p["hit_text"] is not None or p["effect_text"] is not None
        ]
        check.that(not prose, "with names off, no printed rule text is served", str(prose[:3]))

        # **The chargen advisor is the largest new name surface there is.** It
        # is the first thing that shows a *race* and a *feat* to a human, and
        # there are 46 and ~2,000 of them. Everything it shows goes through the
        # same `Wire.power` the fight page uses, so with names off a label is
        # its ref -- and that is asserted here rather than trusted, because the
        # page was built after this check and would not otherwise be covered.
        options = server.get("/api/chargen/options?cls=fighter")
        shown = [
            c["label"]
            for kind in ("races", "feats")
            for c in options[kind]
            if c["label"] != c["ref"]
        ]
        check.that(
            not shown,
            "with names off, every chargen option is its ref",
            str(shown[:3]),
        )
        # A build leg's printed name is a name like any other, and it is the
        # newest thing to go through `Wire`. With names off it must be the
        # slug -- `Wire.build` falls back through `power`, so this is asserting
        # the fallback and not merely the happy path.
        legs = [
            b["label"]
            for entry in server.get("/api/chargen/classes")
            for b in entry["builds"]
        ]
        # **Lower case is not the test, and testing it is how four printed names
        # got served.** This asserted `lb != lb.lower()`, and the four legs of
        # `cf:warden-f1s0` to `f1s3` were named for their printed options --
        # every one already lower case. The check passed on all four while
        # `Wire.build`'s fallback returned the printed word verbatim under
        # `CE_NAMES=off`. #342, found by #337 rather than here.
        #
        # (The first draft of this comment spelled one of those names out, and
        # `leaks.py` caught it in the very commit that strengthened `leaks.py`.
        # Refs, even when the whole point of the sentence is the name.)
        #
        # So the test is the one the question actually asks: **is this label a
        # printed name?** Read off the localisation, which this script may do --
        # it is `scripts/leaks.py`'s whole method and the server is the thing
        # under test, not this.
        # Vacuous without a name table, which is the right failure: a machine
        # with no `localization/` has nothing to leak.
        printed = _printed_feature_names()
        leaked = [
            lb for lb in legs
            if lb != lb.lower() or lb.lower().replace("-", " ") in printed
        ]
        check.that(
            not leaked,
            "with names off, a build leg is its slug and not a printed name",
            str(leaked[:3]),
        )
        # A score is not a name and must survive the hosted mode: a page that
        # ranks nothing is no use to anybody running without a name table.
        check.that(
            options["races"] and options["races"][0]["terms"],
            "with names off, the scores and their reasons still come through",
        )


#: Every shape of id the engine uses for a row. A compendium power or
#: monster ability, a class feature the books describe on the class page and
#: give no row of its own (`cf:`), and the two attacks the engine names
#: itself. The check used to be "starts with p or m", which was fine until
#: the party finally carried its class features and `cf:rogue-scoundrel-f4` --
#: which *is* its own id, and is exactly what serving no printed name looks
#: like -- read as a failure.
#: Every shape a row's id can take on the wire. An enumeration rather than
#: "anything lower-case", so a printed name that happens to be lower-case is
#: still caught -- which is the whole point of the check.
#:
#: **`i\d+[px]\d+` was missing and the check went red for it.** Item blocks
#: could not reach a roster until #448 granted a dealt character its items'
#: rows, so no run had ever served one and the pattern had never needed the
#: shape. The wire was right: it served `i1376p1`, which *is* the ref. Same
#: shape of gap as `leaks.py`'s missing single quote -- a pattern that had
#: never been asked the question, found by being asked it.
IS_REF = re.compile(
    r"^(p\d+|m\d+(?:c\d+)?a\d+|i\d+[px]\d+|cf:[a-z0-9-]+|mba|rba|second-wind)$"
)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--show", action="store_true", help="narrate each action taken")
    args = ap.parse_args()

    check = Checks()
    print("playing a fight over HTTP")
    with Server() as server:
        labels: set[tuple[str, str]] = set()
        eid, state = play(server, check, show=args.show, seen_labels=labels)
        events = check_stream(server, check, eid)
        check_no_engine_ids(check, state, events)
        check_option_labels(check, labels)
        print("\nplaying an adventuring day")
        play_day(server, check, show=args.show)
        print("\nthe rest-time power swap a human can read")
        check_party_swaps(server, check, names=True)
        print("\nmaking a hero")
        check_hero(server, check, names=True)
        print("\nfinding a party at an inn")
        check_inn(server, check, names=True)
        print("\nplaying a campaign over HTTP")
        check_story(server, check, show=args.show)
        print("\nkeeping what a player says")
        check_feedback(server, check)
        check_heard(server, check)
    print("\nthe same game with CE_NAMES=off")
    check_hosted(check)

    asked = check.passed + len(check.failed) + len(check.skipped)
    print(f"\n{check.passed} checks passed, {len(check.failed)} failed,"
          f" {len(check.skipped)} skipped  (of {asked} asked)")
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
