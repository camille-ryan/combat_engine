#!/usr/bin/env python
"""Ruff, plus the structural faults it cannot see.

    uv run scripts/lint.py

**Twenty-two of them now, and this header said "two" until the count was
checked.** Each is a walk over what the tree declares, looking for a
statement that is silently false rather than wrong -- the class of fault
that leaves a row looking finished. The two below are the original pair and
are still the clearest examples of the shape.

A second `def` of the same name in the same class silently replaces the
first. Python allows it, and ruff's F811 catches it in a small file but did
not catch it in `cast.py` -- which is exactly the file several agents at a
time are adding methods to.

It cost a live regression: a new `_free_square_near(eid)` shadowed the
existing `_free_square_near(square)`, and every conjuration in the game
stopped appearing. Nothing failed loudly; the replay fixtures diverged a
hundred events later and the cause was three edits back.

The second is a declared trigger whose predicate reads a field its event
does not have. `about_me` reads `ev.actor`; `ConditionApplied` names its
subject `target`. Put them together and the predicate is silently false
forever -- indistinguishable from a trigger that simply never happens, and
the row looks finished. That cost twenty minutes to diagnose once already.

Folded in here rather than added as an eighth instrument, because both are
static walks and cost a fraction of a second between them.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tokenize
from collections import Counter
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Paths named on the command line, or empty for the whole tree. Held here
#: rather than in `argv` because `_dead_triggers` clears `argv` before importing
#: `combat_engine.content`, so an argument left there would not survive.
_ONLY: tuple[Path, ...] = ()

#: What `inspect.getsource` can raise on a row whose file has moved since it
#: was imported, and which a source-reading walk must skip rather than die on.
#:
#: **`tokenize.TokenError` was the missing one and it cost a whole fan-out.**
#: `getsource` reads the file from disk, so a file edited after import makes
#: `getblock` tokenise from the wrong offset and raise `TokenError` -- which
#: is not an `OSError` and not a `TypeError`, so it escaped the two sites
#: that read a row's body and killed the run before its last three passes.
#:
#: That is not a hypothetical: the root `CLAUDE.md` already records the same
#: mechanism producing a spurious *raise* in `audit.py` during a sweep. Here
#: it is worse in one way, because the instrument is the one a content agent
#: is told to run on its own file: **three agents in a single wave hit it**,
#: each on a different module, and one was piping the traceback through a
#: `grep -v` filter and reading the truncated output as a pass.
#:
#: Skipping is the right answer rather than reporting. A file mid-write is
#: not a fault in the row, and the pass that matters -- the per-file lint an
#: agent is told to run -- completes either way. `SyntaxError` is in here for
#: the same reason and is what a half-written file raises when the tokenizer
#: gets further.
_UNREADABLE = (OSError, TypeError, SyntaxError, tokenize.TokenError)



def _asked_for() -> tuple[Path, ...]:
    """Content files to walk: the ones named, or all of them.

    **`content/CLAUDE.md` tells a parallel agent it "lints only its own file"
    and this took no paths**, so the one command the rule named did the one
    thing the rule forbids. Four waves in a round each had to read other
    agents' faults out of their own output and decide which were theirs; they
    all got it right, and the failure mode if one had not is editing another
    agent's in-flight file. It is worse mid-round, where a tree-wide walk also
    picks up whatever half-written state somebody else is in -- one wave
    reported a tree-wide blocker that the owning agent had already fixed by
    the time anyone looked. #388.

    **A named path outside `content/` is not a content file and is not
    walked**, which is this function's own subject line enforced rather than
    assumed. It used to return whatever it was handed, so passing a
    `scripts/` file put an **instrument** under the row checks and its
    deliberate negative controls came back as faults: a placeholder
    `ref="w0000"` handed to `c.weapon_dice` by a rule asserting the writer
    lands, and a bare `c.bonus("perception", ...)` in a rule whose own text
    says *"the BARE key reaches nothing ... which is what the four rows were
    doing"*. Three faults, exit 1, on a file whose checks all pass.

    It only ever fired on the narrow form -- the default is `content/` and
    `check.py` runs tree-wide -- so the false red landed on exactly the
    per-commit invocation the root `CLAUDE.md` recommends, and cost real
    time diagnosing whether the findings were the commit's. #1090.
    """
    if not _ONLY:
        return tuple(sorted((ROOT / "src/combat_engine/content").rglob("*.py")))
    return _under(ROOT / "src/combat_engine/content")


def _named() -> tuple[Path, ...]:
    """Every file named on the command line, directories expanded."""
    out: list[Path] = []
    for p in _ONLY:
        out.extend(sorted(p.rglob("*.py")) if p.is_dir() else [p])
    return tuple(out)


def _under(root: Path) -> tuple[Path, ...]:
    """The named files inside `root`. Silent, deliberately.

    **This used to record every exclusion in `_OUTSIDE` and that was wrong**
    -- it conflated two different things and reported the common one with
    the rare one's wording. A file under `engine/` is legitimately outside
    `_asked_for`'s `content/` root *and* legitimately a subject of
    `_asked_for_package`'s checks, so excluding it here is routine. Saying
    "no check here claims it" about `cast.py` was false, and it printed
    that for four engine and ETL files on its first real use.

    Being genuinely unclaimed is a different question with one answer for
    the whole run, so `_unclaimed` asks it once against the package root
    rather than once per walk.
    """
    inside: list[Path] = []
    for p in _named():
        try:
            p.resolve().relative_to(root.resolve())
        except ValueError:
            continue
        inside.append(p)
    return tuple(inside)


def _unclaimed() -> list[str]:
    """Named paths no walk here speaks for -- outside the package entirely.

    In practice that means `scripts/`, and it is the case #1090 is about: an
    instrument handed to `lint.py` was judged by the row checks and its
    deliberate negative controls came back as faults.
    """
    package = (ROOT / "src/combat_engine").resolve()
    out: list[str] = []
    for p in _named():
        try:
            p.resolve().relative_to(package)
        except ValueError:
            out.append(str(p))
    return out


def _asked_for_package() -> tuple[Path, ...]:
    """Like `_asked_for`, but the whole package when nothing is named.

    **For the checks whose subject is not content.** `_asked_for` returns
    `content/` only, and that is correct for the reason in its docstring --
    a parallel agent must lint its own file and nothing else (#388). But a
    sibling check inheriting that default silently stops covering its own
    subject, which is #546: the unknown-context-key walk is the one check
    for *the engine's* signature failure mode -- "a gate on a context key
    that does not exist", named as such in `engine/CLAUDE.md` -- and it
    never ran over `engine/` at all. `lint.py` with no arguments printed
    `All checks passed!` while `lint.py src/combat_engine/engine/cast.py`
    reported a structural fault in that same file.

    `scripts/CLAUDE.md` already has the rule this breaks, written about
    `leaks.py`: *"A check that passes over its own subject matter is the one
    to distrust."*

    **Named paths still win**, so the agent-scoping rule is untouched: this
    differs from `_asked_for` only in which root it scopes to.

    That sentence used to end *"only in what it does when asked for
    nothing"*, and it is no longer true in that form: named paths are now
    **scoped** rather than passed through, so this and `_asked_for` differ
    when asked for something too -- a file under `engine/` is a subject here
    and not there.

    **Scoped to the package, not to `content/`**, which is the whole point of
    the function -- but it is a scope rather than a pass-through, so a named
    `scripts/` file is excluded here too. Same reason as `_asked_for`:
    `scripts/` holds instruments, and these checks ask questions about rows.
    #1090.
    """
    if not _ONLY:
        return tuple(sorted((ROOT / "src/combat_engine").rglob("*.py")))
    return _under(ROOT / "src/combat_engine")


def main() -> int:
    global _ONLY
    # **An explicit record, never a side effect of checking.** The fixture is
    # tracked, so writing it during an ordinary run dirties the tree -- and
    # a sweep over uncommitted edits certifies no commit. Downward only,
    # which is the same
    # contract `audited.json` and `types.json` carry: a file with fewer dead
    # suppressions is progress and gets recorded; one with more is the fault
    # above and is never absorbed here.
    if "--record-suppressions" in sys.argv:
        live = _dead_suppressions()
        recorded = (json.loads(DEAD_SUPPRESSIONS.read_text())
                    if DEAD_SUPPRESSIONS.exists() else {})
        risen = {f: n for f, n in live.items() if n > recorded.get(f, 0)}
        if risen:
            for f, n in sorted(risen.items()):
                print(f"  REFUSED {f}: {recorded.get(f, 0)} -> {n} is worse;"
                      f" convert it to `# ty: ignore[<rule>]`, do not record it")
            return 1
        DEAD_SUPPRESSIONS.parent.mkdir(parents=True, exist_ok=True)
        DEAD_SUPPRESSIONS.write_text(
            json.dumps(live, indent=2, sort_keys=True) + "\n")
        print(f"recorded {len(live)} file(s), {sum(live.values())} dead"
              f" suppression(s)")
        return 0

    # **The first write is the only one that may grow the list.** After
    # that a new site is the fault above, and recording it would be
    # absorbing the thing the gate exists to catch -- the same rule
    # `--record-suppressions` states one baseline over.
    if "--record-flat-damage" in sys.argv:
        live = _zero_dice_damage()
        known = (json.loads(FLAT_DAMAGE.read_text())
                 if FLAT_DAMAGE.exists() else None)
        if known is not None:
            fresh = sorted(k for k in live if live[k] > known.get(k, 0))
            if fresh:
                for ref in fresh:
                    print(f"  REFUSED {ref}: {known.get(ref, 0)} ->"
                          f" {live[ref]} zero-dice damage site(s). Use"
                          f" `c.flat(amount)`, or read the card and say"
                          f" here why it carries enhancement")
                return 1
        FLAT_DAMAGE.parent.mkdir(parents=True, exist_ok=True)
        FLAT_DAMAGE.write_text(
            json.dumps(live, indent=2, sort_keys=True) + "\n")
        print(f"recorded {len(live)} zero-dice `c.damage` site(s)")
        return 0

    if "--record-dead-triggers" in sys.argv:
        # **Read before the walk, which clears `argv`.**
        # `_hit_triggers_on_attackless` does `sys.argv = sys.argv[:1]`
        # so importing content does not see this script's flags -- so a
        # flag read *after* it is always absent, and the override below
        # refused its own reason until this moved up here.
        why = ""
        if "--narrowed" in sys.argv:
            at = sys.argv.index("--narrowed")
            why = sys.argv[at + 1] if at + 1 < len(sys.argv) else ""
        live = _hit_triggers_on_attackless()
        known = (json.loads(DEAD_HIT_TRIGGERS.read_text())
                 if DEAD_HIT_TRIGGERS.exists() else None)
        if known is not None:
            fresh = sorted(k for k in live if live[k] > known.get(k, 0))
            if fresh:
                for ref in fresh:
                    print(f"  REFUSED {ref}: {known.get(ref, 0)} ->"
                          f" {live[ref]} dead trigger ref(s). Point the"
                          f" trigger at a ref that can emit the event")
                return 1
            # **A big drop is refused too, and the plant is why.** Removing
            # the closure read takes this walk from 27 rows to 14, and a
            # record that only refuses growth absorbed that silently -- a
            # matcher going blind reports fewer and reads as progress,
            # which `scripts/CLAUDE.md` names as the failure a shrinking
            # count cannot distinguish. Two thirds at once is not a day's
            # content work.
            lost = sorted(set(known) - set(live))
            if len(lost) > max(2, len(known) // 3) and not why.strip():
                print(f"  REFUSED: {len(lost)} of {len(known)} row(s)"
                      f" vanished at once, which is more like a blind"
                      f" matcher than a fix. Check the walk still reads"
                      f" the predicate's CLOSURE -- 13 of the 27 are only"
                      f" visible there -- then record a smaller step, or"
                      f" say why:"
                      f" `--record-dead-triggers --narrowed \'<reason>\'`")
                return 1
            if why.strip():
                # **An override that has to be typed out, which is the
                # point.** The guard exists because a blind matcher
                # reports fewer and reads as progress -- but a walk whose
                # *definition* narrows legitimately also reports fewer,
                # and that happened the first time this guard was hit:
                # 25 of 33 findings were refs the predicate compares to
                # something other than `ev.power`. A bare `--force`
                # would be reached for reflexively; one that demands a
                # sentence leaves the reason in the shell history and in
                # the commit beside it.
                print(f"  a drop of {len(lost)} row(s) accepted:"
                      f" {why.strip()}")
        DEAD_HIT_TRIGGERS.parent.mkdir(parents=True, exist_ok=True)
        DEAD_HIT_TRIGGERS.write_text(
            json.dumps(live, indent=2, sort_keys=True) + "\n")
        print(f"recorded {len(live)} row(s) with a dead Hit/Miss trigger")
        return 0

    _ONLY = tuple(Path(a).resolve() for a in sys.argv[1:] if not a.startswith("-"))
    targets = [str(p) for p in _ONLY] or ["."]
    done = subprocess.run(["uv", "run", "ruff", "check", *targets], cwd=ROOT)
    faults = 0

    dupes = _duplicate_methods()
    for where, name, n in dupes:
        print(f"{where}: {name} is defined {n} times -- the last one wins")
    faults += len(dupes)

    for where, key, near in _unknown_context_keys():
        hint = f" -- did you mean {near}?" if near else ""
        print(
            f"{where}: a `when=` gate reads ctx[{key!r}], which no"
            f" modifier context carries{hint}"
        )
        faults += 1

    for where, ref, verb in _subjectless_calls():
        print(
            f"{where}: {ref} declares target=NO_TARGET and calls c.{verb}()"
            f" with no `on=`. `on` defaults through `Cast._who`, which is"
            f" `self.target` -- and a NO_TARGET row has none, so this acts on"
            f" nobody every time. Pass `on=c.me` if the clause is about the"
            f" caster."
        )
        faults += 1

    for where, ref, verb in _swings_at_its_own_bearer():
        print(
            f"{where}: {ref} declares target=SELF and calls c.{verb}()"
            f" with no `on=`. `who=` says who swings; `on=` says who is"
            f" HIT, and it defaults to `c.target` -- which on a SELF row is"
            f" the row's own bearer. So the swing lands on the creature"
            f" granting it. Name the victim, and measure adjacency from the"
            f" ATTACKER rather than the bearer."
        )
        faults += 1

    for where, kind, name in _dead_weapon_refs():
        print(
            f"{where}: {kind}={name!r} names no weapon in the tables, so the"
            f" clause walks `Gear.weapons`, matches nothing and fires for"
            f" nobody. The fist is `w3678`."
        )
        faults += 1

    for where, key in _unread_modifiers():
        print(
            f"{where}: c.bonus({key!r}, ...) -- nothing reads that key,"
            f" so the modifier is laid and never consulted"
        )
        faults += 1

    for where, ref in _unhandled_half_on_miss():
        print(
            f"{where}: {ref} declares half_on_miss=True and never deals it"
            f" -- nothing in the engine reads that flag, so the printed"
            f" Miss line is dropped. Write `else: c.hit(half=True)`."
        )
        faults += 1

    for where, ref in _dropped_but_empty():
        print(
            f"{where}: {ref} is marked `dropped=` and its body does nothing"
            f" -- `dropped=` means it plays with one clause missing. A row that"
            f" cannot play is `todo=`, which is refused rather than counted ok."
        )
        faults += 1

    for where, ref, word in _inert_but_rollable():
        print(
            f"{where}: {ref} is declared `out_of_combat=True` with an empty"
            f" body, and its card prints a bonus to a check this tree now"
            f" rolls -- it names {word!r}, which is a purpose a caller passes"
            f" today. The declaration says complete-and-inert; the row lays"
            f" nothing. Three rows were in this state and each was found by"
            f" hand, so the baseline here is 0."
        )
        faults += 1

    for where, read, event in _event_attrs():
        print(
            f"{where}: `{read}` -- a {event} has no such attribute and nothing"
            f" attaches one, so the handler raises the first time it fires."
            f" `audit` credits these rows: the trigger arms and the board never"
            f" produces the state the clause is about."
        )
        faults += 1

    for where, read, what in _effect_attrs():
        hint = ("an Effect has no such field, so this raises the moment the row"
                " runs. The duration is `when`." if what == "effect" else
                "an AttackResult has no such field, so this raises the moment the"
                " row runs. A critical is `critical`, not `crit`.")
        print(f"{where}: `{read}` -- {hint}")
        faults += 1

    for where, ref, call, field in _strike_without_line():
        print(
            f"{where}: {ref} calls {call} and its header declares no {field}"
            f" -- that raises the moment the row is provoked. Two sat latent"
            f" through a sweep reporting 0 raise because the board never"
            f" provoked them."
        )
        faults += 1

    for where, ref, how in _close_area_hits_itself():
        what = "a close area" if how == "power" else "an augment's close area"
        print(
            f"{where}: {ref} declares {what} with target=EACH_CREATURE,"
            f" which is side 'any' and catches the creature using it."
            f" Use EACH_OTHER unless the card says it includes the user."
        )
        faults += 1

    # **Only ever downward.** A file over its recorded count means a new
    # inert suppression arrived; a file under it is progress and the record
    # is tightened in place rather than waiting for a bless, because there
    # is no judgement in "this file now has fewer dead comments".
    if DEAD_SUPPRESSIONS.exists():
        recorded = json.loads(DEAD_SUPPRESSIONS.read_text())
        live = _dead_suppressions()
        risen = {f: (recorded.get(f, 0), n) for f, n in live.items()
                 if n > recorded.get(f, 0)}
        for f, (was, now) in sorted(risen.items()):
            print(f"{f}: {now} `# type: ignore` comment(s), recorded {was}."
                  f" mypy is not configured here and `ty` does not honour"
                  f" that syntax, so it suppresses nothing -- use"
                  f" `# ty: ignore[<rule>]`. #883")
            faults += 1
        # **Reported, never written here.** The first version rewrote the
        # baseline whenever a file improved, on the ground that there is no
        # judgement in "this file has fewer dead comments". True, and still
        # wrong: this fixture is **tracked**, so an auto-write leaves the
        # tree dirty after an ordinary `check.py` -- and a sweep over a
        # dirty tree certifies no commit and withholds the baseline, which
        # is how one uncommitted line already cost two consecutive nights
        # of the retired schedule. An instrument must not make
        # the tree dirty as a side effect of reporting.
        tightened = {f: (recorded[f], live.get(f, 0)) for f in recorded
                     if live.get(f, 0) < recorded[f]}
        for f, (was, now) in sorted(tightened.items()):
            print(f"  {f}: {was} -> {now} dead suppression(s) -- record it"
                  f" with `lint.py --record-suppressions`")

    # **`c.damage(0, ...)` collects the wielder's weapon enhancement**, so
    # a row written that way for a card printing *"damage equal to your
    # modifier"* pays the modifier plus the enhancement -- `#1225`, and it
    # was hit three times in one session. A baseline that may shrink and
    # must not grow: 46 sites stand today and not all of them are wrong,
    # so the gate is about the 47th.
    if FLAT_DAMAGE.exists():
        known = json.loads(FLAT_DAMAGE.read_text())
        live = _zero_dice_damage()
        fresh = {k: n for k, n in live.items() if n > known.get(k, 0)}
        for ref, place in sorted(fresh.items()):
            print(f"{ref}: {place} zero-dice `c.damage` call(s), recorded"
                  f" {known.get(ref, 0)}. It hands `c.damage` no dice, so it pays"
                  f" the bonus PLUS this wielder's weapon enhancement"
                  f" (+1 heroic to +6 epic). `c.flat(amount)` is the verb"
                  f" that means what it says, and its `from_attack`"
                  f" defaults True. If the card really does carry"
                  f" enhancement, record it with"
                  f" `lint.py --record-flat-damage`. #1225")
            faults += 1
        gone = sorted(k for k in known if live.get(k, 0) < known[k])
        if gone:
            print(f"  {len(gone)} zero-dice damage site(s) are gone, which"
                  f" is the good direction -- record it with"
                  f" `lint.py --record-flat-damage`: "
                  + ", ".join(gone[:6]) + (" ..." if len(gone) > 6 else ""))

    # **A `Hit` trigger naming a power with no attack line can never
    # fire**, and the row audits green on its other clauses -- `#1409`.
    # A baseline that may shrink and must not grow: 27 rows stand today
    # and each is a per-card question, so the gate is about the 28th.
    if DEAD_HIT_TRIGGERS.exists():
        known = json.loads(DEAD_HIT_TRIGGERS.read_text())
        live = _hit_triggers_on_attackless()
        fresh = {k: n for k, n in live.items() if n > known.get(k, 0)}
        for ref, now in sorted(fresh.items()):
            print(f"{ref}: {now} trigger ref(s) that cannot emit a Hit or a"
                  f" Miss, recorded {known.get(ref, 0)}. A power with"
                  f" `attack=None` never calls `resolve.attack`, so no"
                  f" `Hit` ever carries its ref and the trigger is dead in"
                  f" play. Point it at the ref the card names, or at the"
                  f" event the card really prints. #1409")
            faults += 1
        gone = sorted(k for k in known if live.get(k, 0) < known[k])
        if gone:
            print(f"  {len(gone)} dead `Hit` trigger(s) are gone, which is"
                  f" the good direction -- record it with"
                  f" `lint.py --record-dead-triggers`: "
                  + ", ".join(gone[:6]) + (" ..." if len(gone) > 6 else ""))

    # **A trigger on the WRONG ref, which the gate above cannot see.**
    # `#1409`'s gate asks whether a trigger's ref *can* emit the event; a
    # wrong ref that happens to have an attack line fires perfectly well
    # and simply never will. `f1856` waited on a wizard interrupt where
    # its card names a shaman at-will, and was caught only because that
    # interrupt is attackless too. No baseline: the whole tree measures
    # 0, so any finding is a fault. #1409
    for ref, wanted, mine, theirs in _trigger_crosses_a_class():
        print(f"{ref}: its trigger waits on `{wanted}`, a {mine} power,"
              f" and its own printed text names only"
              f" {'/'.join(theirs)} refs. A wrong ref fires on nothing"
              f" and audits green on the row's other clauses. #1409")
        faults += 1

    for where, name, scope, first in _duplicate_defs():
        print(
            f"{where}: `{name}` is defined twice in {scope} (first at line"
            f" {first}). Python binds the later one, so every call between them"
            f" silently runs it. ruff's F811 cannot see this when the name is"
            f" used in between."
        )
        faults += 1

    for where, name in _unreferenced_defs():
        print(
            f"{where}: `{name}` is referenced nowhere in src/ or scripts/."
            f" ruff does not flag an unused module-level def, so this is"
            f" invisible to everything else. Read it before deleting -- a"
            f" predicate with no caller is sometimes the evidence that a row's"
            f" clause was quietly dropped."
        )
        faults += 1

    for where, ref, dice in _flat_damage_as_a_number():
        print(
            f"{where}: {ref} declares Damage({dice!r}, ...) -- a dice string that"
            f" is a bare number. `Cast.hit` tests `if dice`, so {dice!r} is truthy"
            f" and reaches `rng.roll`, which raises `not a dice expression`."
            f" Flat damage is an empty string: Damage(\"\", n)."
        )
        faults += 1

    for where, ref in _minor_with_a_declared_trigger():
        print(
            f"{where}: {ref} is a MINOR action with a declared Trigger."
            f" `triggers.WINDOW_OF` has no window for a minor action, so the"
            f" trigger is never subscribed and the body never runs. A printed"
            f" Trigger on an action you choose to take is a `requires=`."
        )
        faults += 1

    for where, ref in _personal_reach_at_an_enemy():
        print(
            f"{where}: {ref} has reach=PERSONAL and an enemy-side target."
            f" A personal reach narrows the pool to whoever is adjacent --"
            f" sometimes to nobody -- so the row is offered against one"
            f" creature whatever its card allows. Give it the reach the card"
            f" prints, or target SELF."
        )
        faults += 1

    for where, ref, said in _count_the_area_decides():
        print(
            f"{where}: {ref} declares Target(count={said}, everyone=True) --"
            f" `everyone=` means the area decides, so the count is never read."
            f" Drop it, or drop `everyone=` if the card really prints a cap."
        )
        faults += 1

    for ref, why in _spent_once_a_fight():
        print(f"{ref}: {why}")
        faults += 1

    for where, what in _db_reaches_upward():
        print(
            f"{where}: imports `{what}`. `db.py` is the read path to game.db and"
            f" sits below every component -- five of them read it and none"
            f" writes. An import from `combat_engine` here gives it a direction"
            f" and puts a component back to reaching through another for a"
            f" sqlite file, which is what #334 moved it out of."
        )
        faults += 1

    for where, what in _build_pins_the_sanitiser():
        print(
            f"{where}: {what}. `sanitise.races()`, `class_names()` and"
            f" `weapon_names()` fall back to reading `data/game.db` when"
            f" nothing has pinned them -- which during a build is the table"
            f" being written, so the answer depends on what is on disk. That"
            f" has deadlocked a build, hidden a vocabulary source (#1018),"
            f" and silently moved six localisation entries the moment the"
            f" build was written anywhere else (#1759). Pin all three before"
            f" `_monsters`."
        )
        faults += 1

    for where, _enum in _iterates_the_defence_enum():
        print(
            f"{where}: iterates `Defense`, which has five members and only"
            f" four are defences a creature has. `Defense.ANY` is an"
            f" instruction -- whichever is lowest -- so this reaches one more"
            f" than it means and says nothing about it. Use `DEFENCES`."
        )
        faults += 1

    for ref, where, why in _dangling_implementations():
        print(
            f"{ref}: implemented_in={where!r} but {why}"
            f" -- the row is reported finished and never fired, so this"
            f" pointer is the only thing holding it up. #553."
        )
        faults += 1

    for race, what, cost in _narrowed_forks():
        print(f"chargen.RACES[{race!r}]: {what} -- {cost}. #1084.")
        faults += 1

    for where, why in _caster_is_a_printed_target():
        print(f"{where}: {why}")
        faults += 1

    for where, why in _bloodied_about_itself():
        print(
            f"{where}: {why}. Pass `on=c.me`. #621, where eight rows had"
            f" this and each read as finished."
        )
        faults += 1

    for where, why in _reinvented_area_tuple():
        print(
            f"{where}: {why}. Import it from `combat_engine.engine`"
            f" -- seventeen files already do, and four of the first five"
            f" disagreed. #616."
        )
        faults += 1

    if _ONLY:
        # Named rather than silently skipped, which is `types.py`'s rule
        # about the files it swept past: a reader who knows this check
        # exists must not read its absence as a pass.
        print("  (the DIFFICULT_LABELS census needs the whole tree and was"
              " not asked on a narrow run)")
        print("  (so does the pre_empt/instead_of pairing: a word is"
              " registered in one file and read in another)")
        # Named, for the same reason as the two above: these checks ask
        # questions about rows, so a file holding none is outside their
        # subject and a clean run says nothing about it. #1090.
        #
        # Asked once against the package root rather than accumulated per
        # walk -- `_under`'s docstring records why that distinction matters:
        # an `engine/` file is outside `content/` and still a subject here.
        for where in sorted(_unclaimed()):
            print(f"  ({where} holds no rows, so no check here claims it"
                  f" -- gate an instrument by running it, per"
                  f" scripts/CLAUDE.md)")
    else:
        _WHY = {
            0: "nothing anywhere reads that word back",
            1: "that ref declares no row, so nothing can read the word",
            2: "no function of that name reads the word",
            3: "neither that row's body nor anything it calls reads the word",
        }
        pairs, asked, unreadable = _clause_words()
        for ref, what, where, why in pairs:
            print(
                f"{where}: c.pre_empt({ref!r}, {what!r}) -- {_WHY[why]}."
                f" The effect lands and the action menu offers the choice,"
                f" and picking it runs nothing. Both halves spell the word"
                f" by hand, so a typo is invisible to the audit: the feat"
                f" has a body, it fires, and an effect is laid. #741."
            )
            faults += 1
        print(f"  pre_empt/instead_of: {asked} registration(s) paired"
              + (f", {unreadable} not statically readable (the ref or the"
                 f" word is an expression, so this says nothing about them)"
                 if unreadable else ""))
    # **The advice is per fault, not one line for both.** The census answers
    # two opposite questions and the fixes are opposite too: an unused entry
    # should be dropped, and a label a zone really lays must **not** be --
    # dropping that one deletes the ground. This file's own note records that
    # the fault *text* is what made an earlier version dangerous, because it
    # invited an agent who trusts its tooling to delete live entries. #650.
    for label, why in _dead_terrain_labels():
        advice = (
            "Relabel the zone with a sort of going and let the creature waive"
            " that sort from its own side -- the ground says what it is, the"
            " creature says what it ignores. Do NOT add the word to"
            " `DIFFICULT_LABELS` to silence this: a condition is not a"
            " terrain. #650."
            if "laid by a zone" in why else
            "A closed vocabulary whose entries nobody uses stops being a"
            " check -- drop it, or write the row that needs it. #598."
        )
        print(f"DIFFICULT_LABELS: {label!r} {why}. {advice}")
        faults += 1

    for ref, host, why in _lends_nobody_asks_for():
        print(
            f"{ref}: lends an augment to {host!r} but {why}"
            f" -- the feat has a body and audits as firing, the power still"
            f" works, and nothing counts the gap. That was f3170's state."
        )
        faults += 1

    for where, names, at in _gates_on_nothing():
        print(
            f"{where}:{at}: compares against {names!r}, which no row"
            f" declares. The comparison is False for every event it ever"
            f" sees, so whatever rides on it is silently dead. Either the"
            f" ref is a second id for a row this tree declares under"
            f" another one, or the row owes a marker naming it."
        )
        faults += 1

    for where, ref, at, why in _dead_ref_handoffs():
        print(
            f"{where}:{at}: hands {ref!r} to {why}, and no row declares"
            f" that ref. Either it is a second id for a row this tree"
            f" declares under another one -- which is what `#1043` retired"
            f" -- or the row owes a marker naming it. A comparison would"
            f" have been caught by the walk above; a hand-off was not."
        )
        faults += 1

    for ref, pred, event, has in _dead_triggers():
        print(
            f"{ref}: `{pred}` reads a field {event} does not have"
            f" -- it will never be true. {event} has {has}."
        )
        faults += 1

    if faults:
        print(f"\n{faults} structural fault(s).")
        return 1
    return done.returncode


#: Which context a `c.bonus` call's gate will actually be handed,
#: decided by what it modifies.
#:
#: **The union is too forgiving and that is a real hole**, found by a
#: content agent who wrote `ctx["keywords"]` into an *attack* gate and
#: watched it pass. Keywords reach a saving throw and nothing else; an
#: attack gate reading one is as silently false as the six rows this
#: check was built for. So the key set is narrowed by the `what`.
#:
#: Anything not listed -- `speed`, `crit_range`, a `skill:` key, the
#: internal `Mods` stores -- falls back to the union, because those are
#: asked from places that build no context worth the name and a false
#: alarm there would be worse than the miss.
_CONTEXT_OF = {
    "attack": "attack",
    "damage": "damage",
    "save": "save",
    # **The third context, which had no entry and so fell to the wide
    # union.** `query.has_combat_advantage` builds `ca_ctx` -- four keys
    # against the attack context's 35 -- and reads six modifier keys with
    # it. A gate laid on one of those and reading `as_`, `branch`,
    # `weapon` or any of the other thirty-one was **legal, lint-clean and
    # permanently False**, which is this engine's documented signature
    # failure. `#1245`.
    #
    # Six, where that issue says four: it lists `no_advantage`,
    # `grants_ca_to`, `gains_ca_when` and `unflankable`, and
    # `no_ca_gained` and `climbs_steadily` are read with the same dict.
    # Counted off `total("<key>", ca_ctx)` in `query.py` rather than from
    # the issue.
    "no_advantage": "advantage",
    "no_ca_gained": "advantage",
    "climbs_steadily": "advantage",
    "grants_ca_to": "advantage",
    "gains_ca_when": "advantage",
    "unflankable": "advantage",
}

#: Verbs whose context is named by the **call** rather than by a `what`
#: string in the first argument.
#:
#: `c.resist(10, DamageType.FIRE, when=...)` leads with an amount, so the
#: `what`-keyed lookup above reads `""` and falls back to the wide union --
#: where `ranged` is present, so a resist gate reading it passed. It was
#: *not* present in the context the gate actually got (#380), which is the
#: exact miss this check exists to prevent, happening to the check itself.
_GATE_CONTEXT = {
    "resist": "resist",
    # **Added in the same commit as the verbs.** #747 gave
    # `c.insubstantial` and `c.no_miss_damage` a `when=`, and a verb with
    # a gate that is not listed here is outside this check entirely -- the
    # gate falls back to the wide union, where a key the real context does
    # not carry reads as present. That is the #380 miss this dict exists
    # to prevent, and a new gated verb is exactly when it recurs.
    #
    # Both are read against the damage context: `takes_half` is handed
    # `dmg_ctx` by `resolve`, and the no-miss-damage lookup is one `_mods`
    # call further down the same function.
    "insubstantial": "damage",
    "no_miss_damage": "damage",
}


@cache
def _ctx_forwarders() -> frozenset[str]:
    """Engine functions that take a `ctx` and hand it to `Mods.total`.

    **The derivation below could not see a context built at a call site
    and threaded through a helper**, and that is a whole class of key,
    not a stray one. `dsl._stretched(world, actor, kind, {"power": ...,
    "kind": ...})` is the case: the literal is written at the two call
    sites in `dsl.py`, and `_stretched` forwards it as `mods.total("reach",
    ctx)` -- a `Name`, carrying no keys a walk can read. So `kind` was
    absent from the union, and the check called two **correct** sites
    faults: `c.as_ranged`, which gates a `"reach"` bonus on exactly the
    key `_stretched` supplies, and a content row doing the same.

    Found by an authoring agent, which dropped the gate from its own row
    to get past the check -- the gate was dead there for an unrelated
    reason, so nothing was lost, but that is the shape of damage a false
    alarm does. A checker that cries wolf gets routed around.

    Still derived, which is the point: name a forwarder's parameter `ctx`
    and pass it to `total`, and its call sites are harvested from the next
    run. Only the forwarders are discovered here; the literals come from
    the call-site walk, so `which`'s file narrowing still applies and
    these keys reach the wide union only.
    """
    out: set[str] = set()
    for path in (ROOT / "src/combat_engine/engine").glob("*.py"):
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            if not any(a.arg == "ctx" for a in fn.args.args):
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "id", None) or getattr(
                    node.func, "attr", None
                )
                if name not in ("_mods", "total"):
                    continue
                if any(
                    isinstance(a, ast.Name) and a.id == "ctx" for a in node.args
                ):
                    out.add(fn.name)
    return frozenset(out)


def _context_keys(which: str = "") -> frozenset[str]:
    """Every key a modifier context carries, read off the engine.

    **Derived, not listed.** The first version of this was a hand-kept
    set and it was stale within the hour: it missed `how` from
    `movement`'s forced-movement resist and `source` from
    `resolve`'s, and reported sixteen correct rows as faults. A
    checker that cries wolf is worse than no checker, and a list
    somebody has to remember to update is a checker that will.

    So: every dict literal handed to `_mods(...)`, `.total(...)` or a
    `_ctx_forwarders()` helper anywhere in `engine/`, unioned. Add a key
    at any of those sites and this sees it on the next run.

    **A named context is narrowed by the file AND by the variable name,
    and the first pass is only narrowed by the file.** An *inline* literal
    -- `total("familiar_past_death", {"owner": eid})` -- is counted toward
    whichever named context shares its file, so the `"advantage"` set is
    the four `ca_ctx` keys plus `owner`, which is `query.py:807` and
    belongs to no context a `when=` gate ever sees. Five against the
    attack context's 35, so it closes almost all of the hazard `#1245` is
    about and leaves one key of slack. Said rather than fixed because
    narrowing the first pass by enclosing function would also move the
    `"save"` set, which is 21 keys and partly built from inline literals
    -- a change with its own measurement to take, and not this one.
    """
    #: Where each named context is built, so `which` can narrow to one.
    homes = {
        "attack": ("resolve.py",),
        "damage": ("resolve.py",),
        # The damage one and what `resist_ctx` adds to it.
        "resist": ("resolve.py",),
        "save": ("cast.py", "durations.py"),
        # `query.has_combat_advantage`'s `ca_ctx`. `#1245`.
        "advantage": ("query.py",),
    }
    files = homes.get(which) or ()
    keys: set[str] = set()
    for path in (ROOT / "src/combat_engine/engine").glob("*.py"):
        if files and path.name not in files:
            continue
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            # A forwarder's literal counts toward the **wide** union only.
            # Not a shortcut -- `resolve.py:645` builds
            # `{**ctx, "power": ..., "kind": "ranged"}` and hands it to
            # `_stretched`, which spends it on `total("range", ctx)`. That is
            # a *distance* key, and `_CONTEXT_OF` sends every distance gate
            # to the wide union already. Counting it as attack context would
            # mean an `attack`-key gate reading `ctx["range_kind"]` passes while
            # still being silently false, which is the hole this check's own
            # docstring was narrowed to close.
            forwarded = not which and name in _ctx_forwarders()
            if name not in ("_mods", "total") and not forwarded:
                continue
            for arg in node.args:
                # Either the literal itself or a name bound to one; the
                # bound case is picked up by the sweep over every dict
                # assigned to something called `*ctx` below.
                if isinstance(arg, ast.Dict):
                    keys |= {
                        k.value for k in arg.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)
                    }
        for node in ast.walk(tree):
            # **An annotated assignment is the same statement and was
            # invisible.** This read `ast.Assign` alone, so
            # `ctx: dict[str, object] = {...}` -- which is how
            # `skills.modifier` builds its context -- contributed nothing,
            # and `purpose` was the only key unique to it. A `when=` gate
            # reading `ctx["purpose"]` was therefore reported as a fault on
            # a gate that measurably works, which is the "cries wolf"
            # failure this function's own docstring is about. `AnnAssign`
            # carries one `target`, not `targets`, which is why a `getattr`
            # on the plural silently skipped it rather than raising.
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            if not isinstance(node.value, ast.Dict):
                continue
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target])
            named = any(
                getattr(t, "id", "").endswith("ctx") for t in targets
            )
            if not named:
                continue
            target = next(
                (getattr(t, "id", "") for t in targets), ""
            )
            # `dmg_ctx` is the damage one and `ctx` in `resolve` is the
            # attack one; narrowing by name is what lets a `when=` on a
            # damage bonus be checked against the smaller set.
            if which == "damage" and target != "dmg_ctx":
                continue
            if which == "resist" and target not in ("dmg_ctx", "resist_ctx"):
                continue
            if which == "attack" and target == "dmg_ctx":
                continue
            # `query.py` builds several contexts and only one of them is
            # the advantage one, so this narrows by name as the two above
            # do. Without it the "advantage" set would be every dict in
            # the file, which is the wide union wearing a narrow label --
            # worse than no entry, because it reads as a check.
            if which == "advantage" and target != "ca_ctx":
                continue
            keys |= {
                k.value for k in node.value.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
    return frozenset(keys)


@cache
def _subjectless_verbs() -> frozenset[str]:
    """`Cast` verbs whose `on=` defaults to the target and never to the caster.

    **Derived off `Cast`, for the reason `_context_keys` is**: a hand-kept
    list of 92 method names would be stale within a week.

    Three tests, and the second two are what make the set mean something:

    * `on: int | None = None` -- there is a subject to default;
    * the body resolves it with `self._who(on)`, which is
      `self.target if on is None else on`. Verbs that write
      `on or self.me` are **excluded** -- `c.aura` and `c.watch` are the
      common ones, and counting them put the first measurement of this at
      888 sites instead of 162;
    * and no `or self.me` / `if on is not None else self.me` fallback after
      it. `c.end_effect`, `c.save` and `c.regeneration` all have one, so a
      bare call there is correct and must not be flagged.
    """
    import inspect

    from combat_engine.engine.cast import Cast

    def _code(src: str) -> str:
        """The verb's source with its docstring taken out.

        **All three tests below read source, so prose counted as code.**
        `c.doses` explains the very trap this check exists to catch and
        quotes `self._who(on)` while doing it -- so the explanation made
        the check flag a verb that defaults to the caster, and
        `lint.py` reported a structural fault on a correct row.

        Measured before changing it: of the **142** verbs whose source
        matches, exactly **1** matches only inside a docstring, so this
        unflags that one and reclassifies nothing else. The narrowness is
        the point -- a check that reads prose is wrong in whichever
        direction the prose happens to run, and the next docstring to
        mention `_who` would have cost the same hour.

        Regex rather than `ast`, because the only thing that needs
        removing is the leading triple-quoted string of a method and
        nothing in `Cast` puts one anywhere else.
        """
        return re.sub(r'"""(?:.|\n)*?"""', "", src)

    out: set[str] = set()
    for name in dir(Cast):
        if name.startswith("__"):
            continue
        fn = getattr(Cast, name, None)
        if not callable(fn):
            continue
        try:
            sig = inspect.signature(fn)
            src = inspect.getsource(fn)
        except (TypeError, ValueError, OSError):
            continue
        p = sig.parameters.get("on")
        if p is None or p.default is not None:
            continue
        body = _code(src)
        if not re.search(r"self\._who\(\s*on\s*\)", body):
            continue
        if re.search(r"_who\(\s*on\s*\)\s*or\s+self\.me", body):
            continue
        if re.search(
            r"_who\(\s*on\s*\)\s*if\s+on\s+is\s+not\s+None\s+else\s+self\.me",
            body,
        ):
            continue
        out.add(name)

    # **One hop, because a quarter of this family does not resolve `on` at
    # all -- it hands it to a verb that does.** `c.insubstantial` is
    # `self.condition(..., on=on)`; so are `c.dazed`, `c.prone`,
    # `c.stunned`, `c.slowed`, `c.weakened`, `c.immobilized`, `c.blinded`,
    # `c.unconscious` and `c.cannot_shift`, and another twenty go through
    # `c.bonus` the same way. The three tests above all read the verb's own
    # source, so every one of them was invisible: 92 verbs where there are
    # 122, and the missing 30 are the whole condition family.
    #
    # Found by writing `c.insubstantial(until=When.SONT)` for a card that
    # says "you gain insubstantial" and watching nothing happen. That is a
    # fault this check exists to catch and it was not even a candidate.
    #
    # Derived, not listed, for the same reason the set above is: `on=on`
    # forwarded to a method already proved target-defaulting inherits the
    # proof exactly. A second hop would need the same argument again and no
    # verb in the tree takes one, so the walk stops here rather than
    # recursing into a shape that does not exist.
    for name in dir(Cast):
        if name.startswith("__") or name in out:
            continue
        fn = getattr(Cast, name, None)
        if not callable(fn):
            continue
        try:
            sig = inspect.signature(fn)
            src = inspect.getsource(fn)
        except (TypeError, ValueError, OSError):
            continue
        p = sig.parameters.get("on")
        if p is None or p.default is not None:
            continue
        if any(hop in out for hop in re.findall(FORWARDS, _code(src))):
            out.add(name)
    return frozenset(out)


#: A `Cast` verb handing its own `on=` straight to another one, for
#: `_subjectless_verbs`' second pass. `on=on` and not `on=something_else`:
#: a verb that computes a subject and passes *that* has made the decision
#: the check is looking for.
FORWARDS = re.compile(r"self\.(\w+)\([^)]*\bon=on\b")


def _subjectless_calls() -> list[tuple[str, str, str]]:
    """A row declaring `target=NO_TARGET` acting on its own absent target.

    **`on=` defaults to `c.target`, not `c.me`**, which `content/CLAUDE.md`
    already calls "the commonest single mistake here". What it could not say
    is when the mistake is *provable*: usually `c.target` is set and reading
    the card is the only way to know which creature the sentence means. A
    row whose header declares `target=NO_TARGET` has no target at all, so a
    bare call there is dead by construction and needs no card to judge.

    Nine sites in eight rows when this was written, and every one was a real
    fault:

    * seven monster traits printing "while **this creature** is bloodied"
      -- `c.bloodied()` with no subject returns False for ever, so the
      bonus, the shift, the Requirement and the doubled aura damage were
      all permanently off. None carried a marker.
    * `p10191b` read "your implement's enhancement bonus" as `c.held()`,
      which asks what the *target* is holding. It always came to the
      printed 5 -- and the docstring had rationalised that as "everything
      chargen deals is plain", which is true and is not why.

    That last one is the case for this being static rather than left to the
    audit: the row fires, does something, and audits green. Only the
    *subject* is wrong, and nothing at runtime can tell that from a card
    that really does mean nobody.
    """
    verbs = _subjectless_verbs()
    out: list[tuple[str, str, str]] = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            ref = ""
            no_target = False
            for dec in fn.decorator_list:
                if not isinstance(dec, ast.Call):
                    continue
                for kw in dec.keywords:
                    if kw.arg == "target" and isinstance(kw.value, ast.Name):
                        no_target = kw.value.id == "NO_TARGET"
                if dec.args and isinstance(dec.args[0], ast.Constant):
                    ref = str(dec.args[0].value)
            if not no_target or not ref:
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if not isinstance(f, ast.Attribute) or f.attr not in verbs:
                    continue
                if not (isinstance(f.value, ast.Name) and f.value.id == "c"):
                    continue
                # `on=` is the author saying who, which is all this check
                # wants.
                #
                # **And `onto=` says it too**, which this missed. Three
                # verbs take one: `c.bonus`/`c.penalty` hang a modifier on
                # a standing hold, `c.ongoing` hangs a burn on one, and
                # `c.give(onto=)` hangs a one-shot on a **thing** -- and
                # none of the three goes through `Cast._who` at all, so
                # `self.target` being empty cannot reach them. Reported
                # `m5333a0` for a `c.give(onto=hung)` that names its
                # subject more precisely than `on=` could. `#1642`.
                if any(k.arg in ("on", "onto") for k in node.keywords):
                    continue
                # `c.grant_action("move_zone", zone=)` is laid on the zone, and on nobody.
                if f.attr == "grant_action" and any(k.arg == "zone" for k in node.keywords):
                    continue
                # **A positional argument is only a subject where `on` can
                # actually be passed as one, and for 107 of these 122 verbs
                # it cannot** -- `on` is keyword-only, so the first
                # positional is an amount, a key, a damage type or a
                # condition. Skipping every call with any positional hid 35
                # further sites, including `c.resist_forced(N)` in 19
                # separate monster traits and `c.vulnerable(5, RADIANT)`
                # standing two lines from a bare `c.insubstantial` this
                # check already reported.
                #
                # The 15 verbs that *do* take it positionally are the
                # readers -- `c.bloodied(foe)`, `c.size_of(ally)` -- where
                # the first argument genuinely is the creature, and there
                # the old skip was right. Decided off the signature rather
                # than a list, so a verb that changes shape is reclassified
                # by the check instead of by somebody remembering.
                if node.args and f.attr not in _KEYWORD_ONLY_SUBJECT:
                    continue
                out.append((f"{path}:{node.lineno}", ref, f.attr))
    return out


#: The verbs that make somebody swing and land the blow on `on=`.
#:
#: **Named, and a signature heuristic was tried first and measured
#: wrong.** The shape looks derivable -- a `who=` beside a keyword-only
#: `on=` -- and reading it off `Cast` gives eleven verbs and **26** hits,
#: nearly all of them `c.use_power` and `c.cast_from`. Those are not
#: swings lent: on a `SELF` row a bare `c.use_power(x)` targets the
#: bearer, which for a self-power is exactly right. So the heuristic was
#: 26 false positives dressed as a finding.
#:
#: What is never right is an **attack** landing on the bearer, and only
#: these two land one through `on=`. `c.charge_at` takes no `on=` at all
#: and so cannot have the fault.
_LENDS_A_SWING = frozenset({"basic", "grant_attack"})


def _swings_at_its_own_bearer() -> list[tuple[str, str, str]]:
    """A `target=SELF` row lending a swing with no `on=`.

    **Narrower than `_subjectless_calls`, and it has to be.** That check
    takes `target=NO_TARGET`, where a bare call is dead by construction
    and needs no card to judge. On a `SELF` row `c.target` **is** set --
    to the row's own bearer -- so a bare call is usually *correct*: a
    self-buff means the bearer, which is the whole point of the header.

    What is never correct is lending a swing. `c.basic`'s `on=` is who
    gets **hit**, so on a `SELF` row `c.basic()` with no `on=` is the
    bearer attacking the bearer. `content/CLAUDE.md` states the trap --
    *"naming the attacker does not name the victim"* -- and records ten
    rows that lent a swing with no `on=`; this is the provable half of it.

    `i2122p1` is the case that prompted the check, measured on its own
    board:

        before   AttackDeclared(attacker=1, target=1, power='mba')
                 wearer hit points 54 -> -15
        after    AttackDeclared(attacker=1, target=2, power='mba')

    **And nothing caught it for a reason worth keeping.** `audit.py` read
    that row `UNUSED` -- its Requirement is two hits from two hands under
    one power and `_provoke` swings once -- so its body had never been
    executed by any instrument. A row the audit cannot pose is a row only
    a static check can speak about. #1404.
    """
    verbs = _LENDS_A_SWING
    out: list[tuple[str, str, str]] = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            ref = ""
            is_self = False
            for dec in fn.decorator_list:
                if not isinstance(dec, ast.Call):
                    continue
                for kw in dec.keywords:
                    if kw.arg == "target" and isinstance(kw.value, ast.Name):
                        is_self = kw.value.id == "SELF"
                if dec.args and isinstance(dec.args[0], ast.Constant):
                    ref = str(dec.args[0].value)
            if not is_self or not ref:
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if not isinstance(f, ast.Attribute) or f.attr not in verbs:
                    continue
                if not (isinstance(f.value, ast.Name) and f.value.id == "c"):
                    continue
                if any(k.arg == "on" for k in node.keywords):
                    continue
                out.append((f"{path}:{node.lineno}", ref, f.attr))
    return out


def _keyword_only_subject() -> frozenset[str]:
    """Of `_subjectless_verbs`, those whose `on` is **keyword-only**.

    For these a positional argument can never be the subject, so a call
    carrying one is still subjectless. See `_subjectless_calls`.
    """
    import inspect

    from combat_engine.engine.cast import Cast

    out = set()
    for name in _subjectless_verbs():
        try:
            p = inspect.signature(getattr(Cast, name)).parameters.get("on")
        except (TypeError, ValueError):
            continue
        if p is not None and p.kind is inspect.Parameter.KEYWORD_ONLY:
            out.add(name)
    return frozenset(out)


#: Computed once; `_subjectless_calls` asks it per call site.
_KEYWORD_ONLY_SUBJECT = _keyword_only_subject()


def _unknown_context_keys() -> list[tuple[str, str, str]]:
    """`ctx[...]` reads inside a gate for a key no context carries.

    **Six bugs in one wave were this shape.** `ctx.get("cover")` on a
    cover waiver, `ctx.get("against")` on a save narrowed to two
    conditions, `ctx.get("keywords")` before the save context carried
    any -- each a row that read as finished, passed the audit, and did
    nothing in every fight it was ever in. A `.get` default is what
    hides it: the gate is not wrong, it is absent.
    """
    import difflib

    wide = _context_keys()
    narrow = {k: _context_keys(v) for k, v in _CONTEXT_OF.items()}
    out = []
    for path in _asked_for_package():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        # **Every `def` in the file, by name, so a gate written as a
        # NAMED helper can be followed.** `#1245`'s remaining half: this
        # pass walks the `ctx` reads *inside* the call, so
        # `when=lambda ctx: ...` is covered and `when=_my_gate` has
        # nothing inside the call to find. That is the shape that hid
        # `p11750` for as long as it looked finished.
        #
        # Collected at **any** depth, not module level, because the
        # commonest spelling is a `def` inside the row's own body closing
        # over `c` -- which is outside the call node and inside the
        # function containing it.
        #
        # **Only a name defined ONCE in the file is followed**, and the
        # first draft followed every `def` of that name on the reasoning
        # that "every one is a gate, so walking all of them is safe". It
        # is the opposite of safe: `gate` is the commonest local name
        # here, so one row's helper was attached to every *other* call in
        # the file that named a gate `gate` -- and those calls have their
        # own, narrower key sets. Measured: 21 reports, 12 distinct
        # sites, and the one checked by hand was a `bonus("attack")`
        # whose gate reads `ctx["attacker"]`, which the attack context
        # carries. A false positive, from a helper body borrowed across
        # rows.
        #
        # Resolving a name to its enclosing row would be the complete
        # answer; a name that is unique in the file needs no scope
        # analysis to be unambiguous, and that is what this does.
        by_name: dict[str, list[ast.AST]] = {}
        for found in ast.walk(tree):
            if isinstance(found, (ast.FunctionDef, ast.AsyncFunctionDef)):
                by_name.setdefault(found.name, []).append(found)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            called = getattr(node.func, "attr", None)
            if called not in ("bonus", "penalty", *_GATE_CONTEXT):
                continue
            what = (
                node.args[0].value
                if node.args and isinstance(node.args[0], ast.Constant)
                else ""
            )
            if called in _GATE_CONTEXT:
                known = _context_keys(_GATE_CONTEXT[called])
            else:
                known = narrow.get(what) or wide
            # The call itself, plus the body of any gate it names.
            reach: list[ast.AST] = [node]
            for kw in node.keywords:
                if (kw.arg
                        and kw.arg.endswith("when")
                        and isinstance(kw.value, ast.Name)):
                    named = by_name.get(kw.value.id, ())
                    if len(named) == 1:
                        reach.extend(named)
            for inner in [n for part in reach for n in ast.walk(part)]:
                key = None
                if (isinstance(inner, ast.Call)
                        and getattr(inner.func, "attr", None) == "get"
                        and getattr(getattr(inner.func, "value", None),
                                    "id", "") == "ctx"
                        and inner.args
                        and isinstance(inner.args[0], ast.Constant)):
                    key = inner.args[0].value
                elif (isinstance(inner, ast.Subscript)
                        and getattr(inner.value, "id", "") == "ctx"
                        and isinstance(inner.slice, ast.Constant)):
                    key = inner.slice.value
                if not isinstance(key, str) or key in known:
                    continue
                if key.startswith("skill:"):
                    continue
                near = difflib.get_close_matches(key, known, 1, 0.6)
                rel = path.relative_to(ROOT)
                out.append(
                    (f"{rel}:{getattr(inner, 'lineno', 0)}", key,
                     near[0] if near else "")
                )
            continue
            # `skill:<name>` is a modifier key asked for by name, not a
            # context key.
    return out


#: Modifier keys that look like a bonus and are read by nothing.
#:
#: `initiative` is the whole list so far and it cost seven rows across
#: four files. `Initiative.bonus` is summed before the d20 and `Mods` is
#: never consulted, so `c.bonus("initiative", 2)` sits in the table and
#: no roll ever sees it -- while reading exactly like every other bonus
#: in the corpus. `c.initiative` is the verb, and it moves the creature
#: in the order after the roll, which is the only thing a trait armed
#: after the opening rolls can do.
#:
#: A key belongs here when the engine has a *verb* for the thing and no
#: reader for the modifier. A key nothing implements at all is a gap and
#: belongs in a `todo=`, not here.
#: **And every bare skill name.** `skills.check` reads
#: `f"skill:{name}"` plus the blanket `"skill"`; the *ability* reader two
#: functions down reads `f"ability:{x}"` plus `"ability_check"`. So a bare
#: `c.bonus("perception", 2)` lays a key **neither** consults, while
#: reading exactly like the 37 rows that spell `skill:perception`
#: correctly.
#:
#: Four rows did it -- two on perception, one on stealth, one more on
#: perception -- and the clearest evidence it was a slip rather than a
#: convention is `m1828a5`, whose own marker reads
#: `narrative=("skill:perception",)` while its body laid the bare key. The
#: row named the right form and used the wrong one.
#:
#: Derived from `skills.SKILLS` rather than listed, so a skill added to the
#: engine cannot arrive with a hole beside it. The *rule* stays
#: hand-stated, which is what the note above asks for: the engine has a
#: verb for this (the prefixed key) and no reader for the bare form.
def _bare_skill_keys() -> dict[str, str]:
    from combat_engine.engine.skills import SKILLS

    return {
        name: f'c.bonus("skill:{name}", …) -- the bare key is read by nothing'
        for name in SKILLS
    }


#: **Hand-kept, and a static census cannot replace it.** `engine/CLAUDE.md`
#: calls a modifier nothing consults "the commonest bug in this component's
#: history", so a measured list looks like the obvious upgrade over this
#: dictionary. It was tried twice and both attempts were invalid, for two
#: different reasons worth writing down so nobody walks it a third time:
#:
#: * **Matching the read site.** A census pairing `c.bonus("<key>")` against
#:   `mods.total("<key>")` reported `'attack'` (406 files) and `'damage'`
#:   (304) as unread, which is absurd on its face. The engine reads through
#:   helpers -- `escape._mods`, `resolve`'s `defence()` and `speed()` -- so
#:   the call shape is not the reader.
#: * **Matching the key at all.** Loosening it to "the key appears somewhere
#:   outside `content/`" then reported every `skill:<name>` as unread, and
#:   those are read: `skills.modifier` builds the key as `f"skill:{skill}"`,
#:   so the literal never appears anywhere.
#:
#: The honest instrument is a runtime one -- lay each key on a creature and
#: see whether any read path moves -- which is real work and not a grep. So
#: this stays a list of rules somebody established by reading, and the two
#: dead ends above are recorded rather than the measurement.
UNREAD_MODIFIER_KEYS = {
    "initiative": "c.initiative(amount, on=)",
    **_bare_skill_keys(),
}


def _weapon_vocabulary() -> tuple[frozenset[str], frozenset[str]]:
    """Every weapon ref and group a call may name, and where they come from.

    **Two sources, and a database-only check would refuse live calls.**
    `game.db` holds 117 weapons; `chargen.IMPLEMENTS` mints the ones no page
    prints -- `w:rod`, `w:ki-focus` -- and a row may legitimately name one.
    So both, unioned.

    Read here rather than enforced in `cast.py`, and the reason is the seam:
    the vocabulary lives in `chargen`, `chargen` imports `engine`, so a
    runtime guard in `Cast` would have to reach across a cycle. A static
    walk over `content/` catches the measured case -- a **literal** ref
    nobody carries -- and `scripts/` may import anything. The cost is the
    three computed `ref=own.ref` call sites, which this cannot see and
    which are a real weapon by construction. #664.
    """
    import json
    import sys

    sys.path.insert(0, str(ROOT / "src"))
    from combat_engine import chargen
    from combat_engine.db import game

    refs: set[str] = set(chargen.PRINTED) | set(chargen.IMPLEMENTS)
    groups: set[str] = {
        getattr(w, "group", "") for w in
        (*chargen.PRINTED.values(), *chargen.IMPLEMENTS.values())
    } - {""}
    with game() as db:
        for row in db.execute("SELECT ref, grp FROM weapon").fetchall():
            refs.add(row["ref"])
            if row["grp"]:
                groups.add(str(row["grp"]).lower())
    del json
    return frozenset(refs), frozenset(groups)


#: The three verbs that take a weapon `ref=`/`group=`. Checked against the
#: signatures rather than guessed: `c.counts_as(satisfies, holding=)` takes
#: weapon *words*, `c.destroy(weapon=)` takes a `Weapon` object, and
#: `c.silvered`/`c.reload` are not `Cast` methods at all -- all four were in
#: this check's first draft and all four would have been refused live calls.
_WEAPON_VERBS = ("weapon_range", "gains_property", "weapon_dice")


def _dead_weapon_refs() -> list[tuple[str, str, str]]:
    """A `ref=`/`group=` naming a weapon nothing in the tables carries.

    The same failure `c.ignores_difficult(kind=)` had before #598 put a
    raise on it: all three verbs walk `Gear.weapons` for a match and
    **return 0** when there is none, so a misspelling is a clause that
    never fires on a row that reads as finished. #598's guard found 29 of
    them on its first run.

    Measured before building this: one dead ref across the whole tree --
    `"w:unarmed"` in `f2400`, `f3784` and `f3785`, where the fist is
    `w3678` and two other rows already name it correctly. Zero dead groups.
    So this is a guard against the next one rather than a fix for a
    backlog, which is the honest reason it is cheap.
    """
    refs, groups = _weapon_vocabulary()
    out: list[tuple[str, str, str]] = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if not isinstance(fn, ast.Attribute) or fn.attr not in _WEAPON_VERBS:
                continue
            for kw in node.keywords:
                if kw.arg not in ("ref", "group"):
                    continue
                if not isinstance(kw.value, ast.Constant):
                    continue          # computed -- checked at call time
                name = str(kw.value.value)
                known = refs if kw.arg == "ref" else groups
                if name and name not in known:
                    rel = path.relative_to(ROOT)
                    out.append((f"{rel}:{node.lineno}", kw.arg, name))
    return out


def _unread_modifiers() -> list[tuple[str, str]]:
    """`c.bonus` calls whose key no part of the engine reads."""
    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "attr", None) not in ("bonus", "penalty"):
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant):
                continue
            # **Narrowed, not coerced.** `ast.Constant.value` is
            # `str | bytes | complex | None`, so the declared `str` in
            # this function's return type was a claim the code did not
            # make. `str(value)` would have invented a key for
            # `c.bonus(2, ...)`; skipping a non-string one is the honest
            # reading, and no caller passes anything else. `#1278`.
            key = node.args[0].value
            if isinstance(key, str) and key in UNREAD_MODIFIER_KEYS:
                rel = path.relative_to(ROOT)
                out.append((f"{rel}:{node.lineno}", key))
    return out


def _unhandled_half_on_miss() -> list[tuple[str, str]]:
    """Rows declaring `half_on_miss=True` whose body never deals the half.

    The flag is **declared data and nothing more**: `Damage.half_on_miss`
    is read by `scripts/cards.py` and by no line of the engine, and the
    page's Miss sentence comes from the printed prose, not from here. So
    a row that sets it and writes a bare `if c.strike(): c.hit()` drops
    its printed Miss line in play while looking finished -- six did, all
    in one file, found only because a wave's agent read the engine.

    Wiring the flag into `resolve` instead is not available: 123 of the
    129 declarations already carry the branch and would double-apply.
    """
    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for start, _end, ref, node in _rows(tree):
            declared = any(
                isinstance(n, ast.Call)
                and getattr(n.func, "id", getattr(n.func, "attr", "")) == "Damage"
                and any(
                    k.arg == "half_on_miss"
                    and isinstance(k.value, ast.Constant)
                    and k.value.value is True
                    for k in n.keywords
                )
                for d in node.decorator_list
                for n in ast.walk(d)
            )
            if not declared or _deals_half(node, _module_defs(tree)):
                continue
            out.append((f"{path.relative_to(ROOT)}:{start}", ref))
    return out


def _dropped_but_empty() -> list[tuple[str, str]]:
    """Rows marked `dropped=` whose body does nothing at all.

    The three markers draw one distinction and this is it: `dropped=` means the
    row **plays** with one named clause missing, `todo=` means nothing works and
    the row is refused in play. A body that is a docstring and nothing else
    cannot play, so `dropped=` is the wrong word -- and it is not cosmetic.
    `audit.py` fires a `dropped=` row and counts it inside the headline `ok`,
    so seven rows were being reported as working while doing nothing, and each
    showed up as an unexplained SILENT instead of as the refusal it was.

    Seven across the tree when this was written -- five from one week of the
    monster sweep and two older -- which is the rate a hand-applied distinction
    drifts at. One of the seven also carried `out_of_combat=True` beside its
    marker, a pair that claims the row is both finished-and-inert and missing a
    clause; `dsl.use` refuses `out_of_combat` with `todo` outright, so converting
    it surfaced the contradiction.
    """
    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for start, _end, ref, node in _rows(tree):
            dec = " ".join(ast.unparse(d) for d in node.decorator_list)
            if "dropped=" not in dec:
                continue
            # **`implemented_in=` is the one case where an empty body is
            # correct**, and this check reported `f3435` for it. That
            # keyword is `#550`'s convention: a feat naming one power has
            # its clause written into *that power* and stays declared as a
            # pointer, so its own body is meant to do nothing and
            # `audit.py` buckets it separately -- `1 written into another
            # row, not fired`. It can still be `dropped=`, because the
            # row genuinely plays through the power it points at while a
            # second clause is missing, which is exactly `f3435`: written
            # for `p10319`, waiting on a ruling for `p1163`.
            #
            # So the reasoning above holds for every row whose clause is
            # supposed to be in its own body, and says nothing about one
            # whose clause is somewhere else by design. #553, #550.
            if "implemented_in=" in dec:
                continue
            real = [
                n for n in node.body
                if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                        and isinstance(n.value.value, str))
            ]
            if not real or all(isinstance(n, ast.Pass) for n in real):
                out.append((f"{path.relative_to(ROOT)}:{start}", ref))
    return out


def _rolled_purposes() -> frozenset[str]:
    """Every word a skill check in this tree is rolled *for*.

    **Read off the callers, never written down here.** The set grows
    whenever somebody gives a check a purpose -- `#1111` added `swim`,
    `#1115` added `suffocation`, `#971` added `starvation` and `thirst`
    through `run.PURPOSE_OF`, and `run.DANGERS` carries the exposure words.
    A hand-kept copy would go stale exactly when the check below starts
    mattering, which is the moment a new purpose lands.
    """
    import re as _re

    # **`rglob`, not `_under`.** `_under` narrows to the files the run was
    # *asked* about, so it answers 0 for an arbitrary directory -- which is
    # exactly what it did here, leaving `swim` and `suffocation` out of the
    # set and the check below permanently green. A plant is what found it:
    # restoring a row to the state it had this morning did not fire this
    # check, and the exit code was 1 for an unrelated fault.
    found: set[str] = set()
    for path in (
        *(ROOT / "src" / "combat_engine" / "engine").rglob("*.py"),
        *(ROOT / "src" / "combat_engine" / "story").rglob("*.py"),
    ):
        try:
            text = path.read_text()
        except OSError:
            continue
        found |= set(_re.findall(r'purpose="([a-z_ ]+)"', text))
    try:
        from combat_engine.story.run import DANGERS, PURPOSE_OF

        found |= set(PURPOSE_OF.values()) | set(DANGERS)
    except Exception:
        pass
    return frozenset(w for w in found if w)


def _inert_but_rollable() -> list[tuple[str, str, str]]:
    """Rows declared finished-and-inert whose card prints a bonus to a
    check this tree now rolls.

    **The blind spot every other instrument has by construction.** `todo.py`
    reports a row ready the moment its *named symbol* arrives, and
    `written.py` reads the markers -- so a row carrying **no marker at all**,
    an empty body and `out_of_combat=True` is counted **done** by both. It
    claims the row is complete and inert in a fight, and nothing asks
    whether that claim is still true.

    It stops being true when somebody gives a skill check a **purpose**. A
    trait printing *"+5 to Endurance checks to resist starvation, thirst or
    suffocation"* was correctly inert while nothing rolled such a check;
    `#971` and `#1115` made all three rollable and the row went on claiming
    to be finished while laying nothing. Three rows were in that state and
    each was found **by hand**:

        rt:r60-t4   +5 Endurance vs starvation/thirst/suffocation
        i761p1      +5 Athletics to swim
        i3478p1     +5 Endurance vs suffocation

    So the baseline is **0** and a new one is a finding. It is a narrow
    check on purpose: the general question "does this row implement its
    card" is not decidable, and this is the slice where an *expired premise*
    is machine-readable -- the card names a numeric bonus to a skill, and
    the skill is one the tree rolls with a purpose the card's own words
    match.

    **It reads the purposes off the callers** (`_rolled_purposes`), so the
    check widens by itself the next time a purpose is added, which is the
    only moment it can fire.
    """
    import re as _re

    purposes = _rolled_purposes()
    if not purposes:
        return []
    try:
        from combat_engine import db as _db
    except Exception:
        return []
    try:
        con = _db.game()
    except Exception:
        return []
    specs: dict[str, str] = {}
    for table in ("power", "item_block", "item", "feat", "class_feature",
                  "racial_trait"):
        try:
            for ref, spec in con.execute(f"select ref, spec from {table}"):
                if spec:
                    specs.setdefault(ref, " ".join(str(spec).split()))
        except Exception:
            continue

    bonus = _re.compile(r"[+-]\s?\d+\s+(?:\w+\s+){0,2}bonus", _re.I)
    skills = _re.compile(r"\b(athletics|endurance)\b", _re.I)
    # **A word boundary on the LEFT and nothing on the right**, which is
    # the shape this comparison needs and was the one thing it had wrong.
    #
    # The purposes are stems a caller passes -- `fall` -- and a card says
    # *"reduce falling damage"*, so a `\b...\b` match would miss the true
    # positive. Open on the right catches `fall`, `falling` and `falls`.
    #
    # Open on the LEFT caught `snowfall`: `i3358p1` is a weather zone whose
    # card says *"a blizzard becomes a gentle snowfall"*, and it was
    # reported as a row whose Endurance clause had become rollable. One
    # false positive on a check whose stated baseline is 0, which is the
    # kind that gets a real finding ignored beside it.
    words = _re.compile(
        r"\b(?:" + "|".join(_re.escape(w) for w in sorted(purposes)) + ")",
        _re.I)
    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for start, _end, ref, node in _rows(tree):
            dec = " ".join(ast.unparse(d) for d in node.decorator_list)
            if "out_of_combat=True" not in dec:
                continue
            if any(m in dec for m in ("todo=", "dropped=", "narrative=",
                                      "obsolete=", "declined=", "defect=")):
                continue
            real = [
                n for n in node.body
                if not (isinstance(n, ast.Expr)
                        and isinstance(n.value, ast.Constant)
                        and isinstance(n.value.value, str))
            ]
            if real and not all(isinstance(n, ast.Pass) for n in real):
                continue
            spec = specs.get(ref, "")
            if not spec or not bonus.search(spec) or not skills.search(spec):
                continue
            got = words.search(spec)
            if got:
                out.append((f"{path.relative_to(ROOT)}:{start}", ref,
                            got.group(0).lower()))
    return out


def _strike_without_line() -> list[tuple[str, str, str, str]]:
    """Rows whose body swings or lands a blow the header never declared.

    `c.strike()` raises without an `attack=` and `c.hit()` raises without a
    `damage=`, and both say so plainly -- but only *when the row is provoked*.
    That is what makes this worth a static walk instead of leaving it to the
    sweep: two of these sat in the tree through a full `audit.py` run reporting
    **0 raise**, because each needs a trigger the audit board does not arrange.
    `m5407a4` wants a marked adjacent enemy walking away while its own burst is
    unexpended; `m4014a1` likewise. `scorecard.py` plays whole fights, reached
    them, and died -- which is the right instrument finding it far too late and
    one row at a time.

    So the rule is read off the two `raise` sites in `cast.py` rather than
    invented here, including their own escape hatch: the message says *call
    `c.damage(...)`*, so a row that declares the line in its body is fine and
    is not reported. Six rows when this was written.

    A `todo=` row is skipped -- it is refused in play and never reaches either
    call -- and so are `obsolete=`, `declined=` and `defect=`.
    """
    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for start, _end, ref, node in _rows(tree):
            dec = " ".join(ast.unparse(d) for d in node.decorator_list)
            if any(m in dec for m in
                   ("todo=", "obsolete=", "declined=", "defect=")):
                continue
            calls = {
                n.func.attr for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and getattr(n.func.value, "id", "") == "c"
            }
            where = f"{path.relative_to(ROOT)}:{start}"
            if "strike" in calls and "attack=" not in dec and "attack" not in calls:
                out.append((where, ref, "c.strike()", "attack="))
            if "hit" in calls and "damage=" not in dec and "damage" not in calls:
                out.append((where, ref, "c.hit()", "damage="))
    return out


#: Rows whose card really does catch the creature using it, so `EACH_CREATURE`
#: on a close area is right there. Ten cards in the compendium print "include
#: you"; the check would otherwise report each of them forever.
#:
#: **The two terrain rows are here for a reason the other entry is not**, and
#: it is worth stating because it is the general case for this whole family:
#: their areas are *"centered on"* the terrain feature rather than on the
#: creature using it, so the user stands inside its own burst. Each card then
#: prints a clause that only parses if the user can be hit:
#:
#: * `x2_133` -- *"You can drop prone as part of the standard action to avoid
#:   the attack."*
#: * `x2_142` -- *"if the attacking creature is also a target of the attack,
#:   it gains a +5 bonus to Reflex against the attack."*
#:
#: Read off the printed text before waiving, not from the row's author: an
#: entry here is the check's definition being corrected, and the rule against
#: loosening an instrument to make a number look better applies to this list
#: more than to anything else in the file.
#:
#: `x2_156` was offered for this list and is **deliberately absent.** Its area
#: is a plain `close blast 3` from the user, and a close blast never covers the
#: user's own square -- so `EACH_OTHER` and `EACH_CREATURE` pick out the same
#: creatures there and it needs no waiver. The distinction is *centred on the
#: feature* against *cast from the user*, not "is it a terrain row". #1123.
CATCHES_ITSELF = {"p9652", "x2_133", "x2_142"}


#: Every Python file the project owns. **Uses are counted across all of them**
#: whatever was asked for on the command line: a helper defined in one content
#: file is routinely imported by another, so a narrowed scan would report a live
#: function dead. Only the *definitions* checked are narrowed.
def _every_py() -> tuple[Path, ...]:
    out = sorted((ROOT / "src/combat_engine").rglob("*.py"))
    out += sorted((ROOT / "scripts").rglob("*.py"))
    return tuple(out)



#: checker this repo actually runs does not honour. A baseline that may
#: shrink and must not grow, the contract `fixtures/audited.json` and
#: `fixtures/types.json` already use.
DEAD_SUPPRESSIONS = ROOT / "scripts" / "fixtures" / "suppressions.json"

#: What `ty` honours. Anything else in a `# <tool>: ignore` position is
#: decoration.
LIVE_SUPPRESSION = "# ty: ignore"


def _dead_suppressions() -> dict[str, int]:
    """Files carrying a suppression that suppresses nothing, and how many.

    **`mypy` is not configured in this repo** -- nothing in `pyproject.toml`
    or `setup.cfg` mentions it, and `types.py` runs `uvx ty check`. So a
    `# type: ignore[...]` comment is inert, and 57 of them were sitting in
    the tree claiming otherwise.

    Proved rather than assumed: `engine/skills.py:316` writes an attached
    attribute and I marked it `# type: ignore[attr-defined]`, copying
    `content/powers/druid/forms.py:89`'s identical `check.beast_form = True`.
    The diagnostic did not move. `# ty: ignore[missing-attribute]` on the
    same line reports clean.

    **The cost is not the count, it is that the site reads as handled.** The
    next author to hit an attached attribute copies the nearest precedent
    and gets a comment documenting an intention while the error stays in the
    file's total -- which is how `drivers.py` reached 34 above its baseline
    with nobody deciding to let it. #882, #883.

    A baseline rather than a flat refusal, because 57 standing sites would
    make this a check that cannot pass, and `scripts/CLAUDE.md` records what
    that costs. It may shrink and must not grow, so the 57 get converted
    when their files are next read and no new one can arrive.

    **Real comment tokens, not matching lines.** A line scan counted this
    file at **9**, every one of them a mention of the string inside the
    docstring you are reading and in the constant that detects it -- a check
    reporting its own documentation as the fault it looks for. `tokenize`
    distinguishes a comment from a string; nothing cheaper does.
    """
    import io
    import tokenize

    out: dict[str, int] = {}
    for path in _every_py():
        n = 0
        try:
            src = path.read_text(errors="ignore")
            for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                if (tok.type == tokenize.COMMENT
                        and "# type: ignore" in tok.string
                        and LIVE_SUPPRESSION not in tok.string):
                    n += 1
        except (tokenize.TokenError, SyntaxError, IndentationError):
            continue
        if n:
            out[str(path.relative_to(ROOT))] = n
    return out


#: Rows calling `c.damage(0, ...)`, which collects the wielder's **weapon
#: enhancement** on top of whatever it is handed. A baseline that may
#: shrink and must not grow, the shape `suppressions.json` above uses.
FLAT_DAMAGE = ROOT / "scripts" / "fixtures" / "flat_damage.json"


def _zero_dice_damage() -> dict[str, int]:
    """Rows handing `c.damage` no dice, keyed ref -> where. `#1225`.

    `c.damage(dice, bonus)` applies this creature's damage modifiers **and
    its weapon enhancement** to whatever it is given, including a call
    with no dice at all. So `c.damage(0, c.str_mod)` for a card printing
    *"damage equal to your Strength modifier"* pays the modifier **plus**
    the enhancement -- measured at `str_mod 4, +1 weapon -> dealt 5`
    against `c.flat(c.str_mod) -> dealt 4`, and on `f2478` at 6 against 3
    with a +3 weapon. The over-payment is exactly the enhancement, so it
    grows with tier: +1 heroic to +6 epic.

    `c.flat(amount)` is the verb that means what it says, and its
    `from_attack` defaults True so resistance and keywords still apply as
    they did to the blow.

    **A baseline and not a refusal**, because 46 rows do it today and a
    check that cannot pass is forbidden here. The point of the gate is
    the 47th: the issue records this being hit **three times in one
    session** -- once on `i709p1`, once on `f2478`, once caught in review
    -- which is the rate that argues for a gate rather than a habit.

    **Not all 46 are wrong**, which is why this names rather than fixes:
    a clause that is part of a weapon attack may legitimately carry
    enhancement, and only the card settles it. The baseline is the list
    of rows nobody has read yet.

    An `ast` walk and not a regex: `#1225`'s own grep found **29** where
    the tree has 46, and it says so -- *"a row spelling it
    `c.damage(0, c.str_mod + 2)`, or passing a local, is invisible to
    it"*. A zero first argument is a zero whatever follows it.
    """
    out: dict[str, int] = {}
    root = ROOT / "src" / "combat_engine" / "content"
    for path in sorted(root.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(errors="ignore"))
        except (SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            fn = node.func
            if not (isinstance(fn, ast.Attribute) and fn.attr == "damage"
                    and isinstance(fn.value, ast.Name) and fn.value.id == "c"):
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant) and first.value == 0):
                continue
            # **A call in a shared helper is keyed by its function**, not
            # dropped. `features/strikers_sb._undead_benefits` has one and
            # is called by `cf:vampire-f2` and `f3626`, so no single ref
            # owns it -- and a walk that silently discarded what it could
            # not attribute would report 45 sites where there are 46.
            #
            # **A COUNT per key, not a location, and the plant is why.**
            # The first version stored `ref -> "file:line"`, so a second
            # zero-dice call in a row that already had one overwrote the
            # same key and the planted site reported nothing. A count
            # catches it, and unlike a line number it does not decay the
            # moment somebody edits above it -- which this tree has
            # recorded about its own seam numbers twice.
            key = _row_at(tree, node.lineno) or _holder_at(tree, node.lineno)
            out[key] = out.get(key, 0) + 1
    return out


def _holder_at(tree: ast.Module, line: int) -> str:
    """`<module>.<function>` for a zero-dice call outside any row body."""
    best = ""
    for node in ast.walk(tree):
        if (isinstance(node, ast.FunctionDef)
                and node.lineno <= line <= (node.end_lineno or node.lineno)
                and not node.decorator_list):
            best = node.name if not best or len(node.name) < len(best) else best
    return best or "<module>"


def _row_at(tree: ast.Module, line: int) -> str:
    """The ref of the `@power` row whose body contains `line`, or `""`.

    Keyed off the decorator's first argument, which is where a row's ref
    is, so a helper between two rows cannot be credited to either: the
    function has to **contain** the line.
    """
    best = ""
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if not (node.lineno <= line <= (node.end_lineno or node.lineno)):
            continue
        for deco in node.decorator_list:
            if (isinstance(deco, ast.Call) and deco.args
                    and isinstance(deco.args[0], ast.Constant)
                    and isinstance(deco.args[0].value, str)):
                best = deco.args[0].value
    return best


def _collect_scopes(node: ast.AST, prefix: str, path: Path,
                    scopes: dict[tuple[Path, str], dict[str, list[int]]],
                    ) -> None:
    """Record every `def` under `node`, keyed by its **qualified** scope.

    **A bare class name is not a scope**, and treating it as one produced a
    false fault that cost real time to disbelieve. The collection this
    replaces used `ast.walk` to find class bodies and keyed each by
    `node.name` -- and `ast.walk` reaches a class defined *inside a
    function*, so two function-local classes sharing a name, in different
    functions, pooled their methods and read as one class with two
    `__init__`s. `drivers.py` had precisely that: two rules each defining a
    local helper for "a roll already announced". Both classes are bound,
    neither shadows the other, and the message's claim that "Python binds
    the later one" was simply false for the case. #872.

    So the key carries the path down: `outer._Rolled` and `other._Rolled`
    are two scopes, and `_Rolled` nested in a class is distinct from one
    nested in a function of the same name.

    **Function bodies are scopes too, which they were not before.** The old
    collection took the module body and class bodies only, so two `def`s
    binding one name *inside one function* -- the same hazard as at module
    scope, and the one `ruff`'s F811 goes quiet about when a call sits
    between them -- were invisible. Now they are a scope like any other.

    The module scope stays exactly `""`: `_unreferenced_defs` keys on
    `(path, "")` and means module level by it.
    """
    seen = scopes.setdefault((path, prefix), {})
    body = getattr(node, "body", ())
    for child in body:
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            seen.setdefault(child.name, []).append(child.lineno)
    for child in body:
        if isinstance(child, ast.ClassDef | ast.FunctionDef
                      | ast.AsyncFunctionDef):
            _collect_scopes(child, f"{prefix}.{child.name}" if prefix
                            else child.name, path, scopes)


@cache
def _scan() -> dict[str, object]:
    """One parse of the whole tree, for the two walks below.

    Collected together because both answer a question about a `def` that no
    instrument could previously see, and parsing 800-odd files twice to ask them
    separately is the kind of second pass `--history` exists to discourage.
    """
    used: Counter[str] = Counter()
    # (file, scope) -> name -> [lineno, ...]
    scopes: dict[tuple[Path, str], dict[str, list[int]]] = {}
    for path in _every_py():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                used[node.id] += 1
            elif isinstance(node, ast.Attribute):
                used[node.attr] += 1
            elif isinstance(node, ast.alias):
                used[node.name.split(".")[-1]] += 1
        # **Scopes are qualified, because a bare class name is not a scope.**
        # This collected class bodies with `ast.walk` and keyed each by
        # `node.name`, and `ast.walk` reaches a class defined *inside a
        # function* -- so two function-local classes sharing a name, in
        # different functions, pooled their methods and read as one class
        # with two `__init__`s. `drivers.py` had exactly that and the
        # reported fault was not a fault: both classes are bound, neither
        # shadows the other, and the message's claim that "Python binds the
        # later one" was false for the case. It cost ten minutes to
        # establish that the instrument was the thing that was wrong, which
        # is the cost #872 was filed to stop the next reader paying.
        #
        # The module scope stays exactly `""` -- `_unreferenced_defs` keys
        # on `(path, "")` and means module level by it.
        _collect_scopes(tree, "", path, scopes)
    return {"used": used, "scopes": scopes}


def _db_reaches_upward() -> list[tuple[str, str]]:
    """`db.py` must import nothing from `combat_engine`. It sits below everything.

    That is the whole property the module exists for. ETL, content, chargen,
    story and the API all read `game.db` through it, so the moment it imports
    any of them it has a direction and one of those five is reaching through
    another to get to a sqlite file -- which is the state #334 was filed about,
    when the read path lived in `etl/build.py` and four components pulled 3,828
    lines of compendium parsing to open a read-only database.

    Measured at the time of the move:

        import combat_engine.db           13.7 ms   2 modules, 0 parsers
        import combat_engine.etl.build    67.8 ms  11 modules, 7 parsers

    A static check rather than that timing, because the timing varies and the
    import graph does not. #334.
    """
    path = ROOT / "src/combat_engine/db.py"
    if not path.exists():
        return []
    out: list[tuple[str, str]] = []
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level or name.startswith("combat_engine"):
                out.append((f"db.py:{node.lineno}", name or "a relative import"))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("combat_engine"):
                    out.append((f"db.py:{node.lineno}", alias.name))
    return out


def _build_pins_the_sanitiser() -> list[tuple[str, str]]:
    """`build()` must pin races, classes and weapons before anything parses.

    `sanitise.races()`, `class_names()` and `weapon_names()` each fall back
    to a `db.game()` read when nothing has told them otherwise, and that
    fallback is **correct outside a build** -- `leaks.py` needs it, and
    `_CLASS_NAMES` is annotated about what happened when it was missing.

    Inside a build it is a trap, because the table it reads is the one being
    written. Three costs are on the record: a build that **sat at 0.0% CPU
    for ten minutes** with `game.db` open for write and read at once, the
    `#1018` finding that every in-build caller ran on three vocabulary
    sources while the docstring claimed four, and `#1759` -- writing the new
    database anywhere else makes those reads return the *previous* build's
    values instead of nothing, which moved six localisation entries and
    blocked `#1758`'s relocation.

    `identifies` consults all three throughout `_monsters` and `_powers`,
    which run before `_classes`, `_weapons` and `_cross_reference_rest` make
    their own `set_*` calls. So the pins have to come **first**, and this
    asserts the order rather than trusting it: a `set_*` that is missing, or
    that happens after the first parser call, is the fault.

    Static, because the ordering is in the source and does not vary. A
    runtime assertion would only fire on a machine that runs a build.
    """
    path = ROOT / "src/combat_engine/etl/build.py"
    if not path.exists():
        return []
    tree = ast.parse(path.read_text())
    want = {"set_races", "set_classes", "set_weapons"}
    out: list[tuple[str, str]] = []
    found = False
    for fn in ast.walk(tree):
        # The work sits in `_build`; `build` wraps it. Whichever parses is held to it.
        if not isinstance(fn, ast.FunctionDef) or fn.name not in {"build", "_build"}:
            continue
        pinned: dict[str, int] = {}
        first_parse = None
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            name = ""
            if isinstance(node.func, ast.Attribute):
                name = node.func.attr
            elif isinstance(node.func, ast.Name):
                name = node.func.id
            if name in want and name not in pinned:
                pinned[name] = node.lineno
            if name in {"_monsters", "_powers"} and first_parse is None:
                first_parse = node.lineno
        if first_parse is None:
            continue
        found = True
        for missing in sorted(want - set(pinned)):
            out.append((f"{fn.name}()", f"never calls sanitise.{missing}"))
        for name, line in sorted(pinned.items()):
            if line > first_parse:
                out.append((f"build.py:{line}",
                            f"pins {name} AFTER the first parser call "
                            f"at line {first_parse}"))
    if not found:
        out.append(("build.py", "no build() or _build() calls a parser, so the order is unread"))
    return out


def _iterates_the_defence_enum() -> list[tuple[str, str]]:
    """`for d in Defense` / `*Defense`, which no longer means the four.

    `Defense.ANY` is a fifth member and is an *instruction* -- "whichever
    defence is lowest" -- not a defence a creature has. So iterating the enum
    to mean "all defences" now reaches one more thing than the author meant,
    and both halves of that are silent: a `c.bonus` laid under `ANY` is read
    by nothing, and `Defenses(values=dict.fromkeys(Defense, 0))` gives a
    creature a defence that is not one.

    Thirteen sites existed when `ANY` was added -- two of them `Cast`'s own
    second wind and total defence, i.e. +2 to all defences on every character
    who has ever taken either. All thirteen were rewritten to `DEFENCES`, and
    this walk is what stops the fourteenth being written.

    **Why a walk rather than trusting the docstring.** Fifteen content files
    had already hand-written `ALL_DEFENCES = (AC, FORT, REF, WILL)` before the
    engine owned the tuple, which is fifteen authors independently reaching for
    the four and not finding them. The next one reaches for the enum. #360.
    """
    out: list[tuple[str, str]] = []
    for path in _every_py():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        where = path.relative_to(ROOT)
        for node in ast.walk(tree):
            # `for x in Defense:` and any comprehension over it.
            iters = []
            if isinstance(node, ast.For | ast.comprehension):
                iters.append(node.iter)
            elif isinstance(node, ast.Starred):
                iters.append(node.value)
            elif isinstance(node, ast.Call):
                # `dict.fromkeys(Defense, 0)`, `list(Defense)`, `set(Defense)`.
                iters.extend(node.args[:1])
            for each in iters:
                if isinstance(each, ast.Name) and each.id == "Defense":
                    out.append(
                        (f"{where}:{getattr(node, 'lineno', 0)}",
                         "Defense"))
    return out


def _duplicate_defs() -> list[tuple[str, str, str, int]]:
    """Two `def`s binding one name at one scope.

    **`ruff`'s F811 is blind to this exactly when it matters.** The rule is
    "redefinition of an *unused* name", so a call sitting between the two
    definitions marks the first one used and the rule goes quiet -- while Python
    binds the **last** definition at import, so that call silently runs the
    other function. Reproduced both ways: with no use between, F811 fires; with
    one, `ruff` passes clean.

    It bit `scripts/browser.py`, where a second `_settled` was added above three
    existing callers of a three-argument one. `ruff` passed; the run died with
    `TypeError: _settled() takes 2 positional arguments but 3 were given`. That
    was the lucky outcome -- call-compatible signatures would have rebound three
    callers to different code with nothing saying so.

    `lint.py` already walked `cast.py` for this inside a class, because 7,500
    lines are edited by many agents at once. This is the same question asked of
    every scope in every file. #408.
    """
    out: list[tuple[str, str, str, int]] = []
    narrowed = {p.resolve() for p in _ONLY} if _ONLY else None
    scopes: dict[tuple[Path, str], dict[str, list[int]]] = _scan()["scopes"]  # ty: ignore[invalid-assignment]
    for (path, scope), names in sorted(scopes.items()):
        if narrowed is not None and not any(
            path.resolve() == q or q in path.resolve().parents for q in narrowed
        ):
            continue
        for name, lines in sorted(names.items()):
            if len(lines) > 1:
                rel = path.relative_to(ROOT)
                out.append((f"{rel}:{lines[-1]}", name, scope or "module", lines[0]))
    return out


def _unreferenced_defs() -> list[tuple[str, str]]:
    """A module-level private `def` that nothing anywhere references.

    `ruff` flags an unused *import* (F401) and nothing about an unused `def`, so
    dead code at module scope is invisible to every instrument here. 26 were
    found the first time this ran, most of them `requires=` gates orphaned when
    the target filters landed and the content rule rightly forbade an agent from
    deleting a definition it could not prove unshared.

    **A content module is imported for its decorators' side effects**, so
    "referenced nowhere" is not in general "never runs" -- but a module-level
    `def` cannot be reached by a decorator it does not appear in, so for this
    shape the two coincide. Stated here so the next reader need not re-derive it.

    Private names only. A public one may be part of a surface something outside
    this scan reads. #410.
    """
    used: Counter[str] = _scan()["used"]  # ty: ignore[invalid-assignment]
    scopes: dict[tuple[Path, str], dict[str, list[int]]] = _scan()["scopes"]  # ty: ignore[invalid-assignment]
    out: list[tuple[str, str]] = []
    for path in _asked_for():
        names = scopes.get((path, ""), {})
        for name, lines in sorted(names.items()):
            if not name.startswith("_") or name.startswith("__"):
                continue
            if used[name] == 0:
                out.append((f"{path.relative_to(ROOT)}:{lines[0]}", name))
    return out


def _flat_damage_as_a_number() -> list[tuple[str, str, str]]:
    """`Damage("0", n)` and friends -- a dice string holding a bare number.

    `Cast.hit` does `self._roll_damage(dice) if dice else bonus`, so a dice
    string of `"0"` is **truthy** and goes to `rng.roll`, which raises
    `not a dice expression: '0'`. Flat damage is spelled `Damage("", n)`.

    Three rows carried this and two of them raised in play. The audit could not
    see any of them: every one is restricted to a grabbed creature, and the
    board never grabs, so all three reported `UNUSED` through sweep after sweep
    reporting 0 raise. They were found by driving a row by hand, which is the
    argument for a static walk -- a board cannot be relied on to reach them.
    """
    out: list[tuple[str, str, str]] = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            ref = node.name
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call):
                    continue
                for kw in dec.keywords:
                    if kw.arg != "damage":
                        continue
                    for call in ast.walk(kw.value):
                        if not isinstance(call, ast.Call):
                            continue
                        if not call.args:
                            continue
                        first = call.args[0]
                        if (
                            isinstance(first, ast.Constant)
                            and isinstance(first.value, str)
                            and first.value.strip().isdigit()
                        ):
                            rel = path.relative_to(ROOT)
                            out.append((f"{rel}:{call.lineno}", ref, first.value))
    return out


def _minor_with_a_declared_trigger() -> list[tuple[str, str]]:
    """`action=MINOR` with a declared `Trigger`, which is never subscribed.

    `triggers.WINDOW_OF` maps the three immediate actions, `FREE` and `NONE`
    to a bus window and has **no entry for `MINOR`**. So the trigger is never
    registered, the body never runs, and the row reads as finished: the
    decorator accepts it, this file passed it, and `audit.py` reports UNUSED
    -- which is indistinguishable from a Requirement the board cannot meet.
    #426.

    **Refused rather than given a window**, because a minor action with a
    trigger window would behave as both and no printed rule asks for that.
    The cards that look like they do are printing a *condition on acting*:
    `f723` prints "Minor Action" and "Trigger: When you become bloodied"
    together, and the honest reading is a `requires=`, which is what both
    rows this caught now use.

    So a prose `trigger="..."` beside a `requires=` is **correct** and is not
    flagged -- only a declared `on=Trigger(...)`, which is the half that
    silently does nothing.

    **And a trigger that names a BRANCH is exempt, because the premise
    above stops being true for it.** `triggers._answers` reads the window
    off `p.action_of(t.branch)`, not off `p.action`, so a row printing a
    second way of being used -- `p16497`'s `action_alt=NONE` Special beside
    a minor-action Effect -- has a real window for the branch its trigger
    fires, and `WINDOW_OF` maps `NONE`.

    The exemption is `branch=` appearing in the declared `Trigger(...)`,
    which is the narrowest test that distinguishes the two: without it this
    check flagged `p16497` for a fault it does not have, and the honest fix
    is the check's definition rather than the row -- the engine changed
    under it. `#1376`.
    """
    out: list[tuple[str, str]] = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call):
                    continue
                kw = {k.arg: k.value for k in dec.keywords}
                if "action" not in kw or "on" not in kw:
                    continue
                if "MINOR" not in ast.unparse(kw["action"]):
                    continue
                if "Trigger(" not in ast.unparse(kw["on"]):
                    continue
                # A branch-declaring trigger reads its window off
                # `action_of(branch)`, so the minor is not the cost that
                # decides -- see the note above.
                if "branch=" in ast.unparse(kw["on"]):
                    continue
                rel = path.relative_to(ROOT)
                out.append((f"{rel}:{dec.lineno}", node.name))
    return out


def _personal_reach_at_an_enemy() -> list[tuple[str, str]]:
    """`reach=PERSONAL` with an enemy-side target, which collapses the pool.

    **Measured rather than assumed, and it is not what #427 says.** That issue
    expects an empty pool and an UNUSED verdict. On a board holding three
    enemies, `candidates` returns:

        reach=PERSONAL   1 candidate -- the adjacent enemy -- for four rows
                         0 for the fifth
        once fixed       3, which is what each card allows

    So the usual failure is **silent narrowing**, not refusal: the row is
    offered against whichever creature happens to be adjacent and against
    nothing else, whatever its card says. `m115806a5` repeats a bite with
    reach 2 and could only ever reach 1; `m5337a3` may choose "one creature
    it can see" and could only choose an adjacent one. Only `m5843a5` was
    refused outright, and that is the one shape the issue describes.

    That is worse than an empty pool, because an empty pool reports UNUSED
    and a narrowed one reports `ok`.

    A clean rule rather than a judgement: there is no card for which the
    combination is the right reading.

    **`ONE_CREATURE` is `Target("enemy", 1)`**, which is why this resolves the
    constants instead of matching a literal `"enemy"` -- all five rows it
    found use the constant, and a check written the obvious way finds none of
    them.
    """
    enemy_side = {"ONE_CREATURE", "EACH_ENEMY"}
    out: list[tuple[str, str]] = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call):
                    continue
                kw = {k.arg: k.value for k in dec.keywords}
                if "reach" not in kw or "target" not in kw:
                    continue
                if "PERSONAL" not in ast.unparse(kw["reach"]):
                    continue
                aim = ast.unparse(kw["target"])
                if aim in enemy_side or '"enemy"' in aim or "'enemy'" in aim:
                    rel = path.relative_to(ROOT)
                    out.append((f"{rel}:{dec.lineno}", node.name))
    return out


def _count_the_area_decides() -> list[tuple[str, str, int]]:
    """`Target(count=N, everyone=True)` -- two contradictory claims, one discarded.

    `everyone=True` means the area decides who is in it, so `count` is never
    read. A header carrying both says "everybody" and "N of them" at once and
    nothing reports which won: a reader cannot tell a cap that is broken from a
    number that was never a cap.

    Ten rows carry it and **all ten cards print no cap** -- every one is a burst
    hitting "each target" or "<kind> in the burst", so the `1` on them is a
    default nobody read rather than a restriction being overridden. Which is
    why this is a lint rule and not an engine change: honouring `count` would
    have silently narrowed ten correct rows.

    Read those ten cards before loosening this. The printed shape that *would*
    need a cap -- "up to three creatures in the burst" -- is real in the books
    and simply does not appear among the rows written against `everyone=`.
    """
    out: list[tuple[str, str, int]] = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call):
                    continue
                for kw in dec.keywords:
                    if kw.arg != "target" or not isinstance(kw.value, ast.Call):
                        continue
                    aim = kw.value
                    if not any(k.arg == "everyone" for k in aim.keywords):
                        continue
                    # `count` is the second positional as well as a keyword.
                    said = None
                    if len(aim.args) >= 2 and isinstance(aim.args[1], ast.Constant):
                        said = aim.args[1].value
                    for k in aim.keywords:
                        if k.arg == "count" and isinstance(k.value, ast.Constant):
                            said = k.value.value
                    # 99 and up is the tree's spelling of "no cap", which is
                    # what `everyone=` already means -- agreement, not conflict.
                    if isinstance(said, int) and said < 99:
                        rel = path.relative_to(ROOT)
                        out.append((f"{rel}:{aim.lineno}", node.name, said))
    return out


def _close_area_hits_itself() -> list[tuple[str, str, str]]:
    """A close burst or blast that targets the creature using it.

    `EACH_CREATURE` is `Target("any", ...)` and `"any"` is `creatures(world)` --
    the actor included. A **close** area emanates from its user and never
    targets them, so the pairing is wrong unless the card says otherwise.
    `EACH_OTHER` is the same Target with `side="other"` and prints identically,
    so this is a pool bug with no visible symptom on the card.

    **Nothing caught this and 356 rows had it.** Four driven on the board each
    emitted `DamageApplied` against their own caster and two lost hit points,
    15 and 7. `audit.py` cannot see it -- the row does do something, to itself
    -- and `cards.py` cannot either, because "each creature in the burst" is
    exactly what the card prints. #385.

    Ten cards genuinely print "include you"; `CATCHES_ITSELF` holds the one of
    them that is written this way.

    Augments are checked too: two of the original 355 were `Augment(...)` calls
    inside `augments=` rather than decorators, and a decorator-only pass missed
    both.

    **Read off each call's own keywords, not its unparsed text.** The first
    version tested `"target=EACH_CREATURE" in ast.unparse(node)`, and a
    `power(...)` whose *augment* carries the pairing contains that substring --
    so the outer row was reported alongside the augment and the count came out
    two high. The duplicate pointed at a real fault, which is why it was easy
    to miss.
    """
    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", "")
            if name not in ("power", "Augment"):
                continue
            own = {k.arg: k.value for k in node.keywords if k.arg}
            reach, target = own.get("reach"), own.get("target")
            if not isinstance(target, ast.Name) or target.id != "EACH_CREATURE":
                continue
            if not (
                isinstance(reach, ast.Call)
                and getattr(reach.func, "id", "") in ("CloseBurst", "CloseBlast")
            ):
                continue
            ref = ""
            if name == "power" and node.args and isinstance(node.args[0], ast.Constant):
                ref = str(node.args[0].value)
            if ref and ref in CATCHES_ITSELF:
                continue
            out.append((f"{path.relative_to(ROOT)}:{node.lineno}", ref or "augment", name))
    return out


def _module_defs(tree: ast.Module) -> dict[str, ast.AST]:
    """Module-level functions, by name, so a shared helper can be followed."""
    return {
        n.name: n for n in tree.body
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
    }


def _deals_half(node: ast.AST, helpers: dict[str, ast.AST] | None = None,
                _depth: int = 0) -> bool:
    """Does this body pay out a half-damage branch anywhere in it?

    An `else:` on any `if` counts, because a row that bothered to write
    one on an attack row is handling the miss -- being generous here is
    deliberate, since the fault this catches is the *absence* of any miss
    handling at all and a false alarm would get the walk ignored.

    **A shared helper counts too.** This walked the decorated function alone, so
    two near-duplicate monsters paying the miss out through one
    `_helper(c)` were both reported as faults -- a false alarm, and the wave that
    hit it inlined the branch twice to satisfy the check rather than the other way
    round. Following a call to a module-level function in the same file fixes it;
    one level is enough for the shape this is about, and bounding the depth keeps
    a helper calling a helper from looping.
    """
    for n in ast.walk(node):
        if isinstance(n, ast.If) and n.orelse:
            return True
        if not isinstance(n, ast.Call):
            continue
        if getattr(n.func, "attr", "") in ("half_damage", "half"):
            return True
        if any(
            k.arg == "half" and isinstance(k.value, ast.Constant) and k.value.value
            for k in n.keywords
        ):
            return True
        called = getattr(n.func, "id", "")
        if (
            helpers and _depth < 2 and called in helpers
            and _deals_half(helpers[called], helpers, _depth + 1)
        ):
            return True
    return False


#: A card that really does limit itself says so in one of these ways.
_PRINTED_LIMIT = re.compile(
    r"once per (encounter|day)"
    r"|once a (day|fight)"
    r"|only once"
    # "**The first time** you make an attack roll **during each
    # encounter**" is the same limit said the long way round, and it is
    # how several cards print it. Without this the check called two
    # correct rows wrong, which is the failure mode that gets a checker
    # ignored.
    r"|the first time .{0,80}?(each|an|this) encounter",
    re.I | re.S,
)


def _spent_once_a_fight() -> list[tuple[str, str]]:
    """Triggered traits declared `ENCOUNTER` whose card prints no limit.

    **A triggered `action=NONE` row spends a use every time it fires.**
    `triggers._answers` asks `dsl.usable` before offering a row, and an
    `ENCOUNTER` row is expended after one use -- so a feat reading
    "whenever you hit" answered once a fight and was inert for the rest
    of it. Two content waves found this independently on the same
    afternoon, having each watched a row do nothing from round two.

    It is invisible to every other instrument: the row fires, the audit
    sees it fire, and the second firing that never comes is not an
    event anybody is looking for.

    **Feats only.** A power card and an item's Power block print their
    own usage line -- "Encounter", "Daily" -- so `ENCOUNTER` there is
    the card speaking and is right. A feat prints no usage line at all,
    which is why the field is an authoring choice on a feat and a
    transcription everywhere else. Scoped wider this check reported 205
    faults and most of them were correct rows.

    The card decides. 167 of the 169 rows declared this way printed no
    limit at all, so the default was simply wrong; the two that print
    one are correct and must stay. A trait with **no** trigger is not
    checked -- `Encounter._arm_traits` casts it once by design, and
    `ENCOUNTER` is what stops it being re-armed.
    """
    import sqlite3

    import combat_engine.content  # noqa: F401  -- fills the registry
    from combat_engine.engine import ActionType
    from combat_engine.engine.dsl import REGISTRY

    db = ROOT / "data" / "game.db"
    if not db.exists():
        return []
    con = sqlite3.connect(db)
    spec = dict(con.execute("SELECT ref, spec FROM feat"))
    spec.update(con.execute("SELECT ref, spec FROM item_block"))

    out = []
    for ref, p in REGISTRY.items():
        if not ref.startswith("f") or not ref[1:2].isdigit():
            continue
        if not p.triggers or p.action is not ActionType.NONE:
            continue
        if p.usage.name != "ENCOUNTER" or p.unfinished:
            continue
        # A row in a `group` shares one budget with its siblings -- "you
        # can use only one channel divinity power per encounter" -- so the
        # limit is printed and declared, just not in these words. Without
        # this the check called a correct row wrong the moment its marker
        # came off, which is how the check gets ignored.
        if p.group:
            continue
        text = spec.get(ref) or spec.get(ref.rstrip("b")) or ""
        if _PRINTED_LIMIT.search(text):
            continue
        out.append((
            ref,
            "a triggered trait declared ENCOUNTER is spent on its first "
            "firing, and this card prints no limit -- use AT_WILL",
        ))
    return out


#: What each ready-made predicate reads off the event it is handed. Only the
#: ones that look at a single field; the combinators are not checkable this
#: way and are not listed.
#: Every field a predicate reads, not one of them. `hits_me` and `by_me`
#: each look at two, and recording only the second let a trigger that can
#: never fire pass this check -- `hits_me` on `DamageRolled` reads
#: `ev.attacker`, which that event spells `source`, and the walk approved it
#: because `target` was present. The check existed and was itself too
#: forgiving, which is worse than not having it.
#: **`not_me` reads two fields, and this said one.** It is
#: `getattr(ev, "actor", getattr(ev, "attacker", None)) != me` -- it falls back
#: to `attacker` -- so listing only `actor` called six correct rows dead the
#: moment the combinator blind spot below was closed and they became visible at
#: all. Proven before changing anything: on a `Hit` with `attacker=7`, `not_me`
#: is False for 7 and True for 9, which is exactly right.
#:
#: That is the shape this table's own note warns about pointing the other way, so
#: it is worth saying which was wrong here: the six rows were fine and the entry
#: was not.
PREDICATE_FIELDS = {
    "about_me": ("actor",),
    "not_me": ("actor", "attacker"),
    "by_me": ("attacker", "source"),
    "targets_me": ("target",),
    "hits_me": ("attacker", "target"),
}


#: Fork options left out of `_narrowed_forks` with a reason, not a pass.
#:
#: **Empty, and the one entry it held is settled rather than waived.**
#: `rt:r6-t4` was waived because deciding it *"needs a page this repo does
#: not hold"* -- `Heroes of the Forgotten Kingdoms` is not in `resources/`,
#: which is true and was the wrong place to look.
#:
#: The note listed *"refs sharing `rt:r6-t4`'s printed name: none"* and
#: stopped there. That search was for an exact match. Folding case and
#: punctuation, `rt:r6-t4` and `p13689` have the **same printed name** --
#: three words, 17 characters, identical hash -- while the one other race
#: with this fork shape, `r7`, has two genuinely different names. So
#: `rt:r6-t4` is the scaffolding entry *"you have the <X> power"* and
#: `p13689` **is** X: one printed option emitted twice.
#:
#: The same shape as `#1021`: a failed search is not an absent fact.
#:
#: Fixed at the source instead. `chargen._fork_members` now drops an entry
#: whose own text names its own ref, which is **derived** rather than
#: listed -- exactly one row in `racial_trait` has that shape today, and a
#: hard-coded ref would not catch the next. `r6.one_of` is a two-way fork
#: and `granted` is byte-identical over 60 seeds, because the filter
#: already discarded the ref before choosing. #1084.
FORK_UNDECIDED: frozenset[str] = frozenset()


def _narrowed_forks() -> list[tuple[str, str, str]]:
    """A race's `one_of` naming an option no row declares.

    `chargen.granted` filters its options on `m in REGISTRY`, which is the
    right defence -- offering a ref nothing declares would raise at spawn --
    and it filters **silently**. So a printed three-way choice is dealt as a
    two-way one, a reader of `one_of` sees three options, and a dealt
    character can only ever hold two. Nothing anywhere reported the narrowed
    fork.

    That is the shape this repo already has a rule about: a silent cap reads
    as "covered everything" when it did not, which is why `cast_list` prints
    its clamps and `run` prints a budget that moved.

    Found by hand while re-triaging `#505`, which is the half of `#1084`
    worth fixing first: the declaration is one row somebody has to write,
    and this is what turns the next missing option from "found by accident"
    into "reported". Measured at the time: **7** races declare a fork and
    one of the seven had a hole. #1084.
    """
    from combat_engine.chargen import RACES
    from combat_engine.engine.dsl import REGISTRY

    out: list[tuple[str, str, str]] = []
    for name, line in sorted(RACES.items()):
        fork = tuple(getattr(line, "one_of", ()) or ())
        missing = [m for m in fork if m not in REGISTRY
                   and m not in FORK_UNDECIDED]
        if not missing:
            continue
        out.append((
            name,
            f"one_of names {len(fork)} option(s) and {len(missing)} of them "
            f"are declared by no row: {', '.join(missing)}",
            f"so the printed fork is dealt as a {len(fork) - len(missing)}-way "
            f"choice and nothing says so",
        ))
    return out


def _dangling_implementations() -> list[tuple[str, str, str]]:
    """A row saying `implemented_in="X"` where X does not carry its clause.

    #550's convention is that a feat naming one power has its clause written
    into that power, gated on `c.feat("<the feat>")`. `implemented_in=` is
    how the feat says so, and `audit.py` trusts it: the row is reported
    finished and **never fired**.

    So the pointer is load-bearing, and the obvious way for it to rot is
    silent -- somebody rewrites the power and drops the `c.feat` branch, and
    the feat goes on claiming to be implemented by a row that no longer
    mentions it. Nothing would fail: the feat is not fired, the power still
    works, and `blocked.py` counts neither as owed.

    That is the exact shape of #492 (two hand-kept lists, nothing
    reconciles them) and #551 (a fixture with no freshness check), so this
    marker shipped with the check rather than acquiring one later.

    **Its own path set, deliberately.** `_asked_for()` returns content only
    and is scoped that way for a good reason (#388), but a sibling check
    inheriting it is #546 -- the unknown-context-key walk never runs over
    `engine/` and there is a live fault there it cannot see. The pair here
    is always content-to-content, so content is the right scope; it is
    written explicitly so that nobody has to wonder which it got.
    """
    import combat_engine.content  # noqa: F401
    from combat_engine.engine.dsl import REGISTRY

    sources: dict[Path, str] = {}
    for path in sorted((ROOT / "src/combat_engine/content").rglob("*.py")):
        sources[path] = path.read_text()

    out = []
    for ref, row in sorted(REGISTRY.items()):
        hosts = getattr(row, "implemented_in", ()) or ()
        # **Two spellings, and the second is the one the convention
        # prefers.** `c.feat("f993")` is how an *unbracketed* clause is
        # gated. A feat printing a bracketed category is reached through
        # `c.declare(category, …)` instead, and `content/CLAUDE.md` is
        # explicit that the branch then reads `if arena == "f974":` and
        # **never** `c.feat("f974")`, because `c.feat` is true for every
        # feat held and cannot say which one is being applied (#554).
        #
        # So the check asked for the one spelling the convention forbids
        # for bracketed feats. It was green only because no bracketed feat
        # had yet been migrated this way; `f993` into `p992` is the first,
        # and it went red for doing exactly what the rules say.
        asked = (f'c.feat("{ref}")', f'"{ref}"')
        for where in hosts:
            if where not in REGISTRY:
                out.append((ref, where, "names a row that is not declared"))
                continue
            # Every named row's own source must ask for this feat. Checked
            # per host rather than "any of them", or a feat naming four
            # powers would pass on one and leave three clauses missing.
            #
            # The `c.declare` spelling is recognised by the ref appearing
            # in a `c.declare(` call in the same source, which is narrower
            # than a bare ref mention: a docstring naming the feat is not a
            # branch on it.
            if any(f'"{where}"' in t and asked[0] in t for t in sources.values()):
                continue
            if any(
                f'"{where}"' in t
                and any(ref in call for call in _DECLARES.findall(t))
                for t in sources.values()
            ):
                continue
            out.append((ref, where,
                        f"that row's source neither asks {asked[0]} nor names"
                        f" it in a c.declare(…) call"))
    return out


#: The arguments of a `c.declare(` call, for `_dangling_implementations`.
#: Non-greedy to the closing bracket, which is enough: every call in the
#: tree is one line of literals and a category string.
_DECLARES = re.compile(r"c\.declare\(([^)]*)\)")


#: A ref, for the gate walk below. Matches the shapes the tree mints and
#: nothing looser -- a bare word would catch every string in `content/`.
_REF_SHAPE = re.compile(
    r"p\d+|m\d+(?:c\d+)?a\d+|i\d+[px]\d+|f\d+[a-z]?|cf:[\w-]+|rt:[\w-]+"
)


def _strings_in(tree: object, call: object) -> set[str]:
    """Every string constant in the function containing that call.

    For `_dead_terrain_labels`, where a label reaches
    `c.ignores_difficult` through a loop variable and no literal is in the
    call itself.
    """
    import ast as _ast

    for fn in _ast.walk(tree):  # ty: ignore[invalid-argument-type]
        if not isinstance(fn, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
            continue
        if any(node is call for node in _ast.walk(fn)):
            return {
                node.value.lower()
                for node in _ast.walk(fn)
                if isinstance(node, _ast.Constant)
                and isinstance(node.value, str)
            }
    return set()


def _bloodied_about_itself() -> list[tuple[str, str]]:
    """A monster row whose card says "while bloodied" and asks `c.bloodied()`.

    `c.bloodied()` with no argument asks about the **target**, which
    `Cast._who` makes the default across almost all of `Cast` and which
    `c.living`'s docstring justifies: "every printed use is about who the
    power lands on". It is wrong for exactly one phrase, and #621 found
    **eight** monster rows using it where the card means the creature --
    each silently reading the wrong creature's hit points and each looking
    completely finished.

    **Narrow on purpose, and the issue's own measurement is why.** 40 bare
    `c.bloodied()` calls remain in monster files and 30 of them are right:
    "a bloodied or slowed target is immobilized instead" means the target.
    A check that flagged every bare call would flag thirty right answers to
    catch eight wrong ones. So this asks the card: a monster row whose
    printed text says "while bloodied" **without naming a target in the
    same clause** is about the creature.

    #621 sketched exactly this query, measured that it found eight real
    faults on its first run, and said it was worth having. All eight are
    fixed, so a green result here is a regression guard rather than a
    discovery -- which is what the plant is for.

    Checked against the other eight readers that share the target-default
    and **not** generalised to them, because #621 measured those too:
    `c.size_of`, `c.kinds_of`, `c.is_minion` and `c.is_quarry` are bare in
    monster rows and every one is correct, since "a medium target" and
    "living creatures in the blast" are always about who the power lands
    on. "While bloodied" is the one phrase a monster card routinely uses
    about itself.
    """
    import ast as _ast
    import re as _re
    import sys as _sys

    _sys.argv = _sys.argv[:1]
    from combat_engine.db import game

    cards: dict[str, str] = {}
    for ref, spec in game().execute("select ref, spec from monster_power"):
        cards[ref] = (spec or "").lower()

    #: "while bloodied" with no **target** word between those two words.
    #:
    #: The scope is the phrase and not the sentence, and the first draft got
    #: that wrong: `while(?![^.]*target)[^.]*bloodied` put the lookahead
    #: across the whole sentence, so any card that mentioned a target
    #: anywhere in the same breath was excluded. It caught five of #621's
    #: eight and missed `m1811a2`, `m1813a0` and `m1813a1` for that reason
    #: alone -- three rows whose phrasing is identical to two it did catch.
    #:
    #: "While the target is bloodied" and "a bloodied target" are still
    #: excluded, which is the whole point: those are the thirty bare calls
    #: that are right.
    about_itself = _re.compile(
        r"while\s+((?!target\b)[\w'\-]+\s+){0,4}?(is\s+)?bloodied\b")

    out = []
    for path in _asked_for():
        if "/monsters/" not in str(path):
            continue
        try:
            tree = _ast.parse(path.read_text())
        except SyntaxError:
            continue
        for fn in _ast.walk(tree):
            if not isinstance(fn, _ast.FunctionDef):
                continue
            ref = ""
            for dec in fn.decorator_list:
                if (isinstance(dec, _ast.Call) and dec.args
                        and isinstance(dec.args[0], _ast.Constant)):
                    ref = str(dec.args[0].value)
            text = cards.get(ref, "")
            if not text or not about_itself.search(text):
                continue
            for node in _ast.walk(fn):
                if not isinstance(node, _ast.Call):
                    continue
                f = node.func
                if not isinstance(f, _ast.Attribute) or f.attr != "bloodied":
                    continue
                if not (isinstance(f.value, _ast.Name) and f.value.id == "c"):
                    continue
                if node.args or any(k.arg == "on" for k in node.keywords):
                    continue
                out.append((
                    f"{ref} ({path}:{node.lineno})",
                    'its card says "while bloodied" and names no target, so'
                    " the phrase is about the creature -- but a bare"
                    " `c.bloodied()` reads the TARGET's hit points",
                ))
    return out


#: Pools that are the side **without** the caster. `"team"` is the one that
#: includes it, and `"self"` is the caster alone.
_CASTERLESS = ("ally", "other_ally")


def _caster_is_a_printed_target() -> list[tuple[str, str]]:
    """A row whose card names the creature beside its allies, declaring `ally`.

    `#364` flipped `candidates` so the `"ally"` pool no longer holds the
    caster, which was right -- the two pools had been the same list and one of
    them was a lie. What it could not do in the same pass was find every row
    that had been *relying* on the old meaning, and its own closing comment
    says why the obvious signal failed:

        "114 bodies guard `c.target == c.me`." Measured: 16. That signal is
        not the classifier the thread treated it as.

    The classifier is the **card**, not the body. A targeting clause that
    names the creature itself beside its allies -- "m6064 or one ally in the
    burst", "You and one ally" -- cannot be a pool that excludes the creature.
    So this asks the printed text and the declared side, and reports where
    they disagree.

    Two things keep it honest, both learned by getting them wrong first:

    * **The *Trigger* line is not targeting.** "Trigger: You or an ally within
      5 squares uses second wind" sits above "Target: One ally", and the row is
      correct -- the trigger says who can set it off, the target says who it
      lands on. Taking the whole card flagged 29 rows of which only 11 were
      real; cutting the trigger clause out is what separates them.
    * **"X *and* one ally" is usually already right**, because the verb
      carries the caster. `c.swap(c.target)` is both of them by definition,
      and the rest hand the caster its share under `c.first`. Nine sound rows
      do this, so a body that names `c.me` or calls a reciprocal verb is not
      reported -- flagging them would have condemned more correct rows than
      the check caught broken ones.

    What is left is the shape that cannot be written around: **"X *or* one
    ally"**, one target chosen from the creature and its allies together. If
    the pool excludes the creature, the first half of the printed "or" is
    unreachable and nothing at runtime says so -- the row fires, hits an ally,
    and `audit` is satisfied. All 11 are fixed, so a green result here is a
    regression guard. #858, #364, #219.
    """
    import ast as _ast
    import re as _re
    import sys as _sys

    _sys.argv = _sys.argv[:1]
    from combat_engine.db import game

    cards: dict[str, str] = {}
    for table in ("monster_power", "power", "feat", "item", "class_feature"):
        try:
            rows = game().execute(f"select ref, spec from {table}")
        except Exception:
            continue
        for ref, spec in rows:
            if spec and ref not in cards:
                cards[ref] = " ".join(str(spec).split())

    #: Everything from a Trigger up to the next labelled line. A trigger names
    #: who may set the row off, which is a different question from who it
    #: lands on, and five correct rows say "you or an ally" there.
    trigger = _re.compile(
        r"\btrigger\s*:.*?(?=\b(?:target|effect|attack|hit|miss)\s*:|$)",
        _re.I | _re.S)

    #: "<the creature> **or** ... ally" -- one target drawn from the caster and
    #: the allies together. `or`, not `and`: see the docstring.
    #:
    #: Compiled per row, because a player card says "You or one ally" and a
    #: monster card says its **own ref** -- "m6064 or one ally in the burst".
    #: A fixed pattern matching only "you" sees none of the monster rows,
    #: which is where 9 of the 11 faults were.
    either_or = (r"\b(?:%s)\b[^.;:]{0,40}?\bor\b"
                 r"[^.;:]{0,30}?\ball(?:y|ies)\b")

    #: A pool that leaves the caster out, however it is spelled. **Word
    #: boundaries matter more than they look**: `YOU_OR_ONE_ALLY` contains the
    #: substring `ONE_ALLY`, so a plain `in` test flagged 60-odd rows that had
    #: just been corrected *to* the right pool and reported them as the bug.
    #: `_` is a word character, so `\bONE_ALLY\b` does not match inside
    #: `YOU_OR_ONE_ALLY` and the two spellings stay distinguishable.
    named = "|".join(p.upper() for p in _CASTERLESS)
    quoted = "|".join(_CASTERLESS)
    casterless = _re.compile(
        rf"""\b(?:ONE|EACH)_(?:{named})\b|["'](?:{quoted})["']""")

    out = []
    for path in _asked_for():
        if "/content/" not in str(path):
            continue
        try:
            tree = _ast.parse(path.read_text())
        except (SyntaxError, OSError):
            continue
        source = path.read_text()
        for fn in _ast.walk(tree):
            if not isinstance(fn, _ast.FunctionDef):
                continue
            ref, side = "", ""
            for dec in fn.decorator_list:
                if not (isinstance(dec, _ast.Call) and dec.args
                        and isinstance(dec.args[0], _ast.Constant)):
                    continue
                ref = str(dec.args[0].value)
                for kw in dec.keywords:
                    if kw.arg != "target":
                        continue
                    # `ONE_ALLY`, `EACH_ALLY`, `Target("ally", ...)`,
                    # `UpTo(2, side="ally")` -- the spelling varies, the pool
                    # is what matters, so read the text of the expression.
                    try:
                        shown = _ast.get_source_segment(source, kw.value) or ""
                    except Exception:
                        shown = ""
                    if casterless.search(shown):
                        side = shown
            if not ref or not side:
                continue
            card = cards.get(ref, "")
            if not card:
                continue
            targeting = trigger.sub(" ", card)
            # A monster card names its own **stat block**, not the ability:
            # `m6064a3` is printed as "m6064". Everything else says "you".
            #
            # Strip only the `aN` ability suffix, and only from an `m` ref.
            # The first version stripped `pN` too, which for a player power
            # *is the whole ref* -- so `base` came out empty, the alternation
            # became `\b(?:you|)\b`, and an empty branch matches at every word
            # boundary. It reported 10 rows whose cards say "One **or** two
            # allies" -- an "or" between counts, not between the caster and an
            # ally -- and every one was sound.
            who = [r"you"]
            if _re.fullmatch(r"m\d+a\d+", ref):
                who.append(_re.escape(_re.sub(r"a\d+$", "", ref)))
            mine = either_or % "|".join(who)
            if not _re.search(mine, targeting, _re.I):
                continue
            # The body may name the caster itself, which is how the "and"
            # family is legitimately written. Reciprocal verbs imply it.
            body = _ast.get_source_segment(source, fn) or ""
            if "c.me" in body or "c.swap(" in body or "c.first" in body:
                continue
            out.append((
                f"{ref} ({path}:{fn.lineno})",
                f"its card offers the creature **or** an ally as the one"
                f" target -- {' '.join(targeting.split())[:90]!r} -- but"
                f" `target={' '.join(side.split())}` is the side *without*"
                f" the creature, so the printed first half can never be"
                f" chosen. `\"team\"` is the pool that includes the caster",
            ))
    return out


def _reinvented_area_tuple() -> list[tuple[str, str]]:
    """A file spelling `AREA_OR_CLOSE` out instead of importing it.

    #616 found five files each defining the same tuple of area shapes, and
    **four of the five left `"wall"` out** -- so "an area or a close attack"
    under-fired on the one wall row in the tree that declares an attack.
    Consolidating found twelve more sites, every one of them the same
    printed sentence and every one missing `"wall"`.

    Seventeen files is too many to keep agreeing by hand, so this is the
    check that stops the eighteenth. It is a **textual** test, deliberately:
    the fault is somebody writing the words out again, and that is visible
    in the source where it is invisible at runtime -- all the spellings
    behave identically until a wall row fires.

    **Order-insensitive**, because one of the twelve was
    `("area_burst", "close_burst", "close_blast")` -- the same three in a
    different order, which a substring match would have missed.

    The neighbouring tuples are **not** this and must stay apart, which is
    why the test is for exactly these three members and nothing wider:
    `("melee", "close_burst", "close_blast")` is the melee-reach question a
    dozen rows ask, and `("ranged", "area_burst", "wall")` is "a line aimed
    away from you", which excludes close bursts for a reason. Both are
    listed in `dsl.AREA_OR_CLOSE`'s own note.
    """
    import ast as _ast

    want = {"close_burst", "close_blast", "area_burst"}
    out = []
    for path in _asked_for():
        try:
            tree = _ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in _ast.walk(tree):
            if not isinstance(node, (_ast.Tuple, _ast.List, _ast.Set)):
                continue
            words = {
                e.value for e in node.elts
                if isinstance(e, _ast.Constant) and isinstance(e.value, str)
            }
            if words == want and len(node.elts) == 3:
                out.append((
                    f"{path}:{node.lineno}",
                    "spells AREA_OR_CLOSE out instead of importing it, and"
                    " so omits `\"wall\"`",
                ))
    return out


def _dead_terrain_labels() -> list[tuple[str, str]]:
    """A difficult-terrain label nobody uses, or one nobody can waive.

    The set is closed so `c.ignores_difficult(kind=)` can refuse a word no
    square carries -- #598, where 29 calls named one and each waived nothing
    while reading as a finished row. A closed set has its own failure mode:
    the cheapest way to silence the raise is to add the word, and then the
    set stops meaning anything.

    So every entry must be **used by somebody**. Two legitimate kinds:

    * written by `c.zone(difficult=...)`, which is the five words any zone
      lays today -- `forest`, `ice`, `rubble`, `water`, `web`;
    * waived by `c.ignores_difficult`, which is the words the *cards* print.
      Those are correct clauses waiting for a map that makes that ground,
      which is a different thing from a typo and is why both halves belong
      in the set.

    An entry in neither is dead weight, and this says so by name. It does
    **not** fault a label that is waived but never written: that is the
    honest state of a card whose ground nothing creates yet, and faulting it
    would push an author to delete a correct clause.
    """
    import ast as _ast

    from combat_engine.engine.cast import DIFFICULT_LABELS, _is_terrain_label

    # **A census cannot be taken over part of the tree, and this one was.**
    # "Nobody writes it and nobody waives it" is a question about every
    # content file, and `_asked_for()` returns only the files named -- so
    # `lint.py <one file>` reported **every entry in the set** as dead
    # weight. 20 to 22 phantom faults and an exit code of 1, on the exact
    # invocation `content/CLAUDE.md` tells a parallel content agent to use,
    # while the tree-wide run was clean. The narrower the run, the redder
    # the instrument: the answer did not degrade, it inverted.
    #
    # So it declines to answer rather than answering wrongly. `check.py`
    # runs `lint.py` with no paths, which is where the question belongs and
    # where it is still asked. #640.
    #
    # The fault text is what made it dangerous rather than merely noisy --
    # "drop it, or write the row that needs it" invites an agent who trusts
    # its tooling to delete 20 live entries from the closed vocabulary that
    # makes `c.ignores_difficult(kind=)` able to refuse a word at all, which
    # is #598's entire mechanism.
    if _ONLY:
        return []

    written: set[str] = set()
    waived: set[str] = set()
    #: Where each written label was laid, so the inverse fault below can name
    #: the row rather than only the word.
    laid: dict[str, str] = {}
    for path in _asked_for():
        try:
            tree = _ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in _ast.walk(tree):
            if not isinstance(node, _ast.Call):
                continue
            f = node.func
            if not isinstance(f, _ast.Attribute):
                continue
            if f.attr == "ignores_difficult":
                word = None
                if node.args and isinstance(node.args[0], _ast.Constant):
                    word = node.args[0].value
                for kw in node.keywords:
                    if kw.arg == "kind" and isinstance(kw.value, _ast.Constant):
                        word = kw.value.value
                if isinstance(word, str):
                    waived.add(word.lower())
                else:
                    # **A word fed through a loop variable, which is how six
                    # files say a printed line naming three sorts of ground:
                    # `for kind in ("rubble", "uneven stone", ...)`.** The
                    # first draft read literal arguments only and reported
                    # four real labels as used by nobody. Every string in
                    # the enclosing function is taken rather than tracing
                    # the variable: this decides whether a vocabulary entry
                    # is dead, so a few extra words make it quieter and
                    # never wronger.
                    waived |= _strings_in(tree, node)
            elif f.attr in ("zone", "aura", "create"):
                for kw in node.keywords:
                    if (kw.arg == "difficult"
                            and isinstance(kw.value, _ast.Constant)
                            and isinstance(kw.value.value, str)):
                        word = kw.value.value.lower()
                        written.add(word)
                        laid.setdefault(word, f"{path.name}:{node.lineno}")

    return [
        (label, "in DIFFICULT_LABELS but no zone writes it and no row waives it")
        for label in sorted(DIFFICULT_LABELS - written - waived)
    ] + [
        # **The same fault inverted, and the worse of the two.** Above: a
        # vocabulary entry nobody uses, which is dead weight. Here: ground a
        # zone really lays that `c.ignores_difficult` would **raise** on, so
        # nothing can ever be exempt from it and the card's qualifier is
        # inert. #598 closed the reader against an unknown word and left the
        # writer taking any string, which is how a row came to write a
        # movement trait's own printed name -- `f2700`'s -- into the field
        # that says what the ground **is**. The *exemption condition* in
        # place of the terrain: it reached the tree on `m5757a3` and hid the
        # patch from the six rows that waive `"ice"`. #650.
        (label, f"is laid by a zone ({laid[label]}) but is no sort of going,"
                " so `c.ignores_difficult` raises on it and nothing can ever"
                " be waived from that ground")
        for label in sorted(written)
        if not _is_terrain_label(label)
    ]


#: A `pre_empt` target that is not a `@power` row. The word is read by a
#: **function of that name** instead -- `manoeuvre:bull_rush` is answered by
#: `Cast.bull_rush`, which does `self.instead_of("push", ...)`. Checked
#: rather than waived: the pairing still has to be found, just one hop
#: further out.
_MANOEUVRE = re.compile(r"^manoeuvre:(\w+)$")


def _clause_words() -> tuple[list[tuple[str, str, str, int]], int, int]:
    """Every `c.pre_empt(ref, what, ...)` whose `what` nobody reads back.

    `c.pre_empt(ref, what, clause)` is the write half and
    `c.instead_of(what, default)` inside `ref`'s own body is the read half,
    and **the word is free text on both sides**. So registering `"extra_hp"`
    against a row whose body asks for `"extra_hitpoints"` lands the effect,
    puts the entry on the action menu so a player sees the choice, and then
    runs nothing when it is picked.

    That is the `drawable-and-inert` fault the tree has been bitten by
    before, caused by a typo, and the audit cannot see it: the feat has a
    body, it fires, and an effect is laid. `c.bonus(once=)` got a refusal
    gate for the same risk after five keys were silently mis-spent. #741,
    #544.

    **A check rather than a registry of valid words**, deliberately: a
    hand-kept list would be wrong by the second week, which is the lesson
    `vocab.py` was built from. The vocabulary here is whatever the rows
    actually read.

    Three ways a registration is satisfied, in order:

    * the row's **own** body reads the word;
    * a function the row's body **calls** reads it, because a row may hand
      the clause off to a helper;
    * the ref is `manoeuvre:<name>` and a function named `<name>` reads it.
      Not a waiver -- the pairing is still found, one hop out, and
      `Cast.bull_rush` really does `instead_of("push", ...)`.

    Returns the faults, the number of sites checked, and the number it could
    **not** read statically -- a registration whose ref or word is an
    expression rather than a literal. Those are reported rather than passed
    over, which is `types.py`'s rule about the files it swept past: a reader
    who knows this check exists must not read its absence as a pass.
    """
    import ast
    from collections import defaultdict

    def literal(node: ast.expr | None) -> str | None:
        """The string a node is, or None. `ast.Constant.value` is a union of
        every literal type, so narrowing it here keeps every caller honest
        rather than asserting `str` at eight sites."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        return None

    reads: dict[str, set[str]] = defaultdict(set)   # word -> function names
    declares: dict[str, str] = {}                   # ref -> function name
    calls: dict[str, set[str]] = defaultdict(set)   # function -> names called
    regs: list[tuple[str, str, str, int, bool]] = []
    unreadable = 0

    for path in sorted((ROOT / "src" / "combat_engine").rglob("*.py")):
        try:
            tree = ast.parse(path.read_text())
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for dec in node.decorator_list:
                    if not isinstance(dec, ast.Call) or not dec.args:
                        continue
                    named = literal(dec.args[0])
                    if named is not None:
                        declares[named] = node.name
                for inner in ast.walk(node):
                    if not isinstance(inner, ast.Call):
                        continue
                    if isinstance(inner.func, ast.Name):
                        calls[node.name].add(inner.func.id)
                    elif isinstance(inner.func, ast.Attribute):
                        calls[node.name].add(inner.func.attr)
                        if inner.func.attr not in ("instead_of", "instead_of_now"):
                            continue
                        word = literal(inner.args[0]) if inner.args else None
                        if word is not None:
                            reads[word].add(node.name)
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "pre_empt"):
                ref = literal(node.args[0]) if node.args else None
                what = literal(node.args[1]) if len(node.args) > 1 else None
                # **Keyed on a weapon rather than a row (#928).** Such a
                # registration passes `ref=""` on purpose, so the row-owner
                # lookup below cannot speak for it and reported it as "that
                # ref declares no row". Recorded here so the pairing can ask
                # the right question instead of the wrong one.
                # **Present, not literal.** This required
                # `literal(kw.value) is not None`, so a registration
                # whose weapon is computed -- `weapon=bow.ref`, which
                # `i2730p1` does because it looks the bow up on the
                # board -- was not recognised as weapon-keyed and fell
                # through to the row-owner lookup, which then reported
                # the deliberate `ref=""` as "declares no row". Whether a
                # registration is keyed on a weapon does not depend on
                # *which* weapon, so the value is not asked about. The
                # typo check below is unchanged and is the one that
                # matters. #1555.
                by_weapon = any(kw.arg == "weapon" for kw in node.keywords)
                if ref is not None and what is not None:
                    regs.append((ref, what, str(path), node.lineno, by_weapon))
                else:
                    unreadable += 1

    faults: list[tuple[str, str, str, int]] = []
    for ref, what, where, line, by_weapon in regs:
        at = f"{where}:{line}"
        readers = reads.get(what, set())
        if not readers:
            faults.append((ref, what, at, 0))
            continue
        # **A weapon-keyed registration is paired by the word alone**, and
        # that is the whole of what it claims: it is deliberately *not*
        # keyed to one row, so there is no owner to look up and no single
        # body that must read it. The `not readers` test above is still the
        # one that matters -- it is what catches the typo this check exists
        # for -- and it has already run. #928.
        if by_weapon:
            continue
        found = _MANOEUVRE.match(ref)
        if found:
            if found.group(1) not in readers:
                faults.append((ref, what, at, 2))
            continue
        owner = declares.get(ref)
        if owner is None:
            faults.append((ref, what, at, 1))
        elif owner not in readers and not readers & calls.get(owner, set()):
            faults.append((ref, what, at, 3))
    return faults, len(regs), unreadable


def _lends_nobody_asks_for() -> list[tuple[str, str, str]]:
    """`c.lend_augment("pNNN", …)` pointing at a row that never asks.

    The verb hands a power an Augment option its own card does not print,
    and its docstring states the obligation plainly: the lent-to row must
    call `augment.lent(c)` or **the lend is a modifier nothing consults**.

    That is a silent failure in every direction. The feat has a real body,
    so it is not SILENT; `audit.py` fires it alone and sees a modifier laid,
    so it reports the row firing and doing something; the power still works,
    because the missing call is an absence; and `blocked.py` counts no owed
    work. `f3170` sat in exactly that state -- marked for a verb that had
    existed for weeks, while the thing actually missing was one line in
    `p10440`.

    Same reasoning as `_dangling_implementations` above and the same scope:
    both halves of the pair are always content, so the walk is content.

    Read off the registry rather than by grepping file names, because four
    of the five lent-to powers live in modules whose names do not contain
    their ref -- a grep for the power would have missed them and the check
    would have been quietly green.
    """
    import inspect

    import combat_engine.content  # noqa: F401
    from combat_engine.engine.dsl import REGISTRY

    out = []
    for ref, row in sorted(REGISTRY.items()):
        try:
            lender = inspect.getsource(row.body)
        except _UNREADABLE:
            continue
        for host, wide in _lend_calls(lender):
            if wide:
                # **A class lend has a different obligation and a
                # different reader.** `every=True` names a class, so there
                # is no row to look up and no row to check for a `lent(c)`
                # call: the read is in `augment()`, which every augmentable
                # body already goes through. What can still be silently
                # dead is the class name and the printed description -- a
                # lend to a class no row declares, or to one whose rows
                # none of them answer, is the same modifier-nobody-consults
                # fault aimed one level up.
                if not _class_can_be_lent_to(host):
                    out.append((
                        ref, host,
                        "no declared row is an augmentable at-will attack"
                        " power of that class, so the lend reaches nothing",
                    ))
                continue
            target = REGISTRY.get(host)
            if target is None:
                out.append((ref, host, "names a row that is not declared"))
                continue
            try:
                asked = inspect.getsource(target.body)
            except _UNREADABLE:
                continue
            # The call, not the import: `general_o.py` imports `lent` once
            # for a module of rows and all but one of them never call it.
            if "lent(c)" not in asked:
                out.append((ref, host,
                            "that row never calls `augment.lent(c)`, so the"
                            " lend is a modifier nothing consults"))
    return out


#: The ref a `c.lend_augment(` call lends to. First argument, a literal in
#: every call in the tree -- a computed one would belong to a different
#: check, since there would be nothing to resolve at lint time.
_LENDS = re.compile(r'c\.lend_augment\(\s*"([^"]+)"')


def _lend_calls(src: str) -> list[tuple[str, bool]]:
    """Every `c.lend_augment` call in a body, and whether it lends to a class.

    **`every=True` cannot be read off the first argument**, which is all
    `_LENDS` captures, and the two kinds of lend have opposite obligations
    -- so the flag is found by scanning to the call's own closing paren
    rather than by widening the pattern. A call spans five lines in every
    one of these rows, and a pattern reaching across them would also reach
    into the *next* call.
    """
    out = []
    for m in _LENDS.finditer(src):
        depth, i = 0, src.index("(", m.start())
        while i < len(src):
            if src[i] == "(":
                depth += 1
            elif src[i] == ")":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        out.append((m.group(1), "every=True" in src[m.start():i]))
    return out


def _class_can_be_lent_to(name: str) -> bool:
    """Does any declared row answer "your <class> at-will attack powers
    that are augmentable"?

    The same clause `augment._lenders` tests at play time, asked at lint
    time of the whole registry. Written as a separate function rather than
    imported from it because the two ask it of different things -- one row
    there, every row here -- and a shared helper would have to take a
    `Power` the content side does not hold.
    """
    import combat_engine.content  # noqa: F401
    from combat_engine.engine.dsl import REGISTRY
    from combat_engine.engine.types import Keyword, Usage

    return any(
        row.cls == name
        and row.usage is Usage.AT_WILL
        and row.attack is not None
        and Keyword.AUGMENTABLE in (row.keywords or ())
        for row in REGISTRY.values()
    )


def _gates_on_nothing() -> list[tuple[str, str, str]]:
    """Content **comparing** against a ref that no declared row can produce.

    `f3798` is why this exists. Its trigger predicate asked
    `ev.trigger.power == "p4807"`, and `p4807` is the compendium's second
    id for a card this tree declares as `cf:barbarian-f2c0` -- so the
    comparison was False for every event the row ever saw, the use it
    hands back was never handed back, and the row carried **no marker**,
    so it reported finished for as long as it existed.

    **A comparison, not a mention, and that distinction is the whole
    check.** 23 ref-shaped literals in `content/` name nothing declared
    and only one of them is a fault:

    * nine sit in a `todo=`/`dropped=` marker, which is the *correct* way
      to say "this gates on a row nobody has written" -- `f2817` does
      exactly that for `rt:r16-t1` and its docstring is a model of it;
    * eleven are the keys of a choice table in `feats/general_c.py`,
      offered to a player rather than matched against an event;
    * one is an f-string prefix;
    * one was `f3798`.

    A walk over mentions would be twelve waivers for one catch, which is
    the shape `leaks.py`'s over-broad name search was and the reason
    `--cited` replaced it. A walk over comparisons is one catch and no
    waivers, because none of the legitimate twenty-two is a comparison.

    **The first version of this walked only decorated row bodies and the
    plant test caught it**: putting `p4807` back left the check green,
    because the predicate is an undecorated module-level helper and the
    constant is module-level too. A row's trigger reaches code the row
    does not lexically contain, so per-row attribution was the wrong
    frame -- the file is.

    Content-scoped on purpose and written out rather than taken from
    `_asked_for()`, for `_dangling_implementations`'s reason: #546 is a
    differently-scoped check that inherited that default and misses a
    live fault because of it.
    """
    import ast

    import combat_engine.content  # noqa: F401
    from combat_engine.engine.dsl import REGISTRY

    declared = set(REGISTRY)
    out = []
    for path in sorted((ROOT / "src/combat_engine/content").rglob("*.py")):
        text = path.read_text()
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        # Constants compared against, plus the module-level names bound to
        # a ref-shaped literal -- `_BURN_A_RAGE = "p4807"` then
        # `ev.power == _BURN_A_RAGE` is the same fault one indirection away,
        # and is how this file was written after the fault was fixed.
        aliases: dict[str, tuple[str, int]] = {}
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                    and _REF_SHAPE.fullmatch(node.value.value)):
                aliases[node.targets[0].id] = (node.value.value, node.lineno)

        # `bound=aliases` rather than closing over it: the dict is rebuilt
        # per file inside the loop, and a closure over a loop variable is
        # the B023 ruff refuses -- rightly, since a later file's dict would
        # be the one consulted.
        def named(side: ast.expr,
                  bound: dict[str, tuple[str, int]] = aliases,
                  ) -> tuple[str, int] | None:
            if (isinstance(side, ast.Constant) and isinstance(side.value, str)
                    and _REF_SHAPE.fullmatch(side.value)):
                return side.value, side.lineno
            if isinstance(side, ast.Name) and side.id in bound:
                return bound[side.id][0], side.lineno
            return None

        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            for side in (node.left, *node.comparators):
                found = named(side)
                if found and found[0] not in declared:
                    out.append((path.name, found[0], f"line {found[1]}"))
    return out


#: A ref as this tree spells one, anchored at both ends.
#:
#: Anchored because a label is not a ref and the two look alike at the
#: front: `c.dice_for("cf:warlock-f4 damage")` opens with a ref and is a
#: modifier key. `x5_23` and its family are deliberately absent -- those are
#: the opaque shared-ability tokens, which name no row by design, and
#: including them put 16 sites of `c.contract()` into the first measurement.
#:
#: **A bare `m\d+` is a creature and not a row**, which is the second thing
#: the measurement corrected. Most monsters have no hand-written ability
#: rows, so a predicate asking "is that an `m3787`" is ordinary and
#: undeclared is its normal state -- all three the first draft reported are
#: in the `monster` table. An *ability* row carries a letter after the
#: digits (`m6233a3`, `m1932c0a1`) and is declared or it is nothing, so that
#: is the form this matches.
_REF_SHAPED = re.compile(
    r"^(?:[pfi]\d+[a-z0-9]*|m\d+[a-z][a-z0-9]*|(?:cf|rt):[\w-]+)$")

#: **Verbs whose first argument has to be a row this tree declares.** Two,
#: and the shortness is the point -- see `_dead_ref_handoffs`.
#:
#: Not derived by introspection, though that was tried and the measurement
#: is why it is not: 41 `Cast` methods take a first parameter called `ref`,
#: `power` or `row`, and walking all of them reports **70 sites**, 67 of
#: them `c.summon()`. A summoned creature's ref comes out of `game.db` and
#: most monsters have no hand-written ability rows at all, so "undeclared"
#: is its normal state. The same is true of `c.carrying` and `c.give` on an
#: item. Those verbs take a *database entity*; these two take a *row*.
_HANDS_OFF_A_ROW = {
    "grant_row": "hands the row to a creature, which then holds nothing",
    "use_power": "runs the row, so the whole printed Effect does nothing",
}


def _dead_ref_handoffs() -> list[tuple[str, str, str, str]]:
    """Content **handing** a ref that no declared row can answer to.

    `_gates_on_nothing` is the sibling of this and reads *comparisons*. Its
    docstring argues, correctly, that a walk over mere **mentions** would be
    twelve waivers for one catch. This is the third category: a ref in the
    argument position of a verb that consumes a row, which is a *use* and
    not a mention, and which that check cannot see.

    **`#1043` is why it exists, and it cost 140 events of play.** Retiring
    two duplicate declarations left four live references to the dead refs.
    The comparison walk named one:

        implement_b.py   ev.power != "p6855"              caught
        general_r.py     c.grant_row(ref, ...) in a loop  missed
        implement_b.py   c.use_power("p6855", ...)        missed
        warlock.py       _used("p2263") inside a Trigger  missed

    `f3633` grants `("p6855", "cf:warlock-f1c12")` -- a feat handing its
    holder a card that no longer existed. `replay` fell 1322 -> 1182 events
    on one fixture, which reads exactly like an intended draw change and was
    taken for one.

    **Three resolutions, because the fault arrived through the third.** A
    literal; a module-level name bound to one, which is the indirection
    `_gates_on_nothing` already handles for comparisons; and a loop variable
    over a tuple of literals, which is the idiom for "grants these" and is
    what `f3633` does.

    A `Trigger(...)` is walked whole rather than by predicate name. The
    helper is per-file -- `_used` in one, something else in the next -- so
    naming them would be a list that rots, where "a ref-shaped literal
    anywhere inside a Trigger constructor" is a property of the shape. A
    predicate matching a ref nothing declares never fires, and the row
    reports no fault and no event: nothing distinguishes it from a trigger
    whose moment did not arrive.

    **Zero findings when written**, on the same tree, which is the evidence
    the scope is right: the check needs no waivers, exactly as its sibling
    needs none. #1052.
    """
    import ast

    import combat_engine.content  # noqa: F401
    from combat_engine.engine.dsl import REGISTRY

    declared = set(REGISTRY)
    out: list[tuple[str, str, str, str]] = []
    for path in sorted((ROOT / "src/combat_engine/content").rglob("*.py")):
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        alias: dict[str, str] = {}
        bundles: dict[str, list[str]] = {}
        for node in tree.body:
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)):
                continue
            name = node.targets[0].id
            if (isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)):
                alias[name] = node.value.value
            elif isinstance(node.value, ast.Tuple | ast.List):
                vals = [e.value for e in node.value.elts
                        if isinstance(e, ast.Constant)
                        and isinstance(e.value, str)]
                if vals:
                    bundles[name] = vals

        # **A loop variable is resolved by scope, not pooled by name.**
        # Pooling was the first draft and it misattributes: `for ref in A`
        # and `for ref in B` in one file gave every `c.grant_row(ref)` site
        # the union of A and B, so a call in the second loop could be
        # blamed for a dead ref in the first. Over-reporting rather than
        # under, but a gate that names the wrong line is a gate somebody
        # learns to discount. Each `For` is walked with its own binding.
        loops: dict[int, tuple[str, list[str]]] = {}
        for node in ast.walk(tree):
            if not (isinstance(node, ast.For)
                    and isinstance(node.target, ast.Name)):
                continue
            if isinstance(node.iter, ast.Tuple | ast.List):
                vals = [e.value for e in node.iter.elts
                        if isinstance(e, ast.Constant)
                        and isinstance(e.value, str)]
            elif isinstance(node.iter, ast.Name):
                vals = bundles.get(node.iter.id, [])
            else:
                vals = []
            if vals:
                for inner in ast.walk(node):
                    loops[id(inner)] = (node.target.id, vals)

        # `alias` and `loops` are bound as defaults rather than captured:
        # they are rebuilt per file in the enclosing loop, and a closure
        # over them reads whichever file happened to be last. Harmless as
        # written, since the call is in the same iteration, and `ruff`'s
        # B023 is right that it is one edit away from not being.
        def candidates(
            arg: ast.expr,
            call: ast.Call,
            alias: dict[str, str] = alias,
            loops: dict[int, tuple[str, list[str]]] = loops,
        ) -> list[str]:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                return [arg.value]
            if isinstance(arg, ast.Name):
                if arg.id in alias:
                    return [alias[arg.id]]
                bound = loops.get(id(call))
                if bound is not None and bound[0] == arg.id:
                    return bound[1]
            return []

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            # A verb that consumes a row.
            if (isinstance(node.func, ast.Attribute)
                    and node.func.attr in _HANDS_OFF_A_ROW and node.args):
                for value in candidates(node.args[0], node):
                    if _REF_SHAPED.match(value) and value not in declared:
                        out.append((path.name, value, f"line {node.lineno}",
                                    f"c.{node.func.attr}() {_HANDS_OFF_A_ROW[node.func.attr]}"))
            # A trigger's **predicate**, and only that.
            #
            # **Not the whole `Trigger(...)`, which was the first draft and
            # was wrong.** `Trigger(event, predicate, text)` carries printed
            # text in its third argument, and that text names other
            # creatures *by ref* -- which is the one rule this repo has, not
            # a fault. Walking the call whole reported `m3787` and `m4168`
            # sitting in trigger prose as dead hand-offs. The predicate is
            # the only argument whose refs have to resolve.
            if isinstance(node.func, ast.Name) and node.func.id == "Trigger":
                where = list(node.args[1:2])
                where += [kw.value for kw in node.keywords
                          if kw.arg in ("when", "pred")]
                for arg in where:
                    for inner in ast.walk(arg):
                        if (isinstance(inner, ast.Constant)
                                and isinstance(inner.value, str)
                                and _REF_SHAPED.match(inner.value)
                                and inner.value not in declared):
                            out.append((path.name, inner.value,
                                        f"line {node.lineno}",
                                        "a declared trigger's predicate,"
                                        " so it never fires"))
    return out


#: Rows whose `Hit`/`Miss` trigger names a ref that cannot emit one. A
#: baseline that may shrink and must not grow, the shape `flat_damage.json`
#: and `suppressions.json` above use. `#1409`.
DEAD_HIT_TRIGGERS = ROOT / "scripts" / "fixtures" / "dead_triggers.json"


def _hit_triggers_on_attackless() -> dict[str, int]:
    """Rows waiting on the `Hit` of a power that has no attack line.

    `#1409`. A row declaring `Trigger(Hit, _hit_with("<ref>"))` waits for a
    `Hit` carrying that ref, and a power with `attack=None` never calls
    `resolve.attack`, so no `Hit` ever carries it. The trigger is dead in
    play, not only on a board -- and nothing could see it, because the row
    fires on its other clauses and audits green.

    The sibling of `_dead_triggers` above, which asks whether the
    predicate reads a field the **event** lacks. This asks whether the
    **ref** can produce the event at all.

    **The ref is usually in the predicate's closure, not its source**,
    which is why `#1409` counted 7 and the tree holds 19:
    `_hit_with("p1450")` builds a closure over the string, so
    `inspect.getsource` of the returned function shows `ev.power in refs`
    and no ref at all. Both are read here.

    Two exclusions, each measured rather than assumed:

    * **a row naming ITSELF** is not this fault -- `f761`, `m82a5` and ten
      others close over `c.ref` to ask *"was it me"*, and an attackless
      trait asking that is correct. Twelve of the 31 first found were
      that;
    * **a bare `m<id>`** is a stat block rather than a power, so
      `m1012a3` comparing against `m1012` is asking about a creature.
      Five more.
    """
    import dataclasses  # noqa: F401
    import sys as _sys

    _sys.argv = _sys.argv[:1]
    import combat_engine.content  # noqa: F401
    from combat_engine.engine.dsl import REGISTRY

    power_ref = re.compile(
        r"^(?:x_)?(?:p\d+[a-z]*\d*|m\d+(?:c\d+)?a\d+|i\d+[px]\d+"
        r"|f\d+b?|cf:[\w-]+)$")
    out: dict[str, int] = {}
    for ref, declared in sorted(REGISTRY.items()):
        for trig in (getattr(declared, "triggers", None) or ()):
            if getattr(trig.event, "__name__", "") not in ("Hit", "Miss"):
                continue
            when = getattr(trig, "when", None)
            if when is None:
                continue
            for name in sorted(_refs_compared_to_power(when)):
                if not power_ref.fullmatch(name) or name == ref:
                    continue
                other = REGISTRY.get(name)
                if other is None or getattr(other, "attack", None) is None:
                    out[ref] = out.get(ref, 0) + 1
    return out


#: `ev.power` read as an attribute or through `getattr`, as one side of a
#: comparison, with the **other** side captured.
_POWER_CMP = re.compile(
    r"""(?:\.power\b|getattr\([^,)]+,\s*['"]power['"][^)]*\))"""
    r"""\s*(?:==|!=|in\b|not\s+in\b)\s*([^\n:]*)"""
    r"""|([^\n=!<>]*?)\s*(?:==|!=|in\b|not\s+in\b)\s*"""
    r"""(?:[\w.]*\.power\b|getattr\([^,)]+,\s*['"]power['"][^)]*\))"""
)

_REF_STRING = re.compile(r"""['"]((?:x_)?[\w:-]+)['"]""")


def _refs_compared_to_power(when: object) -> set[str]:
    """Ref-shaped strings this predicate tests the event's **power**
    against. Empty when it never looks at `power` at all.

    **Every string in the predicate's source was being collected, and 25
    of the 33 live findings were names used for something else.** The
    walk above asks "can this ref emit a Hit", which is only a question
    about a ref the predicate compares to `ev.power`. The three other
    things a ref does inside a trigger predicate all have `attack=None`
    legitimately:

    * `"<ref>" not in known.all` -- do I hold that feature. The six
      bladespells, 12 refs, with `p14285` as an effect label beside it.
    * `ref not in result.rerolled_by` -- did that power make me roll
      again. The whole reroll family: `f761`, `f1522`, `f1524`, `f2753`,
      `f2846`, `f2849`, `f3001`, `f1145`, `f1162`.
    * `e.label == "<ref>"` -- is that power's hold standing. `p3877b`
      and `p5192b`.

    A racial power that forces a reroll **has** no attack line, and a
    feat answering that reroll is written exactly right; the old walk
    called all eleven of them dead. So the finding was 4x its true size,
    and the eight that survive are each a real dead trigger.

    Three shapes have to be read, each learned from a row the first
    narrowing lost:

    * `ev.power == "<ref>"` -- the ordinary one;
    * `getattr(ev, "power", "") == "<ref>"` -- `m1798a2`, which an
      `ast.Attribute` test alone does not see;
    * a **lambda** declared inside `@power(...)` -- `f203`. Its
      `inspect.getsource` is the decorator call, which does not parse
      standalone, so `ast.parse` raises `SyntaxError` and the row
      vanishes silently. That is why this reads the source with a regex
      rather than walking a tree.

    The closure is still read -- it is where `_hit_with("p1450")` keeps
    its ref and 13 findings are only visible there -- but **only when
    the source compares `power` at all.** That is the fix in one
    sentence: a closure's strings mean "the power this waits for" only
    in a predicate that asks about the power.

    Combinators are recursed through `parts`, for `_predicates`' reason:
    `both(...)` and `either(...)` return a `check` closure whose own
    source is the combinator in `triggers.py` and compares nothing.
    """
    import inspect

    parts = getattr(when, "parts", None)
    if parts:
        return {n for part in parts for n in _refs_compared_to_power(part)}
    try:
        # `when` is annotated `object` here because a predicate may be
        # any callable; `getsource` takes the narrower union. The house
        # idiom for exactly this, two uses in `audit.py` already.
        src = inspect.getsource(when)  # ty: ignore[invalid-argument-type]
    except (OSError, TypeError):
        return set()
    named: set[str] = set()
    compares = False
    for left, right in _POWER_CMP.findall(src):
        compares = True
        for side in (left, right):
            named |= set(_REF_STRING.findall(side))
    if not compares:
        return set()
    for cell in (getattr(when, "__closure__", None) or ()):
        held = cell.cell_contents
        if isinstance(held, str):
            named.add(held)
        elif isinstance(held, (tuple, list, set, frozenset)):
            named |= {x for x in held if isinstance(x, str)}
    return named


def _trigger_crosses_a_class() -> list[tuple[str, str, str, list[str]]]:
    """A trigger waiting on a power of a class the card never mentions.

    `#1409`'s gate asks whether a trigger's ref **can** emit the event.
    This asks whether it is the **right ref**, which is the fault that
    gate cannot see: a wrong ref with an attack line of its own is
    invisible there, because the trigger is perfectly capable of firing
    and simply never will.

    `f1856` is the worked case and the reason this exists. It waited on
    `p1235` -- a *wizard* interrupt -- where its card names `p5389`, the
    shaman at-will it is about. It was caught only because `p1235`
    happens to be attackless as well; had the wrong ref been a wizard
    row with an attack line, nothing in the tree would have looked.

    So the question is narrow on purpose: the row's own printed spec
    names at least one ref, every one of those belongs to some class,
    and the trigger is waiting on a ref belonging to **none of them**.
    Measured over the whole tree: **0 findings**, so this needs no
    baseline and any finding is a fault.

    **The class test does all the work, and a hand-written exclusion
    beside it turned out to be dead code.** Comparing *ref lists*
    reports **38**; adding the class test alone takes that to 0. The 38
    are two legitimate shapes and the class answers both:

    * **A monster row reaching its own stat block.** `m157a3`'s card
      prints *"the m157 misses an enemy with longsword"* -- a weapon
      **name**, which localisation strips, so there is no ref for the
      author to have matched and `m157a0` (the creature's basic attack)
      is the correct resolution. Five rows, each right. A monster
      ability carries `cls=""`, so none of them crosses anything.
    * **A family expansion.** `f3580` waits on twelve rows where its
      card names one, because the card names a family; all thirteen
      carry `cls="r33"` -- `Power.cls` holds a **race** ref there, not a
      class -- so the family is inside one `cls` by construction. Same
      for the `f3531`-`f3534` group.

    A `wanted.startswith("m") and ref.startswith(stem)` guard was
    written for the first case and then **planted**: removing it left
    the finding count at 0 and every assertion in
    `drivers.trigger_on_the_wrong_card` green. It was excluding rows the
    class test had already excluded, so it is gone -- `content/CLAUDE.md`'s
    own standard, that a verdict unchanged by a plant is not evidence,
    applied to a guard instead of an assertion.

    So the one idea here is: an author expanding a family stays inside
    its `cls`, and an author reaching for the wrong card leaves it.
    """
    import re as _re
    import sys as _sys

    _sys.argv = _sys.argv[:1]
    import combat_engine.content  # noqa: F401
    from combat_engine import db
    from combat_engine.engine.dsl import REGISTRY

    ref_in_text = _re.compile(
        r"\b((?:x_)?(?:p\d+[a-z]*\d*|m\d+(?:c\d+)?a\d+|i\d+[px]\d+"
        r"|f\d+b?|cf:[\w-]+))\b")

    con = db.game()
    spec: dict[str, str] = {}
    for table in ("feat", "power", "item_block", "racial_trait",
                  "class_feature", "monster_power", "race", "associate",
                  "build_option"):
        try:
            for ref, txt in con.execute(f"SELECT ref, spec FROM {table}"):
                spec[ref] = txt or ""
        except Exception:        # a table without those two columns
            continue

    # **An empty `spec` reads as a clean tree, so say so instead.** Every
    # finding here needs the row's printed text, which comes out of the
    # built `game.db` -- a missing or half-built database gives no specs
    # and therefore no findings, which is indistinguishable from a pass.
    # Raised rather than returned, because a gate with no baseline has no
    # other way to be anything but green.
    if len(spec) < 1000:
        raise RuntimeError(
            f"only {len(spec)} printed spec(s) could be read out of"
            f" data/game.db, so this check would report clean by having"
            f" nothing to look at. Build the database first."
        )

    def cls_of(ref: str) -> str:
        row = REGISTRY.get(ref)
        return str(getattr(row, "cls", "") or "") if row is not None else ""

    out: list[tuple[str, str, str, list[str]]] = []
    for ref, declared in sorted(REGISTRY.items()):
        printed = spec.get(ref) or ""
        named = {n for n in ref_in_text.findall(printed) if n != ref}
        if not named:
            continue
        theirs = {cls_of(n) for n in named} - {""}
        if not theirs:
            continue
        for trig in (getattr(declared, "triggers", None) or ()):
            for wanted in sorted(_refs_compared_to_power(trig.when)):
                if (not ref_in_text.fullmatch(wanted) or wanted == ref
                        or wanted in named):
                    continue
                mine = cls_of(wanted)
                if mine and mine not in theirs:
                    out.append((ref, wanted, mine, sorted(theirs)))
    return out


def _dead_triggers() -> list[tuple[str, str, str, str]]:
    """Declared triggers that can never be true."""
    import dataclasses
    import sys

    sys.argv = sys.argv[:1]
    import combat_engine.content  # noqa: F401
    from combat_engine.engine.dsl import REGISTRY

    out = []
    for p in REGISTRY.values():
        for trig in p.triggers:
            fields = {f.name for f in dataclasses.fields(trig.event)}
            for name in _predicates(trig.when):
                want = PREDICATE_FIELDS.get(name)
                if want is None:
                    continue
                # A predicate that reads several fields is satisfied by any one
                # of a pair it treats as alternatives, and refused when it needs
                # both. `hits_me` wants an attacker *and* a target; `by_me`
                # takes an attacker or a source.
                if name == "hits_me":
                    ok = "target" in fields and bool({"attacker"} & fields)
                else:
                    ok = bool(set(want) & fields)
                if not ok:
                    out.append(
                        (p.ref, name, trig.event.__name__, ", ".join(sorted(fields)))
                    )
    return out


def _predicates(when: object, _depth: int = 0) -> list[str]:
    """Every named predicate inside one `when=`, unwrapping the combinators.

    **`both(...)` and `either(...)` return a closure called `check`**, so looking
    a predicate up by `__name__` skipped every trigger built with one -- 505 of
    them across the tree, which is most of the triggers there are. A level-7 wave
    wrote `about_me` on `Hit` eight times; the three bare ones went red and the
    five inside `both(...)` sailed through, and the agent found those by reading
    every trigger by hand.

    `triggers.both`/`either` hang their constituents on `check.parts` for this.
    Nested, because a combinator inside a combinator is legal and two rows do it.
    """
    parts = getattr(when, "parts", None)
    if parts and _depth < 4:
        return [n for part in parts for n in _predicates(part, _depth + 1)]
    return [getattr(when, "__name__", "")]


def _event_attrs_known() -> tuple[dict[str, set[str]], set[str]]:
    """What each event carries, and what the engine bolts on afterwards.

    Two sets, and the second is what makes this walk usable. **An event's
    declared fields are not its whole surface**: `resolve.py:384` sets
    `landed.result`, `:385` sets `landed.among`, `movement.py:175` sets
    `moved.kind_` and `expect.py:269-270` sets both on a rehearsed attack. So
    `Hit` has no `result` field and **18 rows read `ev.result` correctly**.

    The attached set is **derived** by scanning `engine/` for an attribute
    assignment rather than listed, and over-collects deliberately: a name this
    picks up spuriously only makes the walk quieter, while a name it misses is
    a false accusation against a working row. That is the opposite direction
    from `_common_words`' guard and for the opposite reason -- there the costly
    error is the hidden leak, here it is the wrong finding.
    """
    import dataclasses
    import re as _re

    from combat_engine.engine import events as _events

    declared: dict[str, set[str]] = {}
    for name in dir(_events):
        cls = getattr(_events, name)
        if isinstance(cls, type) and dataclasses.is_dataclass(cls):
            declared[name] = {f.name for f in dataclasses.fields(cls)} | set(dir(cls))

    attached: set[str] = set()
    for path in (ROOT / "src/combat_engine/engine").rglob("*.py"):
        for hit in _re.finditer(r"^\s*\w+\.(\w+)\s*=\s*[^=]", path.read_text(), _re.M):
            attached.add(hit.group(1))
    return declared, attached


def _event_attrs() -> list[tuple[str, str, str]]:
    """Reads of an attribute the watched event does not have and never gets.

    `_effect_attrs` one object over, and the same failure: a name spelled
    correctly against the wrong class. `scorecard.py` raised
    `'Dropped' object has no attribute 'ghost'` in a level-10 aura whose whole
    job is to react when an ally drops inside it -- so the handler could only
    ever crash -- and **`audit.py` reported that row `1 of 1 rows fire and do
    something`**, because the trait arms, the aura goes down, and nothing drops
    inside it on that board.

    `ghost` is declared on `TurnStart` and `TurnEnd` only and assigned in one
    place, `turns.py:425-426`, where a **dead** creature's turn is ticked so
    durations measured against it can end. A dead creature does not move and
    does not drop again, so `ev.ghost` on `Moved` or `Dropped` is meaningless
    as well as fatal: the clause comes out rather than getting a replacement.

    **Nested handlers are not walked through**, which cost two false
    accusations before it was fixed: these watchers nest, `ast.walk` descends
    into an inner `def`, and reads belonging to an inner `SavingThrow` handler
    were being charged to the outer `Hit` one. The sweep's number went 164 ->
    40 -> 7 -> 5 across three corrections, every earlier figure plausible and
    wrong, so the shape of each cut is recorded in `_event_attrs_known` and
    here rather than re-derived.
    """
    declared, attached = _event_attrs_known()

    def body_of(fn: ast.AST) -> list[ast.AST]:
        """This handler's own nodes, stopping at any nested callable."""
        out: list[ast.AST] = []
        stack = list(getattr(fn, "body", []))
        while stack:
            node = stack.pop()
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
            ):
                continue
            out.append(node)
            stack.extend(ast.iter_child_nodes(node))
        return out

    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            args = fn.args.args
            if len(args) != 1 or args[0].annotation is None:
                continue
            annotation = args[0].annotation
            event = annotation.id if isinstance(annotation, ast.Name) else None
            if event not in declared:
                continue
            known, bound = declared[event], args[0].arg
            for inner in body_of(fn):
                if (
                    isinstance(inner, ast.Attribute)
                    and isinstance(inner.value, ast.Name)
                    and inner.value.id == bound
                    and inner.attr not in known
                    and inner.attr not in attached
                ):
                    rel = path.relative_to(ROOT)
                    out.append(
                        (f"{rel}:{inner.lineno}", f"{bound}.{inner.attr}", event)
                    )
    return out


def _effect_fields() -> set[str]:
    """What an `Effect` actually carries, read off the dataclass."""
    import dataclasses

    from combat_engine.engine.durations import Effect

    return {f.name for f in dataclasses.fields(Effect)} | {
        n for n in dir(Effect) if not n.startswith("_")
    }


def _effect_attrs() -> list[tuple[str, str, str]]:
    """Reads of a field an `Effect` does not have.

    **`Effect.until` does not exist -- the duration field is `when`** -- and four
    rows across four files wrote `eff.until is When.SAVE_ENDS`. Every one raised
    `AttributeError` the moment its trigger fired, and every one looked finished:
    three were committed and `audit.py` reported them UNUSED, because the trigger
    they wait for is not one the board produces, so the raise never happened
    where anybody could see it. Proven both ways before this walk was written --
    the old spelling raises at `artillery_sa.py:464`, the new one rolls a
    `SavingThrow`.

    Exactly the `_dead_triggers` shape one object over: a name spelled correctly
    against the wrong class. The engine's own `CLAUDE.md` calls this component's
    failure mode *silently false* and says to read the event before reading a
    field off it; the same goes for an effect.

    Scoped to names bound by iterating `effects.of(...)`, which is how a row gets
    hold of one. A wider net would have to guess what every local is.
    """
    fields = _effect_fields()
    out = []
    for path in _asked_for():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.For) or not isinstance(node.target, ast.Name):
                continue
            if "effects.of" not in ast.unparse(node.iter):
                continue
            bound = node.target.id
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Attribute)
                    and isinstance(inner.value, ast.Name)
                    and inner.value.id == bound
                    and inner.attr not in fields
                ):
                    rel = path.relative_to(ROOT)
                    out.append(
                        (f"{rel}:{inner.lineno}", f"{bound}.{inner.attr}", "effect")
                    )
        # **`.result.<attr>` is the same trap on `AttackResult`.** A level-7 wave
        # wrote `ev.result.crit`, which raises: the field is `critical`, and
        # `c.crit` on `Cast` is a differently-named convenience that makes the
        # wrong spelling look familiar. It caught its own on a row whose trigger
        # does fire; a row whose trigger the board never produces would have
        # shipped, which is exactly how the four `eff.until` rows did.
        #
        # **Both spellings.** `ev.result.crit` is an attribute on an attribute;
        # `result = ...` then `result.crit` is an attribute on a local name, and
        # that is the commoner shape in this tree. The first version of this walk
        # only matched the former, so breaking a real line to test it produced
        # nothing -- the line was `bool(result and result.critical)`. Checked by
        # breaking it again afterwards.
        # **Reads only.** `result.blurred = True` *writes* an ad-hoc attribute,
        # which a dataclass allows, and a sibling row on the same stat block reads
        # it back with `getattr(..., "blurred", False)` -- a deliberate out-of-band
        # channel between two rows, not a mistake. Flagging the store called it
        # one. A read of a field that is not there is the thing that raises.
        for inner in ast.walk(tree):
            if not isinstance(inner, ast.Attribute):
                continue
            if not isinstance(inner.ctx, ast.Load):
                continue
            holder = inner.value
            looks_like_result = (
                isinstance(holder, ast.Attribute) and holder.attr == "result"
            ) or (isinstance(holder, ast.Name) and holder.id == "result")
            if looks_like_result and inner.attr not in _attack_result_fields():
                rel = path.relative_to(ROOT)
                out.append((f"{rel}:{inner.lineno}", f"result.{inner.attr}", "attack"))
    return out


