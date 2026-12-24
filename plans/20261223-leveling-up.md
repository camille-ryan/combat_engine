# Leveling up (#1951)

**When.** The story stops when the player's own hero earns a level. Companions level by themselves.

**The page.** The hero page, with only what the level gives:
1. New powers and feats. The usual pick is marked. The next feat in a chain the hero has started is near the top.
2. At levels 4 and 8: two abilities go up by one.
3. One swap, if wanted: an old feat, power or skill for another. Closed at first.
4. The numbers before and after.
5. "Pick for me" takes the usual ones.

**Rules side**
- `Character.rises` / `Sheet.rises`: the abilities picked at 4 and 8. Empty is the main and second ability, as now.
- `maker.level_up(sheet, answer)`: asks, and returns a `Character`. Taking every suggestion gives what `chargen.advance` gives.
- `run.step(level_up=)`: asked only for a hero a person plays. No answer is what happens now. One function writes the level back, for `reward` and `cross_chapter`.

**Checks**
- every suggestion taken = `advance`, for each class, levels 1 to 10
- a pick is still there after a save, and on the board
- a companion is never asked
- the page: pick, swap, before and after
- a break for each

**Waits on Control:** #1989, or some feats are greyed wrongly.
