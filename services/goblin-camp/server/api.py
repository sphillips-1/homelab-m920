"""Versioned local HTTP routes for the shared world."""

from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .adventures import (
    AdventureClockUnavailable, AdventureConflict, AdventureNotFound, AdventureStore, AdventureTicker, ArtifactId,
)
from .clock import WorldClock
from .camp_players import CampPlayers
from .database import RegistrationConflict, WorldDatabase
from .discovery import Discovery

StableId = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
VersionOne = Annotated[int, Field(strict=True, ge=1, le=1)]


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol_version: VersionOne
    request_id: StableId
    device_id: StableId
    adventurer_id: StableId


class RegistrationResponse(BaseModel):
    protocol_version: Literal[1]
    world_id: str
    device_id: str
    owner_id: str
    adventurer_id: str


class AppearanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    protocol_version: VersionOne
    device_id: StableId
    adventurer_id: StableId
    variant: Literal["ant", "cat"]
    palette: Annotated[int, Field(strict=True, ge=0, le=7)]
    class_id: Annotated[int, Field(strict=True, ge=1, le=255)] | None = None


class WorldResponse(BaseModel):
    protocol_version: Literal[1]
    world_id: str
    revision: int
    discovered_destinations: list[str]


class TimeResponse(BaseModel):
    protocol_version: Literal[1]
    server_time_unix_ms: int | None
    clock_synchronized: bool


class AdventureParticipant(RegistrationRequest):
    level: Annotated[int, Field(strict=True, ge=1, le=50)]
    combat_power: Annotated[int, Field(strict=True, ge=0, le=4096)]
    eligible_artifacts: Annotated[list[ArtifactId], Field(max_length=6)] | None = None


class AdventureStart(AdventureParticipant):
    destination_id: StableId


class AdventureJoin(AdventureParticipant):
    name: Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9 '\-]+$")] | None = None


class RewardAcknowledgment(RegistrationRequest):
    serial: Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]


class CampCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seat: Annotated[int, Field(strict=True, ge=1, le=4)]
    revision: Annotated[int, Field(strict=True, ge=0)]
    action: StableId


