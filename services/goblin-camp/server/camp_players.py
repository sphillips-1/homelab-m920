"""Persistent personal progression for the four seats at Goblin Camp."""

import json
import random
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from . import camp_classes, dungeon, danger

CONTENT = Path(__file__).resolve().parents[3] / "shared" / "content"
KING_SEAT = 3
CHALLENGERS = (1, 2)
KING_ADJUSTMENTS = {"king-less": -1, "king-more": 1}

PREFIXES = ("Ash", "Bram", "El", "Fen", "Iri", "Pip", "Rowan", "Tarn")
SUFFIXES = ("briar", "brook", "fern", "flint", "mere", "song", "vale", "wick")
PERSONALITIES = ("Brave", "Cowardly", "Curious", "Lazy", "Cheerful", "Grumpy", "Reckless", "Stoic")
ATTRIBUTES = ("STR", "DEX", "INT", "END", "LCK")
DISCOVERY_DAY_MS = 86_400_000
DISCOVERY_NOON_MS = 17 * 3_600_000  # Fixed EST, UTC-05:00.
CONTROLLER_XP_INTERVAL_MS = 3_600_000
CONTROLLER_MAX_POLL_GAP_MS = 45_000


def discovery_day(now):
    return (now - DISCOVERY_NOON_MS) // DISCOVERY_DAY_MS


def camp_adventurer_id(seat):
    return f"pi-camp-{seat}-novice"


def item_stats(item):
    stats = item["bonuses"].copy()
    stats.update(zip(ATTRIBUTES, stats.pop("attributes", [])))
    return stats


