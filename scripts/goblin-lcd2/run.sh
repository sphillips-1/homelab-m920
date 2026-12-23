#!/usr/bin/env bash
# Trusted main workflow only. Never publish licensed firmware as an artifact.
set -euo pipefail
umask 077
mode=${1:?validate or deploy}
[[ "$mode" == validate || "$mode" == deploy ]] || exit 2
[[ ${SOURCE_SHA:-} =~ ^[0-9a-f]{40}$ ]] || { echo 'Use an exact lowercase source commit SHA.'; exit 2; }
if [[ "$mode" == deploy ]]; then
  [[ ${GOBLIN_LCD2_GATE_CONFIGURED:-} == yes ]] || { echo 'Required reviewer configuration has not been attested.'; exit 2; }
fi
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
python3 -B "$script_dir/test_deploy.py"
private_root="$HOME/.local/share/goblin-lcd2"
[[ -d "$private_root/inputs" ]] || { echo 'Private LCD-2 input bundle missing; see the runbook.'; exit 2; }
[[ $(stat -c %u "$private_root") == $(id -u) && $(stat -c %a "$private_root") == 700 ]] || { echo 'Private LCD-2 root must be owned by the runner, mode 0700.'; exit 2; }
exec 9>"$private_root/run.lock"
flock -n 9 || { echo 'Another LCD-2 run is active.'; exit 2; }
work=$(mktemp -d "$private_root/build.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
# Keep all build logs local because the firmware source depends on licensed data.
log=$(mktemp "$private_root/build-log.XXXXXXXX")
branch=recovery/goblin-lcd2-20261223
echo 'Fetching reviewed firmware source branch.'
git clone --quiet --depth 1 --single-branch --branch "$branch" https://github.com/sphillips-1/CYD.git "$work/source" >>"$log" 2>&1
[[ $(git -C "$work/source" rev-parse HEAD) == "$SOURCE_SHA" ]] || { echo 'Requested commit is not the current reviewed branch tip; refusing stale/unreviewed build.'; exit 2; }
export PLATFORMIO_CORE_DIR="$private_root/platformio"
export PYTHONDONTWRITEBYTECODE=1
# Never expose deploy credentials to the build scripts or the firmware checkout.
if ! env -u GOBLIN_ANT_OTA_KEY -u GOBLIN_CAT_OTA_KEY -u GOBLIN_ANT_IP -u GOBLIN_CAT_IP -u GOBLIN_ANT_MAC -u GOBLIN_CAT_MAC -u GOBLIN_LCD2_GATE_CONFIGURED \
  python3 "$script_dir/deploy.py" build "$work/source" "$private_root/inputs" >>"$log" 2>&1; then
  echo 'Build or validation failed. Inspect the private runner build log locally.'; exit 1
fi
echo 'Both LCD-2 targets built; staged card and source tests passed.'
python3 "$script_dir/deploy.py" report "$work/source"
if [[ "$mode" == deploy ]]; then
  # Check the source branch again before any network update.
  [[ $(git ls-remote https://github.com/sphillips-1/CYD.git "refs/heads/$branch" | cut -f1) == "$SOURCE_SHA" ]] || { echo 'Source advanced during build; no device updated.'; exit 2; }
  python3 "$script_dir/deploy.py" deploy "$work/source" "$private_root"
fi
