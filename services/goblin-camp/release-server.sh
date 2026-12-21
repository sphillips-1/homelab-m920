#!/usr/bin/env bash
set -euo pipefail
umask 077

release=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app="$HOME/goblin-village"
server="$app/server/raspberry-pi"
module="$server/cyd_world"
pack="$app/sprite-pack/KayKit"
python="$server/.venv/bin/python"
db="$app/var/world.sqlite3"
backups="$app/backups/goblin-camp"
upstream=http://172.18.0.1:8000
unit=goblin-village.user.service
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"

world_id() {
    curl -fsS --max-time 3 "$upstream/api/v1/world" |
        "$python" -c 'import json, sys; print(json.load(sys.stdin)["world_id"])'
}

backup_db() {
    "$python" - "$db" "$1" <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

source, backup = map(Path, sys.argv[1:])
backup.touch(mode=0o600, exist_ok=False)
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db, \
        closing(sqlite3.connect(backup)) as snapshot:
    db.backup(snapshot)
    assert snapshot.execute("PRAGMA integrity_check").fetchone() == ("ok",)
PY
}

systemctl --user is-active --quiet "$unit"
expected_world=$(world_id)
stage=$(mktemp -d "$app/goblin-camp-stage.XXXXXX")
staged_server="$stage/server/raspberry-pi"
staged_module="$staged_server/cyd_world"
backup="$backups/pre-release-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT.sqlite3"
stopped=false

finish() {
    local status=$?
    if [[ "$status" != 0 && "$stopped" == true ]]; then
        echo "Restoring the previous Goblin Camp release" >&2
        systemctl --user stop "$unit"
        if [[ -d "$stage/previous-pack" ]]; then
            if [[ -d "$pack" ]]; then mv -- "$pack" "$stage/failed-pack"; fi
            mv -- "$stage/previous-pack" "$pack"
        fi
        if [[ -d "$stage/previous" ]]; then
            if [[ -d "$module" ]]; then mv -- "$module" "$stage/failed"; fi
            mv -- "$stage/previous" "$module"
            for suffix in '' -wal -shm; do
                if [[ -e "$db$suffix" ]]; then mv -- "$db$suffix" "$stage/failed-world.sqlite3$suffix"; fi
            done
            cp -- "$backup" "$db"
        fi
        systemctl --user start "$unit"
        echo "Failed release diagnostics: $stage" >&2
    else
        rm -rf -- "$stage"
    fi
    exit "$status"
}
trap finish EXIT

mkdir -p "$staged_server" "$backups"
ln -s "$app/shared" "$stage/shared"
cp -a "$module" "$staged_module"
cp -a "$release/server/." "$staged_module/"
cp -a "$release/camp_sprite_trial.py" "$staged_module/"
if [[ -n "${CAMP_TINY_RPG_ROSTER_ZIP:-}" ]]; then
    "$python" - "$staged_module/art/tiny-rpg-roster" <<'PY'
from base64 import b64decode
from io import BytesIO
from os import environ
from pathlib import Path
import sys
from zipfile import ZipFile

folder = Path(sys.argv[1])
names = {f"{slot}-{clip}.png" for slot in range(4) for clip in ("Idle", "Walking")}
with ZipFile(BytesIO(b64decode(environ["CAMP_TINY_RPG_ROSTER_ZIP"], validate=True))) as bundle:
    entries = bundle.infolist()
    if len(entries) != len(names) or {item.filename for item in entries} != names:
        raise SystemExit("Unexpected roster artwork archive contents")
    if any(item.file_size > 64 * 1024 for item in entries):
        raise SystemExit("Roster artwork exceeds the expected size")
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(bundle.read(name))
PY
    unset CAMP_TINY_RPG_ROSTER_ZIP
fi
PYTHONPATH="$staged_server" "$python" - "$staged_module/art/tiny-rpg-recruits" "$stage/recruit-art.sha256" <<'PY'
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from os import environ
from pathlib import Path
import sys
from zipfile import ZipFile

from cyd_world.dungeon import RECRUIT_ART

folder, manifest = map(Path, sys.argv[1:])
raw = b64decode("".join(environ[f"CAMP_TINY_RPG_RECRUITS_V1_{i}"] for i in (1, 2)), validate=True)
if sha256(raw).hexdigest() != "20a4b0863e2fdaebf2b40a084a27b64ceb4118fc2df6d7504dac184e0a0777c4":
    raise SystemExit("Recruit artwork bundle failed its checksum")
