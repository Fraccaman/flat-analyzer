// Price-history step chart for the map popup. Pure functions, no DOM: app.js
// renders the SVG string and wires the crosshair readout (hover + arrow keys).
//
// Input: l.price_history = [[YYYY-MM-DD, price], ...] (flatprice/store.py
// price_history): one point per price change plus the latest sighting.
// One series, so no legend: the section title names it. The first and last
// prices are labelled directly; every point is also listed in the "All prices"
// table under the chart, so the hover readout never gates a value.

const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const DAY = 86400000;

/** Valid points in time order: [{date, t, price}]. */
export function parseHistory(history) {
  if (!Array.isArray(history)) return [];
  return history
    .filter((p) => Array.isArray(p) && typeof p[0] === "string" && isNum(p[1]))
    .map(([date, price]) => ({ date, t: Date.parse(date + "T00:00:00Z"), price }))
    .filter((p) => isNum(p.t))
    .sort((a, b) => a.t - b.t);
}

/** True when the price changed at least once (a chart is worth drawing). */
export const hasPriceChange = (points) => new Set(points.map((p) => p.price)).size > 1;

/** Points where the price changed (the trailing "still listed" sighting is not one). */
export const changePoints = (points) => points.filter((p, i) => i === 0 || p.price !== points[i - 1].price);

/**
 * Chart geometry in viewBox units. x = time (or the point index when every point is
 * on the same day), y = price with 15% headroom so the step never touches the edges.
 */
export function historyGeometry(points, { width = 256, height = 72, pad = { l: 4, r: 4, t: 16, b: 16 } } = {}) {
  const x0 = pad.l;
  const x1 = width - pad.r;
  const y0 = pad.t;
  const y1 = height - pad.b;
  const tMin = points[0].t;
  const tSpan = points[points.length - 1].t - tMin;
  const prices = points.map((p) => p.price);
  const lo = Math.min(...prices);
  const hi = Math.max(...prices);
  const headroom = (hi - lo) * 0.15 || Math.max(hi * 0.05, 1);
  const pLo = lo - headroom;
  const pHi = hi + headroom;
  const n = points.length;
  const xOf = (p, i) => (tSpan > 0 ? x0 + ((p.t - tMin) / tSpan) * (x1 - x0) : n > 1 ? x0 + (i / (n - 1)) * (x1 - x0) : x1);
  const yOf = (price) => y1 - ((price - pLo) / (pHi - pLo)) * (y1 - y0);
  const pts = points.map((p, i) => ({ ...p, x: xOf(p, i), y: yOf(p.price) }));
  // Step: the price holds until the next change.
  let path = `M${r(pts[0].x)} ${r(pts[0].y)}`;
  for (let i = 1; i < pts.length; i++) path += ` H${r(pts[i].x)} V${r(pts[i].y)}`;
  return { width, height, plot: { x0, x1, y0, y1 }, points: pts, path, days: Math.round(tSpan / DAY) };
}

const r = (v) => Math.round(v * 10) / 10;
const escAttr = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/**
 * SVG markup (styled by .hist-* classes in style.css, so it follows the theme).
 * fmtPrice(number) and fmtDate("YYYY-MM-DD") return plain text.
 */
export function historySvg(geo, fmtPrice, fmtDate, label = "Price history") {
  const { width, height, plot, points } = geo;
  const first = points[0];
  const last = points[points.length - 1];
  const marks = changePoints(points)
    .map((p) => `<circle class="hist-dot" cx="${r(p.x)}" cy="${r(p.y)}" r="4"/>`)
    .join("");
  const labelY = (p) => Math.max(11, r(p.y - 8));
  const lastDot = last.price !== points[points.length - 2]?.price ? "" : `<circle class="hist-end" cx="${r(last.x)}" cy="${r(last.y)}" r="3.5"/>`;
  return (
    `<svg class="hist-svg" viewBox="0 0 ${width} ${height}" width="100%" role="img" tabindex="0" aria-label="${escAttr(label)}">` +
    `<line class="hist-axis" x1="${plot.x0}" x2="${plot.x1}" y1="${plot.y1 + 0.5}" y2="${plot.y1 + 0.5}"/>` +
    `<path class="hist-line" d="${geo.path}"/>` +
    marks +
    lastDot +
    `<text class="hist-val" x="${plot.x0}" y="${labelY(first)}" text-anchor="start">${escAttr(fmtPrice(first.price))}</text>` +
    `<text class="hist-val" x="${plot.x1}" y="${labelY(last)}" text-anchor="end">${escAttr(fmtPrice(last.price))}</text>` +
    `<text class="hist-date" x="${plot.x0}" y="${height - 4}" text-anchor="start">${escAttr(fmtDate(first.date))}</text>` +
    `<text class="hist-date" x="${plot.x1}" y="${height - 4}" text-anchor="end">${escAttr(fmtDate(last.date))}</text>` +
    `<line class="hist-cross" x1="0" x2="0" y1="${plot.y0 - 6}" y2="${plot.y1}" visibility="hidden"/>` +
    `<circle class="hist-focus" r="5" cx="0" cy="0" visibility="hidden"/>` +
    `<rect class="hist-hit" x="0" y="0" width="${width}" height="${height}"/>` +
    `</svg>`
  );
}

/** Index of the point nearest to viewBox x (the crosshair snaps to data). */
export function nearestIndex(points, x) {
  let best = 0;
  for (let i = 1; i < points.length; i++) if (Math.abs(points[i].x - x) < Math.abs(points[best].x - x)) best = i;
  return best;
}

/**
 * What the readout shows for point `i`: {price, date, delta, kind}. kind is
 * "first" (first sighting), "change" (delta = % vs the previous price) or
 * "same" (seen again at an unchanged price; the latest sighting usually is).
 */
export function pointInfo(points, i) {
  const p = points[i];
  if (i === 0) return { price: p.price, date: p.date, delta: null, kind: "first" };
  const prev = points[i - 1].price;
  if (prev === p.price) return { price: p.price, date: p.date, delta: null, kind: "same" };
  return { price: p.price, date: p.date, delta: (p.price / prev - 1) * 100, kind: "change" };
}

/** Next point index for a key press (ArrowLeft/Right, Home, End); null for other keys. */
export function stepIndex(key, cur, n) {
  const next = { Home: 0, End: n - 1, ArrowLeft: cur - 1, ArrowRight: cur + 1 }[key];
  return next === undefined ? null : Math.max(0, Math.min(n - 1, next));
}