def create_app(
    path: Path, *, port=8000, advertise=True, advertise_address=None, clock: WorldClock | None = None,
    adventure_rng=None, adventure_content=None, camp_web_hosts=(), camp_web_sprite_pack=None,
    camp_web_origin=None,
):
    db = WorldDatabase(path)
    clock = WorldClock() if clock is None else clock
    adventures = AdventureStore(db, clock, rng=adventure_rng, content=adventure_content)
    camp = CampPlayers(db, adventures)

    @asynccontextmanager
    async def lifespan(_app):
        db.initialize()
        camp.initialize()
        world_id = db.read_world()["world_id"]
        discovery = Discovery(world_id, port, advertise_address) if advertise else nullcontext()
        with discovery, AdventureTicker(adventures, None if camp_web_hosts else camp.settle_discoveries):
            yield

    app = FastAPI(title="Goblin Village", version="1", lifespan=lifespan)
    web_hosts = {"localhost", "127.0.0.1", "::1", *camp_web_hosts}
    if camp_web_origin is not None:
        origin_url = urlsplit(camp_web_origin)
        if (origin_url.scheme != "https" or not origin_url.hostname or origin_url.username is not None
                or origin_url.path or origin_url.query or origin_url.fragment
                or origin_url.hostname not in web_hosts):
            raise ValueError("Camp web origin must be an allowed HTTPS origin without a path")

    def check_web_host(request):
        if request.url.hostname not in web_hosts:
            raise HTTPException(status_code=403, detail="Host is not configured for Goblin Camp")

    def check_camp_request(request):
        if camp_web_hosts:
            check_web_host(request)
            origin = request.headers.get("origin")
            expected = urlsplit(str(request.base_url))
            if (origin is not None and origin != (camp_web_origin or f"{expected.scheme}://{expected.netloc}")
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                raise HTTPException(status_code=403, detail="Camp requests must come from the game page")
            return
        if (request.client is None or request.client.host not in {"127.0.0.1", "::1"}
                or request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
                or "origin" in request.headers):
            raise HTTPException(status_code=403, detail="Camp controls are local to the Pi")

    def controller_seat(request):
        if camp_web_origin:
            return {
                "goblin-camp-ant": 1,
                "goblin-camp-cat": 2,
                "goblin-camp-king": 3,
            }.get(request.headers.get("x-authentik-username"))
        return None

    if camp_web_hosts:
        from .camp_web import mount_camp
        mount_camp(app, check_web_host, web_hosts, camp_web_origin, camp, adventures, camp_web_sprite_pack,
                   check_camp_request, controller_seat)

    def camp_response(request, dungeon, command=None):
        check_camp_request(request)
        seat = controller_seat(request)
        players = camp.snapshot(command, controller_seat=seat, browser_dungeon=dungeon or bool(camp_web_hosts))
        if seat in (1, 2) and request.headers.get("X-Camp-View") == "personal-v1":
            player = players[seat - 1]
            fields = ("seat", "name", "revision", "kind", "lines", "options", "card_scene")
            return {"protocol_version": 1, "personal": {k: player[k] for k in fields if k in player}}
        return {"protocol_version": 1, "players": players}

    @app.get("/api/v1/camp")
    def camp_snapshot(request: Request, dungeon: bool = False):
        return camp_response(request, dungeon)

    @app.post("/api/v1/camp")
    def camp_action(request: Request, body: CampCommand, dungeon: bool = False):
        return camp_response(request, dungeon, body)

    def check_handheld(device_id):
        if device_id.startswith("pi-camp-"):
            raise HTTPException(status_code=403, detail="Reserved camp device")

    def shape(payload, include_party):
        adventure = payload["adventure"]
        if adventure is None:
            return payload
        # The handheld adventure protocol has a level-50 ceiling. The camp scene
        # uses the internal snapshot, which carries the full browser levels.
        adventure = {**adventure, "level": min(50, adventure["level"])}
        adventure.pop("tribe_rules", None)
        adventure.pop("required_party_size", None)
        if include_party and "party" in adventure:
            adventure["party"] = [
                {**member, "level": min(50, member["level"])} for member in adventure["party"]
            ]
        elif not include_party:
            adventure.pop("party", None)
        return {**payload, "adventure": adventure}

    def conflict_response(conflict, include_party):
        return JSONResponse(status_code=409, content=shape({
            "protocol_version": 1, "adventure": conflict.snapshot, "detail": str(conflict),
        }, include_party))

    @app.get("/api/v1/time", response_model=TimeResponse)
    def read_time():
        return clock.snapshot()

    @app.get("/api/v1/world", response_model=WorldResponse)
    def read_world():
        return {"protocol_version": 1, **db.read_world()}

    @app.get("/api/v1/world/achievements")
    def read_achievements():
        return {"protocol_version": 1, **db.read_achievements()}

    @app.post("/api/v1/devices/register", response_model=RegistrationResponse)
    def register(body: RegistrationRequest):
        check_handheld(body.device_id)
        try:
            return db.register(body.request_id, body.device_id, body.adventurer_id)
        except RegistrationConflict as conflict:
            raise HTTPException(status_code=409, detail=str(conflict)) from conflict

    @app.post("/api/v1/devices/appearance")
    def set_appearance(body: AppearanceRequest):
        check_handheld(body.device_id)
        if not db.set_appearance(body.device_id, body.adventurer_id, body.variant, body.palette, body.class_id):
            raise HTTPException(status_code=404, detail="Adventurer not found")
        return {"protocol_version": 1}

    @app.get("/api/v1/adventures/current")
    def current_adventure(include_party: bool = True):
        return shape({"protocol_version": 1, "adventure": adventures.current()}, include_party)

    @app.post("/api/v1/adventures/start")
    def start_adventure(body: AdventureStart, include_party: bool = True):
        check_handheld(body.device_id)
        try:
            return shape(adventures.start(body.model_dump(exclude_none=True)), include_party)
        except AdventureConflict as conflict:
            return conflict_response(conflict, include_party)
        except AdventureClockUnavailable as unavailable:
            raise HTTPException(status_code=503, detail=str(unavailable)) from unavailable

    @app.get("/api/v1/adventures/{adventure_id}")
    def read_adventure(adventure_id: StableId, device_id: StableId, adventurer_id: StableId,
                       include_party: bool = True):
        try:
            return shape(adventures.status(adventure_id, device_id, adventurer_id), include_party)
        except AdventureNotFound as missing:
            raise HTTPException(status_code=404, detail="Adventure not found") from missing

    @app.post("/api/v1/adventures/{adventure_id}/join")
    def join_adventure(adventure_id: StableId, body: AdventureJoin, include_party: bool = True):
        check_handheld(body.device_id)
        try:
            return shape(adventures.join(adventure_id, body.model_dump(exclude_none=True)), include_party)
        except AdventureConflict as conflict:
            return conflict_response(conflict, include_party)
        except AdventureClockUnavailable as unavailable:
            raise HTTPException(status_code=503, detail=str(unavailable)) from unavailable

    @app.post("/api/v1/adventures/{adventure_id}/ack")
    def acknowledge_reward(adventure_id: StableId, body: RewardAcknowledgment):
        check_handheld(body.device_id)
        try:
            return adventures.acknowledge(adventure_id, body.model_dump())
        except AdventureNotFound as missing:
            raise HTTPException(status_code=404, detail="Adventure not found") from missing
        except AdventureConflict as conflict:
            raise HTTPException(status_code=409, detail=str(conflict)) from conflict

    return app
