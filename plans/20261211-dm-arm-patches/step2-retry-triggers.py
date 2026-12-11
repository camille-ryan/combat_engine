"""Step 2 of plans/20261210-dm-arms.md: more triggers on the retry.

Three checks on the reply. Any failure re-asks once; a second failure keeps
the first reply rather than falling silent. **The mechanism is not new** --
`react` already does exactly this for `in_another_script`, whose docstring
makes the argument: *"Deterministic and microseconds, which is the whole
argument for it over an instruction: it costs nothing on the calls that are
fine and it catches the ones that are not."*

    numbers       a digit, a DC or a die reaching the player   free
    repeated      six consecutive words of the last reply      free
    contradicts   incompatible with a fact handed over         one 7B call

**`ghosts` and `idle_named` are deliberately not among them**, and for two
different reasons. `ghosts` needs general name extraction -- a capitalised
word that is not ordinary English -- which `beats.py` does with a
dictionary and two waiver lists, and `story/` must not import `scripts/`.
`idle_named` needs the party roster, which `Playing` does not carry *on
purpose*: supplying it took party members named per reply from 0.72 to
2.67. Threading a roster into the checker but not the prompt is defensible
and is a separate change. `beats.py` still counts both.
"""
import pathlib
import sys

P = pathlib.Path("src/combat_engine/story/beat.py")
s = P.read_text()


def splice(old: str, new: str, label: str) -> None:
    global s
    if old not in s:
        sys.exit(f"ANCHOR MISSING: {label}")
    if s.count(old) != 1:
        sys.exit(f"ANCHOR AMBIGUOUS ({s.count(old)}): {label}")
    s = s.replace(old, new, 1)


HELPERS = '''#: The typographic apostrophe, U+2019. **Written as an escape and not as
#: itself**, because `ruff`'s RUF001 refuses an ambiguous character in a
#: literal -- the two apostrophes are indistinguishable in most fonts and
#: `restates` compares words that may use either. `beats.py` does the same
#: and for the same reason.
CURLY = chr(0x2019)

#: A digit, a DC or a die reaching the player. `story/CLAUDE.md`: no
#: arithmetic reaches a prompt, so none should come out -- a ruling arrives
#: as a word from a closed set and never as a total. **Case-insensitive**,
#: because a plant wrote "the dc was well beyond what your insight could
#: manage" and scored clean against a case-sensitive first draft.
_ARITHMETIC = re.compile(
    r"\\d|\\bDC\\b|\\bd20\\b|\\bnatural\\s+twenty\\b|\\btarget\\s+number\\b",
    re.I)

#: How many consecutive words make a restatement. Six, the number
#: `beats.py` scores `echo` with: three fires on ordinary English and ten
#: misses a sentence reused with one word changed.
_RUN = 6

#: Can both be true? **Asked of the 7B and never of the 66M head**: the
#: head scores 0/6 on hand-built negation probes where the 7B scores 6/6
#: untrained, and a small encoder is not going to learn "not" from any
#: corpus this project can author. `#1803`.
#:
#: Both enum options are the same kind of word, which `story/CLAUDE.md`
#: records as a measured requirement rather than taste.
CONTRADICTS_SYSTEM = """\\
You are checking whether two statements can both be true.

You are given ONE FACT and ONE PASSAGE. Answer whether the passage states
something that cannot be true if the fact is true.

Answer "contradicts" if the passage states something incompatible with the
fact.
Answer "agrees" if the passage is compatible with the fact, including when
the passage says nothing about it at all.

Do not judge the writing. Do not judge which one is correct. The only
question is whether both can be true at once.
"""

CONTRADICTS_USER = """\\
THE FACT: {fact}

THE PASSAGE: {passage}
"""


def arithmetic(said: str) -> bool:
    """Did a number reach the player? Deterministic and microseconds."""
    return bool(_ARITHMETIC.search(said))


def restates(line: str, said: str, run: int = _RUN) -> bool:
    """Does `said` reuse `run` consecutive words of `line`?

    Written here rather than imported because `story/` must not reach into
    `scripts/`, and a three-line shingle is not a rule stated twice.
    """
    def words(text: str) -> list[str]:
        return re.findall(r"[a-z0-9']+", text.lower().replace(CURLY, "'"))

    want, got = words(line), words(said)
    if len(want) < run:
        return bool(want) and " ".join(want) in " ".join(got)
    shingles = {tuple(got[i:i + run]) for i in range(len(got) - run + 1)}
    return any(tuple(want[i:i + run]) in shingles
               for i in range(len(want) - run + 1))


'''

