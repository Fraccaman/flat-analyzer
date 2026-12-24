// Figures behind the market overview (insights.html). Pure functions, no DOM:
// each takes the parsed data file(s) and returns plain numbers for insights.js
// to draw. Covered by tests/js/insights.test.mjs.

import { VERDICTS, median, isRegular } from "./deal.js";
import { distCenterKm, distLakeKm } from "./estimate.js";
import { isNum } from "./format.js";


export const MIN_AREA_N = 5; // listings per offer type before a quarter gets a rent-vs-buy row
export const MIN_BAND_N = 5; // listings before a size / distance bar is drawn

export const ROOM_BANDS = [
  { label: "1–1.5 rooms", test: (r) => r < 2 },
  { label: "2–2.5 rooms", test: (r) => r >= 2 && r < 3 },
  { label: "3–3.5 rooms", test: (r) => r >= 3 && r < 4 },
  { label: "4–4.5 rooms", test: (r) => r >= 4 && r < 5 },
  { label: "5+ rooms", test: (r) => r >= 5 },
];
export const LAKE_BANDS = [
  { label: "< 300 m", test: (d) => d < 0.3 },
  { label: "300 m – 1 km", test: (d) => d >= 0.3 && d < 1 },
  { label: "1 – 2 km", test: (d) => d >= 1 && d < 2 },
  { label: "2 km +", test: (d) => d >= 2 },
];
export const CENTER_BANDS = [
  { label: "< 1 km", test: (d) => d < 1 },
  { label: "1 – 2 km", test: (d) => d >= 1 && d < 2 },
  { label: "2 – 4 km", test: (d) => d >= 2 && d < 4 },
  { label: "4 km +", test: (d) => d >= 4 },
];

/* ---------- helpers ---------- */
export const share = (n, total) => (total ? (n / total) * 100 : null);
const medianOf = (ls, field) => median(ls.map((l) => l[field]));

/** Value at quantile q (0..1) of the finite numbers in `xs`, linear interpolation. */
export function quantile(xs, q) {
  const v = xs.filter(isNum).sort((a, b) => a - b);
  if (!v.length) return null;
  const i = (v.length - 1) * q;
  const lo = Math.floor(i);
  return v[lo] + (v[Math.min(lo + 1, v.length - 1)] - v[lo]) * (i - lo);
}

/** Sale price per m² as years of rent per m² (null when either is unknown). */
export const yearsOfRent = (rentM2, buyM2) => (rentM2 > 0 && isNum(buyM2) ? buyM2 / (rentM2 * 12) : null);

/** Map key -> listings, skipping listings whose key is null. */
function groupBy(ls, key) {
  const out = new Map();
  for (const l of ls) {
    const k = key(l);
    if (k == null) continue;
    if (!out.has(k)) out.set(k, []);
    out.get(k).push(l);
  }
  return out;
}

/** Listings that count as the market: regular flats with a price and no data flag. */
export const marketListings = (ls) =>
  ls.filter((l) => isRegular(l) && !l.suspicious && !l.data_suspect && isNum(l.price) && l.price > 0);

/**
 * [{label, n, price, m2price, size}] for the listings whose `value(l)` passes each band's test.
 * Bands with fewer than MIN_BAND_N listings keep their n but get null medians.
 */
export function banded(ls, bands, value) {
  const pairs = ls.map((l) => [l, value(l)]).filter(([, v]) => isNum(v));
  return bands.map((b) => {
    const xs = pairs.filter(([, v]) => b.test(v)).map(([l]) => l);
    const ok = xs.length >= MIN_BAND_N;
    return {
      label: b.label,
      n: xs.length,
      price: ok ? medianOf(xs, "price") : null,
      m2price: ok ? medianOf(xs, "chf_per_m2") : null,
      size: ok ? medianOf(xs, "living_space_m2") : null,
    };
  });
}

/**
 * Histogram of `xs` over [p2, p98] in `bins` equal bins (the tails are folded
 * into the end bins so one outlier does not squash the rest).
 * -> {lo, hi, step, counts, median, q1, q3, n}
 */
