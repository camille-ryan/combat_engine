"""Puts each person at the place whose own words name them. #2437.

A book that maps a town prints a key: "5. The Smithy", and under it who works there. The
import reads by the page, so the smith, the innkeeper and the guard of three places stood in
one scene and spoke in turns. Where the places are numbered no model is needed: whoever a
place names is at that place, and the party picks where to go (`town.Town`).

Whoever has an encounter of their own elsewhere in the book is met there and not here.
**Nobody is dropped for having no place**: who can't be put anywhere stays where they were.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from . import places, sight, townread

#: How far behind the key a page may still be about its people: questions and answers.
AFTER = 2
#: Fewer places than this with somebody to talk to is no town to walk through.
LEAST = 3
_RANK = {"lord", "lady", "sir", "captain", "sergeant", "brother", "sister", "father",
         "mother", "master", "mistress", "miss", "mrs", "dame", "uncle", "aunt",
         "old", "young", "the", "king", "queen", "baron"}
#: It is their place, and not only one they are spoken of at.
_LIVES = re.compile(
    r"\b(?:own(?:s|er|ed)?|runs?|lives?|homes?|houses|lair|proprietor|keeper|leads the|leader|"
    r"resides?|works?|sells?|found here|serves as|tends)\b", re.IGNORECASE)
#: What is there is told in another part of the book.
_ELSEWHERE = re.compile(
    r"\bencounter [A-Z]?\d|\b(?:described|detailed|found|covered) (?:in|on) [^.]{0,30}"
    r"\b(?:book|chapter|page)\b", re.IGNORECASE)
_SAID = re.compile(r"[.!?][\"'\u201d\u2019)]*$")


def _key(name: str) -> str:
    """The word that tells this one from others: "Lord Oswin" is Oswin."""
    words = [w for w in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", name)
             if len(w) > 2 and w.lower() not in _RANK]
    return words[0].lower().removesuffix("s") if words else ""


def _has(key: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(key)}(?:s|[\u2019']s)?\b", text, re.IGNORECASE))


def _own(text: str) -> str:
    """A last place's words, without the next heading and all that follows it."""
    lines = text.splitlines()
    for n, line in enumerate(lines[1:], 1):
        if (_SAID.search(lines[n - 1].rstrip()) and len(line) < 45 and not _SAID.search(line)
                and re.fullmatch(r"(?:[A-Z][\w'\u2019-]*|of|the|and|in|to|for)"
                                 r"(?: (?:[A-Z][\w'\u2019-]*|of|the|and|in|to|for))*",
                                 line.strip())):
            return "\n".join(lines[:n])
    return text


def home(name: str, listed: Sequence[places.Listed]) -> int | None:
    """Which place is theirs, by number in the list."""
    key = _key(name)
    if not key:
        return None
    if (mine := [n for n, p in enumerate(listed) if _has(key, p.name)]):
        return mine[0]
    at = {n: [s for s in re.split(r"(?<=[.!?])\s+", " ".join(p.text.split())) if _has(key, s)]
          for n, p in enumerate(listed)}
    at = {n: said for n, said in at.items() if said}
    lives = [n for n, said in at.items() if any(_LIVES.search(s) for s in said)]
    # A sort of creature is in many places, and has none of its own.
    if not name[:1].isupper() or (len(at) > 2 and name.rstrip().endswith("s")):
        return next(iter(at)) if len(at) == 1 else None
    return next(iter(lives or at), None)


def _joined(one: dict[str, Any], two: Mapping[str, Any]) -> None:
    """The same person, off another page."""
    for k, v in two.items():
        if isinstance(v, list):
            one[k] = [*one.get(k, ()), *(x for x in v if x not in one.get(k, ()))]
        else:
            one.setdefault(k, v)


def put_right(raw: dict[str, Any], pages: Mapping[int, str],
              say: Callable[[str], None] = print) -> dict[str, Any]:
    """The same adventure, with whoever a numbered place names at that place."""
    for listed in places.listed(pages):
        listed = [*listed[:-1], places.Listed(*(
            getattr(listed[-1], k) for k in ("number", "name", "other", "page")),
            _own(listed[-1].text))]
        _one(raw, listed, say)
    return raw


