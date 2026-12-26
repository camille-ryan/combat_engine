# "Up to two" goes for the best two (#2226)

Built on `pick-the-best-two` (`000b76e8`), on top of #2221 and #2205.

An attack on "up to two" or "up to three" was offered once, with whoever comes first in the
list. Now each possible target is weighed alone, and the best are taken.

**How much it changes.** In 30 fights such an attack was used 12 times, 4 of them on others
than before. That count was too small a picture: it left out the turns where the AI now
picks such an attack over another one. Of the eight recorded fights, four more go otherwise.

## How it is judged

* 600 days from seed 55,000,000 up, 200 at each of levels 1, 5 and 10. Each is played three
  times: old against old (`90bbf0d3`), monsters new, heroes new. None are added.
* **It goes in if** nothing breaks, a turn is less than 10% longer, and the side that has the
  new pick doesn't clearly do worse: the day score may not move against it by more than the
  margin.
* No gain is needed to let it in, but it is what I expect, for the monsters most. Whether it
  is seen gets written down either way.
* In the monastery's last room (#2177) monsters dealt about 5% more damage with it, and the
  heroes won 4 of 20 instead of 6. So that room may get a little harder.
