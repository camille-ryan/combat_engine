"""Step 3 of plans/20261210-dm-arms.md: a probability floor on the match.

`Director.match` is one structured call for every intent at once, so its
own logprobs are buried inside a JSON object. The floor therefore comes
from a **second** question per non-`none` pick -- *does this intent want
this affordance?* -- which is the question measured at:

    every correct match        p(yes) >= 0.998
    the stretch it got wrong   p(yes)  = 0.847

so a floor at 0.95 rejects the stretch it was otherwise confident enough to
accept. Ten cases, mine, written knowing the answers: a direction.

**`llm.ask_yes_no` is a new transport and that is the real cost here.**
ollama's native `/api/chat` returns no logprobs at all -- verified -- so
this posts to `/v1/chat/completions`, which it also serves. It goes in
`llm.py` rather than in `beat.py` because `llm.py` owns the transport and
the `Spend` accounting, and a second HTTP client in the story layer would
escape both.
"""
import pathlib
import sys


def splice(path: pathlib.Path, old: str, new: str, label: str) -> None:
    s = path.read_text()
    if old not in s:
        sys.exit(f"ANCHOR MISSING: {label}")
    if s.count(old) != 1:
        sys.exit(f"ANCHOR AMBIGUOUS ({s.count(old)}): {label}")
    path.write_text(s.replace(old, new, 1))


LLM = pathlib.Path("src/combat_engine/story/llm.py")

ASK = '''def ask_yes_no(role: Role, system: str, user: str) -> tuple[bool, float]:
    """A yes/no and **how sure**, as `(said_yes, p_yes)`.

    The one thing on this path that needs a probability rather than an
    answer, and the only route to one: ollama's native `/api/chat` ignores
    `logprobs` entirely -- verified against a live server -- while the
    OpenAI-compatible `/v1/chat/completions` it also serves returns
    `top_logprobs`.

    **The probability is summed over casings.** The model splits its answer
    across `Yes` (0.826) and `yes` (0.174); reading only the emitted token,
    or keying a dict on the lowercased token, loses most of the mass. Keyed
    that way every case read 0.000, including the ones answered Yes.

    Returns `(False, 0.0)` when nothing answers, so a caller that cannot
    reach a model **keeps its unverified pick** rather than rejecting every
    one of them. A verifier that fails closed would silently turn the whole
    affordance list off.
    """
    body = json.dumps({
        "model": role.model,
        "temperature": 0.0,
        "max_tokens": 4,
        "logprobs": True,
        "top_logprobs": 8,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }).encode()
    where = f"{role.base_url.rstrip('/')}/v1/chat/completions"
    req = urllib.request.Request(
        where, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=role.timeout) as fh:
            got = json.load(fh)
    except Exception:
        return False, 0.0
    try:
        choice = got["choices"][0]
        said = str(choice["message"]["content"]).strip().lower()
        first = choice["logprobs"]["content"][0]
        p_yes = sum(math.exp(t["logprob"])
                    for t in first.get("top_logprobs") or []
                    if str(t.get("token", "")).strip().lower() == "yes")
    except (KeyError, IndexError, TypeError):
        return False, 0.0
    return said.startswith("yes"), float(p_yes)


'''

s = LLM.read_text()
if "import math" not in s:
    splice(LLM, "import json\nimport os\n", "import json\nimport math\nimport os\n",
           "math import")
splice(LLM, "def warm(role: Role) -> float:", ASK + "def warm(role: Role) -> float:",
       "warm")

BEAT = pathlib.Path("src/combat_engine/story/beat.py")

VERIFY = '''#: A matched pick below this is dropped to `none`. **0.95, and the number
#: is a measurement rather than a round figure**: over ten graded pairs --
#: real intents typed in play against real authored affordances -- every
#: correct match scored >= 0.998 and the one stretch the matcher got wrong
#: and accepted scored **0.847**. Ten cases, authored knowing the answers,
#: so this is a direction and the floor wants re-measuring on a wider set.
MATCH_FLOOR = 0.95

#: Both options are the same kind of word, which `story/CLAUDE.md` records
#: as a measured requirement: an enum offering a name against a description
#: scored 3/4 on a 7B and 3/5 on a 14B, failing identically.
_WANTS_SYSTEM = """\\
Answer only yes or no.

A player said what their character does. The scene offers one option.
Does what the player said want that option?
"""

_WANTS_USER = """\\
WHAT THE PLAYER SAID: {said}

THE OPTION: {what}
"""


'''
splice(BEAT, "def in_another_script(said: str) -> bool:",
       VERIFY + "def in_another_script(said: str) -> bool:", "in_another_script")

OLD = '''        for pick in got.get("picks", ()):
            slot = by_name.get(str(pick.get("who", "")))
            wanted = str(pick.get("attempts", "none"))
            if slot is not None and (wanted == "none" or wanted in ids):
                out[slot] = wanted
        return out'''

NEW = '''        said_by = {i.slot: f"{i.speech} {i.doing}".strip() for i in intents}
        for pick in got.get("picks", ()):
            slot = by_name.get(str(pick.get("who", "")))
            wanted = str(pick.get("attempts", "none"))
            if slot is None or not (wanted == "none" or wanted in ids):
                continue
            # **A second question, and a floor on how sure it is.** The
            # matcher is one enum pick at temperature 0, so a stretch is
            # deterministic -- it happens identically every run, which is
            # why `#1763`'s fault reproduces rather than drifting. Asking
            # again as a two-option question is the shape this model is
            # measured good at (3/3, 6/6) where the open pick is the shape
            # it gets wrong.
            if wanted != "none":
                aff = playing.affordance(wanted)
                yes, p = llm.ask_yes_no(
                    self.roles["match"], _WANTS_SYSTEM,
                    _WANTS_USER.format(said=said_by.get(slot, ""),
                                       what=getattr(aff, "what", "") or wanted))
                self.spend.note("match", ok=True)
                if p and p < MATCH_FLOOR:
                    # **Below the floor is `none`, not a different pick.**
                    # An intent the scene has no answer for is a real
                    # event; substituting the runner-up would be inventing
                    # a ruling, which is the fault being fixed.
                    self.refused.append(f"{wanted} at p={p:.3f}")
                    wanted = "none"
            out[slot] = wanted
        return out'''
splice(BEAT, OLD, NEW, "the match tail")

splice(BEAT, "    scripted: bool = False\n",
       "    scripted: bool = False\n"
       "    #: Picks dropped to `none` by the floor, with their p. Printed\n"
       "    #: rather than counted: a floor that refuses everything scores\n"
       "    #: as 'no stretches' and is the failure this must not hide.\n"
       "    refused: list[str] = field(default_factory=list)\n",
       "Director.refused")

print("step 3 applied: llm.ask_yes_no + MATCH_FLOOR on Director.match")
