"""Four playable seats on one continuous Goblin Camp scene."""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum, auto
from functools import lru_cache
from math import cos, pi, sin
from pathlib import Path
from queue import Empty, Queue
from random import Random
from threading import Event, Thread
from time import monotonic
from urllib.request import Request, urlopen

import pygame

from . import anim6_pairs
from .camp_classes import APPEARANCES
from .camp_players import camp_adventurer_id
from . import anim3_solo
from .camp_sprite_trial import CAMP_SPRITE_HEIGHT
from .display import (
    Camp, CYD_PALETTE, DEFAULT_API_URL, Expedition, FPS, Poller, SIZE as EXPEDITION_SIZE,
    SNAPSHOT_LIMIT, goblin_sprite, rgb565,
)

SIZE = (640, 360)
MENU = pygame.Rect(90, 8, 460, 119)
EXPEDITION_PREVIEW = pygame.Rect(490, 8, 142, 101)
# Keep the full expedition's HUD and phase caption clear.
CAMP_PREVIEW = EXPEDITION_PREVIEW.move(0, 209)
# Keep this roster in save-slot order. Older API replies may include additional saved seats.
CAMP_HEADS = ("ant", "cat", "crown", "pink_hair")
CAMP_SLOTS = {camp_adventurer_id(index + 1): index for index in range(len(CAMP_HEADS))}

# Each slot has a cooking spot at the fire and two places to take its meal.
FIRE_CENTER = (320, 190)
IDLE_SPOTS = (
    ((115, 277), (252, 217), ((185, 289), (153, 215))),
    ((290, 327), (301, 230), ((269, 290), (357, 322))),
    ((432, 225), (395, 202), ((457, 224), (447, 311))),
    ((551, 301), (356, 260), ((545, 254), (510, 324))),
)
# Scout routes leave the doorway, fire, and main foreground path open.
SCOUT_SPOTS = (
    (220, 285), (543, 285), (55, 243), (588, 243),
    (141, 329), (420, 329), (185, 243), (440, 243),
    (85, 200), (550, 200), (80, 285), (406, 285),
    (231, 329), (586, 329), (232, 200), (415, 200),
    (45, 157), (595, 157), (220, 157), (418, 157),
)
SCOUT_ROTATION_SECONDS = 6
IDLE_DURATION = {"cook": (4, 7), "eat": (3, 5), "rest": (5, 9)}
SCUFFLE_DURATION = anim6_pairs.DURATION
EST = timezone(timedelta(hours=-5))


@lru_cache(maxsize=1)
def camp_scenery():
    art = Path(__file__).with_name("art") / "dungeon_camp.png"
    day = pygame.image.load(art)
    night = day.copy()
    night.fill((85, 110, 165), special_flags=pygame.BLEND_RGB_MULT)
    return day, night


class CampLight(Enum):
    DAY = auto()
    NIGHT = auto()
    BLACKOUT = auto()


def camp_light(now):
    hour = now.astimezone(EST).hour
    if hour < 7 or hour >= 21:
        return CampLight.BLACKOUT
    if hour >= 19:
        return CampLight.NIGHT
    return CampLight.DAY


@dataclass(frozen=True)
class IdleSpot:
    x: int
    feet: int
    activity: str


