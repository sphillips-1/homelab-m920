"""Transactional expeditions, party membership, and durable rewards."""

import json
import logging
import random
from pathlib import Path
from threading import Event, Thread
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import dungeon

Positive = Annotated[int, Field(strict=True, ge=1, le=86400)]
ItemId = Annotated[int, Field(strict=True, ge=4, le=9)]
ArtifactId = Annotated[int, Field(strict=True, ge=1, le=6)]
LOGGER = logging.getLogger(__name__)


class AdventureContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    destination: Literal["whispering_woods"]
    journey_seconds: Positive
    encounter_seconds: Positive
    encounter_percent: tuple[Annotated[int, Field(ge=1, le=99)], Annotated[int, Field(ge=1, le=99)]]
    encounters: Annotated[list[str], Field(min_length=1)]
    boss_name: str
    boss_difficulty: Positive
    boss_seconds: Positive
    return_seconds: Positive
    journey_xp: Annotated[int, Field(ge=0, le=32767)]
    victory_xp: Annotated[int, Field(ge=0, le=32767)]
    journey_items: Annotated[list[ItemId], Field(min_length=1)]
    victory_items: Annotated[list[ItemId], Field(min_length=1)]
    novice_artifacts: Annotated[list[ArtifactId], Field(min_length=1)]
    travel_divisor: Annotated[int, Field(strict=True, ge=1, le=100)] = 3
    loot_divisor: Annotated[int, Field(strict=True, ge=1, le=100)] = 4
    artifact_base_percent: Annotated[int, Field(strict=True, ge=0, le=100)] = 30
    artifact_step_percent: Annotated[int, Field(strict=True, ge=1, le=100)] = 20

    @model_validator(mode="after")
    def validate_encounter_window(self):
        low, high = self.encounter_percent
        if low > high or self.journey_seconds * (100 - high) // 100 < self.encounter_seconds:
            raise ValueError("Encounter window must fit inside the journey")
        return self


class AdventureConflict(Exception):
    def __init__(self, message, snapshot=None):
        super().__init__(message)
        self.snapshot = snapshot


class AdventureNotFound(Exception):
    pass


class AdventureClockUnavailable(Exception):
    pass


