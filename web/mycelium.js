/*
 * Mycelium Network — in-browser simulation.
 *
 * Mirrors the core rules (grow toward resources, thicken on successful
 * paths, decay, prune when thin) in JavaScript. It is a simulation of the
 * idea, not byte-identical to the Python core. Deterministic per seed.
 * No external resources.
 */
"use strict";

/* ---------- deterministic RNG (mulberry32) ---------- */
function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* ---------- parameters (mirroring the core defaults in spirit) ---------- */
const SEED = 42;
const N_NODES = 60;
const N_RESOURCES = 4;
const RADIUS = 16;              // candidate hyphae reach, world units
const QUERIES_PER_TICK = 12;
const DECAY = 0.045;            // fraction of thickness lost per tick
const DEPOSIT = 0.16;           // thickness gained per successful use
const PRUNE_THRESHOLD = 0.10;   // below this a hypha is pruned
const GROWTH_PER_TICK = 2;      // new hyphae activated per tick
const MAX_THICKNESS = 3.2;
const TICK_MS = 500;
const WORLD_W = 100;
const WORLD_H = 67;

const key = (u, v) => (u < v ? u + "," + v : v + "," + u);
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

/* ---------- world construction ---------- */
function makeWorld(rng) {
  const positions = [];
  let guard = 0;
  while (positions.length < N_NODES && guard++ < 20000) {
    const p = { x: 4 + rng() * (WORLD_W - 8), y: 4 + rng() * (WORLD_H - 8) };
    if (positions.every((q) => dist(p, q) >= 6.5)) positions.push(p);
  }
  while (positions.length < N_NODES) {
    positions.push({ x: 4 + rng() * (WORLD_W - 8), y: 4 + rng() * (WORLD_H - 8) });
  }

  const candidates = [];
  for (let u = 0; u < N_NODES; u++) {
    for (let v = u + 1; v < N_NODES; v++) {
      const length = dist(positions[u], positions[v]);
      if (length <= RADIUS) candidates.push({ u, v, length });
    }
  }
  // Guarantee the candidate graph is connected: bridge components with
  // their nearest pair until one component remains.
  const parent = positions.map((_, i) => i);
  const find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
  candidates.forEach((e) => { parent[find(e.u)] = find(e.v); });
  for (;;) {
    const roots = new Set(positions.map((_, i) => find(i)));
    if (roots.size <= 1) break;
    let best = null;
    for (let u = 0; u < N_NODES; u++) {
      for (let v = u + 1; v < N_NODES; v++) {
        if (find(u) === find(v)) continue;
        const length = dist(positions[u], positions[v]);
        if (!best || length < best.length) best = { u, v, length };
      }
    }
    candidates.push(best);
    parent[find(best.u)] = find(best.v);
  }

  // Resources spread out: farthest-point sampling from a seeded start.
  const resources = new Set([Math.floor(rng() * N_NODES)]);
  while (resources.size < N_RESOURCES) {
    let bestNode = -1, bestScore = -1;
    for (let i = 0; i < N_NODES; i++) {
      if (resources.has(i)) continue;
      const score = Math.min(...[...resources].map((r) => dist(positions[i], positions[r])));
      if (score > bestScore) { bestScore = score; bestNode = i; }
    }
    resources.add(bestNode);
  }

  // Start connected: a spanning tree plus a sprinkling of extra hyphae.
  const active = new Map(); // key -> {u, v, length, thickness}
  const inTree = new Set([0]);
  while (inTree.size < N_NODES) {
    let best = null;
    for (const e of candidates) {
      if (inTree.has(e.u) === inTree.has(e.v)) continue;
      if (!best || e.length < best.length) best = e;
    }
    active.set(key(best.u, best.v),
      { u: best.u, v: best.v, length: best.length, thickness: 0.5 + rng() * 0.3 });
    inTree.add(inTree.has(best.u) ? best.v : best.u);
  }
  for (const e of candidates) {
    const k = key(e.u, e.v);
    if (!active.has(k) && rng() < 0.22) {
      active.set(k, { u: e.u, v: e.v, length: e.length, thickness: 0.35 + rng() * 0.35 });
    }
  }

  return {
    positions,
    candidates,
    resources,
    alive: new Set(positions.map((_, i) => i)),
    active,
    fading: new Map(), // key -> {u, v, alpha} recently pruned, fading out
  };
}

