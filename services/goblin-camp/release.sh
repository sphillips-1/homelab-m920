#!/usr/bin/env bash
set -euo pipefail

release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app="$HOME/goblin-village"
server="$app/server/raspberry-pi"
loader="$server/cyd_world/camp_sprite_trial.py"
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
test -d "$(dirname "$pack")"

# Validate using the same Pygame installation the service uses.
PYTHONPATH="$release_dir" "$python" - "$release_dir/sprite-pack" <<'PY'
from pathlib import Path
import sys
from camp_sprite_trial import load_camp_sprites

sprites = load_camp_sprites(Path(sys.argv[1]))
assert len(sprites) == 32
assert all(frame.get_bounding_rect() for strip in sprites.values() for frame in strip)
PY

stage=$(mktemp -d "$app/goblin-camp-release.XXXXXX")
changed=false
rollback() {
    local status=$?
    if [[ "$status" != 0 && "$changed" == true ]]; then
        set +e
        echo "Restoring previous Goblin Camp sprite release" >&2
        cp "$stage/previous-loader.py" "$loader"
        if [[ -d "$pack" ]]; then
            mv "$pack" "$stage/failed-pack"
        fi
        if [[ -d "$stage/previous-pack" ]]; then
            mv "$stage/previous-pack" "$pack"
        fi
        systemctl --user restart "$unit"
    fi
    if [[ "$status" == 0 || "$changed" == false ]]; then
        rm -rf -- "$stage"
    fi
    exit "$status"
}
trap rollback EXIT

cp "$loader" "$stage/previous-loader.py"
cp "$release_dir/camp_sprite_trial.py" "$stage/loader.py"
cp -R "$release_dir/sprite-pack/KayKit" "$stage/pack"
if [[ -e "$pack" ]]; then
    mv "$pack" "$stage/previous-pack"
fi
changed=true
mv "$stage/pack" "$pack"
mv "$stage/loader.py" "$loader"
systemctl --user restart "$unit"

for attempt in {1..12}; do
    if systemctl --user is-active --quiet "$unit" && [[ "$(world_id)" == "$expected_world" ]]; then
        cmp "$release_dir/camp_sprite_trial.py" "$loader"
        diff -qr "$release_dir/sprite-pack/KayKit" "$pack"
        printf 'Release %s verified for world %s\n' "${GITHUB_SHA:-local}" "$expected_world"
        exit 0
    fi
    sleep 1
done
echo "Goblin Camp did not return with the expected world ID" >&2
exit 1
