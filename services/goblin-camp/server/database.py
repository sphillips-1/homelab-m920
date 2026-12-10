"""SQLite persistence for the world and device registration receipts."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SCHEMA_VERSION = 8
DestinationId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


class WorldSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Annotated[int, Field(strict=True, ge=1, le=1)]
    starter_destinations: Annotated[set[DestinationId], Field(min_length=1)]


class RegistrationConflict(Exception):
    pass


class WorldDatabase:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def initialize(self):
        seed = WorldSeed.model_validate_json(Path(__file__).with_name("world-v1.json").read_bytes())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"World database version {version} requires a newer server")
            if version == 0:
                self._create_v1(db, seed)
            if version < 2:
                self._create_v2(db)
            if version < 3:
                self._create_v3(db)
            if version < 4:
                db.execute("""
                    CREATE TABLE artifact_protection (
                        adventurer_id TEXT PRIMARY KEY NOT NULL REFERENCES adventurers(adventurer_id),
                        misses INTEGER NOT NULL CHECK (misses BETWEEN 0 AND 100)
                    )
                """)
                db.execute("PRAGMA user_version = 4")
            if version < 5:
                db.execute("""
                    CREATE TABLE adventurer_appearances (
                        adventurer_id TEXT PRIMARY KEY NOT NULL REFERENCES adventurers(adventurer_id),
                        variant TEXT NOT NULL CHECK (variant IN ('ant', 'cat')),
                        palette INTEGER NOT NULL CHECK (palette BETWEEN 0 AND 7)
                    )
                """)
                db.execute("PRAGMA user_version = 5")
            if version < 6:
                db.execute("""
                    ALTER TABLE adventurer_appearances ADD COLUMN class_id INTEGER NOT NULL
                    DEFAULT 1 CHECK (class_id BETWEEN 1 AND 255)
                """)
                db.execute("PRAGMA user_version = 6")
            if version < 7:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS dungeon_keys (
                        floor INTEGER PRIMARY KEY CHECK (floor BETWEEN 1 AND 12),
                        boss_id TEXT NOT NULL UNIQUE
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS dungeon_defeats (
                        boss_id TEXT PRIMARY KEY NOT NULL,
                        expedition_id TEXT NOT NULL UNIQUE REFERENCES expeditions(id)
                    )
                """)
                db.execute("PRAGMA user_version = 7")
            if version < 8:
                db.execute("DROP INDEX one_active_expedition")
                db.execute("""
                    CREATE UNIQUE INDEX one_active_legacy_expedition ON expeditions(finished)
                    WHERE finished = 0 AND json_extract(plan, '$.tribe_rules') IS NULL
                """)
                db.execute("""
                    CREATE UNIQUE INDEX one_active_tribe_boss ON expeditions(destination_id)
                    WHERE finished = 0 AND json_extract(plan, '$.tribe_rules') IS NOT NULL
                """)
                db.execute("PRAGMA user_version = 8")

    def set_appearance(self, device_id, adventurer_id, variant, palette, class_id):
        with self.connection() as db:
            result = db.execute("""
                INSERT INTO adventurer_appearances(adventurer_id, variant, palette, class_id)
                SELECT adventurer_id, ?, ?, COALESCE(?, 1) FROM adventurers
                WHERE adventurer_id = ? AND device_id = ?
                ON CONFLICT(adventurer_id) DO UPDATE SET
                    variant = excluded.variant, palette = excluded.palette,
                    class_id = COALESCE(?, adventurer_appearances.class_id)
            """, (variant, palette, class_id, adventurer_id, device_id, class_id))
            return result.rowcount == 1

    @staticmethod
    def _create_v3(db):
        db.execute("""
            CREATE TABLE expedition_members (
                expedition_id TEXT NOT NULL REFERENCES expeditions(id),
                adventurer_id TEXT NOT NULL REFERENCES adventurers(adventurer_id),
                member_plan TEXT NOT NULL,
                PRIMARY KEY (expedition_id, adventurer_id)
            )
        """)
        for row in db.execute("SELECT id, adventurer_id, plan FROM expeditions").fetchall():
            plan = json.loads(row["plan"])
            plan["encounter_eligible"] = True
            db.execute("INSERT INTO expedition_members VALUES (?, ?, ?)",
                       (row["id"], row["adventurer_id"], json.dumps(plan)))
        db.execute("""
            CREATE TABLE expedition_joins (
                device_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                request_body TEXT NOT NULL,
                expedition_id TEXT REFERENCES expeditions(id),
                rejection TEXT,
                CHECK ((expedition_id IS NULL) != (rejection IS NULL)),
                PRIMARY KEY (device_id, request_id)
            )
        """)
        # Preserve serials and acknowledgement receipts while extending one reward
        # per expedition to one reward per participant.
        db.execute("ALTER TABLE expedition_acknowledgments RENAME TO acknowledgments_v2")
        db.execute("ALTER TABLE expedition_rewards RENAME TO rewards_v2")
        db.execute("""
            CREATE TABLE expedition_rewards (
                serial INTEGER PRIMARY KEY,
                expedition_id TEXT NOT NULL REFERENCES expeditions(id),
                adventurer_id TEXT NOT NULL REFERENCES adventurers(adventurer_id),
                contents TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0 CHECK (acknowledged IN (0, 1)),
                UNIQUE (expedition_id, adventurer_id)
            )
        """)
        db.execute("INSERT INTO expedition_rewards SELECT * FROM rewards_v2")
        db.execute("""
            CREATE TABLE expedition_acknowledgments (
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                request_id TEXT NOT NULL,
                serial INTEGER NOT NULL REFERENCES expedition_rewards(serial),
                PRIMARY KEY (device_id, request_id)
            )
        """)
        db.execute("INSERT INTO expedition_acknowledgments SELECT * FROM acknowledgments_v2")
        db.execute("DROP TABLE acknowledgments_v2")
        db.execute("DROP TABLE rewards_v2")
        db.execute("""
            CREATE UNIQUE INDEX one_pending_adventure_reward ON expedition_rewards(adventurer_id)
            WHERE acknowledged = 0
        """)

    @staticmethod
    def _create_v2(db):
        db.execute("""
            CREATE TABLE expeditions (
                id TEXT PRIMARY KEY NOT NULL,
                adventurer_id TEXT NOT NULL REFERENCES adventurers(adventurer_id),
                destination_id TEXT NOT NULL REFERENCES discovered_destinations(destination_id),
                finished INTEGER NOT NULL CHECK (finished IN (0, 1)),
                plan TEXT NOT NULL,
                state TEXT NOT NULL
            )
        """)
        db.execute("CREATE UNIQUE INDEX one_active_expedition ON expeditions(finished) WHERE finished = 0")
        db.execute("CREATE INDEX expeditions_by_adventurer ON expeditions(adventurer_id)")
        db.execute("""
            CREATE TABLE expedition_starts (
                device_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                request_body TEXT NOT NULL,
                expedition_id TEXT REFERENCES expeditions(id),
                rejection TEXT,
                CHECK ((expedition_id IS NULL) != (rejection IS NULL)),
                PRIMARY KEY (device_id, request_id)
            )
        """)
        db.execute("""
            CREATE TABLE expedition_rewards (
                serial INTEGER PRIMARY KEY,
                expedition_id TEXT NOT NULL UNIQUE REFERENCES expeditions(id),
                adventurer_id TEXT NOT NULL REFERENCES adventurers(adventurer_id),
                contents TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0 CHECK (acknowledged IN (0, 1))
            )
        """)
        db.execute("""
            CREATE UNIQUE INDEX one_pending_adventure_reward ON expedition_rewards(adventurer_id)
            WHERE acknowledged = 0
        """)
        db.execute("""
            CREATE TABLE expedition_acknowledgments (
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                request_id TEXT NOT NULL,
                serial INTEGER NOT NULL REFERENCES expedition_rewards(serial),
                PRIMARY KEY (device_id, request_id)
            )
        """)

    def _create_v1(self, db, seed):
        db.execute("""
            CREATE TABLE world (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                world_id TEXT NOT NULL UNIQUE,
                revision INTEGER NOT NULL CHECK (revision >= 0)
            )
        """)
        db.execute("INSERT INTO world VALUES (1, ?, 0)", (str(uuid4()),))
        db.execute("CREATE TABLE discovered_destinations (destination_id TEXT PRIMARY KEY NOT NULL)")
        db.executemany(
            "INSERT INTO discovered_destinations VALUES (?)",
            [(destination,) for destination in sorted(seed.starter_destinations)],
        )
        db.execute("CREATE TABLE owners (owner_id TEXT PRIMARY KEY NOT NULL)")
        db.execute("""
            CREATE TABLE devices (
                device_id TEXT PRIMARY KEY NOT NULL,
                owner_id TEXT NOT NULL REFERENCES owners(owner_id)
            )
        """)
        db.execute("""
            CREATE TABLE adventurers (
                adventurer_id TEXT PRIMARY KEY NOT NULL,
                device_id TEXT NOT NULL UNIQUE REFERENCES devices(device_id)
            )
        """)
        db.execute("""
            CREATE TABLE registration_receipts (
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                request_id TEXT NOT NULL,
                adventurer_id TEXT NOT NULL,
                response TEXT NOT NULL,
                PRIMARY KEY (device_id, request_id)
            )
        """)

    def read_world(self):
        with self.connection() as db:
            db.execute("BEGIN")
            world = db.execute("SELECT world_id, revision FROM world WHERE singleton = 1").fetchone()
            destinations = db.execute(
                "SELECT destination_id FROM discovered_destinations "
                "WHERE destination_id NOT GLOB 'dungeon_*' ORDER BY destination_id"
            )
            return {**dict(world), "discovered_destinations": [row[0] for row in destinations]}

    def read_achievements(self):
        with self.connection() as db:
            db.execute("BEGIN")
            world_id = db.execute("SELECT world_id FROM world WHERE singleton = 1").fetchone()[0]
            totals = db.execute("""
                SELECT count(*) AS completed_expeditions,
                       COALESCE(sum(json_extract(state, '$.boss_won')), 0) AS bosses_defeated,
                       COALESCE(max((SELECT count(*) FROM expedition_members AS member
                                     WHERE member.expedition_id = expedition.id)), 0) AS largest_party,
                       COALESCE(sum(json_extract(state, '$.observed_at') -
                                    json_extract(plan, '$.start')), 0) AS expedition_time_ms
                FROM expeditions AS expedition WHERE finished = 1
            """).fetchone()
            first_defeats = db.execute("""
                WITH victories AS (
                    SELECT id AS expedition_id, destination_id,
                           json_extract(plan, '$.boss_name') AS boss_name,
                           json_extract(state, '$.observed_at') AS completed_at_unix_ms,
                           row_number() OVER (
                               PARTITION BY destination_id
                               ORDER BY json_extract(state, '$.observed_at'), id
                           ) AS position
                    FROM expeditions
                    WHERE finished = 1 AND json_extract(state, '$.boss_won') = 1
                )
                SELECT expedition_id, destination_id, boss_name, completed_at_unix_ms
                FROM victories WHERE position = 1 ORDER BY completed_at_unix_ms, destination_id
            """).fetchall()
            return {
                "world_id": world_id,
                **dict(totals),
                "first_boss_defeats": [dict(row) for row in first_defeats],
            }

    def register(self, request_id: str, device_id: str, adventurer_id: str):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            receipt = db.execute(
                "SELECT adventurer_id, response FROM registration_receipts "
                "WHERE device_id = ? AND request_id = ?",
                (device_id, request_id),
            ).fetchone()
            if receipt:
                if receipt["adventurer_id"] != adventurer_id:
                    raise RegistrationConflict("Request ID already used with different registration data")
                return json.loads(receipt["response"])

            current = db.execute(
                "SELECT devices.owner_id, adventurers.adventurer_id FROM devices "
                "JOIN adventurers USING (device_id) WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if current:
                if current["adventurer_id"] != adventurer_id:
                    raise RegistrationConflict("Device already has a registered adventurer")
                owner_id = current["owner_id"]
            else:
                if db.execute(
                    "SELECT 1 FROM adventurers WHERE adventurer_id = ?", (adventurer_id,)
                ).fetchone():
                    raise RegistrationConflict("Adventurer already registered on another device")
                owner_id = str(uuid4())
                db.execute("INSERT INTO owners VALUES (?)", (owner_id,))
                db.execute("INSERT INTO devices VALUES (?, ?)", (device_id, owner_id))
                db.execute("INSERT INTO adventurers VALUES (?, ?)", (adventurer_id, device_id))

            world_id = db.execute("SELECT world_id FROM world WHERE singleton = 1").fetchone()[0]
            response = {
                "protocol_version": 1,
                "world_id": world_id,
                "device_id": device_id,
                "owner_id": owner_id,
                "adventurer_id": adventurer_id,
            }
            db.execute(
                "INSERT INTO registration_receipts VALUES (?, ?, ?, ?)",
                (device_id, request_id, adventurer_id, json.dumps(response)),
            )
            return response
