"""Versioned local HTTP routes for the shared world."""

from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .adventures import (
    AdventureClockUnavailable, AdventureConflict, AdventureNotFound, AdventureStore, AdventureTicker, ArtifactId,
)
from .clock import WorldClock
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


def create_app(
    path: Path, *, port=8000, advertise=True, advertise_address=None, clock: WorldClock | None = None,
    adventure_rng=None, adventure_content=None,
):
    db = WorldDatabase(path)
    clock = WorldClock() if clock is None else clock
    adventures = AdventureStore(db, clock, rng=adventure_rng, content=adventure_content)

    @asynccontextmanager
    async def lifespan(_app):
        db.initialize()
        world_id = db.read_world()["world_id"]
        discovery = Discovery(world_id, port, advertise_address) if advertise else nullcontext()
        with discovery, AdventureTicker(adventures):
            yield

    app = FastAPI(title="CYD World", version="1", lifespan=lifespan)

    def shape(payload, include_party):
        if not include_party and payload["adventure"] is not None:
            payload = {**payload, "adventure": {
                key: value for key, value in payload["adventure"].items() if key != "party"
            }}
        return payload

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
        try:
            return db.register(body.request_id, body.device_id, body.adventurer_id)
        except RegistrationConflict as conflict:
            raise HTTPException(status_code=409, detail=str(conflict)) from conflict

    @app.post("/api/v1/devices/appearance")
    def set_appearance(body: AppearanceRequest):
        if not db.set_appearance(body.device_id, body.adventurer_id, body.variant, body.palette, body.class_id):
            raise HTTPException(status_code=404, detail="Adventurer not found")
        return {"protocol_version": 1}

    @app.get("/api/v1/adventures/current")
    def current_adventure(include_party: bool = True):
        return shape({"protocol_version": 1, "adventure": adventures.current()}, include_party)

    @app.post("/api/v1/adventures/start")
    def start_adventure(body: AdventureStart, include_party: bool = True):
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
        try:
            return shape(adventures.join(adventure_id, body.model_dump(exclude_none=True)), include_party)
        except AdventureConflict as conflict:
            return conflict_response(conflict, include_party)
        except AdventureClockUnavailable as unavailable:
            raise HTTPException(status_code=503, detail=str(unavailable)) from unavailable

    @app.post("/api/v1/adventures/{adventure_id}/ack")
    def acknowledge_reward(adventure_id: StableId, body: RewardAcknowledgment):
        try:
            return adventures.acknowledge(adventure_id, body.model_dump())
        except AdventureNotFound as missing:
            raise HTTPException(status_code=404, detail="Adventure not found") from missing
        except AdventureConflict as conflict:
            raise HTTPException(status_code=409, detail=str(conflict)) from conflict

    return app
