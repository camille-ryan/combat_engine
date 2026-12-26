"""Every number for selling magic items. Change them here, and nowhere else. #2244.

> *"these are fine but make it parameterized so I can adjust it later."*
> -- Camille, 2026-12-25

All shares are in hundredths: 75 is three quarters.
**Restart the game after a change.** A number that can't be right stops it at the
start, and says which one.
"""

# What a thing is worth when it is sold, as a share of its price. The book's.
COMMON = 20
UNCOMMON = 50
RARE = 100

# A shop pays that for a common item. The rest is for uncommon and rare ones, as a
# share of what they are worth when sold.

# A dealer who buys it at once pays this.
NOW_PAYS = 75

# A dealer who sells it for the party keeps this, and needs so many long rests.
FOR_YOU_KEEPS = 10
FOR_YOU_SHORTEST = 1
FOR_YOU_LONGEST = 3

# At an auction the best bid is between these two, the house keeps this, and it is
# held after so many long rests.
AUCTION_LOW = 70
AUCTION_HIGH = 130
AUCTION_KEEPS = 10
AUCTION_WAIT = 1
AUCTION_BIDDERS = 3

# What one buyer has to spend at once on one visit, counted in full prices. A village
# can buy what is worth a level 5 item, and a town a level 10 one. #2246.
VILLAGE_BUYS = 1000
TOWN_BUYS = 5000

# A hero may ask around for one more buyer: a Streetwise check at the middle number for
# the party's level. This is how much more they pay than a dealer, in hundredths, and
# how much more if the check is so far over it.
ASKING_PAYS = 10
ASKING_PAYS_WELL = 20
ASKING_WELL_BY = 5


def wrong(now: dict) -> list[str]:
    """What can't be right about these numbers, in words."""
    def off(name: str, least: int, most: int) -> str:
        got = now[name]
        return ("" if type(got) is int and least <= got <= most else
                f"{name} is {got!r}, and must be a whole number from {least} to {most}")

    out = [off(name, 0, 100) for name in (
        "COMMON", "UNCOMMON", "RARE", "FOR_YOU_KEEPS", "AUCTION_KEEPS")]
    out += [off(name, 0, 1000) for name in (
        "NOW_PAYS", "AUCTION_LOW", "AUCTION_HIGH", "ASKING_PAYS", "ASKING_PAYS_WELL")]
    out += [off(name, 1, 100_000_000) for name in ("VILLAGE_BUYS", "TOWN_BUYS")]
    out += [off(name, 1, 100) for name in (
        "FOR_YOU_SHORTEST", "FOR_YOU_LONGEST", "AUCTION_WAIT", "AUCTION_BIDDERS",
        "ASKING_WELL_BY")]
    if not any(out):
        out = [f"{low} is {now[low]}, and {high} is only {now[high]}" for low, high in (
            ("FOR_YOU_SHORTEST", "FOR_YOU_LONGEST"), ("AUCTION_LOW", "AUCTION_HIGH"),
            ("VILLAGE_BUYS", "TOWN_BUYS"), ("ASKING_PAYS", "ASKING_PAYS_WELL"))
            if now[low] > now[high]]
    return [line for line in out if line]


if _bad := wrong(globals()):
    raise ValueError("story/prices.py: " + "; ".join(_bad) + ".")