@cache
def _attack_result_fields() -> frozenset[str]:
    """What an `AttackResult` carries, read off the dataclass."""
    import dataclasses

    from combat_engine.engine.resolve import AttackResult

    return frozenset(
        {f.name for f in dataclasses.fields(AttackResult)}
        | {n for n in dir(AttackResult) if not n.startswith("_")}
    )


# **A check lived here and was deleted; #382.** It flagged a row waiting on
# `ConditionApplied`/`ConditionEnded` for a condition a relation mirrors -- a
# grab, a mark, a domination -- on the grounds that `Relations.set` wrote onto
# `Conditions` in silence and announced only `RelationSet`, so such a row was
# armed, read correctly and could never fire.
#
# That was true. It was then **fixed in the engine** and this was not updated:
# `relations._apply_condition` is now titled "Move the condition a relation
# mirrors, *and say so*", and its docstring is the record of the fix, including
# that clearing had been silent the same way. Driven on a board, a `c.grab`
# emits `ConditionApplied: grabbed` beside `RelationSet`, so a row declared the
# obvious way does fire.
#
# It was not dormant when removed -- it fired on a level-11 lurker row and the
# author re-aimed a working row to satisfy it. So it was spending author
# attention to move rows off a pattern that works, and teaching a false fact
# about the engine while it did it. `_context_keys` below is the argument:
# a checker that cries wolf is worse than no checker. The derivation read the
# right table; the conclusion drawn from it went stale.
#
# Do not re-add it without first checking whether `_apply_condition` still
# announces. If that ever stops being true, the check is right again.


