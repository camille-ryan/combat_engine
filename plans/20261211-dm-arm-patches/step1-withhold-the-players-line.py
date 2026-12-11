"""Step 1 of plans/20261210-dm-arms.md: withhold the player's own line.

Applied only after the baseline's three seeds are complete -- editing
`beat.py` between seeds would make seeds 23 and 37 a different arm.
"""
import pathlib
import sys

P = pathlib.Path("src/combat_engine/story/beat.py")
s = P.read_text()

OLD = '''        if mine:
            told.append(
                "THE PLAYER -- already on their screen, do not rewrite:\\n"
                + "\\n".join(mark(i) for i in mine))'''

NEW = '''        # **The player's own sentence is not handed over at all**, and
        # that reverses what this block used to do. It supplied the typed
        # line under a heading reading *"already on their screen, do not
        # rewrite"* -- and it was rewritten: measured at 3 of 12 beats on
        # one playthrough and 1 of 7 on another, including a speech put in
        # a fighter's mouth that the player never typed.
        #
        # `story/CLAUDE.md` has the rule and this reader was the exception
        # to it: *"A secret is withheld from a prompt, never forbidden in
        # one. A 7B told a secret and told not to tell it is one unlucky
        # sample from telling it."* The field **beside** this one already
        # obeys it -- a player's own recall is deliberately not supplied,
        # for the stated reason that handing it over "would get it
        # paraphrased into somebody else's mouth". Same hazard, same fix,
        # finally applied to the same side.
        #
        # **But the DM still has to know the player acted.** Dropping the
        # block outright reproduces the fault the `if not intents` branch
        # below exists for: a beat with nothing about the party drew an
        # answer to a proposal nobody had made. And it would fire often --
        # 3 of 7 beats in manual play matched no affordance at all.
        #
        # So what goes over is the **scene's own wording for what was
        # tried**, never the player's: `Affordance.what` is authored module
        # text and is already canon, where the typed sentence is the
        # player's voice. That is the same shape as everything else on this
        # path -- a roll reaches the DM as a word from a closed set and
        # never as a total.
        if mine:
            told.append(
                "THE PLAYER acted this beat. What they were trying, in the "
                "scene's own words -- their sentence is on their screen "
                "and is not yours to write:\\n"
                + "\\n".join(gist(i) for i in mine))'''

GIST = '''        def mark(i: Intent) -> str:
            return f"{i}" + ("   [ATTEMPTED ONLY]" if i.slot in nothing else "")
'''

GIST_NEW = '''        def mark(i: Intent) -> str:
            return f"{i}" + ("   [ATTEMPTED ONLY]" if i.slot in nothing else "")

        matched = {r.slot: r.affordance for r in rulings}

        def gist(i: Intent) -> str:
            """What a player intent was trying, in the module's words.

            `"none"` is the common case and is said plainly rather than
            dressed up: an intent the matcher could not place is a real
            event the DM has to react to, and pretending it matched
            something would invent a ruling.
            """
            aid = matched.get(i.slot, "none")
            aff = playing.affordance(aid) if aid != "none" else None
            what = (getattr(aff, "what", "") or "").strip() if aff else ""
            tail = "   [ATTEMPTED ONLY]" if i.slot in nothing else ""
            if not what:
                return (f"  {i.name}: something this scene has no answer "
                        f"for -- react to them, invent nothing{tail}")
            return f"  {i.name}: {what}{tail}"
'''

for old, new, label in ((GIST, GIST_NEW, "gist helper"), (OLD, NEW, "the block")):
    if old not in s:
        sys.exit(f"ANCHOR MISSING: {label}")
    if s.count(old) != 1:
        sys.exit(f"ANCHOR AMBIGUOUS ({s.count(old)}): {label}")
    s = s.replace(old, new)

P.write_text(s)
print("step 1 applied")
