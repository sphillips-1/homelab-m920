"""Scrolling corridors, baked KayKit rooms, and expedition combat effects."""

from functools import lru_cache
from math import pi, sin
from pathlib import Path

import pygame


ART = Path(__file__).with_name("art") / "dungeon"
ENEMY_ART = ART.with_name("tiny-rpg-enemies")
COMBAT_GROUND_Y = 149
# Expedition leaders use half of the 52-pixel camp frame.
MONSTER_HEIGHT = round(26 * 2.5)


def monster_bottom(bottom, original_height):
    """Keep the original idle center fixed across idle and attack frames."""
    return bottom + round((MONSTER_HEIGHT - original_height) / 2)


def scaled_monster(sprite):
    return pygame.transform.scale_by(sprite, MONSTER_HEIGHT / sprite.get_height())


BOSS_ENEMIES = {
    "cratebreaker": "Minotaur", "wickwhistle": "Warlock", "barrelfox": "Demon C",
    "brineguard": "Black Knight B", "pepperjack": "Blood Monster A",
    "lockjaw": "Black Knight C", "riptide": "Demon E", "fogglass": "Demoness B",
    "reedshot": "Eyeball Monster", "chainbone": "Demon D", "clinker": "Flame Golem",
    "cinderwink": "Demoness A", "coalwick": "Ghostfire", "rivetjaw": "Demon B",
    "bellowsback": "Black Knight A",
}
TRAIL_ENEMIES = {
    "barrelfox": ("Hellbat", 28, -13),
    "brineguard": ("Hellhound", 30, 0),
    "cratebreaker": ("Lava Slime", 29, 0),
}
TRAIL_FIGHTS = (
    (18, 29, "Bone scout", "barrelfox"),
    (46, 57, "Grave guard", "brineguard"),
    (74, 85, "Bone raider", "cratebreaker"),
)


def card_scene(floor, boss, active):
    """Use the same room aliases and fight windows as the landscape renderer."""
    phase = "journey" if active["phase"] == "encounter" else active["phase"]
    progress = active["progress_percent"]
    art = boss.get("art", boss["id"])
    number = floor.get("art_floor", floor["number"])
    enemy = ""
    if phase == "boss":
        enemy = BOSS_ENEMIES.get(art, "")
    elif phase == "journey":
        for start, end, _, key in TRAIL_FIGHTS:
            if start <= progress < end:
                enemy = TRAIL_ENEMIES[key][0]
                break
    return {**({"timeline": {"version": 1, **active["playback"],
                             "boss_room": f"{art}-room", "boss_enemy": BOSS_ENEMIES.get(art, "")}}
               if "playback" in active else {}),
            "version": 1, "phase": phase, "progress": progress, "party": active["party_size"],
            "room": f"{art}-room" if phase == "boss" else f"floor-{number}", "enemy": enemy}


@lru_cache(maxsize=None)
def enemy_clip(name, action, height):
    path = ENEMY_ART / f"{name}-{action}.png"
    if not path.is_file():
        return ()
    sheet = pygame.image.load(path)
    width, rows = sheet.get_size()
    if rows != 100 or not width or width % 100:
        raise ValueError(f"Invalid enemy strip dimensions: {path.name}")
    reference = enemy_idle_bounds(name)
    scale = height / reference.height
    anchor = (100 - reference.centerx, reference.bottom)
    frames = []
    for x in range(0, width, 100):
        frame = sheet.subsurface((x, 0, 100, 100))
        frames.append(pygame.transform.scale_by(pygame.transform.flip(frame, True, False), scale))
    return tuple(frames), tuple(round(value * scale) for value in anchor)


@lru_cache(maxsize=None)
def enemy_idle_bounds(name):
    sheet = pygame.image.load(ENEMY_ART / f"{name}-idle.png")
    bounds = sheet.subsurface((0, 0, 100, 100)).get_bounding_rect()
    if not bounds:
        raise ValueError(f"Empty enemy idle frame: {name}")
    return bounds


def draw_enemy(surface, name, height, x, y, seconds, attack=None):
    idle = enemy_clip(name, "idle", height)
    if not idle:
        return False
    frames, (anchor_x, anchor_y) = idle
    index = int(seconds * 8) % len(frames)
    if attack is not None:
        clip = enemy_clip(name, "attack", height)
        if clip:
            frames, (anchor_x, anchor_y) = clip
            index = min(len(frames) - 1, int(attack * len(frames)))
    surface.blit(frames[index], (x - anchor_x, y - anchor_y))
    return True


