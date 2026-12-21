"""Load optional sprite packs for the camp display."""

from os import environ
from pathlib import Path

import pygame

from .dungeon import RECRUIT_ART
from .anim2_attacks import add_variants


CAMP_SPRITE_HEIGHT = 52


SOLDIER_SKIN = {
    "#f2dad2": "#b8d08a",
    "#be9b97": "#7d984b",
    "#621914": "#425916",
}


def add_headwear(frame, variant, direction):
    top = frame.get_bounding_rect(min_alpha=128).top
    head = frame.subsurface((0, top, frame.get_width(), 7)).get_bounding_rect(min_alpha=128)
    padding = 10
    sprite = pygame.Surface((frame.get_width(), frame.get_height() + padding), pygame.SRCALPHA)
    sprite.blit(frame, (0, padding))
    center = head.centerx
    spread = max(3, head.width // (5 if direction in ("Left", "Right") else 4))
    base = top + padding + 3
    for side in (-1, 1):
        root = center + side * spread
        if variant == "ant":
            tip = root + side * 3
            stalk = [(root, base), (root + side, base - 5), (tip, base - 9)]
            pygame.draw.lines(sprite, "#000000", False, stalk, 3)
            pygame.draw.circle(sprite, "#000000", (tip, base - 9), 3)
        elif variant == "cat":
            tip = root + side * 3
            pygame.draw.polygon(sprite, "#232126", [
                (root - side * 4, base), (tip, base - 10),
                (tip + side * 2, base - 8), (root + side * 6, base + 1),
            ])
            if direction != "Back":
                pygame.draw.polygon(sprite, "#c17990", [
                    (root, base - 1), (tip, base - 7), (root + side * 4, base - 1),
                ])
    if variant == "crown":
        pygame.draw.polygon(sprite, "#6b4018", [
            (center - 11, base - 8), (center - 5, base - 5), (center, base - 11),
            (center + 5, base - 5), (center + 11, base - 8),
            (center + 8, base + 1), (center - 8, base + 1),
        ])
        pygame.draw.polygon(sprite, "#ffd65d", [
            (center - 8, base - 6), (center - 4, base - 3), (center, base - 8),
            (center + 4, base - 3), (center + 8, base - 6),
            (center + 6, base - 1), (center - 6, base - 1),
        ])
    elif variant == "pink hair":
        pygame.draw.polygon(sprite, "#a62868", [
            (center - 10, base + 4), (center - 9, base - 4), (center - 3, base - 8),
            (center + 5, base - 8), (center + 10, base - 3), (center + 8, base + 2),
            (center + 3, base), (center - 3, base + 3), (center - 4, base + 7),
        ])
        pygame.draw.lines(sprite, "#ff79bc", False, [
            (center - 7, base + 2), (center - 5, base - 4),
            (center + 2, base - 6), (center + 7, base - 3),
        ], 3)
    return sprite


def load_tiny_rpg_sprites(folder):
    clips = {}
    for name in ("Soldier", "Orc"):
        strips = {}
        for action, filename in (("Idle", "Idle"), ("Walking", "Walk")):
            path = folder / name / name / f"{name}_{filename}.png"
            sheet = pygame.image.load(str(path))
            width, height = sheet.get_size()
            if height != 100 or width % 100:
                raise ValueError(f"Expected 100×100 sprite cells in {path}")
            if name == "Soldier":
                pixels = pygame.PixelArray(sheet)
                for original, green in SOLDIER_SKIN.items():
                    pixels.replace(pygame.Color(original), pygame.Color(green))
                pixels.close()
            strips[action] = [
                sheet.subsurface((x, 0, 100, 100)) for x in range(0, width, 100)
            ]
        bounds = [frame.get_bounding_rect() for frames in strips.values() for frame in frames]
        crop = bounds[0].unionall(bounds[1:])
        size = (round(48 * crop.width / crop.height), 48)
        clips[name] = {
            action: [pygame.transform.scale(frame.subsurface(crop), size) for frame in frames]
            for action, frames in strips.items()
        }

    sprites = {}
    roster = (("Soldier", "ant"), ("Orc", "cat"), ("Soldier", "crown"), ("Orc", "pink hair"))
    for slot, (name, variant) in enumerate(roster):
        for action, frames in clips[name].items():
            right = tuple(add_headwear(frame, variant, "Right") for frame in frames)
            left = tuple(pygame.transform.flip(frame, True, False) for frame in right)
            sprites[slot, "Left", action] = left
            sprites[slot, "Right", action] = right
            # The pack only supplies side views.
            sprites[slot, "Front", action] = right
            sprites[slot, "Back", action] = left
    return sprites


def load_kaykit_strips(folder, prefix=""):
    clips = {}
    # The baked side-view filenames use the model's left/right, opposite the screen.
    filenames = {"Left": "Right", "Right": "Left"}
    for direction in ("Front", "Back", "Left", "Right"):
        for action, count in (("Idle", 6), ("Walking", 8)):
            path = folder / f"{prefix}{filenames.get(direction, direction)}-{action}.png"
            strip = pygame.image.load(str(path))
            if strip.get_size() != (56 * count, 60):
                raise ValueError(f"Expected {count} 56×60 sprite cells in {path}")
            clips[direction, action] = tuple(
                strip.subsurface((56 * frame, 0, 56, 60)) for frame in range(count)
            )
    return clips


def load_camp_sprites(pack):
    base = _load_base_camp_sprites(pack) if pack else None
    configured = environ.get("CYD_CAMP_TINY_RPG_ROSTER")
    roster = Path(configured) if configured else Path(__file__).with_name("art") / "tiny-rpg-roster"
    if configured or roster.is_dir():
        base = apply_tiny_rpg_roster(base, roster)

    configured_recruits = environ.get("CYD_CAMP_TINY_RPG_RECRUITS")
    pack_characters = pack / "Characters(100x100 split)" if pack else None
    if configured_recruits:
        recruits = Path(configured_recruits)
    elif pack_characters and pack_characters.is_dir():
        recruits = pack_characters
    else:
        bundled = Path(__file__).with_name("art") / "tiny-rpg-recruits"
        recruits = bundled if bundled.is_dir() else Path(__file__).resolve().parents[1] / "var" / "tiny-rpg-recruits"
    if configured_recruits or recruits.is_dir():
        return {**(base or {}), **load_recruit_sprites(recruits)}
    return base


def load_recruit_sprites(folder):
    sprites = {}
    for class_id, (_, asset) in RECRUIT_ART.items():
        strips = {}
        attack = "Attack" if asset in ("Priest", "Skeleton Archer") else "Attack01"
        for action, suffix in (("Idle", "Idle"), ("Walking", "Walk"), ("Attack", attack), ("Hurt", "Hurt")):
            path = folder / asset / asset / f"{asset}_{suffix}.png"
            if action == "Hurt" and not path.is_file():
                continue
            if suffix == "Walk" and not path.is_file():
                path = path.with_name(f"{asset}_Walk01.png")
            if action == "Attack" and not path.is_file():
                continue
            sheet = pygame.image.load(str(path))
            width, height = sheet.get_size()
            if height != 100 or width % 100:
                raise ValueError(f"Expected 100×100 sprite cells in {path}")
            strips[action] = [sheet.subsurface((x, 0, 100, 100)) for x in range(0, width, 100)]
        bounds = [frame.get_bounding_rect() for action, frames in strips.items()
                  if action in ("Idle", "Walking") for frame in frames]
        crop = bounds[0].unionall(bounds[1:])
        add_variants(sprites, folder / asset / asset, asset, class_id, crop)
        for action, frames in strips.items():
            area = crop
            if action in ("Attack", "Hurt"):
                bounds = crop.unionall([frame.get_bounding_rect() for frame in frames])
                half_width = max(crop.centerx - bounds.left, bounds.right - crop.centerx)
                area = pygame.Rect(crop.centerx - half_width, bounds.top, half_width * 2, bounds.height)
            right = []
            for frame in frames:
                sprite = pygame.Surface(area.size, pygame.SRCALPHA)
                sprite.blit(frame, (-area.left, -area.top))
                right.append(sprite)
            right = tuple(right)
            sprites[class_id, "Right", action] = right
            sprites[class_id, "Left", action] = tuple(pygame.transform.flip(frame, True, False) for frame in right)
    return sprites


def _load_base_camp_sprites(pack):
    kaykit = pack / "KayKit"
    if kaykit.is_dir():
        sprites = {
            (slot, direction, action): frames
            for slot in range(4)
            for (direction, action), frames in load_kaykit_strips(kaykit, f"{slot}-").items()
        }
        for folder in (kaykit / "classes").glob("*"):
            class_id, separator, _ = folder.name.partition("-")
            if folder.is_dir() and separator and class_id.isdecimal():
                sprites.update({
                    (3, direction, action, int(class_id)): frames
                    for (direction, action), frames in load_kaykit_strips(folder).items()
                })
        return sprites

    tiny_rpg = pack / "Characters(100x100 split)"
    if tiny_rpg.is_dir():
        return load_tiny_rpg_sprites(tiny_rpg)
    clips = {}
    roster = ("Male Goblin", "Male Goblin", "Chief Goblin", "Female Goblin")
    for character in dict.fromkeys(roster):
        sequences = pack / character / "PNG" / "PNG Sequences"
        for direction in ("Front", "Back", "Left", "Right"):
            for action, stride in (("Idle", 4), ("Walking", 2)):
                folder = sequences / f"{direction} - {action}"
                files = sorted(folder.glob("*.png"))[::stride]
                if not files:
                    raise ValueError(f"No sprite frames found in {folder}")
                frames = [pygame.image.load(str(path)) for path in files]
                bounds = frames[0].get_bounding_rect().unionall(
                    [frame.get_bounding_rect() for frame in frames[1:]]
                )
                size = (round(48 * bounds.width / bounds.height), 48)
                clips[character, direction, action] = tuple(
                    pygame.transform.smoothscale(frame.subsurface(bounds), size) for frame in frames
                )
    sprites = {}
    for slot, name in enumerate(roster):
        for (character, direction, action), frames in clips.items():
            if character != name:
                continue
            if slot < 2:
                variant = ("ant", "cat")[slot]
                frames = tuple(add_headwear(frame, variant, direction) for frame in frames)
            sprites[slot, direction, action] = frames
    return sprites


def apply_tiny_rpg_roster(sprites, folder):
    """Replace the durable Camp slots with their Tiny RPG artwork."""
    replacements = {0: (8, 9), 1: (9, 9), 2: (8, 7), 3: (8, 9)}
    # Existing installations can still use the earlier three-character bundle.
    if not any((folder / name).exists() for name in ("2-Idle.png", "2-Walking.png")):
        del replacements[2]
    result = {key: frames for key, frames in (sprites or {}).items() if key[0] not in replacements}
    for slot, (walk_count, attack_count) in replacements.items():
        for action, count in (("Idle", 6), ("Walking", walk_count), ("Attack", attack_count)):
            path = folder / f"{slot}-{action}.png"
            if action == "Attack" and not path.is_file():
                continue
            strip = pygame.image.load(str(path))
            width, height = strip.get_size()
            if width % count:
                raise ValueError(f"Invalid {count}-frame Camp strip: {path}")
            cell = width // count
            # Match the camp's display scale while preserving each strip's baseline.
            size = (round(CAMP_SPRITE_HEIGHT * cell / height), CAMP_SPRITE_HEIGHT)
            right = tuple(
                pygame.transform.scale(strip.subsurface((i * cell, 0, cell, height)), size)
                for i in range(count)
            )
            left = tuple(pygame.transform.flip(frame, True, False) for frame in right)
            for direction, frames in (("Right", right), ("Left", left), ("Front", right), ("Back", left)):
                result[slot, direction, action] = frames
    return result
