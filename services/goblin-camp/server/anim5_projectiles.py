"""Presentation-only shots for the one-second expedition attack cycle."""
import pygame

from .anim2_attacks import select

# Zero-based release cell and strip length, primary then alternate.
RELEASE = {
    40: (6/9, 9/12), 47: (6/9, 6/9), 45: (4/9, 4/9),
    48: (4/6, 4/9), 56: (5/9, 6/10),
}
COLORS = {40: "#d1a266", 47: "#bfc7d3", 45: "#ffb06c", 48: "#788aff", 56: "#a0eb70"}


def profile(sprites, actor, seconds, phase):
    role = {0: 40, 3: 45}.get(actor, actor)
    if role not in RELEASE:
        return None
    key = actor, "Right", "Attack"
    frames = select(sprites, key, seconds, phase)
    alternate = frames is not sprites.get(key)
    return role, alternate, RELEASE[role][alternate]


def draw(surface, shot, phase, origin, target):
    role, alternate, release = shot
    if phase < release:
        return
    color = "#ffc568" if alternate and role == 48 else COLORS[role]
    x, y = target
    impact = min(.88, release + .26)
    if phase >= impact:
        r = 2 + int((phase-impact)*36)
        pygame.draw.circle(surface, color, target, r, 1)
        pygame.draw.line(surface, "white", (x-r, y), (x+r, y))
        pygame.draw.line(surface, "white", (x, y-r), (x, y+r))
        return
    t = (phase-release)/(impact-release)
    arrow = role in (40, 47)
    x = round(origin[0] + (x-origin[0])*t)
    y = round(origin[1] + (y-origin[1])*t - (16*t*(1-t) if arrow else 0))
    if arrow:
        pygame.draw.line(surface, "#22021d", (x-11, y), (x, y), 3)
        pygame.draw.line(surface, color, (x-11, y), (x, y))
        for sign in (-1, 1):
            pygame.draw.line(surface, color, (x-8, y), (x-11, y+2*sign))
            pygame.draw.line(surface, "white", (x, y), (x-2, y+2*sign))
    else:
        pygame.draw.polygon(surface, color, [(x-11, y), (x, y-3), (x, y+3)])
        pygame.draw.circle(surface, color, (x, y), 3)
        pygame.draw.circle(surface, "white", (x, y), 1)