/* ---------- routing: thickness-biased Dijkstra over active hyphae ---------- */
function route(world, source) {
  if (!world.alive.has(source)) return null;
  if (world.resources.has(source)) return [source];
  const adj = new Map();
  for (const e of world.active.values()) {
    if (!world.alive.has(e.u) || !world.alive.has(e.v)) continue;
    const cost = e.length / (0.25 + e.thickness); // thick hyphae are cheaper
    if (!adj.has(e.u)) adj.set(e.u, []);
    if (!adj.has(e.v)) adj.set(e.v, []);
    adj.get(e.u).push({ to: e.v, cost });
    adj.get(e.v).push({ to: e.u, cost });
  }
  const best = new Map([[source, 0]]);
  const prev = new Map();
  const queue = [[0, source]];
  while (queue.length) {
    let bi = 0;
    for (let i = 1; i < queue.length; i++) if (queue[i][0] < queue[bi][0]) bi = i;
    const [cost, node] = queue.splice(bi, 1)[0];
    if (cost > (best.get(node) ?? Infinity)) continue;
    if (world.resources.has(node)) {
      const path = [node];
      while (path[path.length - 1] !== source) path.push(prev.get(path[path.length - 1]));
      return path.reverse();
    }
    for (const { to, cost: w } of adj.get(node) || []) {
      const next = cost + w;
      if (next < (best.get(to) ?? Infinity)) {
        best.set(to, next);
        prev.set(to, node);
        queue.push([next, to]);
      }
    }
  }
  return null;
}

/* ---------- one simulation tick ---------- */
function tick(state) {
  const { world, rng } = state;
  state.tick += 1;

  // Query: living non-resource nodes ask for a route.
  const askers = [...world.alive].filter((i) => !world.resources.has(i));
  for (let i = askers.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [askers[i], askers[j]] = [askers[j], askers[i]];
  }
  const sources = askers.slice(0, QUERIES_PER_TICK);
  let success = 0;
  state.lastPaths = [];
  for (const source of sources) {
    const path = route(world, source);
    if (!path) continue;
    success += 1;
    state.lastPaths.push(path);
    for (let i = 0; i + 1 < path.length; i++) {
      const e = world.active.get(key(path[i], path[i + 1]));
      if (e) e.thickness = Math.min(MAX_THICKNESS, e.thickness + DEPOSIT);
    }
  }
  state.lastTotal = sources.length;
  state.lastSuccess = success;
  state.totalQueries += sources.length;
  state.totalSuccess += success;

  // Decay everything; prune what got too thin (it fades out visually).
  for (const [k, e] of [...world.active]) {
    e.thickness *= 1 - DECAY;
    if (e.thickness < PRUNE_THRESHOLD) {
      world.active.delete(k);
      world.fading.set(k, { u: e.u, v: e.v, alpha: 0.55 });
      state.prunedTotal += 1;
    }
  }
  for (const [k, f] of [...world.fading]) {
    f.alpha -= 0.14;
    if (f.alpha <= 0) world.fading.delete(k);
  }

  // Grow: activate candidate hyphae that head toward a resource, with a
  // rescue bonus for hyphae touching a node cut off from the network.
  const resourceDist = world.positions.map((p) =>
    Math.min(...[...world.resources].map((r) => dist(p, world.positions[r]))));
  const degree = new Array(N_NODES).fill(0);
  for (const e of world.active.values()) {
    if (world.alive.has(e.u) && world.alive.has(e.v)) { degree[e.u]++; degree[e.v]++; }
  }
  const growable = world.candidates
    .filter((e) => !world.active.has(key(e.u, e.v))
      && world.alive.has(e.u) && world.alive.has(e.v))
    .map((e) => {
      const toward = Math.abs(resourceDist[e.u] - resourceDist[e.v]);
      const rescue = (degree[e.u] === 0 || degree[e.v] === 0) ? 6 : 0;
      return { e, score: toward - 0.18 * e.length + rescue + rng() * 3 };
    })
    .sort((a, b) => b.score - a.score);
  for (const { e } of growable.slice(0, GROWTH_PER_TICK)) {
    world.active.set(key(e.u, e.v),
      { u: e.u, v: e.v, length: e.length, thickness: 0.3 });
    world.fading.delete(key(e.u, e.v));
    state.grownTotal += 1;
  }
  return state;
}

/* ---------- events ---------- */
function killNodes(state) {
  const { world, rng } = state;
  const victimsPool = [...world.alive].filter((i) => !world.resources.has(i));
  const count = Math.min(victimsPool.length, Math.round(0.15 * world.alive.size));
  for (let i = victimsPool.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [victimsPool[i], victimsPool[j]] = [victimsPool[j], victimsPool[i]];
  }
  const victims = victimsPool.slice(0, count);
  victims.forEach((i) => world.alive.delete(i));
  state.lastPaths = [];
  return victims.length;
}