export function histogram(xs, bins = 14) {
  const v = xs.filter(isNum);
  if (v.length < 2) return null;
  const lo = quantile(v, 0.02);
  const hi = quantile(v, 0.98);
  if (!(hi > lo)) return null;
  const step = (hi - lo) / bins;
  const counts = new Array(bins).fill(0);
  for (const x of v) counts[Math.min(bins - 1, Math.max(0, Math.floor((x - lo) / step)))]++;
  return { lo, hi, step, counts, median: median(v), q1: quantile(v, 0.25), q3: quantile(v, 0.75), n: v.length };
}

/* ---------- per offer type ---------- */

/** Listings per verdict id (all VERDICTS present) and how many have a verdict at all. */
export function verdictCounts(ls) {
  const counts = Object.fromEntries(VERDICTS.map((v) => [v.id, 0]));
  for (const l of ls) if (l.verdict in counts) counts[l.verdict]++;
  return { counts, judged: Object.values(counts).reduce((a, b) => a + b, 0) };
}

/** Count, median price and median CHF/m² per model area (quarter or municipality). */
function areaStats(ls) {
  const byArea = groupBy(
    ls.filter((l) => isNum(l.chf_per_m2)),
    (l) => l.area || null,
  );
  return new Map([...byArea].map(([a, xs]) => [a, { n: xs.length, price: medianOf(xs, "price"), m2price: medianOf(xs, "chf_per_m2") }]));
}

/** `fn(lat, lon)` for a listing with coordinates, else null. */
const atListing = (fn) => (l) => (isNum(l.latitude) && isNum(l.longitude) ? fn(l.latitude, l.longitude) : null);

/**
 * Everything one offer type's column shows. `geo` = {card, lakes} adds the
 * distance bands (card: an estimator card with geo.center; lakes from
 * municipalities.geojson).
 */
export function summarize(data, geo = {}) {
  const ls = marketListings(data?.listings || []);
  const { counts: verdicts, judged } = verdictCounts(ls);
  const card = geo.card || data?.estimator;
  return {
    n: ls.length,
    price: medianOf(ls, "price"),
    m2price: medianOf(ls, "chf_per_m2"),
    size: medianOf(ls, "living_space_m2"),
    yieldPct: medianOf(ls, "gross_yield_pct"),
    goodShare: share(verdicts.great + verdicts.good, judged),
    verdicts,
    judged,
    rooms: banded(ls, ROOM_BANDS, (l) => l.rooms),
    m2hist: histogram(ls.map((l) => l.chf_per_m2)),
    center: card?.geo?.center ? banded(ls, CENTER_BANDS, atListing((lat, lon) => distCenterKm(card, lat, lon))) : null,
    lake: geo.lakes?.length ? banded(ls, LAKE_BANDS, atListing((lat, lon) => distLakeKm(geo.lakes, lat, lon))) : null,
    areas: areaStats(ls),
  };
}

/* ---------- rent vs buy ---------- */

/** Quarters with enough listings on both sides, cheapest to buy (vs renting) first. */
export function rentVsBuy(rent, buy) {
  const rows = [];
  for (const [area, r] of rent.areas) {
    const b = buy.areas.get(area);
    if (!b || r.n < MIN_AREA_N || b.n < MIN_AREA_N) continue;
    const years = yearsOfRent(r.m2price, b.m2price);
    if (isNum(years)) rows.push({ area, rent: r, buy: b, years, yieldPct: 100 / years });
  }
  return rows.sort((a, b) => a.years - b.years);
}

/**
 * Every area with at least MIN_AREA_N listings of some offer type, busiest first:
 * {area, rent, buy, n} with rent / buy = its areaStats entry, null when too few.
 * `s`: offer id -> summarize() output (either may be missing).
 */
export function areaPrices(s) {
  const side = (o, a) => {
    const r = s[o]?.areas.get(a);
    return r && r.n >= MIN_AREA_N ? r : null;
  };
  const areas = new Set([...(s.rent?.areas.keys() ?? []), ...(s.buy?.areas.keys() ?? [])]);
  return [...areas]
    .filter((a) => a != null)
    .map((area) => ({ area, rent: side("rent", area), buy: side("buy", area) }))
    .filter((r) => r.rent || r.buy)
    .map((r) => ({ ...r, n: (r.rent?.n ?? 0) + (r.buy?.n ?? 0) }))
    .sort((a, b) => b.n - a.n || a.area.localeCompare(b.area));
}

/* ---------- what the model pays for ---------- */

