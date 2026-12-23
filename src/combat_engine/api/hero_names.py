"""Names to offer a hero, by how their people's names sound. #1950.

All made up for this project. None is taken from a book.
"""

from __future__ import annotations

from random import Random

from combat_engine.story.save import GIVEN_NAMES

STONE = (
    "Bordrim", "Hulda", "Kargan", "Thrisk", "Odda", "Gromlin", "Brakka", "Durvik",
    "Helgrun", "Stovin", "Morgut", "Ragnild", "Tolvar", "Ungrid", "Bolvig", "Hamrik",
    "Vigga", "Drummond", "Keldra", "Hrodin", "Osmek", "Eldrun", "Garvolt", "Bruni",
)
LEAF = (
    "Aelisse", "Thalien", "Sylwen", "Ilyan", "Merethil", "Celadrin", "Nuvielle", "Faelor",
    "Lirien", "Oristel", "Elowin", "Saerith", "Ondriel", "Emberil", "Thessaly", "Aranel",
    "Quilleth", "Yavien", "Laurion", "Nimue", "Calathes", "Rilien", "Ysmeral", "Fenwel",
)
SCALE = (
    "Oxkarra", "Vezzan", "Druvash", "Zhorrim", "Ekkazar", "Yazira", "Kaszun", "Ozrith",
    "Varuzh", "Izzkar", "Molkaz", "Razhana", "Tezzarin", "Ulkazra", "Zivrakh", "Ghorazan",
    "Ezzim", "Kuzhara", "Vakrissa", "Oruzhan", "Dzarrek", "Lizhka", "Hozzar", "Azmirrak",
)
WILD = (
    "Grukk", "Urzha", "Hasha", "Korrag", "Shuma", "Vrok", "Yekka", "Dorrg",
    "Mogra", "Tuska", "Brakh", "Nagga", "Ruhk", "Zugra", "Karsh", "Oona",
    "Gurrd", "Yargu", "Ravka", "Durga", "Skree", "Harrok", "Lursa", "Bolgar",
)
SMALL = (
    "Pippa", "Tolly", "Bimble", "Nettie", "Fizzwick", "Mimsy", "Dob", "Rosie",
    "Tansy", "Wicket", "Cobbin", "Jubb", "Poppin", "Lindy", "Barnaby", "Pockle",
    "Minnow", "Dilly", "Hob", "Maisy", "Twill", "Bobbin", "Nib", "Sorrel",
)
STRANGE = (
    "Azhiel", "Nyx", "Vesmir", "Omrith", "Kessandra", "Ithiel", "Zephra", "Morvane",
    "Solenne", "Caldris", "Ashkar", "Lumira", "Ravenna", "Eshara", "Tarquin", "Xanthe",
    "Malachai", "Isra", "Vael", "Oblis", "Seraphel", "Sable", "Halcyon", "Requiem",
)

#: Which sound a race's names have. One not here gets a plain name.
SOUNDS = {
    **dict.fromkeys(("r2", "r37", "r42", "r50", "r54", "r55", "r66"), STONE),
    **dict.fromkeys(("r3", "r4", "r6", "r16", "r44", "r56", "r57", "r58", "r59", "r60",
                     "r64"), LEAF),
    **dict.fromkeys(("r1", "r23", "r67", "r68"), SCALE),
    **dict.fromkeys(("r10", "r19", "r21", "r22", "r24", "r25", "r27", "r30", "r36",
                     "r41", "r43", "r51"), WILD),
    **dict.fromkeys(("r5", "r20", "r61", "r69"), SMALL),
    **dict.fromkeys(("r8", "r14", "r17", "r18", "r26", "r28", "r33", "r35", "r38", "r46",
                     "r47", "r49", "r52", "r53", "r62", "r65"), STRANGE),
}


def names_for(race: str, taken: set[str], seed: int) -> list[str]:
    """Every name that fits, shuffled, without those the group already has."""
    names = [n for n in SOUNDS.get(race, GIVEN_NAMES) if n not in taken]
    Random(f"{seed}:{race}:names").shuffle(names)
    return names
