"""Building `data/game.db` from the compendium.

Destructive and idempotent: the database is recreated from scratch every
run, so the only way to change what is in it is to change a parser.

Two files come out, and **neither is redistributable**. Both are built from
your own copy of the compendium and both are gitignored:

* `data/game.db` -- every row's numbers, plus the mechanical text each was
  written from. The numbers are facts about a game system and not protectable;
  the text is the publisher's sentences, which is why this file does not ship.
  An earlier version of this docstring called it distributable, which was
  wrong the moment the specs went into it.
* `localization/names.json` -- ids to printed names and flavour.

What *is* distributable is `src/` -- the engine and the hand-written content,
which hold ids and mechanics and no prose at all. `scripts/leaks.py` is what
holds them to it.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from html import unescape
from pathlib import Path

from combat_engine.db import (
    FROM_A_BOOK,
    GAME,
    NAMES,
    SOURCE,
    book_names,
    localisation,
    sealed,
)

from . import feat, item, sanitise, wields
from . import monster as monster_parser
from . import power as power_parser

#: The project's scope, from the README: characters to 10, monsters to 13.
MAX_POWER_LEVEL = 10
#: **Three past the character cap, and that is deliberate rather than
#: stale.** Camille's ruling on `#1695`, asked directly:
#:
#: > *"I think it's fine to leave it at 13 and write down why."*
#:
#: So here is why. It was set for the **+3 encounter band** -- a level-10
#: party drawing three levels up -- and `cb0e3005` later clamped that band
#: to the tier, on Camille's call that `level + 3` is appropriate *within*
#: heroic and not across into paragon. `loader.pick` does:
#:
#:     lo, hi = max(lo, floor_), min(hi, floor_ + 9)
#:
#: with `floor_` the tier floor, so a heroic party is held to 1..10 and
#: the three extra levels are **unreachable from heroic at all**.
#:
#: They are reachable from **paragon**, whose floor is 11 -- and paragon is
#: explicitly deferred: *"Paragon will be in scope later. Just defer
#: anything paragon until then"* (`#484`). So the 694 rows at levels 11 to
#: 13 are already imported for the tier that will want them and cannot be
#: drawn by the tier that is in scope.
#:
#: Measured 2026-12-02: 2,448 monsters at levels 1..10 and **694** at 11
#: to 13. Lowering this to 10 would drop those 694 and buy nothing a
#: heroic fight can observe; leaving it saves re-importing them. #1695.
MAX_MONSTER_LEVEL = 13
#: The eight Player's Handbook classes. Powers from later books are
#: still ingested for these classes -- the `source` column says which
#: book a row came from, so narrowing to PHB1 is a query and not a
#: rebuild.
#:
#: Every class except the hybrids. The eight Player's Handbook ones came
#: first and were the whole list for a long while; the rest are here so
#: their powers are in the database at all -- a class still needs a
#: `chargen.ClassLine` before any of its rows mean anything.
CLASSES = (
    "Cleric", "Fighter", "Paladin", "Ranger",
    "Rogue", "Warlock", "Warlord", "Wizard",
    "Ardent", "Artificer", "Assassin", "Avenger", "Barbarian", "Bard",
    "Battlemind", "Druid", "Invoker", "Monk", "Psion", "Runepriest",
    "Seeker", "Shaman", "Sorcerer", "Swordmage", "Warden",
    # **The 26th, and it is one word rather than a chassis.** `#599`, in
    # scope on Camille's ruling: *"in scope, add it."*
    #
    # That issue's own correction says it *"wants a hand-transcribed
    # `ClassLine`"*, because `chargen._from_the_book` derives one from the
    # already-gated `class` table and so cannot bootstrap a class the
    # table does not carry. True -- and the gate is **this list**, not
    # `chargen.CLASSES`. The two were conflated: this one is the printed
    # names the import filters on, `chargen.CLASSES` is a dict of
    # `ClassLine`s, and `chargen` ends with `CLASSES.update(
    # _from_the_book())`. So a name here makes the table carry the row and
    # the derived route fills the chassis.
    #
    # Checked through the parse-level harness before the rebuild rather
    # than after it: hp 12 + 5 a level, 2 surges, cloth, +1 Fortitude and
    # +1 Will, simple melee and simple ranged, 4 skill picks from 11.
    # Shadow power source, striker.
    "Vampire",
)  # fmt: skip

SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE monster (
  ref TEXT PRIMARY KEY, id INTEGER, level INTEGER, role TEXT,
  minion INTEGER, leader INTEGER, elite INTEGER, solo INTEGER,
  size TEXT, origin TEXT, kind TEXT, keywords TEXT, xp INTEGER,
  hp INTEGER, regeneration INTEGER,
  ac INTEGER, fort INTEGER, ref_def INTEGER, will INTEGER,
  initiative INTEGER, speed INTEGER, modes TEXT, scores TEXT,
  resist TEXT, vulnerable TEXT, immune TEXT, senses TEXT,
  book TEXT, rank TEXT,
  dialect TEXT, score REAL, conjuration INTEGER,
  -- The printed alignment word, or '' where the entry prints none. Stored as
  -- the word rather than a flag because `i2195p1` distinguishes `evil` from
  -- `chaotic evil`; see `etl.monster.Monster.alignment`. #1421.
  alignment TEXT,
  -- What turns a printed `Regeneration N` off. Stored beside the amount for
  -- the reason `resist`/`vulnerable`/`immune` are: it is a property of the
  -- creature, not a thing a row does. Camille's call, #602.
  regen_unless_damaged_by TEXT, regen_unless_struck_by TEXT,
  -- **Why this whole entry is unfit to field, or NULL.** A real attack that
  -- lost its defence's name cannot be played, and #600 drops the entire entry
  -- for one defective part. A roll the import pasted in is not that, and is
  -- gone before this is asked: `etl.monster._drop_pasted_roll`. #612.
  --
  -- Derived here rather than listed in `loader.UNUSABLE`, because an entry
  -- may have no row written yet, and then there is nothing to hang a
  -- `defect=` on. The page is read here and nowhere else, so this is where
  -- the fact belongs.
  defect TEXT,
  -- **What the stat block's printed `Equipment :` line names**, as JSON:
  -- `[{"kind": "weapon", "slug": "short-sword"}, ...]`. `#1220`.
  --
  -- 2,531 of 5,326 entries print one and it is a plain list. Until this
  -- column existed `loader` spawned every creature with a bare `Gear()`,
  -- so `c.wielding`, `c.held` and `Gear.main` were permanently False for
  -- every monster and `actions._loading` could never offer one a reload --
  -- which is why `WeaponLoaded` had never fired for a monster and five
  -- rows were marked `etl.monster.weapon()`.
  --
  -- **Only our own vocabulary is stored, never the printed words.** Each
  -- entry is matched against `weapon.slug`, the six `armour.ARMOUR`
  -- keys, light/heavy shield, the four ammunition nouns and the implement
  -- families; anything that matches nothing is **dropped**. So a printed
  -- name cannot reach this column by construction rather than by a gate
  -- watching it -- measured, 4,689 entries classified and 983 dropped,
  -- and the dropped ones are robes, cloaks, kits and potions.
  equipment TEXT,
  -- The printed `Saving Throws` line: `{"all": 2, "charm": 7}`. Each number
  -- is the whole bonus to that throw. `{}` where the card prints none. Read
  -- off the card and never off the rank. #2048.
  saves TEXT,
  -- The printed `Action Points` number, NULL where the card has no such line.
  -- It is not always what the rank gives: one elite prints 2 and four
  -- ordinary creatures print 1. `loader` says what a NULL plays as. #2054.
  action_points INTEGER,
  -- What the `Resist` line prints that is no type of damage:
  -- `{"insubstantial": 1, "variable": 10, "uses": 2}`. #2202.
  standing TEXT,
  -- The ground its `Speed` line says doesn't slow it: `["forest", "ice"]`. #2669.
  walks TEXT
);
CREATE INDEX monster_book ON monster(book, level);
CREATE INDEX monster_level ON monster(level, role);

CREATE TABLE monster_power (
  ref TEXT PRIMARY KEY, monster_ref TEXT, idx INTEGER, section TEXT,
  usage TEXT, action TEXT, recharge INTEGER, keywords TEXT, spec TEXT
);
CREATE INDEX monster_power_owner ON monster_power(monster_ref);

-- **A printed ability several stat blocks each own a private copy of.**
-- `#1392`, `#1622`.
--
-- `monster_power` mints a ref per block, so one printed ability is 2 to
-- 100 refs and a clause reading *"when an ally uses that ability"* has no
-- handle. The shared token `_opaque_shared_abilities` already mints --
-- `x12_<digest of the printed name>`, stable across corpus growth because
-- it is a digest rather than a counter -- was cited in 43 specs and
-- resolved to nothing. This is the row it needed.
--
-- Deliberately **not** a column on `monster_power`: an ability belongs to
-- its block and this says which blocks share a printing, which is a
-- relation and not a property. The join also keeps `monster_power`'s own
-- shape, which five passes read.
CREATE TABLE shared_ability (
  ref TEXT, copy_ref TEXT, PRIMARY KEY (ref, copy_ref)
);
CREATE INDEX shared_ability_copy ON shared_ability(copy_ref);

CREATE TABLE common_word (
  word TEXT PRIMARY KEY, documents INTEGER
);

CREATE TABLE power (
  ref TEXT PRIMARY KEY, id INTEGER, class TEXT, level INTEGER,
  usage TEXT, action TEXT, kind TEXT, reach TEXT, keywords TEXT,
  books TEXT, spec TEXT, score REAL,
  -- Which weapons this power's own text is about, as JSON: the groups and
  -- shapes its Requirement **gates** on, and the ones a rider merely **rewards**.
  -- Two axes because they are two relationships, and NULL for the great majority
  -- of rows that mention no weapon at all. `etl/wields.py` fills it; three
  -- consumers were asking this by substring match before it existed. #237.
  wields TEXT,
  -- **Which class and chassis GRANT this row**, as a JSON list of
  -- `"<class>:<chassis>"`, or NULL for the great majority that no class
  -- feature names.
  --
  -- A level-0 power row is a thing a class feature hands over, and
  -- nothing narrowed it: `chargen.loadout` filters class features on
  -- `class_feature.build` (through `_chassis_map`) and a `p` ref is
  -- absent from that map, so `.get` returns `""` and `""` means
  -- class-wide. Measured on the dealer: `p12660` is granted by
  -- Barbarian/Berserker, Fighter/Knight and Paladin/Cavalier, and a
  -- fighter **weaponmaster** was dealt it on every seed. 72 level-0 rows
  -- are in that state.
  --
  -- **A list, because three of the four sharp cases are shared across
  -- classes.** `p1455` is granted by Cleric/Templar, Cleric/Warpriest
  -- *and* Druid/Sentinel -- so narrowing to one string would withhold it
  -- from a cleric who should have it, and no narrowing at all hands it to
  -- a druid who is not a Sentinel. JSON, like `deity.domains` and
  -- `background.skills`.
  --
  -- **NULL when any citing feature is class-wide**, which is the safe
  -- direction: a blank `build` means every character of the class has the
  -- feature, so the grant is class-wide and must not be narrowed. #1259.
  granted_by TEXT,
  -- The printed `Prerequisite:` line as a tree, same shape and the same
  -- parser as `feat.prereq`. 137 heroic rows print one and all 137 are
  -- declared, so without this they are dealt to characters who do not meet
  -- them and nothing downstream can refuse them even in principle. #1044.
  --
  -- Filled by a **late pass** rather than by `_powers`, the way `wields`
  -- is, and for a sharper reason: the opaque-clause dictionary in
  -- `prereq_term` is global across feats and powers, so a clause both
  -- tables print must get one id. That numbering lives in `feat.feats`,
  -- which runs after `_powers`, so the column is written by an UPDATE
  -- from there.
  prereq TEXT,
  -- How many atoms of this row's prerequisite stayed opaque. `feat` carries
  -- the same column for the same reason: a tree that parsed nothing and a
  -- row with no prerequisite both hold NULL in `prereq`, and only this
  -- tells them apart.
  unparsed INTEGER
);
CREATE INDEX power_class ON power(class, level);

-- `ref` is the compendium's own id, `c<id>`, and the printed name goes to the
-- localisation like every other printed name. **This table had neither**: it was
-- keyed on `name`, which is the printed word, so a class had no identity apart
-- from what it is called.
--
-- `name` stays, as the **slug** -- the matching key the content tree is
-- organised by, which `cls=` uses at 6,070 sites and 27 directories. That is
-- the distinction the weapon work settled: a slug serving as a *key* is fine
-- and a slug serving as the *identity* is the fault. So this is additive and
-- moves no call site. #339.
CREATE TABLE class (
  name TEXT PRIMARY KEY, role TEXT, source TEXT,
  -- **The POWER source -- arcane, martial, divine, primal, psionic,
  -- shadow -- and not the book.** `source` directly above is the book
  -- citation, which is the collision that made `#1094` report this data
  -- as existing nowhere: a reader checking `class.source` finds a
  -- populated column of the wrong thing.
  --
  -- 300 feat prerequisites ask about this and `chargen.meets` answered
  -- False to every one of them before the column existed. Six values on
  -- 46 classes; the feats name five of them (martial 107, divine 93,
  -- arcane 43, primal 31, psionic 26), and no feat gates on `shadow`.
  power TEXT,
  hp_first INTEGER, hp_per_level INTEGER, surges INTEGER,
  defences TEXT, armour TEXT, weapons TEXT, implements TEXT,
  abilities TEXT, ref TEXT, id INTEGER,
  -- How many trained skills this class chooses at 1st level, on top of
  -- the ones it is simply given. See `class_skill.granted`.
  skill_choices INTEGER
);
CREATE INDEX class_ref ON class(ref);

-- Who is trained in what. **`engine/skills.py` named this absence in its
-- own module docstring** -- "there is no training model: `game.db` carries
-- no skill list per class, so nothing here decides who is trained and the
-- +5 is not applied by default" -- and 16 rows carry a marker for it, 14
-- of them spelled `chargen.skill_training()`.
--
-- Two kinds of row, which the page prints as two sentences and which
-- `granted` separates:
--
--   granted=1  the class simply has it. "Trained Skills: Stealth."
--   granted=0  it is in the pool to choose from. "Class Skills: ..."
--
-- A granted skill is also printed in the pool, and that is checked rather
-- than assumed: all 25 classes' granted skills are a subset of their own
-- pool, so the `ability=""` fallback below never fires. Measured, 0 rows.
--
-- `ability` is the page's bracketed word, and it is **not** needed to do
-- the sum -- `engine/skills.py` already carries skill -> ability as "the
-- one piece of rules data here ... the same table for every class", and
-- `skills.modifier` reads it from there. It is stored as a **cross-check**
-- of both: the page and that table are independent statements of the same
-- fact, and a disagreement would mean the parse drifted or the table is
-- wrong. All 205 rows agree today. Keeping it costs a column and buys the
-- only evidence either one is right.
--
-- Skill names are rules vocabulary, not printed names: all 17 are in
-- `dsl.SKILLS` already and the tree writes `skill:stealth` as a modifier
-- key in 50 files. Nothing to scrub.
CREATE TABLE class_skill (
  class TEXT, ref TEXT, skill TEXT, ability TEXT, granted INTEGER,
  -- **Which BUILD's printed list this row belongs to**, '' for the class's
  -- own. The compendium files a build as its own `Class` entry --
  -- `Paladin (Blackguard)` -- and this table used to keep one row per
  -- class, so a build's list was read off its base. Harmless for 18 of the
  -- 25 printed variants and wrong for seven, all seven of which
  -- `chargen.declared_chassis` deals: a blackguard was trained from a pool
  -- missing four of its printed skills and offering three it never had.
  --
  -- The slug, matching how `chargen` names a chassis (`blackguard`), not a
  -- second printed string. `''` and not `'original'`: the empty string is
  -- the database saying "the class's own list", and mapping `original` onto
  -- it is the reader's job. #1423.
  build TEXT
);
CREATE INDEX class_skill_class ON class_skill(class);
CREATE INDEX class_skill_ref ON class_skill(ref);

-- The features themselves, which `class` above never carried. Only the
-- chassis numbers were read off the page, so every `cf:` ref in the tree
-- was written from a paraphrase or guessed outright -- and `spec.py`
-- answered "no such row" for all of them, which read as "this feature
-- has no printed text" rather than "nobody imported it".
--
-- Keyed by page order rather than by name: the name is trademarked and
-- lives in `localization/names.json` with every other printed name, so a
-- ref can be written into tracked source and `leaks.py` stays honest.
-- Familiars and beast companions, never imported. `c.familiar()` and the
-- three rows that call it were written against no text at all, and the
-- eleven beast companions carry the full stat block -- ability scores,
-- defences, hit points, attack bonus -- that the ranger's beast rows and
-- `cf:ranger-style-beast` were blocked on.
CREATE TABLE companion (
  ref TEXT PRIMARY KEY, kind TEXT, spec TEXT
);

-- One named ability off a companion's page. **The unit a clause can cite**,
-- which `companion` alone could not be: 64 of the 105 rows print 66 named
-- abilities inside their spec, and with no ref for them the printed name
-- stayed in the spec as prose -- a name `spec.py` hands an author
-- verbatim, which is tier 2 by `#447`'s ordering. `#1682`.
--
-- The same arrangement `monster_power` has for a stat block, and for the
-- same reason: without a ref each, a clause naming one has nothing to
-- point at and `_self_named_clauses` cannot help, because here the label
-- **is** the name.
CREATE TABLE companion_power (
  ref TEXT PRIMARY KEY, companion_ref TEXT, idx INTEGER,
  section TEXT, spec TEXT
);
CREATE INDEX companion_power_owner ON companion_power(companion_ref);

-- Which powers a build's own page lists. The Essentials builds print
-- their whole set on the class page and mark almost none of it as a
-- feature -- only 2 of 24 pages use a "Feature" card at all -- so this
-- is deliberately a build-to-power map and NOT a feature list. It is
-- what `chargen.BUILDS` has been guessing at.
CREATE TABLE build_power (
  class TEXT, build TEXT, ref TEXT, PRIMARY KEY (class, build, ref)
);

-- One leg of a class's fork, as the class's own page lists it.
--
-- **The printed list is the authority on what the legs are**, which is what
-- #235 settled and what `chargen.BUILDS` has been guessing at since it was
-- written. Every class page carries a `Build Options:` line -- an enumerated,
-- comma-separated list closed by a period -- and every entry on it has its own
-- section further down the page. **90 legs across 25 of 25 classes, and 90 of
-- 90 sections found**, so the model needs no fallback for the case it was built
-- for and there is nothing here left to tune.
--
-- Keyed by **page order**, like `class_feature` and for the same reason: the
-- entry's name is the printed one and lives in `localization/names.json`, so a
-- leg can be written into tracked source and `leaks.py` stays honest.
--
-- `ability` and `second` are the fork the leg's own section states, and they
-- are blank far more often than you would expect: 55 of the 90 state both, 24
-- state one, and **11 state neither**, because the class line above them
-- already did ("All wardens rely on Strength"). **Parse, or store nothing**:
-- two independent readers run over the section and a disagreement is recorded
-- as blank rather than resolved, which voided exactly the legs a spot-check
-- had found wrong.
CREATE TABLE build_option (
  ref TEXT PRIMARY KEY, class TEXT, ord INTEGER,
  ability TEXT, second TEXT, spec TEXT
);
CREATE INDEX build_option_class ON build_option(class, ord);

CREATE TABLE class_feature (
  ref TEXT PRIMARY KEY, class TEXT, ord INTEGER, build TEXT, spec TEXT,
  -- The `power` row this card **reprints**, where it reprints one.
  --
  -- A class-feature section prints the full card of the power the feature
  -- grants, and `_card_row` reads it with the same `sanitise.power_spec` the
  -- `power` table uses -- so the output is byte-identical and 74 of the 94
  -- cards are a second ref for a row that already had one.
  -- `cf:ardent-f1` says "You gain the p10273 power" and `cf:ardent-f1c0`
  -- **is** p10273.
  --
  -- Recorded rather than skipped, and the refs are never renumbered: 25
  -- `cf:...c<N>` refs are cited across the tree and docs, and
  -- `_sub_features` already records that renumbering once "moved
  -- `cf:rogue-scoundrel-f4` under somebody else's feet". The 20 cards with
  -- no match are the genuine feature powers -- cf:ranger-f1,
  -- cf:warlock-f4 and three more like them -- and they keep theirs.
  --
  -- NULL means "this card is its own row". Authors should write the `p` ref
  -- where one is named here.
  duplicate_of TEXT
);
CREATE INDEX class_feature_class ON class_feature(class, ord);

-- Magic items. **One row per compendium entry, not per rung of its
-- ladder.** Most heroic items are printed as a family -- `Lvl 1 +1 / Lvl 6
-- +2 / Lvl 11 +3` -- and 863 of them have two rungs inside heroic alone.
-- Their rules text is identical at every rung, so a row per rung would
-- mean 863 duplicated hand-written functions, a work list half again as
-- long with nothing new in it, and two refs that must never disagree.
-- Which rung you are holding is three numbers, and numbers load from the
-- database by standing rule.
--
-- `base` is the printed base-item restriction, `Weapon: Heavy blade or
-- light blade`. It is the whole reason a magic item is not a new weapon:
-- the item says which existing weapons it may be laid on top of.
-- `requires_trait` is the racial trait ref an item's printed Requirement
-- names, or empty. **A column because the fact is prose and two readers
-- want it.** 15 items print "You must have the <trait> racial trait to use
-- this item", and nothing parsed it: `chargen.treasure` filters its pool
-- by `enh_to`, `s.plus` and `_fits_base` and so deals these to any race at
-- all -- 23 of 420 kits, measured with the race asserted, identical in
-- both arms. `f443` is the other reader: it counts how many of a race's
-- components a character carries, and a component IS one of these items.
-- #1575, #1576.
CREATE TABLE item (
  ref TEXT PRIMARY KEY, id INTEGER, category TEXT, slot TEXT, rarity TEXT,
  base_level INTEGER, scaling INTEGER, base TEXT, enh_to TEXT, crit TEXT,
  books TEXT, spec TEXT, score REAL, requires_trait TEXT
);
CREATE INDEX item_level ON item(base_level, category);

-- Every rung the ladder prints: which level it appears at, what plus it
-- is, what it costs. This is what treasure-by-level queries.
CREATE TABLE item_step (
  ref TEXT, level INTEGER, plus INTEGER, cost INTEGER,
  PRIMARY KEY (ref, level)
);
CREATE INDEX item_step_level ON item_step(level);

-- One Property or one Power off an item's page. **This is the unit of
-- work**, not the item: 1,877 heroic items carry 2,294 of these between
-- them and 106 items have more than one Power. Without a ref each,
-- `written.py` cannot see a half-written item.
CREATE TABLE item_block (
  ref TEXT PRIMARY KEY, item_ref TEXT, idx INTEGER, kind TEXT,
  usage TEXT, action TEXT, keywords TEXT, spec TEXT,
  -- **The per-day pool a usage header prints beside the usage word**, as
  -- `At-Will, 5 Charges/Day`. `usage` alone flattens that to `at-will`,
  -- which is a true statement about the block that omits a printed
  -- ceiling -- so nothing could tell such a card from an ordinary
  -- at-will one. Three blocks in the corpus print it (`i1276p1` 5,
  -- `i1431p1` 5, `i1719p1` 3) and `NULL` is "the header prints no
  -- pool", which is every other block. #1401.
  charges_per_day INTEGER
);
CREATE INDEX item_block_owner ON item_block(item_ref);

-- **Which items belong to which set.** Four heroic rows are marked on
-- `c.item_set()` and every one needs the same thing: how many items of a
-- set the creature is carrying. `game.db` could not answer it at all --
-- no table, no column, no row anywhere saying a given item is in a given
-- set. #1430.
--
-- **A join and not a column on `item`**, because a set has several
-- members and an item could in principle appear in more than one.
--
-- `ord` is the order the set page prints its members in, which is the
-- only ordering the source gives.
CREATE TABLE item_set (
  set_ref TEXT, member_ref TEXT, ord INTEGER,
  PRIMARY KEY (set_ref, member_ref)
);
CREATE INDEX item_set_member ON item_set(member_ref);

-- Feats. `prereq` is a JSON expression tree of atoms and never prose --
-- see `feat.py`, and note that `unparsed` counts the atoms that could not
-- be structured rather than keeping their text, because the text is a
-- deity's name as often as not.
-- `category` is the word the page prints in **brackets** after the feat's
-- name -- `[Arena Fighting]`, `[Lesser Style]`, `[Domain]` -- and empty for
-- the 2,701 that carry none. It is the only field that says whether two
-- feats may apply to the same power, which is what #550's migration is
-- about; it was dropped for the whole life of this table because `spec`
-- starts at "Benefit :". See `feat._category`. #557.
CREATE TABLE feat (
  ref TEXT PRIMARY KEY, id INTEGER, tier TEXT, min_level INTEGER,
  prereq TEXT, unparsed INTEGER, books TEXT, category TEXT, spec TEXT,
  -- Skills this feat grants **training** in, comma-separated, where it
  -- names them outright: "you gain training in Nature". 14 feats do.
  --
  -- Only the named ones. 55 more print a *choice* -- "training in one
  -- skill from the <class> skill list" -- and that is a different fact:
  -- it needs the pool, which is `class_skill`, and a decision, which is
  -- `chargen`'s. Storing a guess for those would be worse than storing
  -- nothing, so they are empty here and still carry their marker.
  --
  -- Training is a build-time fact, which is why it is a column and not
  -- something a row body says. `chargen` applies it; `engine/skills.py`
  -- pays the +5. #565.
  trains TEXT,
  -- Skills to pick **one** of, where `trains` is "you get all of these".
  -- Separate columns because `chargen` unions `trains`, so a choice stored
  -- there would train one character in every option -- three skills off
  -- `f1222`. #574.
  trains_choice TEXT,
  -- The printed class whose skill list to pick one from, as written: four
  -- of the 32 name a build ("executioner assassin"), and flattening that
  -- to the parent class would offer skills the card does not.
  trains_from TEXT
);
CREATE INDEX feat_tier ON feat(tier, min_level);
CREATE INDEX feat_category ON feat(category);

-- **Which powers a feat's Associated section names**, one row per edge.
--
-- The edge existed only inside `_links_resolve`, which walks the source's
-- `href` ids to *count* how many Associated members resolved and then
-- throws them away. So the tree could assert the record was perfect --
-- 478 of 478 members with a heroic row -- and no row could ask the
-- question the record is about: "which at-wills does this domain feat
-- name?"
--
-- `f1962` is the row that wants it, and its clause cannot be written any
-- other way: *"you gain a +2 bonus to attack rolls with that domain's
-- associated at-will powers"*. The names in the spec are prose to a body,
-- and matching them there would re-implement `_associated_refs`' parse in
-- content -- a second copy of the hardest part of this importer.
--
-- **From the `href` ids, not from the spec text.** Those ids are the
-- answer sheet rather than a parse, which is `_links_resolve`'s own stated
-- argument for existing; reading the spec would inherit every ambiguity
-- the name path has. Restricted to refs with a heroic `power` row for the
-- same reason the count is: the rest are above the level ceiling and there
-- is nothing for them to point at.
--
-- No `spec` column, deliberately -- this is an edge, carrying no printed
-- text, so it is not one of the tables the scrub passes walk. #1481.
CREATE TABLE feat_power (
  feat TEXT, power TEXT,
  PRIMARY KEY (feat, power)
);
CREATE INDEX feat_power_feat ON feat_power(feat);

-- Races, which nothing in the engine has ever had. 690 of 1,675 heroic
-- feats gate on one, and the racial powers are already in `power` -- the
-- compendium files them under the race in its Class column.
CREATE TABLE race (
  ref TEXT PRIMARY KEY, id INTEGER, size TEXT, scores TEXT, spec TEXT,
  -- **Skill training, which a race could not carry at all.** The three
  -- columns are `feat.trains` / `trains_choice` / `trains_from` by name and
  -- by meaning, so `chargen._trained_skills` reads a race the same way it
  -- reads a feat, and `_from_class_list` is reused rather than twinned.
  --
  -- Exactly three racial traits print training and all three are here:
  --
  --   rt:r52-t3  "You have training in Stealth."
  --              -> trains = "stealth"
  --   rt:r3-t0   "You gain training in one skill of your choice."
  --              -> trains_choice = all seventeen
  --   rt:r7-t1   "...one additional skill from your class skills list."
  --              -> trains_from = "class"
  --
  -- Two of those need a word about the storage.
  --
  -- **Enumerating all seventeen is the reading, not an invention.** "A
  -- skill of your choice" *is* the whole table, and writing it out means
  -- `chargen` samples one with the same two lines it already uses for a
  -- feat's choice. The alternative -- a token meaning "any" -- would make
  -- the reader branch on a value only a race can hold.
  --
  -- **`trains_from = "class"` is the one invented token in these columns**,
  -- and it cannot collide: every other value of this column on either table
  -- is a printed class or build name ("ranger", "executioner assassin"),
  -- and no class is called that. The page says "your class skills list" and
  -- names no class, because the character supplies it -- which is a thing
  -- `feat.trains_from` never has to express.
  --
  -- Was the gap in #688: `Skills.trained` is +5 on a skill (`skills.TRAINING`,
  -- read since #565), so every elf, human and one more race was short one.
  trains TEXT, trains_choice TEXT, trains_from TEXT
);

-- Which skills a race is good at, and by how much. The racial twin of
-- `class_skill`, filed under the same argument: skill names are rules
-- vocabulary, not printed names -- all 17 are in `skills.SKILLS` and the
-- tree writes `skill:stealth` as a modifier key in 50 files -- so there is
-- nothing here to scrub.
--
-- Read off the one line the page prints for it, `Skill Bonuses : +2 History,
-- +2 Intimidate.` **44 of the 55 races print it and 0 of those 44 print it
-- in any other shape**, which is why this is a parse and not a hand-kept
-- table.
--
-- The 11 without the line are two different absences and neither is a bug:
--
--  * `r7` prints none because it *has* none -- its printed trait is training
--    in an extra skill of the character's choosing, and `f2900`'s card names
--    exactly that case ("if you chose human you gain the bonus to one skill
--    of your choice"). So **an empty pool is a fact about the race**, not a
--    failed read, and a reader must not fill it in.
--  * nine are **variant races that print only their differences** from a
--    parent -- "This benefit replaces rt:r2-t2" -- so their skill bonuses
--    are the parent's and are not restated. `r25` is the eleventh and
--    genuinely prints no skill bonus at all.
--
-- `bonus` is a column rather than an assumed 2 for `class_skill.granted`'s
-- reason: all 83 rows are +2 today and a disagreement would mean the parse
-- drifted or the page does something else.
--
-- **One sub-shape is dropped on purpose and is worth naming.** `r46` prints
-- "+2 Insight, +2 to choice of one other", and "other" is not a skill, so
-- that race gets one row where it should get one row and a *choice*. Nothing
-- reads a racial pool as a choice yet and the table has no column for one; a
-- row needing it would be the moment to add one rather than now. The other
-- four single-entry races (`r17`, `r41`, `r42`, `r65`) genuinely print one
-- skill. #694.
CREATE TABLE race_skill (
  race TEXT, skill TEXT, bonus INTEGER
);
CREATE INDEX race_skill_race ON race_skill(race);

-- One racial trait, as the page prints it: a labelled line inside the race's
-- own block. These were **prose and nothing else** until #341 -- so content
-- needing a stable name for one invented a ref out of the printed label, 94 of
-- them, which put a printed name in tracked source and left every declaration
-- with nothing a checker could compare it against.
--
-- `ref` is positional (`rt:r44-t2`), mirroring `cf:<class>-<build>-f<i>`: the
-- identity is where the trait sits on the page, never what it is called.
--
-- **There was a `slug` column and it held the printed label on 147 of the 151
-- rows.** It was added as a *matching key* on the weapon precedent -- a slug
-- serving as a key is fine, a slug serving as the identity is the fault -- and
-- that precedent does not transfer: a weapon's name is mechanics, with thirty
-- of them in `sanitise.RULES_TERMS` and none in `names.json`, while a racial
-- trait's label is an ordinary printed name with an ordinary localisation
-- entry. The key it was for -- re-pointing content's 94 invented refs -- is
-- work that finished, and **nothing read the column afterwards**: not
-- `written.py`, not `spec.py` (whose `rt:` branch omits it deliberately), not
-- the ETL. A name kept for a job that is over, one `SELECT *` away from an
-- author, which is exactly how 15 reward titles reached one from `item.slot`.
-- Dropped with its index. #433.
CREATE TABLE racial_trait (
  ref TEXT PRIMARY KEY, race TEXT, ord INTEGER, spec TEXT
);
CREATE INDEX racial_trait_race ON racial_trait(race);

-- A prerequisite clause that is a printed name rather than a mechanic: a
-- race, a deity, a regional background. Keyed on a **global** dictionary
-- of clause texts rather than per feat, so that answering "must worship
-- <name>" once answers all ten feats that ask it.
CREATE TABLE prereq_term (
  ref TEXT PRIMARY KEY, kind TEXT, uses INTEGER
);

-- The base weapons. Every `Weapon` constant in `chargen` was transcribed
-- by hand off a page, and a hand-typed damage die or proficiency bonus is
-- a number nothing can check -- every power would still work and the
-- character would quietly be wrong. Seventeen printed weapon groups are
-- in here, of which `chargen` used to deal ten, so "you gain proficiency
-- with all flails" was false because the engine had no flail rather than
-- because it had no rule.
--
-- `ref` is `w:<slug>`, which is what `Weapon.ref` already carried and what
-- a printed base-item restriction is matched against.
-- `slug` is the printed name, lowered and hyphenated. **It is a matching key
-- and never an identity**, which is the distinction #339 is about: `ref` used
-- to be this string, so one column was answering both "which weapon is this"
-- and "which weapon does this printed word mean", and the second job kept the
-- first one wrong.
--
-- The name is allowed in a column here where it would not be in a ref: a
-- weapon's name is mechanics by this project's own reckoning -- `longsword`,
-- `dagger` and thirty more are in `sanitise.RULES_TERMS` -- and three live
-- sites need it, because a card reading "you must be wielding a whip" names
-- one weapon and a whip has no group of its own.
-- `priced` is whether the page prints a cost, and it is the one thing in the
-- data that tells a **weapon type** from a **named weapon**. 98 of 117 are
-- priced; of the 19 that are not, eleven are the second head of a double
-- weapon, two are a fist and a bundle of thrown blades, and **six are unique
-- named weapons** the compendium happens to file on an equipment page with a
-- Proficient line, so they import as base weapons.
--
-- Nothing else separates them: all six carry a group and a category exactly
-- like a generic type, and `Item.IsMundane` is `0` for all 117. `sanitise`
-- needs the distinction because a weapon *type* is mechanics an author must be
-- able to say, and a named weapon is a printed name.
CREATE TABLE weapon (
  ref TEXT PRIMARY KEY, id INTEGER, category TEXT, hands TEXT,
  melee INTEGER, damage TEXT, proficiency INTEGER, grp TEXT,
  reach INTEGER, range_short INTEGER, range_long INTEGER, properties TEXT,
  slug TEXT, priced INTEGER,
  -- **The primary end this weapon is the second half of.** A double
  -- weapon's two ends are two `Item` rows in the compendium and nothing
  -- related them, so a row holding one could not find the other --
  -- `components.Weapon` carries one `damage` and one `properties`, the
  -- primary's. `f951` and `f1252` print a different die and different
  -- properties per end and were refused in play for it. #1433.
  --
  -- NULL on a primary and on every ordinary weapon, which is 117 of the
  -- 128: the same bargain the per-square maps in `Grid` strike.
  --
  -- Filled by `_double_ends` **off the slug**, not off a name: a
  -- secondary end's printed name is its primary's plus a fixed suffix,
  -- so the join is slug arithmetic and no name enters the code. 11 of
  -- 11 resolve that way.
  secondary_of TEXT
);
CREATE INDEX weapon_group ON weapon(grp, category);

-- Armour and shields, which nothing read. #452.
--
-- `Armor` is an `Item` **category**, 408 rows, carrying everything the weapon
-- table carries and never read into one of its own. `#346` was blocked on
-- "there is no armour table", which was true of `game.db` and false of the
-- compendium.
--
-- Three kinds, separated by **one printed line** rather than by judgement,
-- measured across all 408:
--
--     base          15   prints `Type:` and no minimum
--     material      80   prints `Type:` **and** `Minimum Enhancement Value:`
--     enchantment  309   prints `Armor:` naming the base it goes on
--     mount          4   barding: an AC bonus and neither line, because
--                        no character wears it
--
-- The line is the test, not the word: `Cloth Armor` prints `Type : Cloth` and
-- the word "Armor" is in its *name*, so a substring check calls a base an
-- enchantment. Anchored on the line start for that reason -- the same trap
-- #389's disease parser hit from the other side.
--
-- `kind` carries which. `ac_bonus` is NULL where the page prints none (310 of
-- them do not), and so are `check` and `speed`: 54 and 53 rows print those,
-- and 0 is a real armour check penalty, so a default would mean "no penalty"
-- on 354 rows that simply do not say.
--
-- **There is no `slug` column, and the asymmetry with `weapon` is the point.**
-- `weapon.slug` is exempt from `leaks.VOCABULARY_COLUMNS` because a weapon's
-- name *is* mechanics: thirty are in `sanitise.RULES_TERMS` and **none has a
-- `names.json` entry**. Armour is the opposite -- all 408 have one, because the
-- 309 enchantments are magic item names -- so a slug here would hold a printed
-- name on every row. That is `racial_trait.slug`'s case, where the column held
-- a name on 147 of 151 rows and was **dropped rather than exempted** (#433).
--
-- `type` is the matching key instead, and it is genuinely mechanical: "cloth",
-- "leather", "plate", and on an enchantment the printed restriction "scale or
-- plate" or "any". Both columns are in `leaks.VOCABULARY_COLUMNS` so the claim
-- is checked rather than asserted.
--
-- `base` on an enchantment is the printed restriction -- "Cloth", "Scale or
-- plate", "Any" -- stored as the page writes it, because the same column on
-- `weapon` already holds a weapon's restriction that way.
CREATE TABLE armour (
  ref TEXT PRIMARY KEY, id INTEGER, kind TEXT,
  type TEXT, base TEXT, ac_bonus INTEGER, check_penalty INTEGER,
  speed_penalty INTEGER, min_enhancement INTEGER, weight TEXT, cost TEXT,
  level INTEGER, enhancement INTEGER
);
CREATE INDEX armour_kind ON armour(kind, type);

-- Summons, mounts and companions a character brings along. #459.
--
-- 88 stat blocks, read for `ID, Name` only until now -- so `c.summon(ref)` is
-- written, 67 rows call it, and the refs they pass are improvised because the
-- blocks were unread. Eleven rows carry a marker naming the gap.
--
-- **Not the same table as `companion`.** That one (105 rows) is the ranger's
-- beast and its relatives. This is the Essentials classes' animal companions,
-- every elemental companion, every mount, and every summoned creature in the
-- game. Two kinds of ally, two tables.
--
-- **Defences come in two printed shapes and only one is a number**, measured
-- across all 88 before this was written:
--
--     relative  79   "Defenses your defenses + 2"   -- 59 summons, 12
--                    elemental companions, 6 mounts, 2 others
--     absolute   9   "AC 15, Fortitude 13, Reflex 13, Will 13"
--
-- So `ac`/`fort`/`ref_def`/`will` are **NULL on 79 of 88** and `defences`
-- holds the printed expression instead. Deriving a number for a summoned
-- creature would be inventing one: its defences *are* the summoner's, and the
-- summoner is not known at import.
--
-- `hp` is text for the same reason -- 86 of 88 print "your bloodied value" or
-- "1", not a number. The two shapes are the whole reason this table cannot
-- look like `monster`.
CREATE TABLE associate (
  ref TEXT PRIMARY KEY, id INTEGER, kind TEXT, size TEXT, origin TEXT,
  hp TEXT, defences TEXT, ac INTEGER, fort INTEGER, ref_def INTEGER,
  will INTEGER, speed INTEGER, spec TEXT
);
CREATE INDEX associate_kind ON associate(kind);

-- Terrain features, which `content/terrain.py` has been inventing numbers
-- for. #458.
--
-- **This table is not shaped like `trap`, and the issue assumed it was.**
-- Measured across all 145 before writing a parser: `perception_dc` is on
-- **0** of them, and so is a printed level. The trap analogy -- "a trap and
-- a terrain feature are the same kind of object" -- does not survive the
-- pages.
--
-- Two kinds, and only one carries mechanics:
--
--     Fantastic Terrain  121   `Effect:` and `Usage:` on all 121, and
--                              nothing else. 14 print damage dice. No
--                              attack, no DC, no level.
--     Terrain Power       24   an action, a Requirement (20), a Check
--                              (15 by band, 6 by number), an attack
--                              (12 relative, 7 flat) and damage (11).
--
-- `attack_level` holds the relative form -- "Attack: Level + 3 vs
-- Fortitude" -- because the level is the *user's* and is not known at
-- import. `attack_flat` holds the 7 that print a number. Both NULL where
-- the page prints neither, which is 5 of the 24 and all 121 of the others.
--
-- `check_band` is "easy", "moderate" or "hard" -- 4e's DC-by-level table,
-- which this engine does not hold. The same dependency `#389`'s 8 band
-- diseases have, now from a second direction.
CREATE TABLE terrain (
  ref TEXT PRIMARY KEY, id INTEGER, kind TEXT, effect TEXT, usage TEXT,
  requirement TEXT, check_skill TEXT, check_band TEXT, check_dc INTEGER,
  attack_level INTEGER, attack_flat INTEGER, defence TEXT, damage TEXT,
  spec TEXT,
  -- #1096. `damage` above was **9 of 14 wrong**, not merely incomplete, and
  -- the issue's own census said "nothing was mis-parsed". `_TR_DAMAGE` was
  -- a bare dice pattern searched over the whole of `spec`, so it stored
  -- the first dice expression anywhere in the text: six slide distances
  -- ("slides N squares in a random direction"), one push distance, and one
  -- lot of extra hit points.
  -- A content author writing a zone off that column would give
  -- a region a damage figure that is really how far it shoves you.
  --
  -- So the amount is now anchored to the word `damage`, read out of
  -- `effect` (the mechanics) in preference to `spec` (flavour prose), and
  -- the two columns below carry what a single dice string could not say.
  --
  -- `damage_tier` is the printed *"per tier"* scaling, which is the
  -- majority shape: 5 at heroic, 10 at paragon, 15 at epic. A column
  -- holding only "5" loses two thirds of the damage at epic, so the flag
  -- is not decoration.
  damage_tier INTEGER,
  -- The printed damage type, when the phrase names one -- "5 lightning
  -- damage per tier". Empty where the page says only "damage", which is
  -- untyped and is what `DamageType.UNTYPED` is for.
  damage_type TEXT,
  -- #1104. **The two things a terrain row's header needs, and neither was
  -- in a column.** `usage` above is empty on all 24 `terrain power` rows
  -- or a paragraph of placement advice, so `#980` concluded an
  -- at-will/encounter distinction could not be read. It can: both are in
  -- the spec **heading and body**, which the importer kept verbatim and
  -- parsed nothing out of.
  --
  -- Measured over the 24, and both patterns match 24 of 24 with no
  -- misses:
  --
  --     uses    15 `Single-Use Terrain`     9 `At-Will Terrain`
  --     action  19 Standard   2 Minor   2 Move   1 Free
  --
  -- `uses` is **1 for single-use and 0 for at-will**, which is the
  -- convention `Zone.power_uses` and `story.module.Feature.uses` already
  -- carry -- 0 means no limit -- so this is read across rather than
  -- translated at every site.
  uses INTEGER,
  -- The action a use costs, spelled as `ActionType` spells it. 5 of 24 are
  -- not Standard, so a default would be wrong on 21% of them -- which is
  -- the header-is-data rule: the UI and the AI price the entry without
  -- running the body.
  action TEXT
);
CREATE INDEX terrain_kind ON terrain(kind);

-- Traps and hazards. **631 of these were never read**, and `terrain.arm`
-- said so in a docstring that read as a design choice: "the numbers come
-- off the monster curve because there is no row to read them from: the ETL
-- keeps traps as names only, so a trap has a level and nothing else." There
-- is a row, and it carries the attack line, the damage, the trigger and the
-- target.
--
-- `perception_dc` is the number that matters most and the one that cannot
-- be derived. 356 of the rows print `Perception DC N`; across them the DC
-- is **not** a function of level -- level-1 traps print anything from 9 to
-- 22, and the per-level median wanders from level+3.5 to level+18. So a
-- formula would be wrong by ten either way on the number that decides
-- whether a player is shown a hazard at all.
--
-- **NULL means "cannot be noticed in advance"**, which is the honest
-- reading of a block that prints no DC. Not 0, which would mean everybody
-- notices it.
CREATE TABLE trap (
  -- **`rank` and `role` are two different questions and this table held one
  -- column for both, under the wrong name.** The compendium's own `Trap.Role`
  -- column carries standard/elite/solo/minion -- which is `monster.rank`'s
  -- vocabulary, not `monster.role`'s -- so a reader asking the two tables the
  -- same question got two kinds of answer. `monster` keeps them apart in two
  -- columns and now so does this. #957.
  ref TEXT PRIMARY KEY, id INTEGER, level INTEGER, rank TEXT, role TEXT,
  kind TEXT,
  perception_dc INTEGER, attack INTEGER, defence TEXT, damage TEXT, spec TEXT,
  -- **The printed initiative modifier**, which 246 of the 631 blocks state
  -- as a number. 0 to 26 across 24 distinct values, commonest +6, +2, +8,
  -- +5, +7 -- so it is a number the page prints per block and not a
  -- function of level, and the component rule against deriving one applies
  -- directly. `#956` needs it: a trap that takes a turn needs a place in
  -- the order, and inventing one would mis-sort every board it is on.
  --
  -- **NULL means "prints no initiative *number*", and that covers two
  -- different cases** -- which is the distinction `trap.perception_dc`'s
  -- own note insists on and the reason this is spelled out rather than
  -- left to a reader:
  --
  --   225 blocks name no initiative at all;
  --   160 name one and state it as a **rule** instead of a number --
  --       entering the order after whoever triggered it, acting last in a
  --       round, or acting on fixed counts like 20 and 10.
  --
  -- The second group is deliberately **not** modelled here. Those are
  -- placement rules rather than modifiers, they take at least four
  -- distinct shapes, and a column holding a number cannot say any of them;
  -- turning them into a derived taxonomy is the thing that failed at 38-41%
  -- unmatched when it was tried for the countermeasure clauses on `#989`.
  -- They belong to whatever `#956` builds for a trap's turn.
  --
  -- So a reader must not treat NULL as "goes last" or as "has no turn".
  -- It means this column could not answer, and 160 of those 385 have an
  -- answer the page states in words. #1004.
  initiative INTEGER,
  -- **The one countermeasure that can be read without classifying them
  -- all**: the (skill, DC) pair whose *own sentence* says `disable`.
  --
  -- `#989` tried twice to derive a verb vocabulary for every pair and gave
  -- up at 33-67% unmatched, and that conclusion stands -- the clause
  -- vocabulary is "engage in a skill challenge to deactivate", "move into
  -- a square without triggering", not three spellings of three states. This
  -- is the narrower question: not *what does each pair do* but *which pair,
  -- if any, says disable*. Measured over all 631 blocks:
  --
  --   477 print no disable clause at all
  --   130 print exactly one  -> stored here
  --    24 print two or more  -> stored as NULL, deliberately
  --
  -- **NULL covers two cases and a reader must not collapse them**, which is
  -- `perception_dc`'s rule applied again. 477 blocks print no way to
  -- disable the thing, and that is a real answer -- the trap cannot be
  -- disabled, exactly as 275 blocks print no Perception DC and cannot be
  -- noticed in advance. The other 24 print several and the page does not
  -- say which governs; picking the highest or the first would be a
  -- fabrication wearing a column's clothes, so nothing is stored and the
  -- build report prints the count.
  --
  -- The skill is stored beside the DC because it is not always the obvious
  -- one: 103 of the 130 name Thievery and 27 name something else --
  -- Arcana 17, Religion 6, Nature 2, Streetwise 1, Perception 1. A reader
  -- assuming Thievery would be wrong one time in five. #955.
  disable_skill TEXT, disable_dc INTEGER,
  -- **The hit points of a trap printed as an object with its own stat
  -- line**, which is the only one of three different printed hit-point
  -- numbers that belongs to the trap *entity*. Camille's ruling, #955:
  --
  --   > "keep parity with the rules. If the entities have hp, then
  --   > implement it"
  --
  -- **"204 rows print hit points" is true and is not a count of attackable
  -- traps**, which is the measurement that stops this column modelling the
  -- wrong thing. Those 204 split three ways: a countermeasure sentence
  -- giving hit points to a destructible *part* (a turret, the spears in one
  -- square), a loose `(Defenses 5; hp 100)` with no AC, and the trap's own
  -- object stat line. Only the last is the entity, so only the last is
  -- here; whether a trap's turret is a thing on the board is a separate
  -- question and not this column's.
  --
  --   597 blocks print a stat-line header
  --    67 of those print an `HP n` inside the line  -> stored
  --     2 print one 950+ characters later           -> not stored, that is
  --       a component's hit points in a countermeasure sentence
  --
  -- **The level is a cross-check rather than a count**, and it is what says
  -- this reading picks up the right line: `trap.level` is already filled by
  -- a different parse, and the stat line's level agrees with it **67 of 67**.
  -- A regression shows up as that number falling rather than as prose that
  -- quietly stopped matching, which is the same argument `_links_resolve`
  -- is built on.
  hp INTEGER,
  -- **`hp` is not always a total, and a reader must not assume it is.**
  -- Eight of the 67 qualify it -- `per square`, `per spear`, `in each of
  -- six`, `per square of the wall` -- so the number is per-part and the
  -- trap has no single pool. NULL means the page printed a plain total.
  --
  -- Stored as the printed words rather than parsed into a count, because
  -- the qualifiers are a long tail of seven shapes over eight rows and
  -- deriving a multiplier from "per square of tentacles" would be the
  -- fabrication `perception_dc`'s note warns about. Whatever models these
  -- needs the sentence, not a number.
  hp_each TEXT,
  -- Which of the two layouts the page used. `monster` has carried this since
  -- it was written and the component rule says to record it for every dialect
  -- pair; traps did not, and without it nothing can tell a trap that *prints*
  -- no prose from one whose prose was missed. 423 old, 208 new.
  dialect TEXT,
  -- **The printed save-ends burn**, as JSON `[amount, "<type>"]`, or NULL.
  --
  -- `check.py --only rules` has counted this for a while and named the
  -- gap in one line: *"303 of 631 printed traps carry a save-ends rider
  -- and `terrain.arm` applies none"*. `terrain.arm` reads three columns
  -- -- the attack bonus, the defence and the damage -- and there was
  -- nowhere for a rider to come from. `#1367`.
  --
  -- **Only the ongoing-damage half, and only when the block prints
  -- exactly one.** Measured over the 631 rows:
  --
  --     "(save ends" occurrences                        464
  --       an ongoing N [type] damage clause touching it 125, over 105 traps
  --         of those traps, carrying exactly one         91
  --         carrying two or more                         14
  --       a CONDITION word in the 110 chars before      ~287
  --
  -- **The 91 is now 132 and the 125/105 above are the TIGHT pattern's
  -- population, not the column's.** `#1710` found 33 traps printing
  -- exactly one clause that the 12-character gap missed by as little as
  -- one character, and `_trap_riders` tries three patterns in order --
  -- see its docstring. One trap (`t:907`) is deliberately NULL: it
  -- prints a *choice* of damage type and this column holds one.
  --
  -- The condition half is no longer dropped either, but it is NOT here:
  -- `content.terrain.TRAP_CONDITION` holds 102 hand-read entries,
  -- because which clause a single `(save ends)` governs is a reading and
  -- this file is extraction. `#1367`.
  --
  -- The conditions are deliberately out. A window cannot tell which of
  -- them the parenthesis governs: `t:5` prints *"ongoing 5 poison damage
  -- (save ends), and falls prone"*, where the prone is **after** the
  -- parenthesis and is not save-ends at all -- a creature stands up.
  -- Reading a window would have made that a save-ends prone, which is
  -- not a printed rule.
  --
  -- The 14 two-rider blocks are NULL for the reason `damage` already is
  -- on them: `t:13` prints a fire attack and an acid one and its `damage`
  -- column is NULL too, because no single value can say which attack a
  -- number belongs to. Applied to a second column rather than decided
  -- afresh.
  rider TEXT,
  -- **The printed Secondary Attack, in three columns and NOT in `rider`.**
  -- `#1709`. 19 of the 631 blocks print one -- `Secondary Attack: +N vs.
  -- DEFENCE Hit: ...` -- and `terrain.arm` read only the primary's three
  -- columns, so every one of those follow-up attacks was dropped.
  --
  -- **Three columns because the secondary's save-ends clause cannot share
  -- `rider`.** 9 of the 19 carry one in the secondary's own Hit line, and
  -- some of those blocks carry a rider on the PRIMARY too -- so one column
  -- holding both would make a trap whose two attacks each end on a save
  -- indistinguishable from one that ends once. `#1709`'s own comment calls
  -- that the sharpest thing its measurement found, and it is a design
  -- constraint rather than an observation.
  --
  -- Measured three ways, all agreeing: 19 specs hold `Secondary Attack`,
  -- 19 compendium `PlainTxt` values do, and 19 of 19 parse a `+N vs. DEF`
  -- line. A twentieth block (`t:321`) prints a **Secondary Trigger**
  -- instead and is deliberately not read here -- a different printed
  -- heading is a different shape, and guessing it into this column would
  -- be the invention this component is told not to commit.
  secondary_attack INTEGER, secondary_defence TEXT, secondary_rider TEXT,
  -- The kinds of damage `damage` is, as a JSON list, or NULL where the page
  -- names none. Two in the list are one roll of both at once. #2005.
  damage_types TEXT,
  -- **How far the first attack reaches, and whom it spares**, off its own line. #2075.
  -- `shape` is melee, burst, blast, ranged or area. `size` is a burst's or a blast's,
  -- or a melee's reach; `range` is how far a shot goes, or how far off an area can be.
  -- `aims` is `enemies`, or `trigger` for whoever set it off and nobody else. NULL
  -- where the line says none of it: a bare `Melee` has no size.
  shape TEXT, size INTEGER, range INTEGER, aims TEXT,
  -- `spares` is the kinds of creature the target line leaves out, as JSON.
  spares TEXT,
  -- **What sets it off.** `wakes` is how near somebody has to come, 0 for its own
  -- square. NULL on a trap with an initiative is one that acts from the start.
  -- `woken_by` is `heroes` where the card says a character or an enemy.
  wakes INTEGER, woken_by TEXT,
  -- What it takes to break it, as JSON: `hp`, `ac`, `fort`, `ref`, `will`, `resist`,
  -- `vulnerable` and `immune`. NULL where the card prints no hit points with an AC.
  -- An older card says it in a sentence, often of one part: "attack the altar (AC 26,
  -- other defenses 24; hp 125)". Which part ends the trap is not read here. #2076.
  body TEXT,
  -- 1 where the card says that anybody sees it: "No check is necessary". #2076.
  plain INTEGER);
CREATE INDEX trap_level ON trap(level);

-- **Every (skill, DC) a trap block prints**, which is what a countermeasure
-- is made of and what `#955` needs to offer one. 567 of the 631 blocks print
-- at least one; 1,477 pairs across 16 of the 17 skills; DCs 5 to 41.
--
-- **The classification is deliberately absent, after two attempts at it.**
-- `#989` tried deriving a verb vocabulary for what each check *does* --
-- delay, disable, trigger -- twice: six guessed verbs left 38% unmatched and
-- a vocabulary read out of the corpus itself left 41%. Two passes at ~40% is
-- a finding rather than a reason for a third, so this table holds the two
-- quantities that parse cleanly and nothing it cannot stand behind.
--
-- **And the clause text is deliberately absent too, which is where this
-- departs from `#989`'s own recommendation.** That comment proposed storing
-- `(skill, dc, clause)`. The clause is already in `trap.spec`, sanitised, so
-- a second copy would add no information and would add a second place for a
-- printed name to sit. A reader wanting the words reads the spec.
--
-- **Perception pairs are kept rather than filtered**, even though
-- `trap.perception_dc` exists, because that column turns out to be lossy:
-- **10 blocks print two different Perception DCs** -- 24 and 28, 16 and 21 --
-- and a single INTEGER keeps one. So the discovery DC has a home for the
-- common case and this table is where the second number survives. 531 of
-- the 567 print at least one *non*-Perception pair, which is the
-- countermeasure population `#989` measured. #989, #1004.
CREATE TABLE trap_countermeasure (
  ref TEXT, skill TEXT, dc INTEGER
);
CREATE INDEX trap_countermeasure_ref ON trap_countermeasure(ref);

-- Two printed rules tables, read out of the compendium's own glossary
-- rather than transcribed. #1001.
--
-- Both were hand copies when this landed, and both say in their own notes
-- that an earlier draft was **remembered and wrong** -- "hard at level 4 is
-- 21 and not 22", and a complexity table that "assumed every primary check
-- rolls at moderate". So the risk was never that a copy is wrong today; it
-- is that nothing could tell when one stopped being right.
--
-- **`rules_dc` now has a real reader rather than a reconciliation.**
-- `combat_engine/dc.py` -- below every component, beside `armour.py` --
-- reads these thirty rows, so the DC copy is gone rather than gated and
-- `check.py --only rules` asks whether that *reader* returns what this
-- table holds. **`story/module.py:COMPLEXITY` is gone too**, migrated onto
-- this table by #1049 -- `grep COMPLEXITY src/combat_engine/story/module.py`
-- returns nothing. This said it "is still a copy and still reconciled"
-- until 2026-11-03, which was false from the day #1049 landed: a reader
-- trusting it would have gone looking for a second copy to reconcile
-- against and found none. #949, #1049.
--
-- A glossary entry is mechanical vocabulary -- see `_VOCABULARY_TABLE`,
-- which keeps `Glossary` out of the name index for exactly this reason --
-- so these numbers are a game system and the tree may hold them, the same
-- way every `printed=` in `content/` does.
CREATE TABLE rules_dc (
  level INTEGER PRIMARY KEY, easy INTEGER, moderate INTEGER, hard INTEGER
);

-- **The printed condition list, names only.** 18 of them, against the
-- engine's 24 `Condition` members -- and until `scripts/rules.py` read this
-- the two readings of that gap were indistinguishable: "the engine invented
-- six" and "the glossary omits six" looked identical because nothing had
-- reconciled them. Reconciled once by hand (2026-10-30) and all 18 are
-- accounted for, so what this column buys is the *next* re-import: a
-- printed condition the engine has never heard of is a rule it cannot say,
-- and that now goes red instead of passing unnoticed.
--
-- Names only, deliberately. The body is rules prose that `spec.py` has no
-- use for and `Rules Combat`/`Rules Other` hold 226 more entries of the
-- same kind -- storing one category's prose and not theirs would be an
-- arbitrary line. A condition name is **mechanics**, which is why it may
-- sit in a column at all: `sanitise.RULES_TERMS` already carries the
-- vocabulary and `leaks.py`'s own allow-list reasoning applies. #1001.
CREATE TABLE rules_condition (
  ref TEXT PRIMARY KEY, name TEXT
);

-- `advantages` is the column the hand copy **dropped**, past tense: there
-- is no hand copy any more (#1049), so this column is now the only place
-- the advantages a challenge grants are recorded rather than the place they
-- were missing from. The printed table has four and the retired
-- `COMPLEXITY` kept three -- the same shape of loss #988 found in a quoted
-- table, which is why the column was stored whether or not anything read
-- it yet. Keeping the history because it is the argument for the column.
CREATE TABLE rules_complexity (
  complexity INTEGER PRIMARY KEY, successes INTEGER, advantages INTEGER,
  moderate INTEGER, hard INTEGER
);

-- A disease, which 47 rows wait on and nothing had ever read. #389.
--
-- The pages were indexed by name and id alone (`_ALIAS_TABLES`), so `x5_<id>`
-- already resolved as a *token* and nothing could resolve it to a row. The
-- stage track is uniform across all 69 -- every page prints Stage 0 as
-- "recovers" and then 2 to 5 worsening stages -- and the **DC is not**.
--
-- Four printed shapes, measured across all 69 before this was written:
--
--     fixed            58   "9 or lower" / "14 or higher"
--     source_level      2   "9 + two-thirds <creature>'s level or lower"
--     encounter_level   1   "9 + encounter level or demon level or lower"
--     band              8   "Lower than Easy DC" / "Moderate DC"
--
-- `dc_shape` carries which, and `worsen_dc`/`improve_dc` are **NULL** for the
-- band pages -- their numbers come from 4e's Easy/Moderate-by-level table,
-- which this engine does not have, so storing anything would be the guess
-- `etl/CLAUDE.md` forbids. For `source_level` and `encounter_level` the number
-- stored is the printed base and the shape says what to add to it: reading `9`
-- off those alone is wrong by two-thirds of a level.
--
-- `check_skills` is plural because one page prints "Arcana **or** Insight" --
-- two skills, either of which answers, and a single column would have had to
-- drop one.
CREATE TABLE disease (
  ref TEXT PRIMARY KEY, id INTEGER, level INTEGER,
  check_skills TEXT, worsen_dc INTEGER, improve_dc INTEGER,
  dc_shape TEXT, stages INTEGER, spec TEXT
);
CREATE INDEX disease_level ON disease(level);

-- A poison, which 17 of its 19 rows exist nowhere else in the corpus and 11
-- of which are inside the band this project plays. Unlike most unimported
-- tables it is **not** a duplicate of `item`: only 2 of the 19 appear there.
--
-- `PlainTxt` is not flavour. It prints an attack in the same grammar a
-- monster card uses -- a bonus against a defence, ongoing damage, a save to
-- end it -- so these are rows the engine can already execute and only had
-- nowhere to be read from. #1000.
--
-- `cost` is kept as printed text rather than parsed to a number: the column
-- holds prices in a currency this project models nowhere, and a number would
-- invite arithmetic on it. Stored so a brief can show it, read by nothing.
CREATE TABLE poison (
  ref TEXT PRIMARY KEY, id INTEGER, level INTEGER, cost TEXT, spec TEXT
);
CREATE INDEX poison_level ON poison(level);

-- A background: where a character comes from, and the two skills it is
-- associated with. 817 rows, read by nobody until now -- `_ALIAS_TABLES`
-- took `ID, Name` and nothing else, so a background was a name in the
-- index and had no row.
--
-- Camille's ruling on `#456`, which is why this is imported rather than
-- closed as unconsumable:
--
--     "Background should be imported. If they give skill bonuses, then
--      they are eventually consumed in skill challenges. They should be
--      incorporated into chargen. For party NPC backgrounds they should
--      likely be drawn at random from valid options for the character.
--      They should also be used by the story engine when talking to party
--      NPCs."
--
-- So the columns are chosen for those three readers: `skills` for the
-- challenge and chargen halves, `kind` and `campaign` for "valid options
-- for the character", and `spec` for the story engine's half, which wants
-- the prose about who this person was.
--
-- `skills` is a JSON array and holds **only** names in
-- `engine.skills.SKILLS`. Measured across all 817 before this was
-- written:
--
--     exactly two skills      642 printed, 641 stored
--     one                      35 printed,  33 stored
--     three                    33 printed,  32 stored
--     four                      5 printed,   5 stored
--     none at all             102 printed, 106 stored
--
-- The two columns differ because the filter below drops 7 entries, which
-- moves four rows down a bucket. Both are given so a reader can tell the
-- corpus from the filter -- the cross-check `trap_hp` already uses.
--
-- and 7 of the filled ones print a *sentence* in that column instead of a
-- skill -- "a skill the other race gains a bonus to", "Any skill". Those
-- are choices a character makes rather than skills a column can hold, so
-- they are **not** stored as skills; the sentence survives in `spec`,
-- which is where the rest of the page already is. Storing it in `skills`
-- would hand a reader a skill name that names no skill, which is the
-- `item.slot` fault pointed at a different column.
--
-- `kind` is **allow-listed, not echoed**, which is the `item.slot` fix
-- applied before the same fault rather than after it. The printed Type has
-- 27 distinct values and the head of the list is category words -- Racial,
-- Geography, Occupation -- while its tail is **fourteen product names**:
-- twelve "House <name>" entries, a named artefact's legacy, and a setting
-- supplement. Echoing the column would put all fourteen in a column a
-- brief prints. `_BACKGROUND_KINDS` names the twelve words the column may
-- hold and everything else is NULL, which is the same reasoning the slot
-- allow-list records: writing the deny list would itself have been the
-- leak.
--
-- **`general`, not `campaign`, and that is the same decision.** The printed
-- Campaign column reads "General" on 516 rows and names a published setting
-- on 296 -- every one of those a product name -- with 5 blank. The
-- distinction a reader needs is whether a background is tied to a
-- particular setting at all, which is what `#456`'s *"valid options for the
-- character"* asks, so it is stored as a flag and the setting is not
-- stored. 516 general, 301 not, the 5 blanks counted as not-general
-- because a background whose setting cannot be read is not one to deal by
-- default.
--
-- Neither value is in `localization/names.json`, so `leaks.py --specs`
-- would have reported both clean. That is the gate being blind rather than
-- the columns being safe, which is why this is decided here.
--
-- **And there is no `spec` column, which `leaks.py --ingest` decided
-- rather than me.** The first draft stored the page's prose here the way
-- `poison` does, and `--ingest` went red with 12 name-shaped phrases the
-- baseline did not hold -- place names, noble houses, deities, named
-- characters. That is correct: a poison's `PlainTxt` is an attack line and
-- a background's is **flavour**, and this component's own rule splits
-- those -- numbers and mechanical text to `game.db`, names and flavour to
-- `localization/`. So the prose goes to `names[ref]["rules_text"]` and
-- nowhere else, which is what the story engine reads anyway, and the table
-- holds only what a rule can act on. `background` is therefore **not** in
-- `SPEC_TABLES`.
--
-- `prereq` is who may take it, the tree `feat.prereq` has, or NULL. The
-- printed line is in `localization/`, since it names races and gods. #2421.
CREATE TABLE background (
  ref TEXT PRIMARY KEY, id INTEGER, kind TEXT, general INTEGER,
  skills TEXT, prereq TEXT
);
CREATE INDEX background_kind ON background(kind);

-- Every deity, which had no table at all and is the **largest blocked
-- slice of the feat-prerequisite problem**: 196 feats carry a `must
-- worship` prerequisite and `chargen.meets` answers every one False.
-- #454.
--
-- Two columns and no more, because two are all a rule can act on.
--
-- `alignment` is an allow-listed word from a closed set of **five** --
-- unaligned, good, evil, chaotic evil, lawful good -- measured across all
-- 134 rows. Those are rules vocabulary rather than names, so they are
-- safe in the open, and the allow-list is what keeps a product name from
-- ever reaching this column if a later printing widens it.
--
-- `domains` is a JSON list of the domain words a deity's page prints, and
-- it exists because **half the prerequisites ask about a domain rather
-- than a deity**: of the 90 `must worship` terms, 47 name a deity and 43
-- read "must worship a deity of the <X> domain", one skeleton, 34 distinct
-- domains.
--
-- **Empty for 56 of the 134, and that is the page and not a parse
-- failure.** Those rows do not contain the word "domain" anywhere in their
-- text -- checked, 0 of 56 -- so they are deities from printings that do
-- not use the domain system. An empty list is the honest answer where
-- guessing a domain would be the invention this component forbids. The
-- other 78 print two or three each.
--
-- The prose goes to `names[ref]["rules_text"]` and nowhere else, for
-- `background`'s reason one table up: a deity's text is flavour, so the
-- table holds only what a rule can read. `deity` is therefore **not** in
-- `SPEC_TABLES`.
CREATE TABLE deity (
  ref TEXT PRIMARY KEY, id INTEGER, alignment TEXT, domains TEXT
);
CREATE INDEX deity_alignment ON deity(alignment);

-- Every ritual, which had no table either. 360 pages, and **20 spec rows
-- cite one in a position the scrubber cannot reach** -- every one a feat
-- or an item saying "you may perform <ritual>" -- so those citations
-- resolved to a ref that fetched nothing. #453.
--
-- Four columns, and the issue's own analysis picked them: `level`,
-- `component`, `price`, `key_skills`. The page also prints Category, Time
-- and Duration; none is a number a rule can act on and none is stored.
--
-- **`key_skills` is plural for `disease.check_skills`' reason, and the
-- issue assumed otherwise.** It records *"`KeySkill` is the engine's own
-- skill vocabulary"*, which is true of 256 of the 360 and not of the rest:
-- 89 pages print two skills and 10 print three -- "Arcana or Nature or
-- Religion" -- and 5 print none. Split on `or`, **every** part lands in
-- `engine.skills.SKILLS`: 0 of 360 rows carry a word the engine does not
-- know. Comma-joined with no spaces, which is the format `disease`
-- already uses.
--
-- **`component` is text and `price` is an integer, and the issue had them
-- the same way round.** Its comment reasons about a column *"holding 'See
-- below' beside one holding '1 healing surge'"* and concludes both are
-- prose. Measured over all 360: `Component` is a string every time and
-- `Price` is an **int** every time -- so the prose cost is `component`
-- and the market price is a plain number. Typed accordingly rather than
-- stored as text for a reason that applies to the other column.
--
-- 262 of the 360 are at levels 1-10, which is the band this project
-- plays; 84 are paragon and 14 epic.
--
-- The prose goes to `names[ref]["rules_text"]` and nowhere else, for
-- `background`'s reason. `ritual` is therefore **not** in `SPEC_TABLES`.
CREATE TABLE ritual (
  ref TEXT PRIMARY KEY, id INTEGER, level INTEGER,
  component TEXT, price INTEGER, key_skills TEXT
);
CREATE INDEX ritual_level ON ritual(level);

-- What each of the seventeen skills can be **used to do**, with the printed
-- sample DC and the printed task beside it.
--
-- **The seventeen names are not here, deliberately.** `#455` ruled that the
-- compendium's `Skill` list is not an ingestion -- `engine.skills.SKILLS`
-- hardcodes the seventeen and maps each to its ability, so a second copy
-- would only be a way for the two to silently disagree. That verdict holds
-- and is checked: `rules.py` asserts the two counts still agree. This table
-- adds only the part the engine does not have.
--
-- `skill` is the engine's own key (`acrobatics`), so a reader joins on the
-- thing it already uses rather than on a ref nothing else knows.
--
-- `use` is the printed sub-heading, lowercased, or **empty for a skill whose
-- page prints no sub-heading at all**. Six of the seventeen are that shape:
-- a single use whose `Action:` and `DC:` sit directly under the general
-- prose. A parser keyed on headings reports zero uses for those six and
-- looks like it worked, which is why the check below is per skill rather
-- than a total -- 42 named uses across 17 skills sums to a plausible number
-- with six of them at nothing. #1002.
CREATE TABLE skill_use (
  skill TEXT, use TEXT, ord INTEGER,
  action TEXT, dc TEXT, success TEXT, failure TEXT, special TEXT,
  -- **`ord`, not `use`.** Athletics prints `SWIM` twice -- once as a
  -- capability and once as the heading of the Swim DC table -- so keying on
  -- the heading made the second silently replace the first: 48 parsed, 47
  -- stored, and only the two counts disagreeing showed it.
  PRIMARY KEY (skill, ord)
);
CREATE INDEX skill_use_skill ON skill_use(skill);

-- A printed **sample task** for a skill, with the band the page puts on it.
--
-- Separate from `skill_use` because they are different things and the
-- measurement said so. A use is a capability -- `balance`, `escape grasp` --
-- with an action cost and a prose DC line. A sample task is one example
-- sentence with an **inline band**: `(moderate DC)`, `(hard DC)`.
--
-- **This is the priceable half, and the better-covered one.** Every band
-- printed is one of `combat_engine.dc.BANDS`, so `dc(level, band)` turns a
-- task straight into a number -- where a use's `DC` column is prose like
-- "See the table". And it reaches **all seventeen** skills where uses reach
-- sixteen: History prints no sub-heading *and* no field labels, only four
-- banded tasks, which is a third shape the first two passes both miss.
--
-- 47 rows. #1002.
CREATE TABLE skill_task (
  skill TEXT, ord INTEGER, band TEXT, task TEXT,
  PRIMARY KEY (skill, ord)
);
CREATE INDEX skill_task_skill ON skill_task(skill);
"""


@dataclass
class Report:
    monsters: int = 0
    abilities: int = 0
    powers: int = 0
    classes: int = 0
    weapons: int = 0
    armour: int = 0
    associates: int = 0
    terrain: int = 0
    features: int = 0
    seconds: int = 0
    crossed: int = 0
    companions: int = 0
    #: Specs whose minted `x12_` placeholder became the real power ref it
    #: names. `#1721`, and `_repoint_minted` is the pass.
    repointed: int = 0
    #: Stat blocks printed inside an item's own entry, imported by
    #: `_conjured` with an `m<item id>c<n>` ref. #601.
    #:
    #: **The digits are an ITEM id behind a monster prefix**, which is
    #: deliberate and is a known nuisance rather than a bug: 12 such refs
    #: exist and **10** of them land on a real monster id naming a
    #: different creature, so looking one up as a monster is misleading.
    #: Camille hit it on `#1290` and ruled on `#1651` to leave the
    #: spelling and document it -- *"a minor nuisance ... not worth
    #: fixing right now"*. `etl/CLAUDE.md` has the rule and the price of
    #: changing it.
    conjured: int = 0
    traps: int = 0
    #: Stat blocks whose printed `Equipment :` line was classified into
    #: `monster.equipment`. 2,531 entries print one; this counts the ones
    #: that yielded at least one thing our own vocabulary names. #1220.
    equipment: int = 0
    #: Tokens in `monster.immune` that were a printed NAME and are now a
    #: ref. A vocabulary column with prose in it, which every leak gate
    #: reported clean over -- the tree-wide walk reads source, `--specs`
    #: reads the 16 spec columns, and `--ingest` reads this one with a
    #: capitalisation-shaped matcher over a column the importer has
    #: already lower-cased. #1736.
    immune_refs: int = 0
    #: Creatures only an adventure prints. #2001.
    book_creatures: int = 0
    #: Creatures whose `Saving Throws` line was not read in full. #2048.
    unread_saves: list[str] = field(default_factory=list)
    #: How many trap blocks print an initiative **modifier**. Reported
    #: separately from `traps` because the gap between them is the number
    #: that matters: a NULL in that column covers both "names no
    #: initiative" and "names one as a rule", and only the report says how
    #: many of each there were on the run that built the database. #1004.
    trap_initiative: int = 0
    #: (skill, DC) pairs across every trap block -- what a countermeasure is
    #: made of. Deliberately no classification of what each check *does*;
    #: see the table's note. #989.
    countermeasures: int = 0
    #: Items whose printed Requirement names a racial trait. #1575.
    requires_trait: int = 0
    #: The two printed rules tables, read out of the glossary. Reported
    #: because a **half**-read one is the dangerous outcome: the gate in
    #: `check.py` would then compare a hand copy against a fragment and
    #: pass. 30 and 5 are the printed shapes; anything else is a zero. #1001.
    rules_dc: int = 0
    rules_complexity: int = 0
    #: Blocks printing exactly one clause that says `disable`, so the pair
    #: is unambiguous and stored. The two other outcomes are reported
    #: beside it because collapsing them is the mistake: 477 print no way
    #: to disable the thing at all -- a real answer, like a trap with no
    #: Perception DC -- and 24 print several and the page does not say
    #: which governs. #955.
    #: Proper names in a monster spec with no ref anywhere in the
    #: compendium, given an opaque token so a brief offers nothing false to
    #: copy. 12 runs, 28 occurrences -- and a 220x over-report before the
    #: capitalised run was confined to one line. #929.
    unindexed: int = 0
    short_names: int = 0
    guarded: int = 0
    #: How many `common_word` rows `sanitise` could actually see while the
    #: build was running. **Expected to be 0 today**, and that is the point:
    #: `vocabulary()` reads the census back through its own connection, so it
    #: sees an empty table for the whole build while the rows sit in the
    #: writer's open transaction. Reported rather than warned about, because
    #: it will read 0 on every build until `#1018`'s design call is made and
    #: a warning that always fires is one nobody reads.
    #:
    #: It is a *number* rather than a flag so that the fix is visible when it
    #: lands: 0 becomes 6,090, of which 1,695 are words no other source
    #: supplies. Measured, and not the same thing as the table's row count,
    #: which is what `#1018`'s body first claimed.
    census: int = 0
    #: Printed condition names, for `scripts/rules.py`'s reconciliation.
    rules_conditions: int = 0
    #: Traps printed as an object with their own hit points, and how many of
    #: those agree with `trap.level`. The second is the cross-check, so the
    #: two are reported together and a reader can see at a glance whether a
    #: shrinking count is the corpus or the parse. #955.
    trap_hp: int = 0
    trap_hp_level: int = 0
    disable_one: int = 0
    disable_many: int = 0
    disable_none: int = 0
    poisons: int = 0
    rituals: int = 0
    ritual_choices: int = 0
    deities: int = 0
    #: Power rows narrowed to the chassis that grant them. #1259.
    granted_by: int = 0
    #: Traps whose printed save-ends burn is recorded. #1367.
    trap_riders: int = 0
    trap_secondaries: int = 0
    deity_domains: int = 0
    backgrounds: int = 0
    #: Theme pages whose text reached the localisation. #2010.
    theme_pages: int = 0
    #: How many of them say who may take the theme.
    theme_needs: int = 0
    #: Features printed as prose, at levels 1, 5 and 10, and the cards that go with them.
    theme_starts: int = 0
    theme_cards: int = 0
    background_skills: int = 0
    #: How many print who may take them. #2421.
    background_needs: int = 0
    skill_uses: int = 0
    skill_tasks: int = 0
    skill_powers: int = 0
    diseases: int = 0
    links_found: int = 0
    links_total: int = 0
    #: Rows whose text says something about a weapon, gate or rider. #237.
    wields: int = 0
    #: Words the corpus made frequent that are somebody's whole printed name and
    #: in no dictionary -- refused a place in `common_word`, so `leaks.py` can
    #: report them. A number that moves here means the compendium changed. #337.
    cited_names: int = 0
    #: Stat blocks that yielded no numbers at all. #238.
    blank_stats: list[str] = field(default_factory=list)

    @property
    def unexpected_blank(self) -> list[str]:
        """The blank stat lines nobody has recorded yet. See `KNOWN_BLANK`."""
        return [r for r in self.blank_stats if r not in KNOWN_BLANK]
    build_powers: int = 0
    #: Legs their own class page lists, and how many state a full fork. #235.
    build_options: int = 0
    build_forks: int = 0
    items: int = 0
    item_blocks: int = 0
    item_steps: int = 0
    sets_skipped: int = 0
    set_members: int = 0
    feats: int = 0
    feat_cards: int = 0
    races: int = 0
    racial_traits: int = 0
    inflected: int = 0
    traits_are_powers: int = 0
    racial: int = 0
    themed: int = 0
    talents: int = 0
    terms: int = 0
    aliases: int = 0
    unparsed: int = 0
    #: Power rows whose printed `Prerequisite:` became a tree, and how many
    #: of their atoms stayed opaque. Counted apart from `unparsed` because
    #: the two tables' parse rates are separate measurements -- a power
    #: prerequisite is nearly all skill training, a feat's is nearly all
    #: printed names, so pooling them would hide whichever is worse. #1044.
    power_prereqs: int = 0
    power_unparsed: int = 0
    names: int = 0
    common: int = 0
    scores: dict[str, float] = field(default_factory=dict)
    worst: list[tuple[str, float]] = field(default_factory=list)

    def render(self) -> str:
        lines = [
            f"monsters      {self.monsters:6d}",
            f"  abilities   {self.abilities:6d}",
            f"powers        {self.powers:6d}",
            f"classes       {self.classes:6d}",
            f"weapons       {self.weapons:6d}  (base weapons, numbers off the page)",
            f"armour        {self.armour:6d}  (bases, materials and enchantments; #452)",
            f"associates    {self.associates:6d}  (summons, mounts, companions; #459)",
            f"terrain       {self.terrain:6d}  (121 prose features, 24 with mechanics; #458)",
            f"features      {self.features:6d}  (class features, new)",
            f"second cards  {self.seconds:6d}  (a card printed inside another entry)",
            f"conjured      {self.conjured:6d}  "
            f"(a stat block printed inside an item's entry; #601)",
            f"cross-refs    {self.crossed:6d}  (specs naming another power, now by ref)",
            f"companions    {self.companions:6d}  (familiars and beasts, new)",
            f"traps         {self.traps:6d}  (with a printed Perception DC where one is given)",
            f"equipment     {self.equipment:6d}  "
            f"(stat blocks whose printed Equipment line was classified; #1220)",
            f"immune refs   {self.immune_refs:6d}  "
            f"(names in monster.immune now written as a ref; #1736)",
            f"trap init     {self.trap_initiative:6d}  "
            f"(print a modifier; the rest state one in words or not at all)",
            f"counter-meas  {self.countermeasures:6d}  "
            f"(skill + DC pairs a trap prints, across 16 of 17 skills)",
            f"short names   {self.short_names:6d}  cards naming their own creature in part\n"
            f"guarded names {self.guarded:6d}  held one ({len(sanitise.guarded())} on the list)\n"
            f"unindexed     {self.unindexed:6d}  "
            f"(proper names with no ref anywhere, given an opaque token)",
            f"trap hp       {self.trap_hp:6d}  "
            f"(printed as an object with its own stat line; "
            f"{self.trap_hp_level} of them agree with `trap.level`, which is "
            f"the cross-check -- the other hit points in the corpus belong to "
            f"a destructible part, not the trap)",
            f"conditions    {self.rules_conditions:6d}  "
            f"(printed condition names, reconciled by `scripts/rules.py`)",
            f"census seen   {self.census:6d}  "
            f"(`common_word` rows the sanitiser could read mid-build; "
            f"0 means `identifies` ran without the game's own vocabulary "
            f"-- see #1018)",
            f"disable       {self.disable_one:6d}  "
            f"(print one `disable` clause; {self.disable_many} print several "
            f"and are NULL, {self.disable_none} print none and cannot be "
            f"disabled)",
            f"rules tables  {self.rules_dc:6d} DC rows, "
            f"{self.rules_complexity} complexity rows  "
            f"(30 and 5 when whole; 0 means the printing moved -- see "
            f"`_rules_tables`)",
            f"poisons       {self.poisons:6d}",
            # **Both numbers, because one of them is the interesting one.**
            # 56 of the 134 print no domain line at all, so a bare count of
            # deities would hide that the domain half of the prerequisites
            # can only ever be answered for 78 of them.
            f"rituals       {self.rituals:6d}  "
            f"({self.ritual_choices} print more than one key skill as "
            f"alternatives, which is why the column is plural)",
            f"deities       {self.deities:6d}  "
            f"({self.deity_domains} print a domain line; the rest print "
            f"none, which is the page and not a parse failure)",
            f"theme pages   {self.theme_pages:6d}  (their text, for the hero page;"
            f" {self.theme_needs} say who may take it)",
            f"theme starts  {self.theme_starts:6d}  (a feature printed as prose,"
            f" and {self.theme_cards} cards beside one)",
            f"backgrounds   {self.backgrounds:6d}  "
            f"({self.background_skills} name at least one of the "
            f"engine's seventeen skills, {self.background_needs} say who may take them)",
            f"skill uses    {self.skill_uses:6d}",
            f"skill tasks   {self.skill_tasks:6d}",
            f"skill powers  {self.skill_powers:6d}",
            f"diseases      {self.diseases:6d}  (stage track and the DC shape its page prints)",
            f"weapon rows   {self.wields:6d}  (what each power's text says it needs)",
            (f"blank stats   {len(self.unexpected_blank):6d} unexpected  "
             f"**{', '.join(self.unexpected_blank)}** -- a stat line that "
             f"yielded nothing; see `_read_nothing`"
             if self.unexpected_blank else
             f"blank stats        0 unexpected  "
             f"({len(self.blank_stats)} known: {', '.join(self.blank_stats)})"
             if self.blank_stats else
             "blank stats        0 unexpected  (every stat block yielded numbers)"),
            f"unread saves  {len(self.unread_saves):6d}  "
            f"{', '.join(self.unread_saves) or 'every Saving Throws line read'}",
            f"assoc links   {self.links_found:6d}/{self.links_total}"
            "  (linked Associated members resolved; see _links_resolve)"
            + ("   <-- A MISS. The name resolver has regressed."
               if self.links_found != self.links_total else ""),
            f"build powers  {self.build_powers:6d}  (which build lists which row)",
            f"build options {self.build_options:6d}  (legs their own class page lists)",
            f"  with a fork {self.build_forks:6d}  (both abilities read, and agreed on)",
            f"items         {self.items:6d}  (heroic magic items)",
            f"  blocks      {self.item_blocks:6d}  (a Property or a Power: the work unit)",
            f"  ladder rungs{self.item_steps:6d}  (level, plus and price)",
            f"  sets skipped{self.sets_skipped:6d}  (their members are their own rows)",
            f"  set members {self.set_members:6d}  (which item belongs to which set)",
            f"feats         {self.feats:6d}",
            f"  power cards {self.feat_cards:6d}  (a feat that prints a whole power)",
            f"  unparsed    {self.unparsed:6d}  (prerequisite clauses left opaque)",
            f"  power gates {self.power_prereqs:6d}  "
            f"(a power's printed Prerequisite, now a tree -- #1044)",
            f"  ...opaque   {self.power_unparsed:6d}  "
            f"(atoms of those left unresolved)",
            f"races         {self.races:6d}",
            f"  racial rows {self.racial:6d}  (a power a race grants, never imported)",
            f"  traits      {self.racial_traits:6d}  "
            f"(a printed trait, a row at last -- #341)",
            f"  ...as powers{self.traits_are_powers:6d}  "
            f"(printed twice; the card is the row)",
            f"theme rows    {self.themed:6d}  (a power a theme grants, never imported)",
            f"  wild talents{self.talents:6d}  (the cantrips no owner is printed for)",
            f"prereq terms  {self.terms:6d}  (a printed name a prerequisite asks for)",
            f"other names   {self.aliases:6d}  (rituals, deities: indexed, never content)",
            f"names         {self.names:6d}  (localization/names.json, gitignored)",
            f"  inflected   {self.inflected:6d}  "
            f"(possessive, plural, aliases -- derived, not stated: #350)",
            f"common words  {self.common:6d}  (what leaks.py treats as English)",
            f"  cited names {self.cited_names:6d}  (frequent, but somebody's whole name)",
            "",
            "parse coverage",
        ]
        for k, v in sorted(self.scores.items()):
            lines.append(f"  {k:<12s} {v:6.3f}")
        if self.worst:
            lines += ["", "worst-parsed rows, look here first"]
            lines += [f"  {ref:<12s} {score:.2f}" for ref, score in self.worst]
        return "\n".join(lines)



def _grp(found: re.Match[str] | None, n: int) -> str:
    """Group `n` of a match, or `""` for no match.

    **`(a or b).group(n) if (a or b) else ""` cannot be narrowed.** The
    guard and the call are the same expression written twice, so a
    checker sees `Match[str] | None` at the call -- and a reader sees the
    `or` evaluated twice. Two sites in this file did it. `#1278`.
    """
    return found.group(n) if found is not None else ""


#: Where a build writes, and where the database it replaced goes.
BUILDING = GAME.with_name("game.building.db")
BEFORE = GAME.with_name("game.before.db")


def connect() -> sqlite3.Connection:
    if not SOURCE.exists():
        raise SystemExit(
            f"{SOURCE} is missing.\n"
            "It is ~140MB of copyrighted content and is not distributed with "
            "this repository. Put your own copy at the project root."
        )
    db = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def build() -> Report:
    """Make `game.db` and `names.json` anew, reading nothing of the last build."""
    with sealed():
        return _build()


def _build() -> Report:
    # **Before anything is opened or deleted.** `#1654`: the sanitiser
    # decides what counts as a printed name against the system word
    # lists, and it used to skip a missing one silently -- so on a
    # machine without them that decision is made against an **empty
    # set**, the build succeeds, and 15 spec tables are written
    # differently. `#1611` measured it across two clones at the same sha
    # with a byte-identical compendium: 16 of 37 tables differing, row
    # counts matching on 15, so a count comparison called it clean.
    #
    # The refusal is here and not in `sanitise.english()` because a plant
    # showed that to be the wrong place: `scripts/leaks.py` reads the
    # same lists, and an instrument that crashes is worse than one that
    # degrades -- `scripts/CLAUDE.md`'s rule is that a check which cannot
    # see its subject says so. The build is where an empty set has a
    # consequence, so the build is where it stops.
    #
    # First line of the function, before anything is written, so a refused
    # build leaves the previous database intact.
    from .sanitise import require_word_lists

    require_word_lists()

    # **Pin what the sanitiser may ask, before anything asks it.** #1759.
    #
    # `identifies` consults `races()`, `class_names()` and `weapon_names()`
    # all through `_monsters` and `_powers`, which run *before* the three
    # `set_*` calls further down. Unset, each falls back to a `db.game()`
    # read of the very table being written -- and a second connection cannot
    # see an uncommitted write, while `build` commits once, at the end.
    # Measured directly: a reader sees **0 rows** until the writer commits.
    #
    # So each of those three already answers EMPTY for the whole build, and
    # pinning them to empty changes no answer. What it removes is the
    # dependency on the **path**: the fallback opens `data/game.db` by name,
    # so writing the new database anywhere else makes these reads return the
    # *previous* build's values instead of nothing -- which silently moved 6
    # localisation entries and is what blocked #1758.
    #
    # Three costs of that fallback are already on the record: the deadlock
    # `_WEAPON_NAMES` is annotated about, where a build sat at 0.0% CPU for
    # ten minutes with `game.db` open for write and read at once; `#1018`,
    # where every in-build caller ran on three vocabulary sources while the
    # docstring claimed four; and the relocation above.
    #
    # **Empty is not the same claim as "nobody has told me yet"**, which is
    # what `_CLASS_NAMES` is annotated about -- outside a build the fallback
    # is right and `leaks.py` needs it. This says the build's answer
    # explicitly rather than leaving it to what happens to be on disk.
    sanitise.set_races(frozenset())
    sanitise.set_classes(frozenset())
    sanitise.set_weapons(frozenset())

    source = connect()
    GAME.parent.mkdir(parents=True, exist_ok=True)
    NAMES.parent.mkdir(parents=True, exist_ok=True)
    # **Beside the old one, and swapped in at the end.** A build that is
    # stopped halfway leaves the old database whole, and the old one is kept
    # as `BEFORE` so `scripts/moved.py` can name what moved. #1758.
    BUILDING.unlink(missing_ok=True)

    out = sqlite3.connect(BUILDING)
    # The file is made from scratch every time, so a crash loses nothing that
    # matters. Waiting for the disk after every small write did: on the
    # desktop the schema alone took over a minute.
    out.execute("PRAGMA synchronous = OFF")
    out.executescript(SCHEMA)
    report = Report()
    names: dict[str, dict[str, str]] = {}

    # **First**, because the monster and power passes both consult it to
    # decide whether a one-word name is a name or just a word. It used to
    # run last, and `_COMMON()` read the table the build was in the
    # middle of writing -- so a clean build saw an empty table and a
    # rebuild saw the *previous* run's. The output depended on what was
    # already on disk, which is the one thing a build must not do.
    monster_parser.set_common(_common_words(source, out, report))
    _monsters(source, out, report, names)
    _powers(source, out, report, names)
    # **A minted placeholder that a real imported power answers. `#1721`.**
    #
    # Run HERE and not at mint time, which is the constraint that issue
    # does not state: `_monsters` writes the index **before** `_powers`
    # populates the `power` table, so when `_opaque_shared_abilities`
    # decides to mint it has no way to know whether the name it is
    # minting for is a power this build imports. The information only
    # exists on this line.
    report.repointed = _repoint_minted(out, names)
    report.classes = _classes(source, out, names)
    report.weapons = _weapons(source, out, names)
    report.armour = _armour(source, out, names)
    report.associates = _associates(source, out, names)
    report.terrain = _terrain(source, out, names)
    report.features = _features(source, out, names)
    # Right here and not inside `_powers`: a class feature's prose names the
    # powers its class is built around, and this table does not exist yet when
    # the power pass runs. See `_cross_reference`.
    report.crossed += _cross_reference(out, names, table="class_feature")
    report.companions = _companions(source, out, names)
    report.traps = _traps(source, out, names)
    # Counted off the **written table** rather than tallied in the loop, so
    # the report describes what the database holds instead of what the
    # parser believed. A column that failed to be written would show up
    # here as a zero rather than as a confident number. #1004.
    report.trap_initiative = out.execute(
        "SELECT COUNT(*) FROM trap WHERE initiative IS NOT NULL"
    ).fetchone()[0]
    report.countermeasures = out.execute(
        "SELECT COUNT(*) FROM trap_countermeasure"
    ).fetchone()[0]
    report.rules_dc, report.rules_complexity = _rules_tables(source, out)
    report.rules_conditions = _rules_conditions(source, out)
    # Counted off the written table rather than tallied in the loop, which
    # is the rule this file follows for every other count: a number the
    # database can be asked for cannot drift from what was stored.
    report.disable_one = out.execute(
        "SELECT COUNT(*) FROM trap WHERE disable_dc IS NOT NULL"
    ).fetchone()[0]
    report.disable_none, report.disable_many = _disable_split(out)
    report.trap_hp, report.trap_hp_level = _object_stat_lines(out)
    _trap_bodies(out)
    report.poisons = _poisons(source, out, names)
    report.rituals, report.ritual_choices = _rituals(source, out, names)
    report.deities, report.deity_domains = _deities(source, out, names)
    report.backgrounds = _backgrounds(source, out, names)
    report.theme_pages, report.theme_needs = _theme_pages(source, names)
    # The cross-check beside the count, the same shape `trap_hp` uses:
    # a shrinking total could be the corpus or the skill filter, and
    # two numbers say which.
    report.background_skills = out.execute(
        "SELECT COUNT(*) FROM background WHERE skills <> '[]'"
    ).fetchone()[0]
    report.skill_uses = _skill_uses(source, out)
    report.skill_tasks = _skill_tasks(source, out)
    report.diseases = _diseases(source, out, names)
    report.build_powers = _build_powers(source, out, names)
    # Every other name the compendium prints, so the scrubber can see
    # them. These tables are not imported as content and never will be --
    # the engine has no rituals and no deities -- but their *names* turn
    # up constantly in the text of things that are imported, and a name
    # the index has never heard of is a name the scrubber cannot swap and
    # `leaks.py` cannot report. One wondrous-item wave counted more than
    # twenty of them reaching an author verbatim.
    report.aliases = _other_names(source, out, names)
    # Races first: a feat's prerequisite names one and must store a ref.
    # Items before feats for the same reason, one step further out.
    item.races(source, out, report, names)
    item.items(source, out, report, names)
    # After both, because it mints monster refs and needs the creature index.
    report.conjured = _conjured(source, out, report, names)
    feat.feats(source, out, report, names)
    report.background_needs = feat.background_needs(source, out, names)
    # After both, because a feat's Special line names items and
    # a set's benefit names feats. Neither index exists earlier.
    #
    # **Measured here because here is where it matters**: the next line's
    # `identifies` gate decides which names enter the substitution index at
    # all, and it is the reader that loses the census. Taken through the same
    # path `vocabulary()` uses, so the number is what that function sees and
    # not what the table holds. #1018.
    report.census = sum(1 for _ in _census_the_sanitiser_sees())
    report.crossed += _cross_reference_rest(out, names)
    report.requires_trait = _requires_trait(out)
    # **After `_cross_reference_rest`, for the same reason
    # `_requires_trait` is.** This reads `class_feature.spec` for the `p`
    # refs it cites, and a spec only holds refs once the cross-reference
    # passes have turned printed names into them. Run earlier it would be
    # matching names, which may not enter a tracked file. #1259.
    report.granted_by = _granted_by(out)
    # **After `feat.feats` and not beside `_build_powers`.** A leg's section
    # names the feature it takes, the feat it wants and the powers it opens
    # with, and all three have to be resolvable before any of them can be
    # written down as a ref instead of as a printed name. #235.
    report.build_options, report.build_forks = _build_options(source, out, names)
    report.crossed += _swap_sub_options(out, names)
    report.crossed += _hand_swaps(out, names)
    # **Last of the three post-passes**, because it must see the specs
    # every earlier swap has already finished with: a name this pass
    # tokenises is by definition one nothing else could resolve, and
    # running it earlier would tokenise names a later pass would have
    # swapped for a real ref. #929.
    report.unindexed = _unindexed_names(out, names)
    # **After every pass that resolves a ref**, because its anchor is
    # two of them. See `_flanked_lists` for what placing it early
    # cost. `#1660`.
    report.crossed += _flanked_lists(out, names)
    # **Late, same reason.** Its anchor is a ref the passes above
    # resolved, and its evidence is that ref being impossible where
    # it stands. `#1698`.
    report.crossed += _own_space_is_a_feature(out, names)
    # **Last of the three late positions.** `#1239`: an opaque monster
    # ability ref standing in a stat-block header is the one place
    # that ref is certainly meant.
    report.crossed += _opaque_in_a_header(out, names)
    report.short_names = _short_self_names(out, names)
    report.guarded = _guarded_names(out, names)
    report.links_found, report.links_total = _links_resolve(source, out)
    # **Last, and it has to be.** The vocabulary is the `weapon` table and the
    # text is `power.spec`, so this runs once both are finished; earlier it would
    # read an empty vocabulary and quietly write nothing.
    report.wields = wields.record(out)
    # **After every pass that touches a spec**, which is the position
    # `wields.record` above argues for in its own words: the text is a
    # spec column and the vocabulary is another table, so this runs once
    # both are finished. A trap's rider is read out of `trap.spec`, and a
    # first draft placed it beside `_granted_by` -- twenty passes earlier
    # -- where it matched **0 rows**. #1367.
    report.trap_riders = _trap_riders(out)
    # Beside the rider pass and for its reason: a secondary attack is
    # read out of `trap.spec`, so it runs once that column is final.
    report.trap_secondaries = _trap_secondaries(out)
    # **Also last, and for the `weapon` table rather than for a spec.**
    # The vocabulary this classifies against is `weapon.slug`, so it runs
    # once that table is finished -- the same reason `wields.record` and
    # `_trap_riders` sit here. The text it reads is the compendium's own
    # `Monster.Txt`, not a spec, so it reopens the source. #1220.
    report.equipment = _monster_equipment(out)
    # **Last, and for the same reason as the three passes above it**: the
    # vocabulary is `names` complete and the `disease` table finished, and
    # the text is a column `_monster` wrote long before either existed.
    # `#1736`.
    report.immune_refs = _immune_names(out, names)
    # After every pass that swaps a name for a ref: these hold none.
    report.book_creatures = _book_creatures(out, names)
    # After every pass that looks for names in a text: these are made, not printed.
    report.theme_starts, report.theme_cards = _theme_starts(source, out, names)

    out.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?)",
        ("source_sha256", _digest(SOURCE)),
    )
    out.commit()
    out.close()

    report.inflected = _inflect(names)
    NAMES.write_text(json.dumps(names, indent=1, sort_keys=True))
    if GAME.exists():
        GAME.replace(BEFORE)
    BUILDING.replace(GAME)
    localisation.cache_clear()
    report.names = len(names)
    return report


def _book_creatures(
    out: sqlite3.Connection, names: dict[str, dict[str, str]],
) -> int:
    """Creatures an adventure prints and the compendium lacks. #2001.

    Written by hand in `book_creatures.json`: numbers, and our own words for
    what each power does. A race is written as its ref, since its name may
    not be in the file. Any clash of numbers stops the build.
    """
    top = out.execute("SELECT max(id) FROM monster").fetchone()[0] or 0
    if top >= FROM_A_BOOK:
        raise SystemExit(f"the compendium now numbers a creature {top}, and "
                         f"{FROM_A_BOOK} up is for creatures out of a book")
    held = json.loads(
        (Path(__file__).parent / "book_creatures.json").read_text())
    for ref, entry in held.items():
        number = int(ref.removeprefix("m"))
        if number < FROM_A_BOOK:
            raise SystemExit(f"{ref} is a compendium number")
        rank = entry["row"]["rank"]
        row = {
            "minion": int(rank == "minion"), "elite": int(rank == "elite"),
            "solo": int(rank == "solo"), "leader": 0, "regeneration": 0,
            "modes": {}, "walks": [], "resist": {}, "vulnerable": {}, "immune": [], "saves": {},
            "action_points": None, "standing": {},
            "book": "", "dialect": "earlier", "score": 1.0, "conjuration": 0,
            "regen_unless_damaged_by": [], "regen_unless_struck_by": "",
        } | entry["row"] | {"ref": ref, "id": number}
        row["kind"] = _race_word(row["kind"], names)
        row["keywords"] = [_race_word(w, names) for w in row["keywords"]]
        _insert(out, "monster", row)
        for idx, power in enumerate(entry["powers"]):
            _insert(out, "monster_power", {
                "recharge": 0, **power, "ref": f"{ref}a{idx}",
                "monster_ref": ref, "idx": idx})
    # The compendium prints one of these names too, on that book's own trap.
    # Read from the adventure, so a build without it changes nothing here.
    said = book_names()
    for ref in held:
        name = (said.get(ref) or {}).get("name")
        if not name:
            continue
        word = re.compile(rf"\b{re.escape(name)}\b", re.I)
        for (table,) in out.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            has = {c[1] for c in out.execute(f"PRAGMA table_info({table})")}
            if not {"ref", "spec"} <= has:
                continue
            for at, spec in out.execute(
                    f"SELECT ref, spec FROM {table} WHERE spec LIKE ?",
                    (f"%{name}%",)).fetchall():
                out.execute(f"UPDATE {table} SET spec = ? WHERE ref = ?",
                            (word.sub(ref, spec), at))
    return len(held)


def _race_word(word: str, names: dict[str, dict[str, str]]) -> str:
    return names[word]["name"].lower() if re.fullmatch(r"r\d+", word) else word


def _insert(out: sqlite3.Connection, table: str, row: dict) -> None:
    said = [json.dumps(v) if isinstance(v, (dict, list)) else v
            for v in row.values()]
    out.execute(f"INSERT INTO {table} ({', '.join(row)}) "
                f"VALUES ({', '.join('?' * len(row))})", said)


#: Stat lines the local compendium has wrong, and what the published block
#: actually prints. **Per ref and never a formula**, for a reason that was
#: measured: `m3561`'s corruption is every number with the monster-maths
#: constant added on top -- AC 18 + 14 = 32, Fortitude 15 + 12 = 27, the
#: attack +8 + 5 = +13 -- and nine monsters in the corpus carry an AC twenty
#: or more above their level, so a rule suggested itself. Undoing that rule on
#: the other eight produces nonsense: `m1107` would come out with Will 0.
#: Whatever is wrong with those is a different fault and is not this one.
#:
#: So an entry goes here only when the published block has been read and
#: compared. `m3640` is **not** here for exactly that reason -- its numbers are
#: wrong and nobody has checked what they should be, so it is refused in
#: `loader.UNUSABLE` instead of guessed at.
CORRECTED: dict[str, dict[str, int]] = {
    # Level 4 minion. Local rows: AC 32, Fort 27, Ref 29, Will 26, attacks +13.
    "m3561": {"ac": 18, "fort": 15, "ref": 17, "will": 14, "attack": 8},
}


#: Stat blocks already known to yield nothing, so a **new** one stands out.
#:
#: Without this the report is a line in a long build log saying what somebody
#: already knows, which is the kind of check that is read once and then skipped
#: forever. With it, `blank stats` reads `0 unexpected` on every ordinary run and
#: names anything new on the run that imports it. The same arrangement
#: `loader.UNUSABLE` and `CORRECTED` use, and for the same reason: a known-bad
#: row is a fact to record, not a reason to stop.
KNOWN_BLANK = (
    "m5452",
    # Not a parse failure: the card prints "HP 0; Bloodied 0; your bloodied
    # value", "Initiative as conjurer" and an attack bonus written as an
    # ability score. There are no numbers on the page to read. #601.
    "m509c0",
)


def _read_nothing(m) -> bool:  # noqa: ANN001
    """Did this stat line yield nothing at all, rather than yield zeroes?

    **The importer could not tell the difference and that is #238.** A block
    whose defences parse to four zeros looks exactly like one the parser never
    reached, and `m5452` is the case: every number zero including hit points,
    no role -- and **four of its abilities declared**, so the block parsed far
    enough to give up its powers and then gave up nothing for its stat line.
    It was stored in silence.

    Hit points and AC together, not either alone. A minion has 1 hit point and
    a real AC, and a few blocks legitimately print no AC at all -- but nothing
    in 4e has an AC of zero *and* no hit points. Asking for both is what makes
    this a parse failure rather than an unusual monster.

    Reported rather than refused. `loader.UNUSABLE` is what keeps a wrong
    monster off a board, and it already lists this one; the importer's job here
    is to stop being quiet about it, so that the next block that fails this way
    is visible on the run that imports it rather than two months later in an ad
    hoc analysis.
    """
    return m.hp == 0 and m.ac == 0


def _int_or_none(value: object) -> int | None:
    """The compendium's own column, when it is a number."""
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _correct(m: object, ref: str) -> None:
    """Put a checked stat line back, in place, before the row is written."""
    fix = CORRECTED.get(ref)
    if not fix:
        return
    for name in ("ac", "fort", "ref", "will"):
        if name in fix:
            setattr(m, name, fix[name])
    # The attack bonus lives in the ability's own spec text, which is what an
    # author is shown and transcribes into `Attack(printed=)`. Left alone, the
    # corrected creature would still hit like a paragon one.
    now = fix.get("attack")
    if now is None:
        return
    for ability in getattr(m, "abilities", ()):
        if ability.spec:
            ability.spec = re.sub(
                r"\+\d+(?= vs )", f"+{now}", ability.spec
            )


def _monsters(
    source: sqlite3.Connection,
    out: sqlite3.Connection,
    report: Report,
    names: dict[str, dict[str, str]],
) -> None:
    scores: list[float] = []
    rows = list(source.execute(
        "SELECT ID, Txt, Source, Level, Role FROM Monster "
        "WHERE Level <= ? ORDER BY ID",
        (MAX_MONSTER_LEVEL,),
    ))
    # One pass to learn every creature's name, then the real one. A stat
    # block that names a *different* creature could not be scrubbed before,
    # because the scrubber only knew the one it was working on -- so 233
    # specs carried somebody else's printed name straight through to an
    # author who is not allowed to see one.
    # **Diseases before the creatures, and both before the scrub.** A stat
    # block that seeds a disease names it, and `_diseases` runs fifteen lines
    # *after* this pass -- so `names` held no `x5_` entry at the moment a
    # monster's spec was scrubbed, and the monster's own name was replaced
    # inside the disease's. 19 rows came out saying `contracts m6112 rot`
    # and `contracts slight m6562 fever`: a hybrid matching no index entry,
    # so `c.contract(ref)` had no ref to be handed.
    #
    # `sanitise.scrub` already has the rule that fixes this -- longest first,
    # so a three-word disease name is caught before the one-word monster name
    # inside it. It was never given the disease names to apply it to. Nothing
    # here reorders a pass; it hands `scrub` what it needs to decide.
    #
    # **Creature names win a clash**, which is why they are merged second: in
    # a monster's own rules a shared spelling means the creature.
    #
    # Monsters only, deliberately. `power.spec` has the same ordering, and
    # `p15954` is why it is not fixed the same way: it prints a *stance*
    # spelled exactly like disease `x5_85`, so a blind swap there would
    # rewrite a stance into a disease ref. That wants the positional
    # treatment #506 describes, not this. #504.
    index = {**_disease_names(source), **_creature_names(rows, names)}
    # **A phrase, kept out of `index` deliberately.** `index` is documented
    # as a printed name mapped to a ref and several readers rely on that --
    # `monster.parse` demotes a stranger's ability with a regex over the
    # value. A phrase mapped to a phrase is a different thing, so it travels
    # as its own argument rather than being smuggled into a map whose
    # contract would then be two contracts. #1056.
    phrases = _feat_phrases(source, rows)
    for row in rows:
        m = monster_parser.parse(
            row["ID"], row["Txt"], row["Source"], others=index,
            phrases=phrases,
            printed_level=_int_or_none(row["Level"]),
            printed_role=row["Role"] or "",
        )
        _correct(m, m.ref_id)
        scores.append(m.score)
        report.monsters += 1
        report.worst.append((m.ref_id, m.score))
        _write_monster(out, m, names, report)
    report.scores["monster"] = sum(scores) / max(1, len(scores))
    report.worst = sorted(report.worst, key=lambda p: p[1])[:10]
    _shared_abilities(out)


#: `+N vs` with no defence after it. **The conjunction left behind by a
#: blanked pair counts as blank** -- these cards read `+8 vs  or  (whichever
#: is lower)` with *both* names gone, which is not the legitimate
#: `vs Reflex or Will` that prints two real defences. Camille drew that line
#: explicitly, and it is the whole difference between a malformed card and a
#: printed choice.
_BLANK_DEFENCE = re.compile(r"\+\s*\d+\s+vs\.?\s*(?:or\b|;|$)", re.I | re.M)


def _malformed_attack(m: monster_parser.Monster) -> str | None:
    """Why this stat block cannot be fielded, or None.

    One line of judgement, kept here because this is the only place the
    compendium's text is read. Deriving it beats `loader.UNUSABLE`: an entry
    may have no row to hang a marker on, and `loader.defective`'s docstring
    is explicit that a second hand-kept list is how the two go out of step.

    **By the time this runs, a roll the import made up is gone**
    (`etl.monster._drop_pasted_roll`), so a blank defence still here is a
    real attack that lost a word -- or one of the two rows named in
    `_KEEPS_ITS_BLANK_ROLL`, which nobody can settle without a page. This
    used to refuse the pasted ones too, 80 creatures that had nothing wrong
    with them. #612.

    Reports the **first** offending ability by index, so the reason names
    something an author can look at rather than just asserting the entry is
    bad.
    """
    for a in m.abilities:
        if a.spec and _BLANK_DEFENCE.search(a.spec):
            return (f"a{a.index}: the printed attack line names no defence"
                    f" -- malformed, so the entry drops (#612)")
    return None


def _shared_abilities(out: sqlite3.Connection) -> int:
    """Write the shared-ability join. `#1392`, `#1622`.

    `SHARED_COPIES` was filled by `_opaque_shared_abilities` while the
    name index was built, which is the only pass that knows a printed
    ability name has several owners. Written here because this is the
    first point at which the `monster_power` rows those copies name exist.

    **Only the copies that really became rows**, which is the one check
    this needs: the index is built from the parse and a row can still be
    dropped afterwards -- a defective block, a creature out of band -- so
    an unfiltered insert would put a dead ref in a table whose whole
    purpose is being followable. That is the fault `#1392` is about,
    reproduced one table over.
    """
    live = {ref for (ref,) in out.execute("SELECT ref FROM monster_power")}
    rows = sorted(
        (token, copy)
        for token, copies in SHARED_COPIES.items()
        for copy in copies
        if copy in live
    )
    out.executemany(
        "INSERT OR IGNORE INTO shared_ability (ref, copy_ref) VALUES (?, ?)",
        rows,
    )
    return len(rows)


def _write_monster(
    out: sqlite3.Connection, m: monster_parser.Monster,
    names: dict[str, dict[str, str]], report: Report,
) -> None:
    """One stat block and its abilities, into `monster` and `monster_power`.

    Lifted out of `_monsters` when a second caller arrived (#601, the blocks
    printed inside an item's own entry). The 34-column tuple wants exactly
    one copy: it was widened for `regeneration` and then again for that
    line's two suppression columns, and a second hand-written copy is how
    the next column goes into one site and not the other.

    `_read_nothing` moved in here with it, from `_monsters`. A conjured
    block that parses to nothing fails the same way and was invisible:
    #238's whole point is that a silently-zero stat line is reported on the
    run that imports it, and a check sitting in one of two callers does not
    do that.
    """
    if _read_nothing(m):
        report.blank_stats.append(m.ref_id)
    if m.saves_unread:
        report.unread_saves.append(f"{m.ref_id} ({m.saves_unread})")
    out.execute(
        # **One `?` per column, and the count is the whole of the risk.**
        # Adding `equipment` without this raised
        # `table monster has 37 columns but 36 values were supplied` on the
        # first rebuild -- which is the loud half of the lesson whose quiet
        # half is a missing comma in `SCHEMA` merging two columns silently.
        # `equipment` is NULL here and written by `_monster_equipment`
        # afterwards, because it needs the finished `weapon` table.
        "INSERT INTO monster VALUES "
        "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            m.ref_id, m.id, m.level, m.role,
            int(m.minion), int(m.leader), int(m.elite), int(m.solo),
            m.size, m.origin, m.kind, json.dumps(m.keywords), m.xp,
            m.hp, m.regeneration, m.ac, m.fort, m.ref, m.will,
            m.initiative, m.speed, json.dumps(m.modes), json.dumps(m.scores),
            json.dumps(m.resist), json.dumps(m.vulnerable), json.dumps(m.immune),
            m.senses, m.book, m.rank, m.dialect, m.score,
            int(m.conjuration), m.alignment,
            json.dumps(list(m.regen_unless_damaged_by)),
            m.regen_unless_struck_by,
            _malformed_attack(m),
            None,
            json.dumps(m.saves),
            m.action_points,
            json.dumps(monster_parser.standing(m)),
            json.dumps(m.walks),
        ),
    )
    names[m.ref_id] = {"name": m.name, "description": m.description}
    for a in m.abilities:
        ref = f"{m.ref_id}a{a.index}"
        out.execute(
            "INSERT INTO monster_power VALUES (?,?,?,?,?,?,?,?,?)",
            (
                ref, m.ref_id, a.index, a.section, a.usage, a.action,
                a.recharge, json.dumps(a.keywords), a.spec,
            ),
        )
        # The printed lines, names left in. `a.spec` is the same text with
        # this creature's name swapped for its ref, so the two are one
        # extraction and cannot hold different rules. #349.
        names[ref] = {"name": a.name, "rules_text": a.rules_text}
        # **And each choice this ability offers, by its own ref.** These
        # names were reaching nobody's index: not a row, so `scrub` had
        # nothing to swap them for, and not an entry, so `leaks.py` could
        # not report them either -- invisible to both halves of the
        # arrangement, which is the state `_other_names` exists to prevent.
        # The same fix a race's "choose one" family got in #277. #353.
        for label, option_ref in a.sub_options.items():
            names.setdefault(option_ref, {"name": label})
        report.abilities += 1


def _conjured(
    source: sqlite3.Connection, out: sqlite3.Connection, report: Report,
    names: dict[str, dict[str, str]],
) -> int:
    """Stat blocks printed **inside** an item's own entry.

    An item that conjures a servant prints the servant's block after a
    second `<h1>` on its own page. `item._own_page` cuts there and is right
    to -- the block is not the item -- and nothing then imported the cut
    half, so the creature's printed numbers existed in the compendium and
    nowhere else. 13 content rows had no ref to name and no numbers to
    load. #601.

    Run **after** `_monsters`, for two reasons: the `m<item id>c<n>` refs
    have to be minted into a table whose real `m<id>` rows already exist so
    a collision raises rather than overwrites, and `names` must already
    hold the creature index those rows' specs are scrubbed against.

    **Telling a conjured block from an item set's member page.** The same
    second `<h1>` carries both, so the shape is tested rather than assumed:
    a stat block prints at least four of `HP`, `AC`, `Initiative`, `Speed`
    and a level line. The threshold has a two-mark margin, which is why it
    is four -- over every second-or-later `<h1>` tail in the heroic range
    the scores are 2x 0/5, 53x 1/5, 15x 2/5, **nothing at 3/5**, then 10x
    4/5 and 2x 5/5. So 12 blocks, not the 11 this docstring first claimed:
    the earlier count was of the 4/5 and 5/5 groups read off a sample and
    was one short.

    **One of the 12 prints no numbers of its own.** `m509c0`'s card states
    its hit points, its defences and its attack bonus as expressions in the
    conjurer's values, so the compendium stores zeroes -- which is exactly
    `_read_nothing`'s shape and it is reported as such. It is in
    `KNOWN_BLANK` with that reason rather than excluded, because a future
    block with genuinely unparsed numbers must still go red.

    **Level and role are not substituted where the block prints neither**,
    which is 10 of the 12 -- they print "Initiative as conjurer" and no
    level line. The item's own level would be the tempting guess and is
    refused: "parse, or store nothing", and a conjuration is never drawn by
    level anyway because `conjuration=1` keeps it out of `pick`. Those rows
    therefore hold `Monster.level`'s own default of **1 and a null role**,
    not a null level -- read the column that way rather than expecting an
    absence. The two that do print one come out level 6 skirmisher and
    level 10 minion.
    """
    from .html import detail

    written = 0
    for row in source.execute(
        "SELECT ID, Txt FROM Item WHERE LevelSort BETWEEN 1 AND ? ORDER BY ID",
        (item.MAX_ITEM_LEVEL,),
    ):
        body = detail(row["Txt"] or "")
        cuts = [c.start() for c in re.finditer(r"<h1\b", body)]
        if len(cuts) < 2:
            continue
        for n, start in enumerate(cuts[1:]):
            stop = cuts[n + 2] if n + 2 < len(cuts) else len(body)
            tail = body[start:stop]
            if not _is_stat_block(tail):
                continue
            m = monster_parser.parse(row["ID"], tail, "", others=None)
            m.suffix = f"c{n}"
            m.conjuration = True
            _write_monster(out, m, names, report)
            written += 1
    return written


#: The labels a stat block prints and an item set's member page does not.
#: Four of the five is the test; see `_conjured`.
_BLOCK_MARKS = (r"\bHP\b", r"\bAC\b", r"\bInitiative\b", r"\bSpeed\b",
                r"\bLevel \d+")


def _is_stat_block(tail: str) -> bool:
    flat = " ".join(re.sub(r"<[^>]+>", " ", tail).split())
    return sum(bool(re.search(p, flat, re.I)) for p in _BLOCK_MARKS) >= 4


def _feat_phrases(source: sqlite3.Connection, rows: list) -> dict[str, str]:
    """`"<feat name> feat"` -> `"<feat ref> feat"`, for monster prose. #1056.

    Two monster cards print a **Requirement** naming a player feat, and
    `_opaque_shared_abilities` was minting an `x12_` token for it -- because
    the same phrase is also a shared ability's name, so the token machinery
    claimed it. The feat has a real ref in the `feat` table, so the token is
    the importer declining to look in the right place.

    **The discriminator is printed, which is the whole of why this is safe.**
    46 names are *both* a shared monster ability and a feat, so preferring
    the feat whenever a name is also a feat's name would be `#175`'s fault
    pointed at a second table -- 46 names resolved onto whichever reading
    was indexed. What separates these is that the page prints the word:
    the prose says *"the `<name>` feat"*. Matching `<name>` followed by
    `feat` takes the family from 46 candidates to **one**.

    **Returned as a phrase, not a name**, so it rides `scrub`'s existing
    longest-key-first rule: `"<name> feat"` is longer than `"<name>"`, so it
    wins the occurrence the page disambiguated and every other occurrence of
    the same name still goes to the token, which is the correct answer for a
    sibling ability. No per-occurrence branch to keep honest -- the context
    is in the key.

    The value keeps the word `feat` so the sentence survives: dropping it
    would leave *"Requirement: the f30"*.

    **Pre-filtered on the raw document**, which costs one string scan:
    **12 of 5,326** monster documents contain the word `feat` at all, so the
    3,271-name alternation is built once and run over twelve pages rather
    than over the corpus. Measured rather than assumed, because the whole
    point of the phrase key is that it must not be applied widely.
    """
    word = re.compile(r"\bfeat\b", re.I)
    pages = [r["Txt"] or "" for r in rows if word.search(r["Txt"] or "")]
    if not pages:
        return {}
    feats: dict[str, str] = {}
    for fid, nm in source.execute("SELECT ID, Name FROM Feat"):
        nm = (nm or "").strip()
        # Three characters is `scrub`'s own floor for `replacements`, and a
        # shorter feat name would be matched out of ordinary prose.
        if len(nm) > 3:
            feats.setdefault(nm, f"f{fid}")
    if not feats:
        return {}
    named = re.compile(
        r"\b(" + "|".join(
            re.escape(n) for n in sorted(feats, key=len, reverse=True))
        + r")\s+feat\b", re.I)
    lower = {n.lower(): n for n in feats}
    out: dict[str, str] = {}
    for page in pages:
        for got in named.findall(page):
            printed = lower.get(got.lower())
            if printed:
                out[f"{printed} feat"] = f"{feats[printed]} feat"
    return out


def _repoint_minted(
    out: sqlite3.Connection, names: dict[str, dict[str, str]],
) -> int:
    """Swap a minted `x12_` token for the real power ref it names. `#1721`.

    `_opaque_shared_abilities` mints `x12_<digest>` for an ability name
    several creatures print, which is the right answer when there is
    genuinely nothing to point at. For five of the 21 live tokens there
    is: the name is a character power this build **imports**, so a monster
    spec cites a placeholder resolving to nothing where a real ref was
    available.

    **Why it cannot be done at mint time.** `build` calls `_monsters`
    before `_powers`, so the `power` table is empty when the token is
    minted and `names` holds no `p…` entry yet. This pass runs after both
    and therefore knows the answer.

    **Only an EXACT, UNIQUE name match on an imported row.** Three of the
    21 name a power printed above the import band -- a placeholder is the
    honest output for those and they are left alone -- and 13 are not
    powers at all. So the test is membership of the `power` table, not a
    guess about what the name looks like.

    **And a name held by more than one power is left alone too.** The
    token means "several creatures print this"; if several *powers* print
    it as well then the citation is ambiguous in the other direction and a
    placeholder is still the better answer than picking one.

    `#1698` measured 1,723 fragment-vs-whole-name collisions and its
    lesson was that a general rule re-points mostly-correct
    substitutions. This is the opposite direction: a minted token is
    already known to resolve to nothing, so replacing one with a real ref
    cannot make a correct citation wrong. That is the whole safety
    argument.

    Returns how many specs were re-pointed.
    """
    import re as _re

    powers: dict[str, list[str]] = {}
    for ref, in out.execute("SELECT ref FROM power"):
        nm = ((names.get(ref) or {}).get("name") or "").strip().lower()
        if nm:
            powers.setdefault(nm, []).append(ref)

    swap: dict[str, str] = {}
    for token, entry in names.items():
        if not token.startswith("x12_"):
            continue
        nm = ((entry or {}).get("name") or "").strip().lower()
        hits = powers.get(nm, [])
        if len(hits) == 1:
            swap[token] = hits[0]
    if not swap:
        return 0

    moved = 0
    pattern = _re.compile("|".join(_re.escape(k) for k in sorted(swap)))
    for table, in out.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall():
        cols = {r[1] for r in out.execute(f"PRAGMA table_info({table})")}
        if not {"ref", "spec"} <= cols:
            continue
        for ref, spec in out.execute(
            f"SELECT ref, spec FROM {table}"
        ).fetchall():
            if not spec or "x12_" not in spec:
                continue
            fixed = pattern.sub(lambda m: swap[m.group(0)], spec)
            if fixed != spec:
                out.execute(
                    f"UPDATE {table} SET spec = ? WHERE ref = ?",
                    (fixed, ref),
                )
                moved += 1
    return moved


def _creature_names(
    rows: list, names: dict[str, dict[str, str]]
) -> dict[str, str]:
    """Every creature's printed name, mapped to its ref.

    Names made entirely of words the engine already has are left out -- the
    ones built from a damage type and a keyword are the common case. Replacing those would
    corrupt a spec that merely used the words, which is worse than the leak:
    an author would be handed mechanics with rules terms swapped for ids.
    """
    from .monster import _COMMON
    from .sanitise import mechanical

    def worth_swapping(name: str) -> bool:
        words = re.findall(r"[A-Za-z']+", name.lower())
        if not words or len(name) < 5:
            return False
        # A one-word creature name that is ordinary English is a word
        # before it is a name. Swapping it turned "begins to sprout" and
        # "attacks from hiding" into references to whichever creature
        # happens to be called that, in somebody else's rules.
        if len(words) == 1 and words[0] in _COMMON():
            return False
        return not all(w in mechanical() for w in words)

    out: dict[str, str] = {}
    #: Which creatures print each ability name, so an **ambiguous** one can be
    #: told from a uniquely-held one. A set, so one creature printing a name
    #: on two of its own clauses counts once.
    holders: dict[str, set[str]] = {}
    #: And each copy's **own ability ref**, which is what a reader needs.
    #: `holders` is creature refs, so it can say a name is shared and
    #: cannot say which row to point at -- and `#1622`'s five triggers ask
    #: exactly that: *"an ally used that ability"*, where the ability is a
    #: private copy in each of 51 blocks. `#1392`.
    copies: dict[str, set[str]] = {}
    creatures: set[str] = set()
    for row in rows:
        m = monster_parser.parse(row["ID"], row["Txt"], row["Source"])
        if worth_swapping((m.name or "").strip()):
            out.setdefault(m.name.strip(), m.ref_id)
            creatures.add(m.name.strip())
        # Ability names too. A stat block saying "recharges after the use of
        # <another creature's power>" leaks that power's name exactly as a
        # creature's name leaked, and its ref is just as usable.
        for a in m.abilities:
            nm = (a.name or "").strip()
            if worth_swapping(nm):
                out.setdefault(nm, f"{m.ref_id}a{a.index}")
                holders.setdefault(nm, set()).add(m.ref_id)
                copies.setdefault(nm, set()).add(f"{m.ref_id}a{a.index}")
    return _opaque_shared_abilities(out, holders, creatures, names, copies)


#: Every shared ability token mapped to the ability refs that are copies
#: of it, filled by `_opaque_shared_abilities` and written out by
#: `_shared_abilities`. `#1392`, `#1622`.
#:
#: A module global because the token is minted deep inside the name-index
#: pass, which has no `out` connection and three callers that want nothing
#: to do with a table -- and threading a fourth return value through it
#: would change the contract of a function four passes read.
SHARED_COPIES: dict[str, set[str]] = {}


def _opaque_shared_abilities(
    out: dict[str, str],
    holders: dict[str, set[str]],
    creatures: set[str],
    names: dict[str, dict[str, str]],
    copies: dict[str, set[str]] | None = None,
) -> dict[str, str]:
    """An ability name several creatures print resolves to **nobody**. #1027.

    `monster.py:386` demotes a stranger's ability ref to that stranger's bare
    *creature* ref rather than dropping it, and says why: *"dropping it leaves
    the printed name in the spec and `leaks.py --specs` goes red: a leak is
    worse than a vague pointer."* That trade was right when `#175` made it and
    it is still right for a name **exactly one** creature prints -- such a
    name does identify its creature.

    It is wrong for a name several print, because then "that creature" is an
    arbitrary one of them. Measured over the live parse:

        809  demotions from a stranger's ability
        426  ...where the name has MORE THAN ONE holder     <- these
        383  ...uniquely held, so the demotion is sound     <- unchanged
        323  genuine creature cross-references             <- unchanged

    The worst single case is a name **388** creatures print, resolving every
    one of them onto whichever happened to be indexed first. Seven rows in one
    family all pointed at the same unrelated creature; an author writing them
    would have written "if an enemy is in `<a different creature>`".

    **Why a token rather than dropping the name.** `#929`'s `_unindexed_names`
    mints `x_` tokens for names that survive every swap, and it looked like
    the net here -- but it asks `identifies` first, and the names in this
    family are two ordinary English words, which `identifies` waives as
    coincidence by design. So dropping really would leave the printed name in
    a spec, exactly as the `#175` comment feared. The token has to be minted
    where the ambiguity is *known*, which is here.

    **Keyed on a digest of the name, not on a counter.** An index would
    renumber every token whenever a creature is added to the corpus, churning
    `localization/` for no reason; a digest of the printed name is stable
    across builds and across corpus growth.

    A name that is **also** a creature's own name keeps the creature ref: 3
    names are both, and for those the creature is the better answer -- a
    creature name resolving to a creature is the behaviour this index exists
    for. And a creature citing an ability name **it owns itself** is
    unaffected either way, because `monster.py` seeds `swaps` with its own
    abilities before consulting this index at all.
    """
    import hashlib

    shared = sorted(
        nm for nm, who in holders.items()
        if len(who) > 1 and nm not in creatures
    )
    SHARED_COPIES.clear()
    for nm in shared:
        token = f"x12_{hashlib.sha1(nm.encode()).hexdigest()[:8]}"
        out[nm] = token
        names.setdefault(token, {"name": nm})
        # **The copies, recorded so the token can become a row.** `#1392`:
        # 21 of these tokens are cited in a spec, 43 citations, every one
        # in `monster_power`, and every one resolves to nothing -- while
        # the ability it names sits in 2 to 100 stat blocks under as many
        # private refs. `#1622` is the same gap from the reader's side.
        if copies and nm in copies:
            SHARED_COPIES[token] = set(copies[nm])
    return out


def _disease_names(source: sqlite3.Connection) -> dict[str, str]:
    """Every disease's printed name mapped to its ref, for the monster pass.

    `_diseases` is the full parse -- stage tracks, DC shapes, the sanitised
    page -- and it runs after monsters and powers because nothing it writes
    is needed earlier. Its *names* are, so this reads the two columns that
    need no parsing at all; the ref is `x5_<id>` straight off the page's own
    id, which is what makes an early read safe.

    No `worth_swapping` filter, because the population was checked rather
    than assumed: of the 69 names, six are a single word, **none** is
    ordinary English by `_COMMON()`, none is built only from mechanical
    terms and none is shorter than five characters. `Shakes` is the one that
    reads like a verb and it appears in no spec in the corpus.
    """
    return {
        name.strip(): f"x5_{did}"
        for did, name in source.execute(
            "SELECT ID, Name FROM Disease WHERE Name IS NOT NULL ORDER BY ID"
        )
        if name and name.strip()
    }


#: The chassis lines every class page prints, in the order they appear.
#: Read out of the compendium rather than transcribed: seventeen classes
#: are too many to copy by hand without a mistake, and a number nobody can
#: trace back to a page is a number nobody can check.
#: The two sentences a class page spends on skills, each on its own line.
#:
#:     Trained Skills : Stealth, Thievery. From the class skills list
#:                      below, choose 4 more trained skills at 1st level.
#:     Class Skills : Acrobatics (Dex), Athletics (Str), Bluff (Cha), ...
#:
#: Line-anchored rather than counted in characters: the first sentence runs
#: to one line on every one of the 25 pages, and a `.{0,300}` window has to
#: guess where to stop and then guesses wrong on the longest pool.
_TRAINED_LINE = re.compile(r"Trained Skills?\s*:\s*(.*?)\n", re.I)
_POOL_LINE = re.compile(r"Class Skills?\s*:\s*(.*?)\n", re.I)

#: The pool's own format: a skill, then its ability in brackets.
_POOL_ENTRY = re.compile(r"\b([A-Za-z]+)\s*\(\s*([A-Za-z]{3})\s*\)")

#: **A digit or a word, because the corpus writes both.** 24 of the 25
#: classes print "choose 3 more trained skills"; one prints "choose four
#: more". A digits-only pattern read that class as choosing none, which is
#: a character short three trained skills and nothing to say so -- the
#: measurement is what caught it, not a failure.
_CHOOSE = re.compile(
    r"choose\s+(\d+|one|two|three|four|five|six|seven|eight)"
    r"\s+(?:more\s+)?trained",
    re.I,
)
_WORD_COUNT = {
    "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8,
}


def _skills_of(plain: str) -> tuple[int, list[tuple[str, str, int]]]:
    """This class's trained skills and the pool it chooses the rest from.

    Returns how many it chooses, and one entry per skill as
    `(skill, ability, granted)`.

    **The granted skills are read off the first sentence only**, cut at
    "From the class skills list". Without the cut the pool's own names
    bleed into the granted set through the same sentence, and every class
    reads as trained in everything it could have chosen.

    A skill not in `dsl.SKILLS` is dropped rather than stored: the pool is
    parsed by shape -- a word followed by a three-letter bracket -- and
    that shape also matches things which are not skills on pages that
    print anything else the same way.
    """
    # The same import `_feat_skills` and `etl/feat.py` already make -- this
    # vocabulary is where the ETL legitimately reaches into the engine, and
    # a second spelling of the list is the thing to avoid.
    from combat_engine.engine.skills import SKILLS

    tm = _TRAINED_LINE.search(plain)
    pm = _POOL_LINE.search(plain)
    head = tm.group(1) if tm else ""
    cm = _CHOOSE.search(head)
    picks = 0
    if cm:
        word = cm.group(1).lower()
        picks = int(word) if word.isdigit() else _WORD_COUNT.get(word, 0)

    first = re.split(r"From the class skills", head, flags=re.I)[0]
    granted = {
        w.lower()
        for w in re.findall(r"\b([A-Za-z]+)\b", first)
        if w.lower() in SKILLS
    }

    out: list[tuple[str, str, int]] = []
    for skill, ability in _POOL_ENTRY.findall(pm.group(1) if pm else ""):
        low = skill.lower()
        if low in SKILLS:
            out.append((low, ability.lower(), int(low in granted)))
    # A granted skill the pool somehow omits is still training the class
    # has. Measured as never happening on the 25 -- every granted skill is
    # printed in its own pool -- so this is a guard rather than a path, and
    # it carries no ability because there is nowhere to read one from.
    seen = {s for s, _a, _g in out}
    out.extend((s, "", 1) for s in sorted(granted - seen))
    return picks, out


#: **`[^.\n]` and not `[^.]`, which is `#1119`.** `[^.]` matches a
#: newline, so a line with no full stop of its own runs on into the next
#: heading -- and the implement line is the one that never ends in a stop.
#: Live before the fix: **16 of 16 populated `implements` values carried
#: the following heading**, so none of the populated ones was clean, where
#: the issue read as if 11 classes parsed correctly.
#:
#: All four list patterns are narrowed and not only the one that was
#: swallowing, because it is one swallowing behaviour rather than four
#: bugs. Measured first: the other three carry **zero** newline-bearing
#: values today, so their captures come out byte-identical and the change
#: is inert for them -- stated rather than assumed, since a legitimately
#: wrapped list would have been truncated by this.
#:
#: Proven not to move the draw without a rebuild, which is the parse-level
#: harness `CLAUDE.md` asks for: the sole reader is `chargen._arms`, which
#: substring-tests for `staff` and `totem`, and cutting every live value
#: at its newline moves **0 of 16** verdicts.
_CHASSIS = {
    "hp_first": r"Hit Points at 1st Level\s*:?\s*(\d+)",
    "hp_per_level": r"Hit Points per Level Gained\s*:?\s*(\d+)",
    "surges": r"Healing Surges(?: per Day)?\s*:?\s*(\d+)",
    "armour": r"Armor Proficiencies\s*:?\s*([^.\n]+)",
    "weapons": r"Weapon Proficiencies\s*:?\s*([^.\n]+)",
    "implements": r"Implements?\s*:?\s*([^.\n]+)",
    "defences": r"Bonus to Defenses?\s*:?\s*([^.\n]+)",
}


def _classes(
    source: sqlite3.Connection, out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
) -> int:
    """Every non-hybrid class's chassis, off its own page.

    `chargen` needs hit points, surges, defence bonuses and proficiencies
    before a class's powers mean anything, and the eight that exist were
    hand-written. Seventeen more by hand is seventeen chances to mistype a
    number that nothing would catch -- the powers would all work and the
    character would quietly be wrong.
    """
    from .html import after_blockquote
    from .html import detail as _detail

    # Matched on the bare name, because the compendium files a class under
    # its *build*: "Cleric (Templar)", "Fighter (Weaponmaster)", and six
    # separate wizards. Asking for exact names found the twenty classes
    # that have only one build and missed the five that were here first.
    #
    # Hybrids are excluded by name -- they are a way of combining two
    # classes rather than a class, and the goal says so.
    written = 0
    minted: set[str] = set()
    wanted = {c.lower() for c in CLASSES}
    rows = [
        r
        for r in source.execute(
            # **`Power` as well as `Source`, and they are different
            # things.** `Source` is the book citation and is what the
            # `class.source` column has always held; `Power` is the power
            # source -- arcane, martial, divine, primal, psionic, shadow --
            # which is what 300 feat prerequisites ask about and what
            # `chargen.meets` answered False to for every one of them.
            #
            # The column collision is why `#1094`'s body said this data
            # *"exists nowhere"*: a reader checking `class.source` finds a
            # populated column of the wrong thing. It is `class.power` here
            # rather than a second `source`.
            "SELECT ID, Name, Role, Source, Power, Abilities, PlainTxt, Txt"
            " FROM Class"
        )
        if not r["Name"].lower().startswith("hybrid")
        and r["Name"].split("(")[0].strip().lower() in wanted
    ]
    # One row per class: the earliest printing, which is the one the other
    # books amend rather than replace.
    seen: set[str] = set()
    for row in rows:
        bare = row["Name"].split("(")[0].strip()
        plain = row["PlainTxt"] or re.sub(r"<[^>]+>", " ", row["Txt"] or "")
        # **Every variant's skill list, before the one-row-per-class guard
        # below.** `class` keeps its contract -- the earliest printing, which
        # later books amend rather than replace -- and that guard used to
        # take the skill list with it, so six paladins' worth of printed
        # lists collapsed into whichever paladin came first. The seven builds
        # whose list genuinely differs are named in `class_skill.build`'s own
        # note. #1423.
        # **`_slug`, not `.lower()`.** The hand-rolled lowercase was right
        # for 24 of the 25 and wrong for the one whose printed name carries
        # a typographic apostrophe: it lowercases to a word with that
        # character still in it, where `chargen.declared_chassis` calls the
        # chassis `sha-ir`, so the join missed and the build fell
        # back to its base list. It happens to be one of the 18 whose list
        # IS the base, so nothing was wrong on the sheet -- right by luck,
        # which is not a thing to leave in a key. `_slug` is the function
        # the refs were built with, so this cannot drift from them again.
        _build = (
            _slug(row["Name"].split("(", 1)[1].rstrip(") "))
            if "(" in row["Name"] else ""
        )
        _picks, _skills = _skills_of(plain)
        out.executemany(
            "INSERT INTO class_skill VALUES (?,?,?,?,?,?)",
            [(bare, f"c{row['ID']}", sk, ab, gr, _build)
             for sk, ab, gr in _skills],
        )
        if bare in seen:
            continue
        seen.add(bare)
        found: dict[str, str] = {}
        for field_, pattern in _CHASSIS.items():
            m = re.search(pattern, plain, re.I)
            if m:
                found[field_] = m.group(1).strip()
        # `_picks` is already in hand from the per-variant pass above; the
        # skill list is written there, so only the pick count is wanted here.
        picks = _picks
        out.execute(
            "INSERT OR REPLACE INTO class VALUES"
            " (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                bare, row["Role"] or "", row["Source"] or "",
                (row["Power"] or "").strip().lower(),
                int(found.get("hp_first", 0) or 0),
                int(found.get("hp_per_level", 0) or 0),
                int(found.get("surges", 0) or 0),
                found.get("defences", ""), found.get("armour", ""),
                found.get("weapons", ""), found.get("implements", ""),
                row["Abilities"] or "",
                f"c{row['ID']}",
                row["ID"],
                picks,
            ),
        )
        # The base row's list is written by the per-variant pass above, which
        # runs for every row including this one -- writing it again here
        # would double every skill for the earliest printing.
        # The printed name, where printed names live. `bare` is the slug and
        # stays in the table as the key the content tree is organised by.
        #
        # The prose is **outside every element** on a class page -- a bare text
        # node after the `CLASS TRAITS` blockquote closes -- so no paragraph
        # reader can reach it and all 77 rows had none. #352.
        names[f"c{row['ID']}"] = {
            "name": bare,
            "description": after_blockquote(_detail(row["Txt"] or "")),
        }
        minted.add(bare)
        written += 1
    # **Tell the scrubber these are mechanics**, now that they are in its index.
    # A class name in a spec is the power's own classification, never a citation;
    # see `sanitise._CLASS_NAMES`. Without this, 664 specs read `c8 Utility 6`.
    sanitise.set_classes(frozenset(minted))
    return written


#: "Military two-handed melee weapon", and the shapes the double weapons
#: and the garrote print instead -- "Superior double melee weapon",
#: "Superior two-handed weapon". The middle word is how many hands, which
#: is not always one of the two obvious answers.
_ARM = re.compile(
    r"^(Simple|Military|Superior|Improvised)\s+([\w-]+)"
    r"(?:\s+(melee|ranged))?\s+weapon\s*$",
    re.I | re.M,
)
_DAMAGE = re.compile(r"^Damage\s*:\s*(\d+d\d+)", re.M)
_PROFICIENT = re.compile(r"^Proficient\s*:\s*\+?(\d+)", re.M)
_RANGE = re.compile(r"^Range\s*:\s*(\d+)\s*/\s*(\d+)", re.M)
_SECTION = re.compile(
    r"^(Properties|Group)\s*:\s*\n(.*?)(?=\n(?:Properties|Group)\s*:|\nPublished|\Z)",
    re.S | re.M,
)
#: An entry inside one of those two sections: the term, then its glossary
#: paragraph in brackets. The paragraph is the publisher's prose and is
#: thrown away -- only the term is a mechanical fact.
_TERM = re.compile(r"([A-Z][A-Za-z\u2019' -]*?)\s*\(", re.M)


def _slug(name: str) -> str:
    """"Short sword" -> "short-sword", which is the ref `chargen` already used."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _weapons(
    source: sqlite3.Connection, out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
) -> int:
    """The base weapons, off the equipment pages.

    A base weapon is four numbers and two lists -- damage die, proficiency
    bonus, reach, range, properties, group -- and `chargen` had sixteen of
    them typed in by hand. That was tolerable while the ten groups it dealt
    were the only ones any row asked about, and stopped being so the moment
    a feat said "you gain proficiency with all flails": the clause was
    false because nothing in the engine was a flail, which reads exactly
    like a rule that does not work.

    Identified by the Proficient line, which every weapon prints and no
    other piece of equipment does. Implements are deliberately not here:
    an orb has no damage die and no proficiency bonus, so there is no stat
    line to load and `chargen` declares them itself.

    **The name goes to the localisation, which it never did.** A base weapon is
    parsed out of the `Item` source rows and then filtered *out* of the `item`
    table -- that table is the magic items -- so a weapon's name had no home
    and the ref was carrying it instead: `w:short-sword`. **0 of 117 weapons
    had a localisation entry**, and that single omission is what every hack
    around weapon naming was working around, `Weapon.slug` included. #339.
    """
    written = 0
    #: The names `sanitise` may treat as mechanics -- priced weapons only. See
    #: `sanitise.weapon_names` for why the price is the test.
    minted: set[str] = set()
    for row in source.execute(
        "SELECT ID, Name, PlainTxt, Cost FROM Item "
        "WHERE Category IN ('Weapon', 'Equipment') ORDER BY ID"
    ):
        text = row["PlainTxt"] or ""
        arm = _ARM.search(text)
        damage = _DAMAGE.search(text)
        proficient = _PROFICIENT.search(text)
        # **The Proficient line is how a weapon is told from any other
        # piece of equipment, and the four improvised profiles print
        # none.** `#1621`. The page gives them an arm line, a damage die
        # and no proficiency at all -- which is the printed `n/a`, not an
        # omission -- so requiring the line dropped exactly the four rows
        # whose numbers then had to be typed into `weapons.IMPROVISED` by
        # hand.
        #
        # Scoped to the word `Improvised` in the arm line rather than to
        # "no Proficient line", because that word is what the page prints
        # and `_ARM` already names it as one of its four categories.
        # Measured over the whole `Weapon`/`Equipment` set: 121 rows carry
        # an arm line and a damage die, **4** of them have no Proficient
        # line, and all 4 are the improvised ones. So this cannot widen.
        #
        # `#1621`'s own diagnosis was that the level-0 clause dropped them.
        # It does not: that clause is in the **item** importer and this
        # loop has no level test at all. The gate was always this line.
        improvised = bool(arm) and arm.group(1).lower() == "improvised"
        if not (arm and damage and (proficient or improvised)):
            continue
        sections = {kind.lower(): body for kind, body in _SECTION.findall(text)}
        groups = [g.strip().lower() for g in _TERM.findall(sections.get("group", ""))]
        properties = [
            p.strip().lower() for p in _TERM.findall(sections.get("properties", ""))
        ]
        ranged = _RANGE.search(text)
        # Whether the page prints a price -- see the schema note. The column is
        # whitespace rather than NULL when absent.
        priced = int(bool((row["Cost"] or "").strip()))
        out.execute(
            "INSERT OR REPLACE INTO weapon VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                # **The id, not the name.** This was `f"w:{_slug(row['Name'])}"`
                # -- a ref minted by slugifying a printed name, with the
                # compendium's own id sitting on the very next line. All 117
                # weapons carry one, so there was nothing to extract. #339.
                #
                # The slugified name still exists, as `slug` at the end of the
                # row: three sites match a printed word against a weapon and
                # were using the ref to do it, which is the second job this
                # column now carries on its own.
                f"w{row['ID']}",
                row["ID"],
                arm.group(1).lower(),
                arm.group(2).lower(),
                int((arm.group(3) or "melee").lower() == "melee"),
                damage.group(1),
                # The printed `n/a` on an improvised profile, written as 0
                # rather than left to `Weapon`'s own default of 2.
                int(proficient.group(1)) if proficient else 0,
                groups[0] if groups else "",
                2 if "reach" in properties else 1,
                int(ranged.group(1)) if ranged else None,
                int(ranged.group(2)) if ranged else None,
                json.dumps(properties + groups[1:]),
                _slug(row["Name"]),
                # Whether the page prints a price -- see the schema note. The
                # column is whitespace rather than NULL when absent.
                priced,
                # **`secondary_of` is filled afterwards, not here.** The
                # primary may be written after its secondary end -- the
                # loop is ordered by id and the pairs are not adjacent --
                # so resolving it in the loop would miss half of them.
                # `_double_ends` does it once every weapon is in.
                None,
            ),
        )
        # **The printed name, where every other printed name lives --
        # except an improvised profile, which has no name to record.**
        # `#1621`.
        #
        # The four improvised rows' `Name` cells are the **column labels
        # of a rules table**, not names of things: two of them are a
        # two-word generic phrase and one is the mechanic this engine
        # already implements under that word (`Weapon.unarmed`). Writing
        # them to the localisation put those phrases in it for the first
        # time, and `leaks.py` immediately found **6 specs** printing one,
        # plus a comment in `etl/item.py` that exists to *explain these
        # rows* -- which is `scripts/CLAUDE.md`'s own warning that the
        # places explaining a rule are the places that instance names.
        #
        # Minting them as mechanics instead was tried and was worse: it
        # left the 6 specs and added a whole-name finding.
        #
        # So they carry no entry, which costs nothing anybody can see.
        # These four are deliberately outside `weapons.printed()`, so no
        # character is ever dealt one and no page ever renders one; the
        # engine asks about them by `category`, `slug` and `grp`, and
        # `weapons.improvised()` is the reader.
        if not improvised:
            names[f"w{row['ID']}"] = {"name": (row["Name"] or "").strip()}
        if priced:
            minted.add(_slug(row["Name"]).replace("-", " "))
        written += 1
    # **Injected, not read back.** `identifies` consults this during
    # `_cross_reference_rest`, and a reader that opened `game.db` here would
    # block on the build's own write lock -- which it did, for ten minutes at
    # 0.0% CPU. Same arrangement as `set_races` and `set_classes`.
    sanitise.set_weapons(frozenset(minted))
    _double_ends(out)
    return written


#: The suffix the compendium gives the second half of a double weapon,
#: slugified. A secondary end's printed name is its primary's plus this, so
#: the pair can be joined **without a name entering the code**: strip the
#: suffix from the slug and the remainder is the primary's slug.
_SECOND_END = "-secondary-end"


def _double_ends(out: sqlite3.Connection) -> int:
    """Point each secondary end at its primary. `#1433`.

    A double weapon's two ends are two `Item` rows in the compendium and
    nothing related them, so a row holding one could not find the other.
    `components.Weapon` carries one `damage` and one `properties` -- the
    primary's -- and `f951` and `f1252` print a different die and
    different properties per end.

    **Joined on `slug`, never on a name.** The secondary end is named for
    its primary plus a fixed suffix, so this is string arithmetic over a
    column that already holds the slugified name. Measured: **11 of 11**
    resolve, and every one of the 11 carries the suffix with a consistent
    separator.

    **The count is 11 and this issue said 13.** Re-counted off the
    source: 11 `Item` rows are named a secondary end, under three
    spellings of the search (`secondary end`, `secondary`, ` - secondary`)
    which all agree, and `second end` matches nothing. The issue also
    recorded "12 double weapons carrying an off-hand property" against
    those 13 and called the difference a possible dropped row. It is the
    other way round: 11 of the 12 **are** these secondary ends, and the
    twelfth is a primary double weapon that carries the property in its
    own right. Nothing is missing.

    Returns how many were linked, so a regression is a number.
    """
    linked = out.execute(
        "UPDATE weapon SET secondary_of = ("
        "  SELECT p.ref FROM weapon p"
        "   WHERE p.slug = substr(weapon.slug, 1, length(weapon.slug) - ?)"
        "     AND p.ref != weapon.ref"
        ") WHERE slug LIKE ?",
        (len(_SECOND_END), f"%{_SECOND_END}"),
    ).rowcount
    return linked


#: A feature heading inside the class-features section: the page sets each
#: in bold capitals. Lower-case bold is a *sub-option* of the feature above
#: it (`cf:monk-f0s0` under MONASTIC TRADITION), which is why the case
#: matters and a bare `<b>` would run them together.
_TRAILING_ESSAY = re.compile(
    r"<br\s*/?>\s*<br\s*/?>\s*[A-Z][A-Z0-9 \u2019'&/-]{6,}\s*<br"
)

#: The *other* shape the post-features essay starts in, which
#: `_TRAILING_ESSAY` cannot see: a title-case section heading rather than a
#: bare uppercase run. Six class pages begin the essay this way and so handed
#: their last feature the whole of it (#419).
#:
#: **A whitelist of headings, not a pattern for "a heading".** The page's
#: post-features sections are a closed set -- ability scores, characteristics,
#: religion, races, alignment -- and `Unaugmented:` is a *rules* line in the
#: same title-case shape on three pages, so anything looser cuts a power's own
#: text in half.
#:
#: **Applied per body, never to the whole section**, and that is load-bearing.
#: Cutting the section once before the headings are found reads as the tidier
#: arrangement and deletes a real feature: `_TRAILING_ESSAY` has a false
#: positive on the wizard's page that sits *before* `CANTRIPS`, so a
#: section-level cut takes the arcanist from four features to three. Measured
#: both ways -- per body, 99 headings before and after.
#: `OVERVIEW` is in the list because `_TRAILING_ESSAY` requires a `<br` to
#: *follow* the uppercase run and one page does not provide it, which left the
#: heading itself behind: `cf:battlemind-f2c3` came out byte-identical to
#: `p12418` for all 292 characters and then carried a 21-character
#: `"\n\nBATTLEMIND OVERVIEW"`, so `duplicate_of` still missed. Safe to name
#: rather than to relax the other pattern for: **no feature heading on any of
#: the 45 class pages contains the word**, where relaxing `_TRAILING_ESSAY`
#: is what eats `CANTRIPS`.
#: **Two mid-page SIDEBARS are named here too, and they are not the
#: post-features essay.** `DRUIDS AND RITUALS` and `DIVINE SANCTION` are
#: boxes inside the class page, and each was glued onto the last *card* of
#: its section -- exactly the cost the comment beside the second cut
#: describes. Measured: `cf:druid-f3c0` came out 1,593 characters against
#: `p5032`'s 1,376 with the power's copy an exact **prefix**, and
#: `cf:paladin-f2c0` 1,263 against `p1566`'s 418. So `duplicate_of`
#: missed both, which is `#1448`.
#:
#: Named rather than matched, for this pattern's own stated reason, and
#: the safety check it made for `OVERVIEW` was repeated: over all 77
#: `Class` pages each phrase appears on **exactly one** and matches
#: `_FEATURE_HEAD` on **none**, so naming them cannot eat a feature.
#:
#: **The `\u2019` here was `\\u2019` and that was a typo**, which in a raw
#: string is an escaped backslash: the class admitted a literal `\` and
#: not the right quote it was reaching for. Inert, and worth knowing why
#: -- a space is also in the class and `re.search` may start anywhere, so
#: `BATTLEMIND\u2019S OVERVIEW` matched from the `S` regardless. A latent
#: hole that two unrelated features were covering.
_TRAILING_SECTION = re.compile(
    r"(?:<br\s*/?>|</p>)\s*(?:<b>\s*)?"
    r"(?:Ability Scores|Characteristics|Religion|Races|Alignment"
    r"|DRUIDS AND RITUALS|DIVINE SANCTION"
    r"|[A-Z][A-Z0-9 \u2019'&/-]*OVERVIEW)"
    r"\s*(?:</b>)?\s*(?::|<br|</p>|$)"
)

#: A capitalised feature heading.
#:
#: **Parentheses and accented letters are printed in these.** Six features
#: were lost because the heading disambiguates which build it belongs to in
#: brackets, and a lost heading is worse than a missing row: the text falls
#: into the *previous* feature's body, so one row goes missing and another
#: gets a spec with somebody else's rules on the end of it.
_FEATURE_HEAD = re.compile(r"<b>\s*([A-Z][A-Z0-9\u00c0-\u00dd \u2019'&/().-]{3,60}?)\s*</b>")

#: A **sub-option** of the feature above it, set in title case: the
#: fighter's talents, the rogue's tactics, the wizard's implement
#: masteries, one bold line each under the capitalised heading.
#:
#: Dropping them was the largest hole in the feat corpus. A feat that
#: riders on a build choice names the *sub-option* -- no feat is gated on
#: the heading, which is only "choose one of the following" -- so 97 of
#: the names the tree's `c.class_feature()` rows cite had no row to point
#: at, while the heading above each one did.
#:
#: **What tells a heading from the bold run inside a power card is the
#: page's own punctuation, not the case.** A heading has a `<br/>` on
#: both sides of it; `<b>Martial</b>, <b>Weapon</b><br/>` inside a card
#: has a comma on the left and `<b>At-Will</b>&nbsp;` a space on the
#: right. Matching bare title-case `<b>` instead found 848 of these, most
#: of them the word "Encounter".
#:
#: **The delimiters identify a heading, not the character class**, which is
#: what makes widening the class safe: a bold run inside a power card has a
#: comma or a space beside it rather than a `<br/>`, and that test is
#: unchanged. 34 sub-options were being dropped for holding a character the
#: class omitted -- one accented letter, which cost a whole domain every one
#: of its tiers, and brackets, which cost nine channel divinity options, the
#: six secondary school tiers and four pairs of seasonal and sacrificial
#: variants.
_SUB_HEAD = re.compile(
    r"<br\s*/?>\s*<b>\s*([A-Z][A-Za-z0-9\u00c0-\u00ff\u2019'&/ ().:-]{2,60}?)\s*</b>\s*<br\s*/?>"
)

#: The same heading, printed straight after a power card, where the card's
#: own markup closes with `<br/></p>` and the `\s*` above matches whitespace
#: rather than a tag. It stays distinct from a card's bold runs, which follow
#: an **opening** `<p class=...>`.
#:
#: **Only the level dialect asks with this**, and the reason is a hazard
#: rather than tidiness. Allowing `</p>` everywhere gains five more real
#: sub-options -- and one of them sorts *first* under a pre-existing class's
#: feature, which shifts four `cf:` refs the tree actively cites onto the
#: neighbouring sub-option. Silently: every one still resolves, to the wrong
#: thing. That is the move `_sub_features` warns about below in the same
#: words. The level dialect's refs are days old and cited nowhere, so it can
#: take the gain now; the primary dialect's five want the citing rows
#: re-pointed in the same commit, which is its own change. #586.
_SUB_HEAD_AFTER_CARD = re.compile(
    r"(?:<br\s*/?>|</p>)\s*<b>\s*"
    r"([A-Z][A-Za-z0-9\u00c0-\u00ff\u2019'&/ ().:-]{2,60}?)\s*</b>\s*<br\s*/?>"
)

#: A per-level heading. **The second class-page dialect**: a build page
#: prints `CLASS FEATURES` as an empty heading and sets the features under
#: these instead, interleaved with the power lists.
#:
#: Nineteen non-hybrid classes are printed this way and every one of them
#: imported **zero** features before this. Nothing reported it, because the
#: heading search succeeded: the run between it and the next `<h3>` is ten
#: bytes of whitespace, so `_FEATURE_HEAD` matched nothing and the loop ran
#: over an empty string. A class with no features looks exactly like a class
#: whose features are all cards.
_LEVEL_HEAD = re.compile(r"<h3[^>]*>\s*Level\s+\d+:\s*</h3>", re.I)

#: "You gain one of the following powers of your choice." -- the intro to a
#: printed power list, which is not a feature.
#:
#: Only the level dialect needs this, and that asymmetry is the page's, not
#: a convenience: in the primary dialect the power lists sit *outside* the
#: `CLASS FEATURES` section and never reach the loop at all. Here they are
#: between the features, so 77 of them would otherwise each file a row whose
#: whole rules text is an instruction to go and choose.
_POWER_LIST = re.compile(
    r"\b(?:add|gain|choose|know|select)\b[^.]{0,40}?\bof the following\b", re.I
)

#: A whole power card printed inside a feature section -- the same shape
#: `feat._CARD` reads, and for the same reason. cf:warlock-f4 and
#: the ranger's quarry are printed nowhere else, so deleting the card
#: left the two most-cited class features in the corpus with no ref.
_FEATURE_CARD = re.compile(r'<h1[^>]*class="[a-z-]*power"', re.I)
_H1 = re.compile(r"<h1\b")
_CARD_NAME = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S)
_CARD_LEVEL = re.compile(r'<span class="level">(.*?)</span>', re.S)


def _titled(caps: str) -> str:
    """Title-case a heading the page prints in capitals.

    `str.title()` treats an apostrophe as a word boundary, so a heading
    printed in capitals reached the localisation with a capital in the middle
    of a possessive -- 25 class features carried one. That field is the
    **display name**, the one thing here whose whole job is to be read.

    **Only a capitals heading wants this.** 18 monster abilities and one item
    hold a capital after an apostrophe because the page prints one -- a
    contraction, or a proper name with an apostrophe inside it -- and those
    are stored verbatim, as they must be. This runs on the one field that is
    derived rather than printed.

    What it cannot know: a name whose letter after the apostrophe genuinely
    starts a word. 24 of the 25 are possessives and the 25th is a proper name
    wanting the same lowercase, so the rule is right for every heading in the
    corpus today -- but a surname in the Irish style would come out wrong, and
    this corpus does print those elsewhere. The printed mixed-case spelling
    would settle it and the page does not give one.
    """
    # Not a raw string: the escape is how the curly quote gets in here
    # without `RUF001`, and the pattern has no backslash to protect.
    return re.sub(
        "(['\\u2019])([A-Z])",
        lambda m: m.group(1) + m.group(2).lower(),
        caps.title(),
    )


def _feature_sections(html: str) -> tuple[list[str], bool]:
    """The runs of markup a class page sets its features in, and which
    dialect it is printed in.

    The primary one is a single section: everything between the
    `CLASS FEATURES` heading and the next `<h3>`. Anything before it is the
    chassis and the build summaries; anything after is prose about deities
    and party role.

    The build pages print that heading **empty** and set the features under
    `Level N:` headings instead, so the second dialect is a list of sections,
    one per level heading.

    **Both dialects run to the next `<h3>` and neither stops at a card**,
    which is a correction: cutting the level sections at the first `<h1>` kept
    the printed power lists out of the feature bodies, and it also threw away
    every sub-option printed *past* a card. A level-1 domain option is set as
    a heading, a one-sentence body naming a power, and then that power's whole
    card -- nine times over, interleaved -- so the first was inside the cut
    and the other nine were gone. #586.

    What keeps the cards out of the rows is not the section boundary. It is
    that a card's `<h1>` is a **mark**, so it ends the body above it, and in
    this dialect it files no row of its own -- see `_sub_features`. The list
    intros are refused separately by `_POWER_LIST`.
    """
    start = re.search(r"<h3[^>]*>[^<]*CLASS FEATURES[^<]*</h3>", html, re.I)
    if start is None:
        return [], False
    rest = html[start.end():]
    end = re.search(r"<h3[^>]*>", rest)
    section = rest[: end.start()] if end else rest
    if len(re.sub(r"<[^>]+>", "", section).strip()) >= 40:
        return [section], False
    sections = []
    for m in _LEVEL_HEAD.finditer(html):
        nxt = re.search(r"<h3[^>]*>", html[m.end():])
        sections.append(
            html[m.end(): m.end() + nxt.start()] if nxt else html[m.end():]
        )
    return sections, True


def _features(source: sqlite3.Connection, out: sqlite3.Connection,
              names: dict[str, dict[str, str]]) -> int:
    """Every class feature's printed rules text, off the class page.

    `_classes` above reads the same pages and keeps only the chassis
    numbers, so the features were dropped on the floor -- and because
    `spec.py` had nothing to answer with, every `cf:` ref in the tree was
    written from a paraphrase in `docs/blocked.json` or guessed. Five
    classes have no `Feature` power row at all, so for those it was
    guesswork all the way down.

    **Every build, not just the earliest printing.** `_classes` keeps one
    row per class on the grounds that later books amend rather than
    replace; that is right for hit points and wrong for features, because
    a build *is* a different set of them.
    """
    written = 0
    wanted = {c.lower() for c in CLASSES}
    for row in source.execute(
        "SELECT Name, Txt FROM Class ORDER BY Name"
    ):
        name = row["Name"] or ""
        bare = name.split("(")[0].strip()
        if name.lower().startswith("hybrid") or bare.lower() not in wanted:
            continue
        build = name.partition("(")[2].rstrip(")").strip()
        html = row["Txt"] or ""
        sections, per_level = _feature_sections(html)
        if not sections:
            continue
        stem = f"cf:{bare.lower()}" if not build else (
            f"cf:{bare.lower()}-{_slug(build)}"
        )
        # One running ordinal across the sections, incremented for every
        # heading whether or not it files a row -- which is what the primary
        # dialect's `enumerate` did, so no `cf:` ref already written into the
        # tree moves. The level dialect has several sections and the primary
        # one has exactly one, so there it still counts 0, 1, 2 as before.
        ord_ = 0
        #: Genuine features `_POWER_LIST` refused, filed after every section
        #: so their ordinals land above the maximum this class already uses
        #: and no `cf:` ref already in the tree moves. #812.
        deferred: list = []
        for section in sections:
            got, ord_ = _section_rows(out, names, section, stem, bare, build,
                                      ord_, per_level, deferred)
            written += got
        for body, marks, head, title in deferred:
            ref = f"{stem}-f{ord_}"
            written += _feature_row(out, names, ref, bare, ord_, build,
                                    head, title)
            written += _sub_features(out, names, ref, bare, ord_, build,
                                     body, marks, cards=not per_level)
            ord_ += 1
    return written


def _section_rows(
    out: sqlite3.Connection, names: dict[str, dict[str, str]],
    section: str, stem: str, bare: str, build: str,
    ord_: int, per_level: bool, deferred: list | None = None,
) -> tuple[int, int]:
    """Every feature in one section, and the ordinal to carry on from.

    `deferred` collects the sections `_POWER_LIST` matches that are genuine
    features after all -- see the guard below. They are filed by the caller
    once every section has had its ordinals, so recovering them moves
    nothing. #812.
    """
    written = 0
    heads = list(_FEATURE_HEAD.finditer(section))
    for i, m in enumerate(heads):
        stop = heads[i + 1].start() if i + 1 < len(heads) else len(section)
        body = section[m.end(): stop]
        # The page ends the feature list with a bare uppercase run --
        # no tag at all, just `<br/><br/>SWORDMAGE OVERVIEW<br/>` --
        # so the last feature of every class swallowed the essay about
        # deities and party role that follows it.
        body = _TRAILING_ESSAY.split(body, 1)[0]
        # The same essay, arriving under a title-case heading instead of
        # an uppercase one. Six classes end their feature list this way,
        # and the tail cost two things at once: it broke `duplicate_of`
        # by byte-identity for the last *card* of the section, and it
        # carried deity and race names into a brief that the scrubber
        # never saw, because the names are in text belonging to no row.
        body = _TRAILING_SECTION.split(body, 1)[0]
        # A feature that *is* a power is already a `Feature` row in
        # `power`, embedded here as its own card. Keep the prose that
        # introduces it and drop the card from the *parent's* spec, so
        # the two do not disagree -- and file the card as a row of its
        # own below rather than deleting it, which is what left
        # `cf:warlock-f4` unnameable.
        #
        # The same cut serves the sub-options: everything from the
        # first of them belongs to *it* and not to the heading above.
        # Leaving it on both put a sub-option's printed name in the
        # parent's spec as prose, where the `own` guard in
        # `_named_powers` rightly refuses to swap a child's ref into
        # its parent -- and a name the scrubber will not touch is a
        # leak.
        marks = _sub_marks(body, after_card=True)
        head = body[: marks[0][0]] if marks else body
        # **A section with sub-options is never a power-list heading**, and
        # leaving that out of the guard cost 94 sections and the 25
        # sub-option rows under 7 of them. `_POWER_LIST` matches the
        # *introducing sentence*, so it also ate a genuine feature whose
        # sentence happens to be phrased "choose ... of the following" --
        # and the options went with it.
        #
        # The tell was that one build's options survived and its near-twin's
        # did not: half of `f3583`'s candidate list was present and half
        # absent, the only difference being how the one sentence was worded.
        # A heading that introduces a printed power list has no sub-marks
        # and a feature with options always has them, so this makes the
        # guard's intent testable instead of incidental. #812.
        if per_level and _POWER_LIST.search(" ".join(_plain(head).split())):
            # **Sub-marks mean a genuine feature, and it is deferred rather
            # than filed here.** Filing it in place is the one-line fix this
            # guard's note describes, and it re-points 18 live citations:
            # `ord_` is a single running counter across every section, so a
            # row recovered in the middle pushes each later feature's
            # ordinal up by one and a content row citing one of them names a
            # different feature or none. Measured by rebuilding twice --
            # cited `cf:` refs absent from `class_feature` went 5 -> 23 --
            # and reverted in `d672208`.
            #
            # So the caller emits these after every section, at ordinals
            # above the maximum this class already uses. Route (2) of the
            # three on #812, which is the only one that moves nothing: the
            # ref order stops matching the printed order for these 94, and
            # that is the price. Making the refs non-positional is #559 and
            # is the better answer when somebody takes it on.
            if marks and deferred is not None:
                deferred.append((body, marks, head, _titled(m.group(1))))
            continue
        ref = f"{stem}-f{ord_}"
        written += _feature_row(out, names, ref, bare, ord_, build,
                                head, _titled(m.group(1)))
        written += _sub_features(out, names, ref, bare, ord_, build,
                                 body, marks, cards=not per_level)
        ord_ += 1
    return written, ord_


#: Where a compendium page stops being the card and starts being the page.
#: Everything from this phrase on is the publisher's citation line and then
#: the page's own script. `#1746`.
#:
#: **A `partition`, never a `strip`.** `strip` takes a character SET, not a
#: suffix -- this tree has already paid for that once, where it folded
#: plurals by stripping an "s" and ate the last letter of anything ending
#: in one.
_PAGE_CHROME = "Published in "


def _without_page_chrome(spec: str) -> str:
    """A flattened feature spec with the page's citation and script removed.

    **14 `class_feature` specs stored the compendium page's JavaScript**,
    and on the shortest of them the chrome was **71% of the spec** -- 260
    characters of which 76 were the card. `#1746`. Surfaced by running
    `show.py` on one of them while reading `#1744`'s cards: the terminal
    printed `if (document.all) { ... getElementsByTagName('span') ... }`.

    Measured: 14 of 14 carry the citation phrase and the same 14 carry the
    script, so one anchor separates both from the card and there is no
    second shape to find. Every other spec-carrying table in `game.db` is
    clean -- asked of the schema rather than taken from a list.

    **Nothing showed a player this**, which is the one thing worth stating
    plainly: `api/render.py` reads no spec, and the one fallback that does
    (`api.wire.printed`) picks its table from the ref's shape and so looks
    in `power` or `monster_power`, never `class_feature`. That is
    incidental rather than designed, which is the argument for fixing the
    extraction rather than relying on it.

    What it cost is `scripts/spec.py` handing an authoring agent a brief
    that is mostly page furniture, and 14 `rules_text` values in
    `localization/` carrying the same -- so a localisation regen is owed
    beside the rebuild.
    """
    head, found, _ = spec.partition(_PAGE_CHROME)
    return head.rstrip() if found else spec


def _feature_row(
    out: sqlite3.Connection, names: dict[str, dict[str, str]],
    ref: str, cls: str, ord_: int, build: str, body: str, name: str,
) -> int:
    from .html import text as _text

    spec = _without_page_chrome(" ".join(_text(body).split()))
    if len(spec) < 20:
        return 0
    # `duplicate_of` is NULL here on purpose: this is the prose branch --
    # a feature or sub-option read with the flattener -- and only a *card*,
    # read in the power dialect by `_card_row`, can be byte-identical to a
    # `power` row.
    # **Its OWN name comes out of the column, and `#1725` is why.** This
    # branch flattens prose rather than reading the power dialect, so no
    # pass upstream swaps anything -- and `_self_named_clauses` cannot
    # reach it either, because that one walks `<ref> : <clause>` lines and
    # this is a paragraph. Measured over all 16 spec-carrying tables: 19
    # specs printed their own name and **every one of them was a
    # `class_feature`**, which is this function.
    #
    # Position, exactly as `#528` argued for a labelled clause one level
    # in: the whole spec belongs to this row, so this row's name inside it
    # is self-reference by construction. No vocabulary test and nothing to
    # tune -- `#528` measured that a vocabulary one cannot work at spec
    # scale (3,885 hits, nearly all innocent).
    #
    # Five of the 19 are the sharp case: the feature and the power it
    # grants share a printed name, so the paragraph saying *"you can use
    # your <name> power"* was handing an author the name of the very card
    # it wanted a ref for.
    # **Through `_clause_self_ref`, not `sanitise.scrub`, and the
    # difference is the whole of the last five.** `scrub` goes through
    # `identifies`, which waives a name made of two ordinary words in
    # running prose -- correctly, since that is `#494`'s budget ceiling
    # and a vocabulary test cannot separate the cases at spec scale.
    #
    # Measured: `scrub` alone fixes 14 of the 19 and leaves **5**, every
    # one a two-ordinary-word name, four of them the same shared feature.
    # Position licenses what vocabulary cannot: inside a row's own spec
    # the subject is known, so the waiver has nothing to protect.
    # `_clause_self_ref` is already the positional substituter `#528`
    # built for exactly this argument -- applied to a clause there and to
    # the whole paragraph here, which is the same sentence one level out.
    # **The plural too, and only here.** One of the 19 survived the
    # positional swap because its paragraph says the name in the plural
    # and lowercase where the key is singular and titlecase. Position
    # still identifies it -- a plural of this row's own name, inside this
    # row's own spec, is this row -- so the form is added to the list
    # `_clause_self_ref` already takes, longest-first, rather than by
    # teaching that function to inflect.
    #
    # Scoped to this call deliberately: `#528`'s labelled-clause pass
    # shares the function and is not widened, because there the subject
    # is a member of a list and a plural could plausibly mean the
    # category rather than the row. Measured over the 19, exactly one
    # spec contains `name + "s"` and it is the survivor.
    # **The POWER's ref, not this row's, when a power shares the printed
    # name -- and `#1731` is why the first version of this was wrong in a
    # way neither gate could see.** The note above calls this "the sharp
    # case" and then substituted the feature's own ref into it, so
    # `cf:fighter-knight-f1` came out saying *"You gain the
    # cf:fighter-knight-f1 power"*. The sentence means `p12660`, which is
    # the row printed under the same name -- and naming that name here is
    # the tier-2 leak `leaks.py --cited` caught in this very comment on the
    # first run after it was written, which is `prose-explaining-the-names
    # -rule-is-where-i-break-it` once more.
    #
    # Two readers were hurt and both failed quietly:
    #
    #   an author  is told the card grants itself, which is false prose
    #              about every one of the 102 specs it reached
    #   _granted_by  matches `p\d+` only, so it saw no grant at all and
    #              `power.granted_by` went NULL for 27 level-0 powers --
    #              which deals a chassis' rows to the whole class
    #
    # The leak is closed either way (a ref, not a name), and `_granted_by`
    # is satisfied by finding nothing, so nothing in the gate set could
    # tell this from a feature that grants no power. It took `drivers`.
    #
    # Measured over every self-citing spec: 102 of them, **zero
    # ambiguous** -- 76 have exactly one power of the same printed name
    # and 26 have none. So the unique-match guard costs nothing here and
    # is kept because an ambiguous name must not be guessed at.
    twin = _power_twin(names, name)
    target = twin or ref
    forms = [name] if name.lower().endswith("s") else [name, f"{name}s"]
    scrubbed = _clause_self_ref(target, spec, {target: forms})
    out.execute(
        "INSERT OR REPLACE INTO class_feature VALUES (?,?,?,?,?,NULL)",
        (ref, cls, ord_, build, scrubbed),
    )
    # **The localisation keeps the PRINTED prose, unscrubbed, and that is
    # not the leak.** `spec` is what reaches an author and a page;
    # `rules_text` is what `localization/` holds for a reader who has the
    # file, and the charter's own split is that a name in `rules_text` is
    # legitimate where the same name in `spec` is not. Writing it here
    # keeps the 196 features this path produces from being the only `cf:`
    # rows with none. #349.
    names[ref] = {"name": name, "rules_text": spec}
    return 1


def _sub_marks(body: str,
               after_card: bool = False) -> list[tuple[int, int, str, str]]:
    """Where a feature section stops being about the heading above it."""
    marks: list[tuple[int, int, str, str]] = []
    for m in (_SUB_HEAD_AFTER_CARD if after_card else _SUB_HEAD).finditer(body):
        marks.append((m.start(), m.end(), "s", m.group(1)))
    for m in _H1.finditer(body):
        if _FEATURE_CARD.match(body, m.start()):
            marks.append((m.start(), m.start(), "c", ""))
    marks.sort()
    return marks


def _sub_features(
    out: sqlite3.Connection, names: dict[str, dict[str, str]],
    parent: str, cls: str, ord_: int, build: str, body: str,
    marks: list[tuple[int, int, str, str]],
    cards: bool = True,
) -> int:
    """The named things printed *inside* one feature's section.

    Two shapes, both of which the caps-only import dropped on the floor,
    and between them they hold every name the tree's `c.class_feature()`
    rows were citing in prose:

    * a title-case sub-option, one of the build choices listed under the
      capitalised heading, which is the thing a feat is actually gated on;
    * a power card, which for cf:warlock-f4 and cf:ranger-f1
      is the only place the name is printed at all.

    Suffixed off the parent (`...-f3s0`, `...-f3c0`) exactly as
    `feat._card` suffixes a card off its feat, so the caps headings keep
    the ordinals every `cf:` ref already written into the tree depends on.
    Numbering the sub-options into the same sequence would have been
    tidier and would have moved `cf:rogue-scoundrel-f4` under somebody
    else's feet.
    """
    written = 0
    per: Counter[str] = Counter()
    for n, (_, after, kind, name) in enumerate(marks):
        stop = marks[n + 1][0] if n + 1 < len(marks) else len(body)
        fragment = body[after:stop]
        # **A card is always a boundary and only sometimes a row.** In the
        # level dialect the cards after a heading are the printed power list,
        # so filing each as a `...c<N>` row would mint hundreds that duplicate
        # `power` rows. They still have to be *marked*, because that is what
        # ends the body above them and what lets the walk carry on to a
        # sub-option printed past one. #586.
        if kind == "c" and not cards:
            continue
        ref = f"{parent}{kind}{per[kind]}"
        per[kind] += 1
        if kind == "c":
            written += _card_row(out, names, ref, cls, ord_, build, fragment)
        else:
            written += _feature_row(out, names, ref, cls, ord_, build,
                                    fragment, name)
    return written


def _card_row(
    out: sqlite3.Connection, names: dict[str, dict[str, str]],
    ref: str, cls: str, ord_: int, build: str, fragment: str,
) -> int:
    """One power card inside a feature section, read in the power dialect.

    `sanitise.power_spec` is what reads a card everywhere else, so it
    reads this one too rather than the prose flattener above: the card is
    the power dialect exactly, and flattening it would file the keyword
    line and the flavour as rules text.
    """
    name = ""
    heading = _CARD_NAME.search(fragment)
    if heading:
        name = _plain(heading.group(1))
        level = _CARD_LEVEL.search(fragment)
        if level:
            name = name.replace(_plain(level.group(1)), "").strip()
    if not name:
        return 0
    spec = sanitise.power_spec(fragment, ref, name)
    if len(spec) < 20:
        return 0
    out.execute(
        "INSERT OR REPLACE INTO class_feature VALUES (?,?,?,?,?,?)",
        (ref, cls, ord_, build, spec, _reprint_of(out, spec, ref)),
    )
    names[ref] = {"name": name, "description": sanitise.description(fragment),
                  "rules_text": sanitise.power_rules(fragment)}
    written = 1
    # **A card may print its own family of options**, and until #897 nothing
    # read them: `cf:warlock-f1c12` lists two pact boons as labelled lines
    # inside this card, so they are not caps headings and `_sub_marks` never
    # sees them. `item.shared_tail_options` recognises the family by its
    # labels repeating a phrase -- see its note for why both of
    # `sub_option_lines`' gates fail here, one of them inverted.
    #
    # Each becomes a row and a name, which is what lets `_swap_sub_options`
    # take the printed label back out of this spec: two vestige names were
    # reaching authors verbatim in `class_feature.spec` precisely because
    # they had no refs, so the scrub had nothing to swap and `leaks.py` had
    # nothing to compare them against.
    for label, sub, benefit in item.shared_tail_options(spec, ref):
        written += _feature_row(
            out, names, sub, cls, ord_, build, benefit, label
        )
    return written


#: `spec` -> `power.ref`, built once. Rebuilt per connection, because the
#: build makes a fresh one.
_BY_SPEC: dict[int, dict[str, str]] = {}

#: What a card's own ref is folded to before two copies are compared. See
#: `_reprint_of`: the sanitiser writes whichever ref owns the copy, so the
#: same printed card names itself differently in each table it appears in.
_SELF = "\x00self\x00"


def _reprint_of(
    out: sqlite3.Connection, spec: str, ref: str = ""
) -> str | None:
    """The `power` row this card is byte-identical to, if any.

    **Exact match only.** Nine more cards agree with a power row on their
    first eighty characters and diverge after; those are a tail for somebody
    to read, not to alias automatically -- a card that has been edited is a
    different card. Matching on *name* would be worse still, since a feature
    and the power it grants routinely share one.

    **Each copy's own ref is folded out before comparing, and without that
    the test fails on exactly the cards it is for.** The sanitiser swaps a
    printed name for whichever ref *owns the copy*, so a card that names
    itself reads `cf:druid-f3c0` in the feature's copy and `p5032` in the
    power's. The two are the same printed card and differ at one span, so
    a literal comparison returns None -- which is what it did for that
    card even after `#1448` cut the sidebar that was also in the way: 1,376
    characters each, identical once folded, and still unmatched.

    **271 power specs name their own ref**, so this is not an edge case.
    Measured for false matches before landing: folding takes the distinct
    spec count from 4,398 to 4,398 and the collisions from 3 to 3, so it
    introduces **zero** new ones. A card that differs only in its
    self-reference *is* the same card, which is the whole premise.

    `ref` defaults to empty so a caller with no ref to fold still works;
    the only caller passes one.

    **A `None` is sometimes the right answer, and `#1448` asked which of
    the remaining nulls were.** Re-measured over the 15 `cf:...fNcM` refs
    a feat prerequisite names: **13** carry a `duplicate_of` and **2** do
    not, where that issue counted 11 and 4. The two it listed and this
    pass fixed are `cf:druid-f3c0` and `cf:paladin-f2c0` -- the mid-page
    SIDEBARS cut and the self-reference fold above, both of which name
    `#1448`.

    The two still null are **correct**, and the reason is in the source
    rather than here:

        cf:ranger-f1c0    its parent's spec says "your <power> power" in
                          prose and cites no `p` ref at all
        cf:warlock-f4c0   the same

    Both carry the power's whole card inline -- an `At-Will: Minor
    Action` / `Effect:` block in their *own* spec -- so there is no
    separate `power` row to be a reprint **of**. `duplicate_of` means
    "this card is a copy of that row", and a copy of nothing is a `NULL`.
    Not a gap, and nothing to build.
    """
    table = _BY_SPEC.get(id(out))
    if table is None:
        table = {}
        for pref, pspec in out.execute("SELECT ref, spec FROM power"):
            key = (pspec or "").strip().replace(pref, _SELF)
            if key:
                table.setdefault(key, pref)
        _BY_SPEC[id(out)] = table
    key = (spec or "").strip()
    if ref:
        key = key.replace(ref, _SELF)
    return table.get(key)


def _plain(fragment: str) -> str:
    from .html import text as _text

    return _text(fragment)


def _powers(
    source: sqlite3.Connection,
    out: sqlite3.Connection,
    report: Report,
    names: dict[str, dict[str, str]],
) -> None:
    scores: list[float] = []
    marks = ",".join("?" * len(CLASSES))
    rows = source.execute(
        f"SELECT * FROM Power WHERE Level <= ? AND Class IN ({marks}) ORDER BY ID",
        (MAX_POWER_LEVEL, *CLASSES),
    )
    def keep(p: power_parser.Power) -> None:
        # **Columns named rather than counted.** `VALUES (?,?,...)` broke the
        # moment a column was added -- "table power has 13 columns but 12 values
        # were supplied" -- and the next person to add one should not have to
        # find this line. `wields` is filled by a late pass, not here.
        out.execute(
            "INSERT INTO power (ref, id, class, level, usage, action, kind,"
            " reach, keywords, books, spec, score)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                p.ref, p.id, p.cls, p.level, p.usage, p.action, p.kind,
                p.reach, json.dumps(p.keywords), json.dumps(p.books),
                p.spec, p.score,
            ),
        )
        names[p.ref] = {"name": p.name, "description": p.description,
                        "rules_text": p.rules_text}

    for row in rows:
        p = power_parser.parse(dict(row), row["Txt"])
        scores.append(p.score)
        report.powers += 1
        keep(p)
        # A second card printed inside the same entry. The compendium files
        # both under one id, so a row that must *name* the second -- "you
        # regain the use of that form's attack" -- had nothing to point at,
        # and three rows were recorded unwritable for want of an id that
        # could simply be derived from the parent's.
        for extra in power_parser.parse_extra(dict(row), row["Txt"]):
            report.seconds += 1
            keep(extra)
    report.racial = _racial_powers(source, out, keep)
    report.skill_powers = _skill_powers(source, keep)
    report.themed, report.talents = _theme_powers(source, keep)
    report.scores["power"] = sum(scores) / max(1, len(scores))
    report.crossed = _cross_reference(out, names)


def _racial_powers(
    source: sqlite3.Connection,
    out: sqlite3.Connection,
    keep: Callable[[power_parser.Power], None],
) -> int:
    """The powers a race grants, which the class filter threw away.

    The compendium files a racial power under the **race** in the same
    `Class` column a class power uses its class for, so `Class IN
    (CLASSES)` dropped every one of them. Nothing noticed for a long
    while, because no character had a race -- but the feat corpus did:
    about 411 of the feats that are riders on a named power name a
    racial one, and four of the ten commonest unresolvable prerequisite
    clauses are racial powers and traits with nothing to point at.

    `cls` is set to the race's **ref**, not its name. Two reasons, and
    both matter: a name in that column would be a printed name in a
    tracked-readable table, and `chargen.loadout` filters on
    `p.cls == cls`, so anything spelled like a class would be dealt to
    every character of it.
    """
    # Read from the source rather than from `race`, which is the only
    # place the name and the id are both held -- the built table keeps
    # ids alone, on purpose.
    races = {
        (r["Name"] or "").strip().lower(): f"r{r['ID']}"
        for r in source.execute("SELECT ID, Name FROM Race")
    }
    if not races:
        return 0
    marks = ",".join("?" * len(races))
    rows = source.execute(
        f"SELECT * FROM Power WHERE Level <= ? AND lower(Class) IN ({marks}) ORDER BY ID",
        (MAX_POWER_LEVEL, *races),
    )
    written = 0
    for row in rows:
        p = power_parser.parse(dict(row), row["Txt"])
        p.cls = races[(row["Class"] or "").strip().lower()]
        # The same argument as `cls`, one column over. `Kind` is copied
        # verbatim from the compendium, and for thirteen rows it holds
        # the **race's printed name** where every other racial power
        # holds "Racial" -- so the name this function exists to keep out
        # of the table walked in beside it. Every row here is a racial
        # power by construction, which is what the column should say.
        p.kind = "Racial"
        keep(p)
        written += 1
        # **A second card inside a racial entry needs its ref too.** The class pass
        # has called `parse_extra` all along and neither rescuer did, so a racial or
        # theme power printing two cards lost the suffixed ref for the second one --
        # 232 of the 375 the parser finds. That is what put `spec.power_ref()` on 37
        # rows: the card says "you can use the secondary power at will" and there was
        # nothing in the database to point at.
        for extra in power_parser.parse_extra(dict(row), row["Txt"]):
            extra.kind = "Racial"
            keep(extra)
            written += 1
    return written


#: The two `Class` values that name no class and no race. The class pass
#: takes `Class IN (CLASSES)` and the racial pass takes the races beside
#: it; these were taken by neither, so 499 theme powers and 10 wild
#: talents were absent from the build and from the registry -- and the
#: eighteen feats that ride on nine of those theme powers read as "named
#: in prose with no ref anywhere", which sent a sweep looking for the
#: fault in the spec extractor, where it is not.
#: The compendium's own category for a skill power. **Not a skill name**, which
#: is why `power.class` held no skill and the family read as unimported: the
#: class pass takes `Class IN (CLASSES)`, this value is in neither that list
#: nor the racial or theme ones, so all of them fell through every pass. The
#: same shape as the racial drop one comment over, and nothing noticed. #999.
_SKILL_CLASS = "Skill Power"
_THEME_CLASS = "Theme Power"
_TALENT_CLASS = "Wild Talent Power"

#: What `cls` says when a power's owner is not a class. Lower case, so it
#: cannot be read as one of the 25 capitalised class names and cannot be
#: dealt by `chargen.loadout`, and a category rather than a name: nothing
#: in the compendium is *called* either of these.
_THEME = "theme"
_TALENT = "wild talent"

#: The values `Kind` is supposed to hold. A theme power's is copied
#: verbatim from the compendium and for 304 of them it is a word off the
#: **theme's printed name** -- "Minstrel", "Nomad", "Adept" -- and
#: `scripts/spec.py` prints that column to an author.
_POWER_KINDS = ("Attack", "Utility", "Feature")


def _skill_powers(
    source: sqlite3.Connection,
    keep: Callable[[power_parser.Power], None],
) -> int:
    """The utility powers a trained skill opens, which no pass was taking.

    `cls` is the **skill's own name**, lowercased to match `skills.SKILLS`'
    keys, and that is the difference from the theme pass one function down.
    A theme's printed name in a readable column would be a leak, so that
    pass stores an alias ref instead. A skill name is not a name in that
    sense: the seventeen are engine constants, `power.class` already holds
    class names beside them, and a reader matching this column against
    `SKILLS` is the whole point -- the printed gate on taking one of these
    is being trained in that skill, so the skill *is* the "who may take
    this" that `class` answers for everybody else.

    Read off the card's own opening line, the way `_theme_of` reads a
    theme's: the `Class` column says only the category, so it cannot say
    which skill, and the first line can -- it opens with the skill and the
    word for a utility power. All 144 rows parse.

    **144, not the 102 counted from the printed page range.** The corpus
    carries later sources than the one book, so the census from the pages
    is a floor rather than the number -- which is this project's standing
    experience with a census and the reason to take it from the data.
    """
    from combat_engine.engine.skills import SKILLS

    names = sorted(SKILLS, key=len, reverse=True)
    written = 0
    rows = source.execute(
        "SELECT * FROM Power WHERE Level <= ? AND Class = ? ORDER BY ID",
        (MAX_POWER_LEVEL, _SKILL_CLASS),
    )
    for row in rows:
        p = power_parser.parse(dict(row), row["Txt"])
        p.cls = _skill_of(row["PlainTxt"], names) or _SKILL_FALLBACK
        if p.kind not in _POWER_KINDS:
            p.kind = "Utility"
        keep(p)
        # The second card a few of these print, which only the class pass
        # used to ask for -- the omission the racial and theme passes both
        # had to fix after the fact.
        for extra in power_parser.parse_extra(dict(row), row["Txt"]):
            extra.cls = p.cls
            if extra.kind not in _POWER_KINDS:
                extra.kind = p.kind
            keep(extra)
        written += 1
    return written


#: Where a skill power whose own line does not name a skill is filed. Kept
#: distinct from a skill so a reader can tell "this is a skill power and we
#: could not say which" from a parsed one, rather than having it silently
#: join one skill's list.
_SKILL_FALLBACK = "skill"


#: The printed header line of a skill power: `<skill> Utility <level>`,
#: or `Attack`. Anchored at a line start, so a skill word sitting in the
#: card's own printed **name** cannot satisfy it. #1169.
_SKILL_HEADER = re.compile(
    r"^(?P<skill>[a-z]+(?: [a-z]+)?) (?:attack|utility) \d+", re.M)


def _skill_of(plain: str, names: list[str]) -> str:
    """Which skill this card is filed under, off its printed header line.

    **Not a word scan over a window, which filed two of 144 rows under
    the wrong skill.** The old form took the first 80 characters and
    looked for any skill name in them, longest first. Two things combined
    to make that wrong:

    * `PlainTxt` opens with the printed **name**, not the header line, so
      the window holds both. The old docstring said *"every one of these
      cards opens with its skill"*, which is true of the card as printed
      and false of this column.
    * Longest-first is a tie-break on *length*, so position never entered
      into it: `insight` (7) beats `arcana` (6) beats `bluff` (5)
      wherever each sits. On both failing rows the **name's** word was the
      longer one and won.

    Longest-first was correct for its stated purpose -- one skill's name
    containing another's -- and the wrong tie-break here, where the two
    candidates are a name and a header.

    So this matches the header's **shape** instead. `<skill>
    (Attack|Utility) <level>` is what the card line is, and a name cannot
    satisfy it however many skill words it holds. That retires the window
    and the ordering together, both of which existed only because the
    match had no shape to anchor on.

    **It is the SUFFIX that does the work, not the `^`**, and `#1169`
    (and my own first draft of this) credited the anchor. Planted three
    ways over all 144 rows:

        `^` removed                   144 rows unchanged, 0 unparsed
        the `attack|utility <digits>` suffix gone
                                      90 unparsed, p9299 wrong again
        `utility` dropped             144 unparsed

    A printed name does not happen to be followed by `attack|utility`
    and a number, so the line-start is belt to the suffix's braces. It
    stays because it costs nothing and says what the pattern means -- but
    a reader should not believe it is the guard.

    `names` is still taken, and still checked: the regex finds the shape
    and `names` decides whether what it found is a skill this engine
    knows. A two-word skill may be preceded by a name word on the same
    line, so the tail is tried as well.

    Measured against the compendium with no rebuild -- 144 rows, 142
    unchanged, 0 unparsed either way, and the two that move are the two
    `#1169` names:

        p9299   insight -> arcana     card header `Arcana Utility 6`
        p9306   arcana  -> bluff      card header `Bluff Utility 10`

    `chargen.loadout` selects a skill power on this column (`#1162`), so
    both of those were offered to a character trained in the wrong skill
    and never to one trained in the right one. Neither direction raised.
    """
    known = set(names)
    for match in _SKILL_HEADER.finditer((plain or "").lower()):
        got = match.group("skill").strip()
        if got in known:
            return got
        tail = got.split()[-1]
        if tail in known:
            return tail
    return ""


def _theme_powers(
    source: sqlite3.Connection,
    keep: Callable[[power_parser.Power], None],
) -> tuple[int, int]:
    """The powers a theme grants, and the wild talents beside them.

    `cls` is the theme's **alias ref** -- the `x7_642` that
    `_other_names` already mints for every row of the `Theme` table --
    for the reasons `_racial_powers` gives one column over: the theme's
    printed name in a readable column is a leak, and anything spelled
    like a class would be dealt by `chargen.loadout` to every character
    of it. A theme is not a class, and unlike a race it has no table of
    its own here; the alias ref is the one handle the project already
    has for it, so the same theme is the same string in both places.

    Nothing deals a theme, so no character gains a row from this. The
    import exists because the **feats** name these powers: without a ref
    the name reaches the author as prose, which is the thing this
    project may not do.

    Wild talents get a plain `wild talent` instead. They are the one
    group with no owner printed anywhere -- no table, no entry, nothing
    to point at -- and one of the feats here chooses three of them, so
    they need a handle that can be queried as a set.
    """
    themes = {
        (r["Name"] or "").strip(): f"x{_ALIAS_TABLES.index('Theme')}_{r['ID']}"
        for r in source.execute("SELECT ID, Name FROM Theme")
        if (r["Name"] or "").strip()
    }
    # Longest first. Two pairs of themes share the first two words of
    # their names, and 46 cards name a theme whose name contains a
    # shorter theme's -- shortest first would file both under the stub.
    longest = sorted(themes, key=len, reverse=True)
    themed = talents = 0
    rows = source.execute(
        "SELECT * FROM Power WHERE Level <= ? AND Class IN (?, ?) ORDER BY ID",
        (MAX_POWER_LEVEL, _THEME_CLASS, _TALENT_CLASS),
    )
    for row in rows:
        p = power_parser.parse(dict(row), row["Txt"])
        if (row["Class"] or "").strip() == _TALENT_CLASS:
            p.cls = _TALENT
            talents += 1
        else:
            name = _theme_of(row["PlainTxt"], longest)
            p.cls = themes.get(name, _THEME)
            # **The theme's name opens the spec**, the way the race's
            # opens a racial card's -- `<theme> Utility 2` where a class
            # power prints `Fighter Utility 2`. That is the first line
            # an author is shown, so all 499 of them would have handed
            # over a printed name, and `leaks.py --specs` would not have
            # said so: most theme names are two ordinary English words
            # and `identifies` waives those. Swapped here, where the
            # theme is already known by name, rather than by position
            # the way `_racial_labels` has to guess it.
            if name:
                p.spec = sanitise.scrub(p.spec, {name: p.cls})
            themed += 1
        if p.kind not in _POWER_KINDS:
            p.kind = "Theme"
        keep(p)
        # The same second card the racial pass above was losing, for the same
        # reason: `parse_extra` was only ever called by the class pass.
        for extra in power_parser.parse_extra(dict(row), row["Txt"]):
            extra.cls = p.cls
            if extra.kind not in _POWER_KINDS:
                extra.kind = p.kind
            keep(extra)
    return themed, talents


def _theme_of(plain: str, longest: list[str]) -> str:
    """Which theme printed this card, off its own page.

    The `Class` column says only "Theme Power" and `Kind` holds a single
    word of the name, so neither identifies the theme. The card's second
    line does: every one of the 499 opens `<theme> Feature <name>`, and
    matching the whole printed name against the head of that line is
    exact for all of them.
    """
    lines = [ln.strip() for ln in (plain or "").split("\n") if ln.strip()]
    head = lines[1] if len(lines) > 1 else ""
    for name in longest:
        if head.startswith(name):
            return name
    return ""


#: `Perception DC 22: The character notices the false stonework.` 356 of the
#: 631 trap blocks carry one; the rest print none and are unnoticeable in
#: advance by construction.
_TRAP_DC = re.compile(r"Perception\s+DC\s+(\d+)", re.I)
#: `Attack: +4 vs. Reflex`. The bonus is printed as a finished total the way a
#: monster's is, so `world.scaling` takes the level back out of it.
#: The newer layout has the reach between the heading and the bonus. #2248.
_TRAP_ATTACK = re.compile(
    r"(?:Attack:?|;)\s*([+-]\s*\d+)\s*vs\.?\s*(\w+)", re.I)
#: `Hit: ... takes 3d10 damage`. The dice only -- the rest of the Hit line is
#: rules text for somebody to write as code, like a monster's.
_TRAP_DAMAGE = re.compile(r"(\d+d\d+(?:\s*\+\s*\d+)?)\s+damage", re.I)
#: The same dice with the kind the page prints: `1d10 poison damage`. One card
#: misspells one kind, and it is read as what it means. #2005.
_KIND = "acid|cold|fire|force|lightning|lighting|necrotic|poison|psychic|radiant|thunder"
_TRAP_HIT_DAMAGE = re.compile(
    r"(\d+d\d+(?:\s*\+\s*\d+)?)\s+(?:extra\s+|points\s+of\s+)?"
    rf"((?:(?:{_KIND})(?:,\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+|\s+))*)damage",
    re.I)
#: `Hit: 8 fire damage`, as a trap that counts as a minion prints it. #2248.
_TRAP_HIT_FLAT = re.compile(
    rf"Hit\s*:\s*(\d+)\s+((?:(?:{_KIND})(?:,\s*(?:and\s+)?|\s+and\s+|\s+))*)damage", re.I)
#: Where the Hit line stops. Capitals matter: "the effect" is prose.
_TRAP_HIT_END = re.compile(
    r"\bMiss\b|\bEffect\b|Countermeasures|\bAttack\s+\d\b")
#: A Hit line that is a list to roll or choose from has no one number.
_TRAP_HIT_LIST = re.compile(r"Hit:?\s*Roll\b|one of the following", re.I)
#: `Thievery DC 12`, `Arcana check DC 20` -- a skill beside a DC.
#:
#: Built from `engine.skills.SKILLS` rather than from a hand-written list,
#: **longest name first**, which is the ordering `_skill_powers` needs for
#: the same reason: two skill names share a prefix and the shorter would
#: match inside the longer. The skill names are mechanical vocabulary, so
#: they are safe in a column -- the same judgement `power.class` records for
#: a skill power, and `leaks --specs` is the gate on it.
#:
#: `check` is optional because both spellings are printed, and the DC
#: spelling is matched case-insensitively for the handful printing `dc`.
#: Measured: 567 blocks, 1,543 pairs, DCs 5 to 41. #989.
#:
#: **And a parenthetical may stand between the skill and its DC**, which
#: this missed for its whole life: the commonest shape of it is a printed
#: condition on the check, and `\s*` cannot cross the brackets. 66 pairs,
#: every one of them an alternative DC for the *same* skill in the same
#: sentence -- so the block printed two numbers, the easy one and the hard
#: one, and only the easy one was stored. A countermeasure table missing the
#: harder half of a choice is worse than one missing both, because nothing
#: looks absent.
#:
#: Bounded to 60 characters and to one bracket pair, so it widens the gap
#: between a skill and its own DC and cannot bridge a sentence. #955.
def _countermeasure_pattern() -> re.Pattern[str]:
    from combat_engine.engine.skills import SKILLS

    alt = "|".join(re.escape(s) for s in sorted(SKILLS, key=len, reverse=True))
    return re.compile(
        rf"\b({alt})\b\s*(?:check\s*)?(?:\([^)]{{0,60}}\)\s*)?"
        rf"(?:check\s*)?DC\s*(\d+)",
        re.I,
    )


#: `Initiative +6`, off the block's own Initiative field.
#:
#: **A number immediately after the word, and nothing cleverer**, because
#: the same field is also printed as a sentence -- "Initiative A mote acts
#: last in a round", "enters the initiative order directly after the
#: creature that triggered it". A looser pattern reaching into that prose
#: for the first digit it could find would read a count out of "initiative
#: counts 20 and 10" and store 20 as a *modifier*, which is a different
#: quantity and wrong by its whole magnitude.
#:
#: Measured over all 631: 246 match, and spot-reading the 160 mentions this
#: does not match confirms every one is prose rather than a missed number.
#: The sign is optional because a handful print `Initiative 6` flat. #1004.
_TRAP_INIT = re.compile(r"\bInitiative\s*([+-]?\s*\d+)", re.I)


#: Every field the three armour kinds print, anchored on the **line** rather
#: than the word. `Cloth Armor` prints `Type : Cloth` and carries "Armor" in
#: its name, so a substring test calls a base an enchantment. #452.
_ARM_TYPE = re.compile(r"^Type\s*:\s*(.+)$", re.M)
_ARM_BASE = re.compile(r"^Armor\s*:\s*(.+)$", re.M)
_ARM_AC = re.compile(r"^AC Bonus\s*:\s*\+?(-?\d+)", re.M)
_ARM_MIN = re.compile(r"^Minimum Enhancement Value\s*:\s*\+?(\d+)", re.M)
_ARM_CHECK = re.compile(r"^Check\s*:\s*(-?\d+)", re.M)
_ARM_SPEED = re.compile(r"^Speed\s*:\s*(-?\d+)", re.M)
_ARM_WEIGHT = re.compile(r"^Weight\s*:\s*([^\n]+?)\s*(?:Cost\s*:|$)", re.M)
_ARM_COST = re.compile(r"^Cost\s*:\s*([^\n]+)$", re.M)


#: The two printed defence shapes, and the fields every block carries.
#: `Defenses` is **not** line-anchored: the 12 elemental companions print it
#: on the same line as `HP`, and anchoring cost all twelve on the first pass.
#: Speed is `Speed 8`, `Speed land 6 (ice walk)` or `Speed 6 , fly 6`, so the
#: optional word between is not optional in practice. #459.
_AS_REL = re.compile(r"\bDefenses\s+(your [^\n]+)", re.I)
_AS_ABS = re.compile(
    r"\bAC\s+(\d+),\s*Fortitude\s+(\d+),\s*Reflex\s+(\d+),\s*Will\s+(\d+)")
#: Stops at the next labelled clause as well as at a semicolon: 8 blocks
#: print "HP your bloodied value Initiative equal to yours" on one line,
#: and `[^;\n]+` swallowed the initiative.
_AS_HP = re.compile(
    r"\bHP\s+(.+?)(?:;|\s+(?:Initiative|Healing Surges|Defenses|AC|Speed)\b|$)")
_AS_SPEED = re.compile(r"\bSpeed\s+(?:\w+\s+)?(\d+)")
_AS_LINE = re.compile(
    r"^(Tiny|Small|Medium|Large|Huge|Gargantuan)\s+(\w+)", re.M | re.I)


#: Terrain's printed fields. `Perception DC` and a printed level are
#: deliberately absent: **0 of 145 pages carry either**, which is the measured
#: reason this table is not shaped like `trap`. #458.
_TR_EFFECT = re.compile(r"\bEffect\s*:\s*(.+?)(?=\s+(?:Usage|Published)\s*:|$)", re.S | re.I)
_TR_USAGE = re.compile(r"\bUsage\s*:\s*(.+?)(?=\s+Published\b|$)", re.S | re.I)
#: `Single-Use Terrain` / `At-Will Terrain`, the printed heading. #1104.
#: Matches 24 of 24 `terrain power` rows.
_TR_HEAD = re.compile(r"\b(Single-Use|At-Will)\s+Terrain\b", re.I)
#: The action a use costs, from the body. 24 of 24, and 5 are not Standard.
_TR_ACTION = re.compile(
    r"\b(Standard|Move|Minor|Free)\s+Action\b", re.I)
_TR_REQ = re.compile(
    r"\bRequirement\s*:\s*(.+?)(?=\s+(?:Check|Target|Attack|Effect)\s*:|$)",
    re.S | re.I)
_TR_BAND = re.compile(r"\bCheck\s*:\s*(\w+)[^.]*?\((easy|moderate|hard) DC\)", re.I)
_TR_DC = re.compile(r"\bCheck\s*:\s*(\w+)[^.]*?DC\s*(\d+)", re.I)
_TR_ATK_LVL = re.compile(r"\bAttack\s*:\s*Level\s*\+\s*(\d+)\s+vs\.?\s+(\w+)", re.I)
_TR_ATK_FLAT = re.compile(r"\bAttack\s*:\s*\+?(\d+)\s+vs\.?\s+(\w+)", re.I)
#: The damage a region deals, **anchored to the word it is about**. #1096.
#:
#: The old pattern was `(\d+d\d+)` searched over the whole of `spec`, so it
#: stored whatever dice came first. Measured over the 14 rows that had a
#: value: **5 were damage and 9 were not** -- six slide distances, a push
#: distance, and a creature's extra hit points.
#:
#: Two amounts, because the page prints two shapes and the commoner one is
#: not dice at all: `1d6 poison damage per tier` and `5 lightning damage per
#: tier`. A type word may sit between the amount and `damage`, and may be
#: two words joined by `and` -- "1d8 cold and fire damage per tier".
#:
#: `extra` and `ongoing` are allowed between the amount and the type
#: because the page writes both and neither changes what the number is.
#: **The amount may carry a `+ N`, which is `#1128`.** This was
#: `(\d+d\d+|\d+)`, which cannot span the `+ 3` in `1d10 + 3 damage` -- so
#: the match at `1d10` failed, `search` found the later `3 damage`, and the
#: column stored the **flat bonus with the dice dropped**. Five rows:
#: `1d10 + 3` read as `3`, `2d8 + 4` as `4`, `1d6 + 4` as `4`.
#:
#: `+ one-half level` is deliberately NOT matched. Five more rows print it,
#: and it is a *derived* number -- half the user's level -- which this
#: column has no shape for. Storing `2d10` alone would be a quieter version
#: of the same bug, so they keep storing nothing and `#1128` carries the
#: question of what the column should hold for them.
_TR_DAMAGE = re.compile(
    r"\b(\d+d\d+(?:\s*\+\s*\d+)?|\d+)\s+(?:extra\s+|ongoing\s+)*"
    r"((?:\w+(?:\s+and\s+\w+)?)\s+)?damage"
    r"(?P<tier>\s+per\s+tier)?",
    re.I)

#: The `Hit:` clause of a printed card, up to the next labelled clause.
#:
#: **Searched before the rest of the spec, which is the other half of
#: `#1128`.** A card whose *second* route to setting the feature off prints
#: "deal 10 damage to a square of it to breach it (all defenses 10)" has
#: that sentence **before** its `Hit:` line -- so a plain search over the
#: whole spec stored a **breach threshold** as the power's damage. One row
#: did exactly that, with `10` where the card deals `1d8 + 4 poison`, and
#: its `damage_type` was empty because the breach phrase names no type.
_TR_HIT_CLAUSE = re.compile(
    r"Hit:\s*(.*?)(?=\b(?:Miss|Effect|Target|Attack|Special)\b:|$)",
    re.I | re.S)

#: Words that look like a damage type and are not one. Anything else before
#: `damage` is taken as the printed type, so this list is what keeps
#: ordinary English out of the column.
_TR_NOT_A_TYPE = frozenset({
    "of", "the", "a", "an", "and", "or", "that", "this", "its", "their",
    "more", "less", "additional", "extra", "ongoing", "half", "full",
    "points", "point", "damage", "takes", "take", "deals", "deal", "in",
    "to", "from", "on", "per", "tier", "no", "any", "all", "same",
})


def _terrain(source: sqlite3.Connection, out: sqlite3.Connection,
             names: dict[str, dict[str, str]]) -> int:
    """Terrain features, which `content/terrain.py` invents numbers for. #458.

    **Measured first, and the issue's premise did not hold.** It proposed the
    trap table's columns -- `perception_dc`, `role`, `level` -- and **0 of
    145 pages print any of the three**. 121 of them print `Effect:` and
    `Usage:` and no numbers at all; the mechanics live in the 24 Terrain
    Powers, which print an action, a check and usually an attack.

    The attack is relative on 12 of those 24 -- "Attack: Level + 3 vs
    Fortitude", where the level is the *user's* -- so `attack_level` holds
    the offset and `attack_flat` the 7 that print a number. Storing one as
    the other would be wrong by a level either way.
    """
    written = 0
    for tid, name, kind, plain in source.execute(
        "SELECT ID, Name, type, PlainTxt FROM Terrain ORDER BY ID"
    ):
        flat = " ".join((plain or "").split())
        for _ in range(3):
            if name and flat.startswith(name):
                flat = flat[len(name):].lstrip()
        spec = re.split(r"\s*Published in\b", flat)[0].strip()
        if len(spec) < 20:
            continue
        ref = f"x2_{tid}"
        band, dc = _TR_BAND.search(spec), _TR_DC.search(spec)
        lvl, flat_atk = _TR_ATK_LVL.search(spec), _TR_ATK_FLAT.search(spec)
        eff, use, req = (_TR_EFFECT.search(spec), _TR_USAGE.search(spec),
                         _TR_REQ.search(spec))
        head, cost = _TR_HEAD.search(spec), _TR_ACTION.search(spec)
        is_power = (kind or "").strip().lower() == "terrain power"
        # **`effect` first, then `spec`, and never anywhere else.** #1096.
        # The mechanics live in the `Effect:` line; `spec` is the whole page
        # including the flavour paragraph, and reading the flavour is how
        # "slides 1d4 squares in a random direction" became a damage figure
        # on six rows. Falling back to `spec` keeps the rows whose damage is
        # stated outside an `Effect:` line.
        effect_txt = eff.group(1).strip() if eff else ""
        # **The `Hit:` clause first.** See `_TR_HIT_CLAUSE`: a breach
        # threshold printed earlier in the spec was being stored as the
        # power's damage. `#1128`.
        hit = _TR_HIT_CLAUSE.search(spec)
        dmg = (
            (_TR_DAMAGE.search(hit.group(1)) if hit else None)
            or _TR_DAMAGE.search(effect_txt)
            or _TR_DAMAGE.search(spec)
        )
        dmg_type = ""
        if dmg and dmg.group(2):
            words = [w for w in dmg.group(2).lower().split()
                     if w not in _TR_NOT_A_TYPE]
            dmg_type = " and ".join(words)
        out.execute(
            # **Named, not positional**, for the reason the `trap` insert
            # below records: `hp` and `hp_each` went in beside `disable_dc`
            # and the positional `?` list then wrote `dialect` into `hp`.
            # #1096 adds two columns and names every one.
            "INSERT OR REPLACE INTO terrain "
            "(ref, id, kind, effect, usage, requirement, check_skill, "
            " check_band, check_dc, attack_level, attack_flat, defence, "
            " damage, spec, damage_tier, damage_type, uses, action) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ref,
                tid,
                (kind or "").strip().lower(),
                (eff.group(1).strip() if eff else ""),
                (use.group(1).strip() if use else ""),
                (req.group(1).strip() if req else ""),
                (_grp(band or dc, 1).strip().lower()),
                (band.group(2).lower() if band else ""),
                int(dc.group(2)) if dc else None,
                int(lvl.group(1)) if lvl else None,
                int(flat_atk.group(1)) if flat_atk and not lvl else None,
                (_grp(lvl or flat_atk, 2).strip().lower()),
                # `1d10+3`, not `1d10 + 3`: a reader splitting on
                # whitespace must not be handed three tokens. `#1128`.
                (dmg.group(1).replace(" ", "") if dmg else ""),
                sanitise.scrub(spec, {name: ref}),
                int(bool(dmg and dmg.group("tier"))),
                dmg_type,
                # **1 for single-use, 0 for at-will**, which is the
                # `Zone.power_uses` convention: 0 is no limit. None where
                # the heading says neither, so a reader can tell "not
                # stated" from "unlimited". #1104.
                # **Both scoped to `terrain power`, which is a correction
                # found by the rebuild diff.** The heading pattern only
                # matches a power, so `uses` was already NULL on the 121
                # regions -- but the action pattern matched prose on **18
                # fantastic-terrain rows**, where a `Minor Action` is
                # something a creature does *with* the region and not the
                # cost of using the feature.
                #
                # A column that means one thing on 24 rows and another on
                # 18 is exactly the fault this issue is about: `usage` is
                # unusable because it holds placement advice on these very
                # rows. Writing `action` the same way would have reproduced
                # it one column along.
                (1 if is_power and head
                 and head.group(1).lower() == "single-use"
                 else 0 if is_power and head else None),
                (cost.group(1).lower() if is_power and cost else ""),
            ),
        )
        names.setdefault(ref, {})
        names[ref] = {**names[ref], "name": name, "rules_text": spec}
        written += 1
    return written


def _associates(source: sqlite3.Connection, out: sqlite3.Connection,
                names: dict[str, dict[str, str]]) -> int:
    """Every summon, mount and companion block. #459.

    Read for `ID, Name` only until now, which is why `c.summon(ref)` is
    written and 67 rows pass it improvised refs.

    **The defences are the whole shape of this table.** 79 of 88 print them
    relative to the summoner -- "your defenses + 2" -- and 9 print numbers.
    A relative block has no AC to store, so `ac` and its three siblings are
    NULL and `defences` carries the printed expression. Deriving a number
    would be inventing the summoner.

    `hp` is text for the same reason: almost every block prints "your
    bloodied value".
    """
    written = 0
    for aid, name, kind, plain in source.execute(
        "SELECT ID, Name, Type, PlainTxt FROM Associate ORDER BY ID"
    ):
        f = "\n".join(x.strip() for x in (plain or "").splitlines() if x.strip())
        spec = re.split(r"\s*Published in\b", " ".join(f.split()))[0].strip()
        for _ in range(3):
            if name and spec.startswith(name):
                spec = spec[len(name):].lstrip()
        if len(spec) < 20:
            continue
        rel, absolute = _AS_REL.search(f), _AS_ABS.search(f)
        hp, speed = _AS_HP.search(f), _AS_SPEED.search(f)
        line = _AS_LINE.search(f)
        ref = f"x10_{aid}"
        out.execute(
            "INSERT OR REPLACE INTO associate VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ref,
                aid,
                (kind or "").strip().lower(),
                (line.group(1).lower() if line else ""),
                (line.group(2).lower() if line else ""),
                (hp.group(1).strip() if hp else ""),
                (rel.group(1).strip() if rel and not absolute else ""),
                int(absolute.group(1)) if absolute else None,
                int(absolute.group(2)) if absolute else None,
                int(absolute.group(3)) if absolute else None,
                int(absolute.group(4)) if absolute else None,
                int(speed.group(1)) if speed else None,
                sanitise.scrub(spec, {name: ref}),
            ),
        )
        names.setdefault(ref, {})
        names[ref] = {**names[ref], "name": name, "rules_text": spec}
        written += 1
    return written


def _armour(source: sqlite3.Connection, out: sqlite3.Connection,
            names: dict[str, dict[str, str]]) -> int:
    """Armour and shields, which nothing read. #452.

    `Armor` is an `Item` *category* and carries everything `weapon` carries.
    `#346` was blocked on "there is no armour table" -- true of `game.db`,
    false of the compendium.

    **The kind is one printed line**, measured across all 408 before this was
    written: 15 print `Type:` alone (a base), 80 print `Type:` **and** a
    minimum enhancement (a material), 309 print `Armor:` naming the base they
    go on (an enchantment), and 4 print neither.

    **No `slug`.** `weapon` has one because a weapon's name is mechanics and
    none of them is in `names.json`; every one of these 408 is, since the 309
    enchantments are magic item names. That is `racial_trait.slug`'s case and
    #433's answer was to drop the column, not exempt it. `type` is the
    matching key -- "cloth", "plate", or an enchantment's printed restriction
    "scale or plate" -- and both it and `base` are gated by
    `leaks.VOCABULARY_COLUMNS`.

    **NULL where the page prints nothing.** 310 rows print no AC bonus, 354
    no check penalty, 355 no speed penalty -- and **0 is a real armour check
    penalty**, so a default would say "no penalty" about rows that simply do
    not say. The same call `trap.perception_dc` documents.
    """
    written = 0
    for row in source.execute(
        "SELECT ID, Name, Level, Enhancement, PlainTxt FROM Item"
        " WHERE Category = 'Armor' ORDER BY ID"
    ):
        aid, name, level, enh, plain = row
        f = "\n".join(x.strip() for x in (plain or "").splitlines() if x.strip())
        kind_type = _ARM_TYPE.search(f)
        kind_base = _ARM_BASE.search(f)
        minimum = _ARM_MIN.search(f)
        if kind_type and minimum:
            kind = "material"
        elif kind_type:
            kind = "base"
        elif kind_base:
            kind = "enchantment"
        elif _ARM_AC.search(f):
            # **The four that print neither are barding** -- armour for a
            # mount, which carries an AC bonus and a check penalty and no
            # `Type:` line because no character wears it. Named from the
            # structure (an AC bonus with neither a type nor a base) rather
            # than from the prose, and named rather than left blank because
            # `#459`'s mounts will want them.
            kind = "mount"
        else:
            kind = ""
        def num(pat: re.Pattern[str], text: str = f) -> int | None:
            m = pat.search(text)
            return int(m.group(1)) if m else None
        weight = _ARM_WEIGHT.search(f)
        cost = _ARM_COST.search(f)
        out.execute(
            "INSERT OR REPLACE INTO armour VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"a{aid}",
                aid,
                kind,
                (kind_type.group(1).strip().lower() if kind_type else ""),
                (kind_base.group(1).strip().lower() if kind_base else ""),
                num(_ARM_AC),
                num(_ARM_CHECK),
                num(_ARM_SPEED),
                num(_ARM_MIN),
                (weight.group(1).strip() if weight else ""),
                (cost.group(1).strip() if cost else ""),
                int(m.group()) if (m := re.search(r"\d+", str(level or ""))) else None,
                int(m2.group()) if (m2 := re.search(r"\d+", str(enh or ""))) else None,
            ),
        )
        names.setdefault(f"a{aid}", {})
        names[f"a{aid}"] = {**names[f"a{aid}"], "name": name}
        written += 1
    return written


#: A field line under a use, with the optional space before the colon the
#: pages actually print. Diplomacy writes `Action :` and Acrobatics writes
#: `Action:`; a pattern for one silently drops the other's field and reports
#: the use as having none. Same shape as the two apostrophes
#: `_cross_reference_rest` already handles.
_SKILL_FIELD = re.compile(
    r"^(Action|DC|Success|Failure|Special|Target|Check)\s*:\s*(.*)$"
)

#: A named use: the page sets these as an all-capitals sub-heading. The
#: skill's own title line is all-capitals too (`ACROBATICS (DEXTERITY)`) and
#: is told apart by its parenthesised ability rather than by position.
_SKILL_USE = re.compile(r"^[A-Z][A-Z' /-]{2,40}$")


#: A printed sample task, which ends in its band: `... (moderate DC)`.
#: The three words are exactly `combat_engine.dc.BANDS`, checked rather
#: than assumed -- `rules.py` asserts the set the pages use is the set the
#: table holds, so a fourth band appearing in print cannot be imported as
#: something `dc()` would refuse.
_SKILL_TASK = re.compile(
    r"^(.*?)\s*\((easy|moderate|hard)\s+DC\)\s*$", re.I
)


def _skill_tasks(source: sqlite3.Connection, out: sqlite3.Connection) -> int:
    """The printed sample tasks for each skill, with their bands. #1002

    The half of `#1002` that is directly usable: a band is a key into
    `rules_dc`, so `dc(level, band)` prices one of these without anybody
    deciding anything. A use's printed `DC` is prose -- "See the table",
    "The Dungeon Master sets the DC" -- and resolving it here would be the
    ETL answering a rules question.

    **And it is the pass that reaches all seventeen.** `_skill_uses` gets
    sixteen: History prints no all-capitals sub-heading *and* no
    `Action:`/`DC:` labels, only four banded sentences. That is a third
    page shape, found because the check is per skill -- 48 use-rows across
    16 skills is a plausible total with one skill empty.
    """
    from combat_engine.engine.skills import SKILLS

    written = 0
    for name, plain in source.execute(
        "SELECT Name, PlainTxt FROM Skill ORDER BY Name"
    ):
        key = (name or "").strip().lower()
        if key not in SKILLS:
            continue
        ord_ = 0
        for raw in (plain or "").splitlines():
            m = _SKILL_TASK.match(raw.strip())
            if m is None:
                continue
            task = " ".join(m.group(1).split())
            if len(task) < 8:
                continue
            out.execute(
                "INSERT OR REPLACE INTO skill_task VALUES (?,?,?,?)",
                (key, ord_, m.group(2).lower(), task),
            )
            ord_ += 1
            written += 1
    return written


def _skill_uses(source: sqlite3.Connection, out: sqlite3.Connection) -> int:
    """What each skill can be used to do, with its printed DC and task. #1002

    `#455` ruled the compendium's seventeen-row `Skill` **list** is not an
    ingestion, because `engine.skills.SKILLS` hardcodes it. That holds. What
    it did not look at is the body: `PlainTxt` carries the per-skill usage
    prose broken into named uses, each with a sample DC and a sample task,
    which is the content every skill-challenge judgement currently invents.

    ## Two shapes, and the second is why this cannot count a total

    A skill prints **either** named uses as all-capitals sub-headings, each
    followed by its fields -- or, for six of the seventeen, **no sub-heading
    at all**, because it has a single use and the fields sit directly under
    the general prose. Measured: 42 named uses across 17 skills, with
    Diplomacy, History, Insight, Intimidate, Streetwise and Bluff at zero
    named ones.

    So a parser keyed on headings gets 11 of 17 and reports a plausible
    total. The implicit case is stored with an empty `use`, and `rules.py`
    asserts **per skill** that each of the seventeen has at least one row --
    a sum would have hidden exactly this.

    Nothing is derived. A field the page does not print is `NULL`, which is
    the component rule; a `DC` reading "See the table" is stored as that
    text rather than resolved, because the table it means is `rules_dc`'s
    and pointing at it here would be this file deciding a rules question.
    """
    from combat_engine.engine.skills import SKILLS

    written = 0
    for name, plain in source.execute(
        "SELECT Name, PlainTxt FROM Skill ORDER BY Name"
    ):
        key = (name or "").strip().lower()
        # Only the seventeen the engine knows. A compendium row the engine
        # does not name is a disagreement to report, not a row to import --
        # `rules.py` is where that is said.
        if key not in SKILLS:
            continue
        uses: list[tuple[str, dict[str, str]]] = []
        current: dict[str, str] | None = None
        for raw in (plain or "").splitlines():
            line = raw.strip()
            if not line:
                continue
            if _SKILL_USE.match(line):
                # The title line, which is the only all-capitals line
                # carrying its ability in brackets.
                if "(" in line:
                    continue
                current = {}
                uses.append((line.lower(), current))
                continue
            if (m := _SKILL_FIELD.match(line)) is not None:
                if current is None:
                    # **The implicit single use.** Six skills print their
                    # fields with no heading above them, so the fields
                    # arrive before any use has been opened.
                    current = {}
                    uses.append(("", current))
                current.setdefault(m.group(1).lower(), m.group(2).strip())
        # **A heading with no fields under it is not a use.** Athletics
        # prints `SWIM` twice: once as a capability with `Action:`, `DC:`
        # and three `Failure by ...:` lines, and once as the heading of the
        # **Swim DC table** (`Calm 10 / Rough 15 / Stormy 20`). It also
        # prints `IMPROVISING WITH ATHLETICS`, which heads the banded
        # sample tasks `skill_task` collects.
        #
        # Caught by the row count disagreeing with the parse count -- 48
        # parsed, 47 stored -- because the key was `(skill, use)` and the
        # second `SWIM` silently replaced the first. That is a real use
        # lost to a duplicate heading, and the sort of thing a count-only
        # report cannot show. The key is `(skill, ord)` now, as
        # `skill_task`'s is, so nothing can collapse; this filter is what
        # stops the non-uses arriving in the first place.
        uses = [(use, fields) for use, fields in uses if fields]
        for ord_, (use, fields) in enumerate(uses):
            out.execute(
                "INSERT OR REPLACE INTO skill_use VALUES (?,?,?,?,?,?,?,?)",
                (key, use, ord_, fields.get("action"), fields.get("dc"),
                 fields.get("success"), fields.get("failure"),
                 fields.get("special") or fields.get("target")
                 or fields.get("check")),
            )
            written += 1
    return written


def _poisons(source: sqlite3.Connection, out: sqlite3.Connection,
             names: dict[str, dict[str, str]]) -> int:
    """Every poison block, which had no table at all.

    The same split `_traps` makes: the printed numbers that are worth a
    column, and the rest kept as a sanitised block. Here that is only the
    level and the cost -- a poison's attack is a whole line rather than a
    bonus and a defence, so parsing it into pieces would be guessing at a
    grammar `monster_power` already handles as text.

    Nothing is derived. A row whose level cannot be read is `NULL`, which is
    the component rule and the same call `trap.perception_dc` documents.
    """
    written = 0
    for pid, name, level, cost, plain in source.execute(
        "SELECT ID, Name, Level, Cost, PlainTxt FROM Poison ORDER BY ID"
    ):
        spec = " ".join((plain or "").split())
        # The page opens by repeating its own name, as a trap's does.
        for _ in range(3):
            if name and spec.startswith(name):
                spec = spec[len(name):].lstrip()
        spec = re.split(r"\s*Published in\b", spec)[0].strip()
        if len(spec) < 20:
            continue
        # **`x4_`, not a new prefix, and this nearly went wrong.**
        # `_ALIAS_TABLES` already holds "Poison" at index 4, so every one of
        # these 19 rows is *already* in the name index as `x4_<id>` -- the
        # count matches exactly. Minting an `x11_` here would have given one
        # card two refs, which is the duplicate-namespace fault this repo has
        # paid for before, and `leaks` would not have caught it because both
        # halves would have been clean.
        ref = f"x4_{pid}"
        out.execute(
            "INSERT OR REPLACE INTO poison VALUES (?,?,?,?,?)",
            (
                ref,
                pid,
                int(m.group()) if (m := re.search(r"\d+", str(level or ""))) else None,
                # **Coerced, because `Cost` is an integer here.** It is a
                # string on other tables and an int on this one, so the
                # usual `(x or "").strip()` raised and took the whole build
                # down with it -- and a failed build leaves no database at
                # all, since `build` deletes its output before writing.
                (str(cost).strip() or None) if cost is not None else None,
                sanitise.scrub(spec, {name: ref}),
            ),
        )
        # `spec` here is the text *before* the scrub, which is the printed
        # rules. One extraction, two destinations -- `_traps`' arrangement.
        #
        # **Merged, never assigned.** The alias pass has already put a
        # `name` on this ref, and `names[ref] = {...}` would drop it for
        # whichever pass happened to run second -- a name silently lost from
        # the only file allowed to hold one.
        names.setdefault(ref, {})["rules_text"] = spec
        names[ref].setdefault("name", name)
        written += 1
    return written


#: The words `background.kind` may hold. An **allow-list**, for the reason
#: `item.slot`'s is one: the printed Type column's tail is fourteen product
#: names -- twelve noble houses, a named artefact's legacy, a setting
#: supplement -- and echoing the column would file every one of them in a
#: column a brief prints. A value not here is NULL, which reads as "the page
#: says nothing this column can hold" and is checkable; a deny list would
#: have had to name the fourteen.
#:
#: Twelve words, covering **652 of the 817** rows. The other 165 are NULL:
#: 121 whose printed Type is whitespace, and 44 carrying one of the fourteen
#: product names. Both are "the page says nothing this column can hold"
#: rather than a failure of this list, and the two counts are given so a
#: reader can tell them apart.
_BACKGROUND_KINDS = frozenset({
    "Racial", "Campaign", "Geography", "Occupation", "Society", "Birth",
    "Divine", "Adventurers", "Origin", "Adulthood", "Regional",
    "Psychology",
})


#: The five printed alignments, which is a closed set and measured as one:
#: 37 unaligned, 31 good, 31 evil, 21 chaotic evil, 14 lawful good across
#: all 134 deity rows. Allow-listed rather than passed through, so a later
#: printing that puts something else in the column stores NULL instead of
#: whatever it says. #454.
_ALIGNMENTS = frozenset({
    "unaligned", "good", "evil", "chaotic evil", "lawful good",
})

#: The printed `Domain: X, Y` line. Capitalised words only, because the
#: sentence after it is prose and an unanchored comma list would swallow
#: it.
_DOMAIN_LINE = re.compile(
    r"\bDomains?\s*:?\s*([A-Z][A-Za-z]*(?:\s*,\s*[A-Z][A-Za-z]*)*)"
)


def _rituals(source: sqlite3.Connection, out: sqlite3.Connection,
             names: dict[str, dict[str, str]]) -> tuple[int, int]:
    """Every ritual, which had no table at all. #453.

    **`x0_`, not a new prefix.** `_ALIAS_TABLES` holds "Ritual" at index 0,
    so all 360 are already in the name index as `x0_<id>`.

    **The skills are plural and the issue assumed they were not.** Its
    analysis says `KeySkill` *"is the engine's own skill vocabulary"* --
    true for 256 of 360. 89 pages print two and 10 print three, as
    alternatives ("Arcana **or** Nature **or** Religion"), and 5 print
    none. Measured after splitting on `or`: **0 of 360** carry a word
    outside `engine.skills.SKILLS`, so the filter below drops nothing it
    should keep. Same shape and same reason as `disease.check_skills`.

    Nothing is derived. `component` keeps the printed string, because one
    page says "See below" where another gives a cost in words; `price` is
    the market price and is an integer in all 360 rows, which is the one
    place the issue's own analysis had the two columns the wrong way round.
    """
    from combat_engine.engine.skills import SKILLS

    written = plural = 0
    for rid, name, level, component, price, skill, plain in source.execute(
        "SELECT ID, Name, Level, Component, Price, KeySkill, PlainTxt "
        "FROM Ritual ORDER BY ID"
    ):
        ref = f"x0_{rid}"
        prose = " ".join((plain or "").split())
        for _ in range(3):
            if name and prose.startswith(name):
                prose = prose[len(name):].lstrip()
        prose = re.split(r"\s*Published in\b", prose)[0].strip()
        wanted = [
            part for part in (
                piece.strip().lower()
                for piece in re.split(r"\bor\b|,", (skill or "").lower())
            )
            if part in SKILLS
        ]
        try:
            band = int(str(level).strip())
        except (TypeError, ValueError):
            band = None
        out.execute(
            "INSERT OR REPLACE INTO ritual VALUES (?,?,?,?,?,?)",
            (
                ref, rid, band,
                str(component or "").strip() or None,
                price if isinstance(price, int) else None,
                ",".join(dict.fromkeys(wanted)) or None,
            ),
        )
        # **Both lines.** See `_deities` for what omitting the second one
        # cost: `_other_names` runs after this and will not fill a name
        # onto a key that already exists.
        names.setdefault(ref, {})["name"] = name
        if prose:
            names[ref]["rules_text"] = prose
        written += 1
        if len(wanted) > 1:
            plural += 1
    return written, plural


def _deities(source: sqlite3.Connection, out: sqlite3.Connection,
             names: dict[str, dict[str, str]]) -> tuple[int, int]:
    """Every deity, which had no table at all. #454.

    **`x1_`, not a new prefix.** `_ALIAS_TABLES` holds "Deity" at index 1,
    so all 134 are already in the name index as `x1_<id>` -- minting a new
    prefix would give one page two refs, which is the duplicate-namespace
    fault `_poisons` records paying for.

    **Why this is worth a table rather than staying an alias.** 196 feats
    carry a `must worship` prerequisite and `chargen.meets` answers every
    `term` atom False, so all 196 are unreachable. That is the single
    largest kind of prerequisite term in the corpus -- more than the next
    three kinds together -- and it was filed as a flavour import that
    "18 spec rows" wanted.

    **The domains are parsed and the alignment is read.** Half the
    prerequisites ask about a domain rather than a deity: 47 of the 90
    terms name a deity, 43 read *"must worship a deity of the X domain"*.
    So a deity ref alone cannot answer them and the domain list has to come
    with it.

    Nothing is derived and nothing is guessed. A deity whose page prints no
    domain line gets `[]` -- 56 of the 134, none of which contain the word
    "domain" at all -- rather than a domain inferred from its alignment or
    its text.
    """
    import json as _json

    written = carried = 0
    for did, name, alignment, plain in source.execute(
        "SELECT ID, Name, Alignment, PlainTxt FROM Deity ORDER BY ID"
    ):
        ref = f"x1_{did}"
        prose = " ".join((plain or "").split())
        # The page opens by repeating its own name, as a background's does.
        for _ in range(3):
            if name and prose.startswith(name):
                prose = prose[len(name):].lstrip()
        prose = re.split(r"\s*Published in\b", prose)[0].strip()
        found = _DOMAIN_LINE.search(plain or "")
        domains = sorted({
            part.strip().lower()
            for part in (found.group(1).split(",") if found else [])
            if part.strip()
        })
        word = (alignment or "").strip().lower()
        out.execute(
            "INSERT OR REPLACE INTO deity VALUES (?,?,?,?)",
            (ref, did, word if word in _ALIGNMENTS else None,
             _json.dumps(domains)),
        )
        # **Both lines, and the second is the one I left out.** `_poisons`
        # does the same two and its comment says why: `_other_names` is the
        # fallback for a table with no importer and it runs **after** this,
        # with `names.setdefault(ref, {"name": name})` -- so a key this
        # function creates first is seen as present and never gets a name.
        #
        # Without a name the scrub has nothing to substitute, so every spec
        # that mentions a deity keeps the **printed name**. Measured on the
        # first rebuild: `x2_151` and `rt:r26-t2` both went from carrying
        # `x1_10` to carrying the name in full, and 10 tables moved.
        #
        # Worse, `leaks.py --specs` went **blind at the same time** -- a
        # name absent from the index is a name it cannot look for -- so its
        # headline read *"no printed names in any spec"* while two were
        # there. The only signal was two baseline entries reporting
        # themselves no longer hit, which is the
        # waiver-stopped-firing shape this repo already has a rule about.
        names.setdefault(ref, {})["name"] = name
        if prose:
            names[ref]["rules_text"] = prose
        written += 1
        if domains:
            carried += 1
    return written, carried


def _backgrounds(source: sqlite3.Connection, out: sqlite3.Connection,
                 names: dict[str, dict[str, str]]) -> int:
    """Every background, which had no table at all. #456.

    Camille's ruling is quoted on the schema and decides the columns:
    imported, consumed in skill challenges where it gives a skill bonus,
    incorporated into chargen, drawn at random for a party NPC from the
    valid options, and read by the story engine when talking to one.

    **`x6_`, not a new prefix.** `_ALIAS_TABLES` holds "Background" at
    index 6, so all 817 of these are *already* in the name index as
    `x6_<id>`. Minting a new prefix would give one page two refs, which is
    the duplicate-namespace fault `_poisons` records paying for.

    **Nothing is derived and nothing is guessed.** A `Type` or `Campaign`
    the page leaves blank is NULL; a `Skills` entry that is a sentence
    rather than a skill is not stored as a skill. The skill filter is
    `engine.skills.SKILLS` -- the engine's own seventeen -- rather than a
    list written here, so the column cannot hold a name no reader knows.
    """
    from combat_engine.engine.skills import SKILLS

    written = 0
    for bid, name, kind, campaign, skills, plain in source.execute(
        "SELECT ID, Name, Type, Campaign, Skills, PlainTxt "
        "FROM Background ORDER BY ID"
    ):
        # **`prose`, not `spec`, and the name is the point.** There is no
        # `spec` column on this table -- see the schema -- so this text has
        # exactly one destination, `localization/`.
        prose = " ".join((plain or "").split())
        # The page opens by repeating its own name, as a poison's does.
        for _ in range(3):
            if name and prose.startswith(name):
                prose = prose[len(name):].lstrip()
        prose = re.split(r"\s*Published in\b", prose)[0].strip()
        ref = f"x6_{bid}"
        # **Matched against the engine's own seventeen, lower-cased, and
        # a non-match is dropped from this column rather than stored.**
        # 7 rows print a sentence here -- a choice the character makes --
        # and the sentence survives in the prose below.
        named = [
            part.strip() for part in (skills or "").split(",")
            if part.strip().lower() in SKILLS
        ]
        out.execute(
            "INSERT OR REPLACE INTO background VALUES (?,?,?,?,?,NULL)",
            (
                ref,
                bid,
                # Allow-listed, never echoed -- see `_BACKGROUND_KINDS`.
                word if (word := (kind or "").strip()) in _BACKGROUND_KINDS
                else None,
                # **A flag, not the setting's name.** "General" is the only
                # value of that column that is not a product name.
                1 if (campaign or "").strip() == "General" else 0,
                json.dumps([s.lower() for s in named]),
            ),
        )
        # **One extraction, ONE destination**, which is where this differs
        # from `_poisons`: a poison's text is mechanical and goes to both,
        # a background's is flavour and goes only here. Merged rather than
        # assigned, for `_poisons`' reason: the alias pass has already put
        # a `name` on this ref and an assignment would drop it.
        if prose:
            names.setdefault(ref, {})["rules_text"] = prose
            names[ref].setdefault("name", name)
        written += 1
    return written


def _page_lines(name: str | None, plain: str | None) -> str:
    """A page's text with its lines kept, less its title and its publication line."""
    lines = [" ".join(line.split()) for line in (plain or "").splitlines()]
    lines = [line for line in lines if line]
    while lines and lines[0] == " ".join((name or "").split()):
        lines.pop(0)
    return re.split(r"\n?Published in\b", "\n".join(lines))[0].strip()


#: Who may take the theme. Looked for above the first feature or card only, since a
#: card can print a prerequisite of its own.
_THEME_NEEDS = re.compile(r"(?m)^Prerequisite ?: ?(.+)$")
_THEME_OPENS = re.compile(r"(?m)^(?:.*\(1st level\) ?:|(?:At-Will|Encounter|Daily)\b)")


def _theme_needs(text: str) -> str:
    found = _THEME_NEEDS.search(_THEME_OPENS.split(text, maxsplit=1)[0])
    return found[1].strip() if found else ""


def _theme_feature(name: str, text: str, at: str) -> str:
    """The feature a theme's page prints for a level, `"1st"`, or `""`.

    It may run over lines. Asked by level and not by label: one page has two of its
    labels swapped, and one leaves the theme's name out of a label.
    """
    found = re.search(
        rf"(?ms)^[^\n]*Features? \({at} level\) ?: ?(.+?)"
        rf"(?=^{re.escape(name)} (?:Starting|Level|Utility|Attack|Feature)\b"
        r"|^[^\n]*Features? \(\d+\w\w level\) ?:|\Z)", text)
    return found[1].strip() if found else ""


#: A feature that is a card and nothing else. The card has a ref and a text already.
_GIVES_A_CARD = re.compile(r"(?:You g|G)ain the [^.]+ power\.?")


#: Cards that `content/` made out of a feature's prose: the row, what follows the
#: theme's name in its name, and the pages its text is cut from. Where the page
#: names the card itself, `name` finds it.
_THEME_CARDS: tuple[tuple[str, str, str, tuple[int, ...], str], ...] = (
    # On the item the theme gives, and not on the theme's page. #2119.
    ("x7_867f5", "level 5 feature", "Item", (1509,), r"(?P<text>You gain a second blessing.+)"),
    ("x7_867f10", "level 10 feature", "Item", (1509,), r"(?P<text>You gain a second blessing.+)"),
    ("x7_876f0a", "", "Theme", (876,), r"(?m)^(?P<name>[^:\n]+): (?P<text>.*\bteleport\b.*)$"),
    ("x7_876f0b", "", "Theme", (876,), r"(?m)^(?P<name>[^:\n]+): (?P<text>.*\breroll\b.*)$"),
    ("x7_876f0c", "", "Theme", (876,), r"(?m)^(?P<name>[^:\n]+): (?P<text>.*\binvisible\b.*)$"),
    ("x7_915f0a", "companion attack", "Associate", (53, 54, 55, 56),
     r"(?m)^Attack ?:.*\nHit ?:.*$"),
    ("x7_915f0b", "companion recall", "Theme", (915,), r"(?m)^Minor Action: ?(?P<text>.+)$"),
    ("x7_915f0c", "companion aura", "Associate", (53,), r"(?m)(?<=Aura 1\n).+$"),
    ("x7_999f0b", "familiar action", "Companion", (113,),
     r"Minor Action \(At-Will\): ?(?P<text>.+)"),
    ("x7_917f5a", "", "Theme", (917,),
     r"(?m)^(?P<name>[^:\n]+)\n(?P<text>.*\bcover or concealment\b.*)$"),
    ("x7_917f5b", "", "Theme", (917,),
     r"(?m)^(?P<name>[^:\n]+)\n(?P<text>.*\benemy flanking you\b.*)$"),
    ("x7_917f10a", "", "Theme", (917,),
     r"(?m)^(?P<name>[^:\n]+)\n(?P<text>.*\bfly speed\b.*)$"),
    ("x7_917f10b", "", "Theme", (917,),
     r"(?m)^(?P<name>[^:\n]+)\n(?P<text>.*\bdeath saving throw\b.*)$"),
    ("x7_940f10a", "level 10 feature: second wind", "Theme", (940,),
     r"(?P<text>You can use the Diplomacy.+)"),
    ("x7_940f10b", "level 10 feature: saving throw", "Theme", (940,),
     r"(?P<text>You can use the Diplomacy.+)"),
    ("x7_941f10a", "level 10 feature: feint", "Theme", (941,),
     r"(?P<text>You can use a minor action in place.+)"),
    ("x7_941f10b", "level 10 feature: diversion", "Theme", (941,),
     r"(?P<text>You can use a minor action in place.+)"),
    ("x7_1000f10a", "level 10 feature: feint", "Theme", (1000,),
     r"(?P<text>You can use the Bluff skill to feint[^.]+\.)"),
)


def _theme_starts(source: sqlite3.Connection, out: sqlite3.Connection,
                  names: dict[str, dict[str, str]]) -> tuple[int, int]:
    """A name and a text for a feature that is prose and not a power. #2010, #2011.

    The page gives such a feature no id and no name, so `content/` calls its row
    `x7_<id>f0`, `f5` or `f10`, and the name is made here from the theme's. A theme
    whose first feature is a power has a level 0 card already and gets no `f0`. A
    card that comes with a later feature is level 0 too, and is not the first one.
    """
    n = _ALIAS_TABLES.index("Theme")
    level_0: dict[str, list[str]] = {}
    for theme, card in out.execute("SELECT class, ref FROM power WHERE level = 0"):
        level_0.setdefault(theme, []).append(names.get(card, {}).get("name", "").lower())
    written = cards = 0
    themes: dict[str, str] = {}
    for tid, name, plain in source.execute("SELECT ID, Name, PlainTxt FROM Theme ORDER BY ID"):
        ref, title = f"x{n}_{tid}", " ".join((name or "").split())
        themes[ref] = title
        page = _page_lines(name, plain)
        first, *later = (_theme_feature(title, page, at) for at in ("1st", "5th", "10th"))
        given = [t.lower() for t in later if _GIVES_A_CARD.fullmatch(t)]
        if first and all(any(card in t for t in given) for card in level_0.get(ref, [])):
            names[f"{ref}f0"] = {"name": f"{title} starting feature", "rules_text": first}
            written += 1
        for level, text in zip((5, 10), later, strict=True):
            if text and not _GIVES_A_CARD.fullmatch(text):
                names[f"{ref}f{level}"] = {
                    "name": f"{title} level {level} feature", "rules_text": text}
                written += 1
    for ref, what, table, pages, pattern in _THEME_CARDS:
        parts, called = [], ""
        for page in pages:
            row = source.execute(
                f"SELECT Name, PlainTxt FROM {table} WHERE ID = ?", (page,)).fetchone()
            found = re.search(pattern, _page_lines(*row)) if row else None
            if found:
                text = (found.groupdict().get("text") or found[0]).strip()
                title = " ".join(row[0].split())
                called = found.groupdict().get("name") or ""
                parts.append(f"{title}\n{text}" if len(pages) > 1 else text)
        theme = themes.get(ref.partition("f")[0])
        if theme and len(parts) == len(pages):
            names[ref] = {"name": called or f"{theme} {what}", "rules_text": "\n".join(parts)}
            cards += 1
    return written, cards


def _theme_pages(source: sqlite3.Connection,
                 names: dict[str, dict[str, str]]) -> tuple[int, int]:
    """What each theme's page says, for the page that makes a hero. #2010.

    It goes to `localization/` and nowhere else, like a background's: it is
    flavour, and its powers are rows of their own already. Lines are kept,
    since the page is long and has headings. Who may take it goes beside it, as
    `prerequisite`: the line names races, so it can be in no column.
    """
    written = needs = 0
    for tid, name, plain in source.execute("SELECT ID, Name, PlainTxt FROM Theme ORDER BY ID"):
        text = _page_lines(name, plain)
        if text:
            entry = names.setdefault(f"x{_ALIAS_TABLES.index('Theme')}_{tid}", {})
            entry["rules_text"] = text
            entry.setdefault("name", name)
            written += 1
            if who := _theme_needs(text):
                entry["prerequisite"] = who
                needs += 1
    return written, needs


#: The rank words the `Type` column glues onto a kind, lowercased. Closed
#: by the book -- there is no fifth rank -- so this is a vocabulary and not
#: a pattern.
_TRAP_RANKS = ("elite", "minion", "solo")


def _trap_rank_kind(role: object, kind: object) -> tuple[str, str]:
    """`(rank, kind)` for one trap block, with the rank taken out of `kind`.

    Two compendium columns, three facts. `Role` is the **rank**
    (`Standard`, `Elite`, `Solo`, `Minion`) and `Type` is the **kind**
    (`Trap`, `Hazard`) -- except that 33 of the 631 blocks print the rank
    inside `Type` and leave `Role` reading `None`, so one extraction path
    puts the rank in the wrong column and blanks the right one. `#1368`,
    and `#957` was the mirror of it in `role`.

    `Role` wins whenever it says anything, so this fills a blank rather
    than overriding a reading: the 417 rows whose rank extracts correctly
    are byte-identical across the change.

    **What it does NOT fix, and the measurement that says not to try.**
    7 blocks print a *role* word in `Type` (`Lurker`, `Blaster`, `Elite
    Obstacle`) and 3 print nothing, so 10 of 631 still cannot answer
    trap-or-hazard. The tempting repair is to read the kind off the lead
    line, which does print one -- and over all 631 blocks that word
    **disagrees with `Type` 176 times**, because it is the finer
    stat-block category (`Object` and `Terrain` as well as `Trap` and
    `Hazard`) rather than this column's two-way split. So it is a
    different fact and reading it in here would be inventing one. The 10
    stay empty and `kind` stays honest about it.
    """
    rank = str(role or "").strip().lower()
    word = str(kind or "").strip().lower()
    head = word.split(" ", 1)
    if len(head) == 2 and head[0] in _TRAP_RANKS:
        if rank in ("", "none"):
            rank = head[0]
        word = head[1]
    return rank, word


#: The attack line of the newer layout puts the reach first and the targets in
#: brackets: `Attack (...): Close burst 2 (creatures in burst); +19 vs. Reflex`.
_TRAP_REACH = re.compile(
    r"\b(?:(?P<shape>melee|reach|ranged|close burst|close blast|burst|blast|area burst)"
    r"(?:\s+(?P<size>\d+|sight)(?:/\d+)?)?(?:\s+within\s+(?P<within>\d+))?)\b"
    r"(?!\s+(?:attack|weapon attack|basic))", re.I)
#: `Ranged sight` and a shot with no number: farther than any board of ours is wide.
_TRAP_SIGHT = 50


def _trap_reach(spec: str) -> tuple[str | None, int | None, int | None, str | None]:
    """`(shape, size, range, aims)` of the first attack, or `None`s. #2075.

    Only the words between the heading `Attack` and the first `+N vs.` are read. The
    Hazard and Trigger lines above name distances too, and those are not the attack's.
    A line that names no shape, or one with a word where its number should be, is left.
    """
    hit = _TRAP_ATTACK.search(spec)
    if hit is None:
        return None, None, None, None
    before = spec[:hit.start(1)]
    # The heading, and not the `Attack:` right before the bonus.
    heads = [m.start() for m in re.finditer(r"\bAttack\b", before)
             if before[m.end():].strip(" :").strip()]
    line = before[heads[-1]:] if heads else ""
    if len(line) > 400 or not line:
        return None, None, None, None
    found = _TRAP_REACH.search(line)
    if found is None:
        return None, None, None, None
    word, said = found["shape"].lower(), (found["size"] or "").lower()
    n = int(said) if said.isdigit() else None
    whom = line[found.end():]
    aims = ("trigger" if re.search(r"\btriggering creature\b|creature that triggered", whom, re.I)
            else "enemies" if re.search(r"\benem(?:y|ies)\b", whom, re.I) else None)
    if word in ("melee", "reach"):
        return "melee", n, None, aims
    if word == "ranged":
        return "ranged", None, n or _TRAP_SIGHT, aims
    if n is None:
        return None, None, None, None
    if word == "area burst":
        return "area", n, int(found["within"] or _TRAP_SIGHT), aims
    return ("blast" if "blast" in word else "burst"), n, None, aims


_TRAP_TRIGGER = re.compile(
    r"\bTrigger\b\s*:?\s*(.*?)(?=\bAttack\b|\bCountermeasures\b|$)", re.S)
#: On from the first round: the fight starts, or the party walks in.
_TRAP_ON = re.compile(
    r"start of the encounter|encounter begins|begins the encounter|combat starts"
    r"|enters? the (?:encounter area|chamber|room)\b|characters enter the area", re.I)
_TRAP_HEROES = re.compile(
    r"\bcharacters?\b|\bPCs?\b|\benem(?:y|ies)\b|\bintruder|\badventurers\b"
    r"|\bother than\b|\bnon-?[a-z]+ creature|\bexcept\b|\bexcluding\b"
    r"|\bnot (?:previously|given|aberrant)", re.I)
_TRAP_SPARES = re.compile(
    r"isn.t an? (\w+)(?: or an? (\w+))?|\bnon-?(?!living)([a-z]+) (?:creature|enem)", re.I)


def _trap_wakes(spec: str, reach: int | None) -> tuple[int | None, str | None]:
    """`(wakes, woken_by)` off the Trigger line. #2075.

    A trigger nobody at our table can bring about, such as a door or a lever, reads
    as 0: somebody on its own square. That errs on the late side and never early.
    """
    found = _TRAP_TRIGGER.search(spec)
    said = found.group(1).strip()[:300] if found else ""
    # In the newer layout a Trigger below the standard actions is another attack's.
    if found is None or not said or "Standard Actions" in spec[:found.start()]:
        return None, None
    first = said.split(". ")[0]
    by = "heroes" if _TRAP_HEROES.search(first) else None
    if _TRAP_ON.search(first):
        return None, by
    if near := re.search(r"within (\d+) squares?\b", first, re.I):
        return int(near.group(1)), by
    if re.search(r"\badjacent\b|\bsurrounding\b", first, re.I):
        return 1, by
    if re.search(r"\b(?:blast|protected|trap.s) area\b|\breach\b", first, re.I):
        return reach or 0, by
    return 0, by


def _trap_spares(spec: str) -> str | None:
    """The kinds the first attack's target line leaves out, as JSON. #2075."""
    hit = _TRAP_ATTACK.search(spec)
    if hit is None:
        return None
    line = spec[max(0, hit.start() - 160):hit.start()]
    line = line[line.rfind("Target"):] if "Target" in line else line[line.rfind("("):]
    kinds = [w.lower() for m in _TRAP_SPARES.finditer(line) for w in m.groups() if w]
    return json.dumps(kinds) if kinds else None


def _trap_damage(spec: str) -> tuple[str | None, str | None]:
    """`(dice, kinds)` off a trap's Hit line; `kinds` is JSON or `None`. #2005.

    Only what follows the attack counts. The first dice anywhere in the block
    belonged, on nine cards, to a miss, a fall or something else blowing up.

    With several attacks it is the first one's own Hit line, because the
    `attack` and `defence` columns are the first one's too. #2042. A list to
    roll on stays blank. A block with no attack line is read as before.
    """
    stop = _PRIMARY_STOP.search(spec)
    head = spec[:stop.start()] if stop else spec
    attacks = list(_TRAP_ATTACK.finditer(head))
    plain = _TRAP_DAMAGE.search(spec)
    old = plain.group(1).replace(" ", "") if plain else None
    if not attacks:
        return old, None
    line = head[attacks[0].end():]
    if end := _TRAP_HIT_END.search(line):
        line = line[:end.start()]
    if len(attacks) > 1:
        line = line[:max(0, attacks[1].start() - attacks[0].end())]
    found = _TRAP_HIT_DAMAGE.search(line) or _TRAP_HIT_FLAT.search(line)
    if found is None or _TRAP_HIT_LIST.search(line[:found.start()]):
        return None, None
    dice = found.group(1).replace(" ", "")
    said = found.group(2).lower().replace("lighting", "lightning")
    if re.search(r"\bor\b", said):
        return None, None
    kinds = re.findall(r"[a-z]+", said.replace(" and ", " ").replace("and ", " "))
    return dice, json.dumps(kinds) if kinds else None


def _traps(source: sqlite3.Connection, out: sqlite3.Connection,
           names: dict[str, dict[str, str]]) -> int:
    """Every trap and hazard block, which nothing had ever read.

    `content/terrain.py` puts traps on real boards and invents their numbers
    off the monster curve -- `level + 5` to hit, `1d10 + level` damage --
    because it had nothing to read. This is the row it needed.

    Four numbers are parsed and the rest is kept as a sanitised block, which
    is the split `monster.py` makes between a stat block and its abilities.
    The attack bonus is stored **as printed**, level included, for the same
    reason a monster's is: `world.scaling` takes the level back out, so the
    two sides of a fight move together when the treadmill is turned down.
    """
    from .html import classed_prose
    from .html import detail as _detail

    written = 0
    # Compiled once: the alternation holds all 17 skill names, so rebuilding
    # it per row would recompile a long pattern 631 times.
    pairs = _countermeasure_pattern()
    for tid, name, level, role, kind, plain, raw in source.execute(
        "SELECT ID, Name, Level, Role, Type, PlainTxt, Txt FROM Trap ORDER BY ID"
    ):
        spec = " ".join((plain or "").split())
        # The page opens by repeating its own name, sometimes twice, the way
        # a companion's does.
        for _ in range(3):
            if name and spec.startswith(name):
                spec = spec[len(name):].lstrip()
        spec = re.split(r"\s*Published in\b", spec)[0].strip()
        if len(spec) < 20:
            continue
        ref = f"t:{tid}"
        dc = _TRAP_DC.search(spec)
        hit = _TRAP_ATTACK.search(spec)
        dice, kinds = _trap_damage(spec)
        init = _TRAP_INIT.search(spec)
        # Every (skill, DC) the block prints, de-duplicated but order kept,
        # so a block printing `Thievery DC 12` twice stores it once and a
        # block printing two different Perception DCs stores both. #989.
        seen_pairs: set[tuple[str, int]] = set()
        # **And which of them says `disable`, when exactly one does.** Each
        # pair's own sentence, not the run to the next pair: a clause
        # routinely continues past the following DC and a longer window
        # attributes one verb to two pairs. See the column's note for why
        # this narrow question is asked where the general classification
        # was abandoned. #955.
        disables: list[tuple[str, int]] = []
        found_pairs = list(pairs.finditer(spec))
        for i, hit_cm in enumerate(found_pairs):
            skill, at = hit_cm.group(1), hit_cm.group(2)
            pair = (skill.lower(), int(at))
            stop = (found_pairs[i + 1].start()
                    if i + 1 < len(found_pairs) else len(spec))
            clause = _SENTENCE.split(spec[hit_cm.end():stop], 1)[0]
            if _DISABLES.search(clause):
                disables.append(pair)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            out.execute(
                "INSERT INTO trap_countermeasure VALUES (?,?,?)",
                (ref, pair[0], pair[1]),
            )
        # Exactly one, or nothing. 24 blocks print several and the page does
        # not say which governs.
        off = disables[0] if len(disables) == 1 else (None, None)
        # **The older layout is the one with prose**, in a `<p class="flavor">`
        # italic line; the newer one opens straight into `<span class="traplead">`
        # and prints none at all. Recorded rather than inferred downstream.
        page = _detail(raw or "")
        dialect = "old" if 'class="flavor"' in (raw or "") else "new"
        prose = classed_prose(page, "flavor") if dialect == "old" else ""
        out.execute(
            # **Columns named, because a positional insert here broke the
            # moment a column was added in the middle of the table.** `hp`
            # and `hp_each` went in beside `disable_dc`, which is where they
            # belong for a reader, and the 15 `?` below then wrote `dialect`
            # into `hp`. Naming them costs two lines and makes the next
            # column a one-line change instead of a silent mis-assignment.
            "INSERT OR REPLACE INTO trap "
            "(ref, id, level, rank, role, kind, perception_dc, attack, "
            " defence, damage, spec, initiative, disable_skill, disable_dc, "
            " dialect, damage_types, shape, size, range, aims,"
            " spares, wakes, woken_by) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ref,
                tid,
                int(m.group()) if (m := re.search(r'\d+', str(level or ''))) else None,
                # The compendium's `Role` column, which is the **rank** --
                # or the rank the `Type` column is carrying for it.
                #
                # **33 of 631 print the rank in `Type` and leave `Role`
                # saying `none`.** `#1368`, re-measured: `Type` reads
                # `Elite Trap`, `Minion Hazard`, `Solo Trap` on exactly
                # those 33 and `Role` is `None` on all 33 of them, so the
                # rank was in the wrong column and the right one was
                # blank. `_trap_rank_kind` splits it, and the remainder
                # (`trap`/`hazard`) is what `kind` wanted all along.
                #
                # `Role` wins when it says something, so the 300
                # `standard`, 103 `elite`, 11 `solo` and 3 `minion` rows
                # that extract correctly are untouched -- this fills a
                # blank rather than overriding a reading.
                _trap_rank_kind(role, kind)[0],
                # And the role the book actually defines, off the lead line.
                (found.group(1).lower()
                 if (found := _TRAP_ROLE.search(spec[:90])) else None),
                _trap_rank_kind(role, kind)[1],
                int(dc.group(1)) if dc else None,
                int(hit.group(1).replace(" ", "")) if hit else None,
                hit.group(2).strip().lower() if hit else None,
                dice,
                sanitise.scrub(_trap_layout(spec), _own_forms(name, ref)),
                int(init.group(1).replace(" ", "")) if init else None,
                off[0],
                off[1],
                dialect,
                kinds,
                *(far := _trap_reach(spec)),
                _trap_spares(spec),
                *_trap_wakes(spec, far[1] or far[2]),
            ),
        )
        # `spec` here is the text *before* the scrub two lines up, which is
        # exactly the printed rules. One extraction, two destinations. #349.
        names[ref] = {"name": name, "rules_text": spec, "description": prose}
        written += 1
    return written


#: The printed role, off the block's own lead line rather than out of its prose.
#:
#: **Anchored, not searched.** Two of the four role words are ordinary English
#: and one of them is also a *monster* role, so a free search over a spec would
#: pick up prose. Measured before this was written: every one of the 435 specs
#: naming a role puts it in the **first 40 characters**, directly after the
#: lead -- `Trap Level <n>`, with an optional rank word between. So the
#: position is what identifies it and the word alone is not.
#:
#: The lead has four shapes and all four are real: a numeric level, the word
#: `variable`, a `(Level)` placeholder, and an `Object` lead instead of
#: `Trap`/`Hazard`. Narrowing to `Trap|Hazard Level <digits>` reaches 430 of
#: 435 and the five it misses are each one of those variants, so they are
#: admitted rather than left out.
#:
#: The rank word it steps over is the cross-check that settled #957: read out
#: and compared against the column that was holding the rank, it agreed on
#: **430 of 430** with no disagreement -- which is what proves `Trap.Role` was
#: being copied faithfully into the wrong column rather than misparsed.
_TRAP_ROLE = re.compile(
    r"\b(?:Trap|Hazard|Object)\s+Level\s*(?:\d+|variable|\(level\))?\s*"
    r"(?:standard|elite|solo|minion)?\s*"
    r"\b(blaster|lurker|obstacle|warder)\b",
    re.I,
)


#: `PlainTxt` is already line-structured as `<label> : <text>`, which is why
#: these anchor on a line start and a colon rather than reconstructing the
#: layout out of `Txt`'s tags. The first version of this parser flattened the
#: HTML the way the probe did and matched **nothing** on all 69 pages -- the
#: probe and the parser were reading two different columns.
_DIS_FIXED = re.compile(r"^(\d+) or (lower|higher)\s*:", re.M)
#: "9 + two-thirds <creature>'s level or lower" and "9 + encounter level or
#: demon level or lower". The base is printed; what it scales with is not a
#: number, so the shape is recorded and the base stored as printed.
_DIS_SCALED = re.compile(
    r"^(\d+)\s*\+\s*(?:two-thirds|one-half|half|encounter)\b[^:]*?"
    r"\bor\s+(lower|higher)\s*:",
    re.M | re.I,
)
#: "Lower than Easy DC" / "Moderate DC" -- 4e's DC-by-level table, which this
#: engine does not hold, so the number is NULL and the shape says why.
_DIS_BAND = re.compile(r"^(?:Lower than\s+)?(?:Easy|Moderate|Hard) DC\s*:", re.M)
_DIS_STAGE = re.compile(r"^Stage (\d+)\s*:", re.M)
_DIS_CHECK = re.compile(r"^Check\s*:\s*(.+)$", re.M)
_DIS_SKILLS = re.compile(r"makes? an? ([A-Za-z]+(?:\s+or\s+[A-Za-z]+)*) check", re.I)


def _diseases(source: sqlite3.Connection, out: sqlite3.Connection,
              names: dict[str, dict[str, str]]) -> int:
    """Every disease page, which 47 content rows wait on. #389.

    The pages were indexed by name and id alone, so `x5_<id>` resolved as an
    opaque token and nothing could resolve it to a row -- which is what
    `c.contract(ref)`'s marker has been naming all along. The ids are already
    the refs those markers want, so this reads the rest of the page.

    **The stage track is the easy half and the DC is not.** All 69 pages print
    Stage 0 ("the target recovers") and then two to five worsening stages, and
    the DC comes in four shapes -- see the schema note. Probed across all 69
    before this was written, because a parser that reads only the commonest
    shape stores nothing for eleven pages and looks like it worked.

    `spec` is the whole sanitised page, which is what an author reads and
    writes the stage clauses from; the columns are what the engine needs to
    decide whether a check improves or worsens.
    """
    written = 0
    for did, name, level, plain in source.execute(
        "SELECT ID, Name, Level, PlainTxt FROM Disease ORDER BY ID"
    ):
        flat = " ".join((plain or "").split())
        # The page repeats its own name, twice on most of them, the way a
        # trap's and a companion's do.
        for _ in range(3):
            if name and flat.startswith(name):
                flat = flat[len(name):].lstrip()
        flat = re.split(r"\s*Published in\b", flat)[0].strip()
        if len(flat) < 20:
            continue
        # The labelled lines, as the page already gives them.
        lines = "\n".join(x.strip() for x in (plain or "").splitlines() if x.strip())
        ref = f"x5_{did}"
        fixed = {b.lower(): int(n) for n, b in _DIS_FIXED.findall(lines)}
        scaled = {b.lower(): int(n) for n, b in _DIS_SCALED.findall(lines)}
        if "lower" in fixed and "higher" in fixed:
            shape, worsen, improve = "fixed", fixed["lower"], fixed["higher"]
        elif "lower" in scaled and "higher" in scaled:
            shape = ("encounter_level" if re.search(r"encounter level", lines, re.I)
                     else "source_level")
            worsen, improve = scaled["lower"], scaled["higher"]
        elif _DIS_BAND.search(lines):
            shape, worsen, improve = "band", None, None
        else:
            shape, worsen, improve = "", None, None
        chk = _DIS_CHECK.search(lines)
        sk = _DIS_SKILLS.search(chk.group(1)) if chk else None
        skills = (
            ",".join(w.strip().lower() for w in re.split(r"\s+or\s+", sk.group(1)))
            if sk else ""
        )
        stages = len({int(n) for n in _DIS_STAGE.findall(lines)})
        out.execute(
            "INSERT OR REPLACE INTO disease VALUES (?,?,?,?,?,?,?,?,?)",
            (
                ref,
                did,
                int(m.group()) if (m := re.search(r"\d+", str(level or ""))) else None,
                skills,
                worsen,
                improve,
                shape,
                stages,
                sanitise.scrub(flat, {name: ref}),
            ),
        )
        # The printed rules, before the scrub, exactly as `_traps` does. #349.
        names.setdefault(ref, {})
        names[ref] = {**names[ref], "name": name, "rules_text": flat}
        written += 1
    return written


#: A companion's named ability, as its page sets it: a benefits heading,
#: the ability's printed name, then a colon. `#1682`.
#:
#: Anchored on the heading because the name alone cannot be found -- these
#: are two or three ordinary words and `identifies` rightly calls that
#: chance. Measured: **66 labels across 64 of the 105 rows**, and only 6
#: of the 66 resolve to any ref at all today, every one of those to a
#: *monster's* ability of the same printed name. So a name-based pass
#: would have written six wrong pointers and missed sixty.
_COMPANION_ABILITY = re.compile(
    r"\b(Active|Constant|Passive)\s+Benefits\s+"
    r"([A-Z][A-Za-z' -]{2,44}?)\s*:\s*"
)


def _companion_abilities(
    spec: str, owner: str, out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
) -> str:
    """Mint a ref per named ability on one companion's page.

    Returns the spec with each printed label replaced by its new ref, and
    writes a `companion_power` row carrying the clause.

    **The clause runs to the next heading or to the end**, which is the
    same bound `_until_next_label` gives a stat block's line, and for the
    same reason: a bare "rest of the text" capture hands the next
    ability's words to this one.
    """
    found = list(_COMPANION_ABILITY.finditer(spec))
    if not found:
        return spec
    for idx, hit in enumerate(found):
        ref = f"{owner}a{idx}"
        stop = found[idx + 1].start() if idx + 1 < len(found) else len(spec)
        out.execute(
            "INSERT OR REPLACE INTO companion_power VALUES (?,?,?,?,?)",
            (ref, owner, idx, hit.group(1).lower(),
             spec[hit.end():stop].strip()),
        )
        names[ref] = {"name": hit.group(2).strip()}
    # Rebuilt back to front so the earlier spans keep their offsets.
    for idx, hit in reversed(list(enumerate(found))):
        spec = (spec[:hit.start()]
                + f"{hit.group(1)} Benefits {owner}a{idx}: "
                + spec[hit.end():])
    return spec


def _companions(source: sqlite3.Connection, out: sqlite3.Connection,
                names: dict[str, dict[str, str]]) -> int:
    """Every familiar and beast companion's printed block.

    Not read until now, so `c.familiar()` was written against nothing and
    the ranger's beast had no statistics to take. The eleven of type
    `Companion` are the beasts and carry a whole stat block; the
    ninety-four familiars carry Constant and Active Benefits.
    """
    from .html import classed_prose
    from .html import detail as _detail

    written = 0
    for cid, name, kind, plain, raw in source.execute(
        "SELECT ID, Name, Type, PlainTxt, Txt FROM Companion ORDER BY ID"
    ):
        spec = " ".join((plain or "").split())
        # ...and closes with the publication line.
        # The page opens `<name> <type> <name>`, so the type word sits
        # between the two copies and stops a plain repeat-strip.
        # **The inflected forms first, longest first**, because cutting the
        # bare name leaves its inflection behind: the page prints
        # "<Name>s are tough, resilient..." and stripping `<Name>` alone
        # left the spec opening on a bare `s`. 7 of 105 did, and
        # `companion.spec` is one of only two spec columns parsed for
        # numbers, so the opening is wrong in a column where the next regex
        # added could anchor on it.
        #
        # `sanitise.plural` already derives these and `names.json` records
        # them -- they were simply not consulted when cutting a row's own
        # name off its own page. Longest first so "<Name>s" wins over
        # "<Name>", which is the whole point. #637.
        for _ in range(3):
            for lead in (name, (kind or "").strip()):
                if lead and spec.startswith(lead):
                    spec = spec[len(lead):].lstrip()
        # **A leftover inflection at the head means the subject was cut.**
        # The strip above removes the page's duplicated title -- it opens
        # `<name> <type> <name>` -- and the third copy is the subject of the
        # first sentence: "<Name>s are tough, resilient...". Removing the
        # bare name from that leaves the spec opening on a lone `s`, which
        # 7 of 105 did, and `companion.spec` is one of only two spec columns
        # parsed for numbers -- so the opening is wrong in a column where
        # the next regex added could anchor on it.
        #
        # Repaired at the head rather than by restructuring the strip:
        # the inflection is the whole evidence that a subject was taken, so
        # it is replaced by the ref the subject would have become anyway,
        # which is what every other name in this spec becomes. #637.
        subject = re.match(r"(?:\u2019s|'s|s)\s+(?=\S)", spec)
        if subject:
            spec = f"comp:{cid} {spec[subject.end():]}"
        spec = re.split(r"\s*Published in\b", spec)[0].strip()
        if len(spec) < 20:
            continue
        ref = f"comp:{cid}"
        # **Each named ability gets a ref, and the label in the spec
        # becomes it.** `#1682`: 64 of the 105 rows print 66 abilities as
        # `<Benefits> <Label>:`, and with no ref for them the printed name
        # stayed in the spec -- which `spec.py` hands an author verbatim.
        # `_self_named_clauses` cannot reach it, because for these the
        # label **is** the name rather than a clause about one.
        #
        # Minted here rather than by a cross-reference pass, for
        # `monster_power`'s reason: the owner is known and the index is
        # the page itself, so there is nothing to resolve by name.
        spec = _companion_abilities(spec, ref, out, names)
        out.execute(
            "INSERT OR REPLACE INTO companion VALUES (?,?,?)",
            (ref, (kind or "").strip().lower(), sanitise.scrub(spec, {name: ref})),
        )
        # Two prose classes on this dialect and the mechanics use a third
        # (`flavor indent`), so both are asked for and a labelled paragraph is
        # refused. #352.
        names[ref] = {
            "name": name,
            "description": classed_prose(
                _detail(raw or ""), "flavortext", "flavor"
            ),
        }
        written += 1
    return written


def _build_powers(source: sqlite3.Connection, out: sqlite3.Connection,
                  names: dict[str, dict[str, str]]) -> int:
    """The powers each build's page lists, resolved to refs by name.

    A build page names its powers and gives no ids, so they are matched
    against the names already collected for this class. Same class only:
    two classes share a power name often enough that a global match would
    put a wizard row on a warlock build.
    """
    by_name: dict[tuple[str, str], str] = {}
    for ref, cls in out.execute("SELECT ref, class FROM power"):
        name = (names.get(ref) or {}).get("name", "")
        if name:
            by_name.setdefault((cls.lower(), name.lower()), ref)

    written = 0
    wanted = {c.lower() for c in CLASSES}
    for name, txt in source.execute("SELECT Name, Txt FROM Class"):
        bare = name.split("(")[0].strip()
        build = name.partition("(")[2].rstrip(")").strip()
        if name.lower().startswith("hybrid") or bare.lower() not in wanted or not build:
            continue
        seen: set[str] = set()
        for card in re.findall(
            r'<span class="level">[^<]*</span>([^<]*)</h1>', txt
        ):
            ref = by_name.get((bare.lower(), unescape(card).strip().lower()))
            if ref and ref not in seen:
                seen.add(ref)
                out.execute(
                    "INSERT OR IGNORE INTO build_power VALUES (?,?,?)",
                    (bare, build, ref),
                )
                written += 1
    return written


#: The class page's own list of its legs: an enumerated, comma-separated run
#: closed by a period and then `Class features:`. All 20 bare class pages
#: carry it, and so do the five pages the compendium files an original printing
#: under a build name -- `Fighter (Weaponmaster)`, `Cleric (Templar)`. **25 of
#: 25 classes, 90 legs, and every one of the 90 has its own section**; the 16
#: pages with no options line are later-book variants, which **are** a leg
#: rather than offering any. #235.
_BUILD_OPTIONS = re.compile(r"Build Options?\s*:\s*([^.]+)\.", re.I)

#: An entry's own section heading, further down the page: the printed name in
#: capitals on a line of its own. Matched by **exact uppercase of the listed
#: entry**, not by a pattern -- 90 of 90 legs are found that way, so there is
#: no guessing left to do and nothing to tune.
_RUN_OF_CAPS = re.compile(r"\n[A-Z][A-Z0-9 \u2019'/-]{3,}\n")

#: The one mechanical thing a leg's section says: which three abilities to put
#: where, which feature it takes, and the opening set it is built around.
#:
#: **Two label dialects**, as everywhere else in this compendium: the earlier
#: pages write `Suggested Daily Power :` and the psionic ones write `Daily
#: Power :`. Reading only the first form dropped 10 of the 76 lines and read
#: another class's heading as a power name.
_LEG_LABELS = (
    r"Class Feature|Suggested At-Will Powers?|Suggested Encounter Powers?"
    r"|Suggested Daily Powers?|Suggested Feats?|Suggested Skills?"
    r"|At-Will Powers?|Encounter Powers?|Daily Powers?"
    r"|Feature|Feats?|Skills?"
)
_LEG_LINE = re.compile(
    rf"\b({_LEG_LABELS})\s*:\s*(.*?)(?=\b(?:{_LEG_LABELS})\s*:|\n\n|$)", re.S
)

#: Both dialects' labels, folded onto the one word the spec says. Written out
#: rather than derived from the label so that an unexpected label raises here
#: instead of inventing a heading nobody has read.
_LEG_HEADING = {
    "Class Feature": "Feature", "Feature": "Feature",
    "Feat": "Feat", "Skill": "Skills",
    "At-Will Power": "At-Will", "Encounter Power": "Encounter",
    "Daily Power": "Daily",
}

_ABILITY_WORD = r"(Strength|Constitution|Dexterity|Intelligence|Wisdom|Charisma)"
#: Rank words, as the pages say them. `best` is in the first set and
#: `second-best` in the second, which is why both readers below have to be
#: anchored on the **ability** rather than on the phrase: a pattern for
#: "best" matches inside "second-best" and read the secondary as the primary
#: on 6 legs.
_SAYS_FIRST = r"(?:highest|primary|most important|best)"
_SAYS_SECOND = r"(?:second|secondary|next)"
_TEMPLATED_FIRST = (
    rf"\b{_SAYS_FIRST}\s+(?:ability\s+)?score\s+(?:should\s+be|to|is)\s+{_ABILITY_WORD}",
    rf"{_ABILITY_WORD}\b[^.;]{{0,60}}?\b(?:your|the|their|an?)\s+(?:\w+\s+){{0,2}}{_SAYS_FIRST}",
)
_TEMPLATED_SECOND = (
    rf"followed\s+(?:closely\s+)?by\s+(?:a\s+high\s+)?{_ABILITY_WORD}",
    rf"\bthen\s+{_ABILITY_WORD}",
    rf"\b{_SAYS_SECOND}[\w-]*\s+(?:ability\s+)?score[^.;]{{0,40}}?"
    rf"\b(?:to|is|should\s+be)\s+{_ABILITY_WORD}",
    rf"{_ABILITY_WORD}\b[^.;]{{0,60}}?\b(?:your|the|their|an?)\s+(?:\w+\s+){{0,2}}{_SAYS_SECOND}",
    rf"also\s+(?:have|consider\s+investing\s+in)\s+(?:a\s+high\s+)?{_ABILITY_WORD}",
)
_ANY_RANK = re.compile(
    r"\b(highest|primary|most important|best|second[\w-]*|secondary|next)\b", re.I
)
_ANY_ABILITY = re.compile(rf"\b{_ABILITY_WORD}\b", re.I)


def _printed_key(text: str) -> str:
    """A printed name, flattened to what it can be looked up by.

    The curly apostrophe is the whole reason this exists: a build page writes it
    one way and the index the other -- the same power, 17 of them failing to
    resolve on that one character. `leaks.py` learned the same lesson
    separately (#371).
    """
    straightened = text.replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"\s+", " ", straightened).strip().lower()


def _by_templates(body: str) -> dict[str, int]:
    """Which ability each rank *phrase* in the section names."""
    found: dict[tuple[int, str], int] = {}
    for rank, patterns in ((1, _TEMPLATED_FIRST), (2, _TEMPLATED_SECOND)):
        for pattern in patterns:
            for m in re.finditer(pattern, body, re.I):
                word = next((g for g in m.groups() if g), "")
                if not word:
                    continue
                # Anchored on the ability token so that two patterns claiming
                # the same mention are compared at the same position.
                at = m.start() + m.group(0).lower().find(word.lower())
                found.setdefault((at, word.capitalize()), rank)
    ranked: dict[str, int] = {}
    for (_, ability), rank in sorted(found.items()):
        ranked.setdefault(ability, rank)
    return ranked


def _by_nearest(body: str) -> dict[str, int]:
    """Which rank word sits closest to each ability, in its own sentence."""
    closest: dict[str, tuple[int, int]] = {}
    for sentence in re.split(r"(?<=[.;])\s+", body):
        ranks = [
            (m.start(), m.end(),
             2 if m.group(1).lower().startswith(("second", "next")) else 1)
            for m in _ANY_RANK.finditer(sentence)
        ]
        if not ranks:
            continue
        for m in _ANY_ABILITY.finditer(sentence):
            ability = m.group(1).capitalize()
            gap, rank = min(
                (0 if start <= m.start() <= end
                 else min(abs(m.start() - end), abs(start - m.end())), which)
                for start, end, which in ranks
            )
            if gap > 40:
                continue
            if ability not in closest or gap < closest[ability][0]:
                closest[ability] = (gap, rank)
    return {ability: rank for ability, (_, rank) in closest.items()}


def _leg_fork(body: str, allowed: set[str], only: set[str]) -> tuple[str, str]:
    """The leg's primary and secondary, where **both readers agree**.

    The ability line is prose and says the same thing twenty ways -- "Make
    Strength your highest", "Wisdom is your most important ability", "Assign
    your highest ability score to Intelligence", "make Constitution a close
    second". Neither reader gets all of it, and the two fail differently, so a
    disagreement is the signal that the sentence is not being read: it is
    recorded as blank and shows in the build report.

    That gate is load-bearing rather than tidy. Taking either reader's answer
    alone put Constitution first on a leg whose section opens "need a high
    Wisdom score", and Wisdom first on a leg that never mentions an ability --
    a wrong ability pair is wrong scores on every character that takes the leg,
    silently.

    `allowed` is the abilities the class line names, so a mention of some other
    class's ability cannot win. `only` is the primaries it offers, used as the
    answer when the leg's own section states none and the class offers one.
    """
    def pick(ranked: dict[str, int]) -> tuple[str, str]:
        first = second = ""
        for ability, rank in ranked.items():
            if allowed and ability not in allowed:
                continue
            if rank == 1 and not first:
                first = ability
            elif rank == 2 and not second:
                second = ability
        return first, second

    templated, nearest = pick(_by_templates(body)), pick(_by_nearest(body))
    both = [
        a if a == b else ("" if a and b else a or b)
        for a, b in zip(templated, nearest, strict=True)
    ]
    first, second = both[0], both[1]
    if not first and len(only) == 1:
        first = next(iter(only))
    return first, ("" if second == first else second)


def _build_options(
    source: sqlite3.Connection, out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
) -> tuple[int, int]:
    """Every leg a class page lists, with the fork and the set it names.

    `chargen.BUILDS` holds 97 legs that nobody read off a page: 29 are a
    class-feature sub-option's positional ref, 64 were hand-written from a
    paraphrase, and 4 are a fork this project invented. **Eleven of the 25
    classes hold a different number of legs than their own page prints**, and of
    the 14 classes whose count does line up, only 5 hold them in the printed
    order -- so a leg cannot be matched to its entry by position. This is what
    makes the printed list the authority, so that disagreement becomes a diff
    rather than an argument. #235.

    **Runs late.** Every value on a leg's section is a printed cross-reference
    -- the feature it takes, the feat and the opening powers it is built around
    -- and `power`, `class_feature` and `feat` all have to be finished before
    any of them can resolve to a ref. Resolve, or store nothing: an unresolved
    value is dropped rather than written down as prose, because prose here is a
    printed name and a printed name in a column is the leak this whole
    arrangement exists to prevent.

    Returns the legs written and how many of them state a full fork.
    """
    powers: dict[str, dict[str, str]] = {}
    for ref, cls in out.execute("SELECT ref, class FROM power"):
        name = (names.get(ref) or {}).get("name", "")
        if name:
            powers.setdefault(cls.lower(), {}).setdefault(_printed_key(name), ref)
    features: dict[str, dict[str, str]] = {}
    for ref, cls in out.execute("SELECT ref, class FROM class_feature"):
        name = (names.get(ref) or {}).get("name", "")
        if name:
            features.setdefault(cls.lower(), {}).setdefault(_printed_key(name), ref)
    feats: dict[str, str] = {}
    for (ref,) in out.execute("SELECT ref FROM feat"):
        name = (names.get(ref) or {}).get("name", "")
        if name:
            feats.setdefault(_printed_key(name), ref)

    # **The page `_classes` chose, by id -- not "the page with no
    # parentheses".** Five classes have no bare page at all: the compendium
    # files their original printing under a build name, so the fighter's own
    # page is `Fighter (Weaponmaster)` and the cleric's is `Cleric (Templar)`.
    # All five carry the options line, and reading only unparenthesised names
    # found 20 of the 25 classes while silently dropping the five best
    # exercised in the tree -- the fighter among them, which is #285's and
    # #339's own worked example.
    #
    # Fetched into a list first: the loop inserts into `out`, and iterating one
    # of its cursors while writing to it is the "read the table the build is in
    # the middle of writing" trap `set_common` is annotated about.
    written = forks = 0
    for name, abilities, class_ref, ident in out.execute(
        "SELECT name, abilities, ref, id FROM class ORDER BY name"
    ).fetchall():
        page = source.execute(
            "SELECT PlainTxt FROM Class WHERE ID = ?", (ident,)
        ).fetchone()
        printed, text = abilities or "", (page["PlainTxt"] if page else "") or ""
        listed = _BUILD_OPTIONS.search(text)
        if listed is None:
            continue
        allowed = {a.capitalize() for a in _ANY_ABILITY.findall(printed)}
        # The class line forks on the primary where it prints a semicolon --
        # "Strength or Wisdom; Charisma" -- so only the part before it can be a
        # primary, and a class offering exactly one needs no section to say so.
        only = {a.capitalize() for a in _ANY_ABILITY.findall(printed.split(";")[0])}
        rest = text[listed.end():]
        for ord_, entry in enumerate(
            e.strip() for e in listed.group(1).split(",") if e.strip()
        ):
            heading = f"\n{entry.upper()}\n"
            at = rest.find(heading)
            if at < 0:
                continue
            start = at + len(heading)
            stop = _RUN_OF_CAPS.search(rest[start:])
            body = rest[start: start + (stop.start() if stop else len(rest))]
            ability, second = _leg_fork(body, allowed, only)
            if ability and second:
                forks += 1
            ref = f"b:{class_ref}-{ord_}"
            out.execute(
                "INSERT OR REPLACE INTO build_option VALUES (?,?,?,?,?,?)",
                (ref, name, ord_, ability, second,
                 _leg_spec(body, name.lower(), powers, features, feats)),
            )
            # The entry's name and the section's prose, where printed names
            # live. The prose is the only thing on the page that says what the
            # leg *is*, and the chargen screen has nothing else to show.
            names[ref] = {"name": entry, "description": " ".join(body.split())}
            written += 1
    return written, forks


def _leg_spec(
    body: str, cls: str, powers: dict[str, dict[str, str]],
    features: dict[str, dict[str, str]], feats: dict[str, str],
) -> str:
    """A leg's mechanical lines, every printed name swapped for its ref.

    Six labels, and what each value resolves against differs: a feature name
    against `class_feature` **and then `power`**, because 2 of the 64 features
    a leg names are the power the feature grants rather than the feature.
    Skills are rules terms and stay as words.

    A value that resolves to nothing is dropped. 10 of 79 feats go that way and
    all ten are the same shape -- a parenthetical that runs across the commas
    this splits on, "Weapon Proficiency (choose a two-handed superior melee
    weapon, such as ...)". Dropping them costs a suggestion; keeping them would
    put a printed name in a column.
    """
    out: list[str] = []
    for m in _LEG_LINE.finditer(body):
        bare = re.sub(r"s$", "", re.sub(r"^Suggested\s+", "", m.group(1)))
        label = _LEG_HEADING[bare]
        refs: list[str] = []
        for value in m.group(2).split(","):
            value = re.sub(r"\(.*?\)", "", value)
            value = re.sub(r"^\s*Feature\s*:\s*", "", value).strip(" .\n")
            if not value:
                continue
            key = _printed_key(value)
            if label == "Feature":
                hit = features.get(cls, {}).get(key) or powers.get(cls, {}).get(key)
            elif label == "Feat":
                hit = feats.get(key)
            elif label == "Skills":
                hit = value if key in _skill_words() else ""
            else:
                hit = powers.get(cls, {}).get(key)
            if hit and hit not in refs:
                refs.append(hit)
        if refs:
            out.append(f"{label}: {', '.join(refs)}")
    return "\n".join(out)


@lru_cache(maxsize=1)
def _skill_words() -> frozenset[str]:
    """The skill names, lowered, so a `Suggested Skills` line can stay words.

    They are rules vocabulary -- a game system cannot be trademarked -- and
    read off the engine rather than copied, as `feat._vocabulary` does and for
    the same reason: a skill added to the engine is allowed here the moment it
    exists. Function-local import, also as `feat` does: `engine.skills` pulls
    in the whole rules kernel and the ETL wants one frozenset from it.

    An **allow-list**, not "anything the power index does not claim", for the
    reason `_slot`'s was one -- writing the deny list would itself be the leak.
    """
    from combat_engine.engine.skills import SKILLS

    return frozenset(s.lower() for s in SKILLS)


#: `href="power.php?id=NNNN"` inside a feat's Associated Powers block. The id
#: is the compendium's own `Power.ID`, which is exactly the engine's `pNNNN`.
_HREF = re.compile(r'href="power\.php\?id=(\d+)"')


def _links_resolve(source: sqlite3.Connection, out: sqlite3.Connection) -> tuple[int, int]:
    """How many linked Associated Powers members resolved, out of how many.

    **Ground truth the resolver does not use.** `_associated_refs` matches
    members by *name* -- normalising apostrophes, ranking a power over a
    class feature, un-gluing members the page wrote without a separator --
    and a name that fails to resolve looks exactly like prose, so the only
    signal was a `(+N above heroic)` tail that conflates "correctly trimmed
    because it is paragon" with "the resolver missed".

    The source HTML **links** every member, so the ids are the answer sheet.
    #221 proposed reading them instead of the names; measured, the resolver
    is already perfect -- 478 of 478 members with a heroic row -- so
    rewriting the parse would risk a record it cannot improve. This asserts
    the record instead, which is the cheap half of that issue and the half
    worth having: a regression in the name path now shows up as a number.

    Counted only where a heroic `power` row exists. The rest are above the
    project's level ceiling and there is nothing for them to point at.
    """
    # Index access: `out` carries no `row_factory`, unlike `source`.
    heroic = {r[0] for r in out.execute("SELECT ref FROM power")}
    specs = {r[0]: (r[1] or "") for r in out.execute("SELECT ref, spec FROM feat")}
    known = {r[0] for r in out.execute("SELECT ref FROM feat")}
    total = found = 0
    # **The edges are written as well as counted now.** They were computed
    # here and discarded, so the record could be asserted and never asked.
    # `feat_power`'s own comment has the argument; the walk is unchanged.
    edges: set[tuple[str, str]] = set()
    for row in source.execute("SELECT ID, Txt FROM Feat WHERE Txt LIKE '%Associated%'"):
        feat = f"f{row['ID']}"
        for wanted in _HREF.findall(row["Txt"] or ""):
            ref = f"p{wanted}"
            if ref not in heroic:
                continue
            total += 1
            found += ref in specs.get(feat, "")
            # Only a feat this build actually imported. A link from a page
            # outside the band would otherwise write an edge whose own
            # left-hand side resolves to nothing, which is the shape of
            # row that makes `refs.py` red for a reason nobody can act on.
            if feat in known:
                edges.add((feat, ref))
    out.executemany(
        "INSERT OR IGNORE INTO feat_power (feat, power) VALUES (?, ?)",
        sorted(edges),
    )
    return found, total


#: Every table carrying a `spec` column, which is every table whose text an
#: author or the page is shown. **Both scrub passes read this one tuple**,
#: because they used to carry a list each and both went stale: when `#492`
#: built the reconciliation, `_cross_reference_rest` was 13 of 14 and
#: `_swap_sub_options` was 8 of 14 -- missing `associate`, `build_option`,
#: `disease`, `race`, `racial_trait` and `terrain` -- in a loop whose own
#: comment says *"every table that carries a spec"* and records having been
#: widened once already because a narrow scope "left the narrower scope to go
#: stale against a later build". It did it again.
#:
#: Still hand-written, deliberately, and `leaks.tables()` is what keeps it
#: honest. Deriving it from the schema would start scrubbing any column
#: somebody happens to name `spec`, which is a gate changing scope with
#: nobody deciding to -- how `item.slot`'s 15 reward titles were missed.
#: The gate names a difference instead; it cannot invent one.
#: **`companion_power` was absent until 2026-12-01 and is the case this
#: list's own warning is about.** `#1682` minted it as the 16th spec
#: table and did not add it here, so its 70 specs were never scrubbed:
#: **54 of the 70 printed their parent companion's name verbatim**, and
#: `scripts/spec.py` hands a spec to an author as the body they copy
#: from. Caught by `leaks.py --specs`, which counts live tables against
#: this tuple for exactly this reason -- not by anything in the ETL.
SPEC_TABLES = (
    "power", "monster_power", "class_feature", "companion",
    "companion_power", "item",
    "item_block", "feat", "race", "racial_trait", "trap", "disease",
    "associate", "terrain", "build_option", "poison",
)


def _cross_reference(
    out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
    table: str = "power",
) -> int:
    """Swap one power's name for its ref wherever another power prints it.

    `table` is which rows get swept. **`class_feature` needs the same sweep and
    never had it**: a feature's opening paragraph introduces the powers its class
    is built around -- "Three powers: <name>, <name> and <name> help you ..." --
    which is a printed cross-reference exactly like a power naming a power, and
    it reached an author verbatim. One row today, `cf:battlemind-f1`, invisible
    until `leaks.py` learned to match a name holding a curly apostrophe (#371).

    **It has to be called after `_features`, not from `_powers`.** The first
    attempt swept both tables here and changed nothing, because `_powers` runs
    before `_features` and so `class_feature` is still empty -- the same "read
    the table the build is in the middle of writing" trap the note on
    `set_common` at the top of `build` was written about. The index this builds
    is `power`, which is finished by then either way.

    Monsters have had this since they were imported (`etl/monster.py`);
    powers never did, so a row whose whole Effect is "you regain the use
    of <another power>" printed that name to anyone reading the spec --
    and, worse, gave the person writing it **no ref to name**. Two rows
    were recorded as unwritable on exactly that.

    Same class and two words minimum. A cross-class reference is
    vanishingly rare and a one-word power name is very often an ordinary
    verb; both would trade a real leak for a lot of false ones.
    """
    from .sanitise import scrub

    by_class: dict[str, dict[str, str]] = {}
    for ref, cls in out.execute("SELECT ref, class FROM power"):
        name = (names.get(ref) or {}).get("name", "")
        if len(name.split()) > 1:
            by_class.setdefault(cls, {})[name] = ref

    changed = 0
    rows = out.execute(f"SELECT ref, class, spec FROM {table}").fetchall()
    for ref, cls, spec in rows:
        others = {n: r for n, r in by_class.get(cls, {}).items() if r != ref}
        if not others:
            continue
        fixed = scrub(spec, others)
        if fixed != spec:
            out.execute(f"UPDATE {table} SET spec=? WHERE ref=?", (fixed, ref))
            changed += 1
    return changed


#: **The one alias table that also imports as a row, and so keeps its own
#: ref spelling.** `#1625`.
#:
#: The docstring on `_alias_names` says *"nothing here will ever be a
#: row"*, and `Trap` is the exception: `_traps` writes 631 rows under
#: `t:<id>`. So the alias index minted `x3_<id>` for the scrub while the
#: row sat under another name, and **27 spec rows cited a ref that
#: resolves to nothing** -- the row existing the whole time.
#:
#: Fixed here rather than by renaming the table's ref to `x3_`, which was
#: the other option on the issue: `trap.ref` is read outside ETL,
#: `trap.t:529` is in `leaks.UNSWAPPED_BASELINE`, and a trap *is* content
#: in a way a deity is not. The citation follows the row; the row does not
#: follow the citation.
#:
#: Measured before: 23 distinct `x3_<id>` tokens in spec columns, **23 of
#: 23** with a `t:<id>` row in `game.db` and 0 with a row under the alias
#: spelling. So this is a naming bug and not a missing entity -- the
#: opposite of `#1392`'s `x12_`, which has no row anywhere.
_ALIAS_REFS: dict[str, Callable[[object], str]] = {
    "Trap": lambda i: f"t:{i}",
}


#: Compendium tables whose rows are never content but whose names are
#: printed inside things that are. The prefix is the **tuple index below**,
#: so `x0_` is a ritual and `x1_` a deity -- which `_rituals` and `_deities`
#: each say in their own docstrings, and `x1_1` is a real deity ref.
#:
#: **This said `x12` for a ritual and `x4` for a deity, and both were
#: wrong**: `x4_` is Poison and `x12_` is not in this family at all.
#: `x12_` is minted by `_opaque_shared_abilities` as
#: `f"x12_{sha1(name)[:8]}"` -- a shared monster ability with no table
#: behind it -- which is why the wrong example was plausible: there really
#: is an `x12_`, 1,156 of them, and it is the one alias prefix this tuple
#: does not produce. The index is positional and goes 0 to 10.
#:
#: It is deliberately
#: one letter for all of them: an author is told only that a name was
#: here, never what kind of thing it named.
_ALIAS_TABLES = (
    "Ritual", "Deity", "Terrain", "Trap", "Poison", "Disease",
    "Background", "Theme", "ParagonPath", "EpicDestiny", "Associate",
)

#: **`Glossary` is the opposite of these and belongs with the rules
#: vocabulary.** Its 518 entries are the game's own index of mechanical
#: terms -- "Action Points", "Aid Another", "Coup de Grace", "Once Per
#: Turn" -- which is precisely what a system is and precisely what this
#: project is entitled to say out loud. Indexed as names it reported
#: fourteen perfectly good comments as leaks, including one in the
#: README, and would have had the scrubber replacing "once per turn"
#: with an id in the middle of a rules sentence.
_VOCABULARY_TABLE = "Glossary"

#: Which Glossary categories are **vocabulary**, and which is a list of names
#: wearing a glossary's clothes.
#:
#: An **allow-list, for the reason `_slot`'s was one**: writing the deny list
#: would itself have been the leak. So this names the categories that may seed
#: `common_word`, and `Monsters` -- 140 entries, 53 of them also somebody's
#: printed name -- is simply not among them. A glossary of creature names is a
#: name list.
_VOCABULARY_CATEGORIES = ("Rules", "Powers", "Weapons")

#: The two glossary entries that are printed **tables** rather than prose,
#: and that two hand copies in `story/` are transcriptions of. Keyed by the
#: entry's own printed name, which is how `dc.py`'s docstring already tells
#: a reader to find the first one.
_RULES_DC_ENTRY = "Skill Check Difficulty Class"
_RULES_COMPLEXITY_ENTRY = "Skill Challenge Complexity"


#: A trap printed as an object: the leading word, the level, the rank term
#: and the XP value, in that order.
#:
#: **Every part of the vocabulary was read off the corpus rather than
#: guessed**, and that is not a style preference -- a first attempt that
#: took `Object ... Trap` literally found 52 of 69, and the 17 it missed are
#: what named the real alternatives. The leading word is one of four and the
#: rank term is eight things, including three that are a monster's role
#: rather than a trap's rank.
_OBJECT_STAT = re.compile(
    r"\b(Object|Trap|Terrain|Hazard)\s+Level\s+(\d+)\s*([A-Za-z ]{0,24}?)\s*"
    r"XP\s+([\d,]+)"
)

#: `HP n`, with the qualifier that says the number is not a total.
#:
#: The negative lookahead is load-bearing: without it the qualifier capture
#: runs straight into the defence run that follows, and `HP 5 per square`
#: stores its qualifier as `per square ac 5` -- the defence number pulled
#: into a text column, where nothing would ever look for it. Measured: 4 of
#: the 8 qualified rows read that way before the lookahead was added.
_OBJECT_HP = re.compile(
    r"\bHP\s+(\d+)"
    r"((?:\s+(?:per|in each of|for each))"
    r"(?:\s+(?!AC\b|Fortitude\b|Reflex\b|Will\b)[A-Za-z]+)+)?",
    re.I,
)

#: How far after the header an `HP` still belongs to the stat line.
#:
#: **The bound is what separates the entity from its parts**, so it is a
#: measurement and not a guess: of the 69 blocks printing an `HP` anywhere
#: after the header, 67 are within 100 characters and the other two are 950
#: and 1,400 away -- in a countermeasure sentence, giving hit points to a
#: destructible component. An unbounded search stores a turret's hit points
#: as the trap's, which is exactly the conflation `#955` spent a comment
#: taking apart.
_STAT_LINE_WINDOW = 120


def _object_stat_lines(out: sqlite3.Connection) -> tuple[int, int]:
    """Hit points for the traps the page prints as objects. #955.

    Returns `(stored, level_agreements)`. The second is the control: the
    stat line's printed level against `trap.level`, which a different parse
    already filled, so a reading that drifts onto the wrong line shows up as
    that number falling rather than as a count that merely gets smaller.

    **A post-pass because it reads `trap.spec`**, which `_traps` has to have
    written first, and the same reason `_disable_split` below is one.
    """
    stored = agree = 0
    rows = out.execute(
        "SELECT ref, level, spec FROM trap WHERE spec IS NOT NULL"
    ).fetchall()
    for ref, level, spec in rows:
        head = _OBJECT_STAT.search(spec or "")
        if head is None:
            continue
        found = _OBJECT_HP.search(
            spec[head.end():head.end() + _STAT_LINE_WINDOW]
        )
        if found is None:
            continue
        each = " ".join((found.group(2) or "").split()) or None
        out.execute(
            "UPDATE trap SET hp = ?, hp_each = ? WHERE ref = ?",
            (int(found.group(1)), each, ref),
        )
        stored += 1
        if level is not None and int(head.group(2)) == level:
            agree += 1
    return stored, agree


_HP_FIRST = re.compile(r"(?<![.\d])\b(?:HP|hit points)\s+(\d+)|\b(\d+)\s+(?:hp|hit points)", re.I)
_TYPED = re.compile(
    r"(\d+)\s+(?:to\s+)?(all\s+damage(?:\s+types)?\s+(?:but|except|other than)\s+[a-z]+"
    r"(?:(?:,\s*|,?\s+and\s+)[a-z]+)*|(?:[a-z]+(?:,\s*|,?\s+and\s+)?)+)", re.I)
_PLAIN = re.compile(r"Detect\s*:?\s*automatic|\bNo\s+(?:Perception\s+)?check\s+is\s+"
                    r"(?:necessary|required|needed)", re.I)


def _kinds_said(words: str) -> list[str]:
    """The damage types some words name: "all but fire" is every one but fire."""
    kinds = [k for k in _KIND.split("|") if k != "lighting"]
    every, *spared = re.split(r"\b(?:but|except|other than)\b", words.lower())
    if spared:
        return [k for k in kinds if not re.search(rf"\b{k}\b", spared[0])]
    return ["all"] if re.search(r"\ball\b", every) else [
        k for k in kinds if re.search(rf"\b{k}\b", every)]


def _trap_body(spec: str) -> dict | None:
    """The first thing on a trap's card with an AC and hit points. #2076."""
    text = " ".join(spec.split())
    for ac in re.finditer(r"\bAC(\s*(?:/|and)\s*(?:Ref\w*|other defenses))?"
                          r"(?:\s+defenses?)?(?:\s+of)?\s*(\d+)", text):
        # Its own sentence, or in a stat block everything up to the actions. The `HP` is
        # before the `AC` there, and after it in a sentence.
        block = re.search(r"\bHP\s+\d+[^.]{0,60}$|\bHP 1; a missed attack never damages"
                          r"[^.]*\.\s*$", text[max(0, ac.start() - 90):ac.start()])
        rest = re.split(r"\bSpeed\b|\bTraits\b|\b(?:Standard|Minor|Move|Triggered) Actions\b"
                        r"|\bCountermeasures\b|\bTrigger\b" if block else
                        r"\)|\.(?:\s|$)", text[ac.end():])[0][:420]
        hp = _HP_FIRST.search(block[0]) if block else _HP_FIRST.search(rest)
        if hp is None:
            continue
        said: dict = {"hp": int(hp[1] or hp[2]), "ac": int(ac[2])}
        both = ac[1] or ""
        other = re.search(r"\b(?:other\s+defenses(?:\s+of)?|Defenses|Def)\s*:?\s*(\d+)", rest, re.I)
        for key, word in (("fort", "Fort"), ("ref", "Ref"), ("will", "Will")):
            one = re.search(rf"\b{word}\w*(?:\s+defense of)?\s*(\d+)", rest)
            said[key] = (int(one[1]) if one else int(other[1]) if other else int(ac[2])
                         if "other" in both or ("Ref" in both and key == "ref") else None)
        for key in ("resist", "vulnerable"):
            part = " ".join(re.findall(rf"\b{key}\s+(\d[^;()]*?)(?=;|$|\bimmune\b|"
                                       r"\bvulnerable\b|\bresist\b|\bhp\b)", rest, re.I))
            said[key] = {kind: int(n) for n, words in _TYPED.findall(part)
                         for kind in _kinds_said(words)}
        out = re.search(r"\bimmune\s+(?:to\s+)?([^;()]*?)(?=;|$|\bvulnerable\b|\bresist\b"
                        r"|\bhp\b)", rest, re.I)
        said["immune"] = [w for w in (re.sub(r"^and\s+", "", x.strip().lower())
                                      for x in out[1].split(",")) if w] if out else []
        # "all damage except force and radiant": the types it does leave out.
        for w in [w for w in said["immune"]
                  if re.match(r"all\b.*\b(?:but|except|other than)\b", w)]:
            said["immune"] += _kinds_said(w)
        # "a missed attack never damages" it.
        said["no_miss"] = "missed attack never damages" in text[max(0, ac.start() - 90):ac.start()]
        return said
    return None


def _trap_bodies(out: sqlite3.Connection) -> None:
    for ref, spec in out.execute("SELECT ref, spec FROM trap WHERE spec IS NOT NULL").fetchall():
        body = _trap_body(spec)
        out.execute("UPDATE trap SET body = ?, plain = ? WHERE ref = ?",
                    (json.dumps(body) if body else None,
                     1 if _PLAIN.search(" ".join(spec.split())) else None, ref))


def _disable_split(out: sqlite3.Connection) -> tuple[int, int]:
    """Of the blocks with no stored disable pair, how many print none at all.

    **The two NULL cases, told apart.** `disable_dc` is NULL both for a
    trap the page gives no way to disable and for one printing several
    where it does not say which governs, and a reader collapsing those
    would conclude the second kind cannot be disabled. That is the same
    distinction `trap.perception_dc` and `trap.initiative` both insist on
    in their own notes, and it is counted here rather than asserted so the
    build report can state it.

    Re-derived from the stored spec rather than remembered from the loop,
    so the number cannot drift from the text the column was read out of.
    """
    none = many = 0
    for spec, dc in out.execute("SELECT spec, disable_dc FROM trap"):
        if dc is not None:
            continue
        hits = list(_countermeasure_pattern().finditer(spec or ""))
        said = 0
        for i, hit in enumerate(hits):
            stop = hits[i + 1].start() if i + 1 < len(hits) else len(spec or "")
            if _DISABLES.search(_SENTENCE.split(
                    (spec or "")[hit.end():stop], 1)[0]):
                said += 1
        if said:
            many += 1
        else:
            none += 1
    return none, many


def _rules_conditions(
    source: sqlite3.Connection, out: sqlite3.Connection
) -> int:
    """The glossary's printed condition names, for the reconciliation. #1001.

    A name list and nothing else -- see the column's own note for why the
    bodies are not stored. Keyed by a `rc:` ref off the glossary id so the
    row is addressable, the way every other imported row is.

    **Refuses to write a fragment**, the same rule `_rules_tables` states:
    the printed list is 18 and a count that is not 18 means the glossary's
    own categorisation moved, in which case a reconciliation against a
    partial list would pass while missing exactly the entries that went.
    """
    rows = source.execute(
        "SELECT ID, Name FROM Glossary "
        "WHERE Category = 'Rules' AND Type = 'Rules Condition'"
    ).fetchall()
    named = [(r["ID"], str(r["Name"]).strip()) for r in rows
             if str(r["Name"] or "").strip()]
    if len(named) != 18:
        print(
            f"  rules_condition: the glossary lists {len(named)} printed "
            f"conditions where 18 were measured, so nothing is stored -- a "
            f"partial list would let `rules.py` reconcile against a fragment "
            f"and pass. #1001."
        )
        return 0
    out.executemany(
        "INSERT OR REPLACE INTO rules_condition VALUES (?, ?)",
        [(f"rc:{i}", name) for i, name in named],
    )
    return len(named)


def _rules_tables(source: sqlite3.Connection, out: sqlite3.Connection) -> tuple[int, int]:
    """Read the two printed rules tables out of the glossary.

    **Read, never derived**, which is the rule `dc.py` already states for
    the first of them and has the measurement behind: the easy column goes
    8, 9, 9, 10, 10, 11, 11 -- a half-level step with its own rounding --
    and hard drifts from +7 over moderate at level 1 to +10 at level 30. A
    formula reproducing the first six rows would be wrong by three
    somewhere in paragon with nothing to notice it.

    Both entries flatten to one long line of numbers in a fixed column
    order, so the parse is "take the integers after the header and walk
    them in fours" rather than anything structural. That is brittle against
    a changed printing and **says so loudly**: a row count that is not 30,
    or a complexity count that is not 5, writes nothing and reports it,
    because a half-read rules table is worse than an absent one -- the
    reconciliation gate would then compare a hand copy against a fragment
    and pass.

    The complexity entry's *Advantages* column is stored even though
    `COMPLEXITY` drops it. A column nothing reads is normally this tree's
    definition of a mistake; here it is the opposite, because the printed
    table has four columns and the hand copy keeps three, and the stored
    column is what makes that visible.
    """
    def plain(html: str) -> str:
        body = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", html or "")
        body = re.sub(r"(?s)<[^>]+>", " ", body)
        return " ".join(body.replace("&nbsp;", " ").split())

    def entry(name: str) -> str:
        row = source.execute(
            f"SELECT Txt FROM {_VOCABULARY_TABLE} WHERE Name = ?", (name,)
        ).fetchone()
        return plain(row[0]) if row else ""

    dc_rows = 0
    text = entry(_RULES_DC_ENTRY)
    if "Hard" in text:
        body = text.split("Hard", 1)[1].split("Published", 1)[0]
        nums = [int(n) for n in re.findall(r"\d+", body)]
        quads = [tuple(nums[i:i + 4]) for i in range(0, len(nums) - 3, 4)]
        # 30 levels or nothing. See the docstring.
        if len(quads) == 30 and [q[0] for q in quads] == list(range(1, 31)):
            out.executemany(
                "INSERT INTO rules_dc VALUES (?,?,?,?)", quads
            )
            dc_rows = len(quads)

    cx_rows = 0
    text = entry(_RULES_COMPLEXITY_ENTRY)
    if "Typical DCs" in text:
        body = text.split("Typical DCs", 1)[1].split("Published", 1)[0]
        # `Advantages` prints an em dash at complexity 1 and 2, so the row
        # is "1 4 - 4 moderate" and a bare integer walk would shift every
        # column left by one. Matched per row instead, with the dash as a
        # first-class alternative to a number.
        each = re.finditer(
            r"(\d+)\s+(\d+)\s+(\d+|[-\u2013\u2014])\s+"
            r"(\d+)\s+moderate(?:\s*,\s*(\d+)\s+hard)?",
            body, re.I,
        )
        found = []
        for m in each:
            adv = m.group(3)
            found.append((
                int(m.group(1)), int(m.group(2)),
                int(adv) if adv.isdigit() else 0,
                int(m.group(4)), int(m.group(5) or 0),
            ))
        if len(found) == 5 and [f[0] for f in found] == [1, 2, 3, 4, 5]:
            out.executemany(
                "INSERT INTO rules_complexity VALUES (?,?,?,?,?)", found
            )
            cx_rows = len(found)
    return dc_rows, cx_rows


def _other_names(
    source: sqlite3.Connection,
    out: sqlite3.Connection,
    names: dict[str, dict[str, str]],
) -> int:
    """Index every printed name the project does not import as content.

    `leaks.py` and `scrub` both work off `localization/names.json`, so a
    name that is in the compendium and not in that file is invisible to
    both -- it cannot be swapped out of a spec and cannot be reported if
    it reaches the tree. Rituals, deities, paragon paths and the rest are
    exactly that: nothing here will ever be a row, and all of them are
    named inside rows that are.

    They go in with a ref and no table of their own, because nothing will
    ever look one up -- the ref exists so that a spec can say "a name was
    here" without saying which.
    """
    seen = 0
    for n, table in enumerate(_ALIAS_TABLES):
        for row in source.execute(f"SELECT ID, Name FROM {table}"):
            name = (row["Name"] or "").strip()
            if len(name) < 3:
                continue
            spell = _ALIAS_REFS.get(table)
            ref = spell(row["ID"]) if spell else f"x{n}_{row['ID']}"
            # **`setdefault` on the NAME, not on the entry**, and that one
            # word is `#1116`. An importer that has already written
            # `names.setdefault(ref, {})["rules_text"] = prose` created the
            # key, so `setdefault(ref, {...})` saw it present and the name
            # was **never recorded** -- silently, for every row that
            # importer touched.
            #
            # Measured when `#454`'s deity import did exactly that: all
            # 134 `x1_` entries came out with prose and no name, the scrub
            # had nothing to substitute, and printed names went into
            # `game.db` -- `x2_151.spec` and `rt:r26-t2.spec` both carried
            # a name in full where they had carried `x1_10`. Ten tables
            # moved with identical row counts.
            #
            # `_poisons` already knew and wrote the two lines by hand. The
            # trap is **removed** here rather than documented, because the
            # call site looks complete either way and three of the eleven
            # alias tables now have importers with more queued. A row that
            # already has a name keeps it.
            names.setdefault(ref, {}).setdefault("name", name)
            seen += 1
    return seen



#: A sub-option's ref: a race's, as `item.sub_option_lines` mints them, and a class
#: feature's, as `_sub_features` does.
#:
#: **Both, because the argument for one is the argument for the other.** This was
#: the race pattern alone, and nothing widened it when class features arrived --
#: so `cf:ranger-f0`'s entire spec was "choose one of the following <kind>s and
#: gain its benefit:" followed by **five printed names**, with the five refs that
#: are the answer appearing nowhere. 50 specs across 6 tables were in that state.
#: #439.
#: **And a sub-option may hang off a card**, not only off a feature.
#: `cf:warlock-f1c12` prints its two pact boons inside the card, so
#: their refs carry the card ordinal -- `...-f1c12s0` -- and the old
#: pattern needed `s<N>` straight after `f<N>`, so it matched neither
#: and `_swap_sub_options` left both printed names in the spec. #897.
#: A companion's own named ability, minted by `_companion_abilities`.
#: Scoped out of the general swap for every table but the two that can
#: mean one -- see the guard in `_cross_reference_rest`. `#1682`.
_COMPANION_POWER = re.compile(r"comp:\d+a\d+")


_SUB_OPTION = re.compile(r"rt:r\d+-s\d+|cf:[a-z0-9-]+-f\d+(?:c\d+)?s\d+")


#: **Names a spec genuinely cites that no vocabulary test can reach**, read
#: one at a time and keyed on refs so this list holds no printed name.
#:
#: `(the spec's ref, the refs whose names it prints)`.
#:
#: **Why a list and not a rule.** `#506` is `f1411`, which prints three
#: weapon names where its sibling `f1415` prints two refs. All three
#: weapons exist as rows with names, and neither feat page links them by
#: id, so both go through name matching -- and the three fall between the
#: two doors:
#:
#:     identifies         waives them, two ordinary words
#:     _uniquely_owned    refuses them, `len(low.split()) > 2`
#:
#: One of the three, `w3667`, is **not uniquely owned** -- a monster
#: ability shares its printed name -- so it is deliberately absent below
#: and stays prose. The page does not say which is meant and nor can this.
#:
#: **The rule I tried first, and the measurement that killed it.** Lower
#: the word floor to two and require one word the *trusted* sources do not
#: know -- dictionary, engine enums, `RULES_TERMS`, without the
#: compendium-frequency source that #337 records as handing proper nouns
#: over as English. Measured corpus-wide:
#:
#:     candidates                              3,929 names
#:     swaps it would make                        34
#:     after stemming plurals and possessives     12
#:     of those, genuine                           2
#:
#: 32 of the first 34 were dictionary-coverage artefacts -- `shadows`,
#: `bones`, `arcs`, `bolts`, `preserver's`: the dictionary holds the
#: singular. Stemming fixes those and leaves the two that matter:
#:
#:     `i270`      6 swaps, from feats saying a character may wield that
#:                 **class of implement** -- in the plural, and the phrase
#:                 is the category rather than the one item that shares its
#:                 printed name. The `i192` shape from `#340`.
#:     `m4616a0`   3 swaps, from rows granting that **mechanic with a
#:                 value** -- the untrusted token is the number, and the
#:                 phrase is the rule rather than one creature's ability.
#:
#: Both described rather than quoted, because quoting either prints the name
#: of a ref this note also cites and `leaks.py --cited` reds on exactly
#: that -- correctly, and it caught me here. Third time in one session that
#: the prose explaining the names rule was where I broke it.
#:
#: So 2 of 12, and the discriminator is not in the words -- the same
#: conclusion `#340` reached about its own two-word residual, by a different
#: route. A 17% swap is a bad pointer nine times in ten, and this file has
#: settled that trade the other way twice: a wrong ref is not visibly wrong.
#:
#: Shrinks when a rule can be shown to cover an entry, never grows without
#: the sentence being read. #506.
#: **Keyed `(table, ref)`, because the three `#340` entries are in three
#: different tables.** #506 needed one and `feat` was hardcoded; widening it
#: once is cheaper than a second list with the same argument behind it.
_HAND_SWAPS: dict[tuple[str, str], tuple[str, ...]] = {
    ("feat", "f1411"): ("w3670", "w3666"),
    # **`#340`'s last three**, each read in its own sentence and each one a
    # position no test can decide. They are what is left after six citing
    # positions landed, and the reason they are a list is measured:
    #
    #   a phrase before a parenthesised *see* looks like the most generally
    #   useful position in the corpus and is **6 of 8** -- and the two wrong
    #   ones read "(see below)" exactly as two of the right ones do. What
    #   separates them is whether the thing described below has a ref of its
    #   own, which is not a question about position.
    #
    # So: hand-read, with the sentence quoted on `#340` rather than here,
    # because quoting it here would print the name of a ref this entry
    # cites -- which is what `--cited` reds on and what it caught in the
    # note above.
    ("terrain", "x2_55"): ("x2_56",),
    ("item_block", "i2693x1"): ("b:c128-3",),
    ("feat", "f2269"): ("x8_323",),
}


#: A capitalised run **inside one line**. The bound is the whole trick:
#: `\s` matches a newline, so an unbounded run joins the last word of one
#: printed line to the first of the next -- and `identifies` then believes
#: the pair because it is two words. Measured, that mistake reported **239
#: runs and 6,151 occurrences**, the commonest being the end of a usage line
#: meeting the start of an attack line at 2,211. Confined to a line: 28.
#: A 220x over-report from one `\s`. #929.
_CAPS_RUN = re.compile(r"\b([A-Z][a-z']+(?:[ \t]+[A-Z][a-z']+)*)\b")


def _census_the_sanitiser_sees() -> list[str]:
    """The `common_word` rows `sanitise.vocabulary()` can read, right now.

    **A deliberate duplicate of four lines in `sanitise.vocabulary()`**, which
    normally would be the wrong thing to write. It is right here because the
    question is *what does that function see*, and the only honest way to
    answer it is to take the same route: its own `db.game()` connection,
    which during a build is a second connection to a database whose rows are
    still inside the writer's transaction.

    Calling `vocabulary()` itself would answer a different question -- it
    unions four sources and returns 234,574 words with the census absent, so
    the number would move with the dictionary rather than with the thing
    being measured. Asking the census arm alone is what makes `0` mean
    something.

    Returns a list rather than a set, so the count is of rows read and cannot
    be flattened by two sources happening to agree. #1018.
    """
    import contextlib

    with contextlib.suppress(Exception):
        from combat_engine.db import game

        return [r["word"] for r in game().execute("SELECT word FROM common_word")]
    return []


def _unindexed_names(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """A proper name in a monster spec that no ref can be swapped for.

    **The body an author is told to copy from was not safe to copy from.**
    `#530` made the glossary briefs safe on the ground that "the card text
    itself is unchanged -- still refs -- so the body stays safe to copy
    from", and a capitalised name with no ref anywhere in the compendium
    broke that: it survives every swap because there is nothing to swap it
    for, and `leaks.py --cited` cannot see it either, because that pass asks
    whether a file prints the name of a ref **it also cites** and this name
    has no ref to cite.

    So it gets an opaque token, which is the same answer the race arm
    already gives a name whose ref points somewhere else: the author is told
    a name was here and is offered nothing false to write against. Keyed on
    the row and the occurrence rather than on a ref, because there is no ref
    -- numbered by order of appearance, which is deterministic from the page
    and is the convention `item.sub_option_lines` states for the same
    reason.

    **A post-pass, like `_swap_sub_options` and `_hand_swaps`.**
    `monster.parse` has no `names` in scope -- it returns a `Monster` -- and
    this needs both the written specs and the whole index, neither of which
    exists while a single stat block is being read.

    **The blast radius was measured before this was written**, which `#929`
    required and which is the only reason it is this small:

        13,757 monster_power specs
            12 names believed, 28 occurrences across 27 specs
             0 of the 12 is anything but a single word no dictionary holds

    One of them was a **skill** -- `identifies` called it a proper name
    because `vocabulary()` reached every enum and not `SKILLS`, which is a
    plain list. Fixed at the source instead: a name is not the right answer
    to a missing vocabulary entry.

    **The first build minted 13 against the probe's 12, and the probe was
    the one that was right** -- which is worth recording, because the
    standing rule here is the other way round and that rule is what made the
    disagreement worth chasing rather than explaining away. The thirteenth
    was the `common_word` blindness the note below this one is about: a
    mechanical word, tokenised inside `m6674a6`'s card.

    **Discovery and substitution are separate walks, because a name is
    recognised in one row and printed in three.** The first draft did both in
    one pass, per row, and `leaks.py --specs` went red naming `m4011a2` and
    `m4011a5`: the name `m4011a6` had just been given a token is printed by
    both siblings at the **start** of a line, where the sentence-initial
    guard above declines to call a capitalised word a name -- correctly, since
    at that position it cannot tell. So the guard decides what is a name and
    the substitution then applies every name found to every spec, which is
    the only arm that can reach a sentence-initial occurrence. The same
    two-phase shape, and for the same reason, as `by_name` above.

    Scope is `monster_power` on both walks. The 12 were measured there and
    nowhere else, so applying them to the other 14 spec tables would be an
    unmeasured substitution over 12,000 rows to no known end.
    """
    from .sanitise import identifies, scrub, vocabulary

    # **`census=False` states what this call already gets**, and the union
    # below is what makes this caller the strict one. Spelled out since
    # `#1018`: asking for the census here and relying on it coming back empty
    # would make the next line look like a belt-and-braces top-up rather than
    # the only thing supplying it.
    rules = vocabulary(census=False)
    # **`vocabulary()` cannot see the `common_word` table during a build, and
    # that cost a corrupted card.** Its fourth source is "every word
    # appearing on at least a handful of compendium pages" -- and it reads
    # that through `db.game()`, which opens its *own* connection to
    # `data/game.db`, while `_common_words` has only written the rows into
    # `out`'s open transaction. So the arm comes back empty here and
    # `identifies` is asked the question with a quarter of the vocabulary
    # missing.
    #
    # Measured: exactly one of the thirteen names this pass minted a token
    # for is in `common_word` -- a mechanical word, tokenised inside
    # `m6674a6`'s card, which is the silent-corruption failure `#929`'s
    # third comment named as the residual risk of the whole approach. It is
    # also why a probe over the *committed* database counted twelve and the
    # build minted thirteen.
    #
    # Read off the writer, which is the only connection that holds them.
    rules |= {w for (w,) in out.execute("SELECT word FROM common_word")}
    rows = out.execute(
        "SELECT ref, spec FROM monster_power WHERE spec IS NOT NULL"
    ).fetchall()
    tokens: dict[str, str] = {}
    minted: dict[str, int] = {}
    for ref, spec in rows:
        for line in (spec or "").splitlines():
            for m in _CAPS_RUN.finditer(line):
                run = m.group(1)
                # Sentence-initial is grammar rather than a name, and the
                # colon case matters: a clause label opens a line.
                before = line[:m.start()].rstrip()
                if not before or before[-1] in ".!?:;":
                    continue
                low = run.lower()
                if low in rules or run in tokens:
                    continue
                if not identifies(low, [], rules):
                    continue
                # Named for the row it was first read on, so the token is
                # traceable to a card a reader can go and look at. There is
                # no ref to name it after -- that is what this pass is for.
                tokens[run] = f"x_{ref}_{minted.get(ref, 0)}"
                minted[ref] = minted.get(ref, 0) + 1
    if not tokens:
        return 0
    for ref, spec in rows:
        fixed = scrub(spec, tokens)
        if fixed == spec:
            continue
        out.execute(
            "UPDATE monster_power SET spec = ? WHERE ref = ?", (fixed, ref)
        )
    for printed, token in tokens.items():
        # The name goes to the localisation, which is the only place it may
        # live -- so the token resolves to something for a reader with the
        # file and to nothing for anybody else.
        names.setdefault(token, {"name": printed})
    return len(tokens)


def _hand_swaps(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """Swap the names in `_HAND_SWAPS`, which no test can reach.

    A post-pass for the reason `_swap_sub_options` is one: it needs the
    whole name index, which does not exist earlier.

    **Refuses an entry it cannot act on**, rather than passing quietly. A
    ref whose name is absent from the index, or a spec that does not print
    it, means the list has gone stale against a rebuild -- and a hand list
    that silently stops applying is the failure mode every baseline in this
    tree is written to avoid.
    """
    from .sanitise import scrub

    swapped = 0
    for (table, ref), owners in _HAND_SWAPS.items():
        if table not in SPEC_TABLES:
            raise AssertionError(
                f"_HAND_SWAPS names table {table!r}, which is not one of the "
                f"{len(SPEC_TABLES)} registered spec tables."
            )
        row = out.execute(
            f"SELECT spec FROM {table} WHERE ref = ?", (ref,)
        ).fetchone()
        if row is None:
            raise AssertionError(
                f"_HAND_SWAPS names {table}.{ref}, which this build has no "
                f"row for. The list is stale -- read the card and fix it, "
                f"never drop the entry to make this pass."
            )
        spec = row[0] or ""
        mapping = {}
        for owner in owners:
            printed = (names.get(owner) or {}).get("name", "")
            if not printed:
                raise AssertionError(
                    f"_HAND_SWAPS wants {owner}'s name swapped into {ref} "
                    f"and the index has no name for it."
                )
            # **Already a ref means applied, not spent**, and getting that
            # backwards made both of this function's guards untestable: run
            # against a built database rather than a fresh spec, the swap
            # has happened, the printed name is gone, and "the entry is
            # spent" fired on a *success*. Two plants both raised on that
            # instead of on what they planted, which is the
            # break-did-not-apply trap -- a guard that always fires is the
            # same as no guard.
            if owner in spec:
                continue
            if printed.lower() not in spec.lower():
                raise AssertionError(
                    f"{ref}'s spec prints neither {owner}'s name nor its "
                    f"ref, so this entry is spent. Take it out and say so."
                )
            mapping[printed] = owner
        fixed = scrub(spec, mapping)
        if fixed != spec:
            out.execute(
                f"UPDATE {table} SET spec = ? WHERE ref = ?",
                (fixed, ref),
            )
            swapped += len(mapping)
    return swapped


def _swap_sub_options(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """Swap a "choose one" label out of every other table's spec.

    Races and class features both, and the second half is #439: a class feature's
    sub-options carry a ref each and 50 specs went on printing their names -- 25
    of them a parent feature listing its own children, which is the one thing a
    brief must not do and the one thing nothing reported.

    **Nothing reported it, and neither the checker nor `identifies` is wrong.**
    40 of the 41 names involved are two or three ordinary English words, which
    `identifies` waives deliberately; and both halves skip a candidate whose ref
    is a prefix of the row's or the reverse, which is right for a card reprinting
    its parent's heading and is exactly what lets a parent print its children.
    Which is why a direct mapping is the fix and not a wider test.

    `item.races` swaps them inside the race's own spec, but **the powers pass has
    already run by then** and the feats pass scrubs its own text, so the 10 feats
    and 4 powers that name a sub-option kept the printed label. A post-pass, the
    way `_cross_reference_rest` is one and for the same reason: the index does not
    exist earlier.

    **A direct mapping rather than `identifies`, and that is the point.** Two of
    the 16 labels are single words the corpus has already earned as ordinary
    English -- each is used on 14 pages, over `COMMON_IN` -- so an
    identifies-gated swap would leave exactly those two in place while swapping
    their eleven siblings, which is the inconsistency #311 was about one level up.

    **"The map is exact and needs no judgement" was the over-claim, and
    `#1397` is right about it**: the map is a `dict` keyed on the printed
    **name**, so a label two refs claim keeps one and drops the other
    silently. It is exact about the *spelling* and makes a judgement about
    the *referent*.

    What that costs today is **nothing**, measured rather than assumed:

        sub-option labels                                   362
          claimed by more than one ref                       23
          claimed ACROSS KINDS                                0
        specs citing either member of one of the 23 pairs      0

    All 23 are the documented benign shape -- the hunter/scout and
    binder/hexblade two-build reprints, which are the same printed
    sub-options under two builds -- and the 15 cross-kind collisions
    `#1397` measured are gone. With no spec citing either member, the
    drop has no live instance.

    So this stays a `dict`, with the claim corrected rather than the code:
    the narrowing `_pick(ref, cls)` would give it is already written and
    is one call away if a spec ever cites one.
    """
    from .sanitise import scrub

    mapping = {
        row["name"]: ref
        for ref, row in names.items()
        if _SUB_OPTION.fullmatch(ref) and row.get("name")
    }
    if not mapping:
        return 0
    # **Every table that carries a spec.** The first version excluded
    # `monster_power` and `trap` on the theory that a stat block saying the same
    # words means a creature's own attack rather than a character's racial
    # option. Camille's reading is that there is no other sense -- a dragon
    # breath *is* the one racial power -- and the data agrees: **zero**
    # word-bounded matches in either of those tables, so the exclusion bought
    # nothing and left the narrower scope to go stale against a later build.
    #
    # Not a substring hazard, which is worth saying because it looks like one:
    # `scrub` anchors on `\b`, so "the dragon breathes" is untouched. Checked
    # after the fact -- zero corrupted substitutions across every table.
    swapped = 0
    for table in SPEC_TABLES:
        rows = out.execute(f"SELECT ref, spec FROM {table}").fetchall()
        for ref, spec in rows:
            if not spec:
                continue
            clean = scrub(spec, mapping)
            if clean != spec:
                out.execute(
                    f"UPDATE {table} SET spec = ? WHERE ref = ?",
                    (clean, ref),
                )
                swapped += 1
    return swapped


def _uniquely_owned(low: str, holders: dict[str, int]) -> bool:
    """Is this name printed by exactly one row, and long enough to believe?

    **The second door into the swap index, and it exists because the two
    halves of this arrangement were counting words differently.**
    `identifies` strips function words before measuring -- "from the shadows"
    is one idea, not three -- and then refuses a phrase of fewer than three
    *content* words whose every word is ordinary rules vocabulary, on the
    sound argument that "two ordinary words in a row is chance".

    `leaks.py --specs` asks a different question: a phrase of more than two
    words **counting all of them** that resolves to exactly one ref. So a
    name of the shape *<rules word> of the <rules word>* is three or four
    words to the gate and two content words to `identifies` -- flagged by
    one and never offered to the other.

    Measured over `UNSWAPPED_BASELINE`, that disagreement **is** the debt:

        raw  non-stop  every word a rules term   rows
          3         1                     True      4
          3         2                     True     41
          4         2                     True      6

    51 of the 60, one shape. The remaining nine are a `RULES_TERMS` hit (8,
    all one class feature) and one `weapon_names()` hit.

    **Uniqueness is the evidence `identifies` does not have.** It judges a
    phrase on its words alone, which is all it can do -- it is handed one
    name. Here the whole corpus is in hand: a three-word phrase of ordinary
    words printed by **exactly one** row out of twenty-six thousand is not
    the coincidence `identifies` is guarding against, and a spec printing it
    is showing an author a name. Where it *is* a coincidence the cost is a
    bad pointer, and this file has already settled that trade twice over --
    "a leak is worse than a bad pointer, it is the thing this project may
    not do".

    Counted on both apostrophe spellings for the reason the keys are, so a
    possessive name is not two different owners.
    """
    return holders.get(low, 0) == 1 and len(low.split()) > 2


#: The trait ref in an item's printed Requirement. Anchored on "racial
#: trait" because the sentence is formulaic across all 15 -- "You must have
#: the <trait> racial trait to use this item" -- and anchoring on the ref
#: alone would also match a Property that merely mentions one.
_TRAIT_REQ = re.compile(r"\b(rt:[A-Za-z0-9:_-]+?)\s+racial trait\b")


#: The armour kinds `combat_engine.armour` prices. Six, and they are the
#: whole printed vocabulary -- a stat block saying "chainmail" means `chain`.
_ARMOUR_WORDS = ("plate", "scale", "chain", "hide", "leather", "cloth")

#: The implement families a stat block names. A printed line names the
#: family either on its own or followed by the word `implement`, so the
#: match is a containment test rather than an equality one.
#:
#: **No example here, deliberately.** The first draft quoted one to make
#: the two shapes concrete and `leaks.py` caught it in the same run that
#: built this column: the phrase is the printed name of `i178`, so the
#: sentence explaining the parse was itself the leak. Same trap the root
#: `CLAUDE.md` records against its own prose.
_IMPLEMENTS = ("holy symbol", "ki focus", "staff", "wand", "rod", "orb",
               "totem", "tome")

#: The four printed ammunition nouns. Plurals and counts are stripped
#: before the match, so "20 arrows" and "arrow x20" both land on `arrow`.
_AMMO = ("arrow", "bolt", "bullet", "shuriken")

#: `Equipment : <list> . Published in ...` -- the trailing citation is part
#: of the same text node, so the pattern stops at it rather than carrying
#: a book name into the column.
_EQUIPMENT = re.compile(
    r"Equipment\s*:\s*(.{1,240}?)(?:\s*\.?\s*Published|$)", re.I | re.S)


def _immune_names(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """Swap a printed name in `monster.immune` for the ref it resolves to.

    `#1736`. This is the one vocabulary column the printed-name scrub never
    ran over, and it held **12 resolvable names across ~24 occurrences** --
    ten of them a row in this build's own `disease` table.

    Measured over all 3,142 rows carrying the column:

        46 distinct tokens
          23  the reader uses -- DamageType, Keyword or Condition
          23  the reader already ignores:
               12  a printed name that resolves to exactly one ref
                4  a vocabulary head behind a parenthesis   -- #1737
                5  a real immunity the vocabulary has no word for
                2  prose resolving to nothing              -- #1735

    **Why no gate saw it.** The tree-wide walk reads tracked *source*, not
    a database column. `--specs` reads the 16 `spec` columns and this is
    not one. `--ingest` **does** read this column, and its matcher is
    capitalisation-shaped while `_monster` lower-cases the clause before
    splitting it -- so the check asks for evidence the importer has
    already destroyed. That is the shape
    `scripts/CLAUDE.md` calls *"a check that passes over its own subject
    matter"*, arriving through the data rather than through the matcher.

    **Exactly one candidate, and the whole token.** A vocabulary column
    has no prose for a name to hide inside, so none of the positional
    arguments the `_cross_reference_rest` passes need apply here -- the
    token either *is* a printed name or is not. That also makes the test
    strictly safer than those passes: a phrase matching several refs is
    left alone rather than guessed at, which is the rule
    `leaks._one_real_owner`'s docstring says does **not** transfer to a
    scrub when the preference is a heuristic. Here there is no preference.

    **The engine loses nothing**, which is what makes this tier 2 and
    cheap. `content/loader.py` matches each token against three closed
    vocabularies and its own note reads *"a token this does not understand
    is ignored, never invented"* -- so all 24 occurrences were already
    dropped at read time. Writing a ref instead of a name changes no
    behaviour and makes the printed immunity *recoverable*, where prose
    never was.

    Two of the 12 resolve to a monster ability rather than a disease
    (`m993a2`, `m999a2`). Both are kept: the argument is that the token is
    a name, not that it is a disease, and narrowing to `x5_` would leave
    two names in the column for no reason the column can state.

    **The vocabulary wins over a name, and this guard is load-bearing
    rather than defensive.** `sleep` is an ordinary immunity word, it is
    also a printed power name, and it appears **37 times** in this column
    -- more than every real leak here put together. It survived the first
    draft only by accident, because it happens to carry three candidates
    and the uniqueness test declined it; a printing with one candidate
    would have turned 37 printed immunities into a ref the reader cannot
    use. So a token the reader's own three vocabularies recognise is never
    a name here, whatever the index says, and that is checked before
    uniqueness rather than after.

    Same shape as `#1732`'s category words and the same lesson -- a short
    ordinary word in a crowd of refs is a coincidence -- except that here
    it is live and measured rather than latent.

    **And the guard has no plant of its own today, which is said here
    rather than left for the next reader to rediscover.** Planted both
    ways against the harness over a copy of `game.db`:

        live                                20 swapped,  0 vocabulary lost
        guard removed                       20 swapped,  0 vocabulary lost
        guard removed AND uniqueness >= 1   63 swapped, 37 vocabulary lost

    So removing the guard alone changes nothing -- `sleep` is saved by the
    uniqueness test, not by this -- which is the *"a passing plant may be
    unreachable, not a weak assertion"* case and is why the paragraph
    above says "by accident". The second row is what the guard is for: it
    is the thing that still holds when uniqueness stops covering the word,
    and 37 is what that is worth.

    **What is left afterwards: one phrase, 6 occurrences**, declined for
    genuine ambiguity between an `x5_` disease row and an `x10_`
    cross-reference id. Left alone deliberately: the two ids differ in
    *number*, so the same-number alias collapse `leaks._one_real_owner`
    makes does not apply, and preferring one would be the heuristic this
    pass is built to avoid.
    """
    from combat_engine.engine.components import (
        Condition,
        DamageType,
        Keyword,
    )

    #: What the reader actually uses, so a token it understands is never
    #: treated as a name. Read from the engine's own enums rather than
    #: listed, because `content/loader.py` matches against exactly these
    #: three and a second copy of the list would drift from them.
    vocabulary = (set(DamageType._value2member_map_)
                  | set(Keyword._value2member_map_)
                  | set(Condition._value2member_map_))
    by_low: dict[str, list[str]] = {}
    for ref, entry in names.items():
        low = ((entry.get("name") or "").strip()).lower()
        if len(low) >= 3:
            by_low.setdefault(low, []).append(ref)
    swapped = 0
    for row_ref, raw in out.execute(
        "SELECT ref, immune FROM monster "
        "WHERE immune IS NOT NULL AND immune != ''"
    ).fetchall():
        try:
            tokens = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(tokens, list):
            continue
        out_tokens: list[str] = []
        moved = False
        for token in tokens:
            low = str(token).strip().lower()
            if low in vocabulary:
                out_tokens.append(str(token))
                continue
            # Normalised the way the names index is keyed -- the pages set
            # a curly apostrophe and half the lookups here use a straight
            # one. `holders`' own note in `_cross_reference_rest` records
            # what a single-spelling key cost there.
            candidates = (by_low.get(low)
                          or by_low.get(low.replace("\u2019", "'"))
                          or [])
            if len(candidates) == 1:
                out_tokens.append(candidates[0])
                swapped += 1
                moved = True
            else:
                out_tokens.append(str(token))
        if moved:
            out.execute(
                "UPDATE monster SET immune = ? WHERE ref = ?",
                (json.dumps(out_tokens), row_ref),
            )
    return swapped


def _monster_equipment(out: sqlite3.Connection) -> int:
    """Classify each stat block's printed `Equipment :` line. #1220.

    **The payoff is much wider than the five rows that asked for it.**
    `loader` spawned every creature with a bare `Gear()`, so `c.wielding`,
    `c.held` and `Gear.main` were permanently False for every monster, and
    `actions._loading` offers a reload only for a weapon in hand -- which
    is why `WeaponLoaded` had never fired for a monster and no monster row
    could recharge on one.

    Measured against the source before any of this was written, because
    `fixtures/triage.json` had the question open as *"needs the main
    session"*:

        compendium Monster rows            5,326
          print an `Equipment :` line     2,531     48%
          print a `Gear:` line                0
        in band (level <= 10) printing one 1,277

    **Only our own vocabulary is written, and that is the legal property
    rather than a tidiness one.** Each comma-separated entry is matched
    against `weapon.slug`, `_ARMOUR_WORDS`, light/heavy shield, `_AMMO`
    and `_IMPLEMENTS`; **anything matching nothing is dropped.** So a
    printed name cannot reach this column by construction -- the same
    argument `_slot`'s allow-list makes in this file's own header, and the
    opposite of writing a deny list. Measured: 4,689 entries classified,
    983 dropped, and the dropped ones are robes, cloaks, surcoats,
    adventurer's kits and potions.

    **Longest match wins among weapon slugs**, because `sword` and
    `bastard sword` are both slugs and a line naming the second must not
    be filed as the first. The same trap `#1234`'s background swap and
    `longest-first-is-not-enough` record from the other direction.

    Returns how many stat blocks got at least one entry.
    """
    slugs = {s.replace("-", " "): s
             for (s,) in out.execute("SELECT slug FROM weapon")
             if s}
    src = sqlite3.connect(f"file:{SOURCE}?mode=ro", uri=True)
    rows = 0
    try:
        for mid, txt in src.execute(
                "SELECT ID, Txt FROM Monster WHERE Txt LIKE '%Equipment%'"):
            found = _equipment_of(txt or "", slugs)
            if not found:
                continue
            out.execute("UPDATE monster SET equipment = ? WHERE id = ?",
                        (json.dumps(found), mid))
            rows += 1
    finally:
        src.close()
    return rows


def _equipment_of(txt: str, slugs: dict[str, str]) -> list[dict[str, str]]:
    """The classified entries of one stat block's equipment line.

    Separate from the walk above so the classification is testable without
    a build -- the parse-level harness `CLAUDE.md` asks for, which is how
    the 4,689/983 split was measured before the column existed.
    """
    plain = re.sub(r"<[^>]+>", " ", txt)
    line = _EQUIPMENT.search(plain)
    if not line:
        return []
    out: list[dict[str, str]] = []
    for raw in re.split(r"[,;]", line.group(1)):
        item = re.sub(r"\s+", " ", raw).strip().lower()
        # **The printed quantity, kept rather than stripped.** The page
        # prints it three ways -- `2 handaxes`, `arrow x20` and
        # `crossbow bolts (20)` -- and all three are a number this
        # project must not invent: `ammunition.MUNDANE` is 50 and is
        # Camille's supplied figure for a *character*, so using it for a
        # stat block would quietly overwrite what the block says.
        # Measured: 251 ammunition entries, and all but a handful carry
        # one of the three forms.
        # **Six forms, not three, and the other three were measured off
        # the column rather than guessed.** `#1690`: 14 of 198 imported
        # blocks carrying an ammunition entry came out `count 0`, and
        # every one of them prints the number in a shape the first three
        # do not reach:
        #
        #     quiver with 20 arrows      the count is mid-entry, on a
        #                                CONTAINER rather than the ammo
        #     x20 bolt                   the `xN` on the other side of
        #                                the noun
        #     bolts (20) coated in ...   the bracket form with the entry
        #     bolt x40 poisoned          continuing past it
        #
        # The last two are the same cause: the original pair anchored on
        # `$`, so an entry that says anything after the number lost it.
        # The anchors are gone and the forms are ordered so the stricter
        # ones still win -- `^(\d+)\s+` before `with (\d+)`, because
        # "2 handaxes" must not be read as a container.
        #
        # Measured at parse level over all 5,326 blocks, which needs no
        # rebuild: **2,336 carry an equipment line before and after**, and
        # the 20 that move are exactly the `count 0` ones gaining a
        # number. Every weapon, armour and implement classification is
        # byte-identical.
        count = 0
        for form in (r"^(\d+)\s+", r"^x\s*(\d+)\b",
                     r"\bwith\s+(\d+)\s+", r"\sx\s*(\d+)\b",
                     r"\((\d+)\)"):
            found = re.search(form, item)
            if found:
                count = int(found.group(1))
                break
        item = re.sub(r"^\d+\s+", "", item)
        item = re.sub(r"^x\s*\d+\s*", "", item)
        item = re.sub(r"\s*x\s*\d+\b", "", item)
        item = re.sub(r"\s*\(\d+\)", "", item)
        item = item.strip(" .")
        if not item:
            continue
        hit: dict[str, str] | None = None
        if "shield" in item:
            hit = {"kind": "shield",
                   "slug": "heavy" if "heavy" in item else "light"}
        elif any(a in item for a in _ARMOUR_WORDS) or "mail" in item:
            kind = next((a for a in _ARMOUR_WORDS if a in item),
                        "chain" if "mail" in item else "")
            if kind:
                hit = {"kind": "armour", "slug": kind}
        elif any(a in item for a in _AMMO):
            hit = {"kind": "ammo",
                   "slug": next(a for a in _AMMO if a in item),
                   "count": str(count)}
        elif any(i in item for i in _IMPLEMENTS):
            hit = {"kind": "implement",
                   "slug": next(i for i in _IMPLEMENTS if i in item)}
        else:
            # Longest first: `bastard sword` must beat `sword`.
            best = max((s for s in slugs if s in item), key=len, default="")
            if best:
                hit = {"kind": "weapon", "slug": slugs[best]}
        if hit is not None and hit not in out:
            out.append(hit)
    return out


#: The printed headings a trap card sets on their own line or in their own
#: type, and which arrive in one flattened run. `#1643`.
#:
#: Ordered longest-first so `Standard Actions` wins before `Attack`, and
#: closed by the page -- there is no seventh action category and no second
#: spelling of `Countermeasures`. A heading not in this list is left alone
#: rather than guessed at.
_TRAP_HEADINGS = (
    "Standard Actions", "Move Actions", "Minor Actions", "Free Actions",
    "Triggered Actions", "Opportunity Actions",
    "Countermeasures",
)


def _trap_layout(spec: str) -> str:
    """One trap's flattened card, with its printed headings back on their
    own lines.

    **18 specs fused four printed elements into one run** -- the Immune
    list, an action-category heading, the power's name slot and its usage
    -- so the boundary between a trap's defences and its first power was
    invisible to the only reader that matters: an authoring agent reads
    the spec and nothing else. `#1643`.

    **Applied where the spec is STORED and not where it is parsed**, which
    is the whole of the care this needs. `_traps` parses its four numbers
    and its countermeasure pairs out of the same flattened string, and
    `_until_next_label` bounds a clause with `rest.split("\n")[0]` -- so
    inserting a newline before parsing would truncate the `Immune`,
    `Resist` and `Vulnerable` captures at the first heading after them.
    The numbers come out first; this only touches what is written.

    A heading already at the start of a line is left alone, so this is
    idempotent and a page that already separates them is unchanged.
    """
    out = spec
    for heading in _TRAP_HEADINGS:
        out = re.sub(rf"(?<!\n)\s*\b{re.escape(heading)}\b", f"\n{heading}",
                     out)
    return out.strip()


#: Where a trap's printed Secondary Attack starts. `#1709`.
#:
#: Matched on `econdary Attack` so both the printed `Secondary Attack`
#: and a lower-case spelling are caught -- measured, 19 blocks either
#: way.
_SECONDARY_HEAD = re.compile(r"econdary Attack\b", re.I)

#: Where it stops. A secondary's own `Miss:` belongs to it, so the window
#: runs to the next SECTION rather than to the next sentence -- cutting at
#: `Miss:` would drop the half-damage clause the page prints for it.
_SECONDARY_STOP = re.compile(r"Countermeasures|Tertiary Attack", re.I)

#: Where a trap's PRIMARY attack stops being the primary attack. `#1709`.
#:
#: Three printed section headings, and all three are a boundary for the
#: same reason: a clause after one of them is not the Hit line's rider.
#:
#: **The escalation headings are not an afterthought -- they are a
#: measured correction.** Cutting only at `Secondary Attack` fixed seven
#: misattributed riders and introduced one: `t:477` prints *"Hit: The
#: target is dazed (save ends)"* with no burn at all, and then *"Second
#: Failed Saving Throw: ... takes ongoing 10 psychic damage (save ends
#: both)"*. Stored as the primary's rider that would lay a third-stage
#: escalation on the FIRST hit, which is strictly stronger than print.
_PRIMARY_STOP = re.compile(
    r"econdary Attack\b|First Failed Saving Throw|Second Failed Saving Throw",
    re.I)

#: `+N vs. DEFENCE`, which 19 of 19 secondaries print.
_SECONDARY_LINE = re.compile(
    r"\+\s*(\d+)\s+vs\.?\s+(AC|Fortitude|Reflex|Will)", re.I)

#: A secondary that is reached by its OWN action or trigger rather than by
#: the primary hitting. `#1709`.
#:
#: **Two of the nineteen, and they are not read.** `t:477`'s secondary is
#: an opportunity action with *"Trigger: An enemy enters the zone"* and
#: `t:524`'s is a free action on a triggering square. The three columns
#: here mean exactly one thing -- *the follow-up attack the primary's hit
#: causes* -- and filling them for a self-triggering secondary would have
#: `traps.fire` make an attack the page reaches another way entirely.
#:
#: Measured: 17 of 19 follow the primary. `#1709`'s own comment calls for
#: *"a marker rather than a fourth column for one row"*; it is two rows,
#: and leaving them NULL is that marker with nothing to go stale.
_SECONDARY_OWN_MOMENT = re.compile(
    r"Trigger\s*:|Opportunity Action|Free Action|Immediate", re.I)


def _trap_secondaries(out: sqlite3.Connection) -> int:
    """Fill the three `secondary_*` columns from each block's printed
    Secondary Attack. `#1709`.

    `terrain.arm` reads `attack`, `defence`, `damage` and `rider` -- the
    primary's four -- so a block printing a second attack had nowhere for
    it to come from and the clause was dropped. A trap is not a declared
    row, so **no instrument asks**: it is in no `never_refs`, no
    `silent_refs` and no `blocked.py` queue, which is `#1367`'s own
    finding about the rider one column over.

    **The census, measured three ways and all agreeing on 19.** 19 specs
    hold the heading, 19 compendium `PlainTxt` values do, and 19 of 19
    parse a `+N vs. DEF` line. `#1709` records 22 with 15 riders; that
    could not be reproduced from either source with either pattern, and
    the figure here is what the database holds.

    A twentieth block, `t:321`, prints *"Secondary Trigger"* and a
    follow-up attack under that heading instead. Deliberately not read:
    a different printed heading is a different shape, and guessing it
    into these columns is the invention this component is told not to
    commit. Named here so the next reader does not count 20 and wonder.

    **The rider is parsed inside the secondary's own window and stored
    separately**, which is the constraint rather than a convenience: some
    of these blocks carry a save-ends clause on the primary as well, and
    one column for both cannot tell a trap whose two attacks each end on
    a save from one that ends once.

    The three ongoing patterns are `_trap_riders`' own, by name, so the
    two passes cannot drift on what a printed burn looks like -- the
    `#1014` fault this tree has paid for twice.
    """
    import json as _json

    tight = re.compile(
        r"ongoing\s+(\d+)\s*([a-z]+)?\s*damage[^.;()]{0,12}\(save ends",
        re.I)
    wide = re.compile(
        r"ongoing\s+(\d+)\s*([a-z]+)?\s*damage[^.;()]{0,90}\(save ends",
        re.I)
    bare = re.compile(
        r"ongoing\s+(\d+)\s+([a-z]+)\s*[^.;()]{0,90}?\(save ends", re.I)
    wrote = 0
    for ref, spec in out.execute(
            "SELECT ref, spec FROM trap WHERE spec IS NOT NULL").fetchall():
        head = _SECONDARY_HEAD.search(spec)
        if head is None:
            continue
        rest = spec[head.end():]
        stop = _SECONDARY_STOP.search(rest)
        window = rest[:stop.start()] if stop else rest
        line = _SECONDARY_LINE.search(window)
        if line is None:
            continue
        if _SECONDARY_OWN_MOMENT.search(window[:line.start()]):
            continue
        rider = None
        for pattern in (tight, wide, bare):
            hit = pattern.search(window)
            if hit:
                rider = _json.dumps(
                    [int(hit.group(1)), (hit.group(2) or "").lower()])
                break
        out.execute(
            "UPDATE trap SET secondary_attack = ?, secondary_defence = ?, "
            "secondary_rider = ? WHERE ref = ?",
            (int(line.group(1)), line.group(2).lower(), rider, ref),
        )
        wrote += 1
    return wrote


def _trap_riders(out: sqlite3.Connection) -> int:
    """Fill `trap.rider` from each block's printed save-ends burn.

    `check.py --only rules` prints the gap on every run: *"303 of 631
    printed traps carry a save-ends rider and `terrain.arm` applies
    none"*. `arm` reads `attack`, `defence` and `damage` and there is no
    column a rider could come from, so every one of those clauses is
    dropped -- and because a trap is not a declared row, **no instrument
    but that line asks**: it is in no `never_refs`, no `silent_refs` and
    no `blocked.py` queue.

    **The ongoing half only, and only one.** The measurement is in the
    column's own comment; the short version is that a 110-character
    window cannot tell which conditions a `(save ends)` governs -- `t:5`
    prints *"ongoing 5 poison damage (save ends), and falls prone"*, and
    a window reading `prone` into the effect would invent a save-ends
    prone, which is not a printed rule. The ongoing clause is
    unambiguous: it is the thing immediately before the parenthesis.

    `[amount, "<type>"]` as JSON, the type lowercased and `""` when the
    page prints none -- which 23 of the 125 occurrences do, and which
    `DamageType.UNTYPED` is the right reading of.

    **Five riders are a knowing partial and are named here rather than
    counted.** The column holds one type and these print several on one
    clause, so the first is taken and the rest are lost:

        t:128   ongoing 10 radiant and fi re damage   <- `fi` ligature
        t:340   ongoing 5 cold, fire, and lightning damage
        t:344   ongoing 10 cold, fire, and lightning damage
        t:938   ongoing 5 necrotic and psychic damage
        t:1064  ongoing 10 poison and necrotic damage

    Taken rather than refused because the alternative is NULL, which
    loses the whole burn where this loses one type of it -- and unlike
    `t:907`'s *"fire **or** acid"*, nothing here is a printed choice, so
    the first type is a real part of the printed effect and not a guess
    between two. Listed because a partial nobody counts is
    indistinguishable from a complete one.

    `t:128` is worth reading twice: the page sets `fire` with an `fi`
    ligature and it extracts as `fi re`, two words. Any ETL pattern
    matching a damage-type word can be defeated that way.
    """
    import json as _json
    import re as _re

    # **Three patterns tried in order, widest last, and the order is what
    # makes it safe.** The first version was `tight` alone and took 91 of
    # the 303. `#1710` measured the other 212: 61 printed an ongoing
    # clause beside a save-ends parenthesis and came back NULL, of which
    # 15 were the deliberate two-rider case and **33 printed exactly one
    # clause the pattern should have taken**.
    #
    # The cause was the 12-character gap. A compound rider prints the
    # condition between the burn and the parenthesis -- *"ongoing 5
    # radiant damage and stunned (save ends both)"* -- and `" and stunned
    # "` is **13** characters. So the clause this column most wants was
    # one character outside it.
    #
    # Simply widening the gap is wrong, measured: at 90 characters three
    # traps that resolved cleanly at 12 pick up a *second* match and fall
    # into the ambiguous branch, losing a rider that worked. Tried in
    # order, a wider pattern can only ever be reached when the tighter one
    # found nothing, so the change is **additive by construction** --
    # 91 -> 132, 0 lost.
    #
    #     tight   gap 12   the original; the burn abuts the parenthesis
    #     wide    gap 90   a condition or a penalty sits between them
    #     bare             no `damage` word at all -- "ongoing 10 fire
    #                      (save ends)", and one source typo, `damge`
    #
    # **All 42 new matches were read by hand**, because a wider gap is
    # exactly the "hung it on the wrong save" risk the original note
    # warned about. The two with the longest gaps are the proof it did not
    # happen: `t:480` and `t:521` both print **"(save ends all)"**, so the
    # burn really is governed by that save. Nothing between the burn and
    # the parenthesis may be a `.`, `;`, `(` or `)` in any of the three,
    # which is what keeps a match inside one printed clause.
    tight = _re.compile(
        r"ongoing\s+(\d+)\s*([a-z]+)?\s*damage[^.;()]{0,12}\(save ends",
        _re.I)
    wide = _re.compile(
        r"ongoing\s+(\d+)\s*([a-z]+)?\s*damage[^.;()]{0,90}\(save ends",
        _re.I)
    bare = _re.compile(
        r"ongoing\s+(\d+)\s+([a-z]+)\s*[^.;()]{0,90}?\(save ends", _re.I)
    # **A printed CHOICE of damage type is refused, not guessed.** `t:907`
    # prints *"ongoing 5 fire or acid damage"*, and this column holds one
    # type -- so taking the first would invent a printed rule, which is
    # the thing the root `CLAUDE.md` forbids ("never derive a number the
    # page prints", and a type is the same kind of claim). NULL is the
    # honest answer and the clause stays visible on `#1710`.
    choice = _re.compile(r"ongoing\s+\d+\s+[a-z]+\s+or\s+[a-z]+", _re.I)
    wrote = 0
    for ref, spec in out.execute(
            "SELECT ref, spec FROM trap WHERE spec IS NOT NULL").fetchall():
        # **The PRIMARY's window, not the whole block.** `#1709`. This read
        # the whole spec, so a block printing a Secondary Attack had the
        # SECONDARY's burn stored as the primary's -- measured on `t:9`,
        # `t:152` and `t:311`, whose primary Hit lines are
        # *"Hit: 2d8 + 4 damage and s[econdary]"* with no ongoing clause at
        # all, while `rider` held one. `terrain.fire` then laid a burn the
        # page prints for the other attack.
        #
        # The secondary's own rider is `secondary_rider`, filled by
        # `_trap_secondaries` from the same three patterns.
        head = _PRIMARY_STOP.search(spec or "")
        text = (spec or "")[:head.start()] if head else (spec or "")
        hits: list[tuple[str, str]] = []
        for pattern in (tight, wide, bare):
            found = pattern.findall(text)
            if found:
                hits = found
                break
        if len(hits) != 1 or choice.search(text):
            continue
        amount, kind = hits[0]
        done = out.execute(
            "UPDATE trap SET rider = ? WHERE ref = ?",
            (_json.dumps([int(amount), (kind or "").lower()]), ref))
        wrote += max(done.rowcount, 0)
    return wrote


def _granted_by(out: sqlite3.Connection) -> int:
    """Fill `power.granted_by` from the class features that name each row.

    A level-0 power is a thing a class feature hands over, and nothing
    narrowed it to the chassis that hands it over. `chargen.loadout`
    filters **class features** on `class_feature.build`, and a `p` ref is
    absent from that map -- `.get(ref, "")` returns `""`, which means
    class-wide. Measured on the dealer before this was written: a fighter
    weaponmaster is dealt `p12660` and `p12668` on every seed and is
    granted neither.

    **A GRANT-shaped citation, and "any citation at all" was the first
    draft and was wrong.** Measured over every 44-character window before
    a `p` ref in a class-feature spec:

        gain the / gains the / you gain    236
        can use                             49
        replace                              3
        summon a                             3
        (none of those)                    136

    Taking any citation made `p1455` come out **NULL**, because
    `cf:ranger-f0s1` -- a class-wide ranger feature -- says *"A cleric can
    heal it with p1455, a warlord can give it a melee basic attack with
    p1061, and so forth"*. That is prose about somebody else's power, and
    reading it as a class-wide grant vetoed the narrowing on one of the
    four rows `#1259` is about.

    So the pattern is the printed grant: *"gain(s) the"*, *"you gain"*, and
    *"summon a|the"* -- the last because `p13680` is cited as *"use p13649
    to summon a p13680"* and is a row only two chassis can reach. `can
    use` is deliberately **out**: it is the phrasing of a cross-reference
    as often as of a grant, and the one case it would add is not worth the
    direction it fails in.

    **NULL the moment any GRANTING feature is class-wide**, which is the
    safe direction: a blank `build` means every character of the class has
    the feature, so narrowing would withhold a row somebody should have.

        grant-shaped citations      107 refs narrowed, 54 class-wide
        after the veto              105
        of those, level 0            47

    `"<class>:<chassis>"`, both lowercased, because the reader compares
    against `chargen`'s slug and the column holds the printed spelling.
    """
    import json as _json
    import re as _re

    # **`power\s+` is optional in the middle, because one phrasing puts
    # it there**: `cf:fighter-weaponmaster-f0` reads *"You gain the power
    # <ref>"* where every sibling reads *"You gain the <ref> power"*. One
    # grant lost for a word order.
    grant = _re.compile(
        r"(?:gains? the|you gain|summon (?:a|the))\s+(?:the\s+)?"
        r"(?:power\s+)?(p\d+\b(?:(?:,\s*|\s+)(?:and\s+)?p\d+\b)*)", _re.I)
    narrowed: dict[str, set[str]] = {}
    wide: set[str] = set()
    rows = out.execute(
        "SELECT class, build, spec FROM class_feature WHERE spec IS NOT NULL"
    ).fetchall()
    for cls, build, spec in rows:
        where = (build or "").strip()
        # "the X, Y, and Z powers" hands over all three. #1937.
        for ref in {r.lower() for m in grant.finditer(spec or "")
                    for r in _re.findall(r"p\d+", m.group(1), _re.I)}:
            if not where:
                wide.add(ref)
                continue
            narrowed.setdefault(ref, set()).add(
                f"{(cls or '').strip().lower()}:{where.lower()}")
    wrote = 0
    for ref, pairs in sorted(narrowed.items()):
        if ref in wide:
            continue
        done = out.execute("UPDATE power SET granted_by = ? WHERE ref = ?",
                           (_json.dumps(sorted(pairs)), ref))
        # **Counted off `rowcount`, so the number is rows the column was
        # written on and not refs the walk considered.** A cited `p` ref
        # with no `power` row -- a paragon power above the import ceiling,
        # which `parity.py` counts 145 of -- updates nothing, and counting
        # the loop would have reported it as narrowed.
        wrote += max(done.rowcount, 0)
    return wrote


def _requires_trait(out: sqlite3.Connection) -> int:
    """Fill `item.requires_trait` from each item's printed Requirement.

    **A post-pass, and it has to be, for the names rule.** The printed
    line reads "You must have the <trait> racial trait to use this item"
    and names the trait; it is `_cross_reference_rest` that turns that
    name into a `rt:` ref. Extracting at `item._one_item` time would
    therefore mean matching the printed name, which may not enter a
    tracked file. Run here, this function only ever sees a ref.

    15 items carry one in this corpus, every one naming the same trait.
    Two readers want it and neither could ask: `chargen.treasure` filters
    its pool by `enh_to`, `s.plus` and `_fits_base`, so it deals these to
    any race at all -- 23 of 420 kits, measured with the race asserted
    and identical in both arms -- and `f443` counts how many of a race's
    components a character carries, a component being one of these very
    items. #1575, #1576.

    Empty means "prints no such Requirement", which is almost every item,
    and is the honest default: it is a positive claim about the page, not
    an absence of information.

    **The `racial trait` anchor is proved by a synthetic counter-example,
    because the corpus has none.** All 15 rows whose spec mentions the
    phrase are requirements, so a run over real data cannot tell this
    pattern from one matching the bare ref -- and a control that cannot
    distinguish two implementations is not a control. Driven on a copy
    with two rows added: one carrying the ref inside an ordinary Property
    and one carrying the printed Requirement. The first stays empty, the
    second fills. Without the anchor the first would match too, which is
    how a Property merely mentioning a trait would come to look like a
    restriction.

    **Nothing reads this column yet, and that is sequencing rather than
    an oversight** -- a column nothing consults is this tree's commonest
    bug. It cannot be read until the rebuild creates it: `chargen.treasure`
    gains the filter and `f443` counts the components afterwards, and the
    first of those moves the deal, so it owes a `replay` and party
    re-record of its own.
    """
    rows = out.execute(
        "SELECT ref, spec FROM item WHERE spec LIKE '%racial trait%'"
    ).fetchall()
    written = 0
    for ref, spec in rows:
        found = _TRAIT_REQ.search(spec or "")
        if found is None:
            continue
        out.execute(
            "UPDATE item SET requires_trait = ? WHERE ref = ?",
            (found.group(1), ref),
        )
        written += 1
    return written


def _cross_reference_rest(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """The same swap for items and feats, which name each other constantly.

    `_cross_reference` above is scoped to one class, because a power
    naming a power from another class is vanishingly rare. Items and
    feats are the opposite: a feat's Special line is *usually* about
    another feat, an item set names its members, and an Associated
    Powers list is nothing but other people's names. Scoped narrowly,
    almost nothing would be caught.

    So the scope is everything, and the safety comes from the other side:
    a name is only swapped if it **identifies** -- two words or more, and
    at least one of them a word the corpus does not treat as ordinary
    English. That is the same test `scripts/leaks.py` applies, which is
    what keeps the two halves of this arrangement from drifting apart.

    Indexed by first word rather than tried one at a time. There are
    twenty-six thousand names and six thousand specs, and the honest
    version of this loop is a hundred and fifty million substitutions.

    **The test is `sanitise.identifies`, which is the one `leaks.py`
    reports with.** It used to be a stricter home-made version -- two
    words and one of them uncommon -- and being stricter is exactly the
    wrong direction: it skipped the names the checker then found, so 124
    specs shipped a neighbour's printed name while both halves believed
    they agreed.
    """
    from .sanitise import (
        identifies,
        indexing_vocabulary,
        plural,
        scrub,
        set_races,
    )

    # **The index gate, which wants LESS vocabulary than everybody else.**
    # `vocabulary()` would return exactly this set here anyway -- its census
    # arm reads an uncommitted table mid-build -- so this changes nothing
    # today and says what it is relying on. With the census present the gate
    # waives more phrases as coincidence and 212 specs lose a ref: measured
    # on a rebuild, `#1018`. Index generously, mint strictly.
    rules = indexing_vocabulary()
    # Which names are races', for `identifies` and for `_racial_labels`
    # below -- one set, so the checker and the scrubber cannot hold
    # different opinions about what a race is called. Handed over rather
    # than read back, because the table it would read is the one this
    # build is in the middle of writing.
    by_race: dict[str, str] = {}
    for (ref,) in out.execute("SELECT ref FROM race"):
        name = ((names.get(ref) or {}).get("name") or "").strip()
        if len(name) > 2:
            by_race[name.lower()] = ref
    set_races(frozenset(by_race))
    by_word: dict[str, list[tuple[str, str]]] = {}
    # Every name, whether or not it "identifies" -- `_label_refs` needs
    # the ones the general test waives.
    #
    # **A power wins a tie, and a class feature beats a stat block.**
    # Several class powers share a name with a monster ability, and the
    # monsters are imported first, so taking whichever ref arrived first
    # pointed five of a feat's Associated Powers clauses at a stat
    # block. A feat modifies the powers a character has; it has never
    # modified a monster's claw.
    #
    # **Preferring only a `p` was half of that.** Where no power held
    # the name the monster still arrived first and still won, and every
    # caller then threw the answer away for not being character-side --
    # so a class feature the index could have named was refused
    # instead. `cf:warlord-marshal-f4s2` is a warlord build and also an
    # ability of one stat block, and that is why four warlord powers
    # printed the build's name to an author.
    # **Every power row this build holds**, which is not the same set as
    # `by_name`'s values and was briefly mistaken for it. `by_name` is keyed by
    # *name* and `_rank` keeps one ref per key, so a power sharing its name with
    # another is absent from the values -- and reading "absent" as "above the
    # ceiling" moved three of `f2712`'s usable members into its trimmed tail.
    # Asked of the table instead, so the answer cannot drift from what imported.
    imported = {r for (r,) in out.execute("SELECT ref FROM power")}
    #: Every ref that is a row in a spec-bearing table, for
    #: `_creature_reprints` below. Asked of `SPEC_TABLES` rather than
    #: listed again, for the reason the root `CLAUDE.md` gives about the
    #: table count: a second copy of that list has gone stale twice.
    rowed: set[str] = set()
    for _table in SPEC_TABLES:
        with contextlib.suppress(sqlite3.OperationalError):
            rowed |= {r for (r,) in out.execute(f"SELECT ref FROM {_table}")}

    by_name: dict[str, str] = {}
    by_feature: dict[str, str] = {}
    #: The inverse of `by_name`, for `_self_named_clauses`. Built here rather
    #: than per row: it is one pass over the index instead of 25,000.
    owns: dict[str, list[str]] = {}
    held: dict[str, list[str]] = {}
    #: How many refs print each name, so a name that resolves to exactly one
    #: row can be believed on its uniqueness where `identifies` disbelieves
    #: it on its words. See `_uniquely_owned` below.
    holders: dict[str, int] = {}
    for entry in names.values():
        low = ((entry.get("name") or "").strip()).lower()
        if len(low) < 3:
            continue
        # **A set, so one name is one holder.** Incrementing both spellings
        # unconditionally counts a name with no curly apostrophe twice --
        # the two keys are then the same string -- and `holders == 1` is
        # never true for anything. Every one of the 60 was refused that
        # way, which looked exactly like the admission not applying to
        # them. The main loop below has always used a set for these keys.
        for key in {low, low.replace("\u2019", "'")}:
            holders[key] = holders.get(key, 0) + 1
    reprints = _creature_reprint_index(names, rowed)
    for ref, entry in names.items():
        name = (entry.get("name") or "").strip()
        low = name.lower()
        if len(low) < 3:
            continue
        # **An opaque token is not a row and must never be a substitution
        # target here.** `_opaque_shared_abilities` registers each `x12_`
        # token in `names` so the monster glossary can resolve it for an
        # author -- and that also made it visible to this index, where it
        # competed with real rows. A token whose name is a word-boundary
        # *prefix* of a longer real name then won and split that name:
        # `f2037` printed a whole feat name, resolved correctly to `f2023b`
        # before, and came out as the token plus the rest of the printed
        # name left standing as prose. One correct ref traded for a leaked
        # fragment, which `leaks.py --specs` cannot see because a fragment
        # is not an indexed name. #1027.
        #
        # Measured before fixing: 39 of 1,156 `x12_` tokens are such a
        # prefix, and **exactly one** actually split a name in the eleven
        # spec tables. `#929`'s 2,584 `x_` tokens hold 52 prefix sites and
        # split **nothing**, so this is not a pre-existing fault arriving
        # by a new route -- it is the new route's own.
        #
        # Skipped wholesale rather than only for the 39, because the four
        # specs this gives up were an *accident*: the general pass closing
        # four printed-name leaks it was never aimed at. Those are worth
        # their own issue rather than resting on a token being in an index
        # it has no business in.
        if ref.startswith("x12_"):
            continue
        # Both spellings of the possessive. The pages set it as a curly
        # apostrophe and a spec quotes it the same way, but a lookup and a
        # printed-name key must meet somewhere, and half the callers here
        # normalise to `'`.
        keys = {low, low.replace("\u2019", "'")}
        # **A POWER whose printed name holds a colon is also indexed by its
        # tail.** The index holds the full name; a spec naming such a power
        # prints only the part after the colon, so the swap never fired and
        # the phrase stayed as prose. Measured: **3 powers** in the whole
        # compendium print a colon, every tail is unique, none collides with
        # another power's whole name -- so this cannot resolve one name onto
        # two readings.
        #
        # **Powers only, and the first draft was not, which is the whole
        # reason this line reads `ref.startswith("p")`.** `names` is the
        # entire index, not the Power table: **25** entries hold a colon and
        # **22** of them are feats or class-feature sub-options whose tails
        # are armour and shield types -- `Plate`, `Hide`, `Leather`,
        # `Scale`, `Light`, `Heavy` -- plus eight druid forms. Registering
        # those as aliases puts `light` and `heavy` in the substitution map,
        # which are in thousands of specs as *dim light* and *heavy blade*.
        #
        # They did not fire on today's corpus, and that is luck plus the
        # existing guards rather than a property worth resting on. What did
        # fire was the druid tail: two rows -- `cf:druid-sentinel-f9s2` and
        # `p16117` -- gained a sub-option ref nobody asked for. Caught by
        # diffing every spec table against a control run rather than by
        # reading the fifteen rows the issue is about, which all looked
        # right.
        #
        # What it was costing: **15 spec rows** printed one of those three
        # tails as prose -- 13 feats, `cf:artificer-f2`, `comp:59` -- and
        # `leaks.py --specs` reported every one clean, because each tail is
        # two ordinary English words and `identifies` waives that pair as
        # coincidence by design. `#1033` found four of the fifteen and said
        # one of the three leaked nowhere; it leaks in three rows.
        #
        # **And the tail means the power in all fifteen**, checked rather
        # than assumed: the sentence is *"when you use `<tail>`"* or
        # *"take the `<tail>` power"*, including in the parent feature's own
        # spec, so there is no row where it labels a sub-option instead.
        # #1033.
        if ref.startswith("p") and ":" in low:
            tail = low.split(":", 1)[1].strip()
            if len(tail) > 3:
                keys |= {tail, tail.replace("\u2019", "'")}
        # **Sorted for the same reason, one step removed.** The contents
        # of `by_name` do not depend on this order -- each key is written
        # on its own merits -- but its **insertion** order does, and the
        # race arm below iterates `by_name` and `setdefault`s names off it.
        # #1760.
        for key in sorted(keys):
            if _rank(ref) > _rank(by_name.get(key, "")):
                by_name[key] = ref
            owns.setdefault(ref, []).append(key)
        # **A name can be a power for one class and a feature for
        # another.** One printed name is a sorcerer daily *and* the
        # artificer's class feature, and preferring a `p` on a tie sent
        # two artificer feats at the sorcerer's spell. Names are unique
        # within a kind, so the card's own noun decides -- keep a second
        # index of the `cf:` side and let `_named_powers` pick by it.
        #
        # **And a name can be a feature of several classes at once.**
        # Four divine classes print `the channelled feature`, five classes
        # print `cf:artificer-f3`'s name, three print `cf:ardent-f2`'s.
        # Both indexes are single-valued, so whichever class was
        # imported first won, and 213 rows that are not avenger rows --
        # cleric, paladin, invoker, runepriest -- were told they use
        # the avenger's feature. `cf:invoker-f1s0`'s own spec said "you
        # gain the `cf:avenger-f2` power". Keep every holder and let
        # `_pick` choose by the citing row's class.
        if ref.startswith("cf:"):
            for key in keys:
                held.setdefault(key, []).append(ref)
        if not identifies(low, [ref], rules) and not _uniquely_owned(
            low, holders
        ):
            continue
        words = re.findall(r"[A-Za-z']+", low)
        if words:
            by_word.setdefault(words[0], []).append((name, ref))
            # **And under the first word cut at an apostrophe**, because the
            # two sides cut differently. The spec side builds its word set with
            # `[a-z']+` over text that may set a *curly* apostrophe, which that
            # class treats as a boundary -- so a possessive name set with the
            # curly form yields only the fragment before it, while this bucket
            # is keyed on the whole possessive from the straight-apostrophe
            # name. The two never meet.
            #
            # The ranked `by_name` lookup further down normalises both
            # spellings, and the note there explains why it must -- but it only
            # runs once a bucket has *already* matched, so it cannot rescue a
            # name whose bucket was never reached. One trap spec printed a
            # neighbour's name for exactly this reason after the table list was
            # fixed, and the normalising-the-name fix did nothing because the
            # name was already straight: it is the **spec** that is curly.
            bare = re.findall(r"[A-Za-z]+", low)
            if bare and bare[0] != words[0]:
                by_word.setdefault(bare[0], []).append((name, ref))
            # **And under its plural**, because a card naming *another*
            # creature very often names several of them: "two <name>s appear".
            # The bucket is keyed on the singular first word and the spec's own
            # words are cut the same way, so the plural landed in no bucket and
            # the name stayed in the brief as prose. 26 briefs printed another
            # monster's name that way. The replacement half is added beside
            # `others[name]` below -- a key with no plural *replacement* would
            # match and then fail to substitute, because `_apostrophes` wraps
            # every pattern in `\b` and the singular does not sit on a word
            # boundary inside its own plural.
            many = plural(words[0])
            if many and many.lower() != words[0]:
                by_word.setdefault(many.lower(), []).append((plural(name), ref))

    # A name one class holds resolves as it always did. A name several
    # hold becomes an **alternatives list**, `a/b/c`, which `_pick`
    # narrows to one using the citing row's class and otherwise leaves
    # whole. Leaving it whole is the honest answer and not a fallback:
    # `the channelled feature` on a divine feat any of four classes may take
    # really does mean any of the four, which is exactly what those
    # feats' own `prereq` already says.
    for key, refs in held.items():
        # **Only a cross-class tie is a tie.** A class that offers the
        # same feature to two of its builds has it in the index twice --
        # `cf:warlock-f4` and `cf:warlock-f4c0` -- and that is one
        # feature, not a choice: the shortest ref is the undivided one
        # the builds share. Listing both would make 34 specs read as
        # though cf:warlock-f4 were two different things.
        classes: dict[str, str] = {}
        for one in sorted(set(refs), key=lambda r: (len(r), r)):
            classes.setdefault(re.sub(r"-f\d.*$", "", one[3:]), one)
        ref = ("/".join(sorted(classes.values())) if len(classes) > 1
               else next(iter(classes.values())))
        by_feature[key] = ref
        # `by_name` prefers a `p` on a tie and is right to; but where it
        # settled on one of several `cf:` rows it made the same wrong
        # choice, so it takes the list too.
        if by_name.get(key, "").startswith("cf:"):
            by_name[key] = ref

    # **The feats' own index.** Kept apart from `by_name` on purpose:
    # see `_NAMED_FEAT`. The shortest ref wins a tie, which is always
    # the parent -- 139 feat names are shared by a feat and the power
    # card it prints, `f1091` and `f1091b`, and "the <name> feat" means
    # the feat.
    by_feat: dict[str, str] = {}
    for (ref,) in out.execute("SELECT ref FROM feat"):
        name = _low(((names.get(ref) or {}).get("name") or "").strip())
        if len(name) < 3:
            continue
        held_by = by_feat.get(name, "")
        if not held_by or (len(ref), ref) < (len(held_by), held_by):
            by_feat[name] = ref

    # **Powers keyed by class and name**, for `_cited_members`. `by_name`
    # keeps one ref per name and so has already collapsed every tie by the
    # time a citation is read -- but a citation prints the class, which is
    # the one fact that settles it. Two of `f1239`'s four members resolve to
    # 11 and 23 refs by name alone and to exactly one with the class.
    by_class_power: dict[tuple[str, str], str] = {}
    #
    # **Lower-cased on both sides, and it was not.** `power.class` is stored
    # capitalised -- `Invoker` -- and a citation prints it lower -- `invoker`
    # -- so the first version of this index could never be hit: every lookup
    # missed and fell through to `by_name`, which happened to answer
    # correctly for all four of `f1239`'s members because `_rank` prefers a
    # power. A dead index with a docstring claiming it settles ties is the
    # silently-false shape this repo is built to catch, and it was found by
    # checking which branch answered rather than by the output being wrong.
    for ref, cls in out.execute("SELECT ref, class FROM power"):
        nm = _low(((names.get(ref) or {}).get("name") or "").strip())
        if len(nm) >= 3 and cls:
            by_class_power.setdefault((cls.strip().lower(), nm), ref)

    # **The racial traits' own index**, for `_named_traits`. Apart from
    # `by_name` for the reason `by_feat` is: the position proves *which kind* of
    # thing is named, so the index must hold only that kind or the position is
    # wasted. #434.
    by_trait: dict[str, str] = {}
    #: A race's traits by **printed name as printed**, keyed by race ref, for
    #: `_required_race_traits`. Apart from `by_trait` above because that one
    #: is lowercased for a position-proved lookup and this one is matched
    #: case-sensitively: the evidence here is a prerequisite rather than a
    #: noun, and Title Case is what keeps "your Ferocity" apart from the
    #: ordinary word. #701.
    traits_of: dict[str, dict[str, str]] = {}
    for ref, race in out.execute("SELECT ref, race FROM racial_trait"):
        printed = ((names.get(ref) or {}).get("name") or "").strip()
        if len(printed) >= 3:
            by_trait.setdefault(_low(printed), ref)
            traits_of.setdefault(race, {}).setdefault(printed, ref)

    #: Which races a feat's prerequisite names, by feat ref. The prereq is
    #: stored as JSON and the race clauses are `{"race": "r24"}`, so this is
    #: a token scan rather than a parse -- the shape is nested and any depth
    #: of `all`/`any` means the same thing here: the card requires it.
    needs_race: dict[str, set[str]] = {}
    for ref, prereq in out.execute("SELECT ref, prereq FROM feat"):
        found = set(re.findall(r'"race"\s*:\s*"(r\d+)"', prereq or ""))
        if found:
            needs_race[ref] = found

    # **The names that are not rows**, for `_elsewhere`. A ritual, a disease,
    # a hazard, a deity, a theme and a paragon path are compendium pages with
    # an entry in `names.json` and no row in any table -- 4,700 of them -- so
    # no index built from imported rows can reach one. Kept apart from
    # `by_name` deliberately: resolving a ritual onto a power that shares its
    # name would hand an author a confident pointer at the wrong row.
    #
    # Lowest ref wins a tie, only so the build is deterministic; where two
    # pages share a name either answer says the same thing, which is "a name
    # was here and it is not something we hold".
    #
    # **`x\d+_`, with the digit required.** It was `x\d*_`, which also admits
    # the `x_` prefix -- and **1,944 of those 1,950 entries have a real row
    # behind them**, keyed `x_<rowref>`: `x_m2858` is a creature's name,
    # `x_m6092a1` is one of its abilities. So 42% of an index documented as
    # "the names that are not rows" was row names, and the harm is the one this
    # note warns about two paragraphs down, arriving by the other door.
    #
    # **It had not fired yet, and the filter is tightened anyway.** Removing
    # the 1,669 names moved **zero** specs, because `_elsewhere` only
    # substitutes in five anchored positions and no spec writes one of these
    # names in a ritual or disease position. So this is a latent wrong answer
    # rather than a live one: a card saying "the <creature> ritual" would have
    # been handed an opaque token for a creature.
    #
    # Worth doing regardless, because the token is deliberate everywhere else
    # it appears. `x_<rowref>` is minted on purpose by the two arms above --
    # the stranger-demotion for a monster ability (#175) and the race arm --
    # and means *"a name was here and we are deliberately not pointing you at
    # that row, because pointing would be false."* Admitting those tokens into
    # an index whose whole argument is "these names have no row" makes the one
    # index that must not point at a row able to point at a deliberately
    # blinded one. #340.
    by_other: dict[str, str] = {}
    for ref, entry in names.items():
        if not re.match(r"^x\d+_", ref):
            continue
        name = _low((entry.get("name") or "").strip())
        if len(name) < 3:
            continue
        held = by_other.get(name, "")
        if not held or (len(ref), ref) < (len(held), held):
            by_other[name] = ref

    #: Every **summoned creature's** printed name, from the two tables that
    #: hold one: `associate` (the `x\d+_` blocks) and `companion`. `#1635`,
    #: `#1669`.
    #:
    #: Its own index rather than a reading of `by_name`, and that is the
    #: load-bearing choice. A summoned creature's name very often collides
    #: with a stat block's -- `x10_82` and `m6162` print the same four
    #: words -- and the two tie in `_rank`, so whichever imported first
    #: wins the key and monsters import first. A pass resolving through
    #: `by_name` would therefore write a **monster** ref into a class
    #: feature, which is `#1468`'s ruling pointed the wrong way. Scoped to
    #: these two tables, the pass cannot name anything else.
    #:
    #: **A name two summon refs share is refused**, not guessed: three do
    #: (one-word companion names held by a pair each), and none of them is
    #: reached by the frame today -- measured, 32 sites and 0 ambiguous.
    by_summon: dict[str, str] = {}
    _summon_dupes: set[str] = set()
    for _table in ("associate", "companion"):
        for (_ref,) in out.execute(f"SELECT ref FROM {_table}"):
            _name = _low(((names.get(_ref) or {}).get("name") or "").strip())
            if len(_name) < 3:
                continue
            if _name in by_summon and by_summon[_name] != _ref:
                _summon_dupes.add(_name)
                continue
            by_summon[_name] = _ref
    for _name in _summon_dupes:
        by_summon.pop(_name, None)

    # **Which class is speaking.** The disambiguator was there all
    # along: a class feature's ref names its class, a power's row
    # stores it, and a feat's gate usually states it. A feat's sub-rows
    # -- `f278b`, the power a feat grants -- inherit their parent's.
    speaker: dict[str, str] = {}
    for table in ("power", "class_feature"):
        for ref, cls in out.execute(f"SELECT ref, class FROM {table}"):
            if cls:
                speaker[ref] = cls.lower()
    for ref, prereq in out.execute("SELECT ref, prereq FROM feat"):
        found = re.findall(r'"class"\s*:\s*"([a-z-]+)"', prereq or "")
        if len(set(found)) == 1:
            speaker[ref] = found[0]

    changed = 0
    # **`trap` and `racial_trait` were missing from here and from
    # `leaks.py --specs`'s identical list**, so the scrubber and the checker
    # agreed only by both being blind. 36 trap specs printed a neighbour's
    # printed name -- another trap's, a monster's, an item's -- and the check
    # said "no printed names in any spec". This docstring's claim that the
    # shared `identifies` test "keeps the two halves of this arrangement from
    # drifting apart" holds only once both halves cover the same tables.
    # **`disease` is in this list deliberately.** A new table that misses it
    # keeps every printed name its pages mention, and the pages mention
    # creatures constantly -- "9 + two-thirds <creature>'s level". #389.
    for table in SPEC_TABLES:
        rows = out.execute(f"SELECT ref, spec FROM {table}").fetchall()
        for ref, spec in rows:
            if not spec:
                continue
            here = set(re.findall(r"[a-z']+", spec.lower()))
            # The race a racial card names, **before anything else and
            # outside the `others` guard below**: that guard skips a row
            # naming nothing, and a racial card's level line is usually
            # the only printed name it has.
            fixed = _racial_labels(spec, by_race)
            # **A monster's ability never belongs in a character's
            # spec.** `by_word` holds every name, and several monster
            # abilities share a name with a class power this build does
            # not import -- so "you don't expend the use of <name>" on a
            # feat was resolving onto a stat block, and 112 specs told
            # an author that a feat modifies a claw.
            #
            # **Refusing the swap is not the fix**, which I learned by
            # doing it: the name then stays in the spec as prose and
            # `leaks.py --specs` goes red. Ten specs printed a
            # monster's name that way, and a leak is worse than a bad
            # pointer -- it is the thing this project may not do.
            #
            # So the name is swapped for an *opaque* token instead, the
            # `x`-ref convention `_other_names` already uses for a name
            # that will never be a row: it says a name was here without
            # saying which, and without offering an author something to
            # point a row at.
            monsters_ok = table in ("monster_power",)
            # **An item whose text is about one named creature keeps the
            # ref**, which is #610. The opaque token is right for the 103
            # collisions below and wrong here: `i3475x1` prints "when a
            # <creature> hits you with an attack, it becomes dazed", and an
            # author handed `x_m6273` has been promised a token that cannot
            # be resolved, so the clause stays dropped on a row that is one
            # `Ident.ref` test from finished.
            #
            # **A bare creature ref only, never an ability**, and that is
            # the discriminator rather than #610's "names exactly one
            # monster" -- all eight `item_block` specs holding a token name
            # exactly one, so the count decides nothing. Reading them
            # splits 6/2 on this test and the split is exactly right:
            #
            # * five of the six creature refs are genuine -- "conjure a
            #   <creature>", "a <creature>'s <power> cannot stop this
            #   weapon";
            #
            # **The sixth is a bad pointer and this note used to call it
            # genuine.** `i3201p2` reads *"no larger than a Medium
            # <m6564>"*, and `m6564`'s printed name is an ordinary noun
            # phrase -- so the words are a **size idiom** about an object
            # and not a reference to the creature that shares the name.
            # `#1468` read it correctly where this note did not.
            #
            # Kept anyway, and the reason is this file's own settled
            # trade: `_uniquely_owned`'s docstring argues that where a
            # unique match *is* a coincidence *"the cost is a bad pointer,
            # and this file has already settled that trade twice over --
            # a leak is worse than a bad pointer"*. Refusing the swap puts
            # the printed name back in a spec an author reads.
            #
            # The narrow repair would be a size-idiom position -- after
            # `Tiny|Small|Medium|Large|Huge|Gargantuan`, another
            # creature's ref is suspect -- and measured over every spec
            # table there are **6** such sites, **4** of which are a
            # creature's own ref ("becomes a Huge <itself>") and so
            # correct. So it is a position for two rows, which is what
            # `_CITING`'s own note refuses.
            # * the two ability refs are the 103's own shape. `i1246x1`
            #   reads "choose a specific kind of humanoid creature, such as
            #   human, giant, or <X>" where X is somebody's *ability*, and
            #   `i2728p1` uses an ability name as a state word. Both must
            #   stay opaque.
            #
            # `monster_power` is untouched, so none of the 103 is re-opened.
            creature_ok = table == "item_block"
            # **The creature this row belongs to**, for the guard below.
            # `m1107a0` belongs to `m1107`; a character's row has none.
            mine = re.match(r"^(m\d+)a\d+$", ref)
            own_creature = mine.group(1) if mine else ""
            others = {}
            # **`sorted`, because a set of strings iterates in hash
            # order and `str.__hash__` is salted per process.** The write
            # below is a `setdefault`, so where two words lead to the same
            # `x_` token whichever is visited first claims the name -- and
            # that was decided by the salt. Two builds from the same
            # compendium at the same sha produced **12 of 38,500 minted
            # names different**, with 11 values appearing only in each
            # file: a different set of names believed, not a permutation.
            # #1760.
            for word in sorted(here & by_word.keys()):
                for name, other in by_word[word]:
                    if _inside(other, ref):
                        continue
                    # **A companion's ability is only named by a companion
                    # or an associate**, and this guard is what `#1682`'s
                    # mint cost without it. Minting 70 `comp:NNaM` refs
                    # gave `_uniquely_owned` seventy new three-word names
                    # printed by exactly one row each, and it swapped
                    # ordinary prose for one of them: `x2_6` is a terrain
                    # spec reading *"a strange <three ordinary words>
                    # crawls toward any kind of heat"*, and an ice
                    # mephit's ability is called that.
                    #
                    # Scoped rather than refused, because the mint also
                    # closed three real leaks in `associate` specs that
                    # were printing a companion ability's name as prose
                    # -- `x10_66`, `x10_67` and `x10_69`. Measured: 3
                    # genuine against 1 false, and the citing table tells
                    # them apart exactly.
                    if (_COMPANION_POWER.fullmatch(other)
                            and table not in ("companion", "associate")):
                        continue
                    # **A monster's ability never belongs to another
                    # monster.** #175, and the same argument the power
                    # cross-reference already makes about classes: "a
                    # cross-class reference is vanishingly rare and a
                    # one-word name is very often an ordinary verb".
                    #
                    # It is vanishingly rare across creatures too, and the
                    # 103 rows that had one were all ordinary nouns
                    # colliding with somebody's ability name -- "with its
                    # tentacles", "must be in ooze form", "makes one
                    # fullblade attack". A *sibling* ability of the same
                    # creature is kept, because that is the common and
                    # correct case.
                    #
                    # Opaque rather than refused, for the reason the note
                    # above records: refusing leaves the name in the spec as
                    # prose and `leaks.py --specs` goes red, and a leak is
                    # worse than a bad pointer.
                    # **Ask the ranked index before giving up on a name.**
                    # `by_word` is keyed on a name's first word, and that word
                    # is cut with `[A-Za-z']+` -- so `m2987a5`'s possessive name indexes
                    # under `stone's` and `Stone\u2019s Endurance`, the same name
                    # with the curly apostrophe the pages actually set, indexes
                    # under `stone`. Different buckets for one name. The spec's
                    # own words are cut the same way, so a feat printing the
                    # curly form reached only the holders of the curly
                    # spelling -- and where that was a monster's ability and the
                    # character-side row spelt it straight, the loop never saw
                    # the row it wanted and opaqued the name below.
                    #
                    # `by_name` already normalises both spellings and already
                    # ranks a power over a feature over a stat block. Consulting
                    # it here is what makes that ranking reach this decision.
                    # 25 names are written both ways and 10 of those split a
                    # monster from a character: `m2987a5`'s name on a warden
                    # feat, and `cf:ranger-f1`, `cf:warden-f2` and
                    # `cf:warlock-f4` over core class features.
                    ranked = by_name.get(_low(name), "")
                    if _rank(ranked) > _rank(other):
                        other = ranked
                    foreign = re.match(r"^(m\d+)a\d+$", other)
                    stranger = bool(
                        foreign and own_creature
                        and foreign.group(1) != own_creature
                    )
                    a_creature = bool(re.fullmatch(r"m\d+", other))
                    if stranger or (
                        other[:1] == "m" and not monsters_ok
                        and not (creature_ok and a_creature)
                    ):
                        other = f"x_{other}"
                        names.setdefault(other, {"name": name})
                    others[name] = other
                    # The plural form too, for the reason the `by_word` note
                    # above gives: the key found it, the substitution needs a
                    # pattern that actually matches what the card printed.
                    many_name = plural(name)
                    if many_name and many_name != name:
                        others[many_name] = other
            cls = speaker.get(ref) or speaker.get(re.sub(r"[a-z]\d*$", "", ref), "")
            # **The clause label is not a feat's construction.** It was
            # found on a feat and the pass was written where it was
            # found, and so 331 rows kept a printed name for want of
            # being asked. A power's build riders -- `cf:warlock-f1s5:`,
            # `cf:rogue-scoundrel-f1s1:`, `cf:invoker-f1s2:` -- are the same
            # thing exactly: one clause per build, keyed by the build's
            # printed name, in a list the card prints. So are a race's
            # traits and a zone's modes.
            #
            # **Outside the `others` guard**, for the reason
            # `_racial_labels` is: that guard skips a row whose spec
            # names nothing `identifies` believes, and a build name is
            # two ordinary words -- `cf:warlock-f1s5`, `cf:monk-f0s3` -- which is
            # precisely what `identifies` waives. The rows this serves
            # are the ones it was skipping.
            # **A racial card's labelled trait names that race's own
            # row.** Same guard as the monster one above and for the
            # same reason: a label is proof of *a* name and not of
            # whose. The gnoll's trait (`m105a3`) is also the printed name
            # of a theme power imported by `_theme_powers`, and with
            # every name in one index the label resolved onto it -- a
            # ref an author would read as settled and write a race's
            # trait against a wolf's utility power. Narrowed by owner:
            # `speaker` holds each power's class, and a racial power's
            # class is the race's ref.
            #
            # **Refusing the swap is not the fix, here either.** Left
            # alone the label stays in the spec as the printed name --
            # three racial cards did that, and two of them had been
            # pointing at another owner's power since long before the
            # themes arrived: one at a class's feature, one at a
            # different race's card. So the name goes to the same
            # opaque `x_` token the monster arm above uses: the author
            # is told a name was here and is offered nothing false to
            # write against.
            index = by_name
            if table == "race":
                index = dict(by_name)
                # Only the names this card could be printing, so the
                # token is minted for the three that need one and not
                # for four thousand that do not.
                for n in (n for n in by_name if _spelt_out(n, here)):
                    r = by_name[n]
                    if r[:1] == "p" and speaker.get(r) != ref:
                        index[n] = f"x_{r}"
                        names.setdefault(index[n], {"name": n})
            fixed = _label_refs(fixed, index, cls, lone=table == "feat")
            # **Outside the `others` guard**, for the same reason
            # `_label_refs` is: that guard skips a row whose spec names
            # nothing `identifies` believes, and a feat name is two
            # ordinary words -- `f157`, `f159` -- which
            # is precisely what `identifies` waives.
            fixed = _named_feats(fixed, by_feat, ref)
            # **Outside the `others` guard for the third time**, same argument:
            # a racial trait's name is two ordinary words -- every one of the
            # thirty involved -- which `identifies` waives, and the noun behind
            # it is what makes the position proof. #434.
            fixed = _named_traits(fixed, by_trait, ref)
            # **"This benefit replaces <name>."** A variant race prints only
            # its differences from a parent and ends each with that
            # sentence, naming the parent's trait -- which is in no other
            # row's map, so the general swap never saw it. Position proves
            # it: a phrase directly after "replaces" is a thing being
            # replaced, and in a racial block the things being replaced are
            # traits. Four specs, all variant races. #701.
            fixed = _replaced_traits(fixed, by_trait, ref)
            # **A feat requiring a race may name that race's traits in
            # ordinary prose** -- "the melee basic attack granted by your
            # <name>", "choose to remain conscious due to <name>". No noun
            # proves the position and both names are two ordinary words or
            # one, so neither `identifies` nor `_uniquely_owned` can see
            # them. The **prerequisite** is the evidence: the card requires
            # that race, so a Title-Case phrase matching one of that race's
            # printed trait names is that trait. 14 specs. #701.
            if table == "feat" and ref in needs_race:
                wanted = {
                    printed: trait
                    for race in needs_race[ref]
                    for printed, trait in traits_of.get(race, {}).items()
                }
                if wanted:
                    fixed = _required_race_traits(fixed, wanted, ref)
            # **Outside the `others` guard**, for the third time and the same
            # reason the two passes above are: that guard skips a row whose
            # spec names nothing `identifies` believes, and a ritual or a
            # disease is very often two ordinary words -- which is precisely
            # what `identifies` waives. The rows this serves are the ones it
            # was skipping. #340.
            fixed = _elsewhere(fixed, by_other, rules)
            # **Outside the `others` guard too, and for the fifth time the
            # same reason**: that guard skips a row whose spec names nothing
            # `identifies` believes, and a granted power's name is very
            # often two ordinary words. `cf:warlock-binder-f22s2` is the
            # whole of its spec -- "You gain the <name> power." -- so the
            # guard was skipping the only sentence it has. #340.
            fixed = _granted(fixed, by_name, by_other, ref, rules)
            # **"You can use <power> to summon a <creature>."** Outside the
            # `others` guard for the sixth time and the same reason: that
            # guard skips a row whose spec names nothing `identifies`
            # believes, and a summoned creature's name is very often two
            # ordinary content words. `#1635`, `#1669`.
            fixed = _summoned(fixed, by_summon, ref)
            if others:
                fixed = scrub(fixed, others)
                fixed = _named_powers(fixed, by_name, ref, by_feature, rules, cls)
            # **Outside the `others` guard, for the fourth time and the same
            # reason as the three above.** That guard skips a row whose spec
            # names nothing `identifies` believes, and a power's name is very
            # often two ordinary words -- which is precisely what `identifies`
            # waives. `f1098` is the worked case: it reached this line with an
            # empty `others`, so the one pass that understands an
            # Associated-Powers member never ran on it, and the clause kept a
            # printed name mid-sentence while the heading beside it was a ref.
            #
            # The heading was a ref because `_label_refs` runs outside the
            # guard already, which is what made this look like a parser edge
            # case: substituted in one position and not the other, on the same
            # line. #528.
            #
            # Kept after the `scrub` rather than before it so the order is
            # unchanged for every feat that already reached it.
            if table == "feat":
                fixed = _associated_refs(fixed, by_name, imported)
                # The same list in the other printed form, which carries no
                # heading for `_ASSOCIATED` to match. After it, so a feat
                # printing both forms is unaffected.
                fixed = _cited_members(fixed, by_class_power, by_name)
            # **A conjunct after a ref, which can only run here.** `#1080`.
            # `_CITING_LATE`'s anchor is a `p<N>` already in the text, so
            # it has to come after the general substitution above rather
            # than with the other citing positions -- putting it in
            # `_CITING` resolved nothing at all and looked like a pass with
            # no work to do. Its note has the measurement.
            fixed = _granted(fixed, by_name, by_other, ref, rules,
                             _CITING_LATE)
            # **A colon tail printed in a spec that already cites its
            # owner, and it has to run HERE.** The citation is the proof,
            # so the owner's ref must already be in the text -- and for a
            # `class_feature` the power refs arrive in the `others` scrub
            # above. Placed with the other citing passes it reached
            # `f3023`, whose feats pass had already substituted them, and
            # silently did nothing for `cf:artificer-f2`, which is the
            # row `#1141` is mostly about. Measured both ways.
            fixed = _cited_tails(fixed, names)
            # **Last, and for every table.** A labelled clause is a ref by
            # now whichever pass resolved it, and this is the only pass that
            # looks *inside* one. See `_self_named_clauses`.
            # **A crowd of monster abilities beside exactly one
            # character-side row, in a spec that is not a stat block.**
            # `#1732`, which closes `#1660`'s last three. Before
            # `_self_named_clauses` so a resolved ref can still be read as
            # a clause's own label, and after every position above so this
            # only ever sees what nothing else could resolve.
            if table not in _STAT_BLOCK_SPECS:
                fixed = _creature_reprints(fixed, reprints, ref)
            fixed = _self_named_clauses(fixed, owns)
            # **And the row's own title where a slot proves it is one.**
            # Narrower than `_self_named_clauses` above, which owns a
            # labelled clause; this owns a sentence shape. See
            # `_own_title_slot`. #1048.
            fixed = _own_title_slot(fixed, ref, names)
            if fixed != spec:
                out.execute(f"UPDATE {table} SET spec=? WHERE ref=?", (fixed, ref))
                changed += 1
    return changed


def _spelt_out(name: str, words: set[str]) -> bool:
    """Is every word of this name somewhere in that spec?

    A cheap sieve, not a match: it says which of the thirty thousand
    indexed names a row could possibly be printing, so the work that
    follows is done on three of them.
    """
    return all(w in words for w in re.findall(r"[a-z']+", name))


def _racial_labels(spec: str, by_race: dict[str, str]) -> str:
    """Swap the race named on a racial card's level line for its ref.

    Every racial power prints one -- `<r20> Racial Power` where a class
    power prints `Fighter Attack 1` -- and 82 of them reached authors
    with the race's printed name in them. Not all of them: a race whose
    name is invented and long was already swapped by the general pass
    above, because `identifies` believes a one-word name that is in no
    dictionary. The races named after an ordinary English word are in
    the dictionary and were waived, so the same line read two different
    ways depending on what the race happened to be called.

    Position is what settles it, as it does in `_label_refs`: directly
    before the word *racial* the word is a race and not a creature type.
    Everywhere else it **must not be swapped** -- `is_kind("<type>")` is
    a sentence the engine has to be able to write, and a monster's own
    type word is deliberately kept out of the scrubber.

    Which positions those are is `sanitise.named_races`, and it is asked
    rather than repeated here: `identifies` reads the same function to
    decide whether to report one, and a checker that disagrees with the
    scrubber is how 124 specs shipped a printed name the last time.

    An `r` ref, which the guards in `_named_powers` and `_label_refs`
    would refuse. They refuse it rightly: those two positions name a
    *power*, and only a `p` or a `cf:` is one. This position names a
    race.
    """
    if not by_race:
        return spec
    out: list[str] = []
    last = 0
    for start, end, name in sanitise.named_races(spec):
        ref = by_race.get(name.lower())
        if not ref:
            continue
        out.append(spec[last:start])
        out.append(ref)
        last = end
    if not out:
        return spec
    out.append(spec[last:])
    return "".join(out)


#: `Sly Flourish : If you score a critical hit ...` -- a feat's Associated
#: Powers list, one clause per power, keyed by the power's printed name.
#: **And the same label with its class in brackets.** `Deft Strike
#: (rogue): If you move into an obscured space...` is the identical
#: construction -- a feat listing the powers it modifies, one clause
#: each -- and the bracket was all that stopped the pattern matching.
#: 39 of the 41 such labels resolve, and the 82 rows carrying
#: `spec.power_ref()` were waiting on exactly this.
#: **The curly apostrophe is in neither `\w` nor `[']`**, the same hole
#: `_NAMED`'s docstring calls out and fixes there. The pages set every
#: possessive with it, so this pattern stopped dead in the middle of
#: `cf:ranger-f1 :` and every other label whose name owns something,
#: and those are among the most-cited names in the corpus.
#:
#: **And a pattern that can cross it is only half the fix.** `by_name`'s
#: keys come from `names.json`, which stores the ASCII apostrophe, so the
#: curly-to-ASCII normalisation only ever ran on the key side. The lookup
#: side has to run it too, which is what `_low` is for -- `_named_powers`
#: has always called it and this pass called a bare `.lower()`, so the
#: two spellings never met.
_LABEL = re.compile(
    r"^([A-Z][\w'\u2019 ]{2,40}?)\s*(?:\([A-Za-z]+\)\s*)?:\s", re.M
)


#: "the wizard's **scorching burst** power", "you regain the use of your
#: **fell might**". A phrase immediately before the word `power` is a
#: power's name, whatever `identifies` thinks of the phrase on its own.
#:
#: **The qualifier is part of the match, not part of the name.** A card
#: writes "your *<name>* **racial** power" and "your *<name>* **class
#: feature**", and the old pattern captured "your <name> racial" and then
#: looked up its tails -- "racial", "<last word> racial", "<name> racial"
#: -- never the name by itself. So 111 racial powers and 81
#: class features that `by_name` could resolve were reaching authors as
#: prose, and 134 rows across the corpus carry a marker for want of a
#: name the database had all along. Measured before the verbs they
#: wanted were built, which is what `plans/` said to do.
#:
#: **The curly apostrophe is in neither `\w` nor `[']`.** The pages set
#: every possessive with it, so `[\w']` stopped dead in
#: the middle of the most-cited names in the corpus -- the warlock's
#: curse, the ranger's quarry, the cleric's lore -- and matched their
#: second word alone.
#:
#: **And the noun is not always "class feature".** The pages write plain
#: "feature" and, for a race's, "trait"; three words of a four-word
#: vocabulary were being read.
_NAMED = re.compile(
    r"\b([A-Za-z][\w'\u2019]*(?:\s+[A-Za-z][\w'\u2019]*){0,3}?)"
    r"(\s+(?:racial|encounter|daily|at-will|utility|attack))*"
    r"\s+(power|class feature|feature|trait)\b"
)

#: **"the <name> feat".** The same construction one noun along from
#: `_NAMED`, and `feat` was the one noun missing from its vocabulary --
#: so the commonest cross-reference a feat page makes had no pattern at
#: all and 67 of them reached authors as printed names, on rows whose
#: only remaining gap was the name.
#:
#: The position is the whole of the argument, exactly as it is for
#: *power* and *class feature*: a run of words immediately before the
#: word *feat* is a feat's name. `identifies` is waived here for the
#: reason it is waived before a colon -- `f157` and `f159` are two
#: ordinary words each and would never pass it in running prose.
#:
#: **Its own index, never `by_name`.** `_rank` prefers a `p` and then a
#: `cf:`, so a feat sharing its name with the power it grants -- and
#: hundreds do, `f1091` prints `f1091b` -- would lose the tie and this
#: pattern would point "the <name> feat" at a power card. A feat-only
#: index cannot do that, and it is also why the character-side guard the
#: other passes carry is not needed here: every ref it can return is an
#: `f`, and an `f` is character-side by construction. There is no path
#: from here to a stat block.
_NAMED_FEAT = re.compile(
    r"\b([A-Za-z][\w'\u2019-]*(?:\s+[A-Za-z][\w'\u2019-]*){0,4}?)\s+feat\b"
)


#: **A ritual, named where the sentence says it is one.** "You have mastered
#: the *<name>* ritual", "the *<name>* and *<name>* rituals".
#:
#: Non-greedy and bounded, like `_NAMED_FEAT`, and for the same reason: the
#: noun after the run is what makes the position proof, so the run must not
#: swallow the sentence before it.
#: **The separator allows a comma**, because the corpus writes these as lists:
#: "the Detect Object, x0_42, Find the Path, and x0_262 rituals". With `\s+`
#: the run stopped at the first comma and only the final member resolved --
#: which is how eight more names survived the first version of this pass.
#: **A later word may start with a digit; the first may not.** The corpus writes
#: "<name> and another 1st-level ritual", and requiring every word in the run to
#: be letter-initial meant the run could not reach back *past* `1st-level` to the
#: name -- no match at all, and the name survived into the brief. A ritual's own
#: name always starts with a letter, so only the repeat is widened. One row.
#: #340.
_NAMED_RITUAL = re.compile(
    r"\b([A-Za-z][\w'\u2019-]*(?:[\s,]+[\w'\u2019-]+){0,16}?)\s+rituals?\b"
)

#: **A disease, named where the sentence says it is one.** "the target
#: contracts *<name>*", "the target is exposed to *<name>*". The compendium
#: writes both and almost nothing else.
_CONTRACTED = re.compile(
    r"\b(?:contracts|exposed to)\s+"
    r"([A-Za-z][\w'\u2019-]*(?:\s+[A-Za-z][\w'\u2019-]*){0,3})"
)

#: **A deity, named where the requirement says it is one.** "You must
#: worship *<name>* to use this holy symbol." Bounded by `to use` or the
#: full stop rather than by a word count, which is what makes it work: the
#: names here run to five words (`x1_130`) and a pattern
#: allowing three caught two of eight. All eight resolve with the bound.
#:
#: A list, often -- "worship the traveler or the dark six" -- which the
#: conjunction splitting in `_elsewhere` handles. #340.
_WORSHIPS = re.compile(r"\bworships?\s+(.{0,60}?)(?=\s+to use\b|\.|$)", re.I | re.S)

#: **What a patch of ground turns into.** "a close burst 1 centered on the
#: creature becomes *<name>*", where the name is a hazard page.
#:
#: **The position is not the filter and must not be trusted as one.**
#: `becomes` appears 486 times in the corpus and is a name in 4: the rest
#: are "becomes invisible", "becomes a zone", "becomes bloodied". What makes
#: this safe is the pair of tests every one of these passes through -- the
#: phrase must *be* a page in `by_other` and must satisfy
#: `sanitise.cited` -- so the 482 are refused by not being pages rather than
#: by anything this pattern knows. Measured: 4 resolve, 482 do not. #340.
#: **Bounded, because `_elsewhere.one` anchors at the end of the run.** That
#: is right for `<name> ritual`, where the name is the last thing before the
#: noun, and wrong here: the name comes *after* the verb, so an open-ended run
#: trails "until the end of the encounter" into the candidate and the
#: longest-from-the-end search never tries the name alone. Caught by driving
#: it rather than by reading it.
_BECOMES = re.compile(
    r"\bbecomes\s+(.{0,46}?)(?=\s+(?:until|while|and|or|that|for)\b|[.,;]|$)",
    re.I | re.S,
)

#: "the mark of *<name>*" -- a deity's, or a hereditary mark's (`m6439a1`).
#: Six occurrences.
_MARK_OF = re.compile(
    r"\bmark of\s+(.{0,46}?)(?=\s+(?:until|while|and|or|that|for)\b|[.,;]|$)",
    re.I | re.S,
)

#: **"You gain the *<name>* power."** The strongest citation position in the
#: whole corpus, and until #340 nothing read it: `you gain the` is followed
#: by a **ref** 207 times, so a name sitting there is a swap that did not
#: happen rather than a coincidence. The trailing noun is what makes it
#: safe -- the compendium names the kind of thing it just granted -- and the
#: phrase must still *be* an indexed printed name and satisfy
#: `sanitise.cited`, exactly as the five positions above do.
#:
#: The alternation carries a second noun because the druid builds name the
#: *kind* of creature granted where every other row says "power", and the
#: sentence is otherwise identical. Described rather than quoted: that
#: phrase is one build's printed feature title as well as a generic
#: category, so `leaks.py` reds on it in a backticked position -- correctly,
#: and it is unflagged in the pattern below, which is an unquoted one. The
#: gate drew exactly the right line and this note is where I crossed it.
#: **The precision of this position comes from the resolver, not from the
#: position, and it matters because `#1033` proposed trusting the position
#: alone.** Measured over the 1,050 matches in the live specs:
#:
#:     resolved to a ref                          250
#:     left as prose                              800
#:       of those, followed by "power bonus"      428   "a +2 power bonus"
#:       followed by "power associated"            68
#:       one-word runs, mostly bonus numerals     443
#:       runs of 6 words or more                  228
#:
#: `(?=\s+powers?\b)` is satisfied by the `power` in **"power bonus"**, so
#: nearly half of what this pattern matches is a bonus clause rather than a
#: citation. That costs nothing today because the index declines every one of
#: them -- 0 of the 428 came out holding a ref -- but it means the docstring
#: below overstates the case when it calls this "the one position strong
#: enough to need no argument". It is strong *once a name resolves*.
#:
#: So **do not mint an opaque token from this position**, which is what
#: `#1033` leaned towards to close four specs that print a name no row holds.
#: It would have tokenised ~800 runs, the great majority of them bonus
#: numerals and ten-word prose fragments -- replacing readable rules text
#: with `x..._` in 428 specs an author reads, to fix 4. The pattern is left
#: exactly as it is for the same reason: tightening the lookahead would
#: change no output (the resolver already declines all 496) and `f668` shows
#: the "associated" family is entangled with a ref another pass writes.
_GRANTS = re.compile(
    r"\byou gain (?:the|a|an)\s+(.{0,70}?)"
    r"(?=\s+(?:powers?|animal companion)\b)",
    re.I | re.S,
)

#: A monster's ability -- `m5441a5`, `m965a3` -- as against a monster itself
#: (`m2927`). `_granted` refuses one; see the note at its call site.
_MONSTER_ABILITY = re.compile(r"^m\d+[a-z]?\d*a\d")

#: One sentence of a countermeasure clause. A full stop followed by a
#: capital, which is how these blocks are set -- and the bound matters:
#: a clause routinely runs past the *next* printed DC, so an unbounded
#: window attributes one verb to two pairs and a pair-to-pair window gives
#: the first of an "X DC n or X DC m" alternation an empty clause. #955.
_SENTENCE = re.compile(r"(?<=[.])\s+(?=[A-Z])")

#: A countermeasure clause that says it puts the trap out of action.
#: Deliberately one stem and not a vocabulary: `#989` tried deriving the
#: full verb taxonomy twice and left a third of the clauses unmatched, and
#: this asks the one question that does not need it.
_DISABLES = re.compile(r"\bdisabl", re.I)

#: Where a captured run ends, for the positions whose name follows the verb.
#: Bounded for the reason `_BECOMES`'s note gives.
_CITE_STOP = (
    r"(?=\s+(?:until|while|and|or|that|for|to|in|on|with|as|when|if|from)\b"
    r"|[.,;:)]|$)"
)

#: The same stop **without `and` and `or`**, for a position that wants the
#: whole conjunction. #1080.
#:
#: `_granted.swap` already splits a captured run on `,`, `and` and `or` and
#: resolves each conjunct -- so the thing that left *"when you use <first>
#: or <second>"* half-resolved was never the split, it was the **capture**:
#: `_CITE_STOP` ended the group at ` or `, so the second phrase was outside
#: `m.group(1)` entirely and `swap` never saw it.
#:
#: **Scoped to one position, deliberately** -- and this note used to give
#: a false reason for it. It said *"all ten residues `#1080` measured are
#: `when you use`"*. Read in place, **none of the ten was**: they were six
#: `"<ref> or <tail>"` conjuncts, one `"end the <tail> effect"`, and three
#: `"the <tail> infusion"` on `cf:artificer-f2`, which is a choice frame
#: and not a citation at all.
#:
#: That mattered because it is the sentence the remaining work was planned
#: from -- six more entries in this table -- and five of the six were
#: really one position away rather than five frames away. They are resolved
#: by `_CITING_LATE`, which anchors on an already-resolved ref instead of
#: claiming a frame.
#:
#: The scoping itself still stands: widening the other four citing
#: positions would be a change with no evidence behind it, which is the
#: mistake this file's own notes record twice (`(see ...)` left owed rather
#: than automated, and the first draft of the colon alias moving two rows
#: nobody asked about).
#: `<power source> power` is a **power source**, never a citation. #1080.
#:
#: Found by the measurement that widening the capture needs: the first run
#: fixed `f3032` -- *"when you use p7635 or p10187"*, the swap the issue is
#: about -- and in the same pass rewrote a clause on `i1071p1` that names
#: two **power sources** as alternatives, turning the second one into
#: `p929`. `p929` is a card printed under the very phrase that names its
#: own source, so the two collide. 1 right and 1 wrong, which is not
#: shippable.
#:
#: **Nothing already in the tree separates them.** `sanitise.cited` answers
#: True for the source phrase as readily as for a real name -- it is two
#: words and neither is one the corpus waives -- and case cannot help,
#: because the stored spec reads both in lower case. So the guard is the
#: printed list of the six sources, which is closed and is already written
#: down once in `etl/power.py:_KEYWORDS`.
#:
#: **This note leaked twice before it read like this**, which is worth
#: leaving visible: the first two drafts quoted the colliding phrase to
#: make the collision concrete, and the phrase *is* the name, so
#: `leaks.py` caught both. Describe the collision and cite the ref.
#:
#: Checked both ways: with this guard the `when you use` position swaps
#: `f3032` and nothing else, and the false swap on `i1071p1` is gone.
#: **Moved to `sanitise` and read from there, which is the fix for #1152.**
#: It was defined here and consulted by this pass only, while the general
#: name-to-ref swap in `sanitise.scrub` -- which is what writes most of the
#: corpus -- never asked. Nine wrong substitutions, in a database every run
#: of `leaks.py` called clean. One rule, one definition; the note on it
#: there carries the measurement.
_POWER_SOURCE_PHRASE = sanitise.POWER_SOURCE_PHRASE

_CITE_STOP_THROUGH_AND = (
    r"(?=\s+(?:until|while|that|for|to|in|on|with|as|when|if|from)\b"
    r"|[.,;:)]|$)"
)

#: Where the name may sit inside a captured run. `_elsewhere` anchors at the
#: **end** -- right for `<name> ritual`, where the noun follows -- and that
#: is wrong for a position where the name comes *after* the verb: the run
#: trails the rest of the sentence in, and a longest-from-the-end search
#: never tries the name alone. `_BECOMES`'s note records the same trap, and
#: it cost `affected by your <name>` **zero** swaps in the first draft
#: before anchoring was made a property of the position.
_AT_END, _AT_START = "end", "start"

#: **A demonstrative or a third-person possessive means the row's own
#: thing.** The one guard the citing positions below all need, and it was
#: found by reading the two swaps that came out wrong:
#:
#:     "When you use *this* <name> as a focus ..."   the block's own item
#:     "until it takes on *its* <name> (see ...)"    the monster's own form
#:
#: Both would have resolved onto a different row that shares the printed
#: name. `your` is deliberately **not** here: *"regain the use of your
#: <name>"* is the character citing their own class feature, which is a real
#: citation and resolves correctly.
_OWN_THING = frozenset({"this", "these", "its", "his", "her", "their"})

#: The citing positions, each with where its name sits. Measured over the
#: live specs before being turned on, which is how two false swaps and one
#: dead pattern were caught rather than shipped:
#:
#:     when you use <name>       12 swaps, all 12 right after `_OWN_THING`
#:     use of your <name>         2 swaps, both right
#:     squares of a <name>        2 swaps, both right
#:     affected by your <name>    1 swap, and 0 before anchoring was fixed
#:
#: **`(see ...)` is deliberately absent and that is a finding, not an
#: omission.** A phrase before a parenthesised *see* looks like the most
#: generally useful position in the corpus and it is not safe: of 8 swaps, 6
#: are right and 2 are wrong, and both wrong ones read *"(see below)"*
#: exactly as two of the right ones do. What separates them is whether the
#: thing described below has a **ref of its own** -- a conjuration belonging
#: to the summoning row does, a creature an unrelated item happens to share
#: a name with does not -- and that is not a question about position. Left
#: owed in `leaks.POSITION_OWED` rather than automated. #340.
_CITING: tuple[tuple[re.Pattern[str], str], ...] = (
    (_GRANTS, _AT_END),
    # **The object of `cast`.** `sanitise.cited`'s own docstring already
    # lists this among the positions its callers have proved -- *"a label
    # before a colon, a run in title case, the object of cast"* -- and
    # `_CITING` did not hold it, so the one position the vocabulary test
    # was told it could lean on was unreachable. `#1660`.
    #
    # Measured over all 16 spec-bearing tables before landing: **22**
    # `cast ...` frames in the corpus and **2** whose object resolves to a
    # ref. Both are items that let you cast a named power, both print a
    # name that is NOT in `leaks._trusted_vocabulary()`, and both are
    # therefore real. The other 20 capture ordinary prose that names
    # nothing and are left alone.
    #
    # The 60-character bound rather than 92: unlike `when you use`, this
    # position carries no conjunction case -- a card says you cast one
    # power -- so the shorter run is the tighter claim.
    (re.compile(
        r"\bcasts?\s+(?:the|your|a|an)?\s*(.{0,60}?)" + _CITE_STOP,
        re.I | re.S), _AT_START),
    # **Captures through `and`/`or`**, so a conjunction reaches `swap`'s
    # splitter. The run is longer, which is why the length bound went with
    # it: two names and a conjunction do not fit in 46 characters. #1080.
    (re.compile(
        r"\bwhen you use\s+(?:the|your|a|an)?\s*(.{0,92}?)"
        + _CITE_STOP_THROUGH_AND,
        re.I | re.S), _AT_START),
    (re.compile(
        r"\buses? of (?:your|the)\s+(.{0,46}?)" + _CITE_STOP,
        re.I | re.S), _AT_START),
    (re.compile(
        r"\baffected by (?:your|the)\s+(.{0,46}?)" + _CITE_STOP,
        re.I | re.S), _AT_START),
    (re.compile(
        r"\bsquares of (?:a|an|the)\s+(.{0,46}?)" + _CITE_STOP,
        re.I | re.S), _AT_START),
)


#: Citing positions that must run **after** the general name substitution,
#: not before it. `#1080`.
#:
#: Everything in `_CITING` claims a printed *frame* and so can run on raw
#: text. This table claims nothing about the sentence: its anchor is a
#: `p<N>` **already standing in the spec**, which means the general pass
#: has already decided that conjunct is a power citation -- so
#: *"<ref> or <phrase>"* is a second citation by construction, whatever
#: frame the pair happens to sit in.
#:
#: **Which is why it is a second table rather than a sixth entry, and the
#: first attempt put it in `_CITING` and silently did nothing.**
#: `_granted` is called at the `fixed = _granted(...)` line *above*
#: `scrub` and `_named_powers`, so when `_CITING` runs the text still
#: holds the printed name and no `p<N>` exists for the pattern to anchor
#: on. The rebuild came back with the residue unchanged at 10 -- a pass
#: that reads exactly like a pass with nothing to do.
#:
#: That distinction is also why this is ONE entry and not six. `#1080`'s
#: remaining ten residues were costed as six more frames, on the premise
#: recorded at `_CITE_STOP_THROUGH_AND` that all ten are *"when you
#: use"*. Read in place, **none of the ten is**. They are three frames:
#:
#:     6   "<ref> or <tail>"      -- this table resolves these
#:     1   "end the <tail> effect"
#:     3   "the <tail> infusion"  -- cf:artificer-f2, a CHOICE frame
#:
#: A choice frame and an effect frame are not citing frames and do not
#: belong in `_CITING`; adding them there to clear a residue is the drift
#: `#1080` itself warns about. They stay, measured, on the issue.
#:
#: **92 characters and not the 46 the other positions use**, for the same
#: reason the `when you use` entry raised its own bound: the capture is
#: lazy and runs to the first stop word, which here sits past the name
#: rather than beside it. `f3042` reads *"...or shielding elixir deals 1d6
#: extra necrotic damage **on** its next attack"*, so the run is 48
#: characters and a 46 bound made the whole pattern fail to match -- one
#: residue of six left behind by two characters. `one` shrinks from the
#: longest prefix and every candidate is still an exact index hit plus
#: `cited`, so a longer run costs attempts rather than precision.
#:
#: `p\d+` and not a general ref shape, deliberately. All six residues
#: follow a power ref, and a loose pattern would let this fire after an
#: item or monster-ability ref where the second conjunct is far less
#: likely to be a power -- `_MONSTER_ABILITY`'s note records three wrong
#: swaps that arrived exactly that way, two of them in no finding list.
_CITING_LATE: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(
        r"\bp\d+\s+or\s+(?:your|the|a|an)?\s*(.{0,92}?)" + _CITE_STOP,
        re.I | re.S), _AT_START),
    # **The same conjunct with the operands the other way round.** `#1660`.
    # The pattern above anchors on a resolved ref and captures the tail
    # *after* it, so `"either <name> or p1831"` -- the name FIRST -- was
    # never reachable by it. Four specs print exactly that and had been
    # read as a vocabulary problem for three sessions: the name is two
    # ordinary English words, so `identifies` waives it by design and
    # `leaks.py`'s tree-wide walk calls them clean.
    #
    # The anchor is the word `either`, not a bare `or`. That is what keeps
    # it a position rather than a guess -- an alternation introduced by
    # `either` and closed by an already-resolved `p<N>` is a citation by
    # construction, which is the same argument `_label_refs` makes about a
    # label before a colon. A bare `\bor\s+p\d+` would capture the tail
    # of any sentence that happens to end beside a ref.
    #
    # Measured over all **16** spec-bearing tables before landing: the
    # pattern matches **5** places in the whole corpus, 4 of which are the
    # four `#1660` predicted and 1 of which captures a phrase that
    # resolves to nothing and is therefore left alone. So the blast radius
    # is the finding, not a hope.
    #
    # `_AT_END` rather than `_AT_START`: the article is consumed by the
    # pattern, so anything extra inside the run is a **prefix** to the name
    # -- and that anchor is also the one carrying the `_OWN_THING` guard,
    # which is wanted here for the same reason the positions above want it.
    #
    # The other two specs in `#1660`'s group are zone frames -- the area
    # *of* the thing, inside *your own* thing -- and are deliberately NOT
    # matched here. They are a different position and stay recorded.
    (re.compile(
        r"\beither\s+(?:the|your|a|an)?\s*(.{0,92}?)\s+or\s+p\d+\b",
        re.I | re.S), _AT_END),
)


#: `summon(s) a|an|the|one|two|four <name>`, with the article captured so
#: the substitution keeps it. `#1635`, `#1669`.
#:
#: **The frame is the proof and it has to be, because neither general test
#: can see these names.** Measured on `x10_82`, whose printed name is four
#: words:
#:
#:     identifies(name, [ref], indexing_vocabulary())   False
#:     _uniquely_owned(name, holders)                   False
#:
#: `identifies` refuses it because every content word is in the indexing
#: vocabulary and there are only two of them -- *"two ordinary words in a
#: row is chance"*, which is its own note and correct in general.
#: `_uniquely_owned` refuses it because a stat block prints the same name.
#: So the name never reaches `by_word` and the printed phrase survives in
#: the spec, which `spec.py` hands an author verbatim -- tier 2 by
#: `#447`'s ordering.
#:
#: The stop set is the words a clause continues with after the creature,
#: so the capture ends at the creature rather than running into the rest
#: of the sentence.
#:
#: **`instead` is in it because the gate found the next two rows**, which
#: is the measured-before-shipping discipline paying twice over. `f3542`
#: and `f3543` read *"you can choose to summon a <creature> instead of a
#: <ref>"* -- the second creature already swapped and the first did not,
#: because the capture ran past it looking for a stop and never found one.
#: One word in this set, two leaks closed.
_SUMMONS = re.compile(
    r"\b(summons?\s+(?:a|an|the|one|two|four)\s+)"
    r"([A-Za-z][A-Za-z' -]{2,40}?)"
    r"(?=[.,;)]|\s+(?:in|to|that|which|with|within|adjacent|as|and|or|up"
    r"|from|at|instead)\b|$)",
    re.I,
)


#: The spec tables whose text **is** a stat block, so a printed ability
#: name in one of them may genuinely be the creature's own.
#:
#: `monster_power` is the obvious one. `associate` and `companion` are the
#: two that are easy to get wrong and `#1732` found both by measuring:
#: their specs carry the creature's own ability headings, so they belong
#: on this side despite being character-side tables by every other
#: reading. `companion_power` is here for the same reason it is in
#: `_STAT_BLOCK_SPECS`'s own sibling list in `leaks.py`.
_STAT_BLOCK_SPECS = frozenset({"monster_power", "associate", "companion",
                               "companion_power"})

#: A creature ref. Deliberately the same shape `leaks._CREATURE_REF` uses,
#: because the two halves of this arrangement answer the same question and
#: `_cross_reference_rest`'s own docstring records what it cost when they
#: drifted apart.
_CREATURE_REF = re.compile(r"^m\d+")


def _creature_reprint_index(
    names: dict[str, dict[str, str]], rowed: set[str]
) -> dict[str, str]:
    """Printed names that are a crowd of monster abilities plus one row.

    A creature's ability is routinely named for the character card it
    echoes, so one printed phrase can carry twenty-odd refs of which
    exactly one is a thing a character could own. `#1732` measured the
    shape on `#1660`'s last three unresolved specs:

        3 words, 23 refs   22 monster abilities + p2473      + 1 alias
        3 words,  5 refs    3 monster abilities + p1164      + 1 alias
        3 words, 23 refs   21 monster abilities + rt:r2-t4   + 1 alias

    Neither general test can reach these. `identifies` waives the phrase
    because every word is ordinary English, and `_uniquely_owned` counts
    whole names, so 23 holders is 23 however many of them are the same
    card reprinted.

    **`> 2` words, and that threshold is the whole of why this is small.**
    Measured by planting each loosening and counting the specs the pass
    rewrites, against a control that is this same harness on the committed
    code (74 specs either way -- the pass is not idempotent on an
    already-scrubbed build, so the control is not zero and a raw count here
    means nothing):

        > 2 words   -- live     4 specs
        >= 2 words              34
        >= 1 word              346
        crowd test made dead     0

    So each step down is an order of magnitude, and the one-word step is
    the error `#1732` predicted from the other end: it lists *"longest
    match first, or a shorter name inside a longer one gets substituted"*
    as a thing to get right, and a one-word weapon noun is a **category
    word** whose crowd of monster abilities is a coincidence.

    The threshold is therefore not a tuning knob, and it is the same one
    `_uniquely_owned` picked for the same stated reason -- *"two ordinary
    words in a row is chance"*. At `> 2` the admitted population is **22
    names**, no one of which is a substring of another, so the
    longest-first ordering in `_creature_reprints` is belt-and-braces
    today rather than load-bearing.

    **`leaks._one_real_owner` makes a similar collapse and its docstring
    says the reasoning does not transfer to a scrub.** It is right about
    its own argument and this is a different one. That collapse *prefers*
    the rowed candidate, which is a heuristic it can afford because it only
    reports -- *"the finding is still true and only the attributed ref is
    off"*. This requires the crowd to be creatures and the survivor to be a
    row, so the warrant is semantic rather than preferential: a feat, a
    racial trait, an item block or a power cannot be citing one particular
    monster's ability, and `_STAT_BLOCK_SPECS` holds the tables where it
    could.
    """
    by_phrase: dict[str, list[str]] = {}
    for ref, entry in names.items():
        low = ((entry.get("name") or "").strip()).lower()
        if len(low.split()) <= 2 or ref.startswith("x12_"):
            continue
        by_phrase.setdefault(low, []).append(ref)
    out: dict[str, str] = {}
    for phrase, refs in by_phrase.items():
        creatures = [r for r in refs if _CREATURE_REF.match(r)]
        # **A `comp:` ref is a stat-block ability wearing another prefix**,
        # so it is excluded as a *target* and not only as a table. Latent
        # rather than live -- measured, 22 names admitted and their targets
        # are 16 `p`, 3 `f`, 2 `i` and 1 `rt` -- but the whole warrant here
        # is that the survivor is a thing a character owns, and a
        # companion's ability is not.
        character = [r for r in refs
                     if not _CREATURE_REF.match(r)
                     and not r.startswith(("x_", "comp:"))
                     and r in rowed]
        # **Two or more creatures, not one.** A single creature beside a
        # single character card is the ordinary ambiguous pair, and nothing
        # here says which an author meant. The warrant is that a *crowd* of
        # monster abilities cannot be what a feat is citing.
        if len(creatures) >= 2 and len(character) == 1:
            out[phrase] = character[0]
    return out


def _creature_reprints(spec: str, reprints: dict[str, str], ref: str) -> str:
    """Swap a reprinted phrase for the one row that could own it.

    Longest phrase first, which costs nothing at the measured population
    of 21 and is the ordering every other pass here uses -- see
    `_weapon_list` and `_clause_self_ref`, both of which carry a comment
    about a shorter name matching inside a longer one.
    """
    for phrase in sorted(reprints, key=len, reverse=True):
        target = reprints[phrase]
        # Its own name is its own business, the same exemption
        # `leaks._unswapped_names` makes.
        if target.startswith(ref) or ref.startswith(target):
            continue
        spec = re.sub(rf"\b{re.escape(phrase)}\b", target, spec, flags=re.I)
    return spec


#: `_tails`' last answer, with how many names there were when it was made.
_TAILS: tuple[int, list[tuple[str, str]]] = (-1, [])


def _tails(names: dict[str, dict[str, str]]) -> list[tuple[str, str]]:
    """Every `<Parent>: <Tail>` name as `(ref, tail)`. Kept while no name is
    added: the passes that ask mint names as they go, and never change one."""
    global _TAILS
    if _TAILS[0] != len(names):
        _TAILS = (len(names), [
            (ref, tail) for ref, entry in names.items()
            if ":" in (name := entry.get("name") or "")
            and len(tail := name.split(":", 1)[1].strip()) > 5])
    return _TAILS[1]


def _cited_tails(spec: str, names: dict[str, dict[str, str]]) -> str:
    """Swap a printed colon tail for the ref the spec already cites.

    A card named `<Parent>: <Tail>` is printed in running prose by its
    **tail** alone -- *"if you choose the shielding elixir infusion"* --
    and every index here is keyed on the whole name, so the tail survives
    as prose. `#1141`, and `#1033` indexed the tails into `by_name` for
    the *positional* passes, which none of these three sentences is in.

    **The spec's own citation is the evidence, so this makes no
    judgement about the words.** Both doors into the general swap refuse
    these for the reason `#1635` measured -- two ordinary content words,
    so `identifies` calls it chance, and `holders` counts whole names, so
    `_uniquely_owned` has never heard of the tail. What is different here
    is that the sentence **names the referent in the same spec**: `f3023`
    cites `p10187` and prints `p10187`'s tail, so there is nothing to
    disambiguate and no coincidence to guard against.

    That is `leaks.py --cited`'s own argument, which needs no waiver for
    exactly this reason, applied to the scrub rather than to the gate.

    Three sites today -- `cf:artificer-f2` twice and `f3023` once -- and
    the rule cannot reach a fourth wrongly: a tail is only swapped for a
    ref the spec was already pointing at.
    """
    from .sanitise import scrub

    found: dict[str, str] = {}
    low = spec.lower()
    for ref, tail in _tails(names):
        if tail.lower() not in low:
            continue
        if not re.search(rf"\b{re.escape(ref)}\b", spec):
            continue
        # A power beats its class-feature twin, which is `_rank`'s order
        # and the same reasoning: the two are one printed card and the
        # `p` ref is the one a row can use.
        if _rank(ref) > _rank(found.get(tail, "")):
            found[tail] = ref
    return scrub(spec, found) if found else spec


def _summoned(spec: str, by_summon: dict[str, str], own: str) -> str:
    """Swap a summoned creature's printed name for its ref, by position.

    Thirty-two sites across `class_feature` (22), `power` (7) and
    `item_block` (1), every one resolving **uniquely** to an `associate`
    or `companion` ref -- measured before this was turned on, which is
    what the `_CITING` table's own note asks for.

    `by_summon` is scoped to those two tables for the reason its own note
    gives: the commonest collision here is with a stat block of the same
    printed name, and the two tie in `_rank`.

    A row does not summon itself: the guard matters because a
    `companion` row's own spec describes the creature, and
    `_self_named_clauses` handles that case positionally elsewhere.
    """
    def swap(m: re.Match[str]) -> str:
        found = by_summon.get(_low(m.group(2).strip()))
        if not found or found == own:
            return m.group(0)
        return m.group(1) + found

    return _SUMMONS.sub(swap, spec)


def _flanked_lists(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """Run `_flanked_list` over every spec table, as a LATE post-pass.

    **It has to be late, and the first draft was not.** Placed inside
    `_cross_reference_rest`'s own loop -- beside `_cited_tails`, which is
    where it looks like it belongs -- it changed **nothing**, because its
    entire anchor is a pair of already-resolved refs and the ones it needs
    are not resolved until several passes later. Probed on `f1411` at that
    point: both flanks still printed names, so the pattern had nothing to
    match. The harness said the function worked and the rebuild said 0
    specs moved; the function was right and the placement was wrong.

    So it belongs here, with `_swap_sub_options` and `_hand_swaps`, and
    for the reason `_hand_swaps` gives in its own words -- *"it needs the
    whole name index, which does not exist earlier"*. This needs the whole
    set of resolved refs, which is the same argument one layer along.

    Every table with a `spec`, asked of the schema rather than listed, for
    the reason `CLAUDE.md` now gives twice: a list of them has gone stale
    twice already.
    """
    tables = sorted(
        t
        for (t,) in out.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if {"ref", "spec"}
        <= {r[1] for r in out.execute(f"PRAGMA table_info({t})")}
    )
    # **The weapon index is built once, not per spec.** 26,654 specs
    # carry text, and rebuilding a 117-entry index inside the loop is the
    # quadratic shape this file has paid for three times.
    one_weapon: dict[str, list[str]] = {}
    for ref, row in names.items():
        nm = ((row or {}).get("name") or "").strip().lower()
        if nm and re.fullmatch(r"w\d+", ref):
            one_weapon.setdefault(nm, []).append(ref)
    weapons = {nm: refs[0] for nm, refs in one_weapon.items() if len(refs) == 1}
    by_family = _family_index(names)
    moved = 0
    for table in tables:
        rows = list(
            out.execute(f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL")
        )
        for ref, spec in rows:
            fixed = _weapon_list(_flanked_list(spec, by_family), weapons)
            if fixed != spec:
                out.execute(
                    f"UPDATE {table} SET spec=? WHERE ref=?", (fixed, ref)
                )
                moved += 1
    return moved


#: A stat-block ability HEADER, read as what FOLLOWS the ability's name:
#: a usage word, a bracketed keyword, an aura radius, or a colon. `#1239`.
#:
#: **After the token, not before it, and that distinction is the finding.**
#: My first version looked for a colon, the word `power`, or a stat label
#: *preceding* the name. It scored 5 of 24 and was wrong both ways -- it
#: missed `<name> Encounter` and `<name> (fire)`, which are headers whose
#: evidence sits after the name, and it would have counted
#: `"you gain the rampaging <name> power"` as a header because `power` is
#: three words along. A stat block puts the usage and the keywords after
#: the name, so that is where the proof is.
_ABILITY_HEADER = re.compile(
    r"^(?:\s*\(|\s*:|\s+(?:Encounter|At-Will|Recharge|Aura\s+\d|Daily"
    r"|Standard|Minor|Move|Free|Immediate)\b)",
    re.I,
)


def _opaque_in_a_header(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """De-opaque an `x_m####a#` token standing in a stat-block header.

    `#1239`. The general index mints `x_<ref>` when a monster ability's
    ref turns up where monster refs are not trusted -- a foreign
    creature's ability, or a table whose rows are not creatures. That is
    the right default and it is wrong in one position: a spec that
    **embeds a stat block** writes that creature's ability headers
    verbatim, and there the ability ref is exactly what is meant.

    Measured over all 16 spec-bearing tables before landing:

        x_m tokens naming a monster POWER        24
          in a stat-block ability header          4
          in running prose                       20

    and all four of the 4 have a real `monster_power` row to point at.
    The 20 are the opposite fault -- ordinary vocabulary swallowed -- and
    are **not** touched here: the token is opaque, so the printed words
    are already gone, and restoring them means deciding not to substitute
    *during* the scrub rather than repairing afterwards. Different
    change, different risk, same issue.

    So this is additive and one-directional, like `_flanked_list` and
    `_own_space_is_a_feature`: it only ever turns an opaque token into a
    ref that resolves, and never the other way.
    """
    moved = 0
    tables = sorted(
        tb
        for (tb,) in out.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if {"ref", "spec"}
        <= {r[1] for r in out.execute(f"PRAGMA table_info({tb})")}
    )
    real = {r for (r,) in out.execute("SELECT ref FROM monster_power")}
    for table in tables:
        rows = list(
            out.execute(f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL")
        )
        for ref, spec in rows:
            fixed = spec
            for hit in list(re.finditer(r"\bx_(m\d+a\d+)\b", spec)):
                if hit.group(1) not in real:
                    continue
                if not _ABILITY_HEADER.match(spec[hit.end():hit.end() + 22]):
                    continue
                fixed = fixed.replace(hit.group(0), hit.group(1))
            if fixed != spec:
                out.execute(
                    f"UPDATE {table} SET spec=? WHERE ref=?", (fixed, ref)
                )
                moved += 1
    return moved


def _own_space_is_a_feature(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """A creature cannot be inside its OWN space, so that ref is a feature.

    `#1698`. `m2105a3` reads *"If the `m2105` is in the space of a
    `m2105`, it teleports to any other square in the space of a
    `m2105`"* -- the same ref three times, and the second and third are
    nonsense: a creature is not a thing it stands inside. The printed
    sentence names a **trap**, whose complete printed name is also the
    first word of the creature's two-word name, and the scrub's
    self-reference fragment pass claimed the word first.

    **The contradiction is the evidence and the trap is the answer.** Two
    independent conditions, both required:

    * the spec says *"in the space of <X>"* where `<X>` is the row's own
      creature -- which cannot be true;
    * one word of that creature's printed name is the **whole** printed
      name of a `t:` entry -- so there is exactly one thing the sentence
      could mean.

    Measured over every spec-bearing table before landing:

        creature fragments that are another entry's whole name   1,723
          of those, where the owner is a TRAP                        3
          of those 3, whose spec carries the frame                   1
          occurrences in it                                          2  of 3

    So this rewrites **two** refs in one spec, and the row's first
    citation -- *"if the `m2105` is ..."* -- is correctly left alone,
    because it is outside the frame and does mean the creature.

    **The frame excludes a possessive, and that cost a wrong issue.** I
    first matched `in a space of the <ref>` without it, which reads
    *"in a space of the creature's CHOICE adjacent to the creature"* --
    an ordinary grab-drag clause, printed on three other creatures -- as
    the same contradiction, and I filed `#1719` on the strength of it.
    `(?!'s|\u2019s)` is why that is not three false rewrites here.

    Why not the general rule the issue proposed (*"a real name outranks a
    derived one"*): applied to all 1,723 it re-points mostly-correct
    substitutions, which is `#1669`'s mistake an order of magnitude
    larger. The trap row is the whole defect population.
    """
    whole: dict[str, list[str]] = {}
    for ref, row in names.items():
        nm = ((row or {}).get("name") or "").strip().lower()
        if nm:
            whole.setdefault(nm, []).append(ref)

    moved = 0
    tables = sorted(
        tb
        for (tb,) in out.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if {"ref", "spec"}
        <= {r[1] for r in out.execute(f"PRAGMA table_info({tb})")}
    )
    for table in tables:
        rows = list(
            out.execute(f"SELECT ref, spec FROM {table} WHERE spec IS NOT NULL")
        )
        for ref, spec in rows:
            own = re.match(r"^(m\d+)a\d+$", ref)
            if not own:
                continue
            mine = own.group(1)
            nm = ((names.get(mine) or {}).get("name") or "").lower()
            traps = [
                owner
                for word in re.findall(r"[a-z']+", nm)
                if len(word) > 2
                for owner in whole.get(word, ())
                if owner.startswith("t:")
            ]
            if len(traps) != 1:
                continue
            frame = re.compile(
                r"((?:in|within|into)\s+(?:the|a|an|any other)?\s*"
                r"squares?\s+(?:in\s+)?(?:the\s+)?(?:space\s+of\s+)?"
                r"(?:a|an|the)?\s*)" + mine + r"\b(?!'s|\u2019s)",
                re.I,
            )
            # `t=` binds the loop variable; a bare closure here is B023
            # and the same fix `#1398` records for the suspend handlers.
            fixed = frame.sub(lambda m, t=traps[0]: m.group(1) + t, spec)
            frame2 = re.compile(
                r"((?:in|within|into)\s+(?:the|a|an)?\s*space\s+of\s+"
                r"(?:a|an|the)?\s*)" + mine + r"\b(?!'s|\u2019s)",
                re.I,
            )
            fixed = frame2.sub(lambda m, t=traps[0]: m.group(1) + t, fixed)
            if fixed != spec:
                out.execute(
                    f"UPDATE {table} SET spec=? WHERE ref=?", (fixed, ref)
                )
                moved += 1
    return moved


def _family_index(names: dict[str, dict[str, str]]) -> dict[tuple[str, str], str]:
    """Each name under its ref's family, for `_flanked_list`. **Once a build**:
    made anew for every spec it was 20 of a build's 33 minutes."""
    index: dict[tuple[str, str], str] = {}
    for ref, row in names.items():
        nm = ((row or {}).get("name") or "").strip().lower()
        if not nm:
            continue
        family = re.match(r"^([a-z]{1,4}:|[a-z])", ref)
        if family:
            index.setdefault((family.group(1), nm), ref)
    return index


def _flanked_list(spec: str, index: dict[tuple[str, str], str]) -> str:
    """A list element between two resolved refs of one family is a ref too.

    `#1660`'s weapon group. A spec reads *"bonus to damage rolls with the
    `w3670`, the <element>, and the `w3666`"* -- both neighbours already
    resolved by the general substitution, and the one between them left as
    a printed name because it is a short ordinary phrase that `identifies`
    waives by design.

    **The flanks are the evidence, and their FAMILY is the other half of
    it.** Resolving the element by name alone gets the wrong ref:
    `_rank` scores a weapon and a monster ability equally (both 1), so the
    tie breaks on iteration order and this element resolves to a monster's
    ability. The neighbours are `w` refs, the element is the same kind of
    thing as its neighbours, and that narrows the candidates to one.

    Measured over all 16 spec-bearing tables before landing:

        list elements flanked by two resolved refs      226
          of those, the element resolves to any ref       1
          and resolving it by the flanks' family gives   the weapon

    So the pass changes exactly one spec today, and the 225 others are
    elements that name nothing -- left alone, because an element that
    resolves to no ref is ordinary prose and this pass has no opinion
    about it.

    Runs **after** the general substitution for the same reason
    `_CITING_LATE` does: its whole anchor is a ref that pass put there.
    """
    def swap(m: re.Match[str]) -> str:
        left, element, right = m.group(1), m.group(2), m.group(3)
        fam_l = re.match(r"^([a-z]{1,4}:|[a-z])", left)
        fam_r = re.match(r"^([a-z]{1,4}:|[a-z])", right)
        if not fam_l or not fam_r or fam_l.group(1) != fam_r.group(1):
            return m.group(0)
        found = index.get((fam_l.group(1), element.strip().lower()))
        if not found:
            return m.group(0)
        return m.group(0).replace(element, found, 1)

    return _FLANKED.sub(swap, spec)


#: The comma that separates two members of a printed list, with the
#: conjunction the last one carries. `#1660`.
#:
#: **Commas only, and a bare *"or"* is deliberately NOT a separator.**
#: Splitting on the conjunction too takes `_weapon_list` from 22 specs to
#: 54, and the extra 32 are two-member phrases -- *"a thrown weapon such as
#: a dagger or a javelin"*. Every one is a real printed cross-reference and
#: so a real leak; none of them is a *list*, and three-or-more membership is
#: the entire evidence this pass rests on. Widening the separator keeps the
#: substitution and throws away the argument for it.
_LIST_COMMA = re.compile(r",\s*(?:and\s+|or\s+)?")

#: The determiner a printed list member carries, which is not part of the
#: name -- `a`, `an`, `the`, `your`, and the conjunction the final member
#: of a list begins with.
_MEMBER_DET = re.compile(r"^(?:and\s+|or\s+)?(?:an?|the|your)\s+", re.I)


def _weapon_list(spec: str, one_weapon: dict[str, str]) -> str:
    """A printed list of weapons makes each of its members a weapon. `#1660`.

    `_flanked_list` beside this resolves an element between two **already
    resolved** refs. These four feats have no such anchor: *"If you are
    attacking with a hand crossbow, a repeating crossbow, a shortbow, a
    shuriken, or a sling"* is five printed names and the general
    substitution resolved none of them, because **every one is ambiguous
    the same way** -- each names one weapon and also between 13 and 60
    monster abilities, since a creature's ranged attack is named for the
    weapon it holds.

    So the family of the neighbours cannot narrow anything: all five share
    the identical two-family ambiguity. What settles it is that each member
    has exactly **one** weapon candidate, and that two or more *adjacent*
    members do, which no list of monster abilities would.

    A member with no unique weapon candidate is left exactly alone --
    *"one-handed weapon"* and *"light blade"* are groups rather than
    weapons and resolve to no `w` ref at all, which is the right answer and
    is why the pass does not need to know what a group is.

    **Spans, and the version that substituted by name was wrong.** The
    licence is earned by a *run* of adjacent members; the substitution has
    to be confined to that run. Replacing the name everywhere in the spec
    instead rewrote text the run says nothing about -- `race.r58` reads
    *"though r3 might devote themselves to the longsword, wild elves have
    for millennia relied on the spears"*, where the comma is a clause
    boundary and not a list, and it was being rewritten on the strength of
    a genuine list elsewhere in the same paragraph. Two specs and one power
    came out that way and all three looked plausible.

    **A member's name sits at either END of its segment, not across it.**
    The first member's segment is the whole lead-in -- *"If you are
    attacking with a hand crossbow"* -- so the name is its tail; the last
    member's segment runs on into the rest of the sentence -- *"or a sling
    and you have proficiency with that weapon"* -- so the name is its head.
    Checking only the tail left every list's final member a printed name
    while the rest resolved, which reads as the pass working.
    """
    cuts = [(m.start(), m.end()) for m in _LIST_COMMA.finditer(spec)]
    if len(cuts) < 2:
        return spec
    bounds = []
    at = 0
    for a, b in cuts:
        bounds.append((at, a))
        at = b
    bounds.append((at, len(spec)))
    # The weapon each segment names, as an absolute span, or nothing.
    hit: dict[int, tuple[int, int, str]] = {}
    for i, (a, b) in enumerate(bounds):
        seg = spec[a:b]
        lead = len(seg) - len(_MEMBER_DET.sub("", seg.lstrip()))
        lead += len(seg) - len(seg.lstrip())
        words = _MEMBER_DET.sub("", seg.strip()).split()
        for size in range(min(4, len(words)), 0, -1):
            for tail in (True, False):
                phrase = " ".join(words[-size:] if tail else words[:size])
                # **Trailing punctuation off, which cost the final member
                # of five lists.** The last member runs into the sentence
                # end -- `"and throwing hammer."`, `"and falchion."` --
                # so a head-anchored phrase carries the stop and matched
                # nothing, leaving one printed name in a list whose other
                # members all resolved. `rstrip` of a character SET, which
                # is right here and is the trap the memo on `str.strip`
                # records for a suffix.
                phrase = phrase.rstrip(".,;:)")
                ref = one_weapon.get(phrase.lower())
                if not ref:
                    continue
                found = (seg.lower().rfind(phrase.lower()) if tail
                         else seg.lower().find(phrase.lower()))
                if found < 0:
                    continue
                hit[i] = (a + found, a + found + len(phrase), ref)
                break
            if i in hit:
                break
    # **Two ADJACENT members, and adjacency stops at a sentence end.** A
    # paragraph has plenty of commas, and the comma test alone read three
    # pairs of separate sentences as lists: `cf:druid-sentinel-f0s1` says
    # *"When wielding a one-handed mace ... When wielding a staff or a
    # two-handed mace"* -- two sentences, and *mace* there is the weapon
    # GROUP rather than the weapon, so the substitution was wrong on both
    # counts. A full stop or a line break between two members means they
    # are not members of one list.
    # **Measured between the two NAMES, not between the two segments.**
    # Looking at the separator alone passes a pair whose sentence break
    # sits *inside* a segment, which is `race.r58`: its segments are
    # `"...devote themselves to the longsword"` and `"...relied on the
    # spears ... .\nBenefits: You gain proficiency with the javelin"`, so
    # the gap between the segments is the comma and the gap between the
    # two weapon names holds a full stop. One real list later in the same
    # paragraph was licensing a clause boundary two sentences earlier.
    def joined(i: int, j: int) -> bool:
        gap = spec[hit[i][1]:hit[j][0]]
        return not any(c in gap for c in ".;\n")

    # **A RUN of three, not a pair** -- and this guard and `joined` above
    # are **mutually redundant, which the plant says and neither docstring
    # would have.** Measured as a 2x2:
    #
    #     run>=3  gap kept    21 specs
    #     run>=3  gap dropped 21        the gap test adds nothing here
    #     run>=2  gap kept    22        the run test saves one here
    #     run>=2  gap dropped 26        neither: five wrong specs
    #
    # So planting either alone proves almost nothing and the plant that
    # matters removes **both** -- `two-independent-guards-make-each-others
    # -plants-pass`, arriving in an ETL pass. The five the pair excludes:
    #
    #     cf:druid-sentinel-f0s1  two sentences, and `mace` is the GROUP
    #     cf:assassin-executioner-f2s2
    #     feat.f1237              the same weapon in two separate clauses
    #     monster_power.m2647a2   a header fragment, not a list
    #     power.p634              `a light blade or a spear` -- two, and
    #                             one of them is a group
    #
    # Both are kept rather than one: they exclude for different reasons --
    # how many members resolve, and whether a sentence ends between them --
    # and a corpus that grows will stop making them interchangeable.
    keep: set[int] = set()
    run: list[int] = []
    for i in sorted(hit):
        if run and (i - run[-1] != 1 or not joined(run[-1], i)):
            if len(run) >= 3:
                keep |= set(run)
            run = []
        run.append(i)
    if len(run) >= 3:
        keep |= set(run)
    if not keep:
        return spec
    out = spec
    for i in sorted(keep, reverse=True):
        a, b, ref = hit[i]
        out = out[:a] + ref + out[b:]
    return out


#: `<ref>, the <element>, and|or the <ref>` -- a comma list whose outer two
#: members the general substitution already resolved. Both flanks required,
#: which is what makes it a position: one resolved neighbour is a sentence
#: that happens to mention a ref, and two with the candidate between them is
#: a list of like things. `#1660`.
_FLANKED = re.compile(
    r"\b((?:[a-z]{1,4}:)?[a-z]\d+)\s*,\s*(?:the|a|an|your)?\s*"
    r"([^,;]{2,60}?)\s*,\s*(?:and\s+|or\s+)?(?:the|a|an|your)?\s*"
    r"((?:[a-z]{1,4}:)?[a-z]\d+)\b",
    re.I,
)


def _granted(
    spec: str,
    by_name: dict[str, str],
    by_other: dict[str, str],
    own: str,
    rules: set[str],
    positions: tuple[tuple[re.Pattern[str], str], ...] | None = None,
) -> str:
    """Swap the name of a power a row says it grants you for its ref.

    **The one position in this corpus strong enough to need no argument.**
    A row saying *"you gain the X power"* is citing X, and the compendium
    writes the sentence that way everywhere -- `_GRANTS`'s note has the
    207-to-4 measurement. What made it invisible is the same thing that hid
    the five positions in `_elsewhere`: the names are two ordinary words, so
    `identifies` waives them and `leaks.py`'s tree-wide walk reports clean.

    **Both indexes, unlike `_elsewhere`, and that difference is the point.**
    `_elsewhere` resolves against printed *pages* only, and its docstring
    says why -- a ritual sharing a name with a power would point an author
    at the power. Here the sentence has *said* the thing is a power, so a
    row is the right answer and is tried first; a page is the fallback, for
    a pact boon or an animal companion that is a compendium page with no
    row of its own.

    Conjunctions split before matching, like `_elsewhere.swap`: one row
    grants two powers in a single clause and resolving from either end of a
    five-word run cannot reach both.
    """
    def one(run: str, anchor: str) -> str:
        words = run.split()
        for size in range(len(words), 0, -1):
            head, tail = (
                (words[:-size], words[-size:]) if anchor == _AT_END
                else (words[size:], words[:size])
            )
            name = _low(" ".join(tail))
            # **A demonstrative or third-person possessive before the name
            # means this row's own thing**, not a citation -- see
            # `_OWN_THING`. Only the end-anchored positions need the test:
            # a start-anchored run *begins* with the determiner, so every
            # candidate still holds it and fails to be a printed name on its
            # own. That is the guard arriving for free, and it is why
            # anchoring is a property of the position rather than a detail.
            if anchor == _AT_END and head and head[-1].lower() in _OWN_THING:
                continue
            ref = by_name.get(name) or by_other.get(name)
            # Its own name is its own business, and `cited` still has to
            # agree the phrase is not a rules term or nothing but function
            # words. `whole_name=` for the reason its note gives: the match
            # above was against an index of printed names, whole.
            if not ref or ref == own:
                continue
            # **Never a monster's ability**, and this was a real bug in the
            # first draft of this pass. A feat or class feature saying "you
            # gain the X power" is granting it to a *player*, so a monster
            # ability that happens to share the printed name is the wrong
            # row -- the `x_p4494` shape, arriving by a route the position
            # test cannot see. Three rows swapped that way and **two of
            # them were in no finding list**, so they would have shipped a
            # wrong ref silently. The position was right and the target was
            # not, which is why reading the sentence is not enough on its
            # own and this guard is in the resolver.
            if _MONSTER_ABILITY.match(ref):
                continue
            if not sanitise.cited(name, rules, whole_name=True):
                continue
            # **A power source, not a power.** See `_POWER_SOURCE_PHRASE`:
            # one card is printed under the same phrase that names its own
            # source -- `p929` -- so the two collide and `cited` cannot tell
            # them apart.
            if _POWER_SOURCE_PHRASE.match(name):
                continue
            kept = " ".join(head)
            pieces = (kept, ref) if anchor == _AT_END else (ref, kept)
            return " ".join(w for w in pieces if w)
        return run

    def swap(m: re.Match, anchor: str) -> str:
        run = m.group(1)
        parts = re.split(r"(\s*,\s*|\s+and\s+|\s+or\s+)", run)
        done = "".join(
            p if i % 2 else one(p, anchor) for i, p in enumerate(parts)
        )
        return m.group(0).replace(run, done, 1)

    # **Parameterised rather than copied**, so the late table at
    # `_CITING_LATE` gets every guard in `one` -- the monster-ability
    # refusal, the `_OWN_THING` determiner test, `cited`, the power-source
    # collision -- without a second resolver to keep in step. Each of those
    # four exists because something shipped a wrong ref without it.
    for pattern, anchor in (positions or _CITING):
        spec = pattern.sub(lambda m, a=anchor: swap(m, a), spec)
    return spec


#: The same name on the other side of the noun: "you gain the barbarian
#: **class feature** *<name>*". Rare -- one row in the corpus asks for it
#: -- and a name by construction in that position, exactly as a label
#: before a colon is.
_AFTER_NOUN = re.compile(
    r"\b(?:class feature|feature|power)\s+"
    r"([A-Z][\w'\u2019-]*(?:\s+[A-Z][\w'\u2019-]*){0,3})"
)

#: A word that may sit inside a title-case name without being capitalised.
_JOINER = r"(?:of|the|and|is|in|to|a|an)"

#: **A class feature named with no noun after it at all.** "When you use
#: your *<name>*, you and each ally adjacent to you can shift 1 square"
#: -- the largest single shape in the `c.class_feature()` queue, and
#: invisible to every pattern above because there is no *power* and no
#: *class feature* behind it to anchor on.
#:
#: Three things have to hold at once, because none of them is proof by
#: itself. The run must be **title case throughout** -- the page also
#: writes "your Charisma modifier", and the lower-case second word is
#: what says that phrase is not a name. It must be a **whole-phrase
#: match against the `cf:` index alone**, never `by_name`: the only
#: thing being claimed here is that a character has a class feature, so
#: a name whose sole holder is a power or a stat block is not a
#: candidate. And the run must be believable as a name at all, which is
#: `sanitise.identifies` -- see `_believable` for where its answer is
#: taken and the one place it is not.
_BARE_NAMED = re.compile(
    rf"\b(?:your|the)\s+"
    rf"([A-Z][\w'\u2019-]*(?:\s+(?:[A-Z][\w'\u2019-]*|{_JOINER})){{0,4}})"
)


#: The verbs that take a power for an object. A closed list, because the
#: whole of the guard below is the position and a position is only
#: evidence if the word that makes it is one of a few.
#:
#: Every one of these says *do the thing the row is named after*: you
#: **use** a power, **cast** it, **augment** it, **expend** it, **deal**
#: its damage, **replace** it with another. None of them takes an
#: abstract noun for an object in this corpus's register.
_CITES = (
    r"use[sd]?|using|cast|casts|casting|augment[s]?|augmented|augmenting"
    r"|invoke[sd]?|invoking|expend[s]?|expended|expending"
    r"|replace[sd]?|replacing|regain[s]?|regained|regaining"
    r"|deal[s]?|dealt|dealing|sustain[s]?|sustained|sustaining"
    r"|activate[sd]?|activating|trigger[s]?|triggered"
)

#: A determiner may stand between the verb and the name -- "use **your**
#: fey step", "augment **the** hand of blight" -- and is not part of it.
_THE = r"(?:your|the|a|an|this|that|its|his|her|their|each|one)"

#: **A power named as the object of a verb, with no noun behind it.** The
#: commonest citation form in the corpus and the one none of the three
#: patterns above can see: "when you cast *magic missile*", "whenever you
#: deal *sneak attack* damage", "when you augment *hand of blight*",
#: "Trigger: You use *shadow step*". Lower case, so `_BARE_NAMED`'s
#: title-case test refuses it; no *power* or *class feature* behind it, so
#: `_NAMED` never starts.
#:
#: **And the bare possessive**, which is the same claim with the verb left
#: out: "your *<name>* ends", "the bonus your *<name>* grants" --
#: `cf:avenger-f3` and `cf:warlord-marshal-f4s2` are the two.
#: `your` is taken and `the` is not: a character's possessive
#: says the thing belongs to them, which is what a power does, while
#: `the` in running prose introduces an ordinary noun phrase far more
#: often than it introduces a name.
#:
#: **And the two prepositions that take one.** "when you hit a creature
#: with *dire radiance*", "a bonus from *divine fortune*" -- the power is
#: the instrument rather than the object, and the sentence is saying the
#: same thing. No other preposition is here: *with* and *from* name what
#: an effect came out of, where *to*, *of*, *on* and *in* take an
#: ordinary noun far more often than they take a power.
#:
#: **Case-insensitive on the trigger and only there.** A sentence
#: beginning "Your divine challenge remains in effect" is the commonest
#: single miss this pattern had, because `your` is capitalised at a full
#: stop. The name itself is matched case-blind either way -- the index is
#: keyed on lower case -- so nothing is loosened by it.
_CITED = re.compile(
    rf"\b(?i:(?:{_CITES})\s+(?:{_THE}\s+)?|(?:with|from)\s+(?:{_THE}\s+)?|your\s+)"
    rf"([A-Za-z][\w'\u2019-]*(?:\s+[A-Za-z][\w'\u2019-]*){{0,4}})"
)


def _named_powers(
    spec: str,
    by_name: dict[str, str],
    own: str,
    by_feature: dict[str, str] | None = None,
    rules: set[str] | None = None,
    cls: str = "",
) -> str:
    """Swap `<name> power` for `<ref> power`.

    The other half of the same hole `_label_refs` closes. `identifies`
    waives a two-word phrase built of two ordinary words -- "magic
    missile", "fell might" -- because in running prose such a phrase is
    usually a coincidence. Immediately before the word *power* it is not
    a coincidence, and 33 of one item wave's 174 blocks were refused for
    no reason but this: the row was writable, the engine had every verb
    it needed, and there was nothing to name.

    Longest match first, so a three-word name is not left as a fragment
    of a two-word one.
    """

    def swap(m: re.Match) -> str:
        phrase, quals, noun = m.group(1), m.group(2) or "", m.group(3)
        words = phrase.split()
        qual = quals.split()
        # **A qualifier word can also be the last word of the name**, and
        # nothing was trying it. A two-word name whose **second** word is
        # also a qualifier (`cf:rogue-scoundrel-f4`) parsed as "the <first
        # word>" plus that qualifier, so the lookup saw the first word with
        # and without "the" and never the whole name -- the mirror image of
        # the bug the qualifier group was added to fix.
        # Fold them in from the right, most first, and fall back to the
        # plain reading.
        for take in range(len(qual), -1, -1):
            body = words + qual[:take]
            rest = " ".join(qual[take:])
            for size in range(len(body), 0, -1):
                tail = " ".join(body[-size:])
                # The card's own noun picks the kind. "Arcane
                # Empowerment" is a sorcerer daily and the artificer's
                # class feature, so a `p`-first tie-break sent two
                # artificer feats at a spell.
                ref = None
                if noun != "power" and by_feature:
                    ref = by_feature.get(_low(tail))
                ref = _pick(ref or by_name.get(_low(tail)) or "", cls)
                # **Only a `p` or a `cf:`.** `by_name` prefers a power on
                # a tie, but a name with no character-side counterpart
                # resolves onto a monster's stat block -- 112 specs were
                # pointing a feat at a claw. A feat modifies what a
                # character has; it has never modified a monster's
                # ability.
                if ref and ref[:1] not in ("p", "c"):
                    continue
                if ref and not ref.startswith(own):
                    head = " ".join(body[:-size])
                    return " ".join(
                        w for w in (head, ref, rest, noun) if w
                    )
        return m.group(0)

    def after(m: re.Match) -> str:
        ref = _longest(m.group(1), by_feature or {}, own, cls, prefix=True)
        return m.group(0).replace(m.group(1), ref, 1) if ref else m.group(0)

    def bare(m: re.Match) -> str:
        ref = _longest(m.group(1), by_feature or {}, own, cls, prefix=True,
                       rules=rules)
        return m.group(0).replace(m.group(1), ref, 1) if ref else m.group(0)

    def cited(m: re.Match) -> str:
        # `_THE` holds `a` and `an`, so the article the page printed is
        # inside the match and in front of the captured run. That is the
        # only thing separating the card from the power source it shares a
        # name with -- see `_cited_name`.
        before = m.group(0)[: m.start(1) - m.start(0)]
        ref = _cited_name(
            m.group(1), by_name, own, rules or set(), cls,
            behind_article=bool(sanitise.BEHIND_AN_ARTICLE.search(before)),
        )
        return m.group(0).replace(m.group(1), ref, 1) if ref else m.group(0)

    spec = _NAMED.sub(swap, spec)
    spec = _AFTER_NOUN.sub(after, spec)
    spec = _BARE_NAMED.sub(bare, spec)
    return _CITED.sub(cited, spec)


def _cited_name(
    phrase: str, by_name: dict[str, str], own: str, rules: set[str],
    cls: str = "", *, behind_article: bool = False,
) -> str:
    """The longest prefix of `phrase` that is a cited power's printed name.

    **The guard is the position plus two words, and nothing else is
    waived.** `sanitise.identifies` would refuse most of what this
    resolves, for the reason its own docstring gives: two ordinary
    English words in a row are a coincidence in running prose. Directly
    after *cast*, *augment*, *expend* or *deal* they are not running
    prose -- they are that verb's object, and the only objects these
    verbs take are powers. It is the same argument `_label_refs` makes
    for a colon and `_believable` makes for title case, one position
    along.

    The rest of `identifies` still applies, because its other clauses
    are about the phrase and not about where it was found:
    `sanitise.cited` is those clauses, asked rather than restated here.

    **Only a `p` or a `cf:`.** `by_name` prefers a power on a tie, but a
    name with no character-side holder resolves onto a stat block, and a
    character does not cast a monster's claw -- the guard the other three
    paths carry.
    """
    words = phrase.split()
    for size in range(len(words), 1, -1):
        name = _low(" ".join(words[:size]))
        ref = _pick(by_name.get(name) or "", cls)
        if not ref or ref[:1] not in ("p", "c"):
            continue
        if ref.startswith(own) or own.startswith(ref):
            continue
        if not sanitise.cited(name, rules):
            continue
        # **A power source, not a power** -- the same guard `_granted` has
        # carried since #1080, arriving here because this is the reader
        # that was missing it. `_granted`'s position refuses the phrase
        # outright; a citing verb takes the card as readily as the
        # category, so here it is the **article** that tells them apart.
        # See `sanitise.POWER_SOURCE_PHRASE` for the measurement: 5 of 5
        # citing positions are the card, 9 of 9 behind an article are the
        # source. #1152.
        if behind_article and sanitise.POWER_SOURCE_PHRASE.match(name):
            continue
        return " ".join([ref, *words[size:]])
    return ""


def _rank(ref: str) -> int:
    """How much `by_name` wants this row when several share a name.

    A power first, then a class feature, then anything else. The
    callers all refuse a row that is neither, so the order is not a
    preference but the difference between an answer and none.
    """
    if ref[:1] == "p":
        return 3
    if ref.startswith("cf:"):
        return 2
    return 1 if ref else 0


def _low(name: str) -> str:
    return name.lower().replace("\u2019", "'")


def _pick(ref: str, cls: str) -> str:
    """One holder out of an alternatives list, by who is speaking.

    A class-feature name held by several classes is indexed as `a/b/c`
    rather than as whichever class happened to be imported first --
    see `crossref`. This is where the list is narrowed.

    **The citing row's own class is the disambiguator and it was there
    all along.** A cleric feat that says "your the channelled feature" means
    the cleric's, and the row knows it is a cleric row. A build's slug
    is a prefix of its class's -- `cf:cleric-templar-f0` for a row whose
    class reads `cleric` -- so one test covers both.

    **A list that cannot be narrowed stays a list.** It is not a
    failure: a divine feat any of four classes may take really does
    cite any of the four, and those feats' own `prereq` already says so
    in as many words. A single ref there would be a wrong one, and a
    wrong ref is worse than a wide one -- it looks settled, and an
    author writes against it.
    """
    if "/" not in ref:
        return ref
    if cls:
        for one in ref.split("/"):
            if one == f"cf:{cls}" or one.startswith(f"cf:{cls}-"):
                return one
    return ref


def _believable(run: list[str], name: str, ref: str, rules: set[str]) -> bool:
    """Is a bare title-case run naming a class feature, or is it words?

    `sanitise.identifies` answers this, and it is asked rather than
    re-implemented, because a checker that disagrees with the scrubber is
    how 124 specs shipped a printed name the last time.

    **One clause of its answer is overridden and it is worth saying
    which.** `identifies` waives a two-word phrase built of two ordinary
    words, and its own docstring says out loud that the cost is missing a
    real name of that shape. The class features most cited in the corpus
    are exactly that shape -- two plain English words, one of them often
    the class's own noun -- so taking that clause here would refuse the
    cf:warlock-f4, the paladin's challenge and the rogue's attack,
    which between them are most of what the queue is asking for.

    What replaces it is the position, and it is the same argument
    `_label_refs` makes for a colon: a run that is **capitalised
    throughout** and matches a printed class-feature name **whole** is
    not a coincidence, because ordinary prose does not capitalise both
    halves of "your charisma modifier".

    The first clause is kept unchanged: a run that is itself a rules
    term is mechanics, never a name. And a **single** word gets the full
    test, because one capitalised word after "your" really is an ability
    score or a keyword more often than it is a feature.
    """
    if len(run) == 1:
        return sanitise.identifies(name, [ref], rules)
    return name not in rules


def _longest(
    phrase: str,
    by_feature: dict[str, str],
    own: str,
    cls: str = "",
    prefix: bool = False,
    rules: set[str] | None = None,
) -> str:
    """The longest run of `phrase` that is a class feature's printed name.

    `cf:` only, and that is the monster guard rather than a narrower one:
    the two positions this serves name a *class feature*, so a name whose
    only holder is a stat block is not a candidate at all. The other
    paths reach `by_name`, where a monster can win a tie, and have to
    refuse an `m` afterwards.

    `rules` turns `sanitise.identifies` on. The caller passes it for the
    position where the phrase is the whole of the evidence, and omits it
    where the surrounding words are already proof.
    """
    words = phrase.split()
    for size in range(len(words), 0, -1):
        run = words[:size] if prefix else words[-size:]
        if run[-1].islower():
            continue
        name = _low(" ".join(run))
        ref = _pick(by_feature.get(name) or "", cls)
        if not ref or ref.startswith(own) or own.startswith(ref):
            continue
        if rules is not None and not _believable(run, name, ref, rules):
            continue
        rest = words[size:] if prefix else words[:-size]
        return " ".join([ref, *rest] if prefix else [*rest, ref])
    return ""


def _named_feats(spec: str, by_feat: dict[str, str], own: str) -> str:
    """Swap `<name> feat` for `<ref> feat`.

    See `_NAMED_FEAT` for why the position is proof and why the index is
    the feats' own. Longest match first, so a three-word name is not
    left as a fragment of a shorter one -- `f651` whole, rather than its
    last two words.

    **The row's own name is not a reference to itself.** A feat page
    says "this feat" and never its own name, but a feat that prints a
    power card has the card filed under `f1091b` with the parent's name
    on it, so the pair share a name and the child would otherwise
    resolve onto the parent and back.

    **Any contiguous run, not only a suffix.** This tried suffixes alone, and
    the corpus does not put the name last -- it writes the name, then `as a
    bonus`, then the noun. So the capture was `<name> as a bonus`, the loop
    tried that whole run and then `as a bonus`, `a bonus`, `bonus`, and never
    the words that were the name. The name sat at the *head* of the run, where
    a suffix loop cannot reach it, on **4 rows** -- three of them a ranger leg
    and one a rogue feature, each granting a feat whose ref already existed.
    Nothing reported them: all four names are two ordinary English words, which
    `identifies` waives deliberately, which is the same gap #439 was in and has
    the same answer -- not a looser test, but the position-proved pass doing
    what its own docstring says. #440.
    """
    base = re.sub(r"[a-z]\d*$", "", own)

    def swap(m: re.Match) -> str:
        words = m.group(1).split()
        for size in range(len(words), 0, -1):
            for start in range(len(words) - size + 1):
                ref = by_feat.get(_low(" ".join(words[start: start + size])))
                if not ref or ref in (own, base):
                    continue
                head = " ".join(words[:start])
                tail = " ".join(words[start + size:])
                return " ".join(w for w in (head, ref, tail, "feat") if w)
        return m.group(0)

    return _NAMED_FEAT.sub(swap, spec)


#: **A racial trait, named where the sentence says it is one.** "the power you
#: chose through your *<name>* racial trait", "you must have the *<name>* racial
#: trait". Non-greedy and bounded like `_NAMED_FEAT`, and for the same reason:
#: the noun behind the run is what makes the position proof, so the run must not
#: swallow the sentence before it. #434.
#:
#: **And "racial *feature*", which the corpus writes just as often.** The noun
#: was `traits?` alone and four specs printed a trait's name in front of the
#: other word -- "your <name> racial feature", "the r6's <name> racial
#: feature". It is the same position and the same proof; one word was missing
#: from the pattern. #701.
_NAMED_TRAIT = re.compile(
    r"\b([A-Za-z][\w'\u2019-]*(?:\s+[A-Za-z][\w'\u2019-]*){0,4}?)"
    r"\s+racial\s+(?:traits?|features?)\b"
)


def _named_traits(spec: str, by_trait: dict[str, str], own: str) -> str:
    """Swap `<name> racial trait` for `<ref> racial trait`.

    The same shape as `_named_feats`, and filed because `identifies` cannot
    help here: **every one of the thirty names involved is two ordinary English
    words**, which it waives deliberately as coincidence. The noun is what
    settles it. `leaks.py --specs` was green over all of them for exactly that
    reason -- and so is `leaks.py` over this comment, which is why the names are
    not in it: a worked example here would be the leak this pass removes.

    **Any contiguous sub-run, not only a suffix**, which is #440's lesson paid
    forward rather than relearned: the corpus writes "the power you chose
    through your `<name>` racial trait", so the name sits in the *middle* of the
    captured run and both a prefix and a suffix loop miss it.

    30 positions resolve at the time of writing -- 15 feats and 15 items -- where
    #434 counted 9 by a name search without a position. 16 more positions hold no
    trait name at all ("your own racial trait") and are left alone.
    """
    base = re.sub(r"[a-z]\d*$", "", own)

    def swap(m: re.Match) -> str:
        words = m.group(1).split()
        for size in range(len(words), 0, -1):
            for start in range(len(words) - size + 1):
                ref = by_trait.get(_low(" ".join(words[start: start + size])))
                if not ref or ref in (own, base):
                    continue
                head = " ".join(words[:start])
                tail = " ".join(words[start + size:])
                # **The printed noun is kept, not normalised to "trait".**
                # The pattern matches either word now, and rewriting
                # "feature" to "trait" would edit the card's own prose while
                # claiming only to swap a name. #701.
                noun = m.group(0).split()[-2:]
                return " ".join(
                    w for w in (head, ref, tail, " ".join(noun)) if w
                )
        return m.group(0)

    return _NAMED_TRAIT.sub(swap, spec)


#: `This benefit replaces <name>.` -- how every variant race's page ends a
#: paragraph. The run is bounded and non-greedy for `_NAMED_FEAT`'s reason,
#: and terminated on the full stop because the name is the rest of the
#: sentence rather than being followed by a proof noun. #701.
_REPLACED = re.compile(
    r"\breplaces\s+([A-Za-z][\w'\u2019-]*(?:\s+[A-Za-z][\w'\u2019-]*){0,4}?)"
    r"(?=\s*[.;\n]|$)"
)


def _replaced_traits(spec: str, by_trait: dict[str, str], own: str) -> str:
    """Swap the trait a variant race says it replaces for that trait's ref.

    The fifth position-based pass, and it exists for the reason the four
    above it do: `identifies` waives a phrase of two ordinary words because
    in running prose such a phrase is usually coincidence, and both of these
    names are exactly that shape. **Here it is never coincidence.** A phrase
    directly after "replaces", at the end of its sentence, inside a racial
    block, is the name of a thing being replaced -- and the things a racial
    block replaces are its parent's traits.

    `_uniquely_owned` cannot reach these either, and the threshold is why:
    it believes a name printed by exactly one row, but only at **more than
    two words**, and both of these are two. Lowering that threshold is not
    the fix -- there are 11,680 uniquely-owned two-word names and 1,264
    one-word ones, so believing them all would substitute a ref for every
    coincidental pair in the corpus. The position costs nothing and reaches
    the same four specs.

    Sub-runs rather than the whole match, the way `_named_traits` does it:
    the sentence may read "replaces the <name>".
    """
    base = re.sub(r"[a-z]\d*$", "", own)

    def swap(m: re.Match) -> str:
        words = m.group(1).split()
        for size in range(len(words), 0, -1):
            for start in range(len(words) - size + 1):
                ref = by_trait.get(_low(" ".join(words[start: start + size])))
                if not ref or ref in (own, base):
                    continue
                head = " ".join(words[:start])
                tail = " ".join(words[start + size:])
                return " ".join(
                    w for w in ("replaces", head, ref, tail) if w
                )
        return m.group(0)

    return _REPLACED.sub(swap, spec)


def _required_race_traits(spec: str, wanted: dict[str, str], own: str) -> str:
    """Swap a trait name a feat's own prerequisite entitles it to name.

    The sixth pass in this family, and the first whose evidence is **not a
    position**. The corpus writes these names in running prose with no
    proof noun behind them -- "granted by your <name>", "due to <name>",
    "the standard action <name> allows", "<name> grants you" -- so the four
    positional passes above cannot reach them, and both `identifies` and
    `_uniquely_owned` waive the names themselves: they are one or two
    ordinary words.

    What makes it safe is the **prerequisite**. A feat that requires `r24`
    naming a phrase that is exactly one of `r24`'s printed trait names is
    naming that trait; there is no other thing on the page it could be.
    That is the same kind of argument `_uniquely_owned` makes from
    uniqueness, narrowed from the whole corpus to one card's own
    requirement -- which is why the threshold does not have to move.

    **Case-sensitive, and that is the guard.** A printed name is Title Case
    and the ordinary word is not, so "your Ferocity" is swapped and "fought
    with ferocity" is left alone. `scrub` lowercases, so this does its own
    substitution rather than borrowing it.

    Longest first, for `scrub`'s reason: one of these names contains
    another, and swapping the short one first leaves a ref with a stray
    adjective in front of it.
    """
    for printed in sorted(wanted, key=len, reverse=True):
        ref = wanted[printed]
        if ref == own or ref.startswith(own):
            continue
        spec = re.sub(rf"\b{re.escape(printed)}\b", ref, spec)
    return spec


def _elsewhere(spec: str, by_other: dict[str, str], rules: set[str]) -> str:
    """Swap a ritual's or a disease's printed name for its ref.

    The fourth position-based pass, and it exists for the reason the three
    above it do: `identifies` waives a two-word phrase of two ordinary words
    because in running prose such a phrase is usually a coincidence, and its
    docstring says out loud that the cost is missing a real name of that
    shape. **In these two positions it is never a coincidence.** A phrase
    directly before "ritual" or "rituals", or directly after "contracts" or
    "exposed to", is a name by construction -- the compendium writes both
    sentences the same way everywhere.

    So the test is `sanitise.cited`, which is `identifies` with the length
    clause dropped and the clauses about the phrase itself kept. #340.

    **The index is the names that are not rows**, which is the other half of
    why this was invisible. A ritual, a disease, a hazard, a deity and a
    paragon path are compendium *pages*: 3,003 of them have an entry in
    `names.json` and **none has a row in any table**. So they can never be
    reached through `by_name`, which is built from imported rows -- and
    resolving onto `by_name` would be worse than nothing, because a ritual
    sharing a name with a power would point an author at the power.

    What an author gets is a ref that resolves to no row, and that is the
    honest answer rather than a shortcoming: it says "a named thing the
    database does not model" where the prose said "go and look this up".
    `x0_9` was already reaching specs this way through the general pass; the
    names this adds are the ones that general test waives.

    Longest match first within each conjunct, so `the <name> ritual` loses
    "the" rather than keeping a fragment, and `<name> and <name> rituals`
    resolves **both** -- the conjunction is split before matching, because one
    run of five words holding two names cannot be resolved from either end.
    """
    def one(run: str) -> str:
        words = run.split()
        for size in range(len(words), 0, -1):
            name = _low(" ".join(words[-size:]))
            ref = by_other.get(name)
            # `whole_name=` because the line above has already matched this
            # phrase **whole** against the 3,003 printed page names, so
            # ownership is settled and `cited` is left asking only whether
            # the phrase is a rules term or nothing but function words. See
            # its own note: without this, every deity printed with a
            # leading article was refused in the position built to name
            # one. #340.
            # **One exception to `cited`'s one-word refusal, and it is the
            # narrowest one available.** That refusal is deliberate and its
            # docstring says *"no position in this corpus is strong enough to
            # overrule it"* -- which held until this position was measured.
            # *"You must worship <name>"* names a deity by construction, and
            # a deity's printed name is very often a single word, so the
            # refusal lands on exactly the rows the position was built for.
            #
            # Gated on **both** halves rather than on the position alone: the
            # run has to be one word *and* resolve to an `x1_` ref, which is
            # a deity page and nothing else. A one-word run that resolves to
            # a ritual or a hazard is still refused, so this cannot widen
            # past the case measured. Twelve item rows print the
            # requirement; eleven already arrive id-resolved and this is the
            # twelfth. #1040.
            if not ref:
                continue
            one_word_deity = (
                ref.startswith("x1_") and " " not in name.strip()
            )
            if not (one_word_deity
                    or sanitise.cited(name, rules, whole_name=True)):
                continue
            head = " ".join(words[:-size])
            return " ".join(w for w in (head, ref) if w)
        return run

    def swap(m: re.Match) -> str:
        # Commas and "and" are split before matching, never looked for inside a
        # candidate name: printed names do contain "and", but not in this
        # position and not between two other members of a list. Separators are
        # kept and put back, so a spec reads as the compendium set it.
        run = m.group(1)
        # **`or` as well as `and` and the comma.** "worship the traveler or
        # the dark six" is two deities and one requirement, and without the
        # alternation the run was one unresolvable five-word phrase. The same
        # is true of "contracts X or Y" and of a ritual list.
        parts = re.split(r"(\s*,\s*|\s+and\s+|\s+or\s+)", run)
        done = "".join(p if i % 2 else one(p) for i, p in enumerate(parts))
        return m.group(0).replace(run, done, 1)

    spec = _NAMED_RITUAL.sub(swap, spec)
    spec = _CONTRACTED.sub(swap, spec)
    spec = _WORSHIPS.sub(swap, spec)
    spec = _MARK_OF.sub(swap, spec)
    return _BECOMES.sub(swap, spec)


def _label_refs(
    spec: str, by_name: dict[str, str], cls: str = "", lone: bool = True
) -> str:
    """Swap the label of an Associated-Powers clause for its ref.

    Done outside `identifies` on purpose, and this is the one place that
    is right. That test waives a two-word phrase built of two ordinary
    words -- `m1126a2`, `p917` -- because in running prose
    such a phrase is usually a coincidence, and the docstring says out
    loud that the cost is missing a real name of that shape.

    **In this position it is never a coincidence.** A capitalised phrase
    at the start of a line, followed by a colon, inside a list a feat
    prints of the powers it modifies, is a power's name by construction.
    158 feats print such a list and 79 of their clause labels were
    reaching authors as prose -- the single largest hole left, and
    invisible to `leaks.py --specs` for exactly the reason above.
    """

    def swap(m: re.Match) -> str:
        label = _low(m.group(1))
        # **One word is not enough outside a feat's list.** That list
        # has a heading saying its members are powers; a power card, a
        # race and an item block print their labelled clauses with no
        # such heading, and a one-word label there is a mode rather than
        # a name far more often than not -- `Darkness:` naming what a
        # zone does, `Badger:` naming a shape. Both resolve, and both
        # would be a lie. Two words is where the position starts to be
        # proof, which is the line `sanitise.cited` draws.
        if not lone and len([w for w in label.split()
                             if w not in sanitise.STOPWORDS]) < 2:
            return m.group(0)
        ref = _pick(by_name.get(label) or "", cls)
        # **Only a `p` or a `cf:`.** `by_name` prefers a power on a tie,
        # but a name with no character-side counterpart resolves onto a
        # monster's stat block -- and a feat modifies the powers a
        # character has, never a monster's claw. The same guard
        # `_named_powers` and `_associated_refs` carry.
        #
        # **`x_` is the exception**, and it is the same guard rather
        # than a hole in it: the caller has already decided this name
        # may not be pointed at and has handed over the opaque token
        # instead, exactly as the monster arm of `_cross_reference_rest`
        # does. Refusing it here would put the printed name back.
        if ref and ref[:1] not in ("p", "c") and not ref.startswith("x_"):
            return m.group(0)
        return f"{ref} : " if ref else m.group(0)

    return _LABEL.sub(swap, spec)


#: The whole `Associated Powers:` line, to the end of the spec or the next
#: blank line. Comma-separated, and a member may carry its own clause
#: after a colon -- `Sly Flourish : only when used as a melee attack`.
_ASSOCIATED = re.compile(r"^Associated Powers\s*:\s*(.+)$", re.M | re.S)

#: A ref as `_named_powers` and `_label_refs` leave it.
_IS_REF = re.compile(r"^[pmifr]\d+[a-z]*\d*$")


def _members(body: str) -> list[tuple[str, str]]:
    """The list's members as `(name, clause)`, in printed order.

    **A line first, a comma second.** The list has two shapes on the
    page and only one of them was being read. A domain or a channel
    feat prints its members on one line, comma-separated and bare --
    `Bolstering Strike, Grasping Shards, Radiant Vengeance`. A weapon
    style feat prints **one member per line**, each with a sentence of
    its own attached after a colon, and splitting that on commas
    shreds the sentences: the first member survived because its name
    is in front of the first comma, and every member after it was a
    fragment of somebody's clause. Those fragments then resolved to
    nothing and were counted as "above heroic", so the count an author
    was shown as the size of the trimmed remainder was really the
    number of commas in the prose.

    **A sentence ends with a full stop and a list does not.** That is
    what tells the two shapes apart when a line has a colon in it, and
    it has to be asked rather than assumed: a few pages print a short
    parenthetical clause on the *first* member and then run the rest of
    the members on after it, commas and all, with no line break --
    `<name>: (Only when used as a ranged attack)<name>, <name>, <name>`.
    Reading that line as one member swallows the four that follow. So a
    line whose clause is a sentence is one member, and any other line is
    a comma-separated run in which a part may still carry a short clause
    of its own.
    """
    out: list[tuple[str, str]] = []
    for raw in body.split("\n"):
        line = raw.strip()
        if not line:
            continue
        parts = [line] if ":" in line and line.endswith(".") else line.split(",")
        for part in parts:
            head, _, clause = part.partition(":")
            head, clause, tail = head.strip(), clause.strip(), ""
            # **A parenthetical clause is not followed by a separator.**
            # The page writes `<a>name</a>: (Only when used as a melee
            # attack)<a>name</a>`, and the tags are gone by the time
            # this runs, so the next member is simply stuck to the back
            # of the clause -- and kept there it would be a printed
            # name sitting in a spec, which is the one thing this
            # project may not do. The bracket closes the clause.
            run_on = re.match(r"^(\([^)]*\))\s*(.+)$", clause)
            if run_on:
                clause, tail = run_on.group(1), run_on.group(2)
            # **A bare clause has no bracket to close it.** The same page
            # shape without the parentheses -- `<a>name</a>: only when
            # used as a melee attack<a>name</a>` -- glued the next member
            # to the end of a sentence with nothing to split on, and
            # splitting on title case is wrong on every clause that ends
            # in a proper noun. A **ref** is an exact separator, and by
            # the time this runs the glued name is one: either the general
            # name pass resolved it (`f1309`), or `feat._trimmed` put the
            # id there because the member is above the level ceiling and
            # has no name to resolve (`f2712`). Both were losing the
            # member from the list entirely. #232.
            glued = re.match(r"^(.*?[^\s,])[\s,]+((?:p\d+[\s,]*)+)$", clause)
            if glued and not tail:
                clause, tail = glued.group(1), glued.group(2)
            if head:
                out.append((head, clause))
            for extra in tail.split(","):
                if extra.strip():
                    out.append((extra.strip(), ""))
    return out


def _associated_refs(spec: str, by_name: dict[str, str], imported: set[str]) -> str:
    """Turn a feat's Associated-Powers list into refs.

    **This is the single largest gap in the feat corpus and it was never
    an engine gap.** Sixty-odd weapon-style feats across the fighter, the
    ranger, the rogue and the warlord print a benefit gated on "a power
    associated with this feat", and the list naming those powers reached
    authors as printed names -- which this project may not read. So the
    set was unknowable and every one of those clauses was marked
    `feat.associated_powers`.

    The same argument as `_label_refs`, one step further along. A
    list under the heading *Associated Powers* is a list
    of power names by construction, so `identifies` is rightly waived:
    `p1758` and `p622` are two ordinary words each and
    would never pass it in running prose.

    **A name that does not resolve is not a failure and is not dropped
    silently.** 259 of the 737 members are paragon or epic rows -- level
    13 to 27 -- and this build imports heroic only, so they are powers no
    character here can hold. The resolved subset therefore *is* the whole
    associated set as far as the engine is concerned, and that is the
    thing an author needs to be told.

    **Those 259 are now named, not merely counted.** The count was all that
    could be said while the only handle on them was a printed name; the page
    links every member by **id**, so `feat._trimmed` puts the ref there
    instead and they are listed after the count. Every one of the 737 is
    therefore accounted for, where the bare-run-on defect was dropping some
    of them from the list entirely (#232), and a feat that will matter at
    paragon already points at the right rows (#281).

    They are listed apart from the usable ones and never folded in. A row
    must not gate on one: nothing is behind the ref until those tiers are
    imported, and a gate on an absent power is the silently-false shape this
    repo spends most of its instruments catching.
    """

    def swap(m: re.Match) -> str:
        refs: list[str] = []
        beyond: list[str] = []
        clauses: dict[str, str] = {}
        above = 0
        for head, clause in _members(m.group(1)):
            if _IS_REF.match(head):
                (refs if head in imported else beyond).append(head)
                if clause:
                    clauses.setdefault(head, clause)
                continue
            # `_low`, not `.lower()`: the list prints `cf:ranger-f1`'s name
            # with a curly apostrophe and `by_name`'s keys carry the
            # ASCII one, so the two spellings only meet if the lookup
            # side normalises as well as the key side.
            ref = by_name.get(_low(head))
            # **Only a `p`.** `by_name` prefers a power on a tie, but a
            # paragon power that shares its name with a monster ability
            # has no heroic `p` to prefer -- so the tie-break silently
            # handed two of these lists an `m` ref. A feat modifies the
            # powers a character has; it has never modified a claw. Those
            # count as out of scope, which is what they are.
            if ref and ref[:1] == "p":
                refs.append(ref)
            else:
                above += 1
        if not refs and not above and not beyond:
            return m.group(0)
        seen: list[str] = []
        for r in refs:
            if r not in seen:
                seen.append(r)
        # **An above-heroic member is named, not merely counted, when the page
        # gave an id for it.** The count alone was all that could be said while
        # the only handle on those members was a name this project may not
        # print; `feat._trimmed` now resolves them by id, so the ones it reached
        # are listed. They are kept out of `seen` deliberately -- a row must not
        # gate on one, because nothing is behind it until paragon and epic are
        # imported. #281.
        rest = [r for r in dict.fromkeys(beyond) if r not in seen]
        over = above + len(rest)
        tail = f"  (+{over} above heroic{': ' + ', '.join(rest) if rest else ''})" if over else ""
        # **The member's clause is the feat.** Eleven of these feats say
        # no more in their Benefit than "you gain a benefit with any of
        # the following", and the benefit itself is written once per
        # member in the list -- so discarding the clause, as this pass
        # did, threw away the whole of the rule and left the row with a
        # set of refs and nothing to do with them.
        lines = [f"Associated Powers: {', '.join(seen)}{tail}"]
        lines += [f"{r} : {clauses[r]}" for r in seen if clauses.get(r)]
        return "\n".join(lines)

    return _ASSOCIATED.sub(swap, spec)


#: `<Name> (<class>, <book>, page <N>)` -- a printed citation, one member per
#: line, where the list carries no `Associated Powers:` heading for
#: `_ASSOCIATED` to find. The class is captured because it is the
#: disambiguator: two of `f1239`'s four members resolve to 11 and 23 refs by
#: name alone, and the citation names which class's power it means.
#: **Any head, not only a capitalised one**, and requiring a capital made the
#: already-resolved branch below dead code: `feat._trimmed` had turned one of
#: `f1239`'s five members into `p3705` off the page's id, that line starts
#: lowercase, and so the pattern never saw it -- the member kept its
#: parenthetical while the other four lost theirs, which is the
#: half-converted look #623 calls worse than either extreme. Deliberately the
#: same pattern `leaks._CITATION` uses, so the extraction and the gate cannot
#: disagree about what a citation is.
_CITED_MEMBER = re.compile(
    r"(?m)^([^\n(]*?)\s+\(([a-z][a-z' ]*),[^)]*page\s+\d+\)"
)


def _cited_members(
    spec: str,
    by_class_power: dict[tuple[str, str], str],
    by_name: dict[str, str],
) -> str:
    """Resolve an inline citation list to refs. `_associated_refs`' sibling.

    **The same blind spot, in a second function.** `_associated_refs` is
    driven by the printed `Associated Powers:` heading. `f1239` prints no
    such heading -- its members are inline, one per line, each a citation
    followed by that member's own clause -- so no pass reached them and four
    printed names arrived in `feat.spec`. `_self_named_clauses`' docstring
    had already named this shape ("its list is not in the `Associated
    Powers:` shape at all") about a different function; this is the third
    time the corpus has been read as though the heading were the only form.

    **The position waives `identifies`, exactly as the heading does.** A
    parenthetical carrying a class, a book and a page number is not prose,
    and there is no innocent reading in which the Title-Case run before it
    is a mechanic. That is why two ordinary words resolve here and would not
    in a sentence -- the same argument `_associated_refs` makes about a list
    under a heading, and the reason `leaks.py --citations` needs no waiver.

    **The printed class settles a tie that `by_name` cannot.** `by_name`
    keeps one ref per name by `_rank`, so an ambiguous name has already been
    collapsed by the time this sees it -- and two of `f1239`'s members
    resolve to 11 and 23 refs, a power plus a class feature plus nine or
    twenty-odd monster abilities. `by_class_power` is keyed `(class, name)`,
    which the citation supplies both halves of.

    **Only a `p`, for `_associated_refs`' reason**: a feat modifies the
    powers a character has, never a claw. A member that does not resolve is
    left exactly as printed rather than guessed at -- and that is what
    `leaks.py --citations` is for, since a citation head that is still prose
    is a name an author is being shown.
    """

    def swap(m: re.Match) -> str:
        head, cls = m.group(1), m.group(2).strip().lower()
        if _IS_REF.match(head.strip()):
            # Already resolved, by `feat._trimmed` off the page's own id.
            # The parenthetical is page provenance and carries no name, but
            # leaving it on one line of five made the list look
            # half-converted -- which is the thing #623 called worse than
            # either extreme.
            return head.strip()
        low = _low(head.strip())
        ref = by_class_power.get((cls, low)) or by_name.get(low)
        if not ref or ref[:1] != "p":
            return m.group(0)
        return ref

    return _CITED_MEMBER.sub(swap, spec)


#: `You gain the <title> power`, with the title captured. The slot is
#: delimited on both sides, which is what stops it swallowing a longer
#: phrase -- the `#1027` fault was a match that could grow across a word
#: boundary, and this one cannot.
_OWN_TITLE = re.compile(
    r"\b(you gain the )([A-Za-z][A-Za-z\u2019' -]{2,40}?)( power\b)", re.I
)


def _own_title_slot(spec: str, ref: str, names: dict) -> str:
    """Swap a spec's own row's title for its ref, inside the one slot that
    proves the text is a title. #1048.

    Six class features print `You gain the <X> power` where `X` is indexed
    to **that very row** -- so the row grants itself, and its own printed
    title was reaching an author as prose.

    **Both halves of the test are load-bearing and neither is enough
    alone**, which is the whole reason this is narrow:

    * the **slot** alone is not a title position. Measured across all
      eleven spec tables: 60 `you gain the X power` slots, and **51** of
      them hold generic prose -- `use of the chosen`, `at-will attack`,
      `benefit of this`. So `_label_refs`' claim that "in this position it
      is never a coincidence" is false here.
    * the **own name** alone is not self-reference either, at whole-spec
      scope. `_clause_self_ref`'s docstring measured it: removing the
      ordinary-words waiver gives *"3,885 hits, nearly all of them
      innocent -- a monster ability named for a generic combat phrase,
      mentioned in prose that means the phrase"*. 375 monster specs name
      themselves that way and must not be touched.

    Together they are decisive: the slot says the text is a power's title
    and the index says whose, and the answer is this row. Six specs,
    measured, and no waiver or vocabulary test anywhere in it.

    A spec naming a **different** row's title is left alone, for the
    reason `_clause_self_ref` gives: that is `_cross_reference`'s job and
    doing it here would hide which pass is failing.
    """
    own = ((names.get(ref) or {}).get("name") or "").strip()
    if len(own) < 4:
        return spec
    low = own.lower()

    def swap(m: re.Match) -> str:
        found = m.group(2).strip().lower()
        if found != low and found != low.replace("\u2019", "'"):
            return m.group(0)
        return f"{m.group(1)}{ref}{m.group(3)}"

    return _OWN_TITLE.sub(swap, spec)


def _self_named_clauses(spec: str, owns: dict[str, list[str]]) -> str:
    """Scrub each labelled clause of the printed name of its own label. #528.

    Applied per line and late, after every pass that can turn a label into a
    ref, because **which** pass does it varies and the leak does not. `f1098`
    is the worked case and cost two rebuilds to find: its list is not in the
    `Associated Powers:` shape at all -- no such heading is printed -- so
    `_associated_refs` never ran on it and fixing that function changed
    nothing. Its labels are refs because `_label_refs` resolves a label
    anywhere it finds one, and `_label_refs` substitutes **the label only**,
    leaving the rest of the line untouched.

    So the guard this needs is not a pass, it is a *position*: the clause
    belonging to label `r` is about `r`, and `r`'s own name appearing inside
    it is self-reference by construction -- the same argument `_label_refs`
    makes for the label, one clause further along.
    """
    out: list[str] = []
    for line in spec.splitlines():
        m = _CLAUSE.match(line)
        if m and m.group(1) in owns:
            body = _clause_self_ref(m.group(1), m.group(2), owns)
            line = f"{m.group(1)} : {body}"
        out.append(line)

    joined = "\n".join(out)
    return joined + "\n" if spec.endswith("\n") else joined


#: A labelled clause as every upstream pass leaves one: `<ref> : <sentence>`.
_CLAUSE = re.compile(r"^([A-Za-z0-9:_.-]+) : (.*)$")


def _power_twin(names: dict[str, dict[str, str]], name: str) -> str:
    """The one `power` ref printed under this name, or `""`. `#1731`.

    A class feature and the power it grants are two sides of one printed
    card and share a name, so *"you gain the &lt;name&gt; power"* inside the
    feature's spec denotes the **power**. This is how that sentence gets
    the ref it means instead of the ref of the row it sits in.

    **Off `names`, which is the localisation index being built, not the
    `power` table.** `_powers` runs fifteen passes before `_features`, so
    the index already holds every power's name -- where a `SELECT` here
    would be a build-time read-back of a table this same build writes,
    which is silently empty when the order is the other way round.

    **Unique or nothing.** Measured over the 102 self-citing specs: 76
    match exactly one power and 26 match none, and **zero match more than
    one**. So the guard changes no answer today and is kept because the
    alternative is guessing which of two cards a sentence meant.
    """
    import re as _re

    want = (name or "").strip().lower()
    if len(want) < 4:
        return ""
    hits = [ref for ref, entry in names.items()
            if _re.fullmatch(r"p\d+", ref)
            and (entry.get("name") or "").strip().lower() == want]
    return hits[0] if len(hits) == 1 else ""


def _clause_self_ref(ref: str, clause: str, owns: dict[str, list[str]]) -> str:
    """Swap one clause's own row's printed name for its ref. #528.

    **The heading was substituted and the sentence was not.** An
    Associated-Powers member prints as `<name> : <clause>`, `swap` above
    turns the heading into a ref, and a clause that goes on to name its own
    row mid-sentence kept the name in the clear. So `scripts/spec.py f1098`
    handed an author a brief whose first word was `p1458` and whose next
    line named `p1458` outright -- and `content/CLAUDE.md` claimed at the
    time that an author is shown no name "by construction".

    One of `f1098`'s three clauses leaked and two did not, which is what
    made it look like a parser edge case rather than a missing pass.

    **Why no existing check caught it, and the lesson is reusable.**
    `leaks.py --specs` waives a two-word name made of two ordinary words in
    running prose, and this name is two words that are *both* ordinary
    rules vocabulary. A sweep of every spec with that waiver removed
    reports 3,885 hits, nearly all of them innocent -- a monster ability
    named for a generic combat phrase, mentioned in prose that means the
    phrase. So vocabulary cannot separate these two cases.

    **Position can, and that is the whole of the fix.** Inside a member's
    clause, the row the clause is *about* is known: it is the member. Its
    own name appearing there is a self-reference by construction, exactly
    as a stat block naming itself is, and `sanitise` already scrubs that
    case -- it simply never ran with the member as the subject. No waiver
    and no vocabulary test is involved, so there is nothing here to tune.

    Only the member's own names are swapped. A clause naming a *different*
    row is left alone deliberately: that is `_cross_reference`'s job and
    doing it here would hide which pass is failing when one of them does.
    """
    import re as _re

    out = clause
    # Longest first, so a name that contains a shorter one is not left
    # half-substituted by its own prefix.
    for name in sorted(owns.get(ref, ()), key=len, reverse=True):
        if len(name) < 4:
            continue
        # `by_name`'s keys are `_low`-normalised, so the pattern has to
        # accept either apostrophe to meet the clause's own spelling --
        # the same trap `swap` has a comment about one screen up.
        # Escaped rather than written literally, which `sanitise._fold`
        # does for the same reason: RUF001 refuses an ambiguous character
        # in a string, and it is right to -- the two apostrophes are
        # indistinguishable in a diff.
        pattern = _re.escape(name).replace("'", "['\u2019]")
        out = _re.sub(rf"\b{pattern}\b", ref, out, flags=_re.IGNORECASE)
    return out


#: A word used on the pages of at least this many rows is ordinary English.
#: `retreat` and `skeleton` turn up all over; a proper name turns up in its
#: own entry and its few variants.
COMMON_IN = 8


def _vocabulary(texts) -> set[str]:  # noqa: ANN001
    """The distinct words one row uses. A set, so this counts rows not uses."""
    import re

    out: set[str] = set()
    for chunk in texts:
        out.update(re.findall(r"[a-z]{2,}", (chunk or "").lower()))
    return out



def _printed_names(source: sqlite3.Connection) -> Counter[str]:
    """Every printed name the source holds, lowercased, and how many rows carry it.

    Discovered rather than listed, so a table added to a later community build is
    covered without an edit here -- and so that nothing in this file has to *spell*
    a name in order to exclude it, which is the trap `_slot`'s allow-list was
    written to avoid.

    **Counted, not just collected.** Membership answers "is this somebody's
    name"; the count answers "does it identify anybody", which is a different
    question and the one `_common_words` needs below. A `Counter` serves both --
    `in` still works exactly as it did when this returned a set.
    """
    tables = [
        t for (t,) in source.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")
        if not t.endswith(("_fts", "_config", "_data", "_docsize", "_idx"))
        and t != _VOCABULARY_TABLE
    ]
    out: Counter[str] = Counter()
    for table in tables:
        cols = [c[1] for c in source.execute(f"PRAGMA table_info('{table}')")]
        if "Name" not in cols:
            continue
        for (name,) in source.execute(f"SELECT Name FROM '{table}'"):
            term = (name or "").strip().lower()
            if len(term) > 2:
                out[term] += 1
    return out


def _common_words(
    source: sqlite3.Connection, out: sqlite3.Connection, report: Report
) -> frozenset[str]:
    """Record which words are ordinary English, measured by how widely used.

    `scripts/leaks.py` needs to tell a proper name from a word that merely
    happens to be one -- somebody published abilities called `Retreat` and
    `Stable`, and a power called `Not It`. Counting how many different rows
    use a word answers that from the data, so no hand-kept list of exceptions
    has to be fed forever.

    The corpus is every monster, power, item and feat page in full, names
    and prose included, and not the sanitised specs -- a stat block's
    mechanics almost never say "skeleton", while the pages plainly do.

    **Items and feats are in the corpus for the same reason monsters are.**
    Their vocabulary -- scabbard, bracers, baldric, reliquary, gauntlets --
    appears nowhere in the monster and power pages, so without them not one
    of those words is "ordinary English" and `leaks.py` reports every
    occurrence anywhere in the tree as a printed name.
    """
    seen: Counter[str] = Counter()
    # The glossary first, as whole phrases: it *is* the rules vocabulary,
    # and every entry counts as ordinary however rare its words are.
    #
    # **But not an entry that is also somebody's printed name**, and this is the
    # half that was missing. Seeding the Glossary wholesale marked 76 printed
    # names as ordinary English, so `sanitise.identifies` answered False for them
    # and `leaks.py` routed them to its quiet pile. Measured before the fix:
    #
    #     identifies(<a two-word name>)       -> False   silently quiet
    #     identifies(<a three-word name>)     -> False   silently quiet
    #
    # The two-word one is `m1062a3`; the three-word one is a creature whose
    # name the index does not hold as a key, which is its own small finding.
    # The first is a Glossary *Rules* entry **and** a power's name. So
    # the check that exists to keep names out of the tree was blind to exactly
    # the names most easily mistaken for vocabulary.
    #
    # Two guards, and neither one writes a name down. The category allow-list
    # above, and this collision test -- computed from the source's own Name
    # columns, so it needs no list and cannot go stale.
    #
    # It matters most for **phrases**: the corpus pass below reads single words
    # (`[a-z]{2,}`), so a multi-word term can only ever be marked here. 14 of the
    # 76 were phrases and those are now fully closed; the 62 single words are
    # re-earned by the corpus on their own merits, which is correct -- `elf`
    # really is an English word, and keeping it out of this set would report every
    # creature type in the tree. Position is what tells a name from a word there,
    # which is `sanitise.named_races`' job and not this one.
    claimed = _printed_names(source)
    for row in source.execute(
        f"SELECT Name, Category FROM {_VOCABULARY_TABLE}"
    ):
        term = (row[0] or "").strip().lower()
        if len(term) <= 2 or row[1] not in _VOCABULARY_CATEGORIES:
            continue
        if term in claimed:
            continue
        seen[term] = COMMON_IN
        seen.update({w: COMMON_IN for w in term.split()})
    for table in ("Monster", "Power", "Item", "Feat"):
        for row in source.execute(f"SELECT PlainTxt FROM {table}"):
            seen.update(_vocabulary([row[0]]))
    # **A word made frequent by being cited is not ordinary English.** The pass
    # above counts how many *pages* use a word, which answers "how ordinary is
    # this" for vocabulary and answers a different question entirely for a
    # proper noun. A deity is named on every power and feat that invokes it; a
    # sub-class on every page in its build; a race everywhere. All of them clear
    # `COMMON_IN` comfortably and were then handed to `leaks.py` as English.
    #
    # Measured before this guard: `common_word` held six deities, five races and
    # three class features, and **66** one-word printed names were waived by
    # this route alone -- including four sub-option names that are the whole
    # printed name of one row each and had become `Build(...)` keys in chargen
    # with the checker green. #337.
    #
    # The test needs no list and cannot go stale: a word that is the **whole**
    # printed name of very few rows, and is in no dictionary, identifies
    # somebody. An ordinary word a row happens to be called -- `elf`, `retreat`,
    # `stable` -- is in the dictionary and keeps its place, which is exactly
    # what `e337be3` argued for when it left the 62 single words from the
    # Glossary to be re-earned here. They still are; this only declines to
    # re-earn the ones no dictionary has.
    #
    # `COMMON_ENOUGH` is `sanitise`'s own threshold for "names too many rows to
    # identify one", so the two halves cannot come to different opinions about
    # what identifies.
    # **One inflection table, in `sanitise`.** This held a second, shorter one
    # -- ten suffix pairs against fifteen, and no apostrophe, hyphen or doubled
    # consonant -- written for this guard before `sanitise.ordinary` was
    # promoted to do the same job. Two tables answering one question is the
    # fault this project keeps finding, and the local one was strictly weaker:
    # it called `planning` and `rigged` names. #350.
    ordinary = sanitise.ordinary
    # **A race keeps its place, because something else already owns that
    # decision.** A race's name is the one printed name that is also a *type*
    # word -- the engine asks `is_kind("<type>")` and "the <type> shifts 1
    # square" is a rules sentence -- so `sanitise.names_a_race` waives it
    # everywhere except the one position where it is a name. Refusing races
    # here overrode that and reported four of them across six content files on
    # lines that are using the word as a type.
    races = {
        (n or "").strip().lower()
        for (n,) in source.execute("SELECT Name FROM Race")
        if n and len(n.strip()) > 2
    }

    # **A class feature's name is not in any `Name` column**, which is why the
    # first version of this guard freed 33 names and left the four it was filed
    # for. `claimed` walks the source's `Name` columns, and a class feature is
    # parsed out of the class page's HTML -- so `claimed` is **0** for every one
    # of them, and `0 < claimed[w]` skipped the lot. Measured: 13 of the 33 left
    # over were class features and their sub-options, including all four of the
    # sub-option names that had become `Build(...)` keys in chargen.
    #
    # Read with the same two patterns `_features` uses, so the guard and the
    # parser cannot come to different opinions about what a feature is called.
    # **Over-collecting is the safe direction here** and that is why a looser
    # read is acceptable: every name this finds only ever *refuses* a word a
    # place in `common_word`, which makes `leaks.py` louder. Under-collecting is
    # the failure that hides a leak.
    for (txt,) in source.execute("SELECT Txt FROM Class"):
        for m in _FEATURE_HEAD.finditer(txt or ""):
            claimed[m.group(1).strip().lower()] += 1
        for _s, _e, kind, label in _sub_marks(txt or ""):
            if kind == "s" and label:
                claimed[label.strip().lower()] += 1

    cited_not_common = {
        w for w in seen
        if 0 < claimed[w] <= sanitise.COMMON_ENOUGH
        and not ordinary(w)
        and w not in races
    }
    rows = [
        (w, n) for w, n in seen.items()
        if n >= COMMON_IN and w not in cited_not_common
    ]
    report.cited_names = len(cited_not_common & {w for w, n in seen.items() if n >= COMMON_IN})
    out.executemany("INSERT INTO common_word VALUES (?, ?)", sorted(rows))
    report.common = len(rows)
    return frozenset(w for w, _ in rows)


def _digest(path: Path) -> str:
    """A hash of the source, so a different community build is detectable."""
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


#: Which namespaces are asked for which inflected form, and why. The same
#: question `scripts/localise.py` asks, answered in the one place that can
#: write them -- a second table would be a second opinion.
#:
#: A possessive is wanted wherever the rules say "the <thing>'s turn": a
#: creature, a race, a class, a companion. A plural wherever several are
#: carried or fielded. Aliases only where a stat block refers to itself by a
#: fragment, which is a creature or a companion and nothing else.
_INFLECT = (
    ("possessive", ("m", "r", "c", "comp:")),
    ("plural", ("m", "r", "w", "i")),
    ("aliases", ("m", "comp:")),
)


def _inside(other: str, ref: str) -> bool:
    """Is `other` this same entry -- the row itself, or a card inside it?

    **A prefix test is wrong and this is the fix.** `#1625` found it by
    accident. The guard read `other.startswith(ref)`, which is right for
    `m1107a0` against `m1107` and false for `t:915` against `t:9`: one
    numeric ref is a prefix of another whenever the shorter id is a
    prefix of the longer one. So a row could not cite a sibling whose id
    happens to begin with its own.

    It was invisible until traps began citing as `t:<id>` rather than
    `x3_<id>`, because the old spelling collided with nothing -- and then
    `t:9`'s spec printed trap 915's **name** in full, which is the leak
    the swap exists to prevent. The per-table spec diff after the rebuild
    is what caught it; 29 trap specs moved and this was one of them.

    So a card inside an entry is the ref followed by a **non-digit**: the
    suffix conventions are all letters (`m1107a0`, `i601p1`, `i601x1`,
    `p959b`, `cf:warlock-f1c12`). A digit after the ref is a different
    row with a longer id.
    """
    if other == ref:
        return True
    return other.startswith(ref) and not other[len(ref):len(ref) + 1].isdigit()


#: The row a spec is about, off its own ref: `m4854a0` is about `m4854`.
_SUBJECT = re.compile(r"m\d+(?=a\d)|comp:\d+|x10_\d+")


def _mechanical_words(out: sqlite3.Connection) -> set[str]:
    """Words a card says as rules even when they are in a creature's name.

    Read out of the monster table, so a new role or keyword is covered. Not
    `RULES_TERMS`: that holds sword, shield and head, and "the sword shifts 1
    square" is a creature. All 66 places were read, and every one is itself.
    """
    words = {
        "fire", "cold", "acid", "lightning", "thunder", "poison", "necrotic",
        "radiant", "psychic", "force", "attack", "target", "blast", "burst",
        "zone", "aura", "wall",
    }
    for column in ("role", "size", "origin", "kind", "keywords"):
        for (value,) in out.execute(f"SELECT DISTINCT {column} FROM monster"):
            words |= set(re.findall(r"[a-z]+", (value or "").lower()))
    return words


def _short_self_names(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """A creature called "the <part of its own name>" on its own card. #1754.

    `scrub` swaps the whole name and left the short form, so one sentence
    held both. **"the" is the signal**: "a <word>" can be somebody else.
    Monsters' cards only. A trap or a summoned animal keeps its word, which
    is plainer to read than its ref.
    """
    mechanical = _mechanical_words(out)
    changed = 0
    for ref, spec in out.execute("SELECT ref, spec FROM monster_power").fetchall():
        subject = _SUBJECT.match(ref)
        if not spec or not subject:
            continue
        own = subject.group(0)
        words = re.findall(r"[a-z]+", ((names.get(own) or {}).get("name") or "").lower())
        if len(words) < 2:
            continue
        runs = {
            " ".join(words[i:j])
            for i in range(len(words)) for j in range(i + 1, len(words) + 1)
            if words[i] not in sanitise.STOPWORDS
            and words[j - 1] not in sanitise.STOPWORDS
        }
        # A creature named in the plural says "the <one of them>" too.
        runs |= {r[:-1] for r in runs if r.endswith("s") and not r.endswith("ss")}
        fixed = spec
        for run in sorted(runs, key=lambda r: (-len(r), r)):
            if len(run) < 4 or run in mechanical:
                continue
            spelt = r"\s+".join(run.split())
            # "the blade m962": `scrub` got the rest of the name already.
            fixed = re.sub(
                rf"\b(the\s+){spelt}\b(?:\s+{own}\b)?",
                rf"\g<1>{own}", fixed, flags=re.I)
        if fixed != spec:
            out.execute("UPDATE monster_power SET spec = ? WHERE ref = ?", (fixed, ref))
            changed += 1
    return changed


def _guarded_names(
    out: sqlite3.Connection, names: dict[str, dict[str, str]]
) -> int:
    """No creature name from the guarded list stays in any spec. #1753.

    `identifies` waives a name made of two ordinary words, and the gate's
    list (`sanitise.guarded`) says which of those are names all the same.

    "the <name>" on a creature's own card is that creature, so it gets the
    row's own ref. Everywhere else -- a trap that speaks of a creature
    beside it, a crystal cut like one -- it is **not** the row, and gets the
    `x_` token of a creature so named.

    A creature's one-word name with an apostrophe inside it is made up, so it
    counts as listed. Cards print the curly one, and the index the straight.
    """
    changed = 0
    creatures = sorted(
        (len(e.get("name") or ""), int(r[1:]), r, (e.get("name") or "").lower())
        for r, e in names.items() if re.fullmatch(r"m\d+", r))
    beasts = {
        _low(e.get("name") or ""): r for r, e in sorted(names.items())
        if re.fullmatch(r"comp:\d+", r)}
    odd = {n for n in beasts if re.fullmatch(r"[a-z]+'[a-z]{2,}", n)}
    for term in sorted({*sanitise.guarded(), *odd}, key=lambda t: (-len(t), t)):
        spelt = r"\s+".join(re.escape(w) for w in term.split())
        spelt = spelt.replace("'", "['\u2019]")
        found = re.compile(rf"(\bthe\s+)?\b{spelt}s?\b(?:\s+(m\d+)\b)?", re.I)
        holder = next(
            (r for _n, _i, r, low in creatures if re.search(rf"\b{spelt}\b", low)), "")
        for table in SPEC_TABLES:
            for ref, spec in out.execute(f"SELECT ref, spec FROM {table}").fetchall():
                subject = _SUBJECT.match(ref)
                own = subject.group(0) if subject else ""

                def swap(
                    m: re.Match, own: str = own, holder: str = holder,
                    beast: str = beasts.get(term, ""),
                ) -> str:
                    the, after = m.group(1) or "", m.group(2) or ""
                    if after and after == own:
                        return the + own
                    if the and own:
                        return the + own + (f" {after}" if after else "")
                    if beast:
                        return the + beast + (f" {after}" if after else "")
                    if not holder:
                        return m.group(0)
                    names.setdefault(f"x_{holder}", {"name": names[holder]["name"]})
                    return the + f"x_{holder}" + (f" {after}" if after else "")

                fixed = found.sub(swap, spec or "")
                if spec and fixed != spec:
                    out.execute(f"UPDATE {table} SET spec = ? WHERE ref = ?", (fixed, ref))
                    changed += 1
    return changed


def _own_forms(name: str, ref: str) -> dict[str, str]:
    """A row's own printed name and its plural, mapped to its own ref.

    `{name: ref}` alone misses the plural, and `#1625`'s rebuild diff is
    what found it: `t:50` prints *"this trap consists of three
    <name>s"* -- the plural -- so the single-key scrub left it and the
    cross-reference pass used to catch it only because the trap's alias
    ref (`x3_50`) was a *different* string from the row's own ref.
    Spelling the citation `t:<id>` made `other == ref` true there, the
    self-skip fired, and the printed name survived into the spec.

    So the plural is added here rather than by loosening that guard, which
    reaches every table: 408 specs already print their own name -- 375 of
    them `monster_power` -- and whether a card should cite itself by ref
    is a judgement with that blast radius, not a trap fix.

    The derivation is the same one `_inflect` writes into
    `localization/`, kept to the two forms a trap page actually uses: a
    bare plural and an `-es` plural after a sibilant.
    """
    low = name.strip()
    if not low:
        return {}
    forms = {low: ref}
    tail = low[-1:].lower()
    if tail == "s":
        # Already plural -- `t:915` is the worked case -- so the bare
        # name is the only form the page can use, and `<name>eses` could
        # never match anything.
        return forms
    if tail in {"x", "z"} or low[-2:].lower() in {"ch", "sh"}:
        forms[f"{low}es"] = ref
    elif tail == "y" and low[-2:-1].lower() not in "aeiou":
        forms[f"{low[:-1]}ies"] = ref
    else:
        forms[f"{low}s"] = ref
    return forms


def _namespace(ref: str) -> str:
    """The namespace a ref belongs to, for `_INFLECT`."""
    for prefix in ("comp:", "cf:", "rt:", "t:"):
        if ref.startswith(prefix):
            return prefix
    head = re.match(r"[a-z]+", ref)
    return head.group(0) if head else ""


def _inflect(names: dict[str, dict[str, str]]) -> int:
    """Fill `possessive`, `plural` and `aliases` from the English rule.

    **Marked `derived`, and that is the point of this function rather than an
    afterthought.** The compendium states none of these three -- no `Alias`,
    `Short` or `Abbrev` column, and no inflected form anywhere -- so every value
    written here is a *guess by rule*, and the rule is wrong often enough to
    matter: the possessive once in twelve, the plural once in nine.

    So each entry records which of its fields were derived, and
    `scripts/localise.py` reports stated against derived instead of counting a
    guess as completeness. A human correcting one removes it from `derived`, and
    nothing here will overwrite a value already marked stated. #350.
    """
    from . import sanitise as _s

    filled = 0
    for ref, entry in names.items():
        name = (entry.get("name") or "").strip()
        if not name:
            continue
        ns = _namespace(ref)
        # A monster ability lives in the `m` namespace and is not a creature;
        # only a bare `m<id>` is. Same for an item block against an item.
        creature = bool(re.fullmatch(r"m\d+", ref))
        if ns == "m" and not creature:
            continue
        was = set(entry.get("derived") or ())
        derived = set(was)
        rules = {"possessive": _s.possessive, "plural": _s.plural,
                 "aliases": _s.aliases}
        for want, namespaces in _INFLECT:
            if ns not in namespaces:
                continue
            # **Never overwrite a stated value.** A field that is present and
            # not listed in `derived` was corrected by a human, and this runs
            # on every build.
            if entry.get(want) and want not in was:
                continue
            value = rules[want](name)
            # An empty answer is not an answer. A plural equal to the singular
            # *is* one -- that is what an unchanged noun looks like.
            if not value:
                continue
            entry[want] = value
            derived.add(want)
            filled += 1
        if derived:
            entry["derived"] = sorted(derived)
    return filled


if __name__ == "__main__":
    print(build().render())
