"""Shared camp danger v1. All transitions run inside the camp write transaction."""
import json
import random

DAY = 86_400_000
HOUR = 3_600_000
MONSTERS = ("Minotaur", "Flame Golem", "Demon D")


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS camp_danger_v1 (
        id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL)""")


def schedule(day):
    # The clearing uses fixed EST. Reserve time before blackout.
    morning = day * DAY + 12 * HOUR
    if random.randrange(2):
        return [morning + random.randrange(13 * HOUR)]
    return [morning + random.randrange(6 * HOUR),
            morning + random.randrange(7 * HOUR, 13 * HOUR)]


def save(db, state):
    db.execute("INSERT OR REPLACE INTO camp_danger_v1 VALUES (1, ?)", (json.dumps(state),))


def load(db):
    row = db.execute("SELECT state FROM camp_danger_v1").fetchone()
    return json.loads(row[0]) if row else {}


def update(db, now):
    state = load(db)
    if now is None:
        return state
    before = state.copy()
    day = (now - 5 * HOUR) // DAY
    if not state:
        # First installation consumes today's schedule. The warning persists until tapped.
        state.update(day=day, times=[now])
    elif state.get("day") != day:
        state.update(day=day, times=schedule(day))
    if state.get("return_at", float("inf")) <= now:
        state = dict(day=day, times=state["times"])
    if state.get("phase") == "attack" and now >= state["start"] + 10000:
        state["phase"] = "missing"
    if not state.get("phase") and state["times"] and now >= state["times"][0]:
        state.update(phase="warning", token=str(state["times"][0]), times=state["times"][1:])
    if state != before:
        save(db, state)
    return state


def begin(db, state, now, home):
    state.update(phase="attack", start=now, monster=random.choice(MONSTERS),
                 captives=random.sample(home, random.randint(1, min(3, len(home)))))
    save(db, state)


def rescue(db, state, now, seat):
    state.update(phase="rescue", leader=seat, return_at=now + 900000)
    save(db, state)
