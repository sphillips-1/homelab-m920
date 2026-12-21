"""Display-only pixel-art camp and expedition scenes."""

import json
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite, sin
from pathlib import Path
from random import Random
from threading import Event, Thread
from time import monotonic
from urllib.request import urlopen

import pygame

from . import camp_classes, dungeon, dungeon_display

SIZE = (320, 180)
FPS = 30
DEFAULT_API_URL = "http://127.0.0.1:8000"
ACTIVE_PHASES = ("journey", "encounter", "boss", "return")
SNAPSHOT_LIMIT = 1024 * 1024
ARRIVAL_SECONDS = 1.5
NOTICE_SECONDS = 4.0
FORMATION = ((0, 0), (-26, 5), (-46, -4), (-65, 2), (-83, -5), (-99, 6))
PARTY_COLORS = ("#5ba2aa", "#c77964", "#ad91c2", "#a7aa67", "#d7a470", "#7da4ce")
BOSS_LUNGE = (0, -5, -8, 52, 88, 55, 23, 0)
BOSS_LIFT = (0, 0, 1, 6, 3, 1, 0, 0)
CYD_PALETTE = (0xD5C9, 0xBBD1, 0x5DCE, 0x8CB5, 0xFD46, 0xAAB8, 0x5CBA, 0xD328)
GOBLIN_ART = json.loads(Path(__file__).with_name("goblin-v1.json").read_text(encoding="utf-8"))


def rgb565(color):
    return ((color >> 11) * 255 // 31, ((color >> 5) & 63) * 255 // 63, (color & 31) * 255 // 31)


@dataclass(frozen=True)
class PartyMember:
    adventurer_id: str
    level: int
    name: str | None = None
    variant: str | None = None
    palette: int | None = None
    class_id: int = 1


@dataclass(frozen=True)
class Snapshot:
    destination: str
    phase: str
    progress: int
    remaining: int
    boss_won: bool | None
    event: str | None
    level: int
    adventure_id: str = ""
    party: tuple[PartyMember, ...] = ()
    party_size: int = 1
    loot_multiplier: float = 1.0
    tribe: bool = False
    required_party_size: int | None = None


def read_party(adventure):
    members = adventure.get("party")
    party_size = adventure.get("party_size", 1)
    loot_multiplier = adventure.get("loot_multiplier", 1)
    if (
        type(party_size) is not int or party_size < 1
        or type(loot_multiplier) not in (float, int) or not 1 <= loot_multiplier <= 1_000_000_000
        or not isfinite(loot_multiplier)
    ):
        raise ValueError("Invalid party size or loot multiplier")
    if members is None and party_size == 1:
        return (), party_size, float(loot_multiplier)
    if not isinstance(members, list) or len(members) != party_size:
        raise ValueError("Invalid party roster")
    roster, seen = [], set()
    for member in members:
        if not isinstance(member, dict):
            raise ValueError("Invalid party member")
        member_id, level, name = member.get("adventurer_id"), member.get("level"), member.get("name")
        if (
            not isinstance(member_id, str) or not member_id or member_id in seen
            or type(level) is not int or not 1 <= level <= dungeon.LEVEL_CAP
            or (name is not None and not isinstance(name, str))
        ):
            raise ValueError("Invalid party member")
        seen.add(member_id)
        variant, palette = member.get("variant"), member.get("palette")
        if variant not in ("ant", "cat") or type(palette) is not int or not 0 <= palette < len(CYD_PALETTE):
            variant, palette = None, None
        class_id = member.get("class_id", 1)
        if type(class_id) is not int or not 1 <= class_id <= 255:
            class_id = 1
        roster.append(PartyMember(member_id, level, name[:24] if name else None, variant, palette, class_id))
    return tuple(roster), party_size, float(loot_multiplier)


def read_snapshot(api_url):
    with urlopen(f"{api_url.rstrip('/')}/api/v1/adventures/current", timeout=1) as response:
        body = response.read(SNAPSHOT_LIMIT + 1)
    if len(body) > SNAPSHOT_LIMIT:
        raise ValueError("Expedition display response too large")
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("protocol_version") != 1:
        raise ValueError("Unsupported expedition display response")
    return parse_snapshot(data["adventure"])


def parse_snapshot(adventure):
    if adventure is None:
        return None
    if not isinstance(adventure, dict):
        raise ValueError("Invalid expedition snapshot")
    if adventure["phase"] == "complete":
        return None
    adventure_id, destination = adventure["id"], adventure["destination_id"]
    phase = adventure["phase"]
    progress, remaining, level = (adventure[key] for key in ("progress_percent", "remaining_seconds", "level"))
    boss_won, event = adventure["boss_won"], adventure["event"]
    if (
        not isinstance(adventure_id, str) or not adventure_id
        or not isinstance(destination, str) or not destination
        or phase not in ACTIVE_PHASES
        or any(type(value) is not int for value in (progress, remaining, level))
        or not 0 <= progress <= 100 or remaining < 0 or not 1 <= level <= dungeon.LEVEL_CAP
        or (boss_won is not None and type(boss_won) is not bool)
        or (event is not None and not isinstance(event, str))
    ):
        raise ValueError("Invalid expedition snapshot")
    roster, party_size, multiplier = read_party(adventure)
    return Snapshot(destination, phase, progress, remaining, boss_won, event, level,
                    adventure_id, roster, party_size, multiplier, bool(adventure.get("tribe_rules")),
                    adventure.get("required_party_size"))


class Poller:
    def __init__(self, api_url):
        self.api_url = api_url
        self.latest = None, 0.0
        self.stop = Event()
        self.worker = Thread(target=self.poll, name="cyd-display-api", daemon=True)

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *_args):
        self.stop.set()
        self.worker.join(timeout=1.1)

    def poll(self):
        while not self.stop.is_set():
            try:
                self.latest = read_snapshot(self.api_url), monotonic()
            except (OSError, TypeError, ValueError, KeyError):
                # Preserve the last valid picture through transient API or LAN failures.
                pass
            self.stop.wait(1)


