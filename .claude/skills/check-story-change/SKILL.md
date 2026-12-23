---
name: check-story-change
description: Gate a change under src/combat_engine/story/ — the commands, the driver list, and the four traps that make a green run mean nothing
---

Gate a `story/` change. This is the component's own cover; the repo-wide
rules are in the root `CLAUDE.md` and the component's rules are in
`src/combat_engine/story/CLAUDE.md`.

## The commands

```
uv run scripts/play.py --validate <module>         every problem at once
uv run scripts/play.py --play <module> --seed 7    a whole adventure
uv run scripts/play.py --play <module> --god-mode  the story half, no fights
uv run scripts/play.py --play <module> --lines <bank>   unattended, with a
                                                   player who actually speaks
uv run scripts/beats.py --log logs/<module>.campaign.jsonl   score what it wrote
```

**The gate is the set that can observe the change, and `play,drivers` is
not it:**

```
uv run scripts/check.py --only seams,leaks,leaks-modules,specs,cited,play,play-god,docs
```

**`leaks-modules` is the one that gets dropped and the only one that can
see a module's cast in a tracked file** — every other leak pass compares
against the compendium, and an adventure's cast was never in it. It caught
a real leak on the run that rewrote this line, with `leaks`, `specs` and
`cited` green on the same file.

**A `story/` change is WIDE for `audit.py`** — but a `.md`-only change is
not, and neither is anything under `scripts/`. Most of `story/` does not
earn the widen either; `gate-a-change` has which files do and the narrow
set to run instead. Check what you actually touched before paying for a
sweep.

## The drivers

```
uv run scripts/drivers.py reflavour_retype reflavour_words skill_challenge \
    challenge_refusal training_bonus challenge_costs_nothing \
    beat_loop scene_audience module_refusals affordance_match \
    summary_scenes boxed_text graph_furniture graph_administration \
    recall_order borrowed_board party_size_rule challenge_progresses \
    line_kinds objective_verdict objective_budget scene_grant \
    story_milestones timeline rest_lockout stays_cleared \
    budget_ceiling roll_margin readiness unknown_name \
    cold_hours marching_order tension unrested lost_costs \
    scene_once module_cast complexity_bound quests story_xp \
    dead_and_dying challenge_ends \
    graph_edges challenge_says fight_aftermath reinforcements \
    scene_allies trap_budget room_shape templates skill_cap \
    treasure camp_talk puzzle vignette market in_combat_challenge \
    told_per_campaign told_when_known pages_reached common_knowledge \
    fight_notices page_checks challenge_plain campaign_ending challenge_price plain_rolls playing_on \
    scene_feature printed_challenge_dc challenge_standing plain_lines \
    one_more_success challenge_teamwork challenge_who_helps challenge_loss \
    secondary_effects group_check fixture_challenge ambush
```

**A change to how a challenge is won or lost owes every rule that plays one**,
not the few named after it: `grep -n skill_challenge scripts/drivers.py`.


**Read the driver and assertion counts off the run, never off a file.** The
run prints the total; a count written down anywhere has gone stale twice
already.

`affordance_match` is the one that needs a model and **skips** when none is
serving. The rest run offline. `fight_aftermath` is the slowest rule in the
whole suite and touches no model at all, so do not diagnose a slow run as a
model problem — `curl localhost:11434/api/tags` first, then the clock.

**Adding a rule means running the suite, not the rule.** A new rule's own
key passing says nothing about the registry it was added to; one `DRIVERS`
entry once absorbed 18 rules into its tuple and every single-rule run still
passed.

## The four traps that make a green run mean nothing

These are the ones that have actually cost time here.

1. **A synthetic probe does not reproduce a fault this component
   produces** — eight for eight. A live beat carries four companion
   declarations, eight lore rows, three beats of recall and a cast of three;
   a probe carries one intent and one NPC, and the fault lives in the
   difference. **Read the transcript**: `logs/<module>.campaign.jsonl`, by
   eye. Replaying the real beat is not enough either — a history-free replay
   is not an identical-input replay, because `react` reads
   `playing.recent()`.

2. **An assertion written from the passing case covers the passing case.**
   Headless, `Director.match` returns `none` for every intent *by design*,
   so a played vignette can only ever reach an impasse and a plant replacing
   the whole call with a literal passed every assertion on the outcome. The
   same shape has appeared with `Step.surprised` recording what `_fight`
   *intended* rather than what the board carried, and with a driver
   spawning its own allies and proving its own spawn.

   The fix is always the same: assert through **the caller that runs in
   production**, and record what the board actually did —
   `Step.stood`, `Step.surprised`, `Step.traps`, `Step.room` all exist for
   this, because the board does not outlive the fight.

3. **A plant that crashes proves less than one that reddens an
   assertion.** A crash is red, but it does not say which rule broke. Guard
   the driver's own reads: eleven plants on `reinforcements` first went red
   by crashing on `waves[0]` and `Initiative.rolled`.

   And **a plant can run away** — one wrote `arrived_in = 999`, which fired
   the arrival hook every *turn* rather than every round and spawned without
   bound. Snapshot the good state before planting, and restore from the
   snapshot rather than with `git checkout`, which discards uncommitted
   work.

4. **Clear `__pycache__` between a break and its restore.** A restore
   landing in the same second as the `.pyc` does not invalidate it, so the
   tree reads correct and runs broken. Two drivers failed that way here and
   the first three diagnoses were all aimed at the source.

   ```
   find . -name __pycache__ -type d -exec rm -rf {} +
   ```

   A killed plant run also leaves the tree broken in a way `grep` will not
   find — the break script writes an `IN_FLIGHT` sentinel naming the applied
   plant. The reliable check is whether the driver still passes, not whether
   a signature is absent.

## Two more worth knowing

**A fixture can be too small to see the break.** `boxed_text` asserts a
credits line is dropped by its trademark marks, and its first fixture ran
101 characters against `READ_ALOUD = 150` — so the *length* filter dropped
it, removing the mark rule changed nothing, and the driver was asserting the
proxy it had been written to replace. Where a new rule replaces an old one,
the fixture has to defeat the old one.

**A default chooser never refuses.** Eight seeds of `taking_turns` produced
zero refused attempts, so counting refusals in a normal run asserts nothing.
`run.step(choose=)` names the skill instead — and pick the seed deliberately:
at one seed a skill's first attempt *fails*, so its lose text is said once
legitimately and the dedupe then hides every later refusal, which makes the
assertion unable to fail.

`src/combat_engine/story/NOTES.md` has the worked case behind each of these.
