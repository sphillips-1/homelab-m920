"""Complete character attacks in numeric order, followed by any explicit finisher."""
import re


def attacks(folder, name):
    pattern = re.compile(re.escape(name) + r"_(Attack|Finisher)(\d*)(\(With magic effects\))?\.png", re.I)
    found = []
    for path in folder.glob("*.png"):
        match = pattern.fullmatch(path.name)
        if match:
            found.append((match[1].lower() == "finisher", int(match[2] or 1), bool(match[3]), path))
    return [item[-1] for item in sorted(found)]


def select(sprites, key, seconds, phase):
    frames = sprites.get(key)
    if phase is None or not frames:
        return frames
    # Recover the start of this member's staggered one-second swing.
    count = 1
    while (*key, f"anim2_{count}") in sprites:
        count += 1
    index = round((seconds - phase) * 8) // 8 % count
    return sprites[(*key, f"anim2_{index}")] if index else frames


def add_variants(sprites, folder, asset, class_id, crop):
    import pygame
    leader = {"Archer": 0, "Greatsword Skeleton": 1, "Elite Orc": 2, "Priest": 3}.get(asset)
    for index, path in enumerate(attacks(folder, asset)[1:], 1):
        sheet = pygame.image.load(str(path))
        width, height = sheet.get_size()
        if height != 100 or width % 100:
            raise ValueError(f"Invalid attack cells in {path}")
        cells = [sheet.subsurface((x, 0, 100, 100)) for x in range(0, width, 100)]
        bounds = crop.unionall([c.get_bounding_rect() for c in cells])
        half = max(crop.centerx - bounds.left, bounds.right - crop.centerx)
        area = pygame.Rect(crop.centerx-half, bounds.top, half*2, bounds.height)
        frames = []
        for cell in cells:
            frame = pygame.Surface(area.size, pygame.SRCALPHA)
            frame.blit(cell, (-area.left, -area.top))
            frames.append(frame)
        for actor in (class_id, leader):
            if actor is None:
                continue
            if actor == leader:
                frames = [pygame.transform.scale(f, (round(52*area.w/area.h), 52)) for f in frames]
                if leader == 3:
                    for frame in frames:
                        with pygame.PixelArray(frame) as pixels:
                            for old, new in (("#a24736","#992459"), ("#ca7759","#e64f98"), ("#da957c","#ff8dbd")):
                                pixels.replace(pygame.Color(old), pygame.Color(new))
            sprites[actor, "Right", "Attack", f"anim2_{index}"] = tuple(frames)
            sprites[actor, "Left", "Attack", f"anim2_{index}"] = tuple(
                pygame.transform.flip(f, True, False) for f in frames)
