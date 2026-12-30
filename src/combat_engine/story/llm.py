"""Which model does which job, and how to ask it.

`story/dm.py` builds an Anthropic client directly. The story layer needs four
different jobs doing and they do not all want the same model -- so this is the
seam, and it is deliberately small. #802.

## What the local model can and cannot do, measured

`qwen2.5:7b-instruct` on ollama, 32k context, Q4_K_M, about **18 tok/s**.
About 30 seconds cold, then warm. Three findings shape everything above this
file:

* **Structured output is reliable.** Every probe honoured its JSON schema,
  enums included. The wrong answers were *well-formed* wrong answers, which is
  the useful kind -- a caller never has to parse prose or handle a refusal
  shape.
* **Open judgement is not.** Asked to decide which of three declared intents
  needed a skill check it got one right, and the one it got wrong broke an
  instruction that was in the system prompt verbatim. See #801; the answer is
  to hand it a closed list and ask it to match, which it did 3 of 3 across
  three runs at temperature 0.
* **Concurrency is not free, and a first measurement said it was.** Three
  short requests timed 11.7s in series against 2.8s in parallel, which looked
  like 4x. It was a **cold-start artefact**: the serial run paid the model
  load and the parallel one ran warm. Measured properly, warmed first, one
  request takes 4.5s and two concurrent take 8.7s and four take 17.0s --
  **linear**. The server generates one at a time.

  So the beat loop is paced by how many characters the model plays, and the
  mitigations are to keep companion replies short and to **batch the
  matching into one call** rather than one per intent. `fan_out` stays
  because it is correct and costs nothing, and because the two things that
  make it pay -- `OLLAMA_NUM_PARALLEL` on the server, or a role pointed at a
  bigger host -- are both outside this file.

## Roles, and why `base_url` is per role rather than global

A role is a job, not a model: `dm`, `companion`, `match`. Each carries its own
model *and its own endpoint*, because the jobs have genuinely different needs
-- `match` wants temperature 0 and is the one a small model is good at, `dm`
wants the best model available and is where the judgement errors live.

Camille's requirement, and the reason the URL is in the role rather than in a
module constant: **a bigger model on another machine, reachable over
Tailscale, takes the `dm` role by editing one file.** No code change, nothing
else moves, and the local model keeps the cheap roles.

Overridden per campaign from `saves/<id>.roles.json`, which is git-ignored --
an endpoint is somebody's network and does not belong in the tree.

## No new dependency, and no dependency for `check.py`

ollama is spoken to over plain `urllib`, the way `scripts/guides.py` already
talks to the web. The Anthropic path reuses the optional SDK that `dm.py`
already declares.

**Nothing here may become something the suite needs.** `check.py` runs the
story layer with a scripted answerer and no model at all; `reachable()` is
what lets a second, model-using instrument report an honest *skip* rather than
failing when nobody is serving.
"""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from combat_engine.db import ROOT

#: Where a campaign's role overrides live, beside its save. Git-ignored.
SAVES = ROOT / "saves"

#: Long enough for a cold load of a 7B on a laptop, which is about 30 seconds,
#: plus the generation. Short enough that an unreachable host fails rather
#: than hanging a game.
TIMEOUT = 180


class NoModel(RuntimeError):
    """Nothing is serving, or the request was refused. The caller falls back.

    `cold` says the host never finished **loading** the model, which an
    instrument needs in order to tell an environmental failure from a real
    one. See `loaded` for why that distinction is worth a flag. `#1817`.
    """

    def __init__(self, *args: object, cold: bool = False) -> None:
        super().__init__(*args)
        #: The model was still not resident after the call died, so the
        #: load itself never completed. False for a host that answered
        #: badly, refused, or timed out *while generating*.
        self.cold = cold