class CampPlayers:
    def __init__(self, database, adventures):
        self.database = database
        self.adventures = adventures
        self.rng = random.SystemRandom()

    def initialize(self):
        self.starter, self.rpg = (
            json.loads((CONTENT / f"{name}.json").read_text(encoding="utf-8"))
            for name in ("starter", "rpg")
        )
        self.classes = {entry["id"]: entry for entry in self.rpg["classes"]}
        self.items = {entry["id"]: entry for entry in self.rpg["items"]}
        for entry in dungeon.LEGACY_CONTENT["evolutions"]:
            self.classes[entry["class_id"]] = {
                "name": entry["class_name"], "growth": entry["growth"], "bonuses": entry["bonuses"],
            }
        self.classes.update(camp_classes.CLASSES)
        self.artifacts = {artifact: name for artifact, (name, _, _) in dungeon.ARTIFACTS.items()}
        rarities = ("common", "uncommon", "rare", "epic", "legendary")
        self.equipment_rarity = {item_id: rarities.index(item["rarity"]) for item_id, item in self.items.items()}
        with self.database.connection() as db:
            danger.initialize(db)
            db.execute("""
                CREATE TABLE IF NOT EXISTS camp_players (
                    seat INTEGER PRIMARY KEY CHECK (seat BETWEEN 1 AND 4),
                    state TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS camp_discoveries (
                    seat INTEGER NOT NULL REFERENCES camp_players(seat),
                    day INTEGER NOT NULL,
                    signal TEXT NOT NULL,
                    PRIMARY KEY (day, seat, signal)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS camp_controller_xp (
                    seat INTEGER PRIMARY KEY REFERENCES camp_players(seat),
                    last_seen_ms INTEGER NOT NULL,
                    elapsed_ms INTEGER NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS camp_recruits (
                    seat INTEGER PRIMARY KEY CHECK (seat > 4),
                    boss_id TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    present INTEGER NOT NULL CHECK (present IN (0, 1)),
                    class_id INTEGER,
                    rescued_by TEXT
                )
            """)
            existing = {row["seat"] for row in db.execute("SELECT seat FROM camp_players")}
        seats = range(1, 5)
        for seat in seats:
            if seat not in existing:
                device = f"pi-camp-{seat}"
                self.database.register(device, device, camp_adventurer_id(seat))

        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self.migrate_recruits(db)
            players = {row["seat"]: json.loads(row["state"])
                       for row in db.execute("SELECT seat, state FROM camp_players")}
            reserved = {player["name"].casefold() for player in players.values()}
            available = [prefix + suffix for prefix in PREFIXES for suffix in SUFFIXES
                         if (prefix + suffix).casefold() not in reserved]
            self.rng.shuffle(available)
            seen = set()
            for seat in seats:
                player = players.get(seat)
                if player is None:
                    player = self.new_player(seat, available.pop())
                    db.execute("INSERT INTO camp_players VALUES (?, ?)", (seat, json.dumps(player)))
                elif player["name"].casefold() in seen:
                    player["name"] = available.pop()
                    db.execute("UPDATE camp_players SET state = ? WHERE seat = ?", (json.dumps(player), seat))
                    db.execute("""
                        UPDATE expedition_members
                        SET member_plan = json_set(member_plan, '$.name', ?)
                        WHERE adventurer_id = ? AND expedition_id IN (
                            SELECT id FROM expeditions WHERE finished = 0
                        )
                    """, (player["name"], player["id"]))
                seen.add(player["name"].casefold())

    def migrate_recruits(self, db):
        columns = {column["name"] for column in db.execute("PRAGMA table_info(camp_recruits)")}
        if "class_id" not in columns:
            db.execute("ALTER TABLE camp_recruits ADD COLUMN class_id INTEGER")
        if "rescued_by" not in columns:
            db.execute("ALTER TABLE camp_recruits ADD COLUMN rescued_by TEXT")
            db.execute("""
                UPDATE camp_recruits SET rescued_by = (
                    SELECT e.adventurer_id FROM expeditions e
                    JOIN expedition_rewards r ON r.expedition_id = e.id
                    WHERE e.destination_id = 'dungeon_' || camp_recruits.boss_id
                      AND json_extract(r.contents, '$.rescued') IS NOT NULL
                    ORDER BY r.serial DESC LIMIT 1
                )
            """)
        for row in db.execute("SELECT seat, boss_id, class_id FROM camp_recruits ORDER BY seat").fetchall():
            if row["class_id"] not in dungeon.RECRUIT_ART:
                floor, _ = dungeon.BOSSES[f'dungeon_{row["boss_id"]}']
                class_id = self.rng.choice(dungeon.recruit_classes(floor["number"]))
                db.execute("UPDATE camp_recruits SET class_id = ? WHERE seat = ?", (class_id, row["seat"]))

    def new_player(self, seat, name):
        return {
            "save_version": 3, "boss_reset_serial": 0, "evolution_floors": [], "evolution_rank": 0,
            "foundation": None, "id": camp_adventurer_id(seat), "revision": 0,
            "name": name, "personality": self.rng.choice(PERSONALITIES),
            "palette": self.rng.randrange(8), "variant": "ant" if seat % 2 else "cat",
            "level": 1, "xp": 0, "attributes": [5] * 5, "class_id": 1,
            "equipment": {"weapon": 1, "armor": 2, "accessory": 3},
            "artifacts": [], "used_artifacts": [], "offers": [], "activity": {"kind": "camp"},
        }

    def bonuses(self, player):
        sources = [self.classes[player["class_id"]], *(self.items[i] for i in player["equipment"].values())]
        totals = {}
        attributes = player["attributes"].copy()
        for source in sources:
            for key, value in source["bonuses"].items():
                if key == "attributes":
                    attributes = [base + bonus for base, bonus in zip(attributes, value)]
                else:
                    totals[key] = totals.get(key, 0) + value
        return attributes, totals

    def grant_xp(self, player, reward):
        xp = player["xp"] + reward
        growth = self.classes[player["class_id"]]["growth"]
        curve = self.starter["progression"]
        while player["level"] < dungeon.LEVEL_CAP:
            threshold = curve["first_level_xp"] + (player["level"] - 1) * curve["xp_increase_per_level"]
            if xp < threshold:
                break
            xp -= threshold
            player["level"] += 1
            for attribute in self.rng.choices(range(5), weights=growth, k=3):
                player["attributes"][attribute] += 1
        player["xp"] = xp if player["level"] < dungeon.LEVEL_CAP else 0
        return reward if player["level"] < dungeon.LEVEL_CAP else max(0, reward - xp)

    def credit_controller_time(self, db, seat, player, now):
        previous = db.execute("SELECT * FROM camp_controller_xp WHERE seat = ?", (seat,)).fetchone()
        elapsed = 0
        if previous:
            elapsed = previous["elapsed_ms"]
            gap = now - previous["last_seen_ms"]
            if 0 < gap <= CONTROLLER_MAX_POLL_GAP_MS:
                elapsed += gap
        xp, elapsed = divmod(elapsed, CONTROLLER_XP_INTERVAL_MS)
        db.execute("""
            INSERT INTO camp_controller_xp VALUES (?, ?, ?)
            ON CONFLICT(seat) DO UPDATE SET last_seen_ms = excluded.last_seen_ms, elapsed_ms = excluded.elapsed_ms
        """, (seat, now, elapsed))
        if xp:
            self.grant_xp(player, xp)

    def settle_discoveries(self):
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.adventures._now()
            if now is None:
                return
            day = discovery_day(now)
            for row in db.execute("""
                SELECT d.seat, d.day, COUNT(*) AS xp FROM camp_discoveries d
                WHERE d.day < ? GROUP BY d.day, d.seat ORDER BY d.day, d.seat
            """, (day,)).fetchall():
                seat = row["seat"]
                player = json.loads(db.execute("SELECT state FROM camp_players WHERE seat = ?", (seat,)).fetchone()[0])
                if self.grant_xp(player, row["xp"]):
                    player["revision"] += 1
                    db.execute("UPDATE camp_players SET state = ? WHERE seat = ?", (json.dumps(player), seat))
            db.execute("DELETE FROM camp_discoveries WHERE day < ?", (day,))

    def evolve_options(self, player):
        options = []
        for artifact in player["artifacts"]:
            _, discipline, floor = dungeon.ARTIFACTS[artifact]
            level = 10 * floor - 9
            if floor in player["evolution_floors"] or player["level"] < level:
                continue
            foundation = player["foundation"]
            target = (camp_classes.TARGETS[foundation, discipline] if foundation
                      else camp_classes.STARTERS[discipline])
            options.append({"to": target, "artifact": artifact, "floor": floor,
                            "foundation": foundation or discipline})
        return options

    def migrate_player(self, db, player):
        if player["save_version"] == 1:
            used = [dungeon.ARTIFACTS[artifact] for artifact in player["used_artifacts"]
                    if artifact in dungeon.ARTIFACTS]
            floors = sorted({floor for _, _, floor in used})
            foundation = camp_classes.FOUNDATIONS.get(player["class_id"])
            if used and player["used_artifacts"][0] in (1, 2, 3):
                foundation = used[0][1]
            player.update(save_version=2, evolution_floors=floors, evolution_rank=max(floors, default=0),
                          foundation=foundation)
            if player["activity"]["kind"] == "evolution":
                player["activity"] = {"kind": "details"}
        if player["save_version"] == 2:
            if "boss_reset_serial" not in player:
                player["boss_reset_serial"] = self.previous_reset_serial(db)
            player["save_version"] = 3
        elif player["save_version"] != 3:
            raise RuntimeError("Unsupported camp player save version")

    def previous_reset_serial(self, db):
        # The first production roster reset predates the per-save reward cutoff.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'camp_maintenance'").fetchone():
            return 0
        operation = db.execute("""
            SELECT operation FROM camp_maintenance
            WHERE operation = 'reset-roster-2026-12-08'
        """).fetchone()
        if operation is None:
            return 0
        backup = self.database.path.resolve().parents[1] / "backups/goblin-camp" / f"{operation[0]}.sqlite3"
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as snapshot:
            return snapshot.execute("SELECT COALESCE(MAX(serial), 0) FROM expedition_rewards").fetchone()[0]

    def equip_upgrades(self, player, items):
        equipped = player["equipment"]
        upgraded = {}
        for item_id in items:
            item = self.items[item_id]
            slot = item["slot"]
            current = item_stats(self.items[equipped[slot]]) if slot in equipped else {}
            candidate = item_stats(item)
            changes = [candidate.get(key, 0) - current.get(key, 0) for key in candidate.keys() | current.keys()]
            if any(change > 0 for change in changes) and all(change >= 0 for change in changes):
                equipped[slot] = item_id
                upgraded[slot] = item["name"]
        return list(upgraded.values())

    def settle(self, db, player, now, tribe=False):
        activity = player["activity"]
        kind = activity["kind"]
        if tribe and kind in ("train_preview", "training", "battle", "retreat", "evolution"):
            player["activity"] = {"kind": "camp"}
            return "At camp"
        if kind == "expedition":
            status = self.adventures._status(db, activity["id"], player["id"], now)
            reward = status["reward"]
            if reward is None:
                snapshot = status["adventure"]
                remaining = snapshot["remaining_seconds"]
                return f'{snapshot["phase"].title()} · {remaining // 60}:{remaining % 60:02}'
            db.execute("UPDATE expedition_rewards SET acknowledged = 1 WHERE serial = ?", (reward["serial"],))
            player["activity"] = {"kind": "result", "label": "Expedition complete"}
            if not tribe:
                xp = self.grant_xp(player, reward["xp"])
                player["artifacts"] = sorted(set(player["artifacts"] + reward["artifacts"]))
                upgrades = self.equip_upgrades(player, reward["items"])
                player["activity"].update(label=f"Expedition complete · +{xp} XP",
                                          upgrades=upgrades, artifacts=reward["artifacts"])
            snapshot = status["adventure"]
            if snapshot["destination_id"] in dungeon.BOSSES:
                _, boss = dungeon.BOSSES[snapshot["destination_id"]]
                outcome = "Defeated" if snapshot["boss_won"] else "Retreated from"
                player["activity"]["label"] = f'{outcome} {boss["name"]}'
                if not tribe:
                    player["activity"]["label"] += f" · +{xp} XP"
                if reward.get("rescued"):
                    player["activity"]["tribe_message"] = f'Rescued {reward["rescued"]}'
                    recruit = db.execute("SELECT class_id FROM camp_recruits WHERE boss_id = ?", (boss["id"],)).fetchone()
                    if recruit is not None:
                        player["activity"]["recruit_class_id"] = recruit["class_id"]
                elif reward.get("lost"):
                    player["activity"]["tribe_message"] = f'Lost {reward["lost"]} · Defeat their boss to rescue them again'
                if not tribe:
                    key = db.execute("""
                        SELECT dungeon_keys.floor FROM dungeon_keys
                        JOIN dungeon_defeats USING (boss_id) WHERE expedition_id = ?
                    """, (activity["id"],)).fetchone()
                    if key:
                        next_floor = key["floor"] + 1
                        next_name = dungeon.FLOORS.get(next_floor, {}).get("name")
                        player["activity"]["key_message"] = (
                            f"Found the key · Floor {next_floor} unlocked"
                            + (f" · {next_name}" if next_name else " · Opening in a future update")
                        )
        elif kind == "encounter":
            player["activity"] = {"kind": "camp"}
        elif kind in ("training", "battle", "retreat"):
            if now is None:
                return "Waiting for world clock"
            if now < activity["ends"]:
                seconds = (activity["ends"] - now + 999) // 1000
                return f"{kind.title()} · {seconds // 60}:{seconds % 60:02}"
            reward = activity["xp"]
            if reward >= 0:
                reward = self.grant_xp(player, reward)
            else:
                reward = -min(-reward, player["xp"])
                player["xp"] += reward
            player["activity"] = {"kind": "result", "label": f'{activity["label"]} · {reward:+} XP'}
        if not tribe and player["activity"]["kind"] == "camp" and player["offers"]:
            upgrades = self.equip_upgrades(player, player["offers"])
            player["offers"] = []
            if upgrades:
                player["activity"] = {"kind": "result", "label": "Expedition loot", "upgrades": upgrades}
        label = player["activity"].get("label", "At camp" if now is not None else "Waiting for world clock")
        if tribe and label.endswith(" XP"):
            label = label.rsplit(" · ", 1)[0]
        return label

    def options(self, player, active, now, tribe, defeated, expeditions):
        kind = player["activity"]["kind"]
        if (tribe and kind == "expedition" and now is not None and active
                and active.get("tribe_rules") and active["boss_won"] is None):
            return [("retreat", "Run away")]
        if kind == "result":
            artifacts = player["activity"].get("artifacts", [])
            if artifacts and not tribe:
                actions = [("ack", "Keep for later")]
                if any(edge["artifact"] in artifacts for edge in self.evolve_options(player)):
                    actions.insert(0, ("details", "Review class choices"))
                return actions
            return [("ack", "Continue")]
        if kind == "train_preview":
            return [("train", "Start training"), ("cancel", "Back")] if now is not None else [("cancel", "Back")]
        if kind != "camp":
            return []
        actions = [("details", "Tribe" if tribe else "Stats")]
        if now is not None:
            if not tribe:
                actions.insert(0, ("preview", "Train"))
            if tribe:
                actions.insert(0, ("dungeon", "Expedition"))
                for expedition in expeditions:
                    if expedition["boss_won"] is None:
                        _, boss = dungeon.BOSSES[expedition["destination_id"]]
                        actions.append((f'join-{expedition["id"]}', f'Join raid · {boss["name"]}'))
            elif active is None:
                actions.insert(1, ("start", "Expedition"))
            elif not tribe and active["joinable"] and active["destination_id"] not in defeated:
                actions.insert(1, (f'join-{active["id"]}', "Join party"))
        return actions

    def perform(self, db, seat, player, action, now, tribe=False):
        activity = player["activity"]
        if action == "retreat":
            self.adventures.retreat_tribe(db, activity["id"], now)
        elif action == "preview":
            _, bonuses = self.bonuses(player)
            option = self.starter["training"][0]
            training_bonus = bonuses.get("training_xp_percent", 0)
            if self.classes[player["class_id"]].get("passive") == "training":
                training_bonus += 15 + 5 * (player["evolution_rank"] // 3)
            xp = option["base_xp"] * (100 + training_bonus) // 100
            player["activity"] = {"kind": "train_preview", "label": f'Training · {option["duration_seconds"] // 60} min · {xp} XP',
                                  "duration": option["duration_seconds"], "xp": xp}
        elif action == "train":
            player["activity"] = {"kind": "training", "ends": now + activity["duration"] * 1000,
                                  "xp": activity["xp"], "label": "Training complete"}
        elif action.startswith("evolve-"):
            artifact = int(action.removeprefix("evolve-"))
            edge = next(edge for edge in self.evolve_options(player) if edge["artifact"] == artifact)
            target = edge["to"]
            player["foundation"] = edge["foundation"]
            player["evolution_floors"].append(edge["floor"])
            player["evolution_rank"] = max(player["evolution_rank"], edge["floor"])
            player["class_id"] = target
            player["artifacts"].remove(edge["artifact"])
            player["used_artifacts"].append(edge["artifact"])
            player["activity"] = {"kind": "camp"}
            db.execute("UPDATE adventurer_appearances SET class_id = ? WHERE adventurer_id = ?",
                       (target, player["id"]))
        elif action == "details":
            player["activity"] = {"kind": "details"}
        elif action.startswith("confirm-"):
            player["activity"] = {"kind": "evolution", "artifact": int(action.removeprefix("confirm-"))}
        elif action == "dungeon":
            player["activity"] = {"kind": "dungeon"}
        elif action.startswith("floor-"):
            player["activity"] = {"kind": "dungeon", "floor": int(action.removeprefix("floor-"))}
        elif action in ("ack", "cancel"):
            player["activity"] = {"kind": "camp"}
        else:
            request = {
                "device_id": f"pi-camp-{seat}", "adventurer_id": player["id"], "protocol_version": 1,
                "request_id": uuid4().hex, "name": player["name"], "tribe_rules": tribe,
            }
            if not tribe:
                attributes, bonuses = self.bonuses(player)
                power = 3 * player["level"] + sum(attributes[:2]) // 2
                request.update(
                    level=player["level"], combat_power=power + bonuses.get("combat", 0) + bonuses.get("boss", 0),
                    camp_effects=camp_classes.expedition_effects(player, attributes, bonuses),
                    equipment_rarity=self.equipment_rarity, boss_reset_serial=player["boss_reset_serial"],
                    eligible_artifacts=[edge["artifact"] for edge in self.rpg["evolutions"]
                                        if edge["from"] == player["class_id"]
                                        and edge["artifact"] not in player["artifacts"]],
                )
            db.execute("""
                INSERT INTO adventurer_appearances VALUES (?, ?, ?, ?)
                ON CONFLICT(adventurer_id) DO UPDATE SET class_id = excluded.class_id
            """, (player["id"], player["variant"], player["palette"], player["class_id"]))
            if action == "start" or action.startswith("fight-"):
                is_dungeon = action.startswith("fight-")
                boss = action.removeprefix("fight-")
                if tribe and boss.startswith("reserve-"):
                    request["reserve_scouts"] = True
                    boss = boss.removeprefix("reserve-")
                request["destination_id"] = "dungeon_" + boss if is_dungeon else self.adventures.content.destination
                result = self.adventures._start(
                    db, request, json.dumps(request, sort_keys=True, separators=(",", ":")), now,
                    camp_dungeon=is_dungeon,
                )
            else:
                result = self.adventures._join(db, action.removeprefix("join-"), request, now)
            if isinstance(result, Exception):
                player["activity"] = {"kind": "result", "label": str(result)}
            else:
                player["activity"] = {"kind": "expedition", "id": result["adventure"]["id"]}

    def view(self, seat, player, active, now, label, tribe, defeated, expeditions=(), available=0, controller=False):
        options = self.options(player, active, now, tribe, defeated, expeditions)
        lines = [label]
        if tribe and active:
            floor, boss = dungeon.BOSSES[active["destination_id"]]
            lines.append(f'Floor {floor["number"]} · {boss["name"]}')
        if tribe and player["activity"]["kind"] == "expedition" and options and active["party_size"] > sum(
                not member["adventurer_id"].startswith("camp-recruit-") for member in active["party"]):
            lines.append("Running away costs one rescued goblin")
        if controller and tribe and player["activity"]["kind"] in ("camp", "dungeon"):
            options = [(action, title) for action, title in options
                       if action != "dungeon" and not action.startswith("join-")]
            if player["activity"]["kind"] == "dungeon":
                options = [("cancel", "Back")]
                lines = ["At camp"]
            if now is not None:
                busy = {raid["destination_id"] for raid in expeditions}
                # Prefer the deeper floor when two encounters need the same party.
                target = max((
                    (required, floor["number"], boss["id"])
                    for destination, (floor, boss) in dungeon.BOSSES.items()
                    if destination not in defeated and destination not in busy
                    and (required := dungeon.required_party_size(floor, boss)) <= 1 + available
                ), default=None)
                if target:
                    options.insert(0, (f"fight-{target[2]}", "Expedition"))
                else:
                    lines.append("No expedition available")
        elif player["activity"]["kind"] == "dungeon":
            options = [("cancel", "Back")]
            if tribe:
                party_size = 1 + available
                raiding = {expedition["destination_id"]: expedition for expedition in expeditions}
                number = player["activity"].get("floor")
                if number is None:
                    lines = [f"Choose a dungeon floor · Up to {party_size} available"]
                    next_floor = None
                    for floor in dungeon.FLOORS.values():
                        number = floor["number"]
                        if all(f'dungeon_{boss["id"]}' in defeated for boss in floor["bosses"]):
                            continue
                        if party_size < dungeon.floor_party_size(number):
                            next_floor = number
                            break
                        title = f'Floor {number} · {floor["name"]}'
                        if now is not None:
                            options.append((f"floor-{number}", title))
                    if next_floor is not None:
                        lines.append(f"Floor {next_floor} opens with {dungeon.floor_party_size(next_floor)} goblins")
                    elif len(options) == 1 and now is not None:
                        lines = ["No floors with goblins to rescue"]
                else:
                    floor = dungeon.FLOORS[number]
                    lines = [floor["name"], f"Available · {party_size} goblin" + ("s" if party_size != 1 else "")]
                    options = [("dungeon", "Back to floors")]
                    new_classes = dungeon.RECRUIT_CLASS_UNLOCKS.get(number, ())
                    if number > 1 and new_classes:
                        lines.append("New recruit classes · " + ", ".join(dungeon.RECRUIT_ART[i][0] for i in new_classes))
                    floor_available = party_size >= dungeon.floor_party_size(number)
                    if not floor_available:
                        lines.append(f"This floor needs {dungeon.floor_party_size(number)} goblins")
                    for boss in floor["bosses"]:
                        title = f'{boss["name"]} · {boss["room"]}'
                        if f'dungeon_{boss["id"]}' in defeated:
                            lines.append(f"{title} · Goblin rescued")
                        elif f'dungeon_{boss["id"]}' in raiding:
                            expedition = raiding[f'dungeon_{boss["id"]}']
                            if now is not None and expedition["boss_won"] is None:
                                options.append((f'join-{expedition["id"]}', f"Join raid · {title}"))
                            else:
                                lines.append(f"{title} · Raid returning")
                        elif floor_available and now is not None:
                            required = dungeon.required_party_size(floor, boss)
                            requirement = f"Needs {required} goblin" + ("s" if required != 1 else "")
                            options.append((f'fight-{boss["id"]}', f"{title} · {requirement}"))
                            if party_size > required:
                                options.append((f'fight-reserve-{boss["id"]}',
                                                f'{boss["name"]} · Send only {required}'))
                if now is None:
                    lines.append("Waiting for world clock")
        elif tribe and player["activity"]["kind"] == "details":
            options = [("cancel", "Back")]
            scouts = len(defeated)
            lines = [f"Camp roster · {4 + scouts} goblins",
                     f"Scouts at camp · {available} of {scouts}"]
        elif player["activity"]["kind"] == "details":
            options = [("cancel", "Back"), *(
                (f'confirm-{edge["artifact"]}', f'{self.artifacts[edge["artifact"]]} → {self.classes[edge["to"]]["name"]}')
                for edge in self.evolve_options(player)
            )]
            lines = [
                player["personality"] + " · " + "  ".join(
                    f"{name} {value}" for name, value in zip(ATTRIBUTES, player["attributes"])),
                " / ".join(self.items[i]["name"] for i in player["equipment"].values()),
                *(
                    f'{self.artifacts[artifact]} · Floor {floor}'
                    + (" · Evolution used" if floor in player["evolution_floors"]
                       else f" · Opens at level {10 * floor - 9}" if player["level"] < 10 * floor - 9 else "")
                    for artifact in player["artifacts"]
                    for _, _, floor in [dungeon.ARTIFACTS[artifact]]
                ),
            ]
        elif player["activity"]["kind"] == "evolution":
            artifact = player["activity"]["artifact"]
            edge = next(edge for edge in self.evolve_options(player) if edge["artifact"] == artifact)
            target = edge["to"]
            options = [("details", "Back"), (f"evolve-{artifact}", "Confirm evolution")]
            lines = [f'Evolve to {self.classes[target]["name"]}?',
                     f'Uses {self.artifacts[artifact]} and your Floor {edge["floor"]} evolution',
                     self.classes[target].get("description", camp_classes.PASSIVES.get(target, ""))]
        elif player["activity"]["kind"] == "result":
            upgrades = player["activity"].get("upgrades", [])
            artifacts = player["activity"].get("artifacts", [])
            if upgrades and not tribe:
                lines.append("Equipped " + ", ".join(upgrades))
            if artifacts and not tribe:
                lines.append("Class artifact found · " + ", ".join(self.artifacts[item] for item in artifacts))
            if not tribe and player["activity"].get("key_message"):
                lines.append(player["activity"]["key_message"])
            if player["activity"].get("tribe_message"):
                lines.append(player["activity"]["tribe_message"])
            recruit_class = dungeon.RECRUIT_ART.get(player["activity"].get("recruit_class_id"))
            if recruit_class:
                lines.append(f"Recruit class · {recruit_class[0]}")
        scene = {}
        if controller and seat in (1, 2) and tribe and active and player["activity"]["kind"] == "expedition":
            from .dungeon_display import card_scene
            scene["card_scene"] = card_scene(floor, boss, active)
        return {**scene, "seat": seat, "name": player["name"], "gender": "girl" if seat == 4 else "boy",
                "level": 1 if tribe else player["level"], "class_id": player["class_id"],
                "evolution_rank": 0 if tribe else player["evolution_rank"],
                "class_name": "Leader" if tribe else self.classes[player["class_id"]]["name"],
                "palette": player["palette"], "variant": player["variant"],
                "xp": 0 if tribe else player["xp"], "revision": player["revision"],
                "kind": player["activity"]["kind"], "lines": lines, "options": options,
                "equipment": {} if tribe else player["equipment"].copy(),
                **({"expedition_id": active["id"]} if tribe and active else {})}

    def snapshot(self, command=None, *, controller_seat=None, browser_dungeon=False):
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.adventures._now()
            expeditions = self.adventures._active_expeditions(db, now)
            tribe = [expedition for expedition in expeditions if expedition.get("tribe_rules")]
            legacy = next((expedition for expedition in expeditions if not expedition.get("tribe_rules")), None)
            recruits = dungeon.recruits(db) if browser_dungeon else []
            rescued_bosses = {f'dungeon_{row["boss_id"]}' for row in recruits}
            event = danger.update(db, now) if browser_dungeon else {}
            home = [r["seat"] for r in dungeon.available_recruits(db, tribe)] if browser_dungeon else []
            available = len(home)

            rows = db.execute("SELECT * FROM camp_players ORDER BY seat").fetchall()
            states = {row["seat"]: json.loads(row["state"]) for row in rows}
            strength = {seat: 1 + sum(r["rescued_by"] == camp_adventurer_id(seat) for r in recruits)
                        for seat in states}
            if browser_dungeon:
                strength[KING_SEAT] = states[KING_SEAT].get("king_size", strength[KING_SEAT])

            if (event.get("phase") == "warning" and home and now is not None
                    and controller_seat is None and command and command.seat == 1
                    and command.revision == states[1]["revision"]
                    and command.action == "danger-" + event["token"]):
                danger.begin(db, event, now, home)
                available -= len(event["captives"])

            def player_expedition(player):
                if not browser_dungeon:
                    return legacy
                return next((expedition for expedition in tribe
                             if expedition["id"] == player["activity"].get("id")), None)

            def current_view(seat, player, label, defeated):
                view = self.view(seat, player, player_expedition(player), now, label, browser_dungeon,
                                 defeated, tribe, available, controller=seat == controller_seat)
                if not browser_dungeon:
                    return view
                king = strength[KING_SEAT]
                if seat == KING_SEAT:
                    view["class_name"] = "Goblin King · Admin"
                    view["options"] = []
                    if view["kind"] != "expedition":
                        view["lines"] = [f"King's tribe: {king}"]
                        if controller_seat == KING_SEAT:
                            view["options"] = [(key, f"{delta:+d} goblin")
                                               for key, delta in KING_ADJUSTMENTS.items()
                                               if 1 <= king + delta <= 1 + len(dungeon.BOSSES)]
                elif seat in CHALLENGERS and view["kind"] == "camp" and now is not None:
                    options = view["options"]
                    index = int(bool(options) and options[0][1] == "Expedition")
                    options.insert(index, ("challenge", "Challenge King"))
                    view["lines"].append(f"Your tribe: {strength[seat]} · King: {king}")
                if event.get("leader") == seat:
                    remaining = max(0, (event["return_at"] - now + 999) // 1000) if now is not None else None
                    timer = f" · {remaining // 60}:{remaining % 60:02}" if remaining is not None else ""
                    view.update(kind="rescue", options=[], lines=["Rescuing scouts" + timer])
                elif event.get("phase") == "attack" and view["kind"] != "expedition":
                    view["options"] = []
                elif (event.get("phase") == "missing" and view["kind"] == "camp"
                      and seat != KING_SEAT and now is not None and controller_seat is None):
                    names = ", ".join(r["name"] for r in recruits if r["seat"] in event["captives"])
                    view["lines"].append(f'{event["monster"]} took {names}')
                    view["options"].insert(0, ("rescue-" + event["token"], "Rescue scouts · 15 min"))
                return view

            players = []
            for seat, player in states.items():
                started_rescue = False
                original = json.dumps(player)
                self.migrate_player(db, player)
                label = self.settle(db, player, now, browser_dungeon)
                if browser_dungeon and seat == KING_SEAT and player["activity"]["kind"] != "expedition":
                    player["activity"] = {"kind": "camp"}
                active = player_expedition(player)
                defeated = rescued_bosses
                if not browser_dungeon and active and active["destination_id"] in dungeon.BOSSES:
                    defeated = dungeon.player_defeats(db, player["id"], player["boss_reset_serial"])
                view = current_view(seat, player, label, defeated)
                action = command.action if command and command.seat == seat else None
                if (controller_seat in (None, seat) and command and command.seat == seat and command.revision == player["revision"]
                        and json.dumps(player) == original and action in dict(view["options"])):
                    if action.startswith("rescue-"):
                        danger.rescue(db, event, now, seat)
                        started_rescue = True
                    elif action in KING_ADJUSTMENTS:
                        strength[seat] += KING_ADJUSTMENTS[action]
                        player["king_size"] = strength[seat]
                    elif action == "challenge":
                        ours, king = strength[seat], strength[KING_SEAT]
                        outcome = "Victory" if ours > king else "Defeat" if ours < king else "Draw"
                        player["activity"] = {"kind": "result", "label": f"{outcome} against the Goblin King",
                                              "tribe_message": f"Your tribe: {ours} · King: {king}"}
                    else:
                        self.perform(db, seat, player, action, now, browser_dungeon)
                    expeditions = self.adventures._active_expeditions(db, now)
                    tribe = [expedition for expedition in expeditions if expedition.get("tribe_rules")]
                    legacy = next((expedition for expedition in expeditions if not expedition.get("tribe_rules")), None)
                    available = len(dungeon.available_recruits(db, tribe)) if browser_dungeon else 0
                    label = self.settle(db, player, now, browser_dungeon)
                if seat == controller_seat and now is not None and not browser_dungeon:
                    self.credit_controller_time(db, seat, player, now)
                if json.dumps(player) != original or started_rescue:
                    player["revision"] += 1
                    db.execute("UPDATE camp_players SET state = ? WHERE seat = ?", (json.dumps(player), seat))
                players.append((seat, player, label, defeated))
            views = [current_view(*entry) for entry in players]
            if browser_dungeon and controller_seat is None:
                for view in views:
                    leader = camp_adventurer_id(view["seat"])
                    view["rescued_count"] = sum(row["rescued_by"] == leader for row in recruits)
                if event.get("phase") == "warning" and available and now is not None:
                    views[0]["danger"] = {"action": "danger-" + event["token"]}
                elif event.get("phase") == "missing":
                    names = [r["name"] for r in recruits if r["seat"] in event["captives"]]
                    views[0]["danger"] = {"missing": names, "monsterName": event["monster"]}
                elif event.get("phase") == "attack" and now is not None:
                    views[0]["danger"] = {"monster": event["monster"], "elapsed": (now - event["start"]) / 1000,
                                          "captives": event["captives"]}
                away_ids = dungeon.away_ids(tribe)
                for row in recruits:
                    member = dungeon.recruit_member(row)
                    away = member["adventurer_id"] in away_ids
                    views.append({**member, "seat": row["seat"], "class_name": dungeon.RECRUIT_ART[member["class_id"]][0],
                                  "kind": "expedition" if away else "camp", "options": [],
                                  "lines": ["On expedition" if away else "Travels with the tribe"]})
                    if row["seat"] in event.get("captives", ()) and event["phase"] != "attack":
                        views[-1].update(kind="captive", lines=["Kidnapped"])
            return views