class CampWanderer:
    def __init__(self, slot):
        rest, cook, meals = IDLE_SPOTS[slot]
        self.rest_spot = IdleSpot(*rest, "rest")
        self.cook_spot = IdleSpot(*cook, "cook")
        self.meal_spots = tuple(IdleSpot(*meal, "eat") for meal in meals)
        self.rng = Random(slot)
        self.position = pygame.Vector2(rest)
        self.destination = self.cook_spot
        self.speed = 27 + slot * 2
        self.facing_left = self.destination.x < self.position.x
        self.activity = "walk"
        self.remaining = 0.0
        self.age = 0.0

    def advance(self, elapsed):
        while elapsed > 0:
            if self.activity == "walk":
                target = pygame.Vector2(self.destination.x, self.destination.feet)
                offset = target - self.position
                travel = offset.length() / self.speed
                if travel > elapsed:
                    self.position += offset * (elapsed / travel)
                    self.age += elapsed
                    return
                self.position = target
                elapsed -= travel
                self.activity = self.destination.activity
                if self.activity == "cook":
                    self.facing_left = target.x > FIRE_CENTER[0]
                self.remaining = self.rng.uniform(*IDLE_DURATION[self.activity])
                self.age = 0.0
            else:
                step = min(self.remaining, elapsed)
                self.remaining -= step
                self.age += step
                elapsed -= step
                if self.remaining == 0:
                    if self.activity == "cook":
                        self.destination = self.rng.choice(self.meal_spots)
                    elif self.activity == "eat":
                        self.destination = self.rest_spot
                    else:
                        self.destination = self.cook_spot
                    self.facing_left = self.destination.x < self.position.x
                    self.activity = "walk"
                    self.age = 0.0


