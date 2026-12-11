// Helpers shared by the pages (app.js: index.html, estimate-page.js: estimate.html,
// insights.js: insights.html): number / text formatting, loading the data files,
// the phone breakpoint, the OpenStreetMap base map and the settings kept in localStorage.

/* global L */

export const $ = (sel) => document.querySelector(sel);
export const isNum = (v) => typeof v === "number" && Number.isFinite(v);

/* ---------- formatting ---------- */
export const nf0 = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 0 });
export const nf1 = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
/** Amount without currency, "–" when unknown (1'234). */
export const chf = (v) => (isNum(v) ? nf0.format(v) : "–");
export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
/** The URL if it is http(s), else null (ads come from scraped data). */
export const safeUrl = (u) => (typeof u === "string" && /^https?:\/\//i.test(u) ? u : null);

/* ---------- data ---------- */
/** Fetch and parse a JSON file of the site, bypassing the HTTP cache's stale copy. */
export async function loadJson(url) {
  const r = await fetch(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

/* ---------- layout ---------- */
// Same breakpoint as style.css: phones get bottom sheets / bars and maps that do not trap the scroll.
export const PHONE_MQ = window.matchMedia("(max-width: 860px)");
export const isPhone = () => PHONE_MQ.matches;

/**
 * Leaflet map on `el` with the OpenStreetMap tiles. `canDrag()` decides when one-finger
 * dragging is on (default: not on phones, so the map never traps the page scroll; pinch
 * still zooms); call the returned `syncGestures` again when that answer changes.
 */
export function osmMap(el, { center = [46.0, 8.95], zoom = 12, canDrag = () => !isPhone(), ...options } = {}) {
  const map = L.map(el, { zoomControl: true, ...options }).setView(center, zoom);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);
  const syncGestures = () => (canDrag() ? map.dragging.enable() : map.dragging.disable());
  syncGestures();
  PHONE_MQ.addEventListener("change", syncGestures);
  return { map, syncGestures };
}

/* ---------- settings in localStorage ---------- */
// The tax profile is shared by both offer types and both pages; weights are per offer type.
export const SETTINGS_KEY = "flatprice.settings.v1";

/** Parsed JSON object stored under `key` ({} when missing or unreadable). */
export function readStore(key) {
  try {
    return JSON.parse(localStorage.getItem(key) || "null") || {};
  } catch {
    return {};
  }
}

/** Merge `patch` into the object stored under `key` (ignored when storage is unavailable). */
export function writeStore(key, patch) {
  try {
    localStorage.setItem(key, JSON.stringify({ ...readStore(key), ...patch }));
  } catch {
    /* storage unavailable */
  }
}

/** The viewer's tax profile: `defaults` overridden by what they saved on the main page. */
export const storedTaxProfile = (defaults = {}) => ({ ...defaults, ...(readStore(SETTINGS_KEY).profile || {}) });
