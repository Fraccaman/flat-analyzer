// Why a price looks like a deal, or what to clear up first: the codes of
// flatprice/analysis/explain.py (`pros`, `checks`) as plain sentences with the listing's own
// numbers. No DOM; the functions named *Html return
// escaped HTML, the others plain text (escape it before it goes into a page).
//
// Nothing here is a probability that a listing is a bargain. `cheaper_than` is a rank: the
// share of listings priced higher relative to their own estimate.

import { KINDS, fairRange, isScorable, likelySaving } from "./deal.js";
import { approx, chf, esc, isNum, nf0, signed } from "./format.js";
import { t } from "./i18n.js";

const pct = (v) => nf0.format(Math.abs(v));
/** A log ratio (price / estimate) in percent. */
const logPct = (v) => (Math.exp(v) - 1) * 100;
const below = (l) => isNum(l.deal_pct) && l.deal_pct < 0;

/* ---------- open questions and supporting facts ---------- */
// code -> (listing, {buy}) => sentence. Python gives a code only when its inputs exist; the
// shorter wordings are for data that lacks a number.
const CHECK_TEXT = {
  costs_unclear: () => t("The ad gives one rent figure: ask whether utilities are included."),
  loc_approx: (l) =>
    l.place_unknown
      ? t("The ad gives no address and names no quarter, so the estimate assumes an average place and the verdict stops at “low price”: ask for the address.")
      : t("The map point is only the centre of the town or postcode: ask for the address."),
  place_conflict: (l) =>
    t("The ad names {place}, but we place the flat in {town}: ask for the address.", { place: l.place_conflict, town: l.municipality || l.locality || "–" }),
  place_remote: () =>
    t("Few flats are advertised in Val Colla, so the estimate follows villages closer to Lugano and tends to be too high; the verdict stops at “low price”."),
  no_size: () => t("The ad gives no living space, so the estimate is rough: ask for the m²."),
  rooms_conflict: (l) => t("The title and the stated number of rooms ({n}) do not match.", { n: isNum(l.rooms) ? l.rooms : "–" }),
  size_dependent: (l) =>
    t("Without the stated {m2} m², the estimate is CHF {n}: check the size.", { m2: chf(l.living_space_m2), n: approx(l.fair_price_no_size) }),
  wording_dependent: (l) =>
    t("Without the ad's words for luxury, lakefront or pool, the estimate is CHF {n}.", { n: approx(l.fair_price_plain_words) }),
  comps_spread: (l) => {
    const v = (l.comps_detail || []).map((c) => c.adjusted).filter(isNum);
    return v.length > 1
      ? t("Comparable flats ask very different prices: CHF {lo} to {hi}, adjusted to this flat.", { lo: approx(Math.min(...v)), hi: approx(Math.max(...v)) })
      : t("Comparable flats ask very different prices.");
  },
  methods_disagree: (l) =>
    t("Two ways to estimate disagree: CHF {a} from the flat's features, CHF {b} from the comparables.", { a: approx(l.hedonic_price), b: approx(l.comps_price) }),
  unusual: (l) => {
    if (isNum(l.n_comps) && l.n_comps < 3)
      return l.n_comps < 1
        ? t("No comparable flats were found, so the estimate is rough.")
        : t(l.n_comps === 1 ? "Only {n} comparable flat was found, so the estimate is rough." : "Only {n} comparable flats were found, so the estimate is rough.", { n: l.n_comps });
    return t("Few flats are this large ({size}), so the estimate is rough.", { size: sizeText(l) });
  },
  building_low: (l) => {
    const v = { n: l.building_n, p: pct(logPct(l.building_dev_log)) };
    return below(l)
      ? t("{n} other flats in this building are also about {p}% below the estimate.", v)
      : t("{n} other flats in this building are about {p}% below the estimate.", v);
  },
  too_cheap: (l) => t("A price {p}% below the estimate can mean an error or a special condition: ask why.", { p: pct(l.deal_pct) }),
  takeover: () => t("Lease takeover: the landlord must accept you, and the dates are fixed."),
  investment: () => t("Advertised as an investment or as let: ask about the tenant and the rent."),
  needs_work: () => t("The title mentions work to do, a basement or an attic: check the condition."),
  relisted: (l) => t("Advertised {n} times before on the same portal: ask why it is back.", { n: l.n_relists }),
};
const PRO_TEXT = {
  both_below: (l, { buy }) =>
    t(buy ? "Two estimates are above the price: CHF {a} from the flat's features, CHF {b} from the comparables." : "Two estimates are above the rent: CHF {a} from the flat's features, CHF {b} from the comparables.", {
      a: approx(l.hedonic_price),
      b: approx(l.comps_price),
    }),
  below_building: (l) => {
    const v = { n: l.building_n, p: signed(l.deal_pct, 0, "%"), q: signed(logPct(l.building_dev_log), 0, "%") };
    return l.building_n === 1
      ? t("Cheaper than its building: {p} against the estimate, the other flat there {q}.", v)
      : t("Cheaper than its building: {p} against the estimate, the {n} other flats there {q} on average.", v);
  },
  price_cut: (l) => t("The price was cut by {p}%.", { p: pct(l.price_drop_pct) }),
  costs_known: (l) =>
    isNum(l.price_net) && l.price > l.price_net
      ? t("The ad states rent and utilities separately: CHF {a} + {b}.", { a: chf(l.price_net), b: chf(l.price - l.price_net) })
      : t("The ad states rent and utilities separately."),
  exact_address: () => t("The map point is the flat's address."),
};
export const CHECK_CODES = Object.keys(CHECK_TEXT);
export const PRO_CODES = Object.keys(PRO_TEXT);

