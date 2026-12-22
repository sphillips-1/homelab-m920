"""Render the Pi's playable scene for responsive browser controls."""

from asyncio import sleep
from base64 import b64encode
from datetime import datetime
from io import BytesIO
from pathlib import Path
from time import monotonic

from fastapi import Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from threading import Lock
from .camp_players import camp_adventurer_id
from fastapi.staticfiles import StaticFiles

from . import dungeon, anim5_projectiles
from .camp_display import (
    CAMP_HEADS, CAMP_PREVIEW, EXPEDITION_PREVIEW, SIZE, CampGame, CampLight, camp_light, pygame,
)
from .camp_sprite_trial import load_camp_sprites
from .display import PartyMember, parse_snapshot
from math import sin, pi
from .dungeon_display import draw_enemy

WEB = Path(__file__).with_name("web")


class BrowserScene:
    def __init__(self, sprites):
        self.game = CampGame(sprites, draw_interaction_menu=False)
        self.surface = pygame.Surface(SIZE)
        self.defenders = {}

    def frame(self, seconds, players, snapshot, age, selection, expedition, light):
        if light is CampLight.BLACKOUT:
            self.game.last_frame = None
            return {"blackout": True}

        game = self.game
        attack = players[0].get("danger", {}) if players else {}
        elapsed = attack.get("elapsed", 0) + age
        night = light is CampLight.NIGHT
        game.selected = selection
        if attack.get("monster"):
            if not self.defenders:
                game.draw_camp(self.surface, seconds, players, True, night=night)
                self.defenders = {slot + 1: rect.midbottom for rect, slot in game.goblin_hits}
                for seat in attack["captives"]:
                    self.defenders.setdefault(seat, (650, 270))
            game.last_frame = seconds
            game.expedition_open = False
            game.draw_clearing(self.surface, seconds, night)
            self.draw_attack(attack, max(0, elapsed), players)
            game.goblin_hits.clear()
        else:
            self.defenders.clear()
            game.draw(self.surface, seconds, players, True, snapshot, age, night=night,
                      expedition_open=expedition)
        output = BytesIO()
        pygame.image.save(self.surface, output, "scene.png")
        return {
            "image": b64encode(output.getvalue()).decode("ascii"),
            "goblins": [[slot, list(rect)] for rect, slot in game.goblin_hits] if not game.expedition_open else [],
            "preview": list(CAMP_PREVIEW if game.expedition_open else EXPEDITION_PREVIEW)
                       if snapshot and not self.defenders else None,
            "expedition": game.expedition_open,
            "expedition_id": snapshot.adventure_id if snapshot else None,
        }

    def draw_attack(self, attack, t, players):
        monster = attack["monster"]
        x = round(760 - 270 * t) if t < 1 else round(490 - 20 * (t - 1))
        y = round(263 + 16 * sin(t * 1.5))
        swing = t % 1 if 1 <= t < 7 else None
        if t >= 7:
            x = round(370 - 215 * (t - 7))
            y = round(256 + 6 * sin(18 * t))
        if swing is not None and .45 <= swing <= .72:
            pygame.draw.circle(self.surface, "#ffb554", (x - 55, y), int((swing - .45) * 1800), 4)

        carried, fighters, shots = [], [], []
        ranks = {True: 0, False: 0}
        for player in players:
            seat = player["seat"]
            if seat not in self.defenders or player["kind"] in ("expedition", "rescue", "captive"):
                continue
            if t >= 7 and seat in attack["captives"]:
                carried.append(player)
                continue
            identity = camp_adventurer_id(seat) if seat <= 4 else f"camp-recruit-{seat}"
            member = PartyMember(identity, 1, palette=player["palette"], class_id=player["class_id"])
            phase = (t + .55 - .04 * (seat % 4)) % 1
            shot = self.game.shot_profile(member, t, phase)
            ranged = bool(shot)
            rank = ranks[ranged]
            ranks[ranged] += 1
            # Spread each group across staggered rows behind the front line.
            row = (rank * 2 + (2 if ranged else 1)) % 5
            dx = (218 if ranged else 78) + 39 * (rank // 5) + 9 * (row % 2)
            px, py = max(22, min(x, 490) - dx), 199 + row * 32
            facing, strike = 1, None
            recoil = 0
            if t < 1:
                sx, sy = self.defenders[seat]
                facing = 1 if px >= sx else -1
                px, py = sx + (px - sx) * t, sy + (py - sy) * t
            elif t >= 7:
                facing = -1
                px = max(22, 370 - dx) - 180 * max(0, t - 7 - (dx + 89) / 215)
            else:
                recoil = sin(pi * (swing - .46) / .29) if .46 < swing < .75 else 0
                px -= 34 * recoil
                py -= 16 * recoil
                if not recoil:
                    strike = phase
                    if shot:
                        shots.append((shot, phase, (round(px + 12), py - 21), (x - 24, y - 77 + row * 8)))
                    else:
                        px += 41 * max(0, 1 - abs(phase - .69) * 5)
            if recoil and seat > 4:
                sprite = self.game.anim1_hurt(member, t, (swing - .46) / .29)
            else:
                sprite = self.game.expedition_sprite(member, facing, t < 1 or t >= 7, t, attack=strike)
            sprite = pygame.transform.scale(sprite, (sprite.get_width() * 2, sprite.get_height() * 2))
            fighters.append((round(py), round(px), sprite, strike is not None and not shot and .65 < phase < .78))

        if not draw_enemy(self.surface, monster, 126, x, y, t, swing):
            label = self.game.font.render(monster, True, "#fff1d0", "#861922")
            self.surface.blit(label, label.get_rect(midbottom=(x, y)))
        for py, px, sprite, hit in sorted(fighters, key=lambda f: f[0]):
            pygame.draw.ellipse(self.surface, "#303528", (px - 13, py - 3, 26, 6))
            self.surface.blit(sprite, sprite.get_rect(midbottom=(px, py)))
            if hit:
                pygame.draw.line(self.surface, "#fff2ad", (px + 11, py - 11), (px + 42, py - 48), 3)
        for shot in shots:
            anim5_projectiles.draw(self.surface, *shot)
        for i, scout in enumerate(carried):
            sprite = self.game.recruit_sprite(scout["seat"], scout["palette"], scout["class_id"],
                                              True, False, t, 38)
            self.surface.blit(sprite, sprite.get_rect(midbottom=(x + 35 + 30 * i, y - 65)))


def mount_camp(app, check_host, web_hosts, public_origin, camp, adventures, sprite_pack,
               check_camp_request, controller_seat):
    pygame.font.init()
    sprites = load_camp_sprites(sprite_pack)
    scenes = {}
    scene_lock = Lock()
    headers = {"Cache-Control": "private, no-store, no-transform"}
    palette = [((i >> 5) * 255 // 7, ((i >> 2) & 7) * 255 // 7, (i & 3) * 85) for i in range(256)]

    @app.get("/api/v1/camp/scene")
    def controller_frame(request: Request):
        check_camp_request(request)
        seat = controller_seat(request)
        if seat not in (1, 2, 3):
            return Response(status_code=403, headers=headers)
        with scene_lock:
            now = monotonic()
            game, snapshot, observed = scenes.get(seat, (None, None, 0))
            if snapshot is None or now - observed >= 0.75:
                member = camp_adventurer_id(seat)
                raid = next((r for r in adventures.current_tribe()
                             if any(p["adventurer_id"] == member for p in r["party"])), None)
                if raid is None:
                    scenes.pop(seat, None)
                    return Response(status_code=204, headers=headers)
                game = game or CampGame(sprites, draw_interaction_menu=False)
                snapshot, observed = parse_snapshot(raid), now
                scenes[seat] = game, snapshot, observed
            landscape = request.query_params.get("view") == "landscape-v1"
            game.expedition.draw(game.expedition_canvas, now, snapshot, now - observed, landscape=landscape)
            if landscape:
                scaled = game.expedition_canvas.subsurface((128, 75, 160, 84))
            else:
                strip = game.expedition_canvas.subsurface((0, 75, 320, 84))
                scaled = pygame.transform.scale(strip, (240, 63))
            pixels = pygame.Surface(scaled.get_size(), depth=8)
            pixels.set_palette(palette)
            pixels.blit(scaled, (0, 0))
            return Response(pygame.image.tostring(pixels, "P"), media_type="application/octet-stream",
                            headers={**headers, "X-Expedition-Id": snapshot.adventure_id})

    @app.get("/", include_in_schema=False)
    def index(request: Request):
        check_host(request)
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.websocket("/camp-scene")
    async def scene_socket(socket: WebSocket):
        scheme = "https" if socket.url.scheme == "wss" else "http"
        if (socket.url.hostname not in web_hosts
                or socket.headers.get("origin") != (public_origin or f"{scheme}://{socket.url.netloc}")):
            await socket.close(code=1008)
            return
        await socket.accept()
        scene = BrowserScene(sprites)
        start = monotonic()
        observed = start - 1
        next_frame = start
        previous_request = None
        try:
            while True:
                command = await socket.receive_json()
                if not isinstance(command, dict):
                    await socket.close(code=1008)
                    return
                selected = command.get("selected")
                if type(selected) is not int or not 0 <= selected < len(CAMP_HEADS) + len(dungeon.BOSSES):
                    selected = None
                await sleep(max(0, next_frame - monotonic()))
                now = monotonic()
                requested = command.get("expedition")
                if now - observed >= 0.75 or (isinstance(requested, str) and requested != previous_request):
                    players = await run_in_threadpool(lambda: camp.snapshot(browser_dungeon=True))
                    expeditions = await run_in_threadpool(adventures.current_tribe)
                    observed = monotonic()
                previous_request = requested
                active = next((raid for raid in expeditions if raid["id"] == requested), None)
                expanded = active is not None or (requested is True and bool(expeditions))
                snapshot = parse_snapshot(active or (expeditions[0] if expeditions else None))
                frame = await run_in_threadpool(
                    scene.frame, now - start, players, snapshot, max(0, now - observed),
                    selected, expanded, camp_light(datetime.now().astimezone()),
                )
                await socket.send_json(frame)
                next_frame = now + 1 / 15
        except WebSocketDisconnect:
            pass

    app.mount("/camp-web", StaticFiles(directory=WEB), name="camp-web")
