// How one listing is shown: badges, amounts, bars, price history, portals. Shared by
// the listings page (app.js: table, map popup, sheet) and the flat page (flat-page.js).
// Functions return HTML strings. The sentences about a price are in explain.js.

import { premiumForDelta } from "./tax.js";
import { VERDICT_BY_ID, KINDS, isScorable, hasFewChecks, divergingBar, fairRange } from "./deal.js";
import { rankText, questionsText, standingText, rangeText, noVerdictText, savingParts } from "./explain.js";
import { OFFERS, offerFromSearch, flatHref } from "./offers.js";
import { t, tc } from "./i18n.js";
import { isNum, nf0, nf1, chf, approx, esc, signed, safeUrl, offerText, fmtDay } from "./ui.js";
import { parseHistory, hasPriceChange, changePoints, historyGeometry, historySvg, nearestIndex, pointInfo, stepIndex } from "./history.js";

// Rentals or flats for sale: every per-offer-type setting and label (see offers.js).
// Flat pages name theirs in <html data-offer>; the listings page uses ?mode=buy.
export const OFFER = OFFERS[document.documentElement.dataset.offer] || offerFromSearch(window.location.search);
export const WEIGHT_LABELS = { value: t("Value"), evidence: t("Evidence"), tax: t("Tax"), price_drop: t("Price drop"), market_time: t("Market time"), yield: t("Yield") };
/** A text of this offer type (offers.js OFFER.text[key]) in the page language. */
export const ot = (key, vars) => offerText(OFFER.id, key, vars);
export const PER = ot("per"); // "/mo" for rents, "" for sales
export const PRICE = ot("price");
// Components with a weight slider for this offer type (yield exists for sales only).
export const MODE_COMPONENTS = OFFER.components;

