"""Step A of plans/20261210-dm-arms.md: count what the model was GIVEN.

`#1807`. Every one of `beats.py`'s eleven counts reads the reply. These
five read the prompt, and they are deliberately **not** added to `DEFINED`:
that set's arithmetic reconciles as "N scored + M skipped = total defined",
and folding a different measurement into it would make the reconciliation
mean two things at once.
"""
import pathlib
import sys

P = pathlib.Path("scripts/beats.py")
s = P.read_text()


def splice(old: str, new: str, label: str) -> None:
    global s
    if old not in s:
        sys.exit(f"ANCHOR MISSING: {label}")
    if s.count(old) != 1:
        sys.exit(f"ANCHOR AMBIGUOUS ({s.count(old)}): {label}")
    s = s.replace(old, new, 1)


CODE = '''
# -- what the model was GIVEN -----------------------------------------------
#
# **Every count above reads the reply. These read the prompt.** `#1807`:
# eleven reply-side metrics existed while `beats.py` printed `no capture
# beside this log` twelve times across three measured arms, and three
# diagnoses written off replies alone were wrong -- each corrected by
# reading one input.
#
# Kept out of `DEFINED` on purpose. That set reconciles as "N scored + M
# skipped = total defined"; a second kind of measurement inside it would
# make the reconciliation ambiguous.

#: A companion line as the HISTORY hands it back: `Name (your companion)
#: said: Name: "speech" (action)`. Read off the literal `_COMPANION`
#: assembles, so this is reading the prompt rather than guessing at it.
_HISTORY = re.compile(r'(\\w+) \\(your companion\\) said: \\w+: "([^"]*)"')
#: The DM's narration of the previous beat, as a companion is shown it.
_ANSWERED = re.compile(r"They answered: (.+?)(?:\\n\\n|\\Z)", re.S)
#: What an NPC may say this beat, from `_DM`'s `WHO IS HERE` block.
_MAY_SAY = re.compile(r"May say: ([^\\n]+)")
#: The graph's answer, when there is one.
_ASKED_ABOUT = "WHAT THEY ASKED ABOUT"


def said_for_self(name: str, speech: str) -> bool:
    """Is this `speech` a stage direction rather than words?

    **Two shapes, both measured.** A line opening with the speaker's own
    name -- `"Kestra whispers,"` -- and a bare single word -- `"Vadriar"`.
    The first is the model copying the DM's third-person narration of
    itself; the second is what it degrades from. `#1805`.
    """
    words = speech.strip().rstrip(",.").split()
    if not words:
        return False
    return words[0].rstrip(",").lower() == name.lower() or len(words) == 1


def given(rows: list[dict]) -> dict:
    """The five input-side counts, over a `CE_CAPTURE` capture.

    **Read off `messages` byte-exact and never reassembled.** A prompt
    rebuilt from `beats[]` is a different prompt wearing the same text --
    the re-derivation this file already warns about is *wider* than the
    call was.
    """
    def body(row: dict, role: str) -> str:
        return next((m.get("content", "") for m in row.get("messages") or ()
                     if m.get("role") == role), "")

    dm = [r for r in rows if r.get("tag") == "dm"]
    comp = [r for r in rows if r.get("tag") == "companion"]
    out: dict = {"dm": len(dm), "companion": len(comp)}

    # 1. a companion line in the history whose `speech` is a stage direction
    bad = lines = 0
    for r in comp:
        for name, speech in _HISTORY.findall(body(r, "user")):
            lines += 1
            bad += said_for_self(name, speech)
    out["history_malformed"] = (bad, lines)

    # 2. a companion shown the DM narrating ITS OWN action. The loop
    #    `story/CLAUDE.md` names -- *"feeds the model its own output back as
    #    a thing to be consistent with. That is a loop, not consistency."*
    loop = asked = 0
    for r in comp:
        who = body(r, "system").split(",")[0].replace("You are ", "").strip()
        got = _ANSWERED.search(body(r, "user"))
        if not (who and got):
            continue
        asked += 1
        loop += bool(re.search(rf"\\b{re.escape(who)}\\b", got.group(1)))
    out["narrated_self"] = (loop, asked)

    # 3. a `knows` line offered again after an earlier prompt already
    #    offered it. `#1801` from the supply side, where it is worse than
    #    the reply side showed: a line restated 3 times was OFFERED 6.
    seen: set[str] = set()
    again = offered = 0
    for r in dm:
        for block in _MAY_SAY.findall(body(r, "user")):
            for one in block.split("; "):
                key = one.strip()
                if not key:
                    continue
                offered += 1
                again += key in seen
                seen.add(key)
    out["offered_again"] = (again, offered)

    # 4. prompts the record answered nothing for. **Descriptive, not a
    #    fault count.** `Graph.find` is exact after folding case, accents
    #    and a leading article -- a near miss misses on purpose -- so a
    #    player line saying "the merchant" rather than a name finds
    #    nothing, correctly. Measured at 35 of 38 on a scripted bank whose
    #    44 lines name nobody, which is a fact about the bank.
    silent = sum(1 for r in dm if _ASKED_ABOUT not in body(r, "user"))
    out["graph_silent"] = (silent, len(dm))

    # 5. what we hand over, by role. A covariate: `num_ctx` is 8192 and a
    #    prompt approaching it is a different call from one that does not.
    for tag, rs in (("dm", dm), ("companion", comp)):
        sizes = sorted(len(body(r, "system")) + len(body(r, "user"))
                       for r in rs)
        out[f"chars_{tag}"] = (
            (sizes[0], sizes[len(sizes) // 2], sizes[-1]) if sizes else ())
    return out


def report_given(got: dict) -> None:
    print(f"\\nWHAT THE MODEL WAS GIVEN -- {got['dm']} dm, "
          f"{got['companion']} companion prompt(s)")
    rows = (
        ("history_malformed", "a companion line handed back whose speech is "
                              "a stage direction"),
        ("narrated_self", "a companion shown the DM narrating its own act"),
        ("offered_again", "a `knows` line offered after an earlier prompt "
                          "already did"),
        ("graph_silent", "prompts the record answered nothing for "
                         "(descriptive: Graph.find is exact)"),
    )
    for key, what in rows:
        hits, asked = got.get(key, (0, 0))
        rate = f"{hits / asked:6.1%}" if asked else "   n/a"
        soft = "  soft, too few asked" if 0 < asked < THIN else ""
        print(f"  {key:20} {hits:4} {asked:6} {rate}{soft}")
        print(f"  {'':20} {what}")
    for tag in ("dm", "companion"):
        got_sizes = got.get(f"chars_{tag}") or ()
        if got_sizes:
            lo, mid, hi = got_sizes
            print(f"  chars_{tag:14} min {lo:5}  median {mid:5}  max {hi:5}"
                  f"   (num_ctx is 8192)")


'''

splice("def report(got: dict) -> None:", CODE.lstrip("\n")
       + "def report(got: dict) -> None:", "report")

# Wire it into main, after the reply-side report so the two halves read in
# the order they were measured in.
splice('''    report(got)
    if args.json:''',
       '''    report(got)
    # **Only when a capture is there.** Without `--prompts` there is no
    # input to count, and inventing one from `beats[]` is the
    # re-derivation this file warns is wider than the call was.
    if args.prompts and Path(args.prompts).exists():
        raw = [json.loads(line) for line
               in Path(args.prompts).read_text().splitlines()
               if line.strip()]
        got["given"] = given(raw)
        report_given(got["given"])
    if args.json:''', "main's report call")

P.write_text(s)
print("step A applied: five input-side counts")