expected = {
    f"{asset}/{asset}/{asset}_{suffix}.png"
    for _, asset in RECRUIT_ART.values()
    for suffix in ("Idle", "Walk01" if asset in {"Lancer", "Knight Templar"} else "Walk")
}
with ZipFile(BytesIO(raw)) as bundle, manifest.open("w", encoding="utf-8") as checksums:
    files = bundle.infolist()
    if len(files) != len(expected) or {item.filename for item in files} != expected:
        raise SystemExit("Unexpected recruit artwork archive contents")
    for filename in sorted(expected):
        data = bundle.read(filename)
        path = folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        checksums.write(f"{sha256(data).hexdigest()}  {filename}\n")
PY
unset CAMP_TINY_RPG_RECRUITS_V1_1 CAMP_TINY_RPG_RECRUITS_V1_2
# Private visual assets are installed only in the staged application.
"$python" - "$staged_module" <<'PY'
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from os import environ
from pathlib import Path
import sys
from zipfile import ZipFile

module = Path(sys.argv[1])
raw = b64decode("".join(environ[f"CAMP_ANIM_F0445B1F_{i}"] for i in range(1, 5)), validate=True)
if sha256(raw).hexdigest() != "f0445b1f1683f6a34f135d3392febe1c1259b5efcaa532aa5dcc096f5390cffa":
    raise SystemExit("Wrong animation bundle")
with ZipFile(BytesIO(raw)) as bundle:
    for name in bundle.namelist():
        target = (module / name).resolve()
        if target.parent == module and name in {"anim1_clips.py", "anim4_data.py"}:
            pass
        elif not (target.is_relative_to(module / "art/tiny-rpg-recruits") and target.suffix == ".png"):
            raise SystemExit("Invalid animation path")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bundle.read(name))
PY
unset CAMP_ANIM_F0445B1F_{1..4}
PYTHONPATH="$staged_server" SDL_VIDEODRIVER=dummy PYGAME_HIDE_SUPPORT_PROMPT=1 \
    "$python" - "$staged_module/art" "$stage/attack-art.sha256" <<'PY'
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from os import environ
from pathlib import Path
import sys
from zipfile import ZipFile

from cyd_world.camp_sprite_trial import apply_tiny_rpg_roster, load_recruit_sprites
from cyd_world.dungeon import RECRUIT_ART

art, manifest = map(Path, sys.argv[1:])
leaders = {f"{slot}-Attack.png" for slot in range(4)}
scouts = set()
for _, asset in RECRUIT_ART.values():
    clip = "Attack" if asset in ("Priest", "Skeleton Archer") else "Attack01"
    scouts.add(f"{asset}/{asset}/{asset}_{clip}.png")
with manifest.open("w", encoding="utf-8") as checksums:
    for secret, folder, expected, digest in (
        ("CAMP_TINY_RPG_LEADER_ATTACK_V1", "tiny-rpg-roster", leaders,
         "dd1144572a18bca1ceb406e0d8b7f038ccd5bf29e5fdde05cbe9c850be7a6166"),
        ("CAMP_TINY_RPG_SCOUT_ATTACK_V1", "tiny-rpg-recruits", scouts,
         "3be96b642ac04503802702575c92a5df396837bd0602971cb22479bdee536143"),
    ):
        raw = b64decode(environ[secret], validate=True)
        if sha256(raw).hexdigest() != digest:
            raise SystemExit(f"{folder} attack artwork bundle failed its checksum")
        with ZipFile(BytesIO(raw)) as bundle:
            entries = bundle.namelist()
            if len(entries) != len(expected) or set(entries) != expected:
                raise SystemExit(f"Unexpected {folder} attack artwork archive contents")
            for name in sorted(expected):
                data = bundle.read(name)
                relative = f"{folder}/{name}"
                (art / relative).write_bytes(data)
                checksums.write(f"{sha256(data).hexdigest()}  {relative}\n")

for clips, slots in (
    (apply_tiny_rpg_roster(None, art / "tiny-rpg-roster"), range(4)),
    (load_recruit_sprites(art / "tiny-rpg-recruits"), RECRUIT_ART),
):
    for slot in slots:
        for direction in ("Left", "Right"):
            frames = clips[slot, direction, "Attack"]
            assert len(frames) > 1 and all(frame.get_bounding_rect() for frame in frames), (slot, direction)
