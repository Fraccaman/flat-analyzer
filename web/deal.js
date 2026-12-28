// Deal verdicts and savings. Mirrors flatprice/analysis/score.py (module doc, sections 1-3).
//
// Verdict: one criterion on the PLAIN price, never the tax:
//   deal_z = ln(price / fair_price) / price_sigma_log
//   deal_z <= -Z_GREAT great; <= -Z_GOOD good; < Z_GOOD fair; < Z_GREAT pricey; else over.
//   Only scorable listings have one (shipped per row; not suspicious in older data).
// deal_z, verdict, price_lo / price_hi, cheaper_than, checks and pros are shipped and used as
// they are; deal_z, the verdict and the range are computed here only for data without them.
// With the viewer's tax (k = shrink_k; tax = 0 for flats for sale):
//   saving           = fair_price - effective_price                         raw saving
//   saving_adj       = fair_price * (1 - exp(ln(price / fair_price) * k)) - tax     likely saving
//   deal_pct_adj_eff = -saving_adj / fair_price * 100
// Pure functions only; no DOM.

import { isNum } from "./format.js";

// Half / 80% of the listings lie within +-Z_GOOD / +-Z_GREAT (score.py).
export const Z_GOOD = 0.6745;
export const Z_GREAT = 1.2816;
/** Up to this many open questions count as "few" (explain.py FEW_CHECKS). */
export const FEW_CHECKS = 1;

/** Ordered best -> worst. The ids are older than the labels: "great" is a very low asking price
 *  for what the ad says, not a proven bargain. */
export const VERDICTS = [
  { id: "great", label: "Very low price", short: "Very low", rank: 4 },
  { id: "good", label: "Low price", short: "Low", rank: 3 },
  { id: "fair", label: "Fair price", short: "Fair", rank: 2 },
  { id: "pricey", label: "Pricey", short: "Pricey", rank: 1 },
  { id: "over", label: "Overpriced", short: "Over", rank: 0 },
];
export const VERDICT_BY_ID = Object.fromEntries(VERDICTS.map((v) => [v.id, v]));

export const KINDS = {
  takeover: { label: "Takeover", title: "Lease takeover (subentro): the current tenant looks for a successor. Compared with regular flats, but not used to build the estimate." },
  short_term: { label: "Short-term", title: "Temporary or short stay, usually priced differently from a normal lease." },
  room: { label: "Room", title: "A room in a shared flat, priced per room." },
  wanted: { label: "Wanted", title: "Someone looking for a flat: the price is their budget, not a rent." },
  not_flat: { label: "Not a flat", title: "An office, a parking space or another place that is not a flat." },
  building: { label: "Building", title: "A house, a whole building or several units sold together, not one flat." },
  abroad: { label: "Abroad", title: "The ad places the flat outside Switzerland, under a Swiss town." },
  encumbered: { label: "Encumbered", title: "Bare ownership, usufruct, life annuity or auction: not a plain sale." },
};

/** Plain flat the model prices (not a takeover, short stay, ...). */
export const isRegular = (l) => !l.listing_kind || l.listing_kind === "regular";
/** Gets a verdict and a score (data without the field: anything not suspicious). */
export const isScorable = (l) => (typeof l.scorable === "boolean" ? l.scorable : !l.suspicious);
/** One of the listings the others are ranked against. */
export const isReference = (l) => isScorable(l) && isRegular(l);

/** Scored, with few enough open questions to take the price at face value more easily. */
export const hasFewChecks = (l) => isScorable(l) && isNum(l.n_checks) && l.n_checks <= FEW_CHECKS;

/** shrink_k for a sigma given the global tau2 (fallback when a row lacks shrink_k). */
export const shrinkK = (sigma, tau2) => (isNum(sigma) && isNum(tau2) && sigma > 0 ? tau2 / (tau2 + sigma * sigma) : null);

/** Sd of ln(price / fair_price): shipped, or from the estimate's own sigma and tau2. */
function priceSigma(l, tau2) {
  if (isNum(l.price_sigma_log) && l.price_sigma_log > 0) return l.price_sigma_log;
  return isNum(l.fair_sigma_log) && l.fair_sigma_log > 0 && isNum(tau2) ? Math.sqrt(l.fair_sigma_log ** 2 + tau2) : null;
}

/**
 * Savings and shrunk deal % including `tax` (CHF/month added to the price, 0 when it is not),
 * plus price_sigma_log and deal_z when the data lacks them. Sets them on `l` and returns it.
 */
