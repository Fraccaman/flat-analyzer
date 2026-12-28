// Price a flat that is not listed ("Estimate" tab). Mirrors
// flatprice/analysis/estimate.py (module doc there) and the geography of
// flatprice/geo.py: keep them in sync (tests/js/estimate.test.mjs pins the numbers).
// Pure functions, no DOM.

import { isNum } from "./format.js";
const EARTH_RADIUS_KM = 6371.0088;
const LAKE_KX = Math.cos((46 * Math.PI) / 180) * 111.32; // geo.dist_lake_km scaling
const LAKE_KY = 110.95;

/* ---------- geography (flatprice/geo.py) ---------- */

/** Great-circle distance in km (geo.haversine_km). */
export function haversineKm(lat, lon, refLat, refLon) {
  const r = Math.PI / 180;
  const a = Math.sin(((refLat - lat) * r) / 2) ** 2 + Math.cos(lat * r) * Math.cos(refLat * r) * Math.sin(((refLon - lon) * r) / 2) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(Math.min(1, Math.max(0, a))));
}

// Ray casting on one ring of [lon, lat] points; points on the border count as inside.
function inRing(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
const polygonsOf = (geom) => (geom?.type === "Polygon" ? [geom.coordinates] : geom?.type === "MultiPolygon" ? geom.coordinates : []);
const inPolygon = (lon, lat, poly) => inRing(lon, lat, poly[0]) && !poly.slice(1).some((hole) => inRing(lon, lat, hole));
export const inGeometry = (geom, lat, lon) => polygonsOf(geom).some((poly) => inPolygon(lon, lat, poly));

/** {bfs, name} of the municipality containing the point (first feature wins, like geo.py), or null. */
export function municipalityAt(fc, lat, lon) {
  for (const f of fc?.features || []) {
    if (inGeometry(f.geometry, lat, lon)) return { bfs: Number(f.properties.bfs), name: f.properties.name };
  }
  return null;
}

/** Model area: the nearest Lugano quarter inside Lugano, else the municipality name (geo.assign_area). */
export function areaFor(card, muni, lat, lon) {
  if (!muni) return null;
  if (muni.bfs !== card.geo.lugano_bfs) return muni.name;
  let best = null;
  let bestD = Infinity;
  for (const [name, [qlat, qlon]] of Object.entries(card.geo.quarters)) {
    const d = haversineKm(lat, lon, qlat, qlon);
    if (d < bestD) [best, bestD] = [name, d];
  }
  return best;
}

export const distCenterKm = (card, lat, lon) => haversineKm(lat, lon, card.geo.center[0], card.geo.center[1]);

// Distance from (px, py) to segment (a, b), all in km.
function segDist(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  const t = len2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

/** km to the nearest lake shore (0 on the water), as geo.dist_lake_km; null without lakes. */
export function distLakeKm(lakes, lat, lon) {
  if (!lakes?.length) return null;
  let best = Infinity;
  const px = lon * LAKE_KX;
  const py = lat * LAKE_KY;
  for (const lake of lakes) {
    for (const poly of polygonsOf(lake.geometry)) {
      if (inPolygon(lon, lat, poly)) return 0;
      for (const ring of poly) {
        for (let i = 1; i < ring.length; i++) {
          const d = segDist(px, py, ring[i - 1][0] * LAKE_KX, ring[i - 1][1] * LAKE_KY, ring[i][0] * LAKE_KX, ring[i][1] * LAKE_KY);
          if (d < best) best = d;
        }
      }
    }
  }
  return best;
}

/* ---------- model (estimate.py) ---------- */

/** fair_price.year_bucket */
export function yearBucket(y) {
  if (!isNum(y) || y < 1800 || y > 2100) return "unknown";
  if (y < 1970) return "<1970";
  if (y < 2000) return "1970-1999";
  if (y < 2015) return "2000-2014";
  return "2015+";
}

const clamp = (v, [lo, hi]) => Math.min(Math.max(v, lo), hi);
const flag = (v) => (v ? 1 : 0);
const or = (v, fill) => (isNum(v) ? v : fill);

/** The 0/1 inputs of both models, except the year buckets (estimate._dummies). */
function dummies(card, prop) {
  const { floor, area } = prop;
  const { areas, f_utilities_mean } = card.ctx;
  const known = areas.includes(area) ? area : "other";
  const x = {
    furnished: flag(prop.is_furnished),
    balcony: flag(prop.has_balcony),
    parking: flag(prop.has_parking),
    elevator: flag(prop.has_elevator),
    terrace: flag(prop.terrace || prop.attic),
    ground: flag(isNum(floor) && floor <= 0),
    high: flag(prop.attic || (isNum(floor) && floor >= card.high_floor)),
    utilities: f_utilities_mean,
  };
  for (const n of ["lake_view", "renovated", "garden", "luxury", "lakefront", "pool"]) x[n] = flag(prop[n]);
  for (const a of areas) x[`area_${a}`] = flag(a === known);
  return x;
}

/** x[name] for every regressor of class `cls` (estimate.regressors). */
export function regressors(card, cls, prop) {
  const { ctx, clip, size } = card;
  const x = { intercept: 1, ...dummies(card, prop) };
  x.dist_center_km = clamp(or(prop.dist_center_km, ctx.dist_fill), clip.dist_center_km);
  x.log1p_dist_lake_km = Math.log1p(clamp(or(prop.dist_lake_km, ctx.lake_fill), clip.dist_lake_km));
  const bucket = yearBucket(prop.year_built);
  for (const b of card.year_buckets) x[`year_${b}`] = flag(bucket === b);
  if (cls === "low") return { ...x, rooms: prop.rooms };
  const m2 = prop.living_space_m2;
  const rooms = prop.rooms || m2 * ctx.rooms_per_m2;
  x.log_m2 = Math.log(m2 / size.ref);
  x.log_rooms = Math.log(rooms);
  x.studio = flag(rooms < size.studio_rooms);
  for (const [name, knot] of Object.entries(size.knots)) x[name] = Math.max(Math.log(m2 / knot) * (name === "size_lt50" ? -1 : 1), 0);
  for (const n of ["log1p_dist_lake_km", "lake_view"]) x[`log_m2:${n}`] = x.log_m2 * x[n];
  return x;
}

/** Inputs of the boosted trees (estimate.boost_inputs); NaN = unknown. */
export function boostInputs(card, prop) {
  const { ctx } = card;
  const m2 = prop.living_space_m2;
  const rooms = prop.rooms || m2 * ctx.rooms_per_m2;
  return {
    m2,
    rooms,
    m2_per_room: m2 / rooms,
    latitude: or(prop.latitude, ctx.lat_fill),
    longitude: or(prop.longitude, ctx.lon_fill),
    dist_center_km: or(prop.dist_center_km, ctx.dist_fill),
    dist_lake_km: or(prop.dist_lake_km, ctx.lake_fill),
    floor: or(prop.floor, NaN),
    year_built: or(prop.year_built, NaN),
    ...dummies(card, prop),
  };
}

/** Prediction of the packed trees (flatprice/analysis/boost.py) for the inputs `x`, in their order. */
export function walkTrees(b, x) {
  const inner = 2 ** b.depth - 1;
  let sum = 0;
  for (let t = 0; t * inner < b.feat.length; t++) {
    let node = 0;
    while (node < inner) {
      const f = b.feat[t * inner + node];
      // an unknown input (NaN) fails the comparison: left, like in Python
      node = 2 * node + (x[f] > b.edges[f][b.cut[t * inner + node]] ? 2 : 1);
    }
    sum += b.leaf[t * (inner + 1) + node - inner];
  }
  return b.base + sum * b.unit;
}

const pick = (names, x) => {
  const missing = names.filter((n) => !(n in x));
  if (missing.length) throw new Error(`model regressors not built: ${missing.join(", ")}`);
  return names.map((n) => x[n]);
};

function median(v) {
  const s = [...v].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/** [median log price for this flat's size | null, comparables used (nearest first)] (estimate.comparables). */
export function comparables(card, cls, prop, pool) {
  const slope = card.classes[cls].size_slope;
  const c = card.comps;
  const sc = c.scale;
  const high = cls === "high";
  const feats = (lat, lon, m2, rooms) => {
    const f = [(lon * c.kx) / sc.km, (lat * c.ky) / sc.km];
    if (high) f.push(Math.log(m2) / sc.log_m2, (isNum(rooms) ? rooms : m2 / 30) / sc.rooms);
    else f.push(rooms / sc.rooms);
    return f;
  };
  const usable = (p) =>
    isNum(p.latitude) && isNum(p.longitude) && isNum(p.price) && p.price > 0 && (high ? isNum(p.living_space_m2) && p.living_space_m2 > 0 : isNum(p.rooms));
  const me = feats(prop.latitude, prop.longitude, prop.living_space_m2, prop.rooms);
  const cand = []; // [distance, position, listing]
  pool.forEach((p, i) => {
    if (!usable(p)) return;
    const f = feats(p.latitude, p.longitude, p.living_space_m2, p.rooms);
    const d = Math.sqrt(f.reduce((s, v, j) => s + (v - me[j]) ** 2, 0));
    if (d <= c.max_dist) cand.push([d, i, p]);
  });
  cand.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const exact = cand.filter(([, , p]) => !p.loc_approx); // not on a town's default pin
  const near = (exact.length >= c.min_n ? exact : cand).slice(0, c.k);
  if (near.length < c.min_n) return [null, []];
  const size = (p) => (high ? Math.log(p.living_space_m2) : p.rooms);
  const mine = high ? Math.log(prop.living_space_m2) : prop.rooms;
  const logs = near.map(([, , p]) => Math.log(p.price) + slope * (mine - size(p)));
  const used = near.map(([d, , p], i) => ({ key: p.key, price: p.price, dist: d, adjusted: Math.exp(logs[i]) }));
  return [median(logs), used];
}

/** [sigma, tau2] at a log fair price, from the class's squared error (fair_price.margin and error_split). */
function rowError(card, mse, log) {
  const m = card.margin;
  const eta = m.base + m.fair * (log - m.ref) + m.unstated * (1 - card.ctx.f_utilities_mean);
  const own = mse * clamp(Math.exp(eta / 2), m.clip) ** 2;
  const tau2 = m.share * Math.min(own, m.mse_m2);
  return [Math.sqrt(Math.max(own - tau2, m.floor ** 2)), tau2];
}

/** Fair price and ranges (estimate.estimate); null when the flat cannot be priced. */
export function estimate(card, prop, pool = []) {
  if (!card?.classes) return null;
  const m2 = prop.living_space_m2;
  const rooms = prop.rooms;
  let cls = null;
  if (isNum(m2) && m2 > 0 && card.classes.high) cls = "high";
  else if (isNum(rooms) && rooms > 0 && card.classes.low) cls = "low";
  if (!cls) return null;
  const k = card.classes[cls];
  const dot = pick(k.names, regressors(card, cls, prop)).reduce((s, x, i) => s + k.beta[i] * x, 0);
  let log = dot;
  let method = "hedonic";
  if (k.boost) {
    const w = k.boost.weight;
    log = (1 - w) * dot + w * walkTrees(k.boost, pick(k.boost.names, boostInputs(card, prop)));
    method = "hedonic+trees";
  }
  const located = isNum(prop.latitude) && isNum(prop.longitude);
  const [compsLog, used] = located ? comparables(card, cls, prop, pool) : [null, []];
  let { sigma, tau2 } = k;
  if (card.margin) [sigma, tau2] = rowError(card, sigma ** 2 + tau2, log);
  const sPred = Math.sqrt(sigma ** 2 + tau2);
  const fair = Math.exp(log);
  const z50 = card.z["50"];
  const z80 = card.z["80"];
  const out = {
    class: cls,
    method,
    fair,
    log,
    hedonic: Math.exp(dot),
    sigma,
    tau2,
    sigma_pred: sPred,
    model_range: [fair * Math.exp(-sigma), fair * Math.exp(sigma)],
    range50: [Math.exp(log - z50 * sPred), Math.exp(log + z50 * sPred)],
    range80: [Math.exp(log - z80 * sPred), Math.exp(log + z80 * sPred)],
    comps: used, // shown next to the estimate, not part of it
    comps_price: compsLog == null ? null : Math.exp(compsLog),
  };
  if (isNum(m2) && m2 > 0) out.per_m2 = fair / m2;
  return out;
}

/** Listings usable as comparables: regular, not suspicious (estimate.comps_pool). */
export const compsPool = (listings) => listings.filter((l) => (!l.listing_kind || l.listing_kind === "regular") && !l.suspicious);