function shiftResources(state) {
  const { world, rng } = state;
  const old = [...world.resources];
  const pool = [...world.alive].filter((i) => !world.resources.has(i));
  // New resources: far from every old resource, and spread among themselves.
  const chosen = [];
  while (chosen.length < Math.min(N_RESOURCES, pool.length)) {
    let bestNode = -1, bestScore = -1;
    for (const i of pool) {
      if (chosen.includes(i)) continue;
      const fromOld = Math.min(...old.map((r) => dist(world.positions[i], world.positions[r])));
      const fromChosen = chosen.length
        ? Math.min(...chosen.map((r) => dist(world.positions[i], world.positions[r])))
        : Infinity;
      const score = Math.min(fromOld, fromChosen) + rng() * 2;
      if (score > bestScore) { bestScore = score; bestNode = i; }
    }
    chosen.push(bestNode);
  }
  world.resources = new Set(chosen);
  state.lastPaths = [];
  return chosen.length;
}

function maintenance(world) {
  let sum = 0;
  for (const e of world.active.values()) {
    if (world.alive.has(e.u) && world.alive.has(e.v)) sum += e.length * e.thickness;
  }
  return sum;
}

/* ---------- page wiring ---------- */
function freshState() {
  const rng = mulberry32(SEED);
  return {
    rng,
    world: makeWorld(rng),
    tick: 0,
    lastPaths: [],
    lastTotal: 0,
    lastSuccess: 0,
    totalQueries: 0,
    totalSuccess: 0,
    prunedTotal: 0,
    grownTotal: 0,
  };
}

const $ = (id) => document.getElementById(id);
let state = freshState();
let timer = null;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

