#!/usr/bin/env python
"""What is a surge, a daily or an action point worth to the rest of the day? #314.

    uv run --extra train scripts/prices.py --out logs/prices.jsonl --days 2500
    uv run --extra train scripts/prices.py --out logs/prices-new.jsonl --days 500 \\
        --from-seed 45000000
    uv run --extra train scripts/prices.py --out logs/prices.jsonl --read \\
        --new logs/prices-new.jsonl

A day scores 1 when the party survives every fight with everybody, half for each
hero dead for good, and 0 when it is lost. A thing is worth as much as it raises
the score still to be expected, so its price is found by taking it away.

**What is taken is drawn by chance.** A party that is low on surges has often had a
hard day, and reading prices off how the days happen to go would mix up the two. So
before the second and the third fight each kind of supply is left alone half the
time, and otherwise a drawn share of it is taken from every hero.

**The prices are for today's AI and these four heroes.** An AI that uses its dailies
better makes them worth more.

`--new` is the check: days the fit has not seen. It has to guess them better than
one that only knows the level and how many fights are left.

It can be stopped: a day already played is not played again.
"""

from __future__ import annotations

import argparse
import importlib
import json
import multiprocessing
import os
import random
import sys
import time
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import heavy
import selfplay

#: Clear of the seeds the other tools play, and far from the ones held back.
SEEDS = 44_000_000
#: The supplies that are priced. A magic item's daily use is not a daily power: they
#: are counted apart, since one may well be worth more.
KINDS = ("surges", "dailies", "item uses", "points")
#: How often a kind is left alone.
SPARED = 0.5
#: Shuffled copies of the days, for the margins.
AGAIN = 400


def _dailies(powers: Any) -> dict[str, list[str]]:
    """The daily rows a hero can still use, its own and its items'."""
    left = [r for r in selfplay._dailies(powers.known) if not powers.used.get(r)]
    items = [r for r in left if r[0] == "i"]
    return {"dailies": [r for r in left if r not in items], "item uses": items}


def supplies(world: Any, heroes: list[int]) -> dict[str, float]:
    """What the party walks into a fight with, as the price model reads it."""
    from combat_engine.engine.components import ActionPoints, Health, Powers

    had: dict[str, float] = {"alive": len(heroes), "hp": 0.0,
                             **{f"had {k}": 0 for k in KINDS}}
    for e in heroes:
        body, pool = world.need(e, Health), world.get(e, ActionPoints)
        had["hp"] += body.hp / body.max_hp / len(heroes)
        had["had surges"] += body.surges
        had["had points"] += pool.points if pool else 0
        for k, rows in _dailies(world.need(e, Powers)).items():
            had[f"had {k}"] += len(rows)
    return had


def play(job: tuple[int, int]) -> dict:
    """One day, with supplies taken away, and what everybody had before each fight."""
    from combat_engine.engine.components import ActionPoints, Health, Ident, Powers
    from combat_engine.engine.events import Died

    level, seed = job
    draw = random.Random(f"{seed}:{level}:prices")
    fights: list[dict[str, float]] = []
    died: set[str] = set()
    back: set[str] = set()

    def before(world: Any, n: int) -> None:
        heroes = [e for e, who in sorted(world.each(Ident), key=lambda one: one[0])
                  if who.ref.startswith("c:")]
        # Who died must be gone from the next fight. #2193.
        back.update(died & {world.need(e, Ident).ref for e in heroes})

        def note(ev: Any) -> None:
            if ev.actor in heroes:
                died.add(world.need(ev.actor, Ident).ref)

        world.bus.on(Died, note)
        had, took = dict.fromkeys(KINDS, 0), dict.fromkeys(KINDS, 0)
        share = {k: 0.0 if n == 1 or draw.random() < SPARED else draw.random()
                 for k in KINDS}
        hp = 0.0
        for e in heroes:
            body, powers = world.need(e, Health), world.need(e, Powers)
            pool = world.get(e, ActionPoints)
            hp += body.hp / body.max_hp / len(heroes)
            rows = _dailies(powers)
            count = {"surges": body.surges, "points": pool.points if pool else 0,
                     **{k: len(v) for k, v in rows.items()}}
            gone = {k: sum(draw.random() < share[k] for _ in range(count[k]))
                    for k in KINDS}
            body.surges -= gone["surges"]
            if pool:
                pool.points -= gone["points"]
            for k, refs in rows.items():
                for ref in draw.sample(refs, gone[k]):
                    powers.note_use(ref, 0)
            for k in KINDS:
                had[k] += count[k]
                took[k] += gone[k]
        fights.append({"alive": len(heroes), "hp": round(hp, 3),
                       **{f"had {k}": v for k, v in had.items()},
                       **{f"took {k}": v for k, v in took.items()}})

    base = selfplay._weights("")
    try:
        got = selfplay.play((level, seed, selfplay.FAIR[level], base, base),
                            before=before)
    except Exception:
        return {"level": level, "seed": seed, "broke": traceback.format_exc()[-800:]}
    dead = round(got["parts"]["deaths"] / selfplay.DEATH)
    return {"level": level, "seed": seed, "lost": got["lost"], "dead": dead,
            "score": 0.0 if got["lost"] else 0.5 ** dead, "fights": fights,
            "died": sorted(died), "back": sorted(back),
            "seconds": got["seconds"]}


