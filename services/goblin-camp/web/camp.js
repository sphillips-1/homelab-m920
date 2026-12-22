const byId = id => document.getElementById(id);
const clearing = byId("clearing");
const scene = byId("scene");
const sceneContext = scene.getContext("2d", {alpha: false});
const roster = byId("roster");
const rosterTitle = byId("roster-title");
const menu = byId("menu");
const actions = byId("actions");
const LEADER_COUNT = 4;
let players = [];
let selected = null;
let expedition = null;
let previewExpedition = null;
let blackout = false;
let renderedMenu = "";
let connected = false;
let pending = false;
let pollVersion = 0;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function select(index) {
  selected = index;
  render();
  byId("player-name").focus();
}

const seats = [];

function updatePlayers(next) {
  players = [];
  next.forEach(player => {
    const index = player.seat - 1;
    players[index] = player;
    seats[index] ??= createSeat(index);
  });
  if (selected !== null && !players[selected]) selected = null;
}

function createSeat(index) {
  const goblin = element("button", "", "scene-target");
  goblin.hidden = true;
  goblin.addEventListener("click", () => select(index));
  clearing.prepend(goblin);
  if (index >= LEADER_COUNT) return {goblin};

  const entry = element("button");
  const name = element("strong");
  const status = element("span", "", "roster-status");
  entry.append(name, status);
  entry.hidden = true;
  entry.addEventListener("click", () => select(index));
  entry.dataset.slot = index;
  roster.append(entry);
  roster.append(...[...roster.children].sort((a, b) => Number(a.dataset.slot) - Number(b.dataset.slot)));
  return {goblin, entry, name, status};
}
const preview = element("button", "", "scene-target");
preview.hidden = true;
preview.addEventListener("click", () => {
  expedition = expedition ? null : previewExpedition;
  selected = null;
  render();
});
clearing.append(preview);
clearing.addEventListener("click", event => {
  if (event.target === scene && !expedition) closeMenu();
});

function position(button, rect) {
  if (!rect) {
    button.hidden = true;
    return;
  }
  const [left, top, width, height] = rect;
  Object.assign(button.style, {
    left: 100 * (left + width / 2) / 640 + "%", top: 100 * (top + height / 2) / 360 + "%",
    width: 100 * width / 640 + "%", height: 100 * height / 360 + "%",
  });
  button.hidden = false;
}

function connectScene() {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(protocol + "//" + location.host + "/camp-scene");
  const image = new Image();
  let requestedExpedition;
  const requestFrame = () => {
    if (socket.readyState !== WebSocket.OPEN) return;
    requestedExpedition = expedition;
    socket.send(JSON.stringify({selected, expedition}));
  };
  socket.addEventListener("open", requestFrame);
  socket.addEventListener("message", async event => {
    const frame = JSON.parse(event.data);
    if (frame.blackout) {
      blackout = true;
      document.documentElement.classList.add("blackout");
      setTimeout(requestFrame, 500);
    } else {
      image.src = "data:image/png;base64," + frame.image;
      try {
        await image.decode();
      } catch {
        requestAnimationFrame(requestFrame);
        return;
      }
      requestAnimationFrame(() => {
        if (socket.readyState !== WebSocket.OPEN) return;
        // Keep the previous frame visible until the new pixels and hit targets are ready.
        sceneContext.drawImage(image, 0, 0);
        const targets = new Map(frame.goblins);
        seats.forEach(({goblin}, index) => {
          const rect = targets.get(index);
          position(goblin, players[index] ? rect : null);
          if (rect) goblin.style.zIndex = frame.goblins.findIndex(([slot]) => slot === index) + 1;
        });
        if (expedition === requestedExpedition && !frame.expedition) expedition = null;
        previewExpedition = frame.expedition_id;
        preview.setAttribute("aria-label", frame.expedition ? "Back to camp" : "View expedition");
        position(preview, frame.preview);
        if (blackout) {
          blackout = false;
          document.documentElement.classList.remove("blackout");
        }
        requestFrame();
      });
    }
  });
  socket.addEventListener("close", () => {
    seats.forEach(({goblin}) => goblin.hidden = true);
    preview.hidden = true;
    setTimeout(connectScene, 2000);
  });
}

