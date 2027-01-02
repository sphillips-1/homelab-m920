#!/usr/bin/env bash
# Only the GoblinWorld Compose project is touched. Run on the trusted M920 runner.
set -euo pipefail
umask 077
mode=${1:?validate, release or rollback required}
case "$mode" in validate|release|rollback) ;; *) exit 2 ;; esac
sha=${SOURCE_SHA:?pinned source required}
if [[ ${OPERATION:-} == rollback || $mode == rollback ]]; then
    sha=${ROLLBACK_SHA:?rollback SHA required}
fi
[[ $sha =~ ^[0-9a-f]{40}$ ]] || { echo 'Invalid source SHA' >&2; exit 1; }
work=$(mktemp -d)
scratch="goblinworld-m2-test-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}"
app="goblinworld-m2-api-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}"
started=false
app_started=false
cleanup() {
    if $app_started; then docker rm -f "$app" >/dev/null 2>&1 || true; fi
    if $started; then docker rm -f -v "$scratch" >/dev/null 2>&1 || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT

# Only a successful push to GoblinWorld main can authorize a release.
gh api "repos/sphillips-1/GoblinWorld/actions/workflows/coverage.yml/runs?head_sha=$sha&per_page=100" \
    --jq ".workflow_runs | any(.head_sha == \"$sha\" and .head_branch == \"main\" and .event == \"push\" and .status == \"completed\" and .conclusion == \"success\")" | grep -qx true
git clone --quiet --no-checkout https://github.com/sphillips-1/GoblinWorld.git "$work/source"
git -C "$work/source" fetch --quiet origin "$sha"
git -C "$work/source" merge-base --is-ancestor "$sha" origin/main
git -C "$work/source" checkout --quiet --detach "$sha"
[[ $(git -C "$work/source" rev-parse HEAD) == "$sha" ]]
image="goblinworld-api:$sha"
docker build --quiet --label "org.opencontainers.image.revision=$sha" -t "$image" \
    -f "$work/source/deploy/Dockerfile" "$work/source" >/dev/null

if [[ $mode == validate ]]; then
    docker run -d --network none --name "$scratch" -e POSTGRES_HOST_AUTH_METHOD=trust \
        -e POSTGRES_USER=goblinworld -e POSTGRES_DB=goblinworld postgres:16.8-alpine >/dev/null
    started=true
    for _ in $(seq 1 60); do
        if docker exec "$scratch" pg_isready -h 127.0.0.1 -U goblinworld >/dev/null 2>&1; then break; fi
        sleep 1
    done
    docker run --rm --network "container:$scratch" \
        -e GOBLINWORLD_DATABASE_URL=postgresql://goblinworld@127.0.0.1:5432/goblinworld \
        -e GOBLINWORLD_RUN_PG_TESTS=1 "$image" python -B -m unittest discover -s tests -v
    db=postgresql://goblinworld@127.0.0.1:5432/goblinworld
    for command in migrate check; do
        docker run --rm --network "container:$scratch" -e GOBLINWORLD_DATABASE_URL="$db" \
            "$image" python -B -m goblinworld.schema "$command"
    done
    # Exercise a scoped API replacement with the same database. This is an
    # isolated simulation; no production containers or ports are used.
    start_api() {
        docker run -d --name "$app" --network "container:$scratch" \
            -e GOBLINWORLD_DATABASE_URL="$db" "$image" >/dev/null
        app_started=true
        for _ in $(seq 1 30); do
            if docker exec "$app" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).read()" >/dev/null 2>&1; then return 0; fi
            sleep 1
        done
        return 1
    }
    start_api
    docker exec "$app" python -c 'import os; from goblinworld.store import Store; Store(os.environ["GOBLINWORLD_DATABASE_URL"]).enroll("Drill", "king")'
    docker rm -f "$app" >/dev/null
    app_started=false
    start_api
    docker exec "$app" python -B -m goblinworld.schema check
    docker exec "$app" python -c 'import os; from goblinworld.store import Store; s=Store(os.environ["GOBLINWORLD_DATABASE_URL"]); c=s.transaction(); db=c.__enter__(); assert db.execute("SELECT count(*) AS n FROM pets WHERE name=?", ("Drill",)).fetchone()["n"] == 1; c.__exit__(None,None,None)'
    echo "Validated source $sha, migration and scoped API replacement against isolated PostgreSQL."
    exit 0
fi

# Merges to GoblinWorld main authorize release after the coverage gate.
ip -4 addr show | grep -F 'inet 192.168.4.27/' >/dev/null
[[ $(docker inspect -f '{{.State.Health.Status}}' goblinworld-sql-1) == healthy ]]
[[ $(docker inspect -f '{{.State.Health.Status}}' goblinworld-api-1) == healthy ]]
envfile="$HOME/.local/share/goblinworld/deploy.env"
[[ -r $envfile ]]
ledger="$HOME/.local/share/goblinworld/releases"
if [[ $mode == rollback ]]; then
    # A rollback target must have completed this protected release path before.
    [[ -f "$ledger/$sha" ]] || { echo 'No successful release record for rollback target.' >&2; exit 1; }
fi
export GOBLINWORLD_API_IMAGE="$image"
compose=(docker compose --env-file "$envfile" -p goblinworld -f "$work/source/deploy/compose.yml")
"${compose[@]}" config --quiet
if [[ $mode == rollback ]]; then
    # Never downgrade data or run a migration during code rollback.
    "${compose[@]}" run --rm --no-deps api python -B -m goblinworld.schema check
else
    "${compose[@]}" run --rm --no-deps api python -B -m goblinworld.schema check --allow-upgrade
fi
# Back up before stopping writers. The drill checks its restored snapshot.
if ! GOBLINWORLD_DRILL_IMAGE="$image" bash "$work/source/deploy/recovery-backup.sh" "$sha" pre-release >"$work/private-backup.log" 2>&1; then
    echo 'Pre-release private backup failed; no service was stopped.' >&2
    exit 1
fi
"${compose[@]}" stop api
if [[ $mode == release ]]; then
    # A failed migration leaves the API stopped for operator recovery.
    "${compose[@]}" run --rm --no-deps api python -B -m goblinworld.schema migrate
fi
"${compose[@]}" up -d --no-deps --no-build --wait --wait-timeout 120 api
[[ $(docker inspect -f '{{.State.Health.Status}}' goblinworld-api-1) == healthy ]]
actual=$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' goblinworld-api-1)
[[ $actual == "$sha" ]] || { echo 'Running image identity mismatch.' >&2; exit 1; }
mkdir -p "$ledger"
printf '%s\n' "$sha" > "$ledger/$sha"
echo "Scoped $mode completed for $sha. Database retained."