PY
unset CAMP_TINY_RPG_LEADER_ATTACK_V1 CAMP_TINY_RPG_SCOUT_ATTACK_V1
PYTHONPATH="$staged_server" SDL_VIDEODRIVER=dummy PYGAME_HIDE_SUPPORT_PROMPT=1 \
    "$python" - "$staged_module/art/tiny-rpg-enemies" "$stage/enemy-art.sha256" <<'PY'
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from os import environ
from pathlib import Path
import sys
from zipfile import ZipFile

from cyd_world.dungeon_display import BOSS_ENEMIES, TRAIL_ENEMIES, enemy_clip

folder, manifest = map(Path, sys.argv[1:])
raw = b64decode("".join(environ[f"CAMP_TINY_RPG_ENEMIES_V1_{part}"] for part in (1, 2, 3)),
                validate=True)
if sha256(raw).hexdigest() != "7647f76067c32deb398a2995ab86a5a8f674d2b4dc148afb887ea0f429eb0f1f":
    raise SystemExit("Enemy artwork bundle failed its checksum")
names = set(BOSS_ENEMIES.values()) | {name for name, _, _ in TRAIL_ENEMIES.values()}
expected = {f"{name}-{action}.png" for name in names for action in ("idle", "attack")}
folder.mkdir(parents=True, exist_ok=True)
with ZipFile(BytesIO(raw)) as bundle, manifest.open("w", encoding="utf-8") as checksums:
    entries = bundle.namelist()
    if len(entries) != len(expected) or set(entries) != expected:
        raise SystemExit("Unexpected enemy artwork archive contents")
    for filename in sorted(expected):
        data = bundle.read(filename)
        (folder / filename).write_bytes(data)
        checksums.write(f"{sha256(data).hexdigest()}  {filename}\n")
for name in sorted(names):
    for action in ("idle", "attack"):
        frames, _ = enemy_clip(name, action, 59)
        assert len(frames) > 1 and any(frame.get_bounding_rect() for frame in frames), (name, action)
PY
unset CAMP_TINY_RPG_ENEMIES_V1_1 CAMP_TINY_RPG_ENEMIES_V1_2 CAMP_TINY_RPG_ENEMIES_V1_3
cp -a "$release/web/camp.js" "$release/web/camp.css" "$release/web/index.html" "$staged_module/web/"
cp -a "$pack" "$stage/KayKit"
cat_strips=("$release"/sprite-pack/KayKit/1-*.png)
cp -- "${cat_strips[@]}" "$stage/KayKit/"
backup_db "$stage/staging.sqlite3"

PYTHONPATH="$staged_server" SDL_VIDEODRIVER=dummy "$python" -B - "$stage/staging.sqlite3" <<'PY'
import json
from pathlib import Path
import sys
from time import time_ns
from types import SimpleNamespace

import pygame
from cyd_world.adventures import AdventureStore
from cyd_world.api import create_app
from cyd_world.camp_players import CampPlayers
from cyd_world.clock import WorldClock
from cyd_world.database import WorldDatabase
from cyd_world import dungeon, dungeon_display
from cyd_world.camp_sprite_trial import load_camp_sprites, load_kaykit_strips

path = Path(sys.argv[1])
cat_clips = load_kaykit_strips(path.parent / "KayKit", "1-")
assert all(frame.get_bounding_rect() for frames in cat_clips.values() for frame in frames)
if (path.parent / "server" / "raspberry-pi" / "cyd_world" / "art" / "tiny-rpg-roster").is_dir():
    sprites = load_camp_sprites(path.parent)
    assert all(sprites[slot, "Right", "Idle"] for slot in range(4))
    assert [len(sprites[slot, "Right", "Walking"]) for slot in range(4)] == [8, 9, 8, 8]
    roster_art = path.parent / "server" / "raspberry-pi" / "cyd_world" / "art" / "tiny-rpg-roster"
    for slot in (0, 1):
        for clip in ("Idle", "Walking"):
            strip = pygame.image.load(str(roster_art / f"{slot}-{clip}.png"))
            assert strip.get_bounding_rect(min_alpha=128).top >= 10, "Unexpected Ant or Cat headwear"