splice("def in_another_script(said: str) -> bool:",
       HELPERS + "def in_another_script(said: str) -> bool:",
       "in_another_script")

# Counters, so the retry rate is reportable by cause. `story/CLAUDE.md`
# asks for a clamp to be printed; a governor that rejects nothing is
# indistinguishable from one that is not running.
splice("    scripted: bool = False\n",
       "    scripted: bool = False\n"
       "    #: Why a reply was thrown away, in order. Printed rather than\n"
       "    #: counted, because the CAUSE is what decides whether a\n"
       "    #: trigger is worth its latency.\n"
       "    rejected: list[str] = field(default_factory=list)\n"
       "    #: Rejected twice, so the first reply was kept anyway.\n"
       "    kept_anyway: list[str] = field(default_factory=list)\n",
       "Director fields")

REJECTS = '''    def _rejects(self, playing: Playing, said: str,
                 facts: list[str]) -> str:
        """Why to throw this reply away, or `""` to keep it.

        A reason rather than a bool, so the retry rate is reportable by
        cause. Deterministic checks first because they are free; the model
        call is last and is skipped entirely when the reply is already
        being discarded.
        """
        if arithmetic(said):
            return "numbers"
        previous = playing.beats[-1].reaction if playing.beats else ""
        if previous and restates(previous, said):
            return "repeated the last reply"
        if self.scripted or not facts:
            return ""
        for fact in facts:
            try:
                got = llm.structured(
                    self.roles["match"],
                    [{"role": "system", "content": CONTRADICTS_SYSTEM},
                     {"role": "user", "content": CONTRADICTS_USER.format(
                         fact=fact, passage=said)}],
                    {"type": "object",
                     "properties": {"verdict": {
                         "type": "string",
                         "enum": ["contradicts", "agrees"]}},
                     "required": ["verdict"]},
                )
            except Exception:
                # **A checker that cannot answer does not reject.** An
                # unreachable model must not turn every beat into a retry
                # and then into the first reply anyway -- that is latency
                # for nothing. Fail open and let `beats.py` score it.
                return ""
            if str(got.get("verdict", "")).strip().lower() == "contradicts":
                return f"contradicts: {fact[:60]}"
        return ""

'''
splice("    def answers(self, playing: Playing, intents: list[Intent]) -> list[str]:",
       REJECTS + "    def answers(self, playing: Playing, intents: list[Intent]) -> list[str]:",
       "answers")

NEW = '''        # **The same reject-and-re-ask, with more than one trigger.**
        # Every check here is a fault `beats.py` already counts and nothing
        # ever acted on: measured after the fact, in a report, while the
        # reply went to the player unchanged.
        #
        # Stated limit: an adversarial pass defeated counts of this shape
        # **26 times out of 27** by rewording. These catch the blatant
        # case, which is the case observed in play -- an NPC restating one
        # sentence three beats running, and a number reaching the player.
        checked = [st.facts[0] for st in (standing or []) if st.facts]
        checked += [r.fact for r in rulings if r.fact and not r.exit]
        why = self._rejects(playing, text, checked)
        if why:
            self.rejected.append(why)
            again = (speak(self.roles["dm"], asked, self.phases,
                           tag="dm", supplied=supplied)
                     if self.phases is not None
                     else speak(self.roles["dm"], asked,
                                tag="dm", supplied=supplied)).strip()
            if again and not self._rejects(playing, again, checked):
                text = again
            else:
                # **Keep the first reply rather than fall silent.** A
                # second failure means the re-ask bought nothing, and this
                # path's fallback is a whole beat of "The moment passes."
                # -- which costs the player more than the fault does.
                self.kept_anyway.append(why)
        self.spend.note("dm", ok=bool(text))
        return _whole(text) or "The moment passes."'''

splice('''        self.spend.note("dm", ok=bool(text))
        return _whole(text) or "The moment passes."''', NEW, "the react tail")

P.write_text(s)
print("step 2 applied: numbers + repeated + contradicts, all three wired")