@lru_cache(maxsize=224)
def camp_goblin(variant, palette, class_id, facing_left):
    color = rgb565(CYD_PALETTE[palette])
    if variant == "crown":
        sprite = goblin_sprite("crown", color, class_id).copy()
        pygame.draw.polygon(sprite, "#382a24", [(9, 1), (14, 5), (18, 0), (22, 5), (27, 1),
                                                  (25, 10), (11, 10)])
        pygame.draw.polygon(sprite, "#eac052", [(11, 3), (14, 7), (18, 2), (22, 7), (25, 3),
                                                  (24, 9), (12, 9)])
        pygame.draw.rect(sprite, "#b24752", (17, 6, 3, 3))
    else:
        sprite = goblin_sprite(variant, color, class_id)
    if facing_left:
        sprite = pygame.transform.flip(sprite, True, False)
    return pygame.transform.scale(sprite, (sprite.get_width() * 3 // 2, sprite.get_height() * 3 // 2))


class CampConnection:
    def __init__(self, url):
        self.url = f"{url.rstrip('/')}/api/v1/camp"
        self.latest = (), 0.0
        self.commands = Queue(maxsize=8)
        self.stop = Event()
        self.worker = Thread(target=self.poll, daemon=True)

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *_args):
        self.stop.set()
        self.worker.join(timeout=1.2)

    def poll(self):
        next_poll = 0
        while not self.stop.is_set():
            try:
                command = self.commands.get(timeout=max(0, min(0.2, next_poll - monotonic())))
            except Empty:
                command = None
                if monotonic() < next_poll:
                    continue
            try:
                body = json.dumps(command).encode() if command else None
                request = Request(self.url, data=body, headers={"Content-Type": "application/json"})
                with urlopen(request, timeout=1) as response:
                    result = json.loads(response.read(SNAPSHOT_LIMIT))
                players = result["players"]
                if result["protocol_version"] == 1 and len(players) >= len(CAMP_HEADS):
                    self.latest = players, monotonic()
            except (OSError, ValueError, KeyError, TypeError):
                pass
            next_poll = monotonic() + 0.75


class CampGame:
    def __init__(self, trial_sprites=None, *, draw_interaction_menu=True):
        self.trial_sprites = trial_sprites or {}
        self.draw_interaction_menu = draw_interaction_menu
        self.scenery, self.night_scenery = camp_scenery()
        self.fire_canvas = pygame.Surface((320, 180), pygame.SRCALPHA)
        self.font = pygame.font.Font(None, 18)
        self.title = pygame.font.Font(None, 24)
        question = self.title.render("?", True, "#ffdf45")
        self.prompt_marker = pygame.Surface((24, 24), pygame.SRCALPHA)
        pygame.draw.circle(self.prompt_marker, "#202d35", (12, 12), 12)
        self.prompt_marker.blit(question, question.get_rect(center=(12, 12)))
        self.expedition = Expedition(self.expedition_sprite)
        from .anim4_special import sample
        self.expedition.special_sprite = sample
        self.expedition.hurt_sprite = self.anim1_hurt
        self.expedition.shot_profile = self.shot_profile
        self.expedition_canvas = pygame.Surface(EXPEDITION_SIZE)
        self.camp_canvas = pygame.Surface(SIZE)
        self.preview_canvas = pygame.Surface((136, 76))
        self.adventure_id = None
        self.expedition_open = False

        self.selected = None
        self.goblin_hits = []
        self.menu_hits = []
        self.wanderers = [CampWanderer(index) for index in range(len(CAMP_HEADS))]
        self.scuffle = ()
        self.scuffle_started = 0.0
        self.next_scuffle = 18.0
        self.pair_turn = -1
        self.last_frame = None

    def click(self, point):
        if self.adventure_id is not None:
            preview = CAMP_PREVIEW if self.expedition_open else EXPEDITION_PREVIEW
            if preview.collidepoint(point):
                self.expedition_open = not self.expedition_open
                self.selected = None
                self.goblin_hits.clear()
                self.menu_hits.clear()
                return None
        if self.expedition_open:
            return None
        if self.selected is not None and self.menu_rect.collidepoint(point):
            for rect, command in self.menu_hits:
                if rect.collidepoint(point):
                    if command is None:
                        self.selected = None
                    return command
            return None
        self.selected = next((index for rect, index in reversed(self.goblin_hits)
                              if rect.collidepoint(point)), None)
        self.menu_hits.clear()
        return None

    @property
    def menu_rect(self):
        return MENU.move(-68, 0) if self.adventure_id is not None else MENU

    def write(self, surface, text, x, y, font=None, color="#f4e3ba"):
        surface.blit((font or self.font).render(text, True, color), (x, y))

    def draw_menu(self, surface, player, connected):
        menu = self.menu_rect
        pygame.draw.rect(surface, "#202d35", menu, border_radius=7)
        pygame.draw.rect(surface, "#71806a", menu, width=1, border_radius=7)
        x, y = menu.topleft
        self.write(surface, player["name"], x + 12, y + 8, self.title)
        self.write(surface, f'Lv {player["level"]}  {player["class_name"]}  ·  {player["xp"]} XP',
                   x + 155, y + 11, color="#bfccb7")
        close = pygame.Rect(menu.right - 71, y + 5, 64, 30)
        self.draw_button(surface, close, "Close")
        self.menu_hits.append((close, None))
        lines = player["lines"] if connected else ["Reconnecting to camp"]
        for row, line in enumerate(lines):
            self.write(surface, line, x + 12, y + 39 + 14 * row)
        options = player["options"] if connected else []
        for column, (action, caption) in enumerate(options):
            left = (menu.width - 20) * column // len(options)
            right = (menu.width - 20) * (column + 1) // len(options)
            rect = pygame.Rect(x + 10 + left, menu.bottom - 35, right - left - 4, 29)
            self.draw_button(surface, rect, caption)
            self.menu_hits.append((rect, {"seat": self.selected + 1, "revision": player["revision"],
                                          "action": action}))

    def draw_button(self, surface, rect, caption):
        pygame.draw.rect(surface, "#435951", rect, border_radius=4)
        label = self.font.render(caption, True, "#fff1d0")
        surface.blit(label, label.get_rect(center=rect.center))

    def draw_training_timer(self, surface, position, caption):
        label = self.font.render(caption, True, "#fff1d0")
        badge = label.get_rect(midbottom=(position.centerx, position.top - 5)).inflate(10, 4)
        pygame.draw.rect(surface, "#202d35", badge, border_radius=4)
        surface.blit(label, label.get_rect(center=badge.center))

    def update_scuffle(self, seconds, players):
        if not isinstance(players, dict):
            players = {p.get("seat", i + 1) - 1: p for i, p in enumerate(players)}
        if self.scuffle:
            if (not 0 <= seconds - self.scuffle_started < SCUFFLE_DURATION
                    or any(index not in players or players[index]["kind"] != "camp"
                           or index == self.selected or self.wanderers[index].activity != "walk"
                           or self.wanderers[index].destination.activity == "eat"
                           for index in self.scuffle)):
                self.scuffle = ()
                self.next_scuffle = seconds + 24
            return
        if seconds < self.next_scuffle:
            return
        eligible = [(index, goblin.position) for index, goblin in enumerate(self.wanderers)
                    if index in players and players[index]["kind"] == "camp" and index != self.selected
                    and goblin.activity == "walk" and goblin.destination.activity != "eat"]
        for offset, (left, first) in enumerate(eligible):
            for right, second in eligible[offset + 1:]:
                if 54 <= abs(first.x - second.x) <= 112 and abs(first.y - second.y) <= 38:
                    self.scuffle = (left, right) if first.x < second.x else (right, left)
                    self.scuffle_started = seconds
                    self.pair_turn += 1
                    self.pair_kind = anim6_pairs.KINDS[self.pair_turn % len(anim6_pairs.KINDS)]
                    self.pair_center = (first + second) / 2
                    return

    def draw_idle_activity(self, surface, x, feet, wanderer):
        direction = -1 if wanderer.facing_left else 1
        if wanderer.activity == "cook":
            pot = pygame.Rect(x + direction * 29 - 9, feet - 15, 18, 12)
            pygame.draw.rect(surface, "#33343f", pot, border_radius=4)
            pygame.draw.ellipse(surface, "#c79457", (pot.x, pot.y - 2, pot.width, 5))
            ladle_x = pot.centerx + int(4 * sin(wanderer.age * 7))
            pygame.draw.line(surface, "#e7bd85", (x + direction * 14, feet - 23), (ladle_x, pot.y), 2)
            for offset in (0, 0.5):
                rise = (wanderer.age + offset) % 1
                pygame.draw.circle(surface, "#b3beab", (pot.centerx + int(4 * sin(rise * 5)), pot.y - 5 - int(15 * rise)), 2)
        elif wanderer.activity == "eat" or (wanderer.activity == "walk" and wanderer.destination.activity == "eat"):
            bite = int(8 * max(0, sin(wanderer.age * 5))) if wanderer.activity == "eat" else 0
            hand = (x + direction * 13, feet - 20 - bite)
            pygame.draw.line(surface, "#78a35c", (x + direction * 10, feet - 15), hand, 4)
            pygame.draw.ellipse(surface, "#dfa960", (hand[0] - 4, hand[1] - 3, 8, 6))
        elif wanderer.activity == "rest":
            age = wanderer.age
            if age < 2:
                mouth = (x + direction * 10, feet - 30)
                handle = (x + direction * (18 + round(3 * sin(age * 24))), feet - 26)
                pygame.draw.line(surface, "#6ec6d3", handle, mouth, 3)
                pygame.draw.circle(surface, "#fff3d7", mouth, 3)
                pygame.draw.circle(surface, "#ece9d2", (mouth[0] + direction * 5, mouth[1] - 4), 2)
            elif age < 3:
                drift = age - 2
                for index in range(3):
                    center = (x - direction * (18 + round(drift * 20) + index * 5),
                              feet - 13 - round(drift * 8) + index * 2)
                    pygame.draw.circle(surface, "#a4ad68", center, max(1, 6 - index - int(drift * 4)))
            else:
                rise = (age - 3) % 2
                self.write(surface, "z", x + 19 + int(3 * rise), feet - 49 - int(7 * rise), color="#bfccb7")

    def draw_training(self, surface, sprite, position, feet, seconds, class_id, facing_left):
        class_id = APPEARANCES.get(class_id, class_id)
        x = position.centerx
        direction = -1 if facing_left else 1
        hand = x + 14 * direction, feet - 23
        swing = sin(seconds * 8)
        if class_id == 7:
            echo = sprite.copy()
            echo.set_alpha(int(85 + 40 * swing))
            surface.blit(echo, position.move(24 * direction, -3))
        elif class_id == 3:
            pygame.draw.line(surface, "#9c7850", (hand[0], feet - 6), (hand[0], feet - 41), 3)
            radius = 8 + int(3 * swing)
            for spoke in range(3):
                angle = seconds * 4 + spoke * 2 * pi / 3
                point = hand[0] + int(radius * cos(angle)), feet - 42 + int(radius * sin(angle))
                pygame.draw.circle(surface, "#91d9f8", point, 2)
        elif class_id == 5:
            dx = int(5 * swing)
            shield = pygame.Rect(hand[0] - 7 + direction * dx, hand[1] - 9, 14, 19)
            pygame.draw.rect(surface, "#647e9c", shield, border_radius=4)
            pygame.draw.rect(surface, "#ebd291", shield, width=2, border_radius=4)
        else:
            length = {2: 25, 4: 10, 6: 22}.get(class_id, 17)
            angle = sin(seconds * (13 if class_id == 4 else 6)) * 1.2
            tip = hand[0] + int(length * cos(angle)) * direction, hand[1] + int(length * sin(angle))
            blade = "#8fe6ed" if class_id == 6 else "#d8d9d2" if class_id != 1 else "#c59b62"
            pygame.draw.line(surface, "#514034", (hand[0] - 3 * direction, hand[1] + 2), hand, 4)
            pygame.draw.line(surface, blade, hand, tip, 4 if class_id == 2 else 3)
            if class_id == 6:
                pygame.draw.circle(surface, "#e3b1fb", tip, 3)

    def sprite_frame(self, slot, direction, walking, seconds, class_id=None):
        key = (slot, direction, "Walking" if walking else "Idle")
        appearance = APPEARANCES.get(class_id, class_id)
        frames = self.trial_sprites.get((*key, appearance)) or self.trial_sprites.get(key)
        if frames:
            return frames[int(seconds * (10 if walking else 4)) % len(frames)]
        return None

    def recruit_sprite(self, seat, palette, class_id, facing_left, walking, seconds, height=None):
        frame = self.sprite_frame(class_id, "Left" if facing_left else "Right", walking, seconds)
        if frame is None:
            head = CAMP_HEADS[(seat - 1) % len(CAMP_HEADS)]
            frame = camp_goblin(head, palette, class_id, facing_left)
            if height is None:
                return frame
        if height is None:
            height = CAMP_SPRITE_HEIGHT
        size = (max(1, round(height * frame.get_width() / frame.get_height())), height)
        return pygame.transform.scale(frame, size)

    def anim1_hurt(self, member, seconds, progress):
        from .anim1_hurt import embedded
        frames = self.trial_sprites.get((member.class_id, "Right", "Hurt")) or embedded(member.class_id)
        if frames and member.adventurer_id.startswith("camp-recruit-"):
            frame = frames[int(progress * len(frames))]
            return pygame.transform.scale(frame, (round(19 * frame.get_width() / frame.get_height()), 19))
        return self.expedition_sprite(member, 1, False, seconds)

    def shot_profile(self, member, seconds, phase):
        from .anim5_projectiles import profile
        actor = CAMP_SLOTS.get(member.adventurer_id, member.class_id)
        return profile(self.trial_sprites, actor, seconds, phase)

    def expedition_sprite(self, member, facing, walking, seconds, *, attack=None):
        from .anim2_attacks import select as anim2_select
        slot = CAMP_SLOTS.get(member.adventurer_id)
        direction = "Left" if facing == -1 else "Right"
        if slot is None:
            if not member.adventurer_id.startswith("camp-recruit-"):
                return None
            seat = int(member.adventurer_id.rsplit("-", 1)[1])
            frames = anim2_select(self.trial_sprites, (member.class_id, direction, "Attack"), seconds, attack)
            if attack is not None and frames:
                frame = frames[int(attack * len(frames))]
                return pygame.transform.scale(frame, (round(19 * frame.get_width() / frame.get_height()), 19))
            sprite = self.recruit_sprite(seat, member.palette or 0, member.class_id,
                                         facing == -1, walking, seconds, 19)
        else:
            key = (slot, direction, "Attack")
            appearance = APPEARANCES.get(member.class_id, member.class_id)
            frames = self.trial_sprites.get((*key, appearance)) or anim2_select(self.trial_sprites, key, seconds, attack)
            if attack is not None and frames:
                frame = frames[int(attack * len(frames))]
            else:
                frame = self.sprite_frame(slot, direction, walking, seconds, member.class_id)
                if frame is None:
                    frame = camp_goblin(CAMP_HEADS[slot], member.palette or 0, member.class_id, facing == -1)
            # The expedition canvas is half the width of the playable display.
            sprite = pygame.transform.scale(frame, (frame.get_width() // 2, frame.get_height() // 2))
        if attack is not None and not frames:
            lean = (0, 10, 17, -12, -22, -14, -6, 0)[int(attack * 8)]
            sprite = pygame.transform.rotate(sprite, facing * lean)
        return sprite

    def draw(self, surface, seconds, players, connected, snapshot=None, expedition_age=0, *, night=False,
             expedition_open=None):
        adventure_id = snapshot.adventure_id if snapshot is not None else None
        if adventure_id != self.adventure_id:
            self.adventure_id = adventure_id
            self.expedition_open = False
        if expedition_open is not None:
            self.expedition_open = expedition_open and snapshot is not None
        if snapshot is not None:
            self.expedition.draw(self.expedition_canvas, seconds, snapshot, expedition_age)
        if self.expedition_open:
            self.draw_camp(self.camp_canvas, seconds, players, connected, night=night)
            pygame.transform.scale(self.expedition_canvas, SIZE, surface)
            self.draw_preview(surface, self.camp_canvas, CAMP_PREVIEW, "Camp")
        else:
            self.draw_camp(surface, seconds, players, connected, night=night)
            if snapshot is not None:
                self.draw_preview(surface, self.expedition_canvas, EXPEDITION_PREVIEW, "Expedition")

    def draw_preview(self, surface, scene, frame, caption):
        pygame.draw.rect(surface, "#202d35", frame, border_radius=4)
        pygame.draw.rect(surface, "#d6bb75", frame, width=1, border_radius=4)
        self.write(surface, caption, frame.x + 7, frame.y + 4)
        pygame.transform.scale(scene, self.preview_canvas.get_size(), self.preview_canvas)
        surface.blit(self.preview_canvas, (frame.x + 3, frame.y + 22))

    def draw_clearing(self, surface, seconds, night):
        surface.blit(self.night_scenery if night else self.scenery, (0, 0))
        self.fire_canvas.fill((0, 0, 0, 0))
        Camp.draw_fire(self.fire_canvas, seconds)
        surface.blit(self.fire_canvas, (282, 131), (115, 88, 77, 68))

    def draw_camp(self, surface, seconds, players, connected, *, night=False):
        self.draw_clearing(surface, seconds, night)
        self.goblin_hits = []
        self.menu_hits = []
        elapsed = max(0.0, seconds - self.last_frame) if self.last_frame is not None else 0.0
        self.last_frame = seconds
        if not connected or not players or self.expedition_open:
            self.scuffle = ()
            self.next_scuffle = seconds + 18
        if not players:
            self.write(surface, "Connecting to camp", 14, 12)
            return

        players_by_slot = {player.get("seat", index + 1) - 1: player for index, player in enumerate(players)}
        selected = players_by_slot.get(self.selected)
        if self.selected is not None and (selected is None or selected["kind"] in ("training", "expedition")):
            self.selected = None

        self.update_scuffle(seconds, players_by_slot)
        poses = []
        timers = []
        prompts = []
        for index, wanderer in enumerate(self.wanderers):
            if index not in players_by_slot or players_by_slot[index]["kind"] in ("expedition", "captive", "rescue"):
                continue
            if players_by_slot[index]["kind"] != "training" and index not in self.scuffle:
                wanderer.advance(elapsed)
            x, feet = map(round, wanderer.position)
            poses.append((feet, x, index))
        for feet, x, index in sorted(poses):
            player = players_by_slot[index]
            wanderer = self.wanderers[index]
            facing_left = wanderer.facing_left
            training = player["kind"] == "training"
            lift = 0
            if index in self.scuffle:
                facing_left = index == self.scuffle[1]
                x, feet, lift, action, phase = anim6_pairs.pose(
                    self.pair_kind, seconds - self.scuffle_started, facing_left,
                    wanderer.position, self.pair_center)
            elif not training and wanderer.activity == "walk":
                lift = (0, 1, 2, 1)[int(wanderer.age * 10) % 4]
            sprite = camp_goblin(CAMP_HEADS[index], player["palette"], player["class_id"], facing_left)
            walking = not training and index not in self.scuffle and wanderer.activity == "walk"
            direction = "Front"
            if training or index in self.scuffle or wanderer.activity == "cook":
                direction = "Left" if facing_left else "Right"
            frame = self.sprite_frame(index, direction, walking, wanderer.age if walking else seconds,
                                      player["class_id"])
            if index in self.scuffle and action:
                key = (index, direction, action)
                appearance = APPEARANCES.get(player["class_id"], player["class_id"])
                frames = self.trial_sprites.get((*key, appearance)) or self.trial_sprites.get(key)
                if frames:
                    frame = frames[int(phase * len(frames))]
            if frame is not None:
                sprite = frame
                if walking:
                    lift = 0
            if not training and wanderer.activity == "rest" and wanderer.age >= 2:
                sprite = pygame.transform.scale(sprite, (sprite.get_width(), sprite.get_height() - 7))
            position = sprite.get_rect(midbottom=(x, feet - lift))
            pygame.draw.ellipse(surface, "#3d4336" if not night else "#18242b",
                                (x - 15, feet - 3, 30, 7))
            if index == self.selected:
                pygame.draw.ellipse(surface, "#f1ca78", (x - 20, feet - 6, 40, 12), width=2)
            surface.blit(sprite, position)
            if training:
                self.draw_training(surface, sprite, position, feet, seconds, player["class_id"], facing_left)
                status = player["lines"][0] if connected else "Reconnecting to camp"
                timers.append((position, status.removeprefix("Training · ")))
            elif index not in self.scuffle:
                self.draw_idle_activity(surface, x, feet, wanderer)
                if player["kind"] in ("result", "evolution"):
                    prompts.append(self.prompt_marker.get_rect(midbottom=(position.centerx, position.top - 5)))
            label = self.font.render(player["name"], True, "#fff1d0")
            badge = label.get_rect(midtop=(x, feet + 3)).inflate(10, 4)
            pygame.draw.rect(surface, "#202d35", badge, border_radius=4)
            surface.blit(label, label.get_rect(center=badge.center))
            if not training:
                self.goblin_hits.append((position.union(badge).inflate(8, 6), index))

        scouts = sorted(slot for slot, player in players_by_slot.items()
                        if slot >= len(CAMP_HEADS) and player["kind"] not in ("expedition", "captive", "rescue"))
        capacity = len(SCOUT_SPOTS)
        # Advance one spot at a time so the other scouts keep their routes.
        offset = int(seconds // SCOUT_ROTATION_SECONDS) if len(scouts) > capacity else 0
        for index in range(offset, offset + min(len(scouts), capacity)):
            slot = scouts[index % len(scouts)]
            player = players_by_slot[slot]
            center, feet = SCOUT_SPOTS[index % capacity]
            sprite, position, activity = anim3_solo.pose(self, player, slot, center, feet, seconds)
            position.clamp_ip(surface.get_rect().inflate(-4, -4))
            x = position.centerx
            pygame.draw.ellipse(surface, "#3d4336" if not night else "#18242b",
                                (x - 15, feet - 3, 30, 7))
            if slot == self.selected:
                pygame.draw.ellipse(surface, "#f1ca78", (x - 20, feet - 6, 40, 12), width=2)
            if activity:
                anim3_solo.prop(surface, x, feet, *activity)
            surface.blit(sprite, sprite.get_rect(midbottom=position.midbottom))
            self.goblin_hits.append((position.inflate(4, 4), slot))

        if self.scuffle:
            anim6_pairs.effect(surface, self.pair_kind, seconds - self.scuffle_started, self.pair_center)
        for position, caption in timers:
            self.draw_training_timer(surface, position, caption)
        for marker in prompts:
            surface.blit(self.prompt_marker, marker)

        if self.selected is not None and self.draw_interaction_menu:
            self.draw_menu(surface, players_by_slot[self.selected], connected)


def run(windowed=False, api_url=DEFAULT_API_URL, sprite_pack=None):
    pygame.display.init()
    pygame.font.init()
    try:
        screen = pygame.display.set_mode((960, 540) if windowed else (0, 0),
                                         0 if windowed else pygame.FULLSCREEN)
        pygame.display.set_caption("Goblin Village")
        trial_sprites = None
        if sprite_pack is not None:
            from .camp_sprite_trial import load_camp_sprites
            try:
                trial_sprites = load_camp_sprites(sprite_pack)
            except (OSError, ValueError, pygame.error) as exc:
                raise SystemExit(f"Could not load goblin sprite pack: {exc}") from exc
        game = CampGame(trial_sprites)
        scene = pygame.Surface(SIZE).convert()
        scaled = pygame.Surface(screen.get_size()).convert()
        clock = pygame.time.Clock()
        pygame.mouse.set_visible(windowed)
        blanked = False
        with CampConnection(api_url) as connection, Poller(api_url) as expeditions:
            while True:
                light = camp_light(datetime.now(EST))
                blackout = light is CampLight.BLACKOUT
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        return
                    if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                        if blackout:
                            return
                        if game.expedition_open:
                            game.click(CAMP_PREVIEW.center)
                        elif game.selected is not None:
                            game.selected = None
                        else:
                            return
                        continue
                    if blackout or blanked:
                        continue
                    if event.type == pygame.FINGERDOWN:
                        point = (event.x * SIZE[0], event.y * SIZE[1])
                    elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and not getattr(event, "touch", False):
                        point = tuple(value * logical / actual for value, logical, actual in
                                      zip(event.pos, SIZE, screen.get_size()))
                    else:
                        continue
                    command = game.click(point)
                    if command is not None and not connection.commands.full():
                        connection.commands.put_nowait(command)
                if blackout:
                    if not blanked:
                        screen.fill("black")
                        pygame.display.flip()
                        pygame.mouse.set_visible(False)
                        game.last_frame = None
                        blanked = True
                    clock.tick(4)
                    continue
                if blanked:
                    pygame.mouse.set_visible(windowed)
                    blanked = False
                players, received = connection.latest
                snapshot, expedition_received = expeditions.latest
                now = monotonic()
                game.draw(scene, pygame.time.get_ticks() / 1000, players, now - received < 4,
                          snapshot, max(0, now - expedition_received), night=light is CampLight.NIGHT)
                pygame.transform.scale(scene, screen.get_size(), scaled)
                screen.blit(scaled, (0, 0))
                pygame.display.flip()
                clock.tick(FPS)
    finally:
        pygame.font.quit()
        pygame.display.quit()
