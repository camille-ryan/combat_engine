# A page for making a hero (#1950), then for leveling one up (#1951)

Pictures: `~/Desktop/make-a-hero-class.png`, `~/Desktop/make-a-hero-powers.png` (made-up numbers).

## What the player does

Nine steps down the left side. Each opens with a pick already made, so Next all the way gives a good hero.

1. **Class**, suggested by what the group lacks
2. **Build**, and which version of the class
3. **People** (race)
4. **Ability scores**
5. **Skills**
6. **Powers**: some for every turn, one for each fight, one for each day
7. **Feats**
8. **Gear**
9. **Name and look**: the mini's colors and hair, already built in `looks.js`

The right side shows the paper mini and the sheet, and what the card under the mouse would change.
Back works. "Pick the rest for me" takes every suggestion left.

## How it is built

* The page sends all answers so far; the server runs `maker.interview` again and sends the next question.
  Nothing is held open, so Back is just fewer answers. One run is 0.1 to 0.3 seconds.
* The last step saves a `Sheet` into a named group, which `play.py --party` already reads.
* Cards are the ones `card.js` draws in a fight.

## What `maker` cannot do yet

| gap | where |
|---|---|
| powers offered are only the dealt ones | its own issue; needed first |
| a new class or race answer changes later suggestions, so later answers must be dropped or kept by ref and not by place | `maker` |
| starting weapon is never asked | `chargen`, can wait |
| background is dealt and never asked | `maker`, can wait |
| choices inside a class feature are dealt | `maker`, can wait |
| no name | `Sheet` or `Persona`, Story to say |

## Order

1. Real power choices in the maker.
2. The server's side, and the page with steps 1 to 8.
3. Name, look and saving to a group; Story's hiring scene (#1768) opens the page.
4. #1951: `chargen.advance` takes a pick in place of its own; the same page shows only what the new level gives, plus the one swap.
