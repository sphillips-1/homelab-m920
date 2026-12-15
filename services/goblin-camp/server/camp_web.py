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

from . import dungeon
from .camp_display import (
    CAMP_HEADS, CAMP_PREVIEW, EXPEDITION_PREVIEW, SIZE, CampGame, CampLight, camp_light, pygame,
)
from .camp_sprite_trial import load_camp_sprites
from .display import parse_snapshot

WEB = Path(__file__).with_name("web")


class BrowserScene:
    def __init__(self, sprites):
        self.game = CampGame(sprites, draw_interaction_menu=False)
        self.surface = pygame.Surface(SIZE)

    def frame(self, seconds, players, snapshot, age, selection, expedition, light):
        if light is CampLight.BLACKOUT:
            self.game.last_frame = None
            return {"blackout": True}

        game = self.game
        game.selected = selection
        game.draw(self.surface, seconds, players, True, snapshot, age, night=light is CampLight.NIGHT,
                  expedition_open=expedition)
        output = BytesIO()
        pygame.image.save(self.surface, output, "scene.png")
        return {
            "image": b64encode(output.getvalue()).decode("ascii"),
            "goblins": [[slot, list(rect)] for rect, slot in game.goblin_hits] if not game.expedition_open else [],
            "preview": list(CAMP_PREVIEW if game.expedition_open else EXPEDITION_PREVIEW) if snapshot else None,
            "expedition": game.expedition_open,
            "expedition_id": snapshot.adventure_id if snapshot else None,
        }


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