const danger = element("button", "DANGER", "danger");
danger.hidden = true;
clearing.append(danger);
const notice = element("p");
notice.setAttribute("role", "status");
notice.hidden = true;
clearing.after(notice);
danger.addEventListener("click", () => {
  const leader = players[0];
  if (leader?.danger?.action) send(leader.danger.action, 1, leader.revision);
});

function render() {
  danger.hidden = !players[0]?.danger?.action || !!expedition;
  danger.disabled = pending || !connected;
  const event = players[0]?.danger;
  notice.hidden = !event?.missing;
  if (event?.missing) {
    const message = event.monsterName + " took " + event.missing.join(", ") +
      ". Choose a leader at camp to rescue them.";
    if (notice.textContent !== message) notice.textContent = message;
  }
  if (players[0]?.danger?.monster) selected = null;
  seats.forEach(({goblin, entry, name, status}, index) => {
    const player = players[index];
    if (entry) entry.hidden = !player;
    if (!player) {
      goblin.hidden = true;
      return;
    }
    goblin.setAttribute("aria-label", player.name);
    goblin.setAttribute("aria-pressed", selected === index);
    if (!entry) return;
    entry.setAttribute("aria-pressed", selected === index);
    name.textContent = `${player.name} · ${player.rescued_count ?? 0} rescued`;
    status.textContent = player.class_name +
      (player.lines[0] && player.kind !== "details" ? " · " + player.lines[0] : "");
  });

  const player = players[selected];
  menu.hidden = !player;
  if (!player) return;
  byId("player-name").textContent = player.name;
  byId("player-class").textContent = player.class_name;
  const signature = JSON.stringify([selected, player.lines, player.options, player.expedition_id]);
  if (renderedMenu !== signature) {
    renderedMenu = signature;
    byId("details").replaceChildren(...player.lines.filter(Boolean).map(line => element("li", line)));
    const buttons = player.options.map(([action, label]) => {
      const button = element("button", label);
      if (action === "challenge") button.className = "challenge";
      button.addEventListener("click", () => send(action, selected + 1, players[selected].revision));
      return button;
    });
    if (player.expedition_id) {
      const watch = element("button", "View raid");
      watch.addEventListener("click", () => {
        expedition = players[selected].expedition_id;
        closeMenu();
      });
      buttons.push(watch);
    }
    const focusMoved = actions.contains(document.activeElement);
    actions.replaceChildren(...buttons);
    if (focusMoved) byId("player-name").focus();
  }
  for (const button of actions.children) button.disabled = !connected || pending;
}

function closeMenu() {
  if (selected === null) return;
  const {goblin, entry} = seats[selected];
  selected = null;
  render();
  (goblin.hidden ? entry ?? rosterTitle : goblin).focus();
}
byId("close").addEventListener("click", closeMenu);
document.addEventListener("keydown", event => {
  if (blackout || event.key !== "Escape") return;
  if (expedition) expedition = null;
  else closeMenu();
});

async function json(path, options) {
  const response = await fetch(path, {cache: "no-store", signal: AbortSignal.timeout(5000), ...options});
  if (!response.ok) throw new Error("Camp request failed");
  return response.json();
}

function updateConnection(online) {
  connected = online;
  byId("connection").textContent = online ? "Camp online" : "Reconnecting to camp…";
}

async function refresh() {
  if (pending) return;
  const version = ++pollVersion;
  try {
    const camp = await json("/api/v1/camp?dungeon=true");
    if (version !== pollVersion) return;
    updatePlayers(camp.players);
    updateConnection(true);
  } catch {
    if (version !== pollVersion) return;
    updateConnection(false);
  }
  render();
}

async function send(action, seat, revision) {
  if (pending || !connected || blackout) return;
  pending = true;
  ++pollVersion;
  render();
  try {
    const camp = await json("/api/v1/camp?dungeon=true", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({seat, action, revision}),
    });
    updatePlayers(camp.players);
    if (action.startsWith("fight-") || action.startsWith("join-")) {
      expedition = players[seat - 1].expedition_id ?? null;
    }
  } catch {
    updateConnection(false);
  } finally {
    pending = false;
    render();
    await refresh();
  }
}

async function poll() {
  await refresh();
  setTimeout(poll, 750);
}
poll();
connectScene();
