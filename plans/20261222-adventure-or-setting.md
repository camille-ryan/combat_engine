# Adventure or setting? (#1880)

An adventure becomes scenes. A setting book makes none. Some books are both.

## How it decides

* Count the words for the party ("the PCs", "the party") on each page. In the
  tuning books an adventure had about 12 per 1,000 words, anything else 0.3.
* Smooth it, so a quiet page inside an adventure stays in.
* Drop a run of pages if most of them talk about "players" and "campaigns".
  That is advice or rules.
* No model. `src/combat_engine/story/shelf.py`.

## How it was scored

* 27 scanned books from one 2nd-edition setting. Labels are one per page, by
  chapter, made by Claude from the headings. Camille settled 10 unsure pages
  on 2026-12-22 (#1908). Camille has not checked the rest.
* Fitted on 6 books. Settings locked, then 8 other books labelled and scored
  once. Pages under 40 words are not scored.

| | right, by page |
|---|---|
| fitted on, 6 books | 689 of 694 |
| held back, 8 books, first labels | 1,076 of 1,113 (96.7%) |
| held back, with Camille's answers | 1,078 of 1,116 (96.6%) |
| held back, going by the folder | 998 of 1,116 (89%) |

* Every adventure section in the 14 books was found. Four of the books are
  setting boxes with adventures inside; one has them in five places.
* The misses are at the edges: opening background and the cast list.
* 9 of the 28 adventure pages it loses are old stat blocks. Camille said two
  like them are hardly worth converting. Not counting those 9 as adventure
  gives 1,087 of 1,116, but that step is Claude's, not Camille's answer.
* Six 4th-edition adventures all came out as adventures. A rulebook bound into
  the front of one was left out.

## What to doubt

* For two of the tuning books the party count was on screen beside the
  headings while labelling. It was hidden for the other twelve.
* The advice rule came after the score, from three runs of pages in two books
  nobody had labelled. It changes nothing in the 14 scored books.
* All the setting books are one line from one publisher. No setting book from
  another edition has been tried.

## Still to do

* One graph for the campaign, fed by both kinds of book.
* The main boxed set has 48 pages the old scan refused to read.