/* ---------- formatting ---------- */
export const m2Rate = (v) => (OFFER.m2Digits ? nf1 : nf0).format(v); // CHF/m²: per month (rent) or total (buy)
export const signClass = (v) => (isNum(v) && Math.abs(v) >= 0.5 ? (v < 0 ? "neg" : "pos") : "");
export const placeLabel = (l) => [l.municipality || l.locality, l.area && l.area !== l.municipality ? l.area : null].filter(Boolean).join(" · ") || "–";
export const muniName = (l) => l.municipality || l.locality || t("Unknown");
export const lowConf = (l) => l.model_confidence === "low";
/** Name of an ad: its title, else its street. */
export const listingTitle = (l) => l.title || l.street || t("Listing");
/** Facts as a two-column list; labels and values are HTML. */
export const kvHtml = (rows) => `<dl class="kv">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
/** Button-like link to the ad, "" without a valid URL. */
export function adLink(l, cls) {
  const url = safeUrl(l.url);
  return url ? `<a class="${cls}" href="${esc(url)}" target="_blank" rel="noopener">${esc(t("Open ad on {portal}", { portal: l.portal || t("portal") }))} ↗</a>` : "";
}

/* ---------- verdict presentation ---------- */
// Marker fills (canvas needs literal colours; readable on light and dimmed dark tiles)
export const MARKER = { great: "#0b8a5f", good: "#55bf95", fair: "#9aa3ad", pricey: "#f0a04b", over: "#d64a3c", none: "#c3c7cc" };
export const vClass = (l) => "v-" + (l.verdict || "none");
export const dealPctText = (l) => (isScorable(l) ? signed(l.deal_pct, 1, "%") : "");
/** What the badge says: the verdict, or why there is none. */
export function badgeText(l) {
  if (l.verdict) return tc("verdict", VERDICT_BY_ID[l.verdict].label);
  if (l.data_suspect) return t("Unverified");
  if (isScorable(l)) return t("No estimate");
  return KINDS[l.listing_kind] && l.listing_kind !== "takeover" ? t(KINDS[l.listing_kind].label) : t("Not scored");
}
// Takeovers are scored but come with conditions; the other kinds are named by badge() itself.
export function kindBadge(l) {
  const k = KINDS[l.listing_kind];
  return k && badgeText(l) !== t(k.label) ? `<span class="kind" title="${esc(t(k.title))}">${esc(t(k.label))}</span>` : "";
}
const EST_TITLE = ot("lowConfidence");
export const estMark = (l) => (lowConf(l) ? `<abbr class="est" title="${EST_TITLE}" aria-label="${t("estimate")}">≈</abbr>` : "");
const suspFlag = `<span class="flag" title="${t("Implausible data (e.g. price far below market). Not scored.")}">⚠ ${t("Too good to be true?")}</span>`;
// data_suspect: the portal served values that look manipulated (flatprice/quality.py) and
// there is no trusted copy to fall back on. Such rows are also `suspicious` (not scored).
const DATA_TITLE = t("The portal served values that look manipulated (anti-bot perturbation) and no trusted copy was found. Not scored.");
const dataFlag = `<span class="flag" title="${DATA_TITLE}">⚠ ${t("data may be wrong")}</span>`;
/** Warning on data that cannot be trusted, "" for the other listings. */
export const flagOf = (l) => (l.data_suspect ? dataFlag : l.suspicious ? suspFlag : "");
const MANIP = t("price looks manipulated");

/* ---------- portals (cross-portal duplicates, see flatprice/dedup.py) ---------- */
// Every ad of the flat: l.sources from data.json, or the listing itself (older builds).
export function sourcesOf(l) {
  if (l._sources) return l._sources;
  const src = Array.isArray(l.sources) && l.sources.length ? l.sources : [{ portal: l.portal, url: l.url, price: l.price, key: l.key }];
  l._sources = src.filter((s) => s && s.portal);
  return l._sources;
}
export const portalName = (p) => String(p || "ad").toLowerCase();
// {portal, saving} when another portal lists the same flat for less than the cheapest other one.
// Prices flagged as manipulated (s.flag) and net rents next to a gross one (s.basis) are ignored.
function cheaperOn(l) {
  const priced = sourcesOf(l).filter((s) => isNum(s.price) && !s.flag && s.basis !== "net");
  if (priced.length < 2) return null;
  const sorted = [...priced].sort((a, b) => a.price - b.price);
  const lo = sorted[0];
  const hi = sorted[sorted.length - 1];
  if (hi.price - lo.price < 0.5 || portalName(lo.portal) === portalName(hi.portal)) return null;
  return { portal: portalName(lo.portal), saving: hi.price - lo.price, rent: lo.price };
}
function sourceBadges(l) {
  const cheap = cheaperOn(l);
  return sourcesOf(l)
    .map((s) => {
      const url = safeUrl(s.url);
      const p = portalName(s.portal);
      const isCheap = cheap && p === cheap.portal && s.price === cheap.rent && s.basis !== "net";
      const title = `${t("Open the ad on {portal}", { portal: p })}${isNum(s.price) ? ` · CHF ${chf(s.price)}${PER}${s.basis === "net" ? ` ${t("without utilities")}` : ""}` : ""}${isCheap ? ` · ${t("cheapest (−CHF {n})", { n: chf(cheap.saving) })}` : ""}${s.flag ? ` · ${MANIP}` : ""}`;
      const cls = `src src-${esc(p.replace(/[^a-z0-9]/g, ""))}${isCheap ? " cheap" : ""}`;
      const label = `${esc(p)}${isCheap ? " ↓" : ""}`;
      return url ? `<a class="${cls}" href="${esc(url)}" target="_blank" rel="noopener" title="${esc(title)}">${label} ↗</a>` : `<span class="${cls}" title="${esc(title)}">${label}</span>`;
    })
    .join("");
}
/** Links of a listing: its own page, then the ad on each portal. */
export const linksHtml = (l) =>
  `<span class="srcs"><a class="src page" href="${esc(flatHref(OFFER.id, l.key))}" target="_blank" rel="noopener" title="${t("All the details of this flat, on a page you can share")}">${t("Details")}</a>${sourceBadges(l)}</span>`;

export function badge(l) {
  const why = noVerdictText(l);
  return `<span class="badge ${vClass(l)}"${why ? ` title="${esc(why)}"` : ""}>${esc(badgeText(l))}</span>`;
}
/** Everything said about the verdict in one row: badge, deal %, kind and warnings (popup, flat page). */
export function badgesHtml(l) {
  const scored = isScorable(l);
  return (
    badge(l) +
    (scored ? `<b class="deal-pct ${vClass(l)}-t">${dealPctText(l)}</b>` : "") +
    kindBadge(l) +
    (scored && lowConf(l) ? `<span class="flag" title="${EST_TITLE}">≈ ${t("estimate")}</span>` : "") +
    flagOf(l)
  );
}
/** Likely saving for the table; `gap`: name the full gap to the fair price too (details). */
export function savingText(l, { gap = false, fmt = approx } = {}) {
  const s = savingParts(l);
  if (!s) return { amt: "–", sub: isScorable(l) ? ot("noEstimate") : "" };
  if (Math.abs(s.saving) < 0.5) return { amt: "CHF 0", sub: ot("atFair") };
  const up = s.saving > 0;
  return {
    amt: `CHF ${fmt(Math.abs(s.saving))}`,
    sub: gap ? ot(up ? "savingOfGap" : "extraOfGap", { gap: approx(Math.abs(s.gap)) }) : ot(up ? "likelySave" : "likelyMore"),
  };
}
export function savingTitle(l) {
  const s = savingParts(l);
  if (!s) return "";
  const n = Math.abs(s.saving);
  return ot(s.saving >= 0 ? "likelyBelow" : "likelyAbove", { gap: approx(Math.abs(s.gap)), share: s.share, n: approx(n), y: approx(n * 12) });
}
export function dealBar(l) {
  const g = isScorable(l) ? divergingBar(l.deal_pct) : null;
  if (!g) return "";
  const label = ot(l.deal_pct < 0 ? "pctBelow" : "pctAbove", { p: nf0.format(Math.abs(l.deal_pct)) });
  return (
    `<span class="dbar" role="img" aria-label="${label}" title="${label}">` +
    `<span class="fill v-${l.verdict} ${g.side}${g.clamped ? " clamped" : ""}" style="left:${g.left}%;width:${g.width}%"></span>` +
    `<span class="mid"></span></span>`
  );
}
/** Under the verdict in the list: "cheaper than 97%" and "2 open questions", a line each. */
export function trustLine(l) {
  const parts = [rankText(l), questionsText(l)].filter(Boolean);
  return parts.length ? `<span class="trust" title="${esc(standingText(l) || "")}">${parts.map((p, i) => `<span${i && hasFewChecks(l) ? ' class="few"' : ""}>${esc(p)}</span>`).join("")}</span>` : "";
}
export function scoreRing(l) {
  if (!isNum(l.score)) return `<span class="score-ring none" title="${t("Not scored")}"><span>–</span></span>`;
  return `<span class="score-ring" style="--p:${l.score}" title="${t("Score {s} / 100", { s: nf1.format(l.score) })}"><span>${nf0.format(l.score)}</span></span>`;
}
const HOUSE_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11.5 12 4l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>';
export function photo(l, cls = "") {
  const img = safeUrl(l.image_url);
  if (!img) return `<span class="ph empty ${cls} ${vClass(l)}">${HOUSE_SVG}</span>`;
  return `<span class="ph ${cls} ${vClass(l)}"><img src="${esc(img)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer"></span>`;
}
// Broken images fall back to the placeholder (event delegation; error doesn't bubble)
document.addEventListener(
  "error",
  (e) => {
    const img = e.target;
    if (img instanceof HTMLImageElement && img.parentElement?.classList.contains("ph")) {
      img.parentElement.classList.add("empty");
      img.insertAdjacentHTML("beforebegin", HOUSE_SVG);
      img.remove();
    }
  },
  true,
);

/* ---------- price vs fair price, score breakdown ---------- */
/**
 * The price on one scale with the fair price, the range 8 in 10 flats fall in and the
 * comparables (`comps_detail`), adjusted to the size of `l`. `hrefOf(key)`: page of a
 * comparable, null when it is no longer online. "" when not scored.
 */
export function priceScale(l, hrefOf) {
  const r = isScorable(l) && isNum(l.fair_price) ? fairRange(l) : null;
  if (!r) return "";
  const comps = (l.comps_detail || []).filter((c) => c && isNum(c.adjusted));
  const values = [l.price, l.fair_price, r.lo, r.hi, ...comps.map((c) => c.adjusted)];
  const min = Math.min(...values);
  const span = Math.max(...values) - min || 1;
  const at = (v) => `${(2 + ((v - min) / span) * 96).toFixed(2)}%`;
  const label = (cls, v, text) => `<span class="lb ${cls}" style="--x:${at(v)}">${text}</span>`;
  const dots = comps
    .map((c) => {
      const href = hrefOf(String(c.key));
      const title = esc(
        `CHF ${approx(c.adjusted)} (${t("asked CHF {p} for {m2} m²", { p: chf(c.price), m2: isNum(c.m2) ? chf(c.m2) : "–" })})${href ? "" : ` · ${t("no longer online")}`}`,
      );
      const style = `style="--x:${at(c.adjusted)}" title="${title}"`;
      return href ? `<a class="dot" href="${esc(href)}" aria-label="${title}" ${style}></a>` : `<span class="dot gone" ${style}></span>`;
    })
    .join("");
  const key = (cls, text) => `<li><i class="${cls}"></i>${text}</li>`;
  return (
    `<div class="scale ${vClass(l)}">` +
    label("price", l.price, `${PRICE} <b>${chf(l.price)}</b>`) +
    `<div class="track"><span class="band" style="left:${at(r.lo)};right:calc(100% - ${at(r.hi)})"></span><span class="fair" style="--x:${at(l.fair_price)}"></span><span class="here" style="--x:${at(l.price)}"></span></div>` +
    label("mid", l.fair_price, `${t("Fair")}${lowConf(l) ? " ≈" : ""} <b>${approx(l.fair_price)}</b>`) +
    (dots ? `<div class="dots">${dots}</div>` : "") +
    `</div><ul class="scale-key">${key("band", esc(rangeText(l)))}` +
    (dots ? key("dot", esc(t("{k} of {n} comparable flats cost more, adjusted to this size.", { k: comps.filter((c) => c.adjusted > l.price).length, n: comps.length }))) : "") +
    (comps.some((c) => !hrefOf(String(c.key))) ? key("dot gone", t("no longer online")) : "") +
    `</ul>`
  );
}
/** Score components that count at `weights`, as bars; "" for a flat without a score. */
export function scoreBars(l, weights) {
  if (!isNum(l.score)) return "";
  return (
    `<div class="bars">` +
    MODE_COMPONENTS.filter((k) => weights[k] > 0)
      .map((k) => {
        const v = l["comp_" + k];
        const w = isNum(v) ? Math.max(0, Math.min(100, v)) : 0;
        return `<span>${WEIGHT_LABELS[k]}</span><span class="bar"><span style="width:${w}%"></span></span><span class="v">${isNum(v) ? nf0.format(v) : "–"}</span>`;
      })
      .join("") +
    `</div>`
  );
}
/** [label, value] rows on a sale as an investment; none for rentals. */
export const yieldFacts = (l) =>
  OFFER.buy
    ? [
        [t("Est. rent / month, incl. utilities"), isNum(l.est_rent_month) ? `${l.est_rent_confidence === "low" ? "≈ " : ""}${approx(l.est_rent_month)}` : "–"],
        [t("Gross yield, incl. utilities"), isNum(l.gross_yield_pct) ? `${nf1.format(l.gross_yield_pct)}%` : "–"],
      ]
    : [];

/* ---------- tax, break-even premium (flats for sale, see tax.js premiumForSaving) ---------- */
export const taxTitle = (l) =>
  OFFER.buy
    ? t("Your monthly income + wealth tax vs the reference municipality (CHF {y}/yr)", { y: chf(Math.abs(l.tax_delta_month) * 12) })
    : t("Your monthly tax vs the reference municipality; effective rent CHF {p}", { p: chf(l.effective_price) });
export const premiumLabel = (be) => t("Tax-worth premium ({n} yr)", { n: nf0.format(be.years) });
const premiumTitle = (be) =>
  t("Most worth paying for this flat over the same one in the reference municipality, from your tax saving over {n} years (rate {r}%, {s}% of it recovered on resale). Negative: the discount needed.", {
    n: nf0.format(be.years),
    r: nf1.format(be.rate * 100),
    s: nf0.format(be.resale * 100),
  });
/** Premium for a monthly tax delta under the assumptions `be` (tax.js BREAKEVEN_DEFAULTS), as HTML. */
export function premiumHtml(taxDeltaMonth, be) {
  const v = premiumForDelta(taxDeltaMonth, be);
  if (v == null || Number.isNaN(v)) return "–";
  if (!Number.isFinite(v)) return v > 0 ? "∞" : "−∞";
  return `<span class="${signClass(-v)}">${signed(v)} CHF</span>`;
}
/** The premium as a row of kvHtml. */
export const premiumRow = (l, be) => [`<span title="${esc(premiumTitle(be))}">${premiumLabel(be)}</span>`, premiumHtml(l.tax_delta_month, be)];

/* ---------- price history (see history.js) ---------- */
const priceChanged = (l) => isNum(l.price_change_pct) && Math.abs(l.price_change_pct) >= 0.05;
export function changeTag(l) {
  if (!priceChanged(l)) return "";
  const v = l.price_change_pct;
  return ` <span class="${signClass(v)}" title="${esc(t(v < 0 ? "Cheaper than when first seen (CHF {p})" : "Pricier than when first seen (CHF {p})", { p: chf(l.first_price) }))}">${signed(v, 1, "%")}</span>`;
}
/** Points of a listing's history when there is a change worth charting, else null. */
export function chartPoints(l) {
  const pts = parseHistory(l?.price_history);
  return hasPriceChange(pts) ? pts : null;
}
/** Points of a rendered chart (historyHtml puts them in data-hist). */
const boxPoints = (box) => parseHistory(JSON.parse(box.dataset.hist));
export function historyHtml(l, pts) {
  if (!pts) return "";
  const changes = changePoints(pts);
  const rows = changes
    .map((p, i) => {
      const d = i ? (p.price / changes[i - 1].price - 1) * 100 : null;
      return `<li><span>${esc(fmtDay(p.date))}</span><span>CHF ${chf(p.price)}${d == null ? "" : ` <small class="${signClass(d)}">${signed(d, 1, "%")}</small>`}</span></li>`;
    })
    .join("");
  return (
    `<div class="hist" data-hist="${esc(JSON.stringify(l.price_history))}">` +
    `<p class="hist-read" aria-live="polite"></p>` +
    historySvg(
      historyGeometry(pts),
      (v) => chf(v),
      fmtDay,
      ot("historyLabel", { n: changes.length }),
    ) +
    `<details class="hist-all"><summary>${t("All prices ({n})", { n: changes.length })}</summary><ul class="sources">${rows}</ul></details>` +
    `</div>`
  );
}
/**
 * Readout + crosshair of a history chart. idx = point under the pointer / keyboard
 * focus; null = at rest (latest price, no crosshair). Geometry is recomputed from the
 * points in data-hist (cheap, deterministic) instead of being cached while rendering HTML.
 */
function setHistPoint(box, idx) {
  const pts = boxPoints(box);
  const geo = historyGeometry(pts);
  const active = idx != null;
  const i = active ? idx : pts.length - 1;
  const p = geo.points[i];
  box.dataset.idx = String(i);
  const svg = box.querySelector("svg");
  for (const el of svg.querySelectorAll(".hist-cross, .hist-focus")) el.setAttribute("visibility", active ? "visible" : "hidden");
  for (const a of ["x1", "x2"]) svg.querySelector(".hist-cross").setAttribute(a, p.x);
  svg.querySelector(".hist-focus").setAttribute("cx", p.x);
  svg.querySelector(".hist-focus").setAttribute("cy", p.y);
  const info = pointInfo(pts, i);
  const note = !active ? t("latest") : info.kind === "first" ? t("first seen") : info.kind === "same" ? t("unchanged") : signed(info.delta, 1, "%");
  const b = document.createElement("b");
  b.textContent = `CHF ${chf(info.price)}`;
  const read = box.querySelector(".hist-read");
  read.replaceChildren(b, ` ${fmtDay(info.date)} · ${note}`);
}
/** Resting readout of every chart inside `el` (call it once the HTML is in the page). */
export const restHistory = (el) => el?.querySelectorAll(".hist").forEach((box) => setHistPoint(box, null));
export function wireHistory(root) {
  const boxOf = (e) => e.target.closest?.(".hist-svg")?.closest(".hist") || null;
  const scrub = (e) => {
    const box = boxOf(e);
    const pts = box && boxPoints(box);
    if (!pts) return;
    const svg = box.querySelector("svg");
    const geo = historyGeometry(pts);
    const rect = svg.getBoundingClientRect();
    setHistPoint(box, nearestIndex(geo.points, ((e.clientX - rect.left) / rect.width) * geo.width));
  };
  root.addEventListener("pointermove", scrub);
  root.addEventListener("pointerdown", scrub); // touch: a tap picks a point
  root.addEventListener("pointerout", (e) => {
    const box = boxOf(e);
    if (box && !box.querySelector("svg").contains(e.relatedTarget)) setHistPoint(box, null);
  });
  root.addEventListener("focusout", (e) => {
    const box = boxOf(e);
    if (box) setHistPoint(box, null);
  });
  root.addEventListener("keydown", (e) => {
    const box = boxOf(e);
    const pts = box && boxPoints(box);
    if (!pts) return;
    const next = stepIndex(e.key, Number(box.dataset.idx ?? pts.length - 1), pts.length);
    if (next == null) return;
    e.preventDefault();
    setHistPoint(box, next);
  });
}

/* ---------- the flat's ads ---------- */
const CORRECTED = {
  flatfox: t("Rent, rooms and m² taken from flatfox: the homegate copy looks manipulated."),
  gross_from_twin: t("Rent including utilities taken from another ad of this flat: this one shows only the net rent."),
  history: t("Rent and size from an earlier sighting: the latest homegate data looks manipulated."),
  history_price: t("Rent from an earlier sighting; rooms and m² could not be verified."),
};
export function sourcesHtml(l) {
  const src = sourcesOf(l);
  const flagged = src.some((s) => s.flag);
  const note = CORRECTED[l.data_corrected];
  if (src.length < 2 && !flagged && !note) return "";
  const cheap = cheaperOn(l);
  const rows = src
    .map((s) => {
      const url = safeUrl(s.url);
      const p = esc(portalName(s.portal));
      const name = url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${p} ↗</a>` : p;
      const manip = s.flag ? ` <small class="manip" title="${esc(t("Flag: {flag}", { flag: s.flag }))}">${MANIP}</small>` : "";
      return `<li>${name}<span>${isNum(s.price) ? `CHF ${chf(s.price)}` : "–"}${s.basis === "net" ? ` <small class="net">${t("without utilities")}</small>` : ""}${manip}</span></li>`;
    })
    .join("");
  return (
    `<div class="sh"><span>${src.length > 1 ? t("{n} ads for this flat", { n: src.length }) : t("Ad")}</span></div>` +
    `<ul class="sources">${rows}</ul>` +
    (cheap ? `<p class="cheaper">${esc(t("Cheaper on {portal} by CHF {n}", { portal: cheap.portal, n: chf(cheap.saving) }))}${PER}</p>` : "") +
    (note ? `<p class="corrected">${esc(note)}</p>` : "")
  );
}