def days(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def table(played: list[dict]) -> dict[str, Any]:
    """One line for each second and third fight that was reached."""
    np = importlib.import_module("numpy")
    rows = [(i, d["level"], len(selfplay.FAIR[d["level"]]) - n, f, d["score"])
            for i, d in enumerate(played)
            for n, f in enumerate(d["fights"]) if n]
    return {"day": np.array([r[0] for r in rows]),
            "level": np.array([r[1] for r in rows]),
            "left": np.array([r[2] for r in rows]),
            "alive": np.array([r[3]["alive"] for r in rows], float),
            "hp": np.array([r[3]["hp"] for r in rows], float),
            "had": np.array([[r[3][f"had {k}"] for k in KINDS] for r in rows], float),
            "took": np.array([[r[3][f"took {k}"] for k in KINDS] for r in rows], float),
            "score": np.array([r[4] for r in rows], float)}


def _where(t: dict[str, Any]) -> Any:
    """The level and how many fights are left, every pair of its own."""
    np = importlib.import_module("numpy")
    return np.column_stack([(t["level"] == lv) & (t["left"] == n)
                            for lv in selfplay.LEVELS for n in (1, 2)]).astype(float)


def _fit(x: Any, y: Any, weight: Any) -> Any:
    """A logistic fit to a score between 0 and 1: each line counts as a day survived
    by its score, and as a day lost by the rest."""
    np = importlib.import_module("numpy")
    linear = importlib.import_module("sklearn.linear_model")
    pipe = importlib.import_module("sklearn.pipeline")
    prep = importlib.import_module("sklearn.preprocessing")
    model = pipe.make_pipeline(prep.StandardScaler(),
                               linear.LogisticRegression(max_iter=2000))
    both = np.concatenate([weight * y, weight * (1 - y)])
    model.fit(np.concatenate([x, x]), np.repeat([1, 0], len(y)),
              logisticregression__sample_weight=both)
    return model


def price(t: dict[str, Any], weight: Any) -> Any:
    """What taking one of each kind costs, in points of day score out of 100.

    Read off what was taken, with what the party had beside it, so a hard day before
    the draw is not charged to the draw.
    """
    np = importlib.import_module("numpy")
    x = np.column_stack([t["took"], t["had"], t["alive"], t["hp"], _where(t)])
    model = _fit(x, t["score"], weight)
    each = model[-1].coef_[0][:len(KINDS)] / model[0].scale_[:len(KINDS)]
    p = model.predict_proba(x)[:, 1]
    return -100 * each * np.average(p * (1 - p), weights=weight)


def margin(t: dict[str, Any]) -> Any:
    """How far off each price could be (95%): whole days drawn again, since the two
    lines of one day end the same way."""
    np = importlib.import_module("numpy")
    rng = np.random.default_rng(1)
    many = int(t["day"].max()) + 1
    got = [price(t, rng.multinomial(many, [1 / many] * many)[t["day"]] + 1e-9)
           for _ in range(AGAIN)]
    return 1.96 * np.std(got, axis=0)


def only(t: dict[str, Any], keep: Any) -> dict[str, Any]:
    return {k: v[keep] for k, v in t.items()}


def show(name: str, t: dict[str, Any]) -> None:
    np = importlib.import_module("numpy")
    got, off = price(t, np.ones(len(t["score"]))), margin(t)
    print(f"\n{name}: {len(t['score'])} fights, day score {100 * t['score'].mean():.0f}")
    for i, k in enumerate(KINDS):
        print(f"  one of the {k:10} {got[i]:+5.1f} +/- {off[i]:.1f}"
              f"   had {t['had'][:, i].mean():.1f}, taken {t['took'][:, i].mean():.1f}")


def check(t: dict[str, Any], new: dict[str, Any]) -> None:
    """Does what is left say how a day ends? Asked of days the fit has not seen."""
    np = importlib.import_module("numpy")

    def seen(one: dict[str, Any], full: bool) -> Any:
        parts = [_where(one)]
        if full:
            parts += [one["had"] - one["took"], one["alive"], one["hp"]]
        return np.column_stack(parts)

    ones = np.ones(len(t["score"]))
    off = [(_fit(seen(t, full), t["score"], ones).predict_proba(seen(new, full))[:, 1]
            - new["score"]) ** 2 for full in (False, True)]
    many = int(new["day"].max()) + 1
    # A day's two lines end alike, so the margin is taken over days.
    gain = np.bincount(new["day"], off[0] - off[1], many)[np.unique(new["day"])]
    mean, err = gain.mean(), 1.96 * gain.std(ddof=1) / len(gain) ** 0.5
    print(f"\non {len(gain)} new days: missed by {off[0].mean():.4f} knowing the level and"
          f" the fights left, {off[1].mean():.4f} knowing what is left too")
    print(f"  better by {mean:.4f} +/- {err:.4f} a day:"
          f" {'PASSED' if mean - err > 0 else 'DID NOT PASS'}")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, type=Path, help="the days, one a line")
    ap.add_argument("--days", type=int, default=0, help="how many, all levels together")
    ap.add_argument("--from-seed", type=int, default=SEEDS)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--read", action="store_true")
    ap.add_argument("--new", type=Path, help="days the fit has not seen, for the check")
    args = ap.parse_args()
    if not args.read:
        done = {(d["level"], d["seed"]) for d in days(args.out)}
        jobs = [(selfplay.LEVELS[i % 3], args.from_seed + 100 * (i // 3))
                for i in range(args.days)]
        jobs = [j for j in jobs if j not in done]
        if 3 * len(jobs) > heavy.FIGHTS:
            heavy.take("cpu", "prices.py " + " ".join(sys.argv[1:]))
        print(f"{len(done)} already played, {len(jobs)} to play", flush=True)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with (multiprocessing.get_context("spawn").Pool(args.jobs, maxtasksperchild=20)
              as pool, args.out.open("a") as out):
            for n, day in enumerate(pool.imap_unordered(play, jobs), 1):
                out.write(json.dumps(day) + "\n")
                out.flush()
                if n % 100 == 0:
                    print(time.strftime("%H:%M"), n, "of", len(jobs), flush=True)
    got = days(args.out)
    broke = [d for d in got if "broke" in d]
    got = sorted((d for d in got if "broke" not in d),
                 key=lambda d: (d["seed"], d["level"]))
    print(f"{len(got)} days, {len(broke)} broke;"
          f" {sum(d['lost'] for d in got)} lost, {sum(d['dead'] > 0 for d in got)}"
          " with somebody dead")
    marked = [d for d in got if "died" in d]
    print(f"{sum(bool(d['back']) for d in marked)} days had a hero back after dying;"
          f" {sum(len(d['died']) != d['dead'] for d in marked)} counted the dead wrong")
    for d in broke[:3]:
        print(d["broke"].strip().splitlines()[-1])
    if not args.read:
        return 0
    t = table(got)
    show("all", t)
    for n in (2, 1):
        show(f"{n} fight(s) left", only(t, t["left"] == n))
    for lv in selfplay.LEVELS:
        show(f"level {lv}", only(t, t["level"] == lv))
    if args.new:
        check(t, table([d for d in days(args.new) if "broke" not in d]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
