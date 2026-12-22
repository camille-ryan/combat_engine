# Story engine

[Back to the README](../../README.md)

This part plays the referee. It takes an adventure book, turns it into scenes, and runs them with a language model describing what happens and speaking for the characters.

## The main problem: models make things up

An early version was asked about a man the adventure mentions once. The model invented a knighthood, a fall from grace and a death, for somebody the heroes were being hired to rescue alive.

A better prompt wasn't enough. The design had to change:

- **The model never decides an outcome.** It describes and suggests. The rules engine rolls the dice.
- **It chooses from a short list.** When a player says what they want to try, the model matches it to an action the scene allows, or answers "none".
- **It never sees secrets it shouldn't tell.** Telling a model to keep a secret is weaker than not giving it the secret. When a book is imported, players are told only its own read-aloud text or sentences copied from the page and filtered. If neither is safe, they get just the scene's title.
- **Every fact has a source:** from the book, earned in play, or invented on the spot. Invented facts stay consistent, and can be removed if they clash with the book.
- **"I don't know" is a real answer.** Searching for the closest match always returns something. A graph lookup can return nothing.

## Reading a book

An adventure arrives as a PDF, sometimes a poor scan, and sometimes for a different edition of the rules.

1. **The model reads each page** and says where scenes begin.
2. **Every quote is checked against the page.** If the words aren't there, the claim is thrown out with a reason. In 1,800 tries with quotes that didn't belong, nothing false got through.
3. **It works out what an encounter is for**, not just its numbers: who is there, who starts a fight, and what the others want. The engine then builds a fair fight from its own monsters.
4. **Names for the same thing are matched up**, such as a short name and a full one. This part is written, but not used in play yet.

Asking small questions one at a time beat asking everything at once. Asked together, the model called every encounter a fight.

## Models

Each job has its own model and settings, so one can be swapped without changing code. By default they run on local hardware: a 7B model on a laptop, and a 14B on a desktop graphics card. Replies are forced into a fixed format, so the code never has to guess what the model meant.

Bigger wasn't always better. On one storytelling test, a 14B model got across exactly as many facts as the 7B, and took twice as long.

## Where it stands

- Adventures play from start to finish, and the game can be saved and picked up again.
- Imported adventures still need some cleaning up by hand.
- Working out who starts a fight is right on 23 of 28 labelled pages from one book. Other books need testing.
- **Next:** take in setting books as well as adventures, tell them apart automatically, and build one knowledge graph from both.

**Where to look:** [`story/`](../../src/combat_engine/story), [`ground.py`](../../src/combat_engine/story/ground.py) for quote checking, [`STORY_GRAPH.md`](../STORY_GRAPH.md) for the design
