"""Persistent personal progression for the four seats at Goblin Camp."""

import json
import random
from pathlib import Path
from uuid import uuid4

CONTENT = Path(__file__).resolve().parents[3] / "shared" / "content"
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
        self.artifacts = {entry["id"]: entry["name"] for entry in self.rpg["artifacts"]}
        with self.database.connection() as db:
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
            existing = {row["seat"] for row in db.execute("SELECT seat FROM camp_players")}
        seats = range(1, 5)
        for seat in seats:
            if seat not in existing:
                device = f"pi-camp-{seat}"
                self.database.register(device, device, camp_adventurer_id(seat))

        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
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

    def new_player(self, seat, name):
        return {
            "save_version": 1, "id": camp_adventurer_id(seat), "revision": 0,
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
        while player["level"] < 50:
            threshold = curve["first_level_xp"] + (player["level"] - 1) * curve["xp_increase_per_level"]
            if xp < threshold:
                break
            xp -= threshold
            player["level"] += 1
            for attribute in self.rng.choices(range(5), weights=growth, k=3):
                player["attributes"][attribute] += 1
        player["xp"] = xp if player["level"] < 50 else 0
        return reward if player["level"] < 50 else max(0, reward - xp)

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
        return [edge for edge in self.rpg["evolutions"] if edge["from"] == player["class_id"]
                and edge["artifact"] in player["artifacts"] and edge["level"] <= player["level"]]

    def equip_upgrades(self, player, items):
        equipped = player["equipment"]
        upgraded = {}
        for item_id in items:
            item = self.items[item_id]
            slot = item["slot"]
            current = item_stats(self.items[equipped[slot]])
            candidate = item_stats(item)
            changes = [candidate.get(key, 0) - current.get(key, 0) for key in candidate.keys() | current.keys()]
            if any(change > 0 for change in changes) and all(change >= 0 for change in changes):
                equipped[slot] = item_id
                upgraded[slot] = item["name"]
        return list(upgraded.values())

    def settle(self, db, player, now):
        activity = player["activity"]
        kind = activity["kind"]
        if kind == "expedition":
            status = self.adventures._status(db, activity["id"], player["id"], now)
            reward = status["reward"]
            if reward is None:
                snapshot = status["adventure"]
                remaining = snapshot["remaining_seconds"]
                return f'{snapshot["phase"].title()} · {remaining // 60}:{remaining % 60:02}'
            xp = self.grant_xp(player, reward["xp"])
            player["artifacts"] = sorted(set(player["artifacts"] + reward["artifacts"]))
            upgrades = self.equip_upgrades(player, reward["items"])
            db.execute("UPDATE expedition_rewards SET acknowledged = 1 WHERE serial = ?", (reward["serial"],))
            player["activity"] = {"kind": "result", "label": f"Expedition complete · +{xp} XP",
                                  "upgrades": upgrades, "artifacts": reward["artifacts"]}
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
        if player["activity"]["kind"] == "camp" and player["offers"]:
            upgrades = self.equip_upgrades(player, player["offers"])
            player["offers"] = []
            if upgrades:
                player["activity"] = {"kind": "result", "label": "Expedition loot", "upgrades": upgrades}
        return player["activity"].get("label", "At camp" if now is not None else "Waiting for world clock")

    def options(self, player, active, now):
        kind = player["activity"]["kind"]
        if kind == "result":
            artifacts = player["activity"].get("artifacts", [])
            if artifacts:
                actions = [("ack", "Keep for later")]
                if any(edge["artifact"] in artifacts for edge in self.evolve_options(player)):
                    actions.insert(0, ("details", "Review class choices"))
                return actions
            return [("ack", "Continue")]
        if kind == "train_preview":
            return [("train", "Start training"), ("cancel", "Back")] if now is not None else [("cancel", "Back")]
        if kind != "camp":
            return []
        actions = [("details", "Stats")]
        if now is not None:
            actions.insert(0, ("preview", "Train"))
            if active is None:
                actions.insert(1, ("start", "Expedition"))
            elif active["joinable"]:
                actions.insert(1, (f'join-{active["id"]}', "Join party"))
        return actions

    def perform(self, db, seat, player, action, now):
        activity = player["activity"]
        attributes, bonuses = self.bonuses(player)
        power = 3 * player["level"] + sum(attributes[:2]) // 2 + bonuses.get("combat", 0)
        if action == "preview":
            option = self.starter["training"][0]
            xp = option["base_xp"] * (100 + bonuses.get("training_xp_percent", 0)) // 100
            player["activity"] = {"kind": "train_preview", "label": f'Training · {option["duration_seconds"] // 60} min · {xp} XP',
                                  "duration": option["duration_seconds"], "xp": xp}
        elif action == "train":
            player["activity"] = {"kind": "training", "ends": now + activity["duration"] * 1000,
                                  "xp": activity["xp"], "label": "Training complete"}
        elif action.startswith("evolve-"):
            target = int(action.removeprefix("evolve-"))
            edge = next(edge for edge in self.evolve_options(player) if edge["to"] == target)
            player["class_id"] = target
            player["artifacts"].remove(edge["artifact"])
            player["used_artifacts"].append(edge["artifact"])
            player["activity"] = {"kind": "camp"}
            db.execute("UPDATE adventurer_appearances SET class_id = ? WHERE adventurer_id = ?",
                       (target, player["id"]))
        elif action == "details":
            player["activity"] = {"kind": "details"}
        elif action.startswith("confirm-"):
            player["activity"] = {"kind": "evolution", "target": int(action.removeprefix("confirm-"))}
        elif action in ("ack", "cancel"):
            player["activity"] = {"kind": "camp"}
        else:
            request = {
                "device_id": f"pi-camp-{seat}", "adventurer_id": player["id"], "protocol_version": 1,
                "request_id": uuid4().hex, "level": player["level"], "combat_power": power + bonuses.get("boss", 0),
                "name": player["name"],
                "eligible_artifacts": [edge["artifact"] for edge in self.rpg["evolutions"]
                                       if edge["from"] == player["class_id"]
                                       and edge["artifact"] not in player["artifacts"]],
            }
            db.execute("""
                INSERT INTO adventurer_appearances VALUES (?, ?, ?, ?)
                ON CONFLICT(adventurer_id) DO UPDATE SET class_id = excluded.class_id
            """, (player["id"], player["variant"], player["palette"], player["class_id"]))
            if action == "start":
                request["destination_id"] = self.adventures.content.destination
                result = self.adventures._start(db, request, json.dumps(request, sort_keys=True, separators=(",", ":")), now)
            else:
                result = self.adventures._join(db, action.removeprefix("join-"), request, now)
            if isinstance(result, Exception):
                player["activity"] = {"kind": "result", "label": str(result)}
            else:
                player["activity"] = {"kind": "expedition", "id": result["adventure"]["id"]}

    def view(self, seat, player, active, now, label):
        options = self.options(player, active, now)
        lines = [label]
        if player["activity"]["kind"] == "details":
            options = [("cancel", "Back"), *((f'confirm-{edge["to"]}', self.classes[edge["to"]]["name"])
                        for edge in self.evolve_options(player))]
            lines = [
                player["personality"] + " · " + "  ".join(
                    f"{name} {value}" for name, value in zip(ATTRIBUTES, player["attributes"])),
                " / ".join(self.items[i]["name"] for i in player["equipment"].values()),
                " / ".join(self.artifacts[i] for i in player["artifacts"]) or "No evolution artifacts",
            ]
        elif player["activity"]["kind"] == "evolution":
            target = player["activity"]["target"]
            options = [("details", "Back"), (f"evolve-{target}", "Confirm evolution")]
            edge = next(edge for edge in self.evolve_options(player) if edge["to"] == target)
            lines = [f'Evolve to {self.classes[target]["name"]}?', f'Uses {self.artifacts[edge["artifact"]]} permanently']
        elif player["activity"]["kind"] == "result":
            upgrades = player["activity"].get("upgrades", [])
            artifacts = player["activity"].get("artifacts", [])
            if upgrades:
                lines.append("Equipped " + ", ".join(upgrades))
            if artifacts:
                lines.append("Class artifact found · " + ", ".join(self.artifacts[item] for item in artifacts))
        return {"name": player["name"], "gender": "girl" if seat == 4 else "boy",
                "level": player["level"], "class_id": player["class_id"],
                "class_name": self.classes[player["class_id"]]["name"], "palette": player["palette"],
                "variant": player["variant"], "xp": player["xp"], "revision": player["revision"],
                "kind": player["activity"]["kind"], "lines": lines, "options": options,
                "equipment": player["equipment"].copy()}

    def snapshot(self, command=None, *, controller_seat=None):
        with self.database.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.adventures._now()
            active = self.adventures._current(db, now)
            players = []
            for row in db.execute("SELECT * FROM camp_players ORDER BY seat").fetchall():
                seat = row["seat"]
                player = json.loads(row["state"])
                if player["save_version"] != 1:
                    raise RuntimeError("Unsupported camp player save version")
                original = json.dumps(player)
                label = self.settle(db, player, now)
                view = self.view(seat, player, active, now, label)
                if (command and command.seat == seat and command.revision == player["revision"]
                        and json.dumps(player) == original and command.action in dict(view["options"])):
                    self.perform(db, seat, player, command.action, now)
                    active = self.adventures._current(db, now)
                    label = self.settle(db, player, now)
                if seat == controller_seat and now is not None:
                    self.credit_controller_time(db, seat, player, now)
                if json.dumps(player) != original:
                    player["revision"] += 1
                    db.execute("UPDATE camp_players SET state = ? WHERE seat = ?", (json.dumps(player), seat))
                players.append((seat, player, label))
            return [self.view(seat, player, active, now, label) for seat, player, label in players]