def draw_fight_track(surface, progress, boss_active, landscape=False):
    # Keep the track above the party, clear of the boss and its attack frames.
    surface = surface.subsurface((131 if landscape else 247, 79, 66, 15))
    pygame.draw.rect(surface, "#253747", (0, 0, 66, 15), border_radius=3)
    pygame.draw.line(surface, "#59716a", (9, 7), (55, 7), 2)
    for index, (start, end, _, _) in enumerate(TRAIL_FIGHTS):
        color = "#87d492" if progress >= end or boss_active else "#d6bb75" if progress >= start else "#59716a"
        pygame.draw.circle(surface, color, (9 + 14 * index, 7), 4)
    pygame.draw.polygon(surface, "#ff9583" if boss_active else "#a57679",
                        [(49, 3), (52, 6), (55, 1), (58, 6), (61, 3), (60, 12), (50, 12)])


def trail_name(name, art):
    enemy, _, _ = TRAIL_ENEMIES[art]
    return enemy if enemy_clip(enemy, "idle", MONSTER_HEIGHT) else name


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


@lru_cache(maxsize=16)
def corridor_strip(number, tint):
    name = f"floor-{number}"
    room = tinted_artwork(name, tint) if tint else artwork(name)
    width, height = room.get_size()
    strip = pygame.Surface((width * 2, height))
    strip.blit(room, (0, 0))
    strip.blit(pygame.transform.flip(room, True, False), (width, 0))
    return strip


def draw_corridor(surface, floor, distance):
    strip = corridor_strip(floor.get("art_floor", floor["number"]), floor.get("tint"))
    width = strip.get_width()
    offset = int(distance) % width
    surface.blit(strip, (-offset, 0))
    if offset + surface.get_width() > width:
        surface.blit(strip, (width - offset, 0))


@lru_cache(maxsize=3)
def trail_sprite(art):
    sprite = left_facing_boss(art)
    sprite = sprite.subsurface(sprite.get_bounding_rect())
    return pygame.transform.scale_by(sprite, .67)


def draw_trail_monster(surface, art, progress, seconds, x):
    beat = seconds % 1
    name, original_height, elevation = TRAIL_ENEMIES[art]
    height = MONSTER_HEIGHT
    anchor_y = monster_bottom(COMBAT_GROUND_Y + elevation, original_height)
    if progress >= .97 and enemy_clip(name, "idle", height):
        return
    if draw_enemy(surface, name, height, x, anchor_y, seconds,
                  (beat - .25) / .55 if .25 <= beat <= .8 else None):
        pygame.draw.rect(surface, "#463949", (x - 12, anchor_y - height - 7, 24, 3))
        pygame.draw.rect(surface, "#e28575",
                         (x - 12, anchor_y - height - 7, round(24 * (1 - progress)), 3))
        return
    recoil = max(0, 1 - abs(beat - .5) * 8)
    x += round(recoil * 5)
    y = COMBAT_GROUND_Y - round(abs(sin(seconds * 5)) * 2)
    sprite = trail_sprite(art)
    y = monster_bottom(y, sprite.get_height())
    sprite = scaled_monster(sprite)
    if progress >= .85:
        falling = (progress - .85) / .15
        sprite = pygame.transform.rotate(sprite, -70 * falling)
        sprite.set_alpha(round(255 * (1 - falling)))
    pygame.draw.ellipse(surface, "#77764e", (x - 14, 144, 28, 6))
    rect = sprite.get_rect(midbottom=(x, y))
    surface.blit(sprite, rect)
    if progress < .85:
        pygame.draw.rect(surface, "#463949", (x - 12, rect.top - 6, 24, 3))
        pygame.draw.rect(surface, "#e28575", (x - 12, rect.top - 6, round(24 * (1 - progress / .85)), 3))
        if recoil > .35:
            pygame.draw.lines(surface, "#fff0bc", False,
                              [(x - 12, y - 27), (x - 18, y - 22), (x - 10, y - 20)], 2)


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


def draw_boss(surface, boss, seconds, *, landscape=False):
    beat = (seconds * .5) % 1
    name = BOSS_ENEMIES[boss.get("art", boss["id"])]
    height = {"Minotaur": 65, "Warlock": 58, "Flame Golem": 68}.get(name, 59)
    if landscape:
        height = min(height, 56)
    bottom = monster_bottom(COMBAT_GROUND_Y, height)
    height = MONSTER_HEIGHT
    if enemy_clip(name, "idle", height):
        pygame.draw.ellipse(surface, "#272432", (211, 144, 48, 8))
        draw_enemy(surface, name, height, 235, bottom, seconds,
                   (beat - .30) / .65 if .30 <= beat <= .95 else None)
        return
    strike = max(0, 1 - 5 * abs(beat - .65))
    gear, move = boss["gear"], boss["move"]
    tint = pygame.Color(boss["tint"])
    sprite = left_facing_boss(boss.get("art", boss["id"]), boss["tint"] if "art" in boss else None)
    x = 235 - round(strike * (24 if gear in ("Shield", "Blade", "Clasp") else 7))
    y = COMBAT_GROUND_Y - round(abs(sin(seconds * 4)) * 3)
    pygame.draw.ellipse(surface, "#272432", (x - 24, 144, 48, 8))
    y = monster_bottom(y, sprite.get_height())
    sprite = scaled_monster(sprite)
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