def pine(surface, x, y, height, shade):
    width = height // 3
    pygame.draw.rect(surface, "#282635", (x - 2, y - height // 3, 4, height // 3))
    for offset in (0, height // 5, height // 2):
        tip = y - height + offset
        pygame.draw.polygon(surface, shade, [(x, tip), (x - width, tip + width), (x + width, tip + width)])


def tent(surface, x, y, cloth, trim):
    pygame.draw.ellipse(surface, "#26332f", (x - 9, y + 33, 83, 12))
    pygame.draw.polygon(surface, cloth, [(x, y + 38), (x + 21, y), (x + 54, y + 3), (x + 70, y + 39)])
    pygame.draw.polygon(surface, trim, [(x, y + 38), (x + 21, y), (x + 41, y + 38)])
    pygame.draw.polygon(surface, "#241e32", [(x + 12, y + 38), (x + 22, y + 16), (x + 32, y + 38)])
    pygame.draw.line(surface, "#e0aa72", (x + 21, y), (x + 41, y + 38))
    pygame.draw.line(surface, "#ccb592", (x + 53, y + 7), (x + 76, y + 43))


def background():
    surface = pygame.Surface(SIZE)
    bands = ("#17243c", "#1b2c46", "#253752", "#324360", "#3f4d67")
    for index, color in enumerate(bands):
        pygame.draw.rect(surface, color, (0, 15 * index, 320, 15))
    rng = Random(24)
    for _ in range(64):
        x, y = rng.randrange(320), rng.randrange(66)
        pygame.draw.rect(surface, rng.choice(("#8d929a", "#cbbf9b", "#596b88")), (x, y, 1, 1))
    pygame.draw.circle(surface, "#f0d5a4", (244, 31), 12)
    pygame.draw.circle(surface, "#d4b992", (249, 27), 3)
    pygame.draw.circle(surface, "#dcc39c", (239, 34), 2)
    pygame.draw.polygon(surface, "#4e5970", [
        (0, 58), (25, 40), (48, 56), (69, 49), (101, 74), (148, 44), (182, 65),
        (222, 56), (279, 78), (310, 51), (319, 52), (319, 105), (0, 105),
    ])
    pygame.draw.rect(surface, "#263e42", (0, 83, 320, 97))
    for x in range(-5, 340, 13):
        pine(surface, x, rng.randrange(101, 114), rng.randrange(23, 62),
             rng.choice(("#21363f", "#293c42", "#33494b")))
    pygame.draw.polygon(surface, "#3f5142", [(0, 124), (70, 110), (219, 108), (319, 124), (319, 179), (0, 179)])
    pygame.draw.ellipse(surface, "#53624b", (32, 111, 259, 60))
    pygame.draw.polygon(surface, "#696b53", [(155, 113), (188, 112), (208, 128), (220, 151),
                                             (287, 179), (200, 179), (162, 154), (151, 128)])
    for _ in range(155):
        x, y = rng.randrange(320), rng.randrange(125, 180)
        pygame.draw.rect(surface, rng.choice(("#525c45", "#768069", "#404c41")), (x, y, rng.randrange(1, 4), 1))
    tent(surface, 42, 89, "#ad584c", "#803f4d")
    tent(surface, 225, 85, "#b28358", "#80584a")
    for x, y in [(26, 145), (62, 150), (267, 151), (290, 145)]:
        pygame.draw.rect(surface, "#64503f", (x, y, 13, 8))
        pygame.draw.line(surface, "#8e6b48", (x, y), (x + 12, y))
        pygame.draw.line(surface, "#493b38", (x + 3, y + 3), (x + 9, y + 6))
    return surface


def goblin(surface, x, y, step, shirt):
    """Draw one goblin with an alternating walking frame."""
    pygame.draw.ellipse(surface, "#39443b", (x - 9, y - 3, 19, 5))
    pygame.draw.rect(surface, "#322539", (x - 6, y - 5 + step, 5, 5))
    pygame.draw.rect(surface, "#322539", (x + 1, y - 5 - step, 5, 5))
    pygame.draw.rect(surface, shirt, (x - 7, y - 15, 14, 10))
    pygame.draw.rect(surface, "#517850", (x - 5, y - 25, 11, 10))
    pygame.draw.polygon(surface, "#749653", [(x - 5, y - 22), (x - 11, y - 26), (x - 5, y - 17)])
    pygame.draw.polygon(surface, "#749653", [(x + 5, y - 22), (x + 11, y - 26), (x + 5, y - 17)])
    pygame.draw.rect(surface, "#b0c469", (x - 5, y - 23, 11, 5))
    for eye in (x - 3, x + 3):
        pygame.draw.rect(surface, "#261c2c", (eye, y - 21, 2, 2))
    pygame.draw.rect(surface, "#63894f", (x - 8, y - 12 + step, 3, 5))
    pygame.draw.rect(surface, "#63894f", (x + 6, y - 12 - step, 3, 5))


class Camp:
    def __init__(self):
        self.scenery = background()

    def draw(self, surface, seconds):
        surface.blit(self.scenery, (0, 0))
        goblin(surface, 80 + int(sin(seconds * 0.33) * 25), 150, int(seconds * 5) % 2, "#794454")
        goblin(surface, 217 + int(sin(seconds * 0.42) * 20), 139, int(seconds * 5 + 1) % 2, "#a4775c")
        self.draw_fire(surface, seconds)
        goblin(surface, 176, 154, int(seconds * 2) % 2, "#995c45")

    @staticmethod
    def draw_fire(surface, seconds):
        pygame.draw.ellipse(surface, "#645946", (119, 126, 69, 29))
        pygame.draw.ellipse(surface, "#928263", (136, 134, 34, 13))
        pygame.draw.line(surface, "#533d3a", (143, 143), (164, 137), 3)
        pygame.draw.line(surface, "#533d3a", (143, 138), (162, 143), 3)
        flicker = int(sin(seconds * 17) * 4)
        pygame.draw.polygon(surface, "#b74f42", [(143, 141), (148, 125), (152, 130),
                                                  (157 + flicker, 119), (165, 140)])
        pygame.draw.polygon(surface, "#f6ae58", [(147, 141), (154, 126 - flicker), (160, 141)])
        pygame.draw.polygon(surface, "#f5dc8d", [(151, 141), (156, 134), (158, 141)])
        for i in range(6):
            phase = (seconds * (17 + i) + i * 5) % 38
            x = 151 + int(sin(phase / 8 + i) * 3) + i
            pygame.draw.rect(surface, "#e9ad66" if phase < 20 else "#9b7c61",
                             (x, 128 - int(phase), 1, 1))


def forest_layers():
    """Build repeatable transparent strips once, outside the render loop."""
    rng = Random(41)
    layers = []
    for floor, spacing, bounds, colors in (
        (105, 18, (28, 54), ("#315259", "#36585c")),
        (128, 30, (49, 83), ("#28464a", "#32534e")),
    ):
        strip = pygame.Surface(SIZE, pygame.SRCALPHA)
        for x in range(0, SIZE[0], spacing):
            tree = pygame.Surface((90, 110), pygame.SRCALPHA)
            pine(tree, 45, 100, rng.randint(*bounds), rng.choice(colors))
            left, top = x - 45 + rng.randrange(9), floor - 100
            for offset in (-SIZE[0], 0, SIZE[0]):
                strip.blit(tree, (left + offset, top))
        layers.append(strip)
    return layers


@lru_cache(maxsize=112)
def goblin_sprite(variant, color, class_id):
    width, height = GOBLIN_ART["width"], GOBLIN_ART["height"]
    sprite = pygame.Surface((width, height), pygame.SRCALPHA)
    cloth = pygame.Color(*color) if isinstance(color, tuple) else pygame.Color(color)
    trim = tuple((component + 255) // 2 for component in (cloth.r, cloth.g, cloth.b))
    appearance = camp_classes.APPEARANCES.get(class_id, class_id)
    layers = (GOBLIN_ART["base"], GOBLIN_ART["heads"].get(variant, ()),
              GOBLIN_ART["classes"].get(str(appearance), ()))
    for layer in layers:
        for x, y, w, h, paint in layer:
            pygame.draw.rect(sprite, cloth if paint == -1 else trim if paint == -2 else paint, (x, y, w, h))
    return sprite


def draw_adventurer(surface, x, y, stride, facing=1, color="#5ba2aa", variant=None, class_id=1):
    if variant in GOBLIN_ART["heads"]:
        sprite = goblin_sprite(variant, color, class_id)
        if facing == -1:
            sprite = pygame.transform.flip(sprite, True, False)
        surface.blit(sprite, (x - 18, y - 35 - abs(stride)))
        return
    pygame.draw.ellipse(surface, "#26393a", (x - 11, y + 1, 24, 5))
    pygame.draw.rect(surface, "#354159", (x - 6, y - 5 + stride, 5, 6))
    pygame.draw.rect(surface, "#354159", (x + 2, y - 5 - stride, 5, 6))
    pygame.draw.rect(surface, color, (x - 7, y - 17, 15, 12))
    pygame.draw.rect(surface, "#b77a54", (x - 10 * facing - 2, y - 15, 5, 10))
    pygame.draw.rect(surface, "#e1ae84", (x - 5, y - 26, 11, 10))
    pygame.draw.rect(surface, "#3b364c", (x - 7, y - 29, 14, 6))
    pygame.draw.rect(surface, "#3b364c", (x + 3 * facing, y - 22, 2, 2))
    pygame.draw.line(surface, "#dbc491", (x + 7 * facing, y - 9), (x + 14 * facing, y - 21), 2)


class PartyPresentation:
    """Track local animation time for members who appear in successive snapshots."""

    def __init__(self):
        self.snapshot = None
        self.arrivals = {}
        self.notice = None
        self.members = ()
        self.recent = ()

    def update(self, snapshot, seconds):
        if snapshot is self.snapshot:
            return
        members = snapshot.party or (PartyMember("", snapshot.level),)
        same_expedition = self.snapshot is not None and self.snapshot.adventure_id == snapshot.adventure_id
        if same_expedition:
            previous = {member.adventurer_id for member in self.members}
            arrivals = [(index, member) for index, member in enumerate(members) if member.adventurer_id not in previous]
            self.arrivals = {member_id: start for member_id, start in self.arrivals.items()
                             if seconds - start < ARRIVAL_SECONDS}
            if arrivals:
                self.recent = tuple(arrivals[-len(FORMATION) + 1:])
                self.arrivals.update((member.adventurer_id, seconds) for _, member in self.recent)
                rank, newest = arrivals[-1]
                message = (f"{newest.name or f'Adventurer {rank + 1}'} joined" if len(arrivals) == 1
                           else f"{len(arrivals)} adventurers joined")
                self.notice = message, seconds
        else:
            self.arrivals.clear()
            self.notice = None
            self.recent = ()
        self.members = members
        self.snapshot = snapshot

    def visible(self, seconds):
        active = [(index, member) for index, member in self.recent
                  if seconds - self.arrivals.get(member.adventurer_id, -ARRIVAL_SECONDS) < ARRIVAL_SECONDS]
        newcomers = {member.adventurer_id for _, member in active}
        steady = [(index, member) for index, member in enumerate(self.members[:len(FORMATION)])
                  if member.adventurer_id not in newcomers]
        return steady[:len(FORMATION) - len(active)] + active

    def banner(self, seconds):
        if self.notice is not None:
            message, start = self.notice
            if seconds - start < NOTICE_SECONDS:
                return message
        return None


class Expedition:
    def __init__(self, party_sprite=None):
        self.landscape = False
        self.party_sprite = party_sprite
        self.hurt_sprite = None
        self.special_sprite = None
        self.shot_profile = None
        self.layers = forest_layers()
        self.backdrop = pygame.Surface(SIZE)
        self.backdrop.fill("#789995")
        pygame.draw.circle(self.backdrop, "#cde0a9", (251, 36), 19)
        pygame.draw.polygon(self.backdrop, "#638980", [
            (0, 81), (28, 70), (72, 54), (110, 80), (155, 61), (205, 90), (257, 65),
            (319, 76), (319, 140), (0, 140),
        ])
        self.font = pygame.font.Font(None, 16)
        self.title_font = pygame.font.Font(None, 22)
        self.party = PartyPresentation()
        self.phase_key = None
        self.phase_started = 0
        self.corridor_distance = 0.0
        self.corridor_frame = None

    @lru_cache(maxsize=128)
    def label(self, content, emphasized=False):
        font = self.title_font if emphasized else self.font
        return font.render(content, False, "#f2e5bc")

    def write(self, surface, content, x, y, emphasized=False):
        surface.blit(self.label(content, emphasized), (x, y))

    def write_right(self, surface, content, right, y):
        label = self.label(content)
        surface.blit(label, (right - label.get_width(), y))

    def draw_party(self, surface, seconds, hero_x, stride, phase, target=(235, 120)):
        from .anim5_projectiles import draw as draw_shot
        shots = []
        from .anim1_hurt import reaction
        from .anim4_special import DATA
        tribe = self.party.snapshot.tribe
        if tribe:
            members = list(enumerate(self.party.members))
            columns = min(5 if self.landscape else 11, len(members))
            row_height = 4 if self.landscape else 8
            formation = [(12 * (index % columns - columns + 1),
                          -row_height * (index // columns) - (6 * (index % 2) if self.landscape else 0))
                         for index, _ in members]
            poses = zip(reversed(members), reversed(formation))
        else:
            poses = reversed(list(zip(self.party.visible(seconds), FORMATION)))
        for (index, member), (offset_x, offset_y) in poses:
            x = hero_x + offset_x
            step = stride if index % 2 == 0 else -stride
            walking = phase in ("journey", "return")
            cycle = (seconds * 8 - index) % len(BOSS_LUNGE)
            beat = int(cycle)
            fighting = phase in ("boss", "skirmish")
            progress_in_clip = cycle / len(BOSS_LUNGE)
            shot = (self.shot_profile(member, seconds, progress_in_clip)
                    if tribe and fighting and self.shot_profile else None)
            arriving = False
            if member.adventurer_id in self.party.arrivals:
                age = seconds - self.party.arrivals[member.adventurer_id]
                arriving = age < ARRIVAL_SECONDS
            if arriving and not (self.special_sprite and tribe and index and (member.class_id, "Summon") in DATA):
                remaining = 1 - age / ARRIVAL_SECONDS
                x -= int((x + 15) * remaining * remaining)
                step = (-1, 0, 1, 0)[int(seconds * 12) % 4]
                walking = True
                fighting = False
            elif fighting and shot:
                step = 0
            elif fighting:
                lunge = BOSS_LUNGE[beat] if phase == "boss" else BOSS_LUNGE[beat] * 2 // 3
                x += lunge // 3 if self.landscape else lunge
                step = BOSS_LIFT[beat]
            feet = (dungeon_display.COMBAT_GROUND_Y if tribe else 146) + offset_y
            sprite = None
            hit = reaction(seconds, phase, index, len(members)) if tribe and fighting and self.hurt_sprite else None
            special = self.special_sprite(member.class_id, phase, seconds, seconds - self.phase_started,
                             index, len(members), age if arriving else None) if self.special_sprite and tribe and index else None
            if special is not None:
                sprite = special
                x = hero_x + offset_x
                feet += round(5 * sprite.get_width() / 100)
                step = 0
                fighting = False
            elif hit:
                progress, recoil = hit
                x = hero_x + offset_x - recoil
                step = 0
                sprite = self.hurt_sprite(member, seconds, progress)
            elif self.party_sprite:
                if fighting:
                    sprite = self.party_sprite(member, 1, False, seconds, attack=cycle / len(BOSS_LUNGE))
                else:
                    sprite = self.party_sprite(member, 1, walking, seconds)
            if tribe and index and sprite is None:
                scout = pygame.Surface((40, 43), pygame.SRCALPHA)
                color = rgb565(CYD_PALETTE[member.palette]) if member.palette is not None else PARTY_COLORS[0]
                draw_adventurer(scout, 20, 40, step, 1, color, member.variant, member.class_id)
                sprite = pygame.transform.scale(scout, (17, 19))
            if sprite is not None:
                lift = abs(step) if fighting or (tribe and index and walking) else 0
                surface.blit(sprite, sprite.get_rect(midbottom=(x, feet - lift)))
            else:
                color = (rgb565(CYD_PALETTE[member.palette]) if member.palette is not None
                         else PARTY_COLORS[index % len(PARTY_COLORS)])
                draw_adventurer(surface, x, feet, step, 1, color, member.variant, member.class_id)
            if fighting and shot:
                release_time = seconds - progress_in_clip + shot[2]
                interrupted = self.hurt_sprite and reaction(release_time, phase, index, len(members))
                arrived = self.party.arrivals.get(member.adventurer_id)
                if not interrupted and (arrived is None or release_time >= arrived + ARRIVAL_SECONDS):
                    shots.append((shot, progress_in_clip, (hero_x + offset_x + 12, feet - 11)))
            elif fighting and beat == 4:
                trail = "#85e5f4" if member.class_id in (3, 7) else "#f6d181"
                y = feet - 26
                pygame.draw.lines(surface, trail, False,
                                  [(x + 14, y + 2), (x + 25, y - 5),
                                   (x + 31, y), (x + 28, y + 9)], width=2)

        for shot, progress_in_clip, origin in shots:
            draw_shot(surface, shot, progress_in_clip, origin, target)

    def roster_label(self):
        members = self.party.members
        labels = []
        for index, member in enumerate(members[:len(FORMATION)]):
            label = member.name or f"#{index + 1}"
            if not self.party.snapshot.tribe:
                label += f" Lv {member.level}"
            remaining = len(members) - index - 1
            suffix = f"  +{remaining} more" if remaining else ""
            candidate = " / ".join((*labels, label)) + suffix
            if self.font.size(candidate)[0] > 286:
                break
            labels.append(label)
        remaining = len(members) - len(labels)
        return " / ".join(labels) + (f"  +{remaining} more" if remaining else "")

    def draw_landscape(self, surface, distance):
        surface.blit(self.backdrop, (0, 0))
        for layer, speed in zip(self.layers, (0.4, 0.9)):
            x = int(distance * speed) % SIZE[0]
            surface.blit(layer, (-x, 0))
            surface.blit(layer, (SIZE[0] - x, 0))
        pygame.draw.rect(surface, "#496550", (0, 128, 320, 52))
        pygame.draw.rect(surface, "#797352", (0, 135, 320, 20))
        pygame.draw.rect(surface, "#8b8059", (0, 137, 320, 2))
        for i in range(17):
            x = (i * 31 - int(distance)) % 320
            y = 141 + i * 17 % 13
            pygame.draw.line(surface, "#918261", (x, y), (x + 3, y))
        for i in range(23):
            x = (i * 19 - int(distance)) % 320
            y = 158 + i * 7 % 13
            pygame.draw.line(surface, "#60805c", (x, y), (x + 3, y - 2))

    def draw_encounter(self, surface, seconds, event):
        sparkle = int(seconds * 10) % 5
        kind = (event or "").lower().replace("_", " ")
        if kind == "ancient shrine":
            pygame.draw.rect(surface, "#38484b", (204, 144, 35, 6))
            pygame.draw.polygon(surface, "#647472", [(209, 144), (212, 121), (221, 115),
                                                      (230, 121), (234, 144)])
            pygame.draw.polygon(surface, "#b8c888", [(221, 125), (226, 131), (221, 138), (216, 131)])
        elif kind == "abandoned campsite":
            tent(surface, 201, 123, "#9a7856", "#80604b")
            pygame.draw.line(surface, "#a0aba0", (236, 145), (233 + sparkle, 139 - sparkle))
        else:
            pygame.draw.ellipse(surface, "#344947", (210, 144, 23, 7))
            pygame.draw.rect(surface, "#aa8756", (211, 135, 20, 11))
            pygame.draw.rect(surface, "#dfb568", (211, 131, 20, 5))
            pygame.draw.rect(surface, "#f0d790", (220, 134, 3, 5))
        pygame.draw.line(surface, "#f0d790", (219, 125 - sparkle), (223, 125 - sparkle))

    def draw_boss(self, surface, seconds, impact=False):
        x = 222 + int(sin(seconds * 5) * 3) + (6 if impact else 0)
        sway = int(sin(seconds * 4) * 3)
        pygame.draw.ellipse(surface, "#26393a", (x - 22, 144, 48, 8))
        pygame.draw.polygon(surface, "#524f3b", [(x - 23, 147), (x - 16, 120),
                                                   (x + 9, 116), (x + 24, 147)])
        pygame.draw.rect(surface, "#70865a", (x - 16, 104, 32, 24))
        pygame.draw.polygon(surface, "#8b9960", [(x - 17, 110), (x - 25, 97 + sway),
                                                   (x - 20, 87), (x - 5, 104), (x + 15, 104),
                                                   (x + 26, 93 - sway), (x + 22, 110)])
        pygame.draw.polygon(surface, "#70865a", [(x - 15, 111), (x - 23, 119), (x - 15, 125)])
        pygame.draw.rect(surface, "#f0c576", (x - 13, 114, 4, 3))
        pygame.draw.line(surface, "#393d37", (x - 18, 122), (x - 6, 122), 2)
        if impact:
            pygame.draw.rect(surface, "#f6d181", (x - 23, 112, 3, 3))
            pygame.draw.rect(surface, "#f6d181", (x - 27, 108, 1, 2))

    def draw_return(self, surface, seconds, won):
        if not won:
            for i in range(6):
                dust = (seconds * 17 + i * 4) % 23
                pygame.draw.rect(surface, "#c6b37e", (152 + i * 6 + dust, 151 - dust / 3, 2, 1))
            return
        for i in range(13):
            phase = (seconds * 25 + i * 8) % 38
            x = 108 + (i * 29) % 110
            pygame.draw.rect(surface, ("#f9d580", "#f6bb84", "#c5e0a1")[i % 3],
                             (x, 141 - phase, 2, 2))

    def draw(self, surface, seconds, snapshot, age=0, *, landscape=False):
        self.landscape = landscape
        self.party.update(snapshot, seconds)
        dungeon_room = dungeon.BOSSES.get(snapshot.destination)
        # The server's random reward encounter can overlap any corridor fight.
        # Keep the same scrolling clock and choreography across that boundary.
        phase = "journey" if dungeon_room and snapshot.phase == "encounter" else snapshot.phase
        phase_key = (snapshot.adventure_id, phase)
        if phase_key != self.phase_key:
            self.phase_key = phase_key
            self.phase_started = seconds
        phase_seconds = seconds - self.phase_started
        distance = snapshot.progress * 3
        if phase == "journey":
            distance += int(seconds * 26)
        elif phase == "return":
            distance += int(phase_seconds * 26)
        trail_fight = None
        party_phase = phase
        if dungeon_room:
            floor, boss = dungeon_room
            if phase in ("journey", "return"):
                if phase == "journey":
                    for fight_number, (start, end, name, art) in enumerate(dungeon_display.TRAIL_FIGHTS, 1):
                        if start <= snapshot.progress < end:
                            trail_fight = name, art, (snapshot.progress - start) / (end - start)
                            if trail_fight[2] >= .18:
                                party_phase = "skirmish"
                            break
                if self.corridor_frame and self.corridor_frame[0] == phase_key:
                    if party_phase != "skirmish":
                        self.corridor_distance += min(.15, max(0, seconds - self.corridor_frame[1])) * 36
                else:
                    self.corridor_distance = snapshot.progress * 24
                self.corridor_frame = phase_key, seconds
                dungeon_display.draw_corridor(surface, floor, self.corridor_distance)
            else:
                dungeon_display.draw_room(surface, floor, boss, phase, seconds)
        else:
            self.draw_landscape(surface, distance)

        walker = party_phase in ("journey", "return")
        stride = (-1, 0, 1, 0)[int(seconds * 9) % 4] if walker else 0
        hero_x = 103
        if phase in ("journey", "encounter"):
            hero_x += snapshot.progress // 2
        if snapshot.tribe:
            hero_x += max(0, 16 + 12 * (min(snapshot.party_size, 11) - 1) - 103)
        if landscape:
            # The 160-pixel camera spans x=128..287. Leave room for the back row.
            hero_x = 188
        if trail_fight:
            _, art, progress = trail_fight
            approach = max(0, 1 - progress / .18)
            dungeon_display.draw_trail_monster(surface, art, progress, seconds,
                                               hero_x + (46 + round(72 * approach) if landscape else 78 + round(130 * approach)))
        if phase == "boss":
            if dungeon_room:
                dungeon_display.draw_boss(surface, boss, seconds, landscape=landscape)
            else:
                self.draw_boss(surface, seconds, int(seconds * 8) % len(BOSS_LUNGE) == 4)
        elif phase == "encounter":
            self.draw_encounter(surface, seconds, snapshot.event)
        elif phase == "return":
            hero_x += 22 if landscape else 22 + min(130, int(phase_seconds * 6))
            self.draw_return(surface, seconds, snapshot.boss_won)
        target = (235, 120)
        if trail_fight:
            _, height, elevation = dungeon_display.TRAIL_ENEMIES[art]
            target = (hero_x + (46 if landscape else 78),
                      dungeon_display.COMBAT_GROUND_Y + elevation - height // 2)
        self.draw_party(surface, seconds, hero_x, stride, party_phase, target=target)
        if dungeon_room and phase in ("journey", "boss"):
            dungeon_display.draw_fight_track(surface, snapshot.progress, phase == "boss", landscape)

        pygame.draw.rect(surface, "#253747", (7, 6, 306, 69), border_radius=3)
        pygame.draw.rect(surface, "#59716a", (7, 6, 306, 69), width=1, border_radius=3)
        destination = floor["name"] if dungeon_room else snapshot.destination.replace("_", " ").title()[:29]
        self.write(surface, destination, 14, 11, emphasized=True)
        self.write(surface, f"Party {snapshot.party_size}", 14, 32)
        self.write(surface, self.roster_label(), 14, 48)
        stale = age > 4
        remaining = max(0, snapshot.remaining - int(age))
        minutes, remainder = divmod(remaining, 60)
        timer = "Reconnecting" if stale else f"ETA {minutes:02}:{remainder:02}"
        self.write_right(surface, timer, 305, 11)
        if snapshot.required_party_size is not None:
            loot_bonus = f"Needs {snapshot.required_party_size}"
        elif snapshot.tribe:
            loot_bonus = f"Support +{(snapshot.party_size - 1) * dungeon.RECRUIT_POWER}"
        else:
            loot_bonus = f"Loot +{round((snapshot.loot_multiplier - 1) * 100)}%"
        self.write_right(surface, f"{snapshot.progress}%   {loot_bonus}", 305, 32)
        pygame.draw.rect(surface, "#435667", (14, 64, 291, 4))
        pygame.draw.rect(surface, "#d6bb75", (14, 64, 291 * snapshot.progress // 100, 4))
        notice = self.party.banner(seconds)
        if notice and not landscape:
            text = f"{notice}  |  {loot_bonus}"
            pygame.draw.rect(surface, "#364b4d", (7, 79, min(306, self.font.size(text)[0] + 14), 16), border_radius=3)
            self.write(surface, text, 14, 82)

        if phase == "journey":
            if party_phase == "skirmish":
                description = f"Fight {fight_number}/3 · {dungeon_display.trail_name(*trail_fight[:2])}"
            else:
                description = "Exploring the dungeon" if dungeon_room else "Traveling"
        elif phase == "encounter":
            description = snapshot.event or "Trail encounter"
        elif phase == "boss":
            description = (f'Boss · {boss["name"]} · {boss["room"]}' if dungeon_room
                           else snapshot.event or "Facing the woodland guardian")
        else:
            description = "Victory! Returning to camp" if snapshot.boss_won else "Retreating to camp"
        if phase in ("encounter", "boss") and "_" in description:
            description = description.replace("_", " ").capitalize()
        pygame.draw.rect(surface, "#253747", (7, 159, 306, 15), border_radius=3)
        self.write(surface, description[:45], 14, 161)


def viewport(screen_size):
    width, height = screen_size
    target_width = min(width, height * SIZE[0] // SIZE[1])
    target_height = min(height, width * SIZE[1] // SIZE[0])
    return pygame.Rect((width - target_width) // 2, (height - target_height) // 2,
                       target_width, target_height)


def run(windowed=False, api_url=DEFAULT_API_URL):
    pygame.display.init()
    pygame.font.init()
    try:
        screen = pygame.display.set_mode((960, 540) if windowed else (0, 0),
                                         0 if windowed else pygame.FULLSCREEN)
        pygame.display.set_caption("Goblin Village")
        pygame.mouse.set_visible(windowed)
        camp = Camp()
        expedition = Expedition()
        scene = pygame.Surface(SIZE).convert()
        target = viewport(screen.get_size())
        scaled = pygame.Surface(target.size).convert()
        screen.fill("#111923")
        clock = pygame.time.Clock()
        with Poller(api_url) as poller:
            while not any(event.type == pygame.QUIT for event in pygame.event.get()):
                seconds = pygame.time.get_ticks() / 1000
                snapshot, received = poller.latest
                if snapshot is None:
                    camp.draw(scene, seconds)
                else:
                    expedition.draw(scene, seconds, snapshot, max(0, monotonic() - received))
                pygame.transform.scale(scene, target.size, scaled)
                screen.blit(scaled, target)
                pygame.display.flip()
                clock.tick(FPS)
    finally:
        pygame.font.quit()
        pygame.display.quit()