// Each premium is a difference of regressors of the linear model ("high" class:
// flats with a known size), so exp(beta · dx) - 1 is the % on the price, all else equal.
// Lake view and lake distance count more in a large flat ("log_m2:…" regressors), so
// every premium is stated for a flat of PREMIUM_M2. For sales the estimate also averages
// in boosted trees, which have no such per-feature effect: these are the linear half's.
export const PREMIUM_M2 = 80;
export const PREMIUMS = [
  { id: "lake_view", label: "Lake view", dx: { lake_view: 1 } },
  { id: "lakefront", label: "On the lake vs 1 km inland", dx: { log1p_dist_lake_km: -Math.log1p(1) } },
  { id: "new_build", label: "Built 2015+ vs 1970–99", dx: { "year_2015+": 1, "year_1970-1999": -1 } },
  { id: "high", label: "High floor", dx: { high: 1 } },
  { id: "parking", label: "Parking", dx: { parking: 1 } },
  { id: "garden", label: "Garden", dx: { garden: 1 } },
  { id: "terrace", label: "Terrace / attic", dx: { terrace: 1 } },
  { id: "balcony", label: "Balcony", dx: { balcony: 1 } },
  { id: "elevator", label: "Elevator", dx: { elevator: 1 } },
  { id: "furnished", label: "Furnished", dx: { furnished: 1 } },
];

/** PREMIUMS id -> % on the price of a PREMIUM_M2 flat under one estimator card (null when the card lacks a regressor). */
export function premiums(card) {
  const cls = card?.classes?.high;
  if (!cls?.names || !cls?.beta) return null;
  const beta = Object.fromEntries(cls.names.map((n, i) => [n, cls.beta[i]]));
  const size = card.size ? Math.log(PREMIUM_M2 / card.size.ref) : 0; // log_m2 of such a flat
  const pct = (dx) => {
    const terms = Object.entries(dx);
    if (!terms.every(([n]) => isNum(beta[n]))) return null;
    return (Math.exp(terms.reduce((sum, [n, d]) => sum + (beta[n] + size * (beta[`log_m2:${n}`] ?? 0)) * d, 0)) - 1) * 100;
  };
  return Object.fromEntries(PREMIUMS.map((p) => [p.id, pct(p.dx)]));
}

/** Display label of a PREMIUMS entry: the high-floor one names the card's threshold. */
export const premiumLabel = (p, card) => (p.id === "high" && isNum(card?.high_floor) ? `Floor ${card.high_floor}+` : p.label);

/* ---------- municipal tax ---------- */

/**
 * Monthly tax difference vs the reference municipality, for the default tax
 * profile, from the per-municipality stats of every data file (listings summed
 * across offer types). Cheapest first.
 */
export function taxByMunicipality(datas) {
  const rows = new Map();
  for (const d of datas) {
    for (const m of d?.stats?.municipalities || []) {
      if (!isNum(m.tax_delta_month)) continue;
      if (!rows.has(m.municipality_bfs)) {
        rows.set(m.municipality_bfs, { name: m.municipality, bfs: m.municipality_bfs, delta: m.tax_delta_month, multiplier: m.multiplier, listings: 0 });
      }
      rows.get(m.municipality_bfs).listings += m.listings || 0;
    }
  }
  return [...rows.values()].sort((a, b) => a.delta - b.delta);
}

/* ---------- our database ---------- */

/**
 * Weekly new / gone ads of every offer type on one timeline, oldest first:
 * `{weeks: [{week, by: {offer: {new, gone, first?}}}], max}`. `dbs`: offer id ->
 * stats.database. `max` (>= 1) scales the bars; it skips each offer's first
 * tracked week, which counts every ad already online as new.
 */
export function databaseFlow(dbs) {
  const byWeek = new Map();
  let max = 1;
  for (const [offer, db] of Object.entries(dbs)) {
    for (const w of db?.weeks || []) {
      if (!byWeek.has(w.week)) byWeek.set(w.week, { week: w.week, by: {} });
      byWeek.get(w.week).by[offer] = w;
      if (!w.first) max = Math.max(max, w.new, w.gone);
    }
  }
  return { weeks: [...byWeek.values()].sort((a, b) => a.week.localeCompare(b.week)), max };
}

/** Portal names over every offer type, in the order first met (busiest first per type). */
export const databasePortals = (dbs) => [...new Set(Object.values(dbs).flatMap((db) => (db?.portals || []).map((p) => p.portal)))];