function draw() {
  const canvas = $("sim-canvas");
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth || 920;
  const cssH = Math.round(cssW * 620 / 920);
  if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
  }
  const sx = canvas.width / WORLD_W;
  const sy = canvas.height / WORLD_H;
  const px = (p) => [p.x * sx, p.y * sy];
  const unit = Math.min(sx, sy);
  const { world } = state;

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = "#efe5cb";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  // Faint possible hyphae (candidates not currently active).
  ctx.strokeStyle = "rgba(107, 79, 46, 0.10)";
  ctx.lineWidth = Math.max(1, unit * 0.12);
  ctx.beginPath();
  for (const e of world.candidates) {
    if (world.active.has(key(e.u, e.v))) continue;
    if (!world.alive.has(e.u) || !world.alive.has(e.v)) continue;
    const [x1, y1] = px(world.positions[e.u]);
    const [x2, y2] = px(world.positions[e.v]);
    ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
  }
  ctx.stroke();

  // Recently pruned hyphae, fading out.
  for (const f of world.fading.values()) {
    const [x1, y1] = px(world.positions[f.u]);
    const [x2, y2] = px(world.positions[f.v]);
    ctx.strokeStyle = "rgba(122, 110, 84, " + Math.max(0, f.alpha).toFixed(3) + ")";
    ctx.lineWidth = Math.max(1, unit * 0.22);
    ctx.setLineDash([unit * 0.7, unit * 0.7]);
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  }
  ctx.setLineDash([]);

  // Active hyphae: width is thickness.
  for (const e of world.active.values()) {
    if (!world.alive.has(e.u) || !world.alive.has(e.v)) continue;
    const [x1, y1] = px(world.positions[e.u]);
    const [x2, y2] = px(world.positions[e.v]);
    const alpha = Math.min(0.92, 0.3 + e.thickness * 0.28);
    ctx.strokeStyle = "rgba(74, 107, 53, " + alpha.toFixed(3) + ")";
    ctx.lineWidth = Math.max(1, unit * (0.16 + e.thickness * 0.42));
    ctx.lineCap = "round";
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  }

  // Paths used on the last tick.
  ctx.strokeStyle = "rgba(180, 85, 31, 0.75)";
  ctx.lineWidth = Math.max(1.2, unit * 0.3);
  for (const path of state.lastPaths) {
    ctx.beginPath();
    path.forEach((node, i) => {
      const [x, y] = px(world.positions[node]);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }

  // Nodes: dot = alive, diamond + ring = resource, cross = dead.
  world.positions.forEach((p, i) => {
    const [x, y] = px(p);
    if (!world.alive.has(i)) {
      const r = unit * 0.85;
      ctx.strokeStyle = "#8a8172";
      ctx.lineWidth = Math.max(1.2, unit * 0.28);
      ctx.beginPath();
      ctx.moveTo(x - r, y - r); ctx.lineTo(x + r, y + r);
      ctx.moveTo(x + r, y - r); ctx.lineTo(x - r, y + r);
      ctx.stroke();
    } else if (world.resources.has(i)) {
      const r = unit * 1.5;
      ctx.strokeStyle = "#b4551f";
      ctx.lineWidth = Math.max(1.2, unit * 0.3);
      ctx.beginPath(); ctx.arc(x, y, r * 1.45, 0, Math.PI * 2); ctx.stroke();
      ctx.fillStyle = "#b4551f";
      ctx.beginPath();
      ctx.moveTo(x, y - r); ctx.lineTo(x + r, y);
      ctx.lineTo(x, y + r); ctx.lineTo(x - r, y);
      ctx.closePath(); ctx.fill();
      ctx.fillStyle = "#f6f0df";
      ctx.beginPath(); ctx.arc(x, y, unit * 0.42, 0, Math.PI * 2); ctx.fill();
    } else {
      ctx.fillStyle = "#6b4f2e";
      ctx.beginPath(); ctx.arc(x, y, unit * 0.72, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#f6f0df";
      ctx.beginPath(); ctx.arc(x, y, unit * 0.26, 0, Math.PI * 2); ctx.fill();
    }
  });
}

function pct(success, total) {
  return total ? Math.round((100 * success) / total) + "% (" + success + " of " + total + ")" : "—";
}

function render(statusText) {
  const { world } = state;
  draw();
  $("stat-tick").textContent = String(state.tick);
  $("stat-success").textContent = pct(state.lastSuccess, state.lastTotal);
  $("stat-success-overall").textContent = pct(state.totalSuccess, state.totalQueries);
  const activeCount = [...world.active.values()]
    .filter((e) => world.alive.has(e.u) && world.alive.has(e.v)).length;
  $("stat-hyphae").textContent = String(activeCount);
  $("stat-maintenance").textContent = maintenance(world).toFixed(1);
  $("stat-alive").textContent = world.alive.size + " of " + N_NODES;
  if (statusText) $("stat-status").textContent = statusText;
}

function setRunning(running, statusText) {
  const btn = $("btn-toggle");
  if (running && !timer) {
    timer = window.setInterval(() => { tick(state); render(); }, TICK_MS);
  } else if (!running && timer) {
    window.clearInterval(timer);
    timer = null;
  }
  btn.textContent = timer ? "Pause" : "Play";
  btn.setAttribute("aria-pressed", timer ? "true" : "false");
  if (statusText) render(statusText); else render();
}

function init() {
  $("btn-toggle").addEventListener("click", () => {
    setRunning(!timer, timer
      ? "Paused at tick " + state.tick + ". Step one tick, or press Play to resume."
      : "Running: one tick every half second. Successful paths thicken; unused hyphae decay and prune.");
  });
  $("btn-step").addEventListener("click", () => {
    if (timer) setRunning(false);
    tick(state);
    render("Stepped to tick " + state.tick + ": " + state.lastSuccess + " of "
      + state.lastTotal + " queries reached a resource.");
  });
  $("btn-kill").addEventListener("click", () => {
    const killed = killNodes(state);
    render("Event: " + killed + " nodes died (15% of the living network; "
      + "resource nodes were spared and are still marked with diamonds). "
      + "Dead nodes are marked with a cross. Watch whether success recovers "
      + "as hyphae regrow, or stays down.");
  });
  $("btn-shift").addEventListener("click", () => {
    const moved = shiftResources(state);
    render("Event: all " + moved + " resources shifted far from where they were "
      + "(still marked with diamonds). Old thick hyphae now lead nowhere useful; "
      + "watch them decay while new growth heads for the new resources.");
  });
  $("btn-reset").addEventListener("click", () => {
    const wasRunning = Boolean(timer);
    state = freshState();
    render("Reset to tick 0 with the same deterministic seed: "
      + N_NODES + " nodes, " + N_RESOURCES + " resources, "
      + (wasRunning ? "still running." : "paused."));
  });
  $("sim-canvas").addEventListener("keydown", (event) => {
    if (event.key === "p" || event.key === "P") { event.preventDefault(); $("btn-toggle").click(); }
    if (event.key === "s" || event.key === "S") { event.preventDefault(); $("btn-step").click(); }
  });
  window.addEventListener("resize", () => draw());

  // Loading state clears once the first frame is on screen.
  render();
  window.requestAnimationFrame(() => {
    $("loading").hidden = true;
    if (reducedMotion.matches) {
      setRunning(false, "Simulation ready and paused: your system asks for reduced "
        + "motion, so nothing auto-runs. Press Play, or Step one tick at a time.");
    } else {
      setRunning(true, "Running: one tick every half second. Successful paths "
        + "thicken; unused hyphae decay and prune. Kill nodes or shift "
        + "resources to disturb the network.");
    }
  });
}

// Small handle for automated checks; not part of the simulation rules.
window.__mycelium = {
  summary: () => ({
    tick: state.tick,
    alive: state.world.alive.size,
    resources: state.world.resources.size,
    activeHyphae: state.world.active.size,
    lastSuccess: state.lastSuccess,
    lastTotal: state.lastTotal,
    maintenance: maintenance(state.world),
    running: Boolean(timer),
  }),
  step: () => { tick(state); render(); return window.__mycelium.summary(); },
};

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
