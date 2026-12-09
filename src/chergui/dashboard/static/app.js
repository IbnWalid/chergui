// Tableau de bord Chergui : lecture seule. Interroge /api/state toutes les 2 s et
// redessine. Règle de sécurité : aucune propriété qui interprète du HTML ; tout
// texte venu du trafic MAVLink (descriptions, noms de paramètres) passe par
// textContent, donc ne peut jamais devenir du code dans la page.
"use strict";

const SVG = "http://www.w3.org/2000/svg";
const REFRESH_MS = 2000;
const MAP_W = 600, MAP_H = 400, MARGIN = 50;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

function svg(tag, attrs, text) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function renderFleet(fleet) {
  const badge = document.getElementById("fleet-status");
  badge.textContent = fleet.status;
  badge.className = "badge " + fleet.status;
  document.getElementById("fleet-reason").textContent = fleet.reason;
  document.getElementById("fleet-counts").textContent =
    `${fleet.drones_visible}/${fleet.drones_declared} drones visibles · ` +
    `${fleet.detections_5min} détection(s) en 5 min`;
}

// Projection équirectangulaire locale : suffisante à l'échelle d'une zone de vol.
function renderMap(drones) {
  const map = document.getElementById("map");
  map.replaceChildren();
  for (let i = 1; i < 6; i++) {
    map.append(svg("line", { x1: i * MAP_W / 6, y1: 0, x2: i * MAP_W / 6, y2: MAP_H, class: "grid" }));
    map.append(svg("line", { x1: 0, y1: i * MAP_H / 4, x2: MAP_W, y2: i * MAP_H / 4, class: "grid" }));
  }
  if (drones.length === 0) {
    map.append(svg("text", { x: MAP_W / 2, y: MAP_H / 2, "text-anchor": "middle", class: "label" },
      "aucune position reçue"));
    return;
  }
  const lat0 = drones.reduce((s, d) => s + d.lat, 0) / drones.length;
  const lon0 = drones.reduce((s, d) => s + d.lon, 0) / drones.length;
  const mPerDegLat = 111195, mPerDegLon = 111195 * Math.cos(lat0 * Math.PI / 180);
  const pts = drones.map(d => ({ d, x: (d.lon - lon0) * mPerDegLon, y: (d.lat - lat0) * mPerDegLat }));
  const extent = Math.max(100, ...pts.map(p => Math.max(Math.abs(p.x), Math.abs(p.y)))) * 1.2;
  const scale = Math.min(MAP_W, MAP_H) / 2 / extent * (1 - MARGIN / MAP_H);
  for (const p of pts) {
    const cx = MAP_W / 2 + p.x * scale, cy = MAP_H / 2 - p.y * scale;
    const cls = "drone" + (p.d.stale ? " stale" : p.d.alerting ? " alerting" : "");
    const dot = svg("circle", { cx, cy, r: 8, class: cls });
    dot.append(svg("title", {}, `${p.d.name || "sysid " + p.d.sysid} · ${p.d.lat.toFixed(5)}, ` +
      `${p.d.lon.toFixed(5)} · ${p.d.relative_alt_m} m · ${p.d.updated_at}`));
    map.append(dot, svg("text", { x: cx + 12, y: cy + 4, class: "label" }, p.d.name || `sysid ${p.d.sysid}`));
  }
  // Barre d'échelle : longueur « ronde » proche d'un sixième de la largeur.
  const target = MAP_W / 6 / scale;
  const nice = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000].find(v => v >= target) || target;
  const len = nice * scale;
  map.append(svg("line", { x1: 20, y1: MAP_H - 20, x2: 20 + len, y2: MAP_H - 20, class: "scale" }));
  map.append(svg("text", { x: 20, y: MAP_H - 28, class: "scale-text" },
    nice >= 1000 ? `${nice / 1000} km` : `${nice} m`));
}

function renderLinks(links, disclaimer) {
  const body = document.getElementById("links");
  body.replaceChildren(...links.map(l => {
    const row = el("tr", undefined, l.declared ? "" : "undeclared");
    row.append(
      el("td", `${l.sysid}/${l.compid}`),
      el("td", l.name || "(non déclaré)"),
      el("td", `${l.grade} (${l.score})`, `grade grade-${l.grade}`),
      el("td", `${Math.round(l.signed_ratio * 100)} %`),
      el("td", `${Math.round(l.mavlink2_ratio * 100)} %`),
      el("td", l.unsigned_critical),
      el("td", l.frames),
    );
    return row;
  }));
  document.getElementById("disclaimer").textContent = disclaimer;
}

function renderAlerts(alerts) {
  const list = document.getElementById("alerts");
  if (alerts.length === 0) {
    list.replaceChildren(el("li", "aucune alerte depuis le démarrage", "muted"));
    return;
  }
  list.replaceChildren(...alerts.map(a => {
    const item = el("li", undefined, a.rule.category === "posture" ? "posture" : "");
    item.append(
      el("span", a.timestamp.slice(11, 19), "muted"),
      el("span", `${a.rule.id}${a.rule.category === "posture" ? " · posture" : ""}`),
      el("span", a.rule.level, "level" + (a.rule.level >= 12 ? " high" : "")),
      el("span", a.description),
    );
    return item;
  }));
}

async function refresh() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const state = await response.json();
    renderFleet(state.fleet);
    renderMap(state.drones);
    renderLinks(state.links, state.key_disclaimer);
    renderAlerts(state.alerts);
    document.getElementById("source-status").textContent = state.source_status;
    document.getElementById("generated-at").textContent = state.generated_at;
  } catch (error) {
    document.getElementById("source-status").textContent = `tableau de bord injoignable (${error.message})`;
  } finally {
    setTimeout(refresh, REFRESH_MS);
  }
}

document.addEventListener("DOMContentLoaded", refresh);
