"""Pure render sampling. One scout reacts per enemy swing, even on redraw."""
from base64 import b85decode
from functools import lru_cache
import zlib

import pygame

from .anim1_clips import CLIPS


@lru_cache(maxsize=18)
def embedded(key):
    if key not in CLIPS:
        return ()
    width, data = CLIPS[key]
    pixels = zlib.decompress(b85decode(data))
    stride = width * 19 * 4
    return tuple(pygame.image.frombytes(pixels[i:i+stride], (width, 19), "RGBA")
                 for i in range(0, len(pixels), stride))


def reaction(seconds, phase, index, size):
    if size <= 1 or index == 0 or phase not in ("boss", "skirmish"):
        return None
    period, impact = (2000, 1300) if phase == "boss" else (1000, 650)
    swing, elapsed = divmod(round(seconds * 1000), period)
    age = elapsed - impact
    if index != 1 + swing % (size - 1) or not 0 <= age < 350:
        return None
    return age / 350, round(6 * (1 - age / 350))
