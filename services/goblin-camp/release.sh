#!/usr/bin/env bash
set -euo pipefail

release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app="$HOME/goblin-village"
server="$app/server/raspberry-pi"
module="$server/cyd_world"
loader="$module/camp_sprite_trial.py"
renderer="$module/camp_display.py"
art="$module/art"
pack="$app/sprite-pack/KayKit"
python="$server/.venv/bin/python"
unit=goblin-village.user.service
# The runner service does not inherit an interactive login session.
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
upstream=http://172.18.0.1:8000

world_id() {
    curl -fsS --max-time 2 "$upstream/api/v1/world" |
        "$python" -c 'import json, sys; print(json.load(sys.stdin)["world_id"])'
}

expected_world=$(world_id)
systemctl --user is-active --quiet "$unit"
test -f "$loader"
test -f "$renderer"
test -d "$(dirname "$pack")"

# Validate using the same Pygame installation the service uses.
PYTHONPATH="$release_dir" "$python" -B - "$release_dir" <<'PY'
from pathlib import Path
import sys
import pygame
from camp_sprite_trial import load_camp_sprites

release = Path(sys.argv[1])
sprites = load_camp_sprites(release / "sprite-pack")
assert len(sprites) == 88
for class_id in range(1, 8):
    for direction in ("Front", "Back", "Left", "Right"):
        for action in ("Idle", "Walking"):
            assert (3, direction, action, class_id) in sprites
assert all(frame.get_bounding_rect() for strip in sprites.values() for frame in strip)
renderer = release / "camp_display.py"
compile(renderer.read_bytes(), str(renderer), "exec")
roster = release / "camp_players.py"
compile(roster.read_bytes(), str(roster), "exec")
assert pygame.image.load(release / "art/dungeon_camp.png").get_size() == (640, 360)
PY

stage=$(mktemp -d "$app/goblin-camp-release.XXXXXX")
changed=false
art_files=(dungeon_camp.png DUNGEON_CAMP_ATTRIBUTION.txt)
roster_files=(camp_players.py web/camp.js web/index.html)
rollback() {
    local status=$?
    if [[ "$status" != 0 && "$changed" == true ]]; then
        set +e
        echo "Restoring previous Goblin Camp release" >&2
        cp "$stage/previous-loader.py" "$loader"
        cp "$stage/previous-renderer.py" "$renderer"
        for file in "${roster_files[@]}"; do
            mv "$stage/previous-roster/$file" "$module/$file"
        done
        if [[ -d "$stage/previous-pack" ]]; then
            if [[ -d "$pack" ]]; then
                mv "$pack" "$stage/failed-pack"
            fi
            mv "$stage/previous-pack" "$pack"
        elif [[ ! -d "$stage/pack" && -d "$pack" ]]; then
            mv "$pack" "$stage/failed-pack"
        fi
        for asset in "${art_files[@]}"; do
            if [[ -f "$stage/previous-art/$asset" ]]; then
                mv "$stage/previous-art/$asset" "$art/$asset"
            elif [[ ! -f "$stage/art/$asset" ]]; then
                rm -f -- "$art/$asset"
            fi
        done
        systemctl --user restart "$unit"
    fi
    if [[ "$status" == 0 || "$changed" == false ]]; then
        rm -rf -- "$stage"
    fi
    exit "$status"
}
trap rollback EXIT

cp "$loader" "$stage/previous-loader.py"
cp "$renderer" "$stage/previous-renderer.py"
cp "$release_dir/camp_sprite_trial.py" "$stage/loader.py"
cp "$release_dir/camp_display.py" "$stage/renderer.py"
cp -R "$release_dir/sprite-pack/KayKit" "$stage/pack"
cp -R "$release_dir/art" "$stage/art"
mkdir -p "$art" "$stage/previous-art"
mkdir -p "$stage/roster/web" "$stage/previous-roster/web"
for file in "${roster_files[@]}"; do
    cp "$module/$file" "$stage/previous-roster/$file"
    cp "$release_dir/$file" "$stage/roster/$file"
done
for asset in "${art_files[@]}"; do
    if [[ -f "$art/$asset" ]]; then
        cp "$art/$asset" "$stage/previous-art/$asset"
    fi
done
changed=true
if [[ -e "$pack" ]]; then
    mv "$pack" "$stage/previous-pack"
fi
mv "$stage/pack" "$pack"
mv "$stage/loader.py" "$loader"
for asset in "${art_files[@]}"; do
    mv "$stage/art/$asset" "$art/$asset"
done
mv "$stage/renderer.py" "$renderer"
for file in "${roster_files[@]}"; do
    mv "$stage/roster/$file" "$module/$file"
done
systemctl --user restart "$unit"

for attempt in {1..12}; do
    if systemctl --user is-active --quiet "$unit" && [[ "$(world_id)" == "$expected_world" ]]; then
        cmp "$release_dir/camp_sprite_trial.py" "$loader"
        cmp "$release_dir/camp_display.py" "$renderer"
        for file in "${roster_files[@]}"; do
            cmp "$release_dir/$file" "$module/$file"
        done
        for asset in "${art_files[@]}"; do
            cmp "$release_dir/art/$asset" "$art/$asset"
        done
        diff -qr "$release_dir/sprite-pack/KayKit" "$pack"
        curl -fsS --max-time 5 "$upstream/api/v1/camp" |
            "$python" -c 'import json, sys; assert [player["gender"] for player in json.load(sys.stdin)["players"]] == ["boy", "boy", "boy", "girl"]'
        printf 'Release %s verified for world %s\n' "${GITHUB_SHA:-local}" "$expected_world"
        exit 0
    fi
    sleep 1
done
echo "Goblin Camp did not return with the expected world ID" >&2
exit 1
