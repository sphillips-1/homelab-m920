"""Cosmetic Home routines. Slots stagger the loops without any saved timers."""
from math import cos, pi, sin

import pygame

JOBS = {
    40: "target", 41: "chop", 42: "patrol", 43: "drill", 44: "drill",
    45: "bless", 46: "drill", 47: "target", 48: "cast", 49: "chop",
    50: "patrol", 51: "chop", 52: "drill", 53: "drill", 54: "chop",
    55: "patrol", 56: "conjure", 57: "patrol",
}


def pose(game, player, slot, center, feet, seconds):
    kind = player["class_id"]
    job = JOBS.get(kind)
    phase = (seconds + slot * 1.56) % 9.6
    direction = -1 if center > 320 else 1
    facing = "Left" if direction < 0 else "Right"
    strikes = game.trial_sprites.get((kind, facing, "Attack"))
    walking = game.trial_sprites.get((kind, facing, "Walking"))
    available = job and strikes and walking and job != "patrol"
    # Pause at the outer turning point and resume facing into the clearing.
    on_duty = job == "patrol" and walking
    resting = False
    if on_duty:
        # March across the route, then stand watch before turning back.
        leg = phase % 4.8
        outward = phase >= 4.8
        resting = leg >= 3.6
        x = center + (1 if outward else -1)*round(14*cos(pi*min(leg, 3.6)/3.6))
        left = outward
    elif available:
        angle = 2*pi * max(0, phase-2.88) / 6.72
        x = center - direction * round(14*cos(angle))
        left = direction * sin(angle) < 0
    else:
        angle = seconds * .9 + slot
        x = center + round(sin(angle) * 14)
        left = cos(angle) < 0
    active = available and phase < 2.88
    sprite = game.recruit_sprite(slot+1, player["palette"], kind, left, not resting, seconds)
    bob = 0 if active or resting else round(abs(sin(seconds*9 + slot))*2)
    # Keep the walker's normal tap area even when a weapon extends past it.
    hit = sprite.get_rect(midbottom=(x, feet-bob))
    if not active:
        return sprite, hit, None
    beat = int(phase / .12) % 12
    frame = strikes[min(beat, 9)*len(strikes)//10]
    scale = hit.height / walking[0].get_height()
    sprite = pygame.transform.scale(frame, tuple(round(v*scale) for v in frame.get_size()))
    return sprite, hit, (job, direction, beat)


def prop(surface, x, feet, job, direction, beat):
    x += direction*39
    if job == "chop":
        pygame.draw.rect(surface, "#703e26", (x-10, feet-16, 20, 16))
        pygame.draw.rect(surface, "#b57843", (x-6, feet-14, 4, 13))
        pygame.draw.ellipse(surface, "#efbf72", (x-11, feet-19, 22, 7))
        pygame.draw.ellipse(surface, "#a46233", (x-6, feet-17, 12, 4), 1)
        if beat >= 5:
            pygame.draw.rect(surface, "#ffdc88",
                             (x+direction*beat, feet-21-(beat-5)*(11-beat), 4, 3))
    elif job in ("target", "drill"):
        pygame.draw.rect(surface, "#84532f", (x-3, feet-39, 6, 39))
        if job == "target":
            for radius, color in ((12, "#ffe8ab"), (8, "#c74933"), (3, "#fff5de")):
                pygame.draw.circle(surface, color, (x, feet-28), radius)
        else:
            pygame.draw.rect(surface, "#d2a262", (x-11, feet-29, 22, 6))
    else:
        tint = {"bless": "#ffdf77", "cast": "#75eaff", "conjure": "#ce85ff"}[job]
        y = feet-28-2*beat
        r = 3+min(beat, 11-beat)
        pygame.draw.line(surface, tint, (x-r, y), (x+r, y), 3)
        pygame.draw.line(surface, tint, (x, y-r), (x, y+r), 3)
        pygame.draw.circle(surface, "#ffffff", (x, y), 2)
