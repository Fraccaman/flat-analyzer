// Deal score, mirrored from the Python analysis.
//
// Mirrors flatprice/analysis/score.py (see its module docstring, sections 1, 4-6).
// Who counts: scorable listings get components and a score; the reference set
// (scorable and regular, i.e. without lease takeovers) is what they are ranked against.
// raw signals: value = -ln(price / fair_price) * shrink_k  (shrunk deal on the PLAIN price;
//                      -deal_pct only for legacy rows with no shrink_k field; null stays null)
//              evidence = -n_checks (open questions, flatprice/analysis/explain.py)
//              tax = -(tax_delta_month ?? 0), price_drop = price_drop_pct ?? 0,
//              market_time = min(days_on_market, 90) (null stays null)
//              yield = gross_yield_pct (flats for sale; null stays null)
// comp_k = 100*(less + (equal-1)/2)/(n-1) for a reference listing among the n reference
//          signals (equal includes itself), 100*(less + equal/2)/n for a takeover, rounded to
//          4 decimals; null signal / not scorable -> null. If all reference signals are
//          equal (incl. n<=1) the component carries no information and is null for
//          everyone, so it drops out of the weighted mean.
// score  = sum(w_k*comp_k)/sum(w_k) over k with w_k>0 and comp_k non-null,
//          Math.round(x*10)/10; no such k or not scorable -> null.
// Deal fields (savings, effective price) come from deal.js dealFields. The verdict, deal_z and
// every component but tax do not depend on the viewer and are used as shipped.
// Flats for sale (data_buy.json, scoring.tax_in_price = false): price is the
// price in CHF and the monthly tax delta is NOT added to it (effective = price).

import { dealFields, isReference, isScorable, shrinkK } from "./deal.js";
import { isNum } from "./format.js";

export const COMPONENTS = ["value", "evidence", "tax", "price_drop", "market_time", "yield"];

export const round = (v, d = 1) => (isNum(v) ? Math.round(v * 10 ** d) / 10 ** d : null);

/** Index of the first element of the ascending `sorted` that is >= x (or > x with `after`). */
function bound(sorted, x, after = false) {
  let lo = 0;
  let hi = sorted.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (sorted[mid] < x || (after && sorted[mid] === x)) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** Percentile of x among the ascending reference values; `inside`: x is one of them. */
export function percentileIn(sorted, x, inside) {
  const n = sorted.length;
  const less = bound(sorted, x);
  const equal = bound(sorted, x, true) - less;
  return inside ? (100 * (less + (equal - 1) / 2)) / (n - 1) : (100 * (less + equal / 2)) / n;
}

export function rawComponent(l, key) {
  switch (key) {
    case "value":
      if (l.shrink_k !== undefined) {
        const ok = isNum(l.shrink_k) && isNum(l.price) && isNum(l.fair_price) && l.price > 0 && l.fair_price > 0;
        return ok ? -Math.log(l.price / l.fair_price) * l.shrink_k : null;
      }
      return isNum(l.deal_pct) ? -l.deal_pct : null; // legacy data without shrinkage
    case "evidence":
      return isNum(l.n_checks) ? -l.n_checks : null;
    case "tax":
      return isNum(l.tax_delta_month) ? -l.tax_delta_month : 0;
    case "price_drop":
      return isNum(l.price_drop_pct) ? l.price_drop_pct : 0;
    case "market_time":
      return isNum(l.days_on_market) ? Math.min(l.days_on_market, 90) : null;
    case "yield":
      return isNum(l.gross_yield_pct) ? l.gross_yield_pct : null;
    default:
      return null;
  }
}

/** Sets l["comp_"+key] for every listing (null when not scorable). */
export function computeComponent(listings, key) {
  const field = "comp_" + key;
  const rows = [];
  for (const l of listings) {
    l[field] = null;
    const raw = isScorable(l) ? rawComponent(l, key) : null;
    if (raw != null) rows.push([l, raw, isReference(l)]);
  }
  const ref = rows.filter((r) => r[2]).map((r) => r[1]).sort((a, b) => a - b);
  if (ref.length < 2 || ref[0] === ref[ref.length - 1]) return; // no variance -> no information
  for (const [l, raw, inside] of rows) l[field] = round(percentileIn(ref, raw, inside), 4);
}

export function weightedScore(l, weights) {
  if (!isScorable(l)) return null;
  let num = 0;
  let den = 0;
  for (const k of COMPONENTS) {
    const w = Number(weights[k]) || 0;
    const c = l["comp_" + k];
    if (!(w > 0) || !isNum(c)) continue;
    num += w * c;
    den += w;
  }
  return den > 0 ? round(num / den, 1) : null;
}

/**
 * Recompute viewer-dependent fields in place.
 * opts.taxDelta: optional (bfs) => CHF/month delta (null = unknown). When absent
 * the precomputed tax_delta_month is kept.
 * opts.tau2: global variance of the listings' own deviation, used only for rows missing
 * shrink_k / price_sigma_log.
 * opts.taxInPrice: false for flats for sale (the tax delta is not added to the price).
 * The tax component is always recomputed (going back to the default profile must undo
 * another profile); the others only when missing from the data.
 */
export function recompute(listings, weights, opts = {}) {
  const { taxDelta, tau2, taxInPrice = true } = opts;
  if (taxDelta) {
    for (const l of listings) {
      const d = taxDelta(l.municipality_bfs);
      l.tax_delta_month = d == null ? null : d;
    }
  }
  for (const l of listings) {
    const tax = taxInPrice && isNum(l.tax_delta_month) ? l.tax_delta_month : 0;
    const eff = isNum(l.price) ? l.price + tax : null;
    l.effective_price = round(eff, 2);
    l.effective_deal_pct = isNum(eff) && isNum(l.fair_price) && l.fair_price > 0 ? round((eff / l.fair_price - 1) * 100, 2) : null;
    if (!isNum(l.shrink_k) && isNum(tau2)) l.shrink_k = shrinkK(l.fair_sigma_log, tau2);
    dealFields(l, tax, tau2);
  }
  computeComponent(listings, "tax");
  for (const k of COMPONENTS) {
    if (k !== "tax" && listings.some((l) => isScorable(l) && l["comp_" + k] === undefined)) computeComponent(listings, k);
  }
  for (const l of listings) l.score = weightedScore(l, weights);
  return listings;
}

/* ---------- weights in the page URL ---------- */
// Named ("value:0.7,evidence:0.3"), so links stay valid when a component is added.
export const weightsToText = (weights, components) => components.map((k) => `${k}:${Number(weights[k]) || 0}`).join(",");
/** The weights in `text` that are known components with a valid value. */
export function weightsFromText(text, components) {
  const out = {};
  for (const part of String(text).split(",")) {
    const [k, v] = part.split(":");
    const w = v ? Number(v) : NaN;
    if (components.includes(k) && Number.isFinite(w) && w >= 0) out[k] = w;
  }
  return out;
}