def _one(raw: dict[str, Any], listed: Sequence[places.Listed],
         say: Callable[[str], None]) -> None:
    at = {s["id"]: s for s in raw["scenes"]}
    asked = {q.get(k) for q in raw.get("quests", ()) for k in ("offered_by", "done_when")}
    road, on = [], raw["start"]
    while on and on not in road:
        road.append(on)
        on = next(iter(at[on].get("exits", ())), "")

    def near(sid: str) -> bool:
        lo, _, hi = str(at[sid].get("_pages", "0")).partition("-")
        return listed[0].page <= int(lo) and int(hi or lo) <= listed[-1].page + AFTER

    pools, rooms = [], {}
    for sid in road:
        scene = at[sid]
        people = scene.get("npcs", ())
        if scene["kind"] != "roleplay" or not near(sid):
            continue
        # Who comes in while the talk goes on is there because the page says so.
        homes = [None if p.get("comes") else home(p["name"], listed) for p in people]
        if len({*homes} - {None}) < 2:
            continue
        away = [h is not None and bool(_ELSEWHERE.search(" ".join(listed[h].text.split())))
                for h in homes]
        if any(away):
            gone = [p["name"] for p, a in zip(people, away, strict=True) if a]
            scene["npcs"] = [p for p, a in zip(people, away, strict=True) if not a]
            scene["to_tell"] = [t for t in scene.get("to_tell", ()) if t[0] not in gone]
            _no_brawl(raw, scene)
            known = " ".join(p["name"] for s in raw["scenes"] for k in ("npcs", "foes")
                             for p in s.get(k, ()))
            unmet = [n for n in gone if not _has(_key(n), known)]
            say(f"p{listed[0].page}: {', '.join(gone)}: met in a part of their own, "
                f"and not in {scene['name']!r}" + (
                    f". NOT READ YET: {', '.join(unmet)}" if unmet else ""))
        elif scene.get("affordances") or sid in asked:
            say(f"p{listed[0].page}: {scene['name']!r} has people of several places, and more "
                "that hangs on it: left as it was")
        else:
            pools.append(sid)
            for person, h in zip(people, homes, strict=True):
                if h is not None:
                    rooms.setdefault(h, []).append((sid, person))
    if len(rooms) < LEAST or raw.get("town"):
        return
    first, last = road.index(pools[0]), road.index(pools[-1])
    moved = {id(p) for them in rooms.values() for _sid, p in them}
    stay = [s for s in pools if any(id(p) not in moved for p in at[s]["npcs"])]

    def idle(sid: str) -> bool:
        """It tells of the places, and there is nobody in it and nothing to do."""
        scene = at[sid]
        return near(sid) and sid not in asked and (scene["kind"] == "rest" or (
            scene["kind"] == "roleplay" and not any(
                scene.get(k) for k in ("npcs", "affordances", "grants", "treasure"))))
    while first and idle(road[first - 1]):
        first -= 1
    drop = {s for s in road[first:last + 1] if (s in pools and s not in stay) or idle(s)}
    before = [*road[:first], *(s for s in road[first:last + 1] if s not in drop)]
    after = road[last + 1:]
    way_in = next((s for s in reversed(before) if at[s]["kind"] != "rest"), "")
    way_out = next((s for s in after if at[s]["kind"] != "rest"), "")
    if not way_in or not way_out:
        say(f"p{listed[0].page}: a town with people in it, but no way in or out: left as it was")
        return
    made: dict[int, dict[str, Any]] = {}
    names = [p["name"] for them in rooms.values() for _sid, p in them]
    for h, them in sorted(rooms.items()):
        place, folk, tell = listed[h], {}, []
        for sid, person in them:
            if (key := _key(person["name"])) in folk:
                _joined(folk[key], person)
            else:
                folk[key] = dict(person)
            tell += [[folk[key]["name"], t[1]] for t in at[sid].get("to_tell", ())
                     if t[0] == person["name"]]
        scene = {"id": f"place-{place.number}-p{place.page}", "kind": "roleplay",
                 "name": townread.titled(place.name), "_pages": f"{place.page}-{place.page}",
                 "npcs": [*folk.values()], "exits": []}
        scene["sets"] = townread.looks(place.text, names) or sight.title_only(scene)
        if tell:
            scene["to_tell"] = tell
        made[h] = scene
    for sid in stay:
        at[sid]["npcs"] = [p for p in at[sid]["npcs"] if id(p) not in moved]
        left = {p["name"] for p in at[sid]["npcs"]}
        at[sid]["to_tell"] = [t for t in at[sid].get("to_tell", ()) if t[0] in left]
    raw["scenes"] = [s for s in raw["scenes"] if s["id"] not in drop] + [*made.values()]
    whole = [*before, *(s["id"] for s in made.values()), *after]
    if raw["start"] in drop:
        raw["start"] = whole[0]
    at = {s["id"]: s for s in raw["scenes"]}
    for one, two in zip(whole, [*whole[1:], ""], strict=True):
        townread.leads(at, one, two)
    # A night before the town is slept on the road to it, and one behind it after.
    raw["town"] = {
        "name": "The town", "opens": way_in, "out": way_out,
        "out_says": "Go on from here, and leave the rest behind.", "needs": [],
        "places": [{
            "id": str(p.number),
            "name": townread.titled(p.name) + (f" ({townread.titled(p.other)})" if p.other else ""),
            "looks": townread.looks(p.text, names) or "You know only where it is.",
            "scenes": [made[n]["id"]] if n in made else []} for n, p in enumerate(listed)],
        "roaming": []}
    say(f"p{listed[0].page}: a town of {len(listed)} places, {len(made)} with somebody to talk "
        f"to: " + "; ".join(f"{s['name']}: {', '.join(n['name'] for n in s['npcs'])}"
                            for s in made.values()))


def _no_brawl(raw: dict[str, Any], scene: dict[str, Any]) -> None:
    """Without the choice to fight everybody the page names, and without that fight."""
    fights = {s["id"] for s in raw["scenes"] if s["id"] == f"{scene['id']}-if"}
    scene["affordances"] = [a for a in scene.get("affordances", ())
                            if a.get("leads_to") not in fights]
    if not scene["affordances"]:
        del scene["affordances"]
    raw["scenes"] = [s for s in raw["scenes"] if s["id"] not in fights]
