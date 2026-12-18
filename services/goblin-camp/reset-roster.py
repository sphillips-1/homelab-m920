"""Back up the production world and reset the requested Camp slots once."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


database, backup_dir = map(Path, sys.argv[1:3])
expected_world, operation = sys.argv[3:5]
if operation not in ("reset-roster-2026-12-08", "reset-ant-cat-2026-12-18"):
    raise SystemExit("Unknown maintenance operation")
pair = operation == "reset-ant-cat-2026-12-18"
os.umask(0o077)
backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
backup = backup_dir / f"{operation}.sqlite3"

with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=15)) as db, db:
    db.execute("BEGIN IMMEDIATE")
    if db.execute("SELECT world_id FROM world WHERE singleton = 1").fetchone() != (expected_world,):
        raise SystemExit("Reset target does not match the deployed world")
    db.execute("CREATE TABLE IF NOT EXISTS camp_maintenance (operation TEXT PRIMARY KEY)")
    if db.execute("SELECT 1 FROM camp_maintenance WHERE operation = ?", (operation,)).fetchone():
        print(f"Roster reset already applied. Backup: {backup}")
        sys.exit(0)
    if db.execute("SELECT 1 FROM expeditions WHERE finished = 0").fetchone():
        raise SystemExit("Wait for the active expedition before resetting the camp")
    players = [(seat, json.loads(state)) for seat, state in db.execute(
        "SELECT seat, state FROM camp_players ORDER BY seat"
    )]
    if [seat for seat, _ in players] != [1, 2, 3, 4] or any(
        player["save_version"] not in (2, 3) or player["id"] != f"pi-camp-{seat}-novice"
        for seat, player in players
    ):
        raise SystemExit("The upgraded four-slot roster is unavailable")

    # The write lock keeps the backup and the transaction on the same save state.
    # A separate read connection copies the committed view without blocking itself.
    backup.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source, \
            closing(sqlite3.connect(backup)) as target:
        source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise SystemExit("The backup failed its integrity check")

    boss_reset_serial = db.execute("SELECT COALESCE(MAX(serial), 0) FROM expedition_rewards").fetchone()[0]
    for seat, player in players:
        if pair and seat not in (1, 2):
            continue
        player.update(
            level=1, xp=0, class_id=1, attributes=[5] * 5, equipment={},
            artifacts=[], used_artifacts=[], offers=[], evolution_floors=[],
            evolution_rank=0, foundation=None, activity={"kind": "camp"},
            revision=player["revision"] + 1, boss_reset_serial=boss_reset_serial,
        )
        if pair:
            player["equipment"] = {"weapon": 1, "armor": 2, "accessory": 3}
            db.execute("UPDATE camp_recruits SET present = 0, rescued_by = NULL WHERE rescued_by = ?",
                       (player["id"],))
        db.execute("UPDATE camp_players SET state = ? WHERE seat = ?", (json.dumps(player), seat))
        db.execute("UPDATE adventurer_appearances SET class_id = 1 WHERE adventurer_id = ?", (player["id"],))
        db.execute("UPDATE expedition_rewards SET acknowledged = 1 WHERE adventurer_id = ?", (player["id"],))
        db.execute("DELETE FROM artifact_protection WHERE adventurer_id = ?", (player["id"],))
        db.execute("DELETE FROM camp_discoveries WHERE seat = ?", (seat,))
        db.execute("DELETE FROM camp_controller_xp WHERE seat = ?", (seat,))
    db.execute("INSERT INTO camp_maintenance VALUES (?)", (operation,))
print(f"Completed {operation}. Verified pre-reset backup: {backup}")