export function dealFields(l, tax = 0, tau2 = null) {
  const fair = l.fair_price;
  const k = l.shrink_k;
  const lr = isNum(l.price) && l.price > 0 && isNum(fair) && fair > 0 ? Math.log(l.price / fair) : null;
  l.saving_adj = isNum(lr) && isNum(k) ? fair * (1 - Math.exp(lr * k)) - tax : null;
  l.deal_pct_adj_eff = isNum(l.saving_adj) ? (-l.saving_adj / fair) * 100 : null;
  if (!isNum(l.price_sigma_log)) l.price_sigma_log = priceSigma(l, tau2);
  if (l.scorable === undefined || l.deal_z === undefined) l.deal_z = isNum(lr) && isNum(l.price_sigma_log) ? lr / l.price_sigma_log : null;
  return l;
}

/**
 * Likely saving on the price alone, without the tax (CHF, negative = likely extra): the gap to
 * the fair price, shrunk by shrink_k. saving_adj is this minus the tax. null when unknown.
 */
export function likelySaving(l) {
  if (!isNum(l.price) || !(l.price > 0) || !isNum(l.fair_price) || !(l.fair_price > 0) || !isNum(l.shrink_k)) return null;
  return l.fair_price * (1 - Math.exp(Math.log(l.price / l.fair_price) * l.shrink_k));
}

/** Verdict for a deal_z (negative = cheaper than fair). null when unknown. */
export function verdictFor(z) {
  if (!isNum(z)) return null;
  if (z <= -Z_GREAT) return VERDICT_BY_ID.great;
  if (z <= -Z_GOOD) return VERDICT_BY_ID.good;
  if (z < Z_GOOD) return VERDICT_BY_ID.fair;
  if (z < Z_GREAT) return VERDICT_BY_ID.pricey;
  return VERDICT_BY_ID.over;
}

/** Raw CHF below the fair price with the viewer's tax (positive = good). null when unknown. */
export function rawSaving(l) {
  if (!isNum(l.fair_price) || l.fair_price <= 0) return null;
  const eff = isNum(l.effective_price) ? l.effective_price : isNum(l.price) ? l.price : null;
  if (!isNum(eff)) return null;
  return Math.round((l.fair_price - eff) * 100) / 100;
}

/** Price range 8 in 10 listings fall in: fair_price * exp(-/+ Z_GREAT * price_sigma_log). null when unknown. */
export function fairRange(l) {
  if (isNum(l.price_lo) && isNum(l.price_hi)) return { lo: l.price_lo, hi: l.price_hi };
  if (!isNum(l.fair_price) || !isNum(l.price_sigma_log)) return null;
  const w = Z_GREAT * l.price_sigma_log;
  return { lo: l.fair_price * Math.exp(-w), hi: l.fair_price * Math.exp(w) };
}

/** Set l.saving, l.verdict (id|null), l.verdict_rank (number|null) in place. Call after recompute(). */
export function annotate(listings) {
  for (const l of listings) {
    // `scorable` marks data whose shipped verdict follows the current rule
    const v = l.scorable !== undefined && l.verdict !== undefined ? VERDICT_BY_ID[l.verdict] : verdictFor(l.deal_z);
    l.saving = rawSaving(l);
    l.verdict = v && isScorable(l) ? v.id : null;
    l.verdict_rank = l.verdict ? v.rank : null;
  }
  return listings;
}

/** True when the listing's verdict is at least `minId` (null minId = always true). */
export function meetsVerdict(l, minId) {
  if (!minId) return true;
  const min = VERDICT_BY_ID[minId];
  if (!min) return true;
  return isNum(l.verdict_rank) && l.verdict_rank >= min.rank;
}

/**
 * Geometry of a diverging bar centred at 0 (percent of the full track width).
 * Negative pct grows to the left of the centre, positive to the right.
 */
export function divergingBar(pct, clamp = 40) {
  if (!isNum(pct)) return null;
  const c = Math.max(-clamp, Math.min(clamp, pct));
  const w = (Math.abs(c) / clamp) * 50;
  return { left: c < 0 ? 50 - w : 50, width: w, side: c < 0 ? "left" : c > 0 ? "right" : "none", clamped: Math.abs(pct) > clamp };
}

/** Median of the finite numbers in `values` (null when none). */
export function median(values) {
  const v = values.filter(isNum).sort((a, b) => a - b);
  if (!v.length) return null;
  const m = v.length >> 1;
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
}

/**
 * Header summary over the listings currently shown. The deal counts are about
 * regular flats: takeovers have a verdict too, but come with conditions.
 * greatFewChecks: the "great" ones with at most FEW_CHECKS open questions.
 */
export function summarize(listings) {
  const regular = listings.filter(isReference);
  const great = regular.filter((l) => l.verdict === "great");
  return {
    count: listings.length,
    great: great.length,
    greatFewChecks: great.filter(hasFewChecks).length,
    goodOrBetter: regular.filter((l) => isNum(l.verdict_rank) && l.verdict_rank >= VERDICT_BY_ID.good.rank).length,
    medianChfM2: median(listings.filter((l) => !l.suspicious).map((l) => l.chf_per_m2)),
  };
}