def _rows(
    tree: ast.Module,
) -> list[tuple[int, int, str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Every `@power("ref", ...)` function, with the lines it spans.

    **The return type names the node it really yields**, which it did not:
    it said `ast.AST`, and the loop below only ever appends a node it has
    already `isinstance`-checked as a function. Every caller then reads
    `.body` or `.decorator_list` off it, and `ty` reported each of those as
    an `unresolved-attribute` on `AST` -- four diagnostics carried in the
    baseline for a type that was simply understated. `#1140`'s own check
    added two more and that is what surfaced it.

    Narrowing the annotation removes them at the source rather than
    blessing them, which is the direction `types.py`'s baseline is built
    for: it may shrink and must not grow.
    """
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or _decorator(dec) != "power":
                continue
            if dec.args and isinstance(dec.args[0], ast.Constant):
                # **Narrowed, not coerced.** `ast.Constant.value` is
                # `str | bytes | complex | None` and the return type says
                # `str`; a `@power(2, ...)` would otherwise be stringified
                # into a ref no row declares. `#1278`.
                ref = dec.args[0].value
                if not isinstance(ref, str):
                    continue
                start = min(
                    [node.lineno] + [d.lineno for d in node.decorator_list]
                )
                out.append(
                    (start, node.end_lineno or node.lineno, ref, node)
                )
    return out

def _duplicate_methods() -> list[tuple[str, str, int]]:
    out = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(errors="ignore"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            # Overloads and property setters are deliberate repeats.
            names = Counter(
                b.name
                for b in node.body
                if isinstance(b, ast.FunctionDef | ast.AsyncFunctionDef)
                and not any(_decorator(d) in _REPEATABLE for d in b.decorator_list)
            )
            for name, n in names.items():
                if n > 1:
                    rel = path.relative_to(ROOT)
                    out.append((f"{rel}:{node.name}", name, n))
    return out


_REPEATABLE = {"overload", "setter", "getter", "deleter", "register"}


def _decorator(node: ast.expr) -> str:
    while isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


if __name__ == "__main__":
    sys.exit(main())