sprites = load_camp_sprites(path.parent)
from cyd_world.anim1_clips import CLIPS
from cyd_world.anim4_data import DATA
assert len(CLIPS) == 18 and len(DATA) == 11
assert sum(len(key) == 4 and key[0] in dungeon.RECRUIT_ART and key[1] == "Right" for key in sprites) == 30
for class_id in dungeon.RECRUIT_ART:
    for action in ("Idle", "Walking"):
        assert all(frame.get_bounding_rect() for frame in sprites[class_id, "Right", action])
app = create_app(path, advertise=False, camp_web_hosts=("localhost",), camp_web_sprite_pack=path.parent)
assert len(dungeon.BOSSES) == 65
surface = pygame.Surface((320, 180))
for floor, boss in dungeon.BOSSES.values():
    dungeon_display.draw_room(surface, floor, boss, "boss", 1.4)
    dungeon_display.draw_boss(surface, boss, 1.4)
assert any(route.path == "/camp-scene" for route in app.routes)

world = WorldDatabase(path)
world.initialize()
stage_time = time_ns()
clock = WorldClock(probe=lambda: True, epoch_ns=lambda: stage_time)
adventures = AdventureStore(world, clock)
camp = CampPlayers(world, adventures)
camp.initialize()
roster = camp.snapshot(browser_dungeon=True)
assert [seat["seat"] for seat in roster[:4]] == [1, 2, 3, 4]
with world.connection() as db:
    recruits = dungeon.recruits(db)
    assert len(roster) == 4 + len(recruits)
    assert all(recruit["class_id"] in dungeon.RECRUIT_ART for recruit in recruits)
rescued = {recruit["boss_id"] for recruit in recruits}
scouts_at_camp = sum(scout["kind"] == "camp" for scout in roster[4:])
for seat, player in enumerate(roster[:4], 1):
    assert player["xp"] == 0
    if "dungeon" not in dict(player["options"]):
        continue
    command = SimpleNamespace(seat=seat, revision=player["revision"], action="dungeon")
    picker = camp.snapshot(command, browser_dungeon=True)[seat - 1]
    available = {
        f"floor-{number}" for number, floor in dungeon.FLOORS.items()
        if dungeon.floor_party_size(number) <= 1 + scouts_at_camp
        and any(boss["id"] not in rescued for boss in floor["bosses"])
    }
    assert set(dict(picker["options"])) == available | {"cancel"}
PY

systemctl --user stop "$unit"
stopped=true
backup_db "$backup"
mv -- "$module" "$stage/previous"
mv -- "$staged_module" "$module"
mv -- "$pack" "$stage/previous-pack"
mv -- "$stage/KayKit" "$pack"
systemctl --user start "$unit"

for attempt in {1..12}; do
    if systemctl --user is-active --quiet "$unit" && [[ "$(world_id)" == "$expected_world" ]]; then
        curl -fsS --max-time 5 "$upstream/api/v1/camp?dungeon=true" |
            "$python" -c 'import json, sys; p = json.load(sys.stdin)["players"]; assert [v["seat"] for v in p[:4]] == [1, 2, 3, 4] and all(v["xp"] == 0 for v in p[:4])'
        (cd "$module/art/tiny-rpg-recruits" && sha256sum --quiet --check "$stage/recruit-art.sha256")
        (cd "$module/art" && sha256sum --quiet --check "$stage/attack-art.sha256")
        (cd "$module/art/tiny-rpg-enemies" && sha256sum --quiet --check "$stage/enemy-art.sha256")
        curl -fsS --max-time 5 "$upstream/api/v1/time" |
            "$python" -c 'import json, sys; assert json.load(sys.stdin)["clock_synchronized"]'
        curl -fsS --max-time 5 "$upstream/camp-web/camp.js" | cmp "$release/web/camp.js" -
        diff -qr "$release/server/art/dungeon" "$module/art/dungeon"
        for asset in "${cat_strips[@]}"; do
            cmp -- "$asset" "$pack/${asset##*/}"
        done
        printf 'Release %s verified for world %s\n' "$GITHUB_SHA" "$expected_world"
        exit 0
    fi
    sleep 1
done
echo "Goblin Camp did not return with the expected world ID" >&2
exit 1
