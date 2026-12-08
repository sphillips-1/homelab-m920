"""Browser dungeon content and persistent floor progress."""

import json
from pathlib import Path

LEGACY_CONTENT = json.loads(Path(__file__).with_name("dungeon-v1.json").read_text(encoding="utf-8"))
CONTENT = json.loads(Path(__file__).with_name("dungeon-v2.json").read_text(encoding="utf-8"))
if CONTENT["schema_version"] != 2:
    raise ValueError("Unsupported dungeon content schema version")
DISCIPLINES = ("martial", "arcane", "guile", "nature")
ARTIFACTS = {
    artifact: (name, discipline, floor)
    for artifact, name, discipline, floor in CONTENT["early_artifacts"]
}
FLOORS = {floor["number"]: floor for floor in LEGACY_CONTENT["floors"]}
for number, drops in enumerate(CONTENT["revised_drops"], 1):
    FLOORS[number] = {
        **FLOORS[number],
        "bosses": [
            {**boss, "artifact": artifact}
            for boss, artifact in zip(FLOORS[number]["bosses"], drops, strict=True)
        ],
    }

templates = [(2, 0), (1, 1), (1, 2), (3, 4), (3, 3)]
rooms = ("Guard post", "Ritual chamber", "Hidden passage", "Sanctuary", "Great hall")
for number, name, hub, tint, art_floor, names, loot in CONTENT["deeper_floors"]:
    bosses = []
    for index, ((source, slot), boss_name, room) in enumerate(zip(templates, names, rooms, strict=True)):
        template = FLOORS[source]["bosses"][slot]
        artifact = None
        if index < len(loot):
            artifact = 18 + (number - 4) * len(DISCIPLINES) + index
            ARTIFACTS[artifact] = (loot[index], DISCIPLINES[index], number)
        bosses.append({
            **template, "id": f"floor-{number}-{index + 1}", "name": boss_name,
            "room": room, "art": template["id"], "artifact": artifact, "tint": tint,
        })
    FLOORS[number] = {
        "number": number, "name": name, "hub": hub, "bosses": bosses,
        "art_floor": art_floor, "tint": tint,
    }
LEVEL_CAP = max(FLOORS) * 10
BOSSES = {
    f'dungeon_{boss["id"]}': (floor, boss)
    for floor in FLOORS.values() for boss in floor["bosses"]
}


def progress(db):
    defeated = {row[0] for row in db.execute("SELECT boss_id FROM dungeon_defeats")}
    unlocked = 1 + db.execute("""
        SELECT COALESCE(MAX(floor), 0) FROM dungeon_keys
        JOIN dungeon_defeats ON dungeon_defeats.boss_id = dungeon_keys.boss_id
    """).fetchone()[0]
    return unlocked, defeated


def player_defeats(db, adventurer, after_serial):
    return {
        row[0] for row in db.execute("""
            SELECT expeditions.destination_id
            FROM expedition_rewards
            JOIN expeditions ON expeditions.id = expedition_rewards.expedition_id
            WHERE expedition_rewards.adventurer_id = ? AND expedition_rewards.serial > ?
              AND json_extract(expeditions.plan, '$.dungeon_floor') IS NOT NULL
              AND json_extract(expeditions.state, '$.boss_won') = 1
        """, (adventurer, after_serial))
    }


def plan(db, destination, rng, now, journey_plan):
    floor, boss = BOSSES[destination]
    number = floor["number"]
    carriers = [entry["id"] for entry in floor["bosses"]]
    row = db.execute("SELECT boss_id FROM dungeon_keys WHERE floor = ?", (number,)).fetchone()
    carrier = None
    if row is None and number < max(FLOORS):
        carrier = rng.choice(carriers)
        db.execute("INSERT INTO dungeon_keys VALUES (?, ?)", (number, carrier))
    elif row is not None:
        carrier = row["boss_id"]
    journey_ends = now + 90_000
    boss_ends = journey_ends + 24_000
    return {
        **journey_plan,
        "dungeon_version": CONTENT["content_version"],
        "dungeon_floor": number,
        "dungeon_boss_id": boss["id"],
        "dungeon_artifact": boss["artifact"],
        "dungeon_key": carrier == boss["id"],
        "journey_ends": journey_ends,
        "encounter_starts": now + 35_000,
        "encounter_ends": now + 45_000,
        "event": floor["hub"],
        "boss_name": boss["name"],
        "boss_ends": boss_ends,
        "return_ends": boss_ends + 15_000,
        "boss_difficulty": (23 if number == 1 else 30 * number + 2) + carriers.index(boss["id"]),
        "journey_xp": 40 * number,
        "victory_xp": 60 * number,
    }
