"""Every number for selling magic items. Change them here, and nowhere else. #2244.

> *"these are fine but make it parameterized so I can adjust it later."*
> -- Camille, 2026-12-25

All shares are in hundredths: 75 is three quarters.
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
