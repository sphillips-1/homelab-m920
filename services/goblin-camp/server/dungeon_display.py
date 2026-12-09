"""Baked KayKit rooms and timed boss attack effects for the expedition scene."""

from functools import lru_cache
from math import pi, sin
from pathlib import Path

import pygame


ART = Path(__file__).with_name("art") / "dungeon"


@lru_cache(maxsize=33)
def artwork(name):
    return pygame.image.load(ART / f"{name}.png")

@lru_cache(maxsize=64)
def tinted_artwork(name, tint):
    surface = artwork(name).copy()
    surface.fill(tint, special_flags=pygame.BLEND_RGB_MULT)
    return surface


@lru_cache(maxsize=64)
def left_facing_boss(name, tint=None):
    sprite = tinted_artwork(name, tint) if tint else artwork(name)
    return pygame.transform.flip(sprite, True, False)


def draw_room(surface, floor, boss, phase, seconds):
    number = floor.get("art_floor", floor["number"])
    room = f'{boss.get("art", boss["id"])}-room' if phase == "boss" else f"floor-{number}"
    art = tinted_artwork(room, floor["tint"]) if "tint" in floor else artwork(room)
    surface.blit(art, (0, 0))
    if number == 2:
        for i in range(12):
            x = (i * 37 + int(seconds * 13)) % 320
            y = 164 + i * 7 % 15
            pygame.draw.line(surface, "#63abb8", (x, y), (x + 8, y))
    elif number == 3:
        for i in range(14):
            age = (seconds * 21 + i * 11) % 52
            x = i * 41 % 320 + int(age / 4)
            pygame.draw.rect(surface, "#f49f61", (x, 173 - age, 2, 2))


def draw_boss(surface, boss, seconds):
    beat = (seconds * .5) % 1
    strike = max(0, 1 - 5 * abs(beat - .65))
    gear, move = boss["gear"], boss["move"]
    tint = pygame.Color(boss["tint"])
    sprite = left_facing_boss(boss.get("art", boss["id"]), boss["tint"] if "art" in boss else None)
    x = 235 - round(strike * (24 if gear in ("Shield", "Blade", "Clasp") else 7))
    y = 149 - round(abs(sin(seconds * 4)) * 3)
    pygame.draw.ellipse(surface, "#272432", (x - 24, 144, 48, 8))
    if move == "mist doubles" and beat < .58:
        reflection = sprite.copy()
        reflection.set_alpha(105)
        for dx in (-35, 33):
            surface.blit(reflection, reflection.get_rect(midbottom=(x + dx, y)))
    angle = strike * {"Axe": -18, "Blade": -12, "Hammer": -16, "Clasp": -13, "Gauntlet": -11}.get(gear, 0)
    pose = pygame.transform.rotate(sprite, angle) if angle else sprite
    surface.blit(pose, pose.get_rect(midbottom=(x, y)))
    hand = (x + 15, y - 28)
    if gear == "Hammer":
        pygame.draw.line(surface, "#755548", hand, (x + 24, y - 48), 4)
        pygame.draw.rect(surface, "#6a5563", (x + 13, y - 54, 23, 12), border_radius=2)
        pygame.draw.rect(surface, tint, (x + 20, y - 51, 7, 6), 1)
    elif gear == "Chain":
        for i in range(7):
            link = (x + 10 + i * 4 - int(strike * i * 7), y - 25 + i * 3)
            pygame.draw.ellipse(surface, tint, (*link, 7, 5), 1)
    elif gear == "Bellows":
        pygame.draw.polygon(surface, "#805344", [hand, (x - 11, y - 20), (x + 22, y - 10), (x + 26, y - 23)])
        pygame.draw.circle(surface, tint, (x - 11, y - 20), 4, 2)
    elif gear == "Gauntlet":
        pygame.draw.rect(surface, "#ad775c", (x - 25, y - 32, 19, 17), border_radius=4)
        pygame.draw.line(surface, tint, (x - 23, y - 27), (x - 11, y - 27), 2)
    elif gear == "Pouch":
        pygame.draw.ellipse(surface, "#963c42", (*hand, 12, 15))
        pygame.draw.line(surface, tint, hand, (hand[0] + 11, hand[1]), 2)
    elif gear == "Clasp":
        pygame.draw.polygon(surface, "#6c527d", [(x - 15, y - 43), (x + 15, y - 43), (x + 12, y - 34)])
        pygame.draw.circle(surface, tint, (x + 10, y - 39), 3)
    elif gear == "Prism":
        pygame.draw.polygon(surface, tint, [(x + 24, y - 64), (x + 30, y - 56),
                                           (x + 24, y - 49), (x + 18, y - 56)])
    else:
        pygame.draw.circle(surface, tint, (x - 4, y - 37), 3)

    if beat < .55 or beat > .96:
        return
    flight = (beat - .55) / .41
    target = x - 20 - round(81 * flight)
    if move in ("glimmer ring", "rune stamp"):
        radius = round(8 + 22 * flight)
        pygame.draw.ellipse(surface, tint, (x - radius, 147 - radius // 4, 2 * radius, radius // 2), 2)
        if move == "rune stamp":
            pygame.draw.rect(surface, tint, (x - 12, 137, 24, 11), 2)
    elif move in ("barrel ambush", "snapping line"):
        pygame.draw.line(surface, tint, (target, y - 28), (target + 15, y - 28), 2)
        if move == "snapping line":
            pygame.draw.line(surface, tint, (target + 11, y - 28), (x, y - 25))
    elif move in ("overhead chop", "twin arc", "chain sweep", "mist doubles"):
        pygame.draw.arc(surface, tint, (target, y - 43, 36, 43), pi / 2, pi * 1.5, 2)
        if move == "twin arc":
            pygame.draw.arc(surface, "#aee8ef", (target - 13, y - 41, 30, 36), pi / 2, pi * 1.5, 2)
        elif move == "overhead chop":
            for dx in (-7, 0, 8):
                pygame.draw.rect(surface, "#c88352", (target + dx, y - 8 - abs(dx), 5, 3))
    elif move in ("shield rush", "stone brace"):
        for step in range(4):
            pygame.draw.rect(surface, tint, (x - 26 - step * 6, y - 6 - step % 2 * 5, 5, 7))
    elif move == "rolling ember":
        pygame.draw.circle(surface, tint, (target, 142), 6)
        pygame.draw.circle(surface, "#fff1ad", (target - 1, 141), 3)
    else:
        # The pouch, steam plume, rivet, and bellows each have a different spread.
        spread = {"pepper cloud": 18, "steam lunge": 24, "rivet sparks": 10, "ember cone": 32}[move]
        for i in range(11):
            dx = int((i * 17 % spread) * flight)
            dy = int((i * 11 % spread - spread / 2) * flight)
            radius = 2 if move != "steam lunge" else 4
            pygame.draw.circle(surface, tint, (target - dx, y - 19 + dy), radius)