@dataclass(frozen=True)
class Role:
    """One job, and what answers it."""

    model: str = "qwen2.5:7b-instruct"
    #: An ollama host, or `"anthropic"` for the API path. A Tailscale address
    #: goes here verbatim -- `http://desktop.tailnet.ts.net:11434`.
    base_url: str = "http://127.0.0.1:11434"
    temperature: float = 0.7
    #: ollama's own default is small and the prompts here are not. A scene
    #: brief, a cast of personas and a beat's history do not fit in 2k.
    num_ctx: int = 8192
    #: Set for a repeatable answer. Not a reproducibility guarantee -- a model
    #: version change moves it, and narration is outside what `replay.py`
    #: pins either way.
    seed: int | None = None
    #: Cap on one reply. A beat wants three sentences, not an essay.
    max_tokens: int = 700
    #: Seconds to wait. **Per role, because one number cannot serve both
    #: callers**: a matcher answers an enum in five seconds, and a
    #: reasoning model asked to list every entity on a 5,000-character
    #: page takes minutes -- the first ingest run died on the module
    #: constant with a bare `timed out`, having done the work.
    timeout: int = TIMEOUT
    #: `False` tells ollama to skip a reasoning model's thinking, `None`
    #: leaves the model its own habit. Qwen3 thinks unless told not to, and
    #: that spends `max_tokens` before the answer starts.
    think: bool | None = None
    #: How hard a hosted model thinks. It always does, and it is paid for.
    effort: str = "medium"
    #: Text a hosted model gets ahead of everything else, the same each time, so
    #: that most of its price is paid once: the pages of the adventure. #2397.
    book: str = ""

    @property
    def local(self) -> bool:
        return self.base_url.startswith("http")


#: The jobs. `match` is temperature 0 because the measurement that justifies
#: the whole affordance design was taken there and was stable across runs;
#: moving it is moving the thing that makes a small model usable.
ROLES: dict[str, Role] = {
    # **180, and the bracket below is what says a cap buys brevity at all.**
    # "a cap is a cheaper instruction than a sentence asking for brevity" was
    # right and 200 did not act on it: `_DM` asks for *"two or three
    # sentences"* and got **ten**, every arm, because the model writes to the
    # budget. Three sentences is about 60 tokens, so the cap was 3.3x the
    # instruction and the instruction was dead text.
    #
    # Bracketed on fixed inputs, 10 beats a cap, before changing it:
    #
    #     cap  60   219 chars   4.0 sentences   0/10 cut mid-sentence
    #     cap  90   355 chars   5.0 sentences   0/10
    #     cap 130   498 chars   8.0 sentences   0/10
    #     cap 200   612 chars  10.0 sentences   0/10
    #
    # Monotonic, and **nothing truncates at any cap** -- the model finishes
    # its sentence inside whatever it is given, so a lower cap buys brevity
    # and not broken prose.
    #
    # Camille, on playing it: *"the story moves too fast ... the responses
    # are too consistent in length, and often too long for certain kinds of
    # interactions."* Both halves are this number: length tracks the cap,
    # and uniformity is what writing to a cap looks like.
    #
    # **Shorter replies are what make more beats affordable**, which is the
    # other half of drawing a scene out -- `max_beats` is authored per scene
    # and every scene in the converted module ran to its cap.
    #
    # **But 60 was below the floor for the thing the DM is for.** Fact
    # coverage, `scripts/beats.py` over the same scenes: **11% at 60 against
    # 27% at 250**, at 7.8s a beat against ~14s. A reply that gets a quarter
    # of the facts across is doing the job badly; one that gets a tenth is
    # not doing it. 180 is the compromise Camille asked for, and the two
    # numbers it trades are coverage and latency -- not brevity and truncation,
    # because the bracket above shows nothing truncates at any cap.
    "dm": Role(temperature=0.6, max_tokens=180),
    "companion": Role(temperature=0.9, max_tokens=250),
    "match": Role(temperature=0.0, max_tokens=200),
}


def warm(role: Role) -> float:
    """Make the host load the model, and say how long it took.

    **A cold load is minutes and looks exactly like a hang.** The 9 GB
    model on the desktop took **3m26s** on its first call and 5-6s after
    that -- and the first call lands in the middle of the opening scene,
    after the party has spoken, with nothing on screen and nothing to say
    why. Paying it at startup with a line on the screen is the same cost
    bought somewhere a person can understand it.

    One token, so this measures the load and not the model.
    """
    started = time.monotonic()
    # The role's own size with it: asked for another one, the host loads it again. #2379.
    chat(replace(role, max_tokens=1, temperature=0.0),
         [{"role": "user", "content": "hi"}], tag="warm")
    return time.monotonic() - started


