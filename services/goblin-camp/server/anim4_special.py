"""Visual-only dungeon cues. Frame time is relative to an existing scene event."""
from base64 import b85decode
from functools import lru_cache
import zlib

import pygame

from .anim4_data import DATA


@lru_cache(maxsize=11)
def frames(key):
    count, feet, height, packed = DATA[key]
    sheet = pygame.image.frombytes(zlib.decompress(b85decode(packed)), (100*count, 100), "RGBA")
    # Keep the walk baseline and a fixed origin even for the asymmetric magic.
    scale = 19 / height
    size = round(100 * scale), round((feet + 5) * scale)
    return tuple(pygame.transform.scale(sheet.subsurface(i*100, 0, 100, feet+5), size)
                 for i in range(count))


def sample(ident, phase, seconds, elapsed, index, size, arrival=None):
    if arrival is not None:
        action, age = "Summon", arrival
    elif phase in ("boss", "skirmish"):
        period, impact = (2000, 1300) if phase == "boss" else (1000, 650)
        swing, ms = divmod(round(seconds*1000), period)
        if size <= 1 or index != 1 + swing % (size-1):
            return None
        action, age = "Block", (ms - impact + 400)/1000
    elif phase in ("return", "journey"):
        action, age = ("Heal" if phase == "return" else "Summon"), elapsed
    else:
        return None
    key = ident, action
    frame = int(age*10)
    if key not in DATA or age < 0 or frame >= DATA[key][0]:
        return None
    return frames(key)[frame]
