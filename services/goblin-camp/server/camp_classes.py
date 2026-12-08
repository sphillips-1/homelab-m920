"""Browser camp class combinations and passive tuning."""

from .dungeon import DISCIPLINES

STARTERS = dict(zip(DISCIPLINES, (2, 3, 4, 17), strict=True))
FOUNDATIONS = {
    2: "martial", 3: "arcane", 4: "guile", 5: "martial", 6: "martial",
    7: "arcane", 8: "martial", 9: "guile", 10: "guile", 11: "martial",
    12: "martial", 13: "guile", 14: "arcane", 15: "arcane", 16: "martial",
    17: "nature",
}
GROWTH = {
    "martial": (40, 15, 5, 30, 10),
    "arcane": (5, 10, 45, 20, 20),
    "guile": (15, 35, 5, 15, 30),
    "nature": (10, 15, 25, 40, 10),
}
SPECIALIZATIONS = {
    "martial": (
        ("Champion", "champion", "Adds steady power to boss checks."),
        ("Sellsword", "intelligence", "Adds boss power from Intelligence."),
        ("Duelist", "duelist", "Rerolls a low boss die when solo and keeps the higher roll."),
        ("Warden", "retreat", "Shortens the party’s retreat after a loss."),
    ),
    "arcane": (
        ("Battlemage", "endurance", "Adds boss power from Endurance."),
        ("Archmage", "intelligence", "Adds boss power from Intelligence."),
        ("Illusionist", "illusion", "Rerolls its own die once when the party narrowly misses."),
        ("Stormcaller", "storm", "Gains boss power for each other party member."),
    ),
    "guile": (
        ("Brigand", "dexterity", "Adds boss power from Dexterity."),
        ("Arcane Trickster", "minimum_roll", "Raises its minimum boss die result."),
        ("Master Thief", "treasure", "Improves the rarity of its equipment drops."),
        ("Ranger", "solo_travel", "Speeds up the approach, especially when solo."),
    ),
    "nature": (
        ("Beast Knight", "companion", "Gains boss power from a companion when solo."),
        ("Shaman", "support", "Adds boss power for each ally."),
        ("Wild Scout", "party_travel", "Speeds up the approach as the party grows."),
        ("Grovekeeper", "training", "Gains more XP from training."),
    ),
}

CLASSES = {
    17: {"name": "Druid", "growth": GROWTH["nature"], "bonuses": {}},
}
TARGETS = {}
for row, (foundation, entries) in enumerate(SPECIALIZATIONS.items()):
    for column, (discipline, (name, passive, description)) in enumerate(zip(DISCIPLINES, entries, strict=True)):
        class_id = 18 + row * len(DISCIPLINES) + column
        growth = [(2 * base + added) // 3 for base, added in zip(GROWTH[foundation], GROWTH[discipline])]
        growth[growth.index(max(growth))] += 100 - sum(growth)
        CLASSES[class_id] = {
            "name": name, "growth": growth, "bonuses": {}, "passive": passive, "description": description,
        }
        FOUNDATIONS[class_id] = foundation
        TARGETS[foundation, discipline] = class_id

PASSIVES = {
    2: "Adds steady combat power.",
    3: "Adds extra power against bosses.",
    4: "Improves the rarity of its equipment drops.",
    17: "Speeds up the expedition approach.",
}

# Existing sprites can represent the new classes until their own artwork is available.
APPEARANCES = {17: 3}
for (foundation, discipline), class_id in TARGETS.items():
    APPEARANCES[class_id] = (
        7 if CLASSES[class_id]["passive"] == "illusion"
        else 6 if foundation == "martial" and discipline == "arcane"
        else APPEARANCES.get(STARTERS[foundation], STARTERS[foundation])
    )


def expedition_effects(player, attributes, bonuses):
    class_id = player["class_id"]
    passive = CLASSES.get(class_id, {}).get("passive")
    rank = 1 + player["evolution_rank"] // 3
    if class_id == 17:
        return {"travel": 8 + rank * 2}
    if passive in ("intelligence", "endurance", "dexterity"):
        stat = attributes[{"intelligence": 2, "endurance": 3, "dexterity": 1}[passive]]
        return {"power": min(3 + rank * 2, 2 + stat // 5)}
    if passive == "champion":
        return {"power": 4 + rank}
    if passive == "treasure" or bonuses.get("treasure"):
        return {"treasure": 15 + rank * 5 if passive else bonuses["treasure"]}
    if passive in ("solo_travel", "party_travel"):
        return {passive: 10 + rank * 2}
    if passive in ("duelist", "illusion", "minimum_roll", "storm", "companion", "support", "retreat"):
        return {passive: rank}
    return {}