class RoleError(Exception):
    """A `saves/<id>.roles.json` this build cannot read, with the reason.

    **Its own type rather than `save.SaveError`, to keep this module
    stdlib-only.** `save.py` imports `from . import Party, Sheet`, which
    pulls in `story/__init__.py` and with it `chargen`, `content` and
    `engine` -- a large dependency for a module that currently imports
    nothing but the standard library. One extra exception class is the
    cheaper of the two, and `api/app.py` catches both in one tuple.

    Replaces a `SystemExit`, which is a `BaseException` and so escaped
    every handler. Measured: `POST /api/story/<id>/advance` calls
    `roles_for(module.id)` through `_director`, so a malformed roles file
    took the request down -- reproduced with a file naming a role that does
    not exist. #1852.
    """


def roles_for(campaign_id: str = "") -> dict[str, Role]:
    """The roles, with any per-campaign override laid on top.

    The file names only what it changes:

        {"dm": {"base_url": "http://desktop.tailnet.ts.net:11434",
                "model": "qwen2.5:32b-instruct"}}

    An unknown role name or field is **reported by raising**, not ignored. A
    typo'd key in a config that silently does nothing is the same failure as a
    gate on a word no board carries -- it reads exactly like it worked.

    A key starting with `_` is a comment and is skipped, the convention a
    module file already uses for `_note` and `_pages`. JSON has nowhere else
    to write down *why* a host was chosen, and the first thing I wanted to
    record in one of these files was which model needs what token budget and
    why -- which the strictness above refused, correctly and unhelpfully.
    """
    out = dict(ROLES)
    if not campaign_id:
        return out
    where = SAVES / f"{Path(campaign_id).name}.roles.json"
    if not where.exists():
        return out
    raw = json.loads(where.read_text())
    known = set(Role.__dataclass_fields__)
    for name, over in raw.items():
        if name.startswith("_"):
            continue
        if name not in out:
            raise RoleError(
                f"{where}: no role {name!r}. Known: {', '.join(sorted(out))}"
            )
        unknown = set(over) - known
        if unknown:
            raise RoleError(
                f"{where}: role {name!r} sets {', '.join(sorted(unknown))}, "
                f"which is not a Role field. Known: {', '.join(sorted(known))}"
            )
        out[name] = replace(out[name], **over)
    return out


# -- the backends -----------------------------------------------------------


