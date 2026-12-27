"""What a scene is called, when its page's heading was lost. #2353.

The player reads a scene's name. An import takes it from the page's headings, and where
a scan spoilt one it was the first sentence, cut off, or a block's bare label.
"""
from __future__ import annotations

import re
from typing import Any

#: Headings of a part of an encounter. They say nothing of what it is.
_LABELS = re.compile(
    r"\W*(?:setup|development|tactics|features? of the area|conclusion|build-?up|climax|"
    r"treasure|aftermath|ending|the encounter|encounter|introduction|"
    r"(?:adventure )?(?:synopsis|background)|[ivx\W]*begin)\W*", re.I)
#: A word that ends the first few words of a sentence, "The old mill | stands by".
_VERB = re.compile(
    r"\s(?:is|are|was|were|has|have|had|contains?|owns?|lies?|stands?|sits?|holds?|leads?|"
    r"rush|attacks?|occurs?|begins?|starts?|can|will|may|comes?|named|now|once|that|which|"
    r"where|who|when)\b.*", re.S)
_SMALL = {"with", "from", "into", "over", "under", "upon", "that", "this", "their", "your"}
FIRST, ON = "How it begins", "Further on"
ONE, SOME = "Against ", "A fight: "


def poor(name: str) -> bool:
    """Is this half a sentence, or a label, and no name?"""
    if name in (FIRST, ON) or name.startswith((ONE, SOME)) or (
            re.fullmatch(r"The(?: \S+){1,6}", name) and not _VERB.search(name)):
        return False
    words = [w for w in re.findall(r"[^\W\d_]{4,}", name) if w.lower() not in _SMALL]
    low = sum(w[0].islower() for w in words)
    return bool(_LABELS.fullmatch(name)) or not re.search(
        r"[^\W\d_]{2}", name) or low * 3 > len(words) or (
        name.rstrip().endswith((",", "-")))


def tidy(name: str) -> str:
    """A heading in capitals, or with a stray mark or letter ahead of it, as a name."""
    name = re.sub(r"^(?:\W+|[B-HJ-Z]\s+(?=[A-Z]{2}))+", "", " ".join(name.split()))
    if len(re.findall(r"[A-Z]", name)) > 3 and not re.search(r"[a-z]{2}", name):
        name = re.sub(r"[A-Z][A-Z'\u2019]*", lambda m: m[0].capitalize(), name)
        name = re.sub(r"(?<=\w )(?:Of|The|And|In|At|To|On|A|For|With)(?= )",
                      lambda m: m[0].lower(), name)
    return re.sub(r"(?<=[A-Za-z0-9]):(?=[A-Z])", ": ", name)


def _many(name: str, count: int) -> str:
    """Two or more of a kind."""
    if count < 2 or name.endswith("s"):
        return name
    return re.sub(r"man$", "men", name) if name.endswith("man") else re.sub(
        r"(?<=[^aeo])f$", "ve", name) + "s"


def _place(name: str) -> str:
    """The place or thing a sentence is about: "The old mill stands by" is the old mill."""
    first = _VERB.sub("", name)
    if first == name or not re.match(r"the\s", first, re.I) or not 2 <= len(first.split()) <= 7:
        return ""
    return first.rstrip(" ,;:")


def better(scene: dict[str, Any], first: bool) -> str:
    """A name out of what is in the scene."""
    if scene["kind"] == "combat" and scene.get("foes"):
        rank = {"solo": 0, "elite": 1, "standard": 2, "minion": 3}
        lead = min(scene["foes"], key=lambda f: (rank.get(f.get("rank", ""), 2), f["count"]))
        who = lead["name"].split(",")[0].strip()
        # Two or more of a kind are named by the kind. One is somebody.
        return f"{ONE}{who}" if lead["count"] == 1 and who[:1].isupper() else (
            f"{SOME}{_many(who.lower(), lead['count'])}")
    told = next((who for n in scene.get("npcs", ()) if n.get("knows")
                 and (who := n["name"].split(",")[0].strip())[:1].isupper()
                 and not who.startswith("The ")), "")
    return told or _place(scene["name"]) or (FIRST if first else ON)


def named(raw: dict[str, Any], say: Any = print) -> dict[str, Any]:
    """The same adventure, with a name for every scene a player could read."""
    for scene in raw["scenes"]:
        was = scene["name"]
        scene["name"] = tidy(was)
        if poor(scene["name"]):
            scene["name"] = better(scene, scene["id"] == raw["start"])
        if scene["name"] != was:
            say(f"{was[:50]!r} is called {scene['name']!r}")
    return raw
