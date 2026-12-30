"""The rarer things a page can say, and how each is written down. #2068.

`importer` writes this beside its brief, as `MORE.md`. **Every example is run**: the
driver `brief_more` puts each into an adventure, loads it, and looks that it changed
something. The same rule fails when a scene can hold a thing that neither page names.
Every example is ours and invented.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

#: Where an example goes, and what the page calls that place.
PLACES = {
    "module": "At the top of the module",
    "any": "On any scene",
    "roleplay": "On a roleplay scene",
    "combat": "On a combat scene",
    "challenge": "On a skill challenge",
    "rest": "On a rest scene",
    "puzzle": "A scene of kind `puzzle`",
    "vignette": "A scene of kind `vignette`",
    "foe": "On one line of `foes`",
    "ally": "On one line of `allies`",
    "trap": "On one line of `traps`",
    "affordance": "On one of `affordances`",
    "skill": "On one skill of a challenge's `primary` or `secondary`",
}


@dataclass(frozen=True)
class Extra:
    """One thing: where it goes, what on the page calls for it, and an example."""

    on: str
    when: str
    put: dict[str, Any]


EXTRAS = (
    # -- the module --------------------------------------------------------
    Extra("module", "A quest the page prints, with what it pays. `done_when` is the scene or "
          "the affordance that finishes it. `keeps` names an ally of that scene who has to live. "
          "`fails` lists the quests that are lost once this one is done.",
          {"quests": [{"id": "save-the-smith", "kind": "minor", "xp": 125, "coins": 50,
                       "offered_by": "guard-room", "done_when": "cellar",
                       "fails": ["hold-the-gate"], "keeps": "Tam",
                       "says": "Bring the smith home alive."}]}),
    Extra("module", "Something happens at a set time, wherever the party is. `unit` is `scene` "
          "or `rest`. `unless` is a scene or a flag that stops it.",
          {"timeline": [{"when": 4, "scene": "cellar", "unit": "rest", "unless": "next-room",
                         "says": "In four days the water reaches the cellar."}]}),
    Extra("module", "The party has only so many nights once it has done something. `lost` is "
          "read when they are late, and that is the end.",
          {"deadlines": [{"after": ["guard-room"], "until": "cellar", "nights": 1,
                          "says": "The bell will ring at the next dawn but one.",
                          "warns": "If you sleep again, you will be too late.",
                          "lost": "The bell rings, and nobody is there to stop it."}]}),
    Extra("module", "Where the rooms are, for the map a party sees as it explores: each floor "
          "with its rooms, and `at` is how far from the left and the top, 0 to 1. `scenes` is all "
          "that can happen in the room. A room that is left out has no place on it.",
          {"plan": [{"name": "The cellars", "rooms": [
              {"scenes": ["guard-room"], "at": [0.2, 0.7]},
              {"scenes": ["cellar"], "at": [0.6, 0.3]}]}]}),
    Extra("module", "A table the page rolls on when the party rests in some rooms. `least` is "
          "the lowest roll for a line, and `add` is what a quiet rest adds to the next. "
          "`grips` is an attack on the lowest Will. `calls` brings out who is in the room "
          "close by.",
          {"unquiet": [{"where": ["guard-room"], "add": 2, "events": [
              {"least": 9, "says": "A shutter bangs, and nobody can sleep."},
              {"least": 13, "says": "Something cold leans over you.",
               "grips": {"attack": 6, "says": "It speaks out of your friend's mouth."}},
              {"least": 16, "says": "A long scream comes from the wall.",
               "calls": {"rooms": {"guard-room": "cellar"},
                         "says": "The scream brought them."}},
              {"least": 19, "says": "A grey crow offers to answer questions.",
               "sells": {"who": "the grey crow", "gp": 20, "answers": [
                   {"says": "The cellar floods at night.", "before": "cellar"}]}}]}]}),
    # -- any scene ---------------------------------------------------------
    Extra("any", "Which part of the book it is in.", {"chapter": "Chapter 2"}),
    Extra("any", "Two scenes happen in one room. The dead stay dead there.",
          {"place": "the-mill"}),
    Extra("any", "The book is a map, and the party picks a way. A door may need rooms done "
          "first.",
          {"exits": ["next-room", "cellar"],
           "doors": [{"to": "next-room", "says": "Up the stairs, toward a light."},
                     {"to": "cellar", "says": "Down some steps, into the dark."}]}),
    Extra("any", "Cold, heat, height or smoke wears the party down, for so many hours.",
          {"exposure": ["frigid cold"], "hours": 16}),
    Extra("any", "They go without food or water.", {"without": ["water"], "hours": 72}),
    Extra("any", "There is no time to search until they find it.", {"pressed": True}),
    Extra("any", "How rough the way here is: `little`, `mostly` or `extensive`.",
          {"going": "mostly", "hours": 8}),
    Extra("any", "Why they can't stop here for five minutes. It is read to the players.",
          {"no_rest": "The roof is coming down."}),
    Extra("any", "Why they can't sleep here. `night_after` lists the fights that make it safe.",
          {"no_night": "They would find you in your beds.", "night_after": ["guard-room"]}),
    Extra("any", "They can sleep here, but start the day so many healing surges short.",
          {"no_night": "The damp gets into everything.", "night_costs": 1}),
    Extra("any", "What happens in the night, if they sleep here.",
          {"asleep": "You all dream of the same well."}),
    Extra("any", "A shop or a dealer. `top` is the highest level of item it has. `dealers` buy "
          "what is rare: `now`, `for you` or `auction`. `scrolls` and `also` take refs. "
          "`size` is `village` or `town`: buyers there can't pay for everything. `purse` is "
          "the gold one of them has to spend, if the page says.",
          {"shop": {"says": "The stall has a few good things.", "top": 3, "size": "village",
                    "dealers": [
              {"name": "Old Wren", "place": "at the stall", "ways": ["now", "auction"],
               "purse": 300,
               "says": "She buys what others won't touch."}]}}),
    Extra("any", "Somebody here can cure a disease, or raise the dead (`raises`), for what "
          "the ritual costs. `heal` is what they add to a Heal check, and only for a cure.",
          {"healer": {"who": "Mother Ash", "heal": 9, "raises": True}}),
    Extra("any", "Somebody is here only if they fought beside the party in an earlier "
          "fight and lived. `arrives` is read out then, and a choice with their name as "
          "`who` is there only then.",
          {"npcs": [{"name": "Tam", "wants": "to go home", "lived": "guard-room",
                     "arrives": "Tam limps in after you."}],
           "affordances": [{"id": "thank", "what": "thank him", "win": "He nods.",
                            "who": "Tam"}]}),
    Extra("any", "What is read depends on how the quests went. Use `done`, `undone`, or "
          "`among` with `least` or `most`.",
          {"read_if": [{"done": ["hold-the-gate"], "says": "The gate still stands."},
                       {"undone": ["hold-the-gate"], "says": "The gate lies in the road."}]}),
    # -- a fight -----------------------------------------------------------
    Extra("combat", "The size of the room in squares. `divided` and `gated` have a "
          "wall across: 12 by 9 at least. `gated` goes with `bars`.",
          {"room": {"width": 14, "height": 10, "kind": "divided"}}),
    Extra("combat", "What stands in the room to hide behind, and how many.",
          {"solid": {"pillar": 4, "stone altar": 1}}),
    Extra("combat", "The page has a map with squares: draw it, one letter a square. `#` is "
          "wall, `.` floor, `:` rubble, `p` where the party starts. The key says the rest: a "
          "foe's name, or ground that `is` solid, rough or open. `cover` is `in` for whoever "
          "stands there, `both` if it helps against them too, `past` for a low thing that "
          "hides whoever is behind it, and `dim` ground hides people. `{\"is\": \"bars\"}` is "
          "where the scene's `bars` are, and `{\"is\": \"danger\"}` where a danger is whose "
          "`position` is that letter. "
          "`+` is a shut door, and a door the page says more about has a letter: `locked`, "
          "`stuck` and `breaks` are its numbers, `barred`, `open` and `theirs` (the foes "
          "have the key) are true. "
          "`floor` is what is underfoot, one word, or rows and a key of its own.",
          {"map": {"floor": "stone",
                   "rows": ["##########", "#p......M#", "#p..bb...#", "#p..bb.oo#",
                            "#p.......#", "##########"],
                   "key": {"M": {"foe": "the miller", "on": ":"},
                           "o": {"is": "solid", "what": "millstone"},
                           "b": {"is": "rough", "what": "debris", "cover": "both",
                                 "dim": True}}}}),
    Extra("combat", "Traps the page lists beside its creatures, by the page's name.",
          {"traps": [{"name": "scythe in the wall", "count": 2}]}),
    Extra("combat", "The other side is `asleep`, `distracted` or `alert`.",
          {"readiness": "distracted"}),
    Extra("combat", "The page says they can be surprised if the party is quiet.",
          {"sneak": True}),
    Extra("combat", "Something in the room hurts, or slows whoever walks in it: a fire, a "
          "pit, a river, mud. `when` is `enter`, `start` or `end`. `spares` is whom it "
          "leaves alone. A covered pit is `hidden` and `once`.",
          {"dangers": [
              {"name": "a brazier", "says": "A brazier glows in the corner.",
               "when": ["enter", "end"], "position": "east", "size": 1, "damage": "1d6",
               "type": "fire"},
              {"name": "a pit", "says": "The floor gives way.", "when": ["enter"],
               "position": "middle", "size": 2, "hidden": True, "once": True,
               "damage": "1d10", "prone": True},
              {"name": "a stream", "says": "A stream cuts the room in two.",
               "position": "middle", "slow": "water", "when": ["end"], "drift": 2,
               "toward": "west", "skill": "athletics", "dc": 10, "spares": ["swimmers"]}]}),
    Extra("combat", "More a danger can do: `attack` and `against` for a roll, `half` on a miss, "
          "`ongoing` damage, `leaves` a condition `until` a `save`, the `next` turn's end or "
          "its `start`. `beside` reaches those next to it. `smokes` is hard to see through.",
          {"dangers": [{"name": "a vat", "says": "A vat of lye steams.", "when": ["end"],
                        "size": 2, "count": 2, "beside": 1, "attack": 6,
                        "against": "fortitude", "damage": "1d8+2", "half": True,
                        "type": "acid", "ongoing": 5, "leaves": ["slowed"],
                        "until": "next", "push": 1, "smokes": True}]}),
    Extra("combat", "A fire that `follows` a foe and spreads as it walks. `near` is damage for "
          "each burning square beside you. `quenched`: the challenge in this fight puts it "
          "out. A fight with a `complexity` has one, and each of its skills an `action`.",
          {"complexity": 1,
           "primary": [{"skill": "nature", "dc": 14, "what": "smother the flames",
                        "action": "standard"}],
           "dangers": [{"name": "the burning floor", "says": "The floor is on fire.",
                        "when": ["enter"], "follows": "the miller", "damage": "1d6",
                        "near": 1, "quenched": True, "spares": ["foes"]}]}),
    Extra("combat", "On the page's map, a sign on the floor that screams. `reach`: whoever is "
          "that near is struck too. `runs`: whoever it hits runs for that letter. `once_each`: "
          "each patch takes nobody twice.",
          {"map": {"rows": ["##########", "#p......a#", "#p..uu..a#", "#p......m#",
                            "#p......m#", "##########"],
                   "key": {"u": {"is": "danger"}, "a": {"is": "open", "what": "the way out"},
                           "m": "the miller"}},
           "dangers": [{"name": "a sign in the floor", "says": "Lines are cut into the floor.",
                        "when": ["enter"], "position": "u", "attack": 5, "against": "will",
                        "damage": "1d4", "type": "psychic", "reach": 5, "runs": "a",
                        "once_each": True, "spares": ["foes"]}]}),
    Extra("combat", "Water on one side of the room that reaches the middle, in one piece: "
          "`inward`.",
          {"dangers": [{"name": "the lake", "says": "Black water fills the east side.",
                        "position": "east", "inward": True, "slow": "water"}]}),
    Extra("combat", "Oil is harmless until it is `lit` by that sort of damage. A river that "
          "carries you may go over a waterfall: `falls` is what that does.",
          {"dangers": [{"name": "an oil pool", "says": "Oil lies on the floor.",
                        "when": ["enter"], "size": 3, "damage": "2d6", "type": "fire",
                        "lit": "fire"},
                       {"name": "the river", "says": "The river runs fast.",
                        "position": "middle", "slow": "water", "when": ["end"], "drift": 3,
                        "toward": "east", "falls": "2d10"}]}),
    Extra("combat", "Floor that holds at first and then opens under whoever is on it: "
          "`opens` in a later round, or on 'quake' as the scene's earthquake stops. `told` is "
          "read as it does.",
          {"dangers": [{"name": "the well", "says": "Old boards cover a well.",
                        "when": ["enter"], "size": 2, "damage": "2d10", "prone": True,
                        "opens": "round 3", "told": "The boards snap."}]}),
    Extra("combat", "A gate keeps the foes, or the party, out until it breaks. It needs a "
          "`gated` room. Give all four numbers as printed, or none: then only an obstacle that "
          "`opens` it does.",
          {"room": {"width": 14, "height": 10, "kind": "gated"},
           "bars": {"what": "the gate", "holds": "party", "hp": 40, "ac": 5,
                    "fortitude": 10, "reflex": 5, "says": "An iron gate shuts the way.",
                    "broken": "The gate falls."}}),
    Extra("combat", "Whoever stands by the gate reaches through it (`clear_beside`), small "
          "ones go between the bars (`slips`), and a lock `opens` it. `cover` is \"plain\" "
          "where the page says that it gives cover.",
          {"room": {"width": 14, "height": 10, "kind": "gated"},
           "bars": {"what": "the grate", "holds": "foes", "hp": 30, "ac": 5,
                    "fortitude": 10, "reflex": 5, "clear_beside": True, "cover": "plain",
                    "slips": ["the miller"], "says": "A grate stands between you.",
                    "broken": "The grate breaks."},
           "obstacles": [{"what": "the lock of the grate", "skill": "thievery", "dc": 16,
                          "action": "standard", "opens": "The grate swings back."}]}),
    Extra("combat", "A hero can spend an action to call somebody in. They are a line of `allies`, "
          "and not here until then.",
          {"allies": [{"name": "the healer", "role": "artillery"}],
           "obstacles": [{"what": "blow the horn for the healer", "action": "standard",
                          "calls": {"who": "the healer", "says": "She comes running."}}]}),
    Extra("combat", "A thing to work on with a skill in the fight: a lock, a wall, a lever. "
          "`throws` is something to tip over on them.",
          {"obstacles": [
              {"what": "the locked chest", "skill": "thievery", "dc": 18,
               "action": "standard"},
              {"what": "tip the cauldron over", "action": "standard",
               "throws": {"name": "the cauldron", "says": "Hot soup goes everywhere.",
                          "blast": 3, "attack": 5, "against": "reflex", "damage": "1d8+3",
                          "type": "fire"}}]}),
    Extra("combat", "More such work. `needs` is how many times running, `reach` how near you "
          "stand to its `position`. `stops`: nobody else arrives. `ends`: the fight is over, "
          "and only a player finds that out. A thing thrown far has a `burst`, and "
          "`puts_out` a kind of ground.",
          {"obstacles": [
              {"what": "block the tunnel", "action": "standard", "needs": 2, "stops": True,
               "position": "north", "reach": 2},
              {"what": "kneel at the shrine", "action": "minor",
               "ends": "The dead lie down again."},
              {"what": "fire the ballista", "action": "standard", "once": True,
               "throws": {"name": "the ballista", "says": "A bolt lands.", "burst": 1,
                          "attack": 7, "against": "reflex", "damage": "2d6",
                          "puts_out": "fire"}}]}),
    Extra("combat", "Something a hero does that makes a foe weaker until the fight is over: `hurt` "
          "is what it loses at once, and `attacks`, `damage` and `defences` what comes off "
          "them. `comes_if`: only a party that has been there, or with that flag, can do it.",
          {"obstacles": [
              {"what": "ring the old bell", "action": "standard", "position": "north",
               "reach": 0, "comes_if": "guard-room",
               "weakens": {"foe": "the miller", "says": "He claps his hands to his ears.",
                           "hurt": 20, "attacks": 2, "damage": 5, "defences": 2}}]}),
    Extra("combat", "Words that are not in Common. `says` is what everybody sees or hears, "
          "and `means` only a hero who has the language is told. On a notice or a find. A "
          "notice nobody can miss has no `skill` and no `dc`.",
          {"notices": [{"says": "They hiss at each other.",
                        "tongue": {"language": "draconic", "means": "Is it them?"}}],
           "finds": [{"says": "Runes run round the bowl.", "about": "the runes",
                      "tongue": {"language": "dwarven", "means": "Drink last."}}]}),
    Extra("combat", "A terrain power the page gives the room, by its ref.",
          {"features": [{"ref": "x2_10", "position": "north", "uses": 1}]}),
    Extra("combat", "Somebody fights on the party's side. `worth` says whether they take a "
          "share of the XP.",
          {"allies": [{"count": 2, "name": "the mill hands", "words": ["human"],
                       "role": "soldier", "rank": "minion", "worth": False}]}),
    Extra("combat", "Somebody helps a hero to a second wind and does not fight.",
          {"aid": {"who": "Tam", "says": "Tam drags you behind the cart."}}),
    Extra("combat", "One foe works a ritual while the others fight. `steps` is read as it "
          "goes on, `after` once it is over, by how far it got. A thing to work on `breaks` it.",
          {"rite": {"by": "the miller", "about": "the wheel", "bonus": 7, "dc": 20,
                    "action": "standard", "says": "He sings to the wheel.",
                    "steps": ["The wheel creaks.", "The wheel turns by itself."],
                    "after": ["The wheel is still.", "The wheel rocks, and stops.",
                              "The wheel will not stop."]},
           "obstacles": [{"what": "pull the miller's helper away", "action": "standard",
                          "breaks": "The song has lost its second voice."}]}),
    Extra("combat", "One foe asks an ally to change sides. `at` is the round.",
          {"allies": [{"name": "Brother Oak", "words": ["human"], "role": "soldier"}],
           "sway": {"by": "the miller", "whom": "Brother Oak", "at": 3,
                    "skills": ["diplomacy", "intimidate"], "bonus": 8,
                    "says": "\"Oak, you owe me.\"", "stays": "Oak shakes his head.",
                    "turns": "Oak looks away, and draws."}}),
    Extra("combat", "The ground shakes for a while. It hits everybody.",
          {"quake": {"says": "Tiles rain from the roof.", "attack": 5, "against": "reflex",
                     "damage": "1d6+3", "slides": 1, "starts": 2, "lasts": 3, "again": 6,
                     "xp": 100}}),
    Extra("combat", "What changes if somebody ran here from an earlier fight, or its talk "
          "went wrong. `join` puts them in this fight.",
          {"warned": {"by": ["guard-room"], "join": True, "readiness": "ready",
                      "says": "They have been waiting for you."}}),
    Extra("combat", "They hide and spring out only if they were told: an `ambush` with "
          "`told`.",
          {"warned": {"by": ["guard-room"], "readiness": "alert"},
           "ambush": {"dc": 15, "told": True}}),
    Extra("combat", "The page says what happens to heroes who run from this fight, or are "
          "caught. `stays`: the foes don't follow. `taken` is `prisoner`, `eaten`, `raised` "
          "or `dead`. `says` is read as they get away.",
          {"leaving": {"stays": True, "taken": "prisoner",
                       "says": "Nobody comes after you. Somebody laughs."}}),
    Extra("combat", "Nobody can leave this fight, and why. It is read to the players.",
          {"leaving": {"shut": "The door has fallen shut behind you."}}),
    Extra("combat", "The page says where heroes are taken who all fall here. `nights` long "
          "rests are gone by then, and without it 1d6. Without `beaten` the story ends.",
          {"beaten": {"to": "guard-room", "nights": 1, "says": "You wake on cold stone."}}),
    Extra("combat", "The page's own ending, if nobody lives through this.",
          {"if_wiped": "By spring the village has a new lord."}),
    Extra("foe", "It runs or gives up. The first of `when` that is so: `bloodied`, `hp`, "
          "`left` (so many still up) or `fallen` (somebody is dead). `how` is `runs` or "
          "`yields`. `together`: hit one that gave up, and all of them fight again.",
          {"quits": {"when": [{"left": 1}, {"bloodied": True, "how": "yields"}],
                     "together": True, "says": "He throws down his knife."}}),
    Extra("foe", "A flag goes up if it gave up or got away, and lives. An ally's `comes_if` can "
          "name that flag.",
          {"quits": {"when": [{"bloodied": True}], "how": "yields"}, "spared": "let-him-go"}),
    Extra("foe", "It gives up only if a hero talks it round. `unbloodied`: only a hero who is not "
          "bloodied may try.",
          {"quits": {"when": [{"bloodied": True}], "how": "yields",
                     "talk": {"what": "tell him it is over", "skills": ["intimidate"],
                              "dc": 16, "unbloodied": True}}}),
    Extra("foe", "It comes in a later round. With `every` it keeps coming, and `until` is the "
          "last round. `worth` false pays no XP.",
          {"at": 2, "every": 1, "until": 5, "worth": False, "says": "More climb the wall."}),
    Extra("foe", "Something other than a round brings it: `hit_by` (a ref), `fallen` "
          "(this many of its own kind), `left` (no more of the others than this are up), "
          "`bloodied_heroes`, `roll` (a d20, this or higher), or `acted`: these others have "
          "all had a turn, and it goes right after them from then on.",
          {"when": {"bloodied_heroes": 2}}),
    Extra("foe", "On a drawn map: it comes in once a hero has come onto a square of this "
          "letter. Any ground will do. For plain floor, give it a letter that `is` open.",
          {"when": {"reached": "c"}, "spot": "c"}),
    Extra("foe", "It only comes if somebody else is up to let it in.",
          {"at": 3, "needs": {"the miller": 1}}),
    Extra("foe", "The page's own hit points. `hurt` is what it has left as it comes in, and "
          "`spent` the powers it has used, by ref.",
          {"hp": 60, "hurt": 35, "spent": ["m1a2"]}),
    Extra("foe", "Where it starts: `spread`, `in the way`, `over the wall` for one that comes "
          "later, or beside somebody.",
          {"stands": {"beside": "the miller"}}),
    Extra("foe", "It does nothing until some others here have acted, and then always goes right "
          "after them.", {"goes_after": "the miller"}),
    Extra("foe", "It starts on the back of one of these, who are larger and here from the "
          "start.", {"rides": "the miller"}),
    Extra("foe", "It is nobody's friend, and fights the other foes here as well as the heroes.",
          {"apart": True}),
    Extra("foe", "An animal or a mindless thing can't open doors. `true` if the page has this one "
          "do it, `false` if one who could doesn't.", {"opens_doors": True}),
    Extra("foe", "On a map, one in another room comes when it sees the party or hears the "
          "fight. `sees`: only if it sees them. `start`: it is in the fight at once.",
          {"joins": "sees"}),
    Extra("foe", "On a map, the letter it starts at, or comes in at. For two lines of one "
          "name that come from two sides.", {"spot": "c"}),
    Extra("foe", "A power the page adds to it, by ref.", {"powers": ["m1a2"]}),
    Extra("foe", "The level the page prints for it.", {"level": 4}),
    Extra("foe", "The size the page prints, for one whose creature here is another size.",
          {"size": "large"}),
    Extra("ally", "No more of them than there are heroes, and only those who lived through "
          "an earlier fight.",
          {"count": 6, "per_hero": True, "lived": "guard-room"}),
    Extra("ally", "Only if something has happened, or not if it has: a flag that a choice "
          "raises, or an earlier scene. `surges` are the healing surges the page prints, "
          "for one who falls like a hero does.",
          {"comes_if": "guard-room", "unless": "cellar", "surges": 9}),
    Extra("trap", "It acts from the first round, and leaves the scene's own foes alone.",
          {"awake": True, "spares_foes": True}),
    # -- talking and trying ------------------------------------------------
    Extra("affordance", "It is there only if a quest is done, or only if it is not: "
          "`if_done`, `unless_done`.",
          {"if_done": "hold-the-gate"}),
    Extra("challenge", "The page's own number of failures, and successes they start with.",
          {"failures": 4, "ahead": 1}),
    Extra("challenge", "The level it is pitched at, if not the party's.", {"level": 6}),
    Extra("challenge", "How many successes one skill may give.", {"caps": {"arcana": 5}}),
    Extra("challenge", "A skill the page says always fails here, and what is told of it.",
          {"fails": {"intimidate": "Nothing you say can frighten him."}}),
    Extra("challenge", "It pays its XP to a party that loses, too.", {"xp_if_lost": True}),
    Extra("challenge", "What a won talk costs in gold, and which skill brings it down.",
          {"gift": {"gp": 400, "skill": "arcana", "less": [{"at": 2, "gp": 250}]}}),
    Extra("challenge", "It goes on all through a part of the adventure, a check or two before "
          "each scene. `spans` is those scenes, and `hurdles` what is in the way: what the "
          "party sees, and the skills that get past it, or any if it lists none. `group` "
          "makes everybody roll, and `surprises` is how many of those come up at most.",
          {"on_failure": "", "spans": ["next-room", "cellar"], "surprises": 1, "hurdles": [
              {"sets": "A guard sits on the stairs with his boots off."},
              {"sets": "A patrol comes round the corner.",
               "primary": [{"skill": "stealth", "dc": 12, "what": "get out of sight",
                            "group": "half"}]}]}),
    Extra("challenge", "What each failure of one that runs on does as it comes: `rouses` and "
          "the foes are ready, `ambush` and they lie in wait. `escapes`: a foe who gets away "
          "and would tell is a failure, by name or `true`. `feeds`: a choice that brings "
          "successes.",
          {"on_failure": "", "spans": ["guard-room", "cellar"],
           "hurdles": [{"sets": "A guard sits on the stairs with his boots off."}],
           "steps": [{"at": 1, "says": "People talk of strangers.", "about": "the talk"},
                     {"at": 2, "says": "The guards are doubled.", "about": "the guards",
                      "rouses": True, "ambush": {"dc": 15}}],
           "escapes": ["the miller"], "feeds": {"stir": 1}}),
    Extra("skill", "A good roll here counts for more than one, and a bad one too.",
          {"counts": 2, "misses": 2}),
    Extra("challenge", "What a lost challenge takes for the rest of the adventure.",
          {"cost": [{"what": "surge", "each": 2, "lasting": True,
                     "says": "This place will keep something of you."}]}),
    Extra("skill", "The number goes up each time it is tried.", {"rises": 2}),
    Extra("puzzle", "The players work something out themselves. Give `answers`, or `orders` "
          "for things said in the right order. A good check buys the next of `clues`.",
          {"puzzle": {"prompt": "It has a bed and never sleeps. What is it?",
                      "answers": ["a river", "river"],
                      "clues": ["It has a mouth, too."], "tries": 4}}),
    Extra("vignette", "Two of the party, or two sides, want different things and talk it out.",
          {"vignette": {"conflict": "whether to open the box",
                        "sides": [{"name": "the eager", "goal": "open it now",
                                   "slots": [0, 1]},
                                  {"name": "the careful", "goal": "leave it shut",
                                   "slots": [2, 3]}]}}),
)

#: What neither page has to name, and why.
OWN = {
    "id": "the draft has it", "kind": "the draft has it", "scenes": "the draft has them",
    "pages": "written as `_pages`", "tries": "read off `primary` and `secondary`",
    "more": "a buyer who was found by asking around",
    "does": "written straight into `throws`",
    "to_tell": "cut out of `sets`",
}


def page() -> str:
    """`MORE.md`."""
    out = ["# The rarer things a page can say", "",
           "Look here when the page says something `BRIEF.md` has no place for. Leave out "
           "what the page does not say. In the examples, names like `guard-room` stand for "
           "the ids of your own scenes and quests.", ""]
    for on, title in PLACES.items():
        mine = [e for e in EXTRAS if e.on == on]
        if mine:
            out += [f"## {title}", ""]
        for one in mine:
            out += [one.when, "", *(f"    {line}" for line in _lines(one.put)), ""]
    return "\n".join(out)


def _lines(value: Any, room: int = 84) -> list[str]:
    """JSON on one line where it fits, and else a line for each thing in it."""
    flat = json.dumps(value, ensure_ascii=False)
    if len(flat) <= room or not isinstance(value, dict | list) or not value:
        return [flat]
    named = isinstance(value, dict)
    out = []
    for i, (key, one) in enumerate(value.items() if named else enumerate(value)):
        lines = _lines(one, room - 1)
        lines[0] = (f"{json.dumps(key)}: " if named else "") + lines[0]
        lines[-1] += "," * (i < len(value) - 1)
        out += [f" {line}" for line in lines]
    return ["{" if named else "[", *out, "}" if named else "]"]