def _ollama(role: Role, messages: list[dict], schema: dict | None,
            usage: dict | None = None, *, odds: list[dict] | None = None) -> str:
    """One turn against an ollama host.

    `format` takes a JSON Schema outright, which is what makes a small model
    usable here: the enum is the guarantee rather than a thing to validate
    afterwards and retry.
    """
    options: dict[str, Any] = {
        "num_ctx": role.num_ctx,
        "temperature": role.temperature,
        "num_predict": role.max_tokens,
    }
    if role.seed is not None:
        options["seed"] = role.seed
    body: dict[str, Any] = {
        "model": role.model,
        "stream": False,
        "options": options,
        "messages": messages,
    }
    if role.think is not None:
        body["think"] = role.think
    if schema is not None:
        body["format"] = schema
    if odds is not None:
        body |= {"logprobs": True, "top_logprobs": 12}
        options["num_predict"] = 1
    request = urllib.request.Request(
        f"{role.base_url.rstrip('/')}/api/chat",
        data=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=role.timeout) as fh:
            got = json.loads(fh.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise NoModel(
            f"{role.base_url} refused the request ({exc.code}): {detail}\n"
            f"Is {role.model!r} pulled? `ollama pull {role.model}`"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        # **Asked only now, on the path that already failed.** Still not
        # resident means the load never finished, which is environmental
        # and is what an instrument should skip on; resident means the host
        # had the model and did not answer, which is real and stays red.
        # `#1817`.
        never_loaded = not loaded(role)
        raise NoModel(
            f"nothing answered at {role.base_url}: {exc}\n"
            + ("The model is still not resident, so the load itself did not "
               "finish -- a cold load can exceed the timeout on its own.\n"
               if never_loaded else
               "The model IS resident, so this is not a cold load.\n")
            + "Start it with `ollama serve`, or play with --no-llm, which "
            "needs no model at all.",
            cold=never_loaded,
        ) from exc
    said = got.get("message") or {}
    text = str(said.get("content", ""))
    if odds is not None:
        odds += (got.get("logprobs") or [{}])[0].get("top_logprobs") or []
        return text
    # **ollama's own counts, and `done_reason` is the one that matters.**
    # It is `"length"` when the cap cut the reply and `"stop"` when the
    # model finished -- so whether a budget binds is a fact the server
    # reports, not something to infer from character counts. Everything
    # said about `max_tokens` here until now was estimated at ~4 chars a
    # token, which is a thin basis for setting a budget.
    #
    # **Into a dict the CALLER allocated**, never a module-level "last
    # usage": `fan_out` and `start` run turns on a thread pool, so a shared
    # holder would be read by the wrong call under exactly the concurrency
    # this module is built for.
    if usage is not None:
        usage.update({
            "out_tokens": got.get("eval_count"),
            "in_tokens": got.get("prompt_eval_count"),
            "done_reason": got.get("done_reason"),
        })
    # **A reasoning model spends `num_predict` on thinking first.** ollama
    # keeps the chain in a separate `thinking` field, so nothing leaks into
    # the reply -- but the budget is shared, and `deepseek-r1:14b` at the
    # DM role's 200 tokens burned all 200 on thought and returned an empty
    # string. Empty content is then indistinguishable from a model with
    # nothing to say, and `beat.py` quietly prints "The moment passes."
    #
    # So say it. The fix is the caller's -- `max_tokens` has to cover
    # thinking *and* answer, which for this model is about 800 where the
    # 7B wants 200 -- and it cannot make it without being told.
    if not text.strip() and said.get("thinking"):
        raise NoModel(
            f"{role.model} spent its whole {role.max_tokens}-token budget "
            f"thinking and left no answer "
            f"({len(str(said['thinking']))} characters of it).\n"
            f"A reasoning model needs `max_tokens` to cover thinking as "
            f"well: set it in saves/<campaign>.roles.json."
        )
    return text


#: Room for a hosted model to think in, on top of the reply. Thinking counts
#: against the cap there, so a cap of three sentences bought no answer at all. #2397.
THINKING = 8000

#: What each call to a hosted model used: `(model, tokens in, tokens out, tokens
#: kept for the next call, tokens read back)`. A trial with a limit on its cost
#: reads this. "In" leaves the last two out: each has its own price.
USED: list[tuple[str, int, int, int, int]] = []


def _anthropic(role: Role, messages: list[dict], schema: dict | None) -> str:
    """The same turn against the API, for the role somebody upgrades. #2397."""
    try:
        import anthropic
    except ImportError:
        raise NoModel(
            "the anthropic backend needs its SDK: uv sync --extra dm"
        ) from None
    system = [{"type": "text", "text": m["content"]}
              for m in messages if m["role"] == "system"]
    if role.book:
        system.insert(0, {"type": "text", "text": role.book,
                          "cache_control": {"type": "ephemeral"}})
    rest = [m for m in messages if m["role"] != "system"]
    output: dict[str, Any] = {"effort": role.effort}
    if schema is not None:
        # Takes out what the service won't have, like `maxItems`, and shuts each object.
        output["format"] = {"type": "json_schema",
                            "schema": anthropic.transform_schema(schema)}
    said: dict[str, Any] = {"output_config": output, "messages": rest}
    if system:
        said["system"] = system
    try:
        got = anthropic.Anthropic().messages.create(
            model=role.model,
            max_tokens=role.max_tokens + THINKING,
            **said,
        )
    except Exception as exc:  # several SDK error shapes
        raise NoModel(f"the API refused: {type(exc).__name__}: {exc}") from exc
    USED.append((role.model, got.usage.input_tokens, got.usage.output_tokens,
                 got.usage.cache_creation_input_tokens or 0,
                 got.usage.cache_read_input_tokens or 0))
    if got.stop_reason == "refusal":
        raise NoModel("the model declined this one")
    if got.stop_reason != "end_turn":
        # Cut short, or it never fitted the form: what is there may be half an answer.
        raise NoModel(f"the model stopped early: {got.stop_reason}")
    return next((b.text for b in reversed(got.content) if b.type == "text"), "")


#: The two phases a streamed reply arrives in, in order. ollama's own
#: field names, deliberately: `thinking` is what the API calls the chain
#: of thought and `content` is what it calls the answer, so a reader of
#: this module and a reader of ollama's docs see one vocabulary.
#:
#: **Not added to `run.KINDS`**, and that is the whole reason this is a
#: callback rather than a `Line`. `run.Line.__new__` silently relabels an
#: unknown kind `"scene"` -- it did that to 18 lines once and cost four
#: rounds of diagnosis aimed at the wrong half -- so a phase is reported
#: *beside* the transcript and never into it.
PHASES = ("thinking", "content")


def stream(role: Role, messages: list[dict],
           on: Callable[[str, str], None] | None = None,
           *, tag: str = "", supplied: dict | None = None) -> str:
    """One turn, streamed, reporting which phase each chunk belongs to. #931.

    Camille, playing: *"When we do the UI there should be a 'thinking...'
    displayed while reasoning is happening."* It can be **the model's
    actual phase rather than a spinner on a timer**: ollama keeps the chain
    of thought in a separate `thinking` field and emits those chunks
    **before** any `content`, so `on("thinking", chunk)` fires for exactly
    as long as the model is thinking and `on("content", chunk)` the moment
    the first answer token lands.

    Returns the finished answer, so a caller that wants no phase reporting
    gets `chat`'s behaviour with `on=None`.

    **On a model with no reasoning phase the callback simply never fires
    with `"thinking"`**, which is the right behaviour and comes free from
    reading the field rather than timing anything. The local 7B has none;
    the 14B on the desktop has a long one.

    **`schema` is deliberately not a parameter.** Every other call in a
    beat returns a JSON enum, and a partial object is worth nothing -- so
    `structured` keeps the non-streaming path and only `Director.react`
    reaches this. `#931` says so in as many words.

    **The prompt is passed through untouched**, which is not a nicety:
    `story/CLAUDE.md` records a reflow of identical words flipping this
    model 5 times out of 5, so a streaming variant that rebuilt or
    re-wrapped `messages` would be a different prompt wearing the same
    text. Nothing here reads inside them.

    The non-streaming `chat` stays for `check.py`, which must never depend
    on a server.
    """
    if not role.local:
        # The Anthropic path has its own streaming shape and `dm.py` is
        # unexercised live (#794), so this would be an untested branch
        # claiming a capability. Fall back rather than pretend.
        return chat(role, messages, tag=tag, supplied=supplied)
    options: dict[str, Any] = {
        "num_ctx": role.num_ctx,
        "temperature": role.temperature,
        "num_predict": role.max_tokens,
    }
    if role.seed is not None:
        options["seed"] = role.seed
    request = urllib.request.Request(
        f"{role.base_url.rstrip('/')}/api/chat",
        data=json.dumps({
            "model": role.model,
            "stream": True,
            "options": options,
            "messages": messages,
            **({} if role.think is None else {"think": role.think}),
        }).encode(),
        headers={"content-type": "application/json"},
    )
    began = time.monotonic()
    said: list[str] = []
    thought: list[str] = []
    try:
        with urllib.request.urlopen(request, timeout=role.timeout) as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    frame = json.loads(line)
                except ValueError:
                    # A partial frame is not an error worth raising on: the
                    # stream is newline-delimited JSON and a short read can
                    # split one. Skipping loses a chunk of text, where
                    # raising loses the whole reply.
                    continue
                chunk = frame.get("message") or {}
                for phase in PHASES:
                    piece = str(chunk.get(phase) or "")
                    if not piece:
                        continue
                    (thought if phase == "thinking" else said).append(piece)
                    if on is not None:
                        on(phase, piece)
                if frame.get("done"):
                    break
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise NoModel(
            f"{role.base_url} refused the request ({exc.code}): {detail}\n"
            f"Is {role.model!r} pulled? `ollama pull {role.model}`"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        # **Asked only now, on the path that already failed.** Still not
        # resident means the load never finished, which is environmental
        # and is what an instrument should skip on; resident means the host
        # had the model and did not answer, which is real and stays red.
        # `#1817`.
        never_loaded = not loaded(role)
        raise NoModel(
            f"nothing answered at {role.base_url}: {exc}\n"
            + ("The model is still not resident, so the load itself did not "
               "finish -- a cold load can exceed the timeout on its own.\n"
               if never_loaded else
               "The model IS resident, so this is not a cold load.\n")
            + "Start it with `ollama serve`, or play with --no-llm, which "
            "needs no model at all.",
            cold=never_loaded,
        ) from exc
    text = "".join(said)
    # **The same refusal `_ollama` makes, and it has to be here too.** A
    # reasoning model spends `num_predict` on thinking first, so an empty
    # answer beside a long chain is a budget fault and not a model with
    # nothing to say -- and `beat.py` would quietly print "The moment
    # passes." Two copies of one message would drift, so this names the
    # same cause in the same words as `_ollama`'s.
    if not text.strip() and thought:
        raise NoModel(
            f"{role.model} spent its whole {role.max_tokens}-token budget "
            f"thinking and left no answer "
            f"({len(''.join(thought))} characters of it).\n"
            f"A reasoning model needs `max_tokens` to cover thinking as "
            f"well: set it in saves/<campaign>.roles.json."
        )
    if CAPTURE:
        record(tag, role, messages, text, time.monotonic() - began,
               supplied=supplied)
    return text


# -- what was asked, and what was withheld ----------------------------------


#: Where a session writes every model call it makes, or empty for none.
#: **Off unless the environment says otherwise**, which is the whole of how
#: this stays out of the way: `check.py` runs `--solo --no-llm`, and
#: `story/CLAUDE.md` is explicit that nothing on this path may become
#: something the suite needs.
#:
#:     CE_CAPTURE=logs/keep.prompts.jsonl uv run scripts/play.py --play ...
CAPTURE = os.environ.get("CE_CAPTURE", "").strip()


def capturing() -> bool:
    """Is anything being written. Cheap enough to call per request."""
    return bool(CAPTURE)


def record(tag: str, role: Role, messages: list[dict], reply: str,
           took: float, *, supplied: dict | None = None,
           usage: dict | None = None) -> None:
    """Write down one call, verbatim, if `CE_CAPTURE` names a file.

    **`messages` goes down exactly as it was sent.** Never re-joined, never
    re-wrapped, never normalised: `story/CLAUDE.md` records a reflow of
    word-for-word identical text flipping this model 5 times of 5, so a
    record that tidied the prompt would describe a call nobody made. The
    whole value of a captured prompt is that it is the bytes.
    """
    if not CAPTURE:
        return
    record_raw(
        tag, model=role.model, vendor=vendor_of(role),
        base_url=role.base_url, messages=messages, reply=reply, took=took,
        supplied=supplied, temperature=role.temperature,
        max_tokens=role.max_tokens, seed=role.seed, usage=usage,
    )


#: What produced a reply, as a word a filter can trust. **Not inferred from
#: the model string later.** Camille's call: capturing from Anthropic is fine
#: *provided* a transcript says where its prose came from, so a fine-tune
#: only ever trains on prose we are licensed to train on.
#:
#: Derived at capture time from `Role.local`, which is the same test
#: `reachable` routes on -- so the label cannot disagree with the call that
#: was actually made. A reader matching on `model` instead would have to keep
#: a list of every model name in step with `roles.json`, and a local model
#: pulled under an unfamiliar name would read as unlicensed or, worse, the
#: other way.
LOCAL = "local"
ANTHROPIC = "anthropic"


#: What a row with no `vendor` is. **Never `LOCAL`.** Rows written before
#: the field existed carry no label, and a reader that defaulted them to
#: local would train on whatever happened to be in an old file. A corpus
#: pass must refuse this value rather than interpret it.
UNKNOWN = "unknown"


def vendor_of(role: Role) -> str:
    """`"local"` or `"anthropic"`, from the same test `reachable` routes on."""
    return LOCAL if role.local else ANTHROPIC


def vendor_of_row(row: dict) -> str:
    """The vendor a captured row declares, or `UNKNOWN`.

    **Fail closed.** An unlabelled row is not assumed local: the whole
    point of the field is that a fine-tune can only be built from prose we
    are licensed to train on, and a default would quietly reintroduce the
    guess it replaces. `#1773` reads this and refuses anything but `LOCAL`.

    A row whose `base_url` is an http host *is* provably local -- that is
    the definition `Role.local` uses, not an inference about a model name --
    so this reads it when the explicit field is absent. A row with neither
    is `UNKNOWN`.
    """
    said = str(row.get("vendor", "")).strip()
    if said:
        return said
    where = str(row.get("base_url", "")).strip()
    return LOCAL if where.startswith("http") else UNKNOWN


def record_raw(tag: str, *, model: str, vendor: str, base_url: str,
               messages: list[dict], reply: str, took: float,
               supplied: dict | None = None,
               temperature: float = 0.0, max_tokens: int = 0,
               seed: int | None = None, usage: dict | None = None) -> None:
    """Write one call down, whoever answered it.

    **Split out so the Anthropic DM can be captured too.** `dm.py` predates
    `llm.py` and holds no `Role`, so it could not reach `record` -- which
    meant the only path that produces prose we may **not** fine-tune on was
    the one path writing nothing down. The absence read as safety and was
    not: it was an uninstrumented hole.
    """
    if not CAPTURE:
        return
    row = {
        "tag": tag,
        "model": model,
        # **First field after the model on purpose.** It is what a corpus
        # filter reads, and `#1773` has to be able to refuse a row on it.
        "vendor": vendor,
        "base_url": base_url,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "seed": seed,
        "ms": round(took * 1000),
        "messages": messages,
        "reply": reply,
    }
    # **Whether the budget bound this call, from the server.** `#1783`.
    if usage:
        row["usage"] = usage
    if supplied is not None:
        row["supplied"] = supplied
    try:
        where = Path(CAPTURE)
        where.parent.mkdir(parents=True, exist_ok=True)
        with where.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        # **A capture that cannot be written must not end a session.** It is
        # an observation of the game, not part of it, and a full disk during
        # somebody's campaign is not a reason to stop playing.
        pass


def chat(role: Role, messages: list[dict], schema: dict | None = None,
         *, tag: str = "", supplied: dict | None = None) -> str:
    """One turn, against whichever backend the role names.

    `tag` names the job -- the same string `Spend.note` is given -- so a
    capture and the accounting agree by construction rather than by a second
    lookup. `supplied` is what the caller handed the model and what it
    withheld; only `beat.Director.react` fills it, and `record` says why.
    """
    started = time.monotonic()
    usage: dict = {}
    out = (_ollama(role, messages, schema, usage) if role.local
           else _anthropic(role, messages, schema))
    if CAPTURE:
        record(tag, role, messages, out, time.monotonic() - started,
               supplied=supplied, usage=usage or None)
    return out


def structured(role: Role, messages: list[dict], schema: dict,
               *, tag: str = "") -> dict:
    """One turn that must come back as an object. `{}` when it does not.

    A small model occasionally returns an empty string rather than JSON -- on
    a cold load, or when `num_predict` cuts it off mid-object. The caller is
    expected to have a fallback, because **the alternative is a retry loop
    that hides the failure**: the whole point of the affordance design is that
    a wrong answer is cheap, so a missing one should be too.
    """
    text = chat(role, messages, schema, tag=tag).strip()
    if not text:
        return {}
    try:
        got = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return got if isinstance(got, dict) else {}


def odds(role: Role, messages: list[dict], letters: tuple[str, ...]) -> dict[str, float]:
    """How likely each letter is as the answer, adding up to 1. `{}` without an answer.

    A hosted model shows no odds: what it says gets nearly all of them.
    """
    shown: list[dict] = []
    if role.local:
        started = time.monotonic()
        text = _ollama(role, messages, None, odds=shown)
        if CAPTURE:
            record("match", role, messages, text, time.monotonic() - started)
    else:
        got = structured(role, messages, {"type": "object", "properties": {"letter": {
            "type": "string", "enum": list(letters)}}, "required": ["letter"]}, tag="match")
        shown = [{"token": str(got.get("letter", "")), "logprob": 0.0}]
    out = dict.fromkeys(letters, 1e-6)
    for x in shown:
        if (token := str(x.get("token", "")).strip().upper()) in out:
            out[token] += math.exp(float(x.get("logprob", -99)))
    whole = sum(out.values())
    return {k: v / whole for k, v in out.items()} if whole > .01 else {}


# -- running several at once ------------------------------------------------


class Later:
    """Work already running. `get()` waits for it and returns the answer.

    **For overlapping model time with human time**, which is the only idle
    time in a beat worth reclaiming. `fan_out`'s docstring is clear that
    running companions together buys nothing against a default ollama,
    because the server generates one at a time -- but a person deciding
    what to say and type is several seconds during which the GPU does
    nothing at all, and that is free.
    """

    def __init__(self, job: Callable[[], Any]) -> None:
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._future = self._pool.submit(job)

    def get(self) -> Any:
        """The answer, or `None` if the job raised.

        Swallowed for the same reason `fan_out` swallows: a companion
        failing to answer should cost that character their turn, not end
        the session.
        """
        try:
            return self._future.result()
        except Exception:
            return None
        finally:
            self._pool.shutdown(wait=False)


def start(job: Callable[[], Any]) -> Later:
    """Begin now, collect later."""
    return Later(job)


def fan_out(jobs: list[Callable[[], Any]], *, limit: int = 8) -> list[Any]:
    """Run them together and keep the order. A job that raises yields `None`.

    **This buys nothing against a default ollama and is kept anyway.** Warmed
    and measured: 1 request 4.5s, 2 concurrent 8.7s, 4 concurrent 17.0s. That
    is linear -- the server generates one at a time, so the round costs N
    times one companion and not one.

    It stays for three reasons. It is correct either way; the ordering and
    error handling below are wanted regardless; and the two levers that make
    it pay are both outside this file -- `OLLAMA_NUM_PARALLEL` on the server,
    and a role pointed at a host with room to batch. A caller written against
    `fan_out` gets that for free the day either changes, where a caller
    written as a `for` loop would have to be found and rewritten.

    Exceptions are swallowed into `None` deliberately. One companion failing
    to answer should cost that character their turn, not end the session, and
    the caller can see which by the `None`.
    """
    if not jobs:
        return []

    def guarded(job: Callable[[], Any]) -> Any:
        try:
            return job()
        except Exception:  # a dead backend must not take the table with it
            return None

    with ThreadPoolExecutor(max_workers=min(limit, len(jobs))) as pool:
        return list(pool.map(guarded, jobs))


# -- is anybody there -------------------------------------------------------


def loaded(role: Role) -> bool:
    """Is the model resident on the host right now? `#1817`.

    One cheap call to `/api/ps`, no generation.

    **Deliberately NOT consulted before a call, and that is the whole
    design question on `#1817`.** A loaded model *expires on idle* --
    `/api/ps` carries an `expires_at` and goes empty by itself after a few
    quiet minutes on a perfectly healthy host. So "not resident" does not
    mean "will not answer", and an instrument that skipped on it would skip
    on most runs, which is the fault `scripts/CLAUDE.md` names first: *"A
    check that runs on half its runs is not a check."* Cold is not broken:
    a cold 7B loads in about 30s, and only the 9 GB model's measured 3m26s
    exceeds `TIMEOUT`.

    It is asked **after a call has already died**, where it discriminates
    cleanly: a load that never completed leaves the model unresident, while
    a timeout during generation leaves it resident. One cheap call on the
    failure path, none on the success path.

    Any failure answering counts as "not resident" -- a host that cannot be
    asked is not one with a model ready.
    """
    if not role.local:
        return True
    try:
        with urllib.request.urlopen(
            f"{role.base_url.rstrip('/')}/api/ps", timeout=5
        ) as fh:
            running = json.loads(fh.read())
    except Exception:
        return False
    return role.model in {str(m.get("model", ""))
                          for m in running.get("models", ())}


def reachable(role: Role) -> str:
    """`""` if that role can answer, else why not.

    Cheap -- a tag list, no generation -- so an instrument can decide between
    running and reporting a skip without paying for a turn. It does **not**
    check that the model is pulled, because `ollama pull` on a missing model
    is the error the first real call reports with the fix in it.
    """
    if not role.local:
        from . import dm

        return dm.available()
    try:
        with urllib.request.urlopen(
            f"{role.base_url.rstrip('/')}/api/tags", timeout=5
        ) as fh:
            tags = json.loads(fh.read())
    except Exception as exc:  # any failure here means "not reachable"
        return f"nothing answered at {role.base_url}: {exc}"
    have = {str(m.get("model", "")) for m in tags.get("models", ())}
    if role.model not in have:
        return (
            f"{role.base_url} is up but has no {role.model!r}.\n"
            f"Run: ollama pull {role.model}"
        )
    return ""


@dataclass
class Spend:
    """What a session asked of the models, so a run can say."""

    calls: int = 0
    by_role: dict[str, int] = field(default_factory=dict)
    empty: int = 0

    def note(self, role: str, *, ok: bool = True) -> None:
        self.calls += 1
        self.by_role[role] = self.by_role.get(role, 0) + 1
        if not ok:
            self.empty += 1

    def __str__(self) -> str:
        if not self.calls:
            return "no model calls"
        each = ", ".join(f"{k} {v}" for k, v in sorted(self.by_role.items()))
        tail = f", {self.empty} gave nothing" if self.empty else ""
        return f"{self.calls} model calls ({each}){tail}"
