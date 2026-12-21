"""Presentation-only encounters. Wanderers keep their original routes."""
from math import sin, pi

import pygame

DURATION = 6
KINDS = ("spar", "drill", "visit", "chat")


def pose(kind, age, right, origin, midpoint):
    blend = max(0, min(1, age, DURATION - age))
    beat = int(age - 1)
    phase = (age - 1) % 1
    active = 1 <= age < DURATION - 1
    pulse = sin(pi * phase) if active else 0
    speaking = right == bool(beat % 2)
    gap, lift, action = 32, 0, None
    if kind == "spar":
        gap -= (13 if speaking else -4) * pulse
        lift = (5 if speaking else 2) * pulse
        action = "Attack" if speaking else "Block"
    elif kind == "drill":
        gap += 6
        lift = 7 * pulse
        action = "Attack"
    elif kind == "visit":
        lift = (2 if right else 5) * pulse
        action = None if right else "Heal"
    elif speaking:
        lift = 4 * pulse
    target = midpoint + pygame.Vector2(gap if right else -gap, 0)
    x, feet = origin.lerp(target, blend)
    return round(x), round(feet), round(lift), action if active else None, phase


def effect(surface, kind, age, midpoint):
    if not 1 <= age < DURATION - 1:
        return
    x, y = map(round, midpoint)
    phase = age % 1
    if kind == "chat":
        x += 32 if int(age - 1) % 2 else -32
        pygame.draw.rect(surface, "#fff1d0", (x-13, y-62, 26, 13), border_radius=5)
        pygame.draw.polygon(surface, "#fff1d0", [(x-4,y-50), (x,y-45), (x+3,y-50)])
        for i in range(1 + int(phase * 3)):
            pygame.draw.circle(surface, "#352839", (x-6+i*6, y-56), 2)
    elif kind == "visit":
        for dx in (-12, 0, 12):
            px = x + 32 + dx
            py = y - 39 - int(22 * ((phase + dx/36) % 1))
            pygame.draw.rect(surface, "#84ffac", (px-5, py-1, 11, 3))
            pygame.draw.rect(surface, "#84ffac", (px-1, py-5, 3, 11))
    elif .38 < phase < .7:
        for px in ([x] if kind == "spar" else [x-15, x+15]):
            py = y - 25
            for dx, dy in ((0, 9), (7, 5), (7, -5), (9, 0)):
                pygame.draw.line(surface, "#ffdb85", (px-dx, py-dy), (px+dx, py+dy), 2)
            pygame.draw.circle(surface, "#ffffff", (px, py), 3)