class AdventureStore:
    def __init__(self, database, clock, *, rng=None, content=None):
        self.database = database
        self.clock = clock
        self.rng = random.SystemRandom() if rng is None else rng
        self.content = content or AdventureContent.model_validate_json(
            Path(__file__).with_name("adventure-v1.json").read_bytes()
        )

    @staticmethod
    def _owned(db, device_id, adventurer_id):
        return db.execute(
            "SELECT 1 FROM adventurers WHERE adventurer_id = ? AND device_id = ?",
            (adventurer_id, device_id),
        ).fetchone() is not None

    @staticmethod
    def _envelope(snapshot, reward=None):
        return {"protocol_version": 1, "adventure": snapshot, "reward": reward}

    @staticmethod
    def _reward(db, expedition_id, adventurer):
        row = db.execute(
            "SELECT serial, contents, acknowledged FROM expedition_rewards "
            "WHERE expedition_id = ? AND adventurer_id = ?",
            (expedition_id, adventurer),
        ).fetchone()
        if row is None:
            return None
        return {
            "serial": row["serial"],
            **json.loads(row["contents"]),
            "acknowledged": bool(row["acknowledged"]),
        }

    def _member_plan(self, db, request, plan):
        if "required_party_size" in plan:
            return {"level": 1, "name": request.get("name")}
        artifact_eligible = request.get("eligible_artifacts")
        prior_artifacts = {
            artifact
            for row in db.execute(
                "SELECT contents FROM expedition_rewards WHERE adventurer_id = ?", (request["adventurer_id"],)
            )
            for artifact in json.loads(row["contents"])["artifacts"]
        }
        artifacts = [] if "dungeon_floor" in plan else sorted(set(
            plan.get("novice_artifacts", self.content.novice_artifacts)
            if artifact_eligible is None else artifact_eligible
        ) - prior_artifacts)
        level = request["level"]
        item_limit = 6 if level < 8 else 7 if level < 15 else 8 if level < 25 else 9
        journey_pool = [item for item in plan.get("journey_items", self.content.journey_items)
                        if item <= item_limit and (item != 5 or level >= 5)]
        victory_pool = [item for item in plan.get("victory_items", self.content.victory_items)
                        if item <= item_limit and (item != 5 or level >= 5)]
        journey_item = self.rng.choice(journey_pool or [4])
        bonus_pool = [item for item in victory_pool if item != journey_item]
        member = {
            "boss_roll": self.rng.randint(1, 20),
            "combat_power": request["combat_power"],
            "level": level,
            "name": request.get("name"),
            "journey_item": journey_item,
            "victory_item": self.rng.choice(bonus_pool or victory_pool or [4]),
            "victory_artifact": self.rng.choice(artifacts) if artifacts else None,
            "bonus_pool": bonus_pool or victory_pool or journey_pool or [4],
            "loot_seed": self.rng.randint(0, 2**32 - 1),
        }
        if plan.get("dungeon_version", 0) >= 2:
            effects = request.get("camp_effects", {})
            member["camp_effects"] = effects
            if effects.get("treasure"):
                rng = random.Random(member["loot_seed"])
                rarity = request["equipment_rarity"]
                for key, pool in (("journey_item", journey_pool), ("victory_item", victory_pool)):
                    if pool and rng.randrange(100) < effects["treasure"]:
                        candidate = rng.choice(pool)
                        member[key] = max((member[key], candidate), key=rarity.get)
        if artifacts and "artifact_base_percent" in plan:
            row = db.execute(
                "SELECT misses FROM artifact_protection WHERE adventurer_id = ?",
                (request["adventurer_id"],),
            ).fetchone()
            misses = row["misses"] if row else 0
            percent = min(100, plan["artifact_base_percent"] + misses * plan["artifact_step_percent"])
            member["artifact_roll_succeeded"] = self.rng.randint(0, 99) < percent
        return member

    def _new_plan(self, now):
        content = self.content
        journey_ms = content.journey_seconds * 1000
        boss_ends = now + journey_ms + content.boss_seconds * 1000
        encounter_starts = now + journey_ms * self.rng.randint(*content.encounter_percent) // 100
        return {
            "start": now,
            "journey_ends": now + journey_ms,
            "encounter_starts": encounter_starts,
            "encounter_ends": encounter_starts + content.encounter_seconds * 1000,
            "event": self.rng.choice(content.encounters),
            "boss_ends": boss_ends,
            "return_ends": boss_ends + content.return_seconds * 1000,
            "boss_name": content.boss_name,
            "boss_difficulty": content.boss_difficulty,
            "journey_xp": content.journey_xp,
            "victory_xp": content.victory_xp,
            "journey_items": content.journey_items,
            "victory_items": content.victory_items,
            "novice_artifacts": content.novice_artifacts,
            "travel_divisor": content.travel_divisor,
            "loot_divisor": content.loot_divisor,
            "artifact_base_percent": content.artifact_base_percent,
            "artifact_step_percent": content.artifact_step_percent,
        }

    @staticmethod
    def _members(db, expedition_id):
        return [
            (row["adventurer_id"], {
                **json.loads(row["member_plan"]),
                **({"variant": row["variant"], "palette": row["palette"], "class_id": row["class_id"]}
                   if row["variant"] else {}),
            })
            for row in db.execute(
                "SELECT members.adventurer_id, members.member_plan, appearance.variant, appearance.palette, "
                "appearance.class_id "
                "FROM expedition_members AS members LEFT JOIN adventurer_appearances AS appearance "
                "ON appearance.adventurer_id = members.adventurer_id "
                "WHERE members.expedition_id = ? ORDER BY members.rowid", (expedition_id,),
            )
        ]

    def _grant_rewards(self, db, expedition_id, plan, members, won, tribe_result):
        if "required_party_size" in plan:
            contents = json.dumps({"xp": 0, "items": [], "artifacts": [], **tribe_result})
            db.executemany(
                "INSERT INTO expedition_rewards(expedition_id, adventurer_id, contents) VALUES (?, ?, ?)",
                [(expedition_id, adventurer, contents) for adventurer, _ in members],
            )
            return
        divisor = plan.get("loot_divisor", 4)
        extra, chance = divmod(len(members) - 1, divisor)
        for adventurer, member in members:
            eligible = member["encounter_eligible"]
            items = [member["journey_item"]]
            artifacts = []
            xp = plan["journey_xp"] if eligible else 0
            if won:
                xp += plan["victory_xp"]
                items.append(member["victory_item"])
                if "dungeon_floor" in plan:
                    if plan["dungeon_artifact"] is not None and (
                        plan.get("dungeon_version", 1) >= 2 or not plan["dungeon_key"]
                    ):
                        artifacts.append(plan["dungeon_artifact"])
                elif member["victory_artifact"] is not None and member.get("artifact_roll_succeeded", True):
                    artifacts.append(member["victory_artifact"])
            if "artifact_roll_succeeded" in member:
                db.execute("""
                    INSERT INTO artifact_protection(adventurer_id, misses) VALUES (?, ?)
                    ON CONFLICT(adventurer_id) DO UPDATE SET
                        misses = CASE WHEN excluded.misses = 0 THEN 0 ELSE min(100, misses + 1) END
                """, (adventurer, 0 if artifacts else 1))
            # Extra rolls apply to treasure the participant qualified for.
            # A late participant who lost the boss still receives the guaranteed item.
            if len(members) > 1 and (eligible or won):
                rng = random.Random(member.get("loot_seed", 0))
                attempts = extra + (rng.randrange(divisor) < chance)
                pool = member.get("bonus_pool", [member["journey_item"]]) if won else [member["journey_item"]]
                items.extend(rng.choice(pool) for _ in range(min(8 - len(items), attempts)))
            if plan.get("tribe_rules") and not won:
                items = []
            contents = {"xp": xp, "items": items, "artifacts": artifacts, **tribe_result}
            db.execute(
                "INSERT INTO expedition_rewards(expedition_id, adventurer_id, contents) VALUES (?, ?, ?)",
                (expedition_id, adventurer, json.dumps(contents)),
            )

    @staticmethod
    def _ceil_div(numerator, divisor):
        return (numerator + divisor - 1) // divisor

    @staticmethod
    def _boss_score(members, difficulty):
        party_size = len(members)
        score = 0
        illusions = []
        for _, member in members:
            effects = member.get("camp_effects", {})
            die = max(member["boss_roll"], 1 + effects.get("minimum_roll", 0))
            rng = random.Random(member.get("loot_seed", 0))
            if party_size == 1 and effects.get("duelist") and die <= 5 + effects["duelist"]:
                die = max(die, rng.randint(1, 20))
            if effects.get("illusion"):
                illusions.append((effects["illusion"], die, rng))
            score += member["combat_power"] + die + effects.get("power", 0)
            score += (party_size - 1) * (effects.get("support", 0) + effects.get("storm", 0))
            if party_size == 1 and effects.get("companion"):
                score += 3 + effects["companion"]
        for margin, die, rng in illusions:
            if 0 < difficulty - score <= 3 + margin:
                score += max(0, rng.randint(1, 20) - die)
        return score

    def _advance(self, db, row, now):
        plan = json.loads(row["plan"])
        state = json.loads(row["state"])
        previous = state["observed_at"]
        elapsed_at = previous if row["finished"] or now is None else max(previous, now)
        members = self._members(db, row["id"])
        unit = plan.get("travel_divisor", 3)
        party_size = len(members) + len(plan.get("recruits", ()))
        required = plan.get("required_party_size")
        base_speed = unit + (min(9, party_size - 1) if required is not None else len(members) - 1)
        work_scale = 100 if plan.get("dungeon_version", 0) >= 2 else 1
        travel_bonus = 0
        for _, member in members:
            effects = member.get("camp_effects", {})
            travel_bonus += effects.get("travel", 0)
            travel_bonus += effects.get("solo_travel", 0) // len(members)
            travel_bonus += effects.get("party_travel", 0) * (len(members) - 1) // 3
        speed = base_speed * (work_scale + min(45, travel_bonus))
        work_unit = unit * work_scale
        goal = (plan["journey_ends"] - plan["start"]) * work_unit
        work = state.get("work", min(goal, (previous - plan["start"]) * work_unit))
        arrival = state.get("arrival", plan["journey_ends"] if work == goal else None)
        if arrival is None:
            projected_arrival = previous + self._ceil_div(goal - work, speed)
            work = min(goal, work + (elapsed_at - previous) * speed)
            if work == goal:
                arrival = projected_arrival
        else:
            projected_arrival = arrival
        boss_ends = projected_arrival + plan["boss_ends"] - plan["journey_ends"]
        return_ends = boss_ends + plan["return_ends"] - plan["boss_ends"]
        is_dungeon = "dungeon_floor" in plan
        if state.get("retreated_at") is not None:
            boss_ends = state["retreated_at"]
            return_ends = boss_ends + plan["return_ends"] - plan["boss_ends"]
        if elapsed_at >= boss_ends and state["boss_won"] is None:
            if required is not None:
                state["boss_won"] = party_size >= required
            else:
                support = dungeon.RECRUIT_POWER * len(plan.get("recruits", ()))
                score = self._boss_score(members, plan["boss_difficulty"] - support) + support
                state["boss_won"] = score >= plan["boss_difficulty"]
        if is_dungeon and state["boss_won"]:
            return_ends = boss_ends
        elif state["boss_won"] is False:
            retreat = max((member.get("camp_effects", {}).get("retreat", 0) for _, member in members), default=0)
            if retreat:
                return_ends -= (4 + retreat) * 1000
        elapsed_at = min(elapsed_at, return_ends)

        if state.get("retreated_at") is not None and elapsed_at < return_ends:
            phase, event = "return", None
        elif state.get("retreated_at") is not None:
            phase, event = "complete", None
        elif arrival is None:
            encounter = ((plan["encounter_starts"] - plan["start"]) * work_unit <= work <
                         (plan["encounter_ends"] - plan["start"]) * work_unit)
            phase = "encounter" if encounter else "journey"
            event = plan["event"] if encounter else None
        elif elapsed_at < boss_ends:
            phase, event = "boss", plan["boss_name"]
        elif elapsed_at < return_ends:
            phase, event = "return", None
        else:
            phase, event = "complete", None

        if phase == "complete" and not row["finished"]:
            if is_dungeon and state["boss_won"]:
                db.execute("INSERT OR IGNORE INTO dungeon_defeats VALUES (?, ?)", (plan["dungeon_boss_id"], row["id"]))
            tribe_result = (dungeon.settle_tribe(db, plan, state["boss_won"], self.rng, row["adventurer_id"])
                            if plan.get("tribe_rules") else {})
            self._grant_rewards(db, row["id"], plan, members, state["boss_won"], tribe_result)
        if elapsed_at != state["observed_at"]:
            state.update(observed_at=elapsed_at, work=work, arrival=arrival)
            db.execute(
                "UPDATE expeditions SET state = ?, finished = ? WHERE id = ?",
                (json.dumps(state), int(phase == "complete"), row["id"]),
            )

        recruits = plan.get("recruits", [])
        if any(member["class_id"] not in dungeon.RECRUIT_ART for member in recruits):
            classes = {f'camp-recruit-{recruit["seat"]}': recruit["class_id"]
                       for recruit in db.execute("SELECT seat, class_id FROM camp_recruits")}
            recruits = [{**member, "class_id": classes.get(member["adventurer_id"], member["class_id"])}
                        for member in recruits]
        return {
            "id": row["id"],
            "destination_id": row["destination_id"],
            "phase": phase,
            "progress_percent": work * 100 // goal,
            **({"playback": {
                "travel_ms": max(0, projected_arrival - elapsed_at) if phase in ("journey", "encounter") else 0,
                "full_ms": self._ceil_div(goal, speed),
                "sync_ms": (return_ends if phase == "return" else boss_ends) - elapsed_at,
                "remaining_ms": return_ends - elapsed_at,
            }} if plan.get("tribe_rules") and phase in ("journey", "encounter", "boss", "return") else {}),
            "remaining_seconds": self._ceil_div(return_ends - elapsed_at, 1000),
            "boss_won": state["boss_won"],
            "event": event,
            "level": members[0][1]["level"],
            "party_size": party_size,
            **({"required_party_size": required} if required is not None else {}),
            **({"tribe_rules": plan["tribe_rules"]} if plan.get("tribe_rules") else {}),
            "party": [
                {"adventurer_id": identifier, "level": member["level"],
                 **({"name": member["name"]} if member.get("name") else {}),
                 **({"variant": member["variant"], "palette": member["palette"], "class_id": member["class_id"]}
                    if "variant" in member else {})}
                for identifier, member in members
            ] + recruits,
            "loot_multiplier": 1 + (len(members) - 1) / plan.get("loot_divisor", 4),
            "joinable": state["boss_won"] is None and not plan.get("tribe_rules"),
        }

    def retreat_tribe(self, db, expedition_id, now):
        row = db.execute("SELECT * FROM expeditions WHERE id = ? AND finished = 0", (expedition_id,)).fetchone()
        if row is None or not json.loads(row["plan"]).get("tribe_rules"):
            return
        state = json.loads(row["state"])
        if state["boss_won"] is None:
            state.update(boss_won=False, retreated_at=now)
            db.execute("UPDATE expeditions SET state = ? WHERE id = ?", (json.dumps(state), expedition_id))

    def _now(self):
        snapshot = self.clock.snapshot()
        if not snapshot["clock_synchronized"]:
            return None
        now = snapshot["server_time_unix_ms"]
        return now // 1000 * 1000 if now is not None else None

    def _active_expeditions(self, db, now):
        rows = db.execute("SELECT * FROM expeditions WHERE finished = 0 ORDER BY rowid").fetchall()
        snapshots = [self._advance(db, row, now) for row in rows]
        return [snapshot for snapshot in snapshots if snapshot["phase"] != "complete"]

    def _current(self, db, now):
        active = self._active_expeditions(db, now)
        legacy = next((snapshot for snapshot in active if not snapshot.get("tribe_rules")), None)
        return legacy or (active[0] if active else None)

    def current_tribe(self):
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            return [snapshot for snapshot in self._active_expeditions(db, self._now()) if snapshot.get("tribe_rules")]

    @staticmethod
    def _away(db, adventurer):
        return db.execute("""
            SELECT 1 FROM expedition_members JOIN expeditions ON expeditions.id = expedition_id
            WHERE expedition_members.adventurer_id = ? AND finished = 0
        """, (adventurer,)).fetchone()

    def current(self):
        return self._settle(self._now())

    def _settle(self, now):
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._current(db, now)

    def start(self, request):
        now = self._now()
        request_json = json.dumps(request, sort_keys=True, separators=(",", ":"))
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            result = self._start(db, request, request_json, now)
        if isinstance(result, AdventureConflict):
            raise result
        return result

    def _start(self, db, request, request_json, now, *, camp_dungeon=False):
        device, adventurer = request["device_id"], request["adventurer_id"]
        receipt_key = (device, request["request_id"], request_json)
        receipt = db.execute(
            "SELECT request_body, expedition_id, rejection FROM expedition_starts "
            "WHERE device_id = ? AND request_id = ?",
            receipt_key[:2],
        ).fetchone()
        if receipt:
            if receipt["request_body"] != request_json:
                return AdventureConflict("Request ID already used with different adventure data")
            if receipt["rejection"] is not None:
                return AdventureConflict(*json.loads(receipt["rejection"]))
            if not self._owned(db, device, adventurer):
                return AdventureConflict("The adventurer is not registered to this device")
            return self._status(db, receipt["expedition_id"], adventurer, now)
        if not self._owned(db, device, adventurer):
            return self._reject_start(db, receipt_key, "The adventurer is not registered to this device")
        if now is None:
            raise AdventureClockUnavailable("The world clock is not synchronized")
        expeditions = self._active_expeditions(db, now)
        tribe = camp_dungeon and request.get("tribe_rules")
        destination = request["destination_id"]
        active = next((snapshot for snapshot in expeditions
                       if bool(snapshot.get("tribe_rules")) == bool(tribe)
                       and (not tribe or snapshot["destination_id"] == destination)), None)
        if self._away(db, adventurer):
            return self._reject_start(db, receipt_key, "The adventurer is already on an expedition")
        if camp_dungeon and destination in dungeon.BOSSES:
            floor, _ = dungeon.BOSSES[destination]
            if request.get("tribe_rules"):
                recruits = dungeon.available_recruits(db, expeditions)
                if 1 + len(recruits) < dungeon.floor_party_size(floor["number"]):
                    return self._reject_start(db, receipt_key, "The tribe is too small to reach this floor")
                if any(f'dungeon_{row["boss_id"]}' == destination for row in recruits):
                    return self._reject_start(db, receipt_key, "This boss’s goblin is already in the tribe")
            else:
                unlocked, _ = dungeon.progress(db)
                if floor["number"] > unlocked:
                    return self._reject_start(db, receipt_key, "The boss is unavailable")
                if destination in dungeon.player_defeats(db, adventurer, request.get("boss_reset_serial", 0)):
                    return self._reject_start(db, receipt_key, "This goblin has defeated the boss")
        elif camp_dungeon or destination != self.content.destination or not db.execute(
            "SELECT 1 FROM discovered_destinations WHERE destination_id = ?", (destination,)
        ).fetchone():
            return self._reject_start(db, receipt_key, "The destination is unavailable")
        if active:
            return self._reject_start(db, receipt_key, "An expedition is already underway", active)
        if db.execute(
            "SELECT 1 FROM expedition_rewards WHERE adventurer_id = ? AND acknowledged = 0",
            (adventurer,),
        ).fetchone():
            return self._reject_start(db, receipt_key, "A reward is awaiting acknowledgment")
        expedition_id = str(uuid4())
        plan = self._new_plan(now)
        if camp_dungeon:
            plan = dungeon.plan(db, destination, self.rng, now, plan, use_keys=not request.get("tribe_rules"))
            if request.get("tribe_rules"):
                floor, boss = dungeon.BOSSES[destination]
                required = dungeon.required_party_size(floor, boss)
                if request.get("reserve_scouts"):
                    recruits = recruits[:required - 1]
                plan.update(tribe_rules=dungeon.TRIBE_RULES_VERSION,
                            recruits=[dungeon.recruit_member(row) for row in recruits],
                            required_party_size=required,
                            journey_xp=0, victory_xp=0)
            db.execute("INSERT OR IGNORE INTO discovered_destinations VALUES (?)", (destination,))
        member = self._member_plan(db, request, plan)
        member["encounter_eligible"] = True
        state = {"observed_at": now, "boss_won": None}
        db.execute(
            "INSERT INTO expeditions(id, adventurer_id, destination_id, finished, plan, state) "
            "VALUES (?, ?, ?, 0, ?, ?)",
            (expedition_id, adventurer, request["destination_id"], json.dumps(plan), json.dumps(state)),
        )
        db.execute("INSERT INTO expedition_members VALUES (?, ?, ?)",
                   (expedition_id, adventurer, json.dumps(member)))
        db.execute(
            "INSERT INTO expedition_starts(device_id, request_id, request_body, expedition_id) "
            "VALUES (?, ?, ?, ?)",
            (*receipt_key, expedition_id),
        )
        return self._status(db, expedition_id, adventurer, now)

    @staticmethod
    def _reject_start(db, receipt_key, message, snapshot=None):
        db.execute(
            "INSERT INTO expedition_starts(device_id, request_id, request_body, rejection) VALUES (?, ?, ?, ?)",
            (*receipt_key, json.dumps([message, snapshot])),
        )
        return AdventureConflict(message, snapshot)

    def join(self, expedition_id, request):
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            result = self._join(db, expedition_id, request, self._now())
        if isinstance(result, AdventureConflict):
            raise result
        return result

    def _join(self, db, expedition_id, request, now):
        device, adventurer = request["device_id"], request["adventurer_id"]
        fingerprint = json.dumps({"id": expedition_id, **request}, sort_keys=True, separators=(",", ":"))
        receipt_key = device, request["request_id"], fingerprint
        receipt = db.execute(
            "SELECT request_body, expedition_id, rejection FROM expedition_joins "
            "WHERE device_id = ? AND request_id = ?", receipt_key[:2],
        ).fetchone()
        if receipt:
            if receipt["request_body"] != fingerprint:
                return AdventureConflict("Request ID already used with different join data")
            if receipt["rejection"] is not None:
                return AdventureConflict(*json.loads(receipt["rejection"]))
            if not self._owned(db, device, adventurer):
                return AdventureConflict("The adventurer is not registered to this device")
            return self._status(db, expedition_id, adventurer, now)
        if not self._owned(db, device, adventurer):
            return self._reject_join(db, receipt_key, "The adventurer is not registered to this device")
        if now is None:
            raise AdventureClockUnavailable("The world clock is not synchronized")
        row = db.execute("SELECT * FROM expeditions WHERE id = ?", (expedition_id,)).fetchone()
        if row is None:
            return self._reject_join(db, receipt_key, "This expedition is no longer available")
        if row["destination_id"] in dungeon.BOSSES and not device.startswith("pi-camp-"):
            return self._reject_join(db, receipt_key, "This expedition is only available to camp goblins")
        active = self._advance(db, row, now)
        tribe = bool(active.get("tribe_rules"))
        if tribe != bool(request.get("tribe_rules")):
            return self._reject_join(db, receipt_key, "This expedition is unavailable to this adventurer")
        if active["boss_won"] is not None:
            return self._reject_join(db, receipt_key, "The boss result has been decided", active)
        if not tribe and row["destination_id"] in dungeon.BOSSES and row["destination_id"] in dungeon.player_defeats(
            db, adventurer, request.get("boss_reset_serial", 0)
        ):
            return self._reject_join(db, receipt_key, "This goblin has defeated the boss", active)
        self._active_expeditions(db, now)
        if self._away(db, adventurer):
            return self._reject_join(db, receipt_key, "The adventurer is already on an expedition", active)
        if db.execute(
            "SELECT 1 FROM expedition_rewards WHERE adventurer_id = ? AND acknowledged = 0",
            (adventurer,),
        ).fetchone():
            return self._reject_join(db, receipt_key, "A reward is awaiting acknowledgment", active)
        plan = json.loads(row["plan"])
        settled = db.execute("SELECT state FROM expeditions WHERE id = ?", (expedition_id,)).fetchone()
        observed = json.loads(settled["state"])
        unit = plan.get("travel_divisor", 3)
        if plan.get("dungeon_version", 0) >= 2:
            unit *= 100
        work = observed.get("work", (observed["observed_at"] - plan["start"]) * unit)
        member = self._member_plan(db, request, plan)
        # The automatic encounter resolves as its animation starts.
        member["encounter_eligible"] = work < (plan["encounter_starts"] - plan["start"]) * unit
        db.execute("INSERT INTO expedition_members VALUES (?, ?, ?)",
                   (expedition_id, adventurer, json.dumps(member)))
        db.execute(
            "INSERT INTO expedition_joins(device_id, request_id, request_body, expedition_id) VALUES (?, ?, ?, ?)",
            (*receipt_key, expedition_id),
        )
        return self._status(db, expedition_id, adventurer, now)

    @staticmethod
    def _reject_join(db, receipt_key, message, snapshot=None):
        db.execute(
            "INSERT INTO expedition_joins(device_id, request_id, request_body, rejection) VALUES (?, ?, ?, ?)",
            (*receipt_key, json.dumps([message, snapshot])),
        )
        return AdventureConflict(message, snapshot)

    def _status(self, db, expedition_id, adventurer, now):
        row = db.execute(
            "SELECT expeditions.* FROM expeditions JOIN expedition_members ON expeditions.id = "
            "expedition_members.expedition_id WHERE expeditions.id = ? AND expedition_members.adventurer_id = ?",
            (expedition_id, adventurer),
        ).fetchone()
        if row is None:
            raise AdventureNotFound()
        snapshot = self._advance(db, row, now)
        return self._envelope(snapshot, self._reward(db, expedition_id, adventurer))

    def status(self, expedition_id, device, adventurer):
        now = self._now()
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._owned(db, device, adventurer):
                raise AdventureNotFound()
            return self._status(db, expedition_id, adventurer, now)

    def acknowledge(self, expedition_id, request):
        device, adventurer = request["device_id"], request["adventurer_id"]
        self.current()
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._owned(db, device, adventurer):
                raise AdventureNotFound()
            reward = db.execute(
                "SELECT serial FROM expedition_rewards WHERE expedition_id = ? AND adventurer_id = ?",
                (expedition_id, adventurer),
            ).fetchone()
            if reward is None or reward["serial"] != request["serial"]:
                raise AdventureConflict("The adventure has no matching reward")
            prior = db.execute(
                "SELECT serial FROM expedition_acknowledgments WHERE device_id = ? AND request_id = ?",
                (device, request["request_id"]),
            ).fetchone()
            if prior and prior["serial"] != request["serial"]:
                raise AdventureConflict("Request ID already used for a different reward")
            if not prior:
                db.execute(
                    "INSERT INTO expedition_acknowledgments(device_id, request_id, serial) VALUES (?, ?, ?)",
                    (device, request["request_id"], request["serial"]),
                )
            db.execute("UPDATE expedition_rewards SET acknowledged = 1 WHERE serial = ?", (request["serial"],))
            return {"protocol_version": 1, "acknowledged": True}


class AdventureTicker:
    """Advance world state even when no UI or CYD is connected."""

    def __init__(self, adventures, settle_discoveries=None):
        self.adventures = adventures
        self.settle_discoveries = settle_discoveries
        self.stop = Event()
        self.worker = Thread(target=self._run, name="cyd-adventures", daemon=True)

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *_exc):
        self.stop.set()
        self.worker.join()

    def _run(self):
        while not self.stop.is_set():
            try:
                self.adventures.current()
            except Exception:
                LOGGER.exception("Could not advance the active expedition")
            if self.settle_discoveries is not None:
                try:
                    self.settle_discoveries()
                except Exception:
                    LOGGER.exception("Could not award Camp discovery XP")
            self.stop.wait(1)
