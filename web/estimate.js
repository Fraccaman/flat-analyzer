// Price a flat that is not listed ("Estimate" tab). Mirrors
// flatprice/analysis/estimate.py (module doc there) and the geography of
// flatprice/geo.py: keep them in sync (tests/js/estimate.test.mjs pins the numbers).
// Pure functions, no DOM.

const isNum = (v) => typeof v === "number" && Number.isFinite(v);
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

/** x[name] for every regressor of class `cls` (estimate.regressors). */
export function regressors(card, cls, prop) {
  const { ctx, clip } = card;
  const m2 = prop.living_space_m2;
  const rooms = prop.rooms;
  const x = { intercept: 1 };
  if (cls === "high") {
    x.log_m2 = Math.log(m2);
    x.rooms = isNum(rooms) ? rooms : m2 * ctx.rooms_per_m2;
  } else {
    x.rooms = rooms;
  }
  x.dist_center_km = clamp(isNum(prop.dist_center_km) ? prop.dist_center_km : ctx.dist_fill, clip.dist_center_km);
  x.log1p_dist_lake_km = Math.log1p(clamp(isNum(prop.dist_lake_km) ? prop.dist_lake_km : ctx.lake_fill, clip.dist_lake_km));
  x.furnished = flag(prop.is_furnished);
  x.balcony = flag(prop.has_balcony);
  x.parking = flag(prop.has_parking);
  x.elevator = flag(prop.has_elevator);
  const floor = prop.floor;
  x.lake_view = flag(prop.lake_view);
  x.terrace = flag(prop.terrace || prop.attic);
  x.renovated = flag(prop.renovated);
  x.garden = flag(prop.garden);
  x.ground = isNum(floor) && floor <= 0 ? 1 : 0;
  x.high = prop.attic || (isNum(floor) && floor >= card.high_floor) ? 1 : 0;
  x.utilities = ctx.f_utilities_mean;
  const bucket = yearBucket(prop.year_built);
  for (const b of card.year_buckets) x[`year_${b}`] = bucket === b ? 1 : 0;
  const area = ctx.areas.includes(prop.area) ? prop.area : "other";
  for (const a of ctx.areas) x[`area_${a}`] = a === area ? 1 : 0;
  return x;
}

function median(v) {
  const s = [...v].sort((a, b) => a - b);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/** [log estimate | null, comparables used (nearest first)] (estimate.comparables). */
export function comparables(card, cls, prop, pool, sizeCoef) {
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
  const cand = [];
  pool.forEach((p, i) => {
    if (!usable(p)) return;
    const f = feats(p.latitude, p.longitude, p.living_space_m2, p.rooms);
    cand.push([Math.sqrt(f.reduce((s, v, j) => s + (v - me[j]) ** 2, 0)), i, p]);
  });
  cand.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const near = cand.slice(0, c.k).filter((t) => t[0] <= c.max_dist);
  if (near.length < c.min_n) return [null, []];
  const size = (p) => (high ? Math.log(p.living_space_m2) : p.rooms);
  const mine = high ? Math.log(prop.living_space_m2) : prop.rooms;
  const logs = near.map(([, , p]) => Math.log(p.price) + sizeCoef * (mine - size(p)));
  const used = near.map(([d, , p], i) => ({ key: p.key, price: p.price, dist: d, adjusted: Math.exp(logs[i]) }));
  return [median(logs), used];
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
  const x = regressors(card, cls, prop);
  const missing = k.names.filter((n) => !(n in x));
  if (missing.length) throw new Error(`model regressors not built: ${missing.join(", ")}`);
  const hedonic = k.names.reduce((s, n, i) => s + k.beta[i] * x[n], 0);
  let log = hedonic;
  let method = "hedonic";
  let sigma = k.sigma_hedonic;
  let used = [];
  if (k.blend_weight_hedonic != null && isNum(prop.latitude) && isNum(prop.longitude)) {
    const sizeCoef = k.beta[k.names.indexOf(cls === "high" ? "log_m2" : "rooms")];
    const [comps, near] = comparables(card, cls, prop, pool, sizeCoef);
    if (comps != null) {
      const w = k.blend_weight_hedonic;
      log = w * hedonic + (1 - w) * comps;
      method = "blend";
      sigma = k.sigma_blend;
      used = near;
    }
  }
  const sPred = Math.sqrt(sigma ** 2 + k.tau2);
  const fair = Math.exp(log);
  const z50 = card.z["50"];
  const z80 = card.z["80"];
  const out = {
    class: cls,
    method,
    fair,
    log,
    hedonic: Math.exp(hedonic),
    sigma,
    tau2: k.tau2,
    sigma_pred: sPred,
    model_range: [fair * Math.exp(-sigma), fair * Math.exp(sigma)],
    range50: [Math.exp(log - z50 * sPred), Math.exp(log + z50 * sPred)],
    range80: [Math.exp(log - z80 * sPred), Math.exp(log + z80 * sPred)],
    comps: used,
  };
  if (isNum(m2) && m2 > 0) out.per_m2 = fair / m2;
  return out;
}

/** Listings usable as comparables: regular, not suspicious (estimate.comps_pool). */
export const compsPool = (listings) => listings.filter((l) => (!l.listing_kind || l.listing_kind === "regular") && !l.suspicious);