const sentences = (codes, texts, l, opts) => (codes || []).filter((c) => Object.hasOwn(texts, c)).map((c) => texts[c](l, opts));
/** Open questions of a listing, one sentence each. */
export const checkTexts = (l, opts = {}) => sentences(l.checks, CHECK_TEXT, l, opts);
/** Facts that support the price, one sentence each. */
export const proTexts = (l, opts = {}) => sentences(l.pros, PRO_TEXT, l, opts);

function sizeText(l) {
  return [isNum(l.living_space_m2) ? `${chf(l.living_space_m2)} m²` : null, isNum(l.rooms) ? t("{n} rm", { n: l.rooms }) : null].filter(Boolean).join(", ");
}

/* ---------- the verdict in words ---------- */
/** "cheaper than 97%" / "pricier than 88%" (of the listings, relative to the estimate). null when not ranked. */
export function rankText(l) {
  if (!isScorable(l) || !isNum(l.cheaper_than)) return null;
  const c = l.cheaper_than;
  // rounded down, so nothing is ever "cheaper than 100%"
  return c >= 50 ? t("cheaper than {p}%", { p: Math.floor(Math.min(c, 99)) }) : t("pricier than {p}%", { p: Math.floor(Math.min(100 - c, 99)) });
}
/** "2 open questions" / "no open questions". null when unknown or not scored. */
export function questionsText(l) {
  if (!isScorable(l) || !isNum(l.n_checks)) return null;
  if (l.n_checks === 0) return t("no open questions");
  return t(l.n_checks === 1 ? "{n} open question" : "{n} open questions", { n: l.n_checks });
}
/** Where the price stands against the estimate and the other listings, as one sentence. null when not scored. */
export function standingText(l) {
  if (!isScorable(l) || !isNum(l.deal_pct)) return null;
  const rank = rankText(l);
  const where =
    Math.abs(l.deal_pct) < 0.5 ? t("At the estimate") : t(l.deal_pct < 0 ? "{p}% below the estimate" : "{p}% above the estimate", { p: pct(l.deal_pct) });
  return rank ? t("{where}; for what it is, {rank} of the listings.", { where, rank }) : `${where}.`;
}
/** "8 in 10 flats like this ask CHF 1'346 to 2'416." null when unknown. */
export function rangeText(l) {
  const r = isScorable(l) ? fairRange(l) : null;
  return r ? t("8 in 10 flats like this ask CHF {lo} to {hi}.", { lo: approx(r.lo), hi: approx(r.hi) }) : null;
}
/** Why the listing has no verdict; null when it has one. */
export function noVerdictText(l) {
  if (isScorable(l) && isNum(l.fair_price)) return null;
  if (l.data_suspect) return t("No verdict: the portal served values that look manipulated.");
  const kind = KINDS[l.listing_kind];
  if (kind && l.listing_kind !== "takeover") return `${t("No verdict.")} ${t(kind.title)}`;
  if (!isNum(l.fair_price)) return t("No verdict: the ad gives too little to estimate a price (living space and rooms are missing or implausible).");
  if (below(l)) return t("No verdict: at only CHF {n}, {p}% below the estimate, this may be a mistake, a shared flat or a scam.", { n: chf(l.price), p: pct(l.deal_pct) });
  return t("No verdict: the data in this ad is not plausible.");
}
/* ---------- HTML ---------- */
const list = (title, cls, texts) =>
  texts.length ? `<div class="sh">${esc(title)}</div><ul class="why ${cls}">${texts.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : "";

/** "Why the price looks low" and "Check first", or why there is no verdict. */
export function whyHtml(l, opts = {}) {
  const none = noVerdictText(l);
  if (none) return `<p class="no-verdict">${esc(none)}</p>`;
  const deal = l.verdict === "great" || l.verdict === "good";
  const checks = checkTexts(l, opts);
  return (
    list(deal ? t("Why the price looks low") : t("In its favour"), "pro", proTexts(l, opts)) +
    (checks.length || !isNum(l.n_checks)
      ? list(t("Check first"), "check", checks)
      : `<div class="sh">${t("Check first")}</div><p class="why-none">${t("No open questions in the ad itself. A visit still tells more than any estimate.")}</p>`)
  );
}

/** Heading of the comparables' prices moved to the size of `l`: "At 80 m²". */
export function adjustedLabel(l) {
  if (isNum(l.living_space_m2)) return t("At {n} m²", { n: chf(l.living_space_m2) });
  return isNum(l.rooms) ? t("At {n} rooms", { n: l.rooms }) : t("Adjusted");
}
/** Gap between price and estimate (CHF, positive = cheaper) and the part counted as saving. null when not scored. */
export function savingParts(l) {
  const saving = isScorable(l) ? likelySaving(l) : null;
  if (saving == null) return null;
  return { saving, gap: l.fair_price - l.price, share: Math.round((l.shrink_k ?? 1) * 100) };
}
