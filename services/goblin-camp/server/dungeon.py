"""Browser dungeon content and persistent floor progress."""

import json
from . import danger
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
TRIBE_RULES_VERSION = 2
RECRUIT_POWER = 5
# Class IDs are independent of the earlier evolution catalog and save slots.
RECRUIT_ART = {
    40: ("Archer", "Archer"),
    41: ("Orc", "Orc"),
    42: ("Soldier", "Soldier"),
    43: ("Swordsman", "Swordsman"),
    44: ("Skeleton", "Skeleton"),
    45: ("Priest", "Priest"),
    46: ("Lancer", "Lancer"),
    47: ("Skeleton Archer", "Skeleton Archer"),
    48: ("Wizard", "Wizard"),
    49: ("Armored Axeman", "Armored Axeman"),
    50: ("Knight", "Knight"),
    51: ("Armored Orc", "Armored Orc"),
    52: ("Greatsword Skeleton", "Greatsword Skeleton"),
    53: ("Armored Skeleton", "Armored Skeleton"),
    54: ("Elite Orc", "Elite Orc"),
    55: ("Knight Templar", "Knight Templar"),
    56: ("Necromancer", "Necromancer"),
    57: ("Orc Rider", "Orc rider"),
}
RECRUIT_CLASS_UNLOCKS = {
    1: (40, 41, 42, 43, 44),
    4: (45, 46, 47, 48),
    7: (49, 50, 51, 52),
    10: (53, 54, 55, 56, 57),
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


def floor_party_size(number):
    return 1 + 3 * (number - 1)


def required_party_size(floor, boss):
    return floor_party_size(floor["number"]) + floor["bosses"].index(boss)


def recruit_classes(floor):
    return tuple(class_id for unlock_floor, classes in RECRUIT_CLASS_UNLOCKS.items()
                 if unlock_floor <= floor for class_id in classes)


def recruits(db):
    return db.execute("SELECT * FROM camp_recruits WHERE present = 1 ORDER BY seat").fetchall()


def away_ids(expeditions):
    return {member["adventurer_id"] for expedition in expeditions for member in expedition["party"]}


def available_recruits(db, expeditions):
    away = away_ids(expeditions)
    captives = danger.load(db).get('captives', ())
    return [row for row in recruits(db) if row['seat'] not in captives and f'camp-recruit-{row["seat"]}' not in away]


def recruit_member(row):
    return {"adventurer_id": f'camp-recruit-{row["seat"]}', "name": row["name"],
            "level": 1, "class_id": row["class_id"], "variant": "ant" if row["seat"] % 2 else "cat",
            "palette": row["seat"] % 8}


def settle_tribe(db, plan, won, rng, leader_id):
    if won:
        boss = plan["dungeon_boss_id"]
        row = db.execute("SELECT * FROM camp_recruits WHERE boss_id = ?", (boss,)).fetchone()
        if row is None:
            seat = db.execute("SELECT COALESCE(MAX(seat), 4) + 1 FROM camp_recruits").fetchone()[0]
            name = f'{plan["boss_name"]}’s Scout'
            class_id = rng.choice(recruit_classes(plan["dungeon_floor"]))
            db.execute("INSERT INTO camp_recruits(seat, boss_id, name, present, class_id, rescued_by) "
                       "VALUES (?, ?, ?, 1, ?, ?)",
                       (seat, boss, name, class_id, leader_id))
            return {"rescued": name, "recruit_class_id": class_id}
        db.execute("UPDATE camp_recruits SET present = 1, rescued_by = ? WHERE seat = ?", (leader_id, row["seat"]))
        return {"rescued": row["name"], "recruit_class_id": row["class_id"]}
    if plan["recruits"]:
        lost = plan["recruits"][-1]
        db.execute("UPDATE camp_recruits SET present = 0 WHERE seat = ?",
                   (int(lost["adventurer_id"].rsplit("-", 1)[1]),))
        return {"lost": lost["name"]}
    return {}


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


def plan(db, destination, rng, now, journey_plan, *, use_keys=True):
    floor, boss = BOSSES[destination]
    number = floor["number"]
    carriers = [entry["id"] for entry in floor["bosses"]]
    row = db.execute("SELECT boss_id FROM dungeon_keys WHERE floor = ?", (number,)).fetchone() if use_keys else None
    carrier = None
    if use_keys and row is None and number < max(FLOORS):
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
