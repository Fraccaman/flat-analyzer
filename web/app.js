import { makeTaxCalculator, tablesUsable, multiplierPct, BREAKEVEN_DEFAULTS } from "./tax.js";
import { COMPONENTS, recompute, weightsToText, weightsFromText } from "./score.js";
import { VERDICTS, FEW_CHECKS, annotate, isScorable, hasFewChecks, likelySaving, meetsVerdict, summarize } from "./deal.js";
import { rangeText } from "./explain.js";
import { OFFERS, offerHref } from "./offers.js";
import { t, tc } from "./i18n.js";
import {
  $,
  isNum,
  nf0,
  nf1,
  chf,
  approx,
  esc,
  signed,
  PHONE_MQ,
  isPhone,
  osmMap,
  SETTINGS_KEY,
  readStore,
  writeStore,
  initPage,
  fmtDateTime,
} from "./ui.js";
import {
  OFFER,
  WEIGHT_LABELS,
  ot,
  PER,
  PRICE,
  MODE_COMPONENTS,
  m2Rate,
  signClass,
  placeLabel,
  muniName,
  lowConf,
  listingTitle,
  MARKER,
  vClass,
  dealPctText,
  badgeText,
  kindBadge,
  estMark,
  flagOf,
  sourcesOf,
  portalName,
  linksHtml,
  badge,
  badgesHtml,
  savingText,
  savingTitle,
  dealBar,
  trustLine,
  scoreRing,
  photo,
  taxTitle,
  premiumLabel,
  premiumHtml,
  changeTag,
} from "./listing-view.js";

/* global L */
// Phones (ui.js PHONE_MQ): details in a bottom sheet, preview map, shorter list pages.
const capStep = () => (isPhone() ? 50 : 500); // rows rendered per "Show more"
const state = {
  data: null,
  listings: [],
  byKey: new Map(),
  defaults: null,
  profile: null,
  weights: null,
  few: false, // "Few open questions only", kept in the URL
  breakeven: null, // break-even premium assumptions (flats for sale), see tax.js
  calc: null,
  sort: { key: "score", dir: "desc" },
  cap: 0, // set from capStep() in main
  excludedMunis: new Set(),
  excludedPortals: new Set(),
  activeKey: null,
  visible: [], // filtered + sorted (table)
};

/* ---------- settings persistence ---------- */
// The tax profile is shared by both offer types (and the Estimate page); weights are per offer type.
function loadStored() {
  const s = readStore(SETTINGS_KEY);
  return { profile: s.profile, breakeven: s.breakeven, weights: readStore(OFFER.weightsKey).weights };
}
function saveStored() {
  writeStore(SETTINGS_KEY, { profile: state.profile, breakeven: state.breakeven });
  writeStore(OFFER.weightsKey, { weights: state.weights });
}
function parseHash() {
  const out = {};
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
  const p = params.get("p");
  if (p) {
    const [filing, income, wealth, ref] = p.split(",");
    out.profile = {};
    if (filing === "single" || filing === "married") out.profile.filing = filing;
    if (isFinite(+income) && income !== "") out.profile.taxable_income = +income;
    if (isFinite(+wealth) && wealth !== "") out.profile.taxable_wealth = +wealth;
    if (isFinite(+ref) && ref !== "") out.profile.reference_bfs = +ref;
  }
  const b = params.get("b");
  if (b) {
    const [years, rate, resale] = b.split(",").map((x) => (x === "" ? NaN : Number(x)));
    out.breakeven = {};
    if (years > 0) out.breakeven.years = years;
    if (rate > -1) out.breakeven.rate = rate;
    if (resale >= 0 && resale <= 1) out.breakeven.resale = resale;
  }
  const w = params.get("wt");
  if (w) out.weights = weightsFromText(w, MODE_COMPONENTS);
  out.few = params.get("few") === "1";
  return out;
}
const profileHash = (p) => `p=${p.filing},${p.taxable_income},${p.taxable_wealth},${p.reference_bfs}`;
function writeHash() {
  const be = state.breakeven;
  const hash =
    `${profileHash(state.profile)}&wt=${weightsToText(state.weights, MODE_COMPONENTS)}` +
    (OFFER.buy ? `&b=${be.years},${be.rate},${be.resale}` : "") +
    (state.few ? "&few=1" : "");
  history.replaceState(null, "", "#" + hash);
  updateModeLinks();
}
// Rent / buy switch: keeps the tax profile (weights differ per mode).
function updateModeLinks() {
  const nav = $("#mode-switch");
  const modes = state.data?.modes || [OFFER.id];
  const hash = state.profile ? profileHash(state.profile) : "";
  for (const a of nav.querySelectorAll("a[data-mode]")) {
    const m = a.dataset.mode;
    a.hidden = !modes.includes(m);
    a.href = offerHref(m, hash);
    if (m === OFFER.id) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  // Estimate tab (estimate.html): needs a fitted model in the data
  const est = nav.querySelector("a[data-page=estimate]");
  est.hidden = !state.data?.estimator;
  est.href = `estimate.html?mode=${OFFER.id}${hash ? "#" + hash : ""}`;
  nav.hidden = [...nav.querySelectorAll("a")].filter((a) => !a.hidden).length < 2;
}
const sameProfile = (a, b) =>
  a.filing === b.filing && +a.taxable_income === +b.taxable_income && +a.taxable_wealth === +b.taxable_wealth && +a.reference_bfs === +b.reference_bfs;

/* ---------- scoring ---------- */
function rescore() {
  const tablesOk = tablesUsable(state.data.tax, state.profile.canton || "TI");
  const useDefaultTax = sameProfile(state.profile, state.defaults.tax_profile) || !tablesOk;
  state.calc = tablesOk ? makeTaxCalculator(state.data.tax, state.profile) : null;
  if (useDefaultTax) for (const l of state.listings) l.tax_delta_month = l._tdm0;
  const tau2 = state.data.scoring?.tau2;
  const taxInPrice = state.data.scoring?.tax_in_price !== false;
  recompute(state.listings, state.weights, useDefaultTax ? { tau2, taxInPrice } : { taxDelta: state.calc.delta, tau2, taxInPrice });
  annotate(state.listings); // the verdict does not depend on the profile
  $("#tax-note").textContent = (tablesOk ? ot("taxNote") : t("Tax tables unavailable in this build — showing precomputed tax deltas only."));
}

/* ---------- filters ---------- */
function readFilters() {
  const f = new FormData($("#filters"));
  const num = (k) => (f.get(k) === "" || f.get(k) == null ? null : Number(f.get(k)));
  return {
    q: String(f.get("q") || "").trim().toLowerCase(),
    verdict_min: String(f.get("verdict_min") || ""),
    price_min: num("price_min"),
    price_max: num("price_max"),
    rooms_min: num("rooms_min"),
    m2_min: num("m2_min"),
    furnished: f.get("furnished"),
    hide_suspicious: f.get("hide_suspicious") === "on",
    few_checks: f.get("few_checks") === "on",
    in_view: f.get("in_view") === "on",
  };
}
function passes(l, f) {
  // data_suspect rows stay visible (with their "data may be wrong" badge)
  if (f.hide_suspicious && l.suspicious && !l.data_suspect) return false;
  if (!meetsVerdict(l, f.verdict_min)) return false;
  if (f.few_checks && !hasFewChecks(l)) return false;
  if (f.price_min != null && !(l.price >= f.price_min)) return false;
  if (f.price_max != null && !(l.price <= f.price_max)) return false;
  if (f.rooms_min != null && !(l.rooms >= f.rooms_min)) return false;
  if (f.m2_min != null && !(l.living_space_m2 >= f.m2_min)) return false;
  if (!OFFER.buy && f.furnished === "yes" && !l.is_furnished) return false;
  if (!OFFER.buy && f.furnished === "no" && l.is_furnished) return false;
  if (state.excludedMunis.has(muniName(l))) return false;
  if (state.excludedPortals.size && sourcesOf(l).every((s) => state.excludedPortals.has(portalName(s.portal)))) return false;
  if (f.q && !l._search.includes(f.q)) return false;
  return true;
}

/* ---------- filter bar: verdict counts, active-filter chips, panel ---------- */
const VERDICT_OPTS = ["", "great", "good", "fair", "pricey"];
const VERDICT_CHIP = { great: t("Very low prices"), good: t("Low price or better"), fair: t("Fair or better"), pricey: t("No overpriced") };
/** Listings each verdict option would show, given every other filter (and the map view). */
function verdictCounts(f, bounds) {
  const n = Object.fromEntries(VERDICT_OPTS.map((v) => [v, 0]));
  const g = { ...f, verdict_min: "" };
  for (const l of state.listings) {
    if (!passes(l, g) || (bounds && !(l._latlng && bounds.contains(l._latlng)))) continue;
    for (const v of VERDICT_OPTS) if (meetsVerdict(l, v)) n[v]++;
  }
  return n;
}
function compactPrice(v) {
  if (!OFFER.buy) return chf(v);
  return v >= 1e6 ? `${nf1.format(v / 1e6)}M` : v >= 1e3 ? `${nf0.format(v / 1e3)}k` : chf(v);
}
/** compactPrice for estimates, which are not exact to the franc. */
const compactEst = (v) => (OFFER.buy ? compactPrice(v) : approx(v));
/** [{id, label}] of the filters that differ from their defaults (the search box excluded). */
function activeFilters(f) {
  const out = [];
  if (f.price_min != null && f.price_max != null) out.push({ id: "price", label: `${PRICE} ${compactPrice(f.price_min)}–${compactPrice(f.price_max)}` });
  else if (f.price_min != null) out.push({ id: "price", label: `${PRICE} ≥ ${compactPrice(f.price_min)}` });
  else if (f.price_max != null) out.push({ id: "price", label: `${PRICE} ≤ ${compactPrice(f.price_max)}` });
  if (f.rooms_min != null) out.push({ id: "rooms_min", label: t("{n}+ rooms", { n: f.rooms_min }) });
  if (f.m2_min != null) out.push({ id: "m2_min", label: `≥ ${chf(f.m2_min)} m²` });
  if (!OFFER.buy && f.furnished === "yes") out.push({ id: "furnished", label: t("Furnished") });
  if (!OFFER.buy && f.furnished === "no") out.push({ id: "furnished", label: t("Unfurnished") });
  if (!f.hide_suspicious) out.push({ id: "hide_suspicious", label: t("Incl. suspicious") });
  if (f.few_checks) out.push({ id: "few_checks", label: t("Few open questions") });
  if (f.in_view) out.push({ id: "in_view", label: t("In map view") });
  for (const p of [...state.excludedPortals].sort()) out.push({ id: "portal:" + p, label: t("No {portal}", { portal: p }) });
  const allMunis = state.muniNames || [];
  const ex = state.excludedMunis.size;
  if (ex) {
    const kept = allMunis.filter((n) => !state.excludedMunis.has(n));
    const label = !kept.length
      ? t("No municipality")
      : kept.length <= 2
        ? kept.join(", ")
        : ex <= 2
          ? t("Not {names}", { names: [...state.excludedMunis].join(", ") })
          : t("{k} of {n} municipalities", { k: kept.length, n: allMunis.length });
    out.push({ id: "munis", label });
  }
  return out;
}
function renderFilterState(f, bounds) {
  const counts = verdictCounts(f, bounds);
  for (const i of document.querySelectorAll("#verdict-seg i[data-n]")) i.textContent = nf0.format(counts[i.dataset.n] ?? 0);
  const act = activeFilters(f);
  const badge = $("#filter-count");
  badge.hidden = !act.length;
  badge.textContent = String(act.length);
  $("#filter-btn").classList.toggle("on", act.length > 0);
  const chips = [...act];
  if (f.q) chips.unshift({ id: "q", label: `“${f.q}”` });
  if (f.verdict_min) chips.unshift({ id: "verdict_min", label: VERDICT_CHIP[f.verdict_min] || f.verdict_min });
  const box = $("#active-chips");
  box.hidden = !chips.length;
  box.innerHTML =
    chips.map((c) => `<button type="button" class="chip" data-clear="${esc(c.id)}" aria-label="${esc(t("Remove filter: {label}", { label: c.label }))}">${esc(c.label)}<span aria-hidden="true">×</span></button>`).join("") +
    (chips.length > 1 ? `<button type="button" class="link chip-clear" data-clear="*">${t("Clear all")}</button>` : "");
  const sel = state.muniNames ? state.muniNames.length - state.excludedMunis.size : 0;
  $("#muni-sel").textContent = state.muniNames ? t("{k} of {n}", { k: nf0.format(sel), n: nf0.format(state.muniNames.length) }) : "";
}
/** Reset one filter (chip id) or all of them ("*") to its default. */
function clearFilter(id) {
  const el = $("#filters").elements;
  const all = id === "*";
  if (all || id === "q") el.q.value = "";
  if (all || id === "verdict_min") el.verdict_min.value = "";
  if (all || id === "price") el.price_min.value = el.price_max.value = "";
  if (all || id === "rooms_min") el.rooms_min.value = "";
  if (all || id === "m2_min") el.m2_min.value = "";
  if (all || id === "furnished") el.furnished.value = "any";
  if (all || id === "hide_suspicious") el.hide_suspicious.checked = true;
  if (all || id === "few_checks") el.few_checks.checked = false;
  if (all || id === "in_view") el.in_view.checked = false;
  if (all || id === "munis") setMunis(() => true);
  if (all) state.excludedPortals.clear();
  else if (id.startsWith("portal:")) state.excludedPortals.delete(id.slice(7));
  for (const i of document.querySelectorAll("#portal-list input")) i.checked = !state.excludedPortals.has(i.value);
  state.cap = capStep();
  renderTable();
}
/** Check the municipalities for which keep(name, checked) is true (only those matching the search box). */
function setMunis(keep, onlyShown = false) {
  for (const i of document.querySelectorAll("#muni-list input")) {
    if (onlyShown && i.closest("label").hidden) continue;
    i.checked = keep(i.value, i.checked);
    i.checked ? state.excludedMunis.delete(i.value) : state.excludedMunis.add(i.value);
  }
}
function setFilterPanel(open) {
  $("#filter-panel").hidden = !open;
  $("#filter-btn").setAttribute("aria-expanded", String(open));
  if (open) $("#filter-panel").querySelector("input:not([type=radio]), input:checked")?.focus({ preventScroll: true });
}

/* ---------- sorting ---------- */
const SORTS = {
  score: { label: t("Best score"), dir: "desc" },
  deal_pct: { label: t("Biggest discount (%)"), dir: "asc", get: (l) => (isScorable(l) ? l.deal_pct : null) },
  cheaper_than: { label: t("Cheaper than most listings"), dir: "desc" },
  likely_saving: { label: ot("savingSort"), dir: "desc", get: (l) => (isScorable(l) ? likelySaving(l) : null) },
  price: { label: ot("lowestSort"), dir: "asc" },
  ...(OFFER.buy
    ? { gross_yield_pct: { label: t("Highest gross yield"), dir: "desc" } }
    : { effective_price: { label: t("Lowest effective rent"), dir: "asc" } }),
  rooms: { label: t("Most rooms"), dir: "desc" },
  living_space_m2: { label: t("Largest m²"), dir: "desc" },
  chf_per_m2: { label: t("Lowest CHF/m²"), dir: "asc" },
  tax_delta_month: { label: t("Lowest tax Δ"), dir: "asc" },
  first_seen: { label: t("Newest"), dir: "desc", get: (l) => Date.parse(l.first_seen) },
  days_on_market: { label: t("Longest listed"), dir: "desc" },
  price_change_pct: { label: t("Biggest price cut"), dir: "asc" },
  location: { label: t("Municipality A–Z"), dir: "asc", get: (l) => placeLabel(l).toLowerCase() },
  portal: { label: t("Portal"), dir: "asc", get: (l) => (l.portal || "").toLowerCase() },
};

function sortList(list) {
  const s = SORTS[state.sort.key] || SORTS.score;
  const get = s.get || ((l) => l[state.sort.key]);
  const dir = state.sort.dir === "asc" ? 1 : -1;
  const keyed = list.map((l) => [l, get(l)]);
  keyed.sort((a, b) => {
    const va = a[1];
    const vb = b[1];
    const na = va == null || (typeof va === "number" && !Number.isFinite(va));
    const nb = vb == null || (typeof vb === "number" && !Number.isFinite(vb));
    if (na || nb) return na === nb ? 0 : na ? 1 : -1; // nulls (incl. suspicious score) last
    return (va < vb ? -1 : va > vb ? 1 : 0) * dir;
  });
  return keyed.map((k) => k[0]);
}
function setSort(key, toggle = false) {
  if (!SORTS[key]) return;
  if (toggle && state.sort.key === key) state.sort.dir = state.sort.dir === "asc" ? "desc" : "asc";
  else state.sort = { key, dir: SORTS[key].dir };
  $("#sort-select").value = key;
  syncSortDir();
  buildHeader();
  renderTable();
}
function syncSortDir() {
  const asc = state.sort.dir === "asc";
  const b = $("#sort-dir");
  b.textContent = asc ? "↑" : "↓";
  b.title = t(asc ? "Ascending · click to reverse" : "Descending · click to reverse");
  b.setAttribute("aria-label", b.title);
}

/* ---------- table ---------- */
const COLUMNS = [
  { key: "photo", label: t("Photo"), sr: true, cls: "c-photo", fmt: (l) => photo(l, "thumb") },
  {
    key: "deal_pct",
    label: t("Verdict"),
    title: ot("dealTitle"),
    cls: "txt c-deal",
    fmt: (l) =>
      `<div class="deal-top">${badge(l)}<span class="deal-pct v-${l.verdict || "none"}-t">${isScorable(l) ? estMark(l) : ""} ${dealPctText(l)}</span></div>` +
      dealBar(l) +
      trustLine(l) +
      (l.suspicious || kindBadge(l) ? `<div class="deal-flags">${kindBadge(l)}${flagOf(l)}</div>` : ""),
  },
  {
    key: "likely_saving",
    label: ot("savingColumn"),
    title: t("The part of the gap to the fair price that is likely a real saving, without tax"),
    cls: "c-saving",
    fmt: (l) => {
      const sv = savingText(l, { fmt: compactEst });
      return `<span class="amt v-${l.verdict || "none"}-t">${sv.amt}</span><span class="sub">${sv.sub}</span>`;
    },
    tdTitle: savingTitle,
  },
  {
    key: "price",
    label: PRICE,
    title: ot("priceTitle"),
    cls: "c-rent",
    fmt: (l) =>
      `<span class="amt">${chf(l.price)}</span>` +
      (isScorable(l) && isNum(l.fair_price) ? `<span class="sub" title="${esc(rangeText(l) || "")}">${t("fair")} ${lowConf(l) ? "≈ " : ""}${compactEst(l.fair_price)}</span>` : ""),
  },
  ...(OFFER.buy
    ? [
        {
          key: "gross_yield_pct",
          label: t("Yield"),
          title: t("Gross yield: estimated rent including utilities (rent model, from the rentals) × 12 / price; estimated rent below. Without utilities it is about one eighth lower"),
          cls: "c-yield",
          fmt: (l) =>
            `<span class="amt">${isNum(l.gross_yield_pct) ? nf1.format(l.gross_yield_pct) + "%" : "–"}</span>` +
            `<span class="sub">${t("rent")} ${l.est_rent_confidence === "low" ? "≈ " : ""}${chf(l.est_rent_month)}${t("/mo")}</span>`,
        },
      ]
    : []),
  { key: "score", label: t("Score"), title: t("Score 0–100 ({parts})", { parts: MODE_COMPONENTS.map((k) => WEIGHT_LABELS[k].toLowerCase()).join(", ") }), cls: "c-score", fmt: scoreRing },
  {
    key: "location",
    label: t("Place"),
    title: ot("placeTitle"),
    cls: "txt c-place",
    fmt: (l) => {
      const size = [
        isNum(l.rooms) ? t("{n} rm", { n: l.rooms }) : null,
        isNum(l.living_space_m2) ? `${chf(l.living_space_m2)} m²` : null,
        isNum(l.chf_per_m2) ? `${m2Rate(l.chf_per_m2)}/m²` : null,
      ].filter(Boolean);
      const tax = isNum(l.tax_delta_month) && Math.abs(l.tax_delta_month) >= 0.5
        ? `<span class="${signClass(l.tax_delta_month)}" title="${esc(taxTitle(l))}">${t("tax {v}/mo", { v: signed(l.tax_delta_month) })}</span>`
        : null;
      const listed = isNum(l.days_on_market) ? `<span title="${t("Days listed")}">${t("{n} d", { n: nf0.format(l.days_on_market) })}</span>${changeTag(l)}` : null;
      // shown only when the Yield column is hidden (phones, narrow list pane)
      const yld = OFFER.buy && isNum(l.gross_yield_pct) ? `<span class="yield-meta">${t("yield {v}%", { v: nf1.format(l.gross_yield_pct) })}</span>` : null;
      const bits = [size.join(" · ") || null, tax, listed, yld].filter(Boolean);
      return (
        `<span class="t">${esc(placeLabel(l))}</span><span class="s">${esc(l.title || l.street || "")}</span>` +
        `<span class="m">${bits.map((b) => `<span class="mi">${b}</span>`).join("")}${linksHtml(l)}</span>`
      );
    },
    tdTitle: (l) => `${placeLabel(l)} — ${l.title || ""}`,
  },
];

function buildHeader() {
  const tr = $("#thead-row");
  tr.textContent = "";
  for (const c of COLUMNS) {
    const th = document.createElement("th");
    th.scope = "col";
    if (c.cls) th.className = c.cls;
    if (!SORTS[c.key]) {
      th.innerHTML = c.sr ? `<span class="sr-only">${esc(c.label)}</span>` : `<button type="button" tabindex="-1" style="cursor:default">${esc(c.label)}</button>`;
    } else {
      th.innerHTML = `<button type="button" data-sort="${c.key}"${c.title ? ` title="${esc(c.title)}"` : ""}>${esc(c.label)}</button>`;
      if (state.sort.key === c.key) th.setAttribute("aria-sort", state.sort.dir === "asc" ? "ascending" : "descending");
    }
    tr.appendChild(th);
  }
}
function buildSortSelect() {
  $("#sort-select").innerHTML = Object.entries(SORTS)
    .map(([k, s]) => `<option value="${k}">${esc(s.label)}</option>`)
    .join("");
  $("#sort-select").value = state.sort.key;
}

function rowHtml(l) {
  const cls = [vClass(l), l.suspicious ? "suspicious" : "", l.key === state.activeKey ? "active" : ""].filter(Boolean).join(" ");
  return (
    `<tr data-key="${esc(l.key)}" class="${cls}">` +
    COLUMNS.map((c) => {
      const title = c.tdTitle ? c.tdTitle(l) : "";
      return `<td class="${c.cls || ""}"${title ? ` title="${esc(title)}"` : ""}>${c.fmt(l)}</td>`;
    }).join("") +
    "</tr>"
  );
}

function renderTable() {
  const f = readFilters();
  if (f.few_checks !== state.few) {
    state.few = f.few_checks;
    writeHash();
  }
  const bounds = f.in_view && map ? map.getBounds() : null;
  let list = state.listings.filter((l) => passes(l, f));
  updateMarkers(list);
  if (bounds) list = list.filter((l) => l._latlng && bounds.contains(l._latlng));
  renderFilterState(f, bounds);
  state.visible = sortList(list);
  const rows = state.visible.slice(0, state.cap);
  const tpl = document.createElement("template");
  tpl.innerHTML = rows.map(rowHtml).join("");
  const tbody = $("#tbody");
  tbody.textContent = "";
  tbody.appendChild(tpl.content);
  const more = $("#more");
  more.hidden = state.visible.length <= state.cap;
  more.textContent = t("Show more ({n} remaining)", { n: nf0.format(state.visible.length - state.cap) });
  $("#count").textContent = ot("count", { k: nf0.format(state.visible.length), n: nf0.format(state.listings.length) });
  $("#filter-done-n").textContent = nf0.format(state.visible.length);
  renderStats(state.visible);
}

/* ---------- header stats & top deals ---------- */
function renderStats(list) {
  const s = summarize(list);
  $("#st-count").textContent = nf0.format(s.count);
  $("#st-great").innerHTML = `${nf0.format(s.great)} <small>· ${t("{n} low+", { n: nf0.format(s.goodOrBetter) })}</small>`;
  $("#st-great").parentElement.title = t("Regular flats only: lease takeovers are not counted here");
  $("#st-few").innerHTML = `${nf0.format(s.greatFewChecks)} <small>${t("of {n} very low", { n: nf0.format(s.great) })}</small>`;
  $("#st-few").parentElement.title = ot("fewChecks", { n: FEW_CHECKS });
  $("#st-m2").textContent = isNum(s.medianChfM2) ? m2Rate(s.medianChfM2) : "–";
}

/* ---------- map ---------- */
let map = null;
let markerLayer = null;
let muniLayer = null;
let renderer = null;
let activeMarker = null;

function initMap() {
  if (typeof L === "undefined") {
    $("#map").innerHTML = `<p class="hint" style="padding:16px">${t("Map library failed to load.")}</p>`;
    return;
  }
  // phones: the preview map scrolls the page, the full-screen map drags
  ({ map, syncGestures: syncDrag } = osmMap("map", { preferCanvas: true, canDrag: () => !isPhone() || mapFull() }));
  // Popups never grow taller than the map: they scroll inside instead (style.css).
  // Room left: autoPan padding (2 × 20px) + popup tip + marker.
  const fitPopups = () => $("#map").style.setProperty("--popup-max-h", `${Math.max(200, map.getSize().y - 80)}px`);
  fitPopups();
  map.on("resize", fitPopups);
  map.createPane("munis").style.zIndex = 350;
  renderer = L.canvas({ padding: 0.5 });
  markerLayer = L.layerGroup().addTo(map);
  const pts = [];
  for (const l of state.listings) {
    if (!isNum(l.latitude) || !isNum(l.longitude)) continue;
    l._latlng = L.latLng(l.latitude, l.longitude);
    pts.push(l._latlng);
    const m = L.circleMarker(l._latlng, { renderer, radius: 6, weight: 1, color: "#ffffff", fillOpacity: 0.92 });
    m.bindTooltip(() => `${esc(badgeText(l))} · CHF ${chf(l.price)}`, { direction: "top", offset: [0, -6] });
    m.on("click", () => selectListing(l.key, { fromMap: true }));
    l._marker = m;
  }
  if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [20, 20], maxZoom: 15 });
  map.on("popupclose", (e) => {
    if (e.popup === activePopup && activeMarker) styleMarker(state.byKey.get(state.activeKey), false);
  });
  PHONE_MQ.addEventListener("change", () => {
    if (!isPhone() && mapFull()) setMapFull(false);
  });
  let timer = null;
  map.on("moveend", () => {
    if (!$("#filters").elements.in_view.checked) return;
    clearTimeout(timer);
    timer = setTimeout(renderTable, 100);
  });
  renderLegend();
}

function markerRadius(l) {
  const s = (isScorable(l) && likelySaving(l)) || 0;
  // 5px .. 10px at a saving >= OFFER.markerSavingMax
  return 5 + Math.max(0, Math.min(5, (s / OFFER.markerSavingMax) * 5));
}
function styleMarker(l, active) {
  if (!l._marker) return;
  const fill = MARKER[l.verdict || "none"];
  const r = markerRadius(l);
  l._marker.setStyle({
    fillColor: fill,
    color: active ? "#1d4ed8" : "rgba(255,255,255,.95)",
    weight: active ? 3.5 : 1.2,
    radius: active ? r + 4 : r,
  });
  if (active) l._marker.bringToFront();
}

function updateMarkers(filtered) {
  if (!markerLayer) return;
  const show = new Set(filtered.map((l) => l.key));
  for (const l of state.listings) {
    if (!l._marker) continue;
    styleMarker(l, l.key === state.activeKey);
    const has = markerLayer.hasLayer(l._marker);
    if (show.has(l.key) && !has) markerLayer.addLayer(l._marker);
    else if (!show.has(l.key) && has) markerLayer.removeLayer(l._marker);
  }
  // draw the best deals on top
  filtered
    .filter((l) => l._marker && !l.suspicious && (l.verdict === "great" || l.verdict === "good"))
    .sort((a, b) => (likelySaving(a) ?? 0) - (likelySaving(b) ?? 0))
    .forEach((l) => l._marker.bringToFront());
  const active = state.activeKey && state.byKey.get(state.activeKey);
  if (active && active._marker && show.has(active.key)) active._marker.bringToFront();
}

function renderLegend() {
  const range = {
    great: t("below the range 8 in 10 flats like it ask"),
    good: t("in that range, below its middle half"),
    fair: t("in the middle half of what flats like it ask"),
    pricey: t("above the middle half, in the range 8 in 10 ask"),
    over: t("above the range 8 in 10 flats like it ask"),
  };
  // Compact: ranges and notes are tooltips, not text.
  const legend = $("#legend");
  legend.title = ot("legend");
  legend.innerHTML =
    `<ul>` +
    VERDICTS.map((v) => `<li title="${tc("verdict", v.label)}: ${range[v.id]}"><span class="dot" style="background:${MARKER[v.id]}"></span>${tc("verdict", v.short)}</li>`).join("") +
    `<li title="${t("No verdict: not a regular flat, no estimate, or flagged as suspicious")}"><span class="dot" style="background:${MARKER.none}"></span>${t("n/a")}</li></ul>`;
}

const TAX_LO = [219, 234, 254];
const TAX_HI = [30, 64, 175];
function taxColor(f) {
  const c = TAX_LO.map((x, k) => Math.round(x + (TAX_HI[k] - x) * Math.max(0, Math.min(1, f))));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
function muniTooltip(feature) {
  const p = feature.properties || {};
  const row = state.calc ? state.calc.municipalities.get(Number(p.bfs)) : taxMuniIndex().get(Number(p.bfs));
  let s = `<strong>${esc(p.name || row?.name || p.bfs)}</strong>`;
  if (row) {
    s += ` — ${t("tax multiplier {p}%", { p: nf0.format(multiplierPct(row.multiplier)) })}`;
    if (state.calc) {
      const d = state.calc.delta(p.bfs);
      s += `<br>${t("Your tax Δ/month vs reference:")} ${isNum(d) ? signed(d) + " CHF" : "–"}`;
      if (OFFER.buy) s += `<br>${premiumLabel(state.breakeven)}: ${premiumHtml(d, state.breakeven)}`;
    }
  }
  return s;
}
function taxMuniIndex() {
  const c = state.data.tax?.cantons?.[state.profile.canton || "TI"];
  return new Map(((c && c.municipalities) || []).map((r) => [Number(r.bfs), r]));
}
async function loadMunicipalities() {
  if (!map) return;
  let gj;
  try {
    const r = await fetch("municipalities.geojson");
    if (!r.ok) return;
    gj = await r.json();
  } catch {
    return;
  }
  const idx = taxMuniIndex();
  const mults = [...idx.values()].map((r) => Number(r.multiplier)).filter(isNum);
  const lo = Math.min(...mults);
  const hi = Math.max(...mults);
  muniLayer = L.geoJSON(gj, {
    pane: "munis",
    style: (f) => {
      const row = idx.get(Number(f.properties?.bfs));
      const shade = row && hi > lo ? (Number(row.multiplier) - lo) / (hi - lo) : 0.5;
      return { color: "#64748b", weight: 0.7, fillColor: row ? taxColor(shade) : "#9aa0a6", fillOpacity: row ? 0.2 : 0.05 };
    },
    onEachFeature: (f, layer) => layer.bindTooltip(() => muniTooltip(f), { sticky: true }),
  });
  if ($("#filters").elements.show_munis.checked) muniLayer.addTo(map);
}

/** Card of a listing on the map: what is needed to decide whether to open its own page. */
function popupHtml(l) {
  const scored = isScorable(l) && isNum(l.fair_price);
  const saving = savingText(l);
  const address = [placeLabel(l), l.street].filter(Boolean).join(" · ");
  const figures = [
    [t("Rooms"), isNum(l.rooms) ? l.rooms : null],
    ["m²", isNum(l.living_space_m2) ? chf(l.living_space_m2) : null],
    ["CHF/m²", isNum(l.chf_per_m2) ? m2Rate(l.chf_per_m2) : null],
    OFFER.buy
      ? [t("Yield"), isNum(l.gross_yield_pct) ? `${nf1.format(l.gross_yield_pct)}%` : null]
      : [t("Days listed"), isNum(l.days_on_market) ? nf0.format(l.days_on_market) : null],
  ].filter(([, v]) => v != null);
  return (
    `<div class="popup" data-key="${esc(l.key)}">` +
    photo(l) +
    `<div class="pb">` +
    `<div class="row">${badgesHtml(l)}</div>` +
    `<h3 title="${esc(listingTitle(l))}">${esc(listingTitle(l))}</h3>` +
    `<p class="addr" title="${esc(address)}">${esc(address)}</p>` +
    `<div class="money"><div>` +
    `<p class="price">CHF ${chf(l.price)}<small>${PER}</small>${scored ? `<small> · ${t("fair")} ${lowConf(l) ? "≈ " : ""}${compactEst(l.fair_price)}</small>` : ""}</p>` +
    (scored ? `<p class="save ${vClass(l)}-t" title="${esc(savingTitle(l))}">${saving.amt} ${saving.sub}</p>` : "") +
    `</div>${scored ? scoreRing(l) : ""}</div>` +
    `<dl class="figures">${figures.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>` +
    trustLine(l) +
    linksHtml(l) +
    `</div></div>`
  );
}

/* ---------- listing details: map popup (desktop) or bottom sheet (phone) ---------- */
let activePopup = null;
let sheetReturnFocus = null;
const sheetOpen = () => !$("#sheet").hidden;
function showDetail(l) {
  if (isPhone()) return openSheet(l);
  closeSheet();
  if (!map || !l._latlng) return;
  activePopup = L.popup({ maxWidth: 280, minWidth: 280, autoPanPadding: [20, 20], offset: [0, -4] })
    .setLatLng(l._latlng)
    .setContent(popupHtml(l))
    .openOn(map);
}
function openSheet(l) {
  if (map) map.closePopup();
  const body = $("#sheet-body");
  body.innerHTML = popupHtml(l);
  body.scrollTop = 0;
  if (!sheetOpen()) sheetReturnFocus = document.activeElement;
  $("#sheet").hidden = false;
  $("#sheet-backdrop").hidden = false;
  document.body.classList.add("sheet-open");
  $("#sheet").focus({ preventScroll: true });
}
function closeSheet() {
  if (!sheetOpen()) return;
  $("#sheet").hidden = true;
  $("#sheet-backdrop").hidden = true;
  document.body.classList.remove("sheet-open");
  const l = state.byKey.get(state.activeKey);
  if (l) styleMarker(l, false);
  sheetReturnFocus?.focus?.({ preventScroll: true });
  sheetReturnFocus = null;
}

/* ---------- phone map: one finger scrolls the page; "Full map" pans ---------- */
// The preview map never traps the page scroll (one finger scrolls, pinch still zooms);
// the full-screen map drags normally. Desktop: always draggable.
const mapFull = () => $(".map-pane").classList.contains("full");
let syncDrag = () => {}; // from osmMap in initMap
function setMapFull(on) {
  $(".map-pane").classList.toggle("full", on);
  document.body.classList.toggle("map-full", on);
  const b = $("#map-full");
  b.setAttribute("aria-pressed", String(on));
  b.textContent = t(on ? "Close map" : "Full map");
  syncDrag();
  if (map) map.invalidateSize();
}

/* ---------- selection ---------- */
/** Map centre that puts `latlng` low enough for the whole popup to fit above it. */
function centerForPopup(latlng, zoom) {
  const half = map.getSize().y / 2;
  const down = Math.max(0, Math.min(450 - half, half - 30)); // 450: popup with a second row of links, plus margins
  return map.unproject(map.project(latlng, zoom).subtract([0, down]), zoom);
}
function selectListing(key, { fromMap = false } = {}) {
  const prev = state.activeKey ? state.byKey.get(state.activeKey) : null;
  if (prev) styleMarker(prev, false);
  state.activeKey = key;
  const l = state.byKey.get(key);
  if (!l) return;
  styleMarker(l, true);
  activeMarker = l._marker || null;
  document.querySelectorAll("#tbody tr.active").forEach((el) => el.classList.remove("active"));
  if (fromMap) {
    showDetail(l);
    const idx = state.visible.indexOf(l);
    if (idx >= state.cap) {
      state.cap = Math.ceil((idx + 1) / capStep()) * capStep();
      renderTable();
    }
    const tr = document.querySelector(`#tbody tr[data-key="${CSS.escape(key)}"]`);
    if (tr) {
      tr.classList.add("active");
      if (!isPhone()) tr.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  } else {
    const tr = document.querySelector(`#tbody tr[data-key="${CSS.escape(key)}"]`);
    if (tr) tr.classList.add("active");
    if (map && l._marker && !markerLayer.hasLayer(l._marker)) markerLayer.addLayer(l._marker);
    if (isPhone()) {
      // the sheet covers the map: centre the marker behind it without animation
      showDetail(l);
      if (map && l._latlng) map.setView(l._latlng, Math.max(map.getZoom(), 15), { animate: false });
    } else if (map && l._marker) {
      map.once("moveend", () => showDetail(l));
      const zoom = Math.max(map.getZoom(), 15);
      map.flyTo(centerForPopup(l._latlng, zoom), zoom, { duration: 0.6 });
    }
  }
}

/* ---------- settings UI ---------- */
function fillSettingsForm() {
  const f = $("#settings").elements;
  f.filing.value = state.profile.filing;
  f.taxable_income.value = state.profile.taxable_income;
  f.taxable_wealth.value = state.profile.taxable_wealth;
  f.reference_bfs.value = String(state.profile.reference_bfs);
  f.be_years.value = state.breakeven.years;
  f.be_rate.value = +(state.breakeven.rate * 100).toFixed(2);
  f.be_resale.value = Math.round(state.breakeven.resale * 100);
  for (const k of COMPONENTS) {
    f["w_" + k].value = state.weights[k] ?? 0;
    f["w_" + k].nextElementSibling.textContent = Number(state.weights[k] ?? 0).toFixed(2);
  }
}
function buildReferenceSelect() {
  const sel = $("#settings").elements.reference_bfs;
  const opts = new Map();
  for (const r of taxMuniIndex().values()) opts.set(Number(r.bfs), r.name);
  if (!opts.size) for (const l of state.listings) if (l.municipality_bfs != null) opts.set(Number(l.municipality_bfs), l.municipality || String(l.municipality_bfs));
  if (!opts.has(Number(state.profile.reference_bfs))) opts.set(Number(state.profile.reference_bfs), `BFS ${state.profile.reference_bfs}`);
  sel.innerHTML = [...opts.entries()]
    .sort((a, b) => String(a[1]).localeCompare(String(b[1])))
    .map(([bfs, name]) => `<option value="${bfs}">${esc(name)}</option>`)
    .join("");
}
function onSettingsChange() {
  const f = $("#settings").elements;
  state.profile = {
    ...state.profile,
    filing: f.filing.value,
    taxable_income: Math.max(0, Number(f.taxable_income.value) || 0),
    taxable_wealth: Math.max(0, Number(f.taxable_wealth.value) || 0),
    reference_bfs: Number(f.reference_bfs.value),
  };
  const num = (el, lo, hi, scale, fallback) => {
    const v = Number(el.value);
    return el.value !== "" && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) / scale : fallback;
  };
  state.breakeven = {
    ...state.breakeven,
    years: num(f.be_years, 1, 50, 1, state.breakeven.years),
    rate: num(f.be_rate, 0, 20, 100, state.breakeven.rate),
    resale: num(f.be_resale, 0, 100, 100, state.breakeven.resale),
  };
  for (const k of MODE_COMPONENTS) {
    state.weights[k] = Number(f["w_" + k].value);
    f["w_" + k].nextElementSibling.textContent = state.weights[k].toFixed(2);
  }
  saveStored();
  writeHash();
  rescore();
  renderTable();
}

function buildMuniFilter() {
  const counts = new Map();
  for (const l of state.listings) counts.set(muniName(l), (counts.get(muniName(l)) || 0) + 1);
  const names = [...counts.keys()].sort((a, b) => a.localeCompare(b));
  state.muniNames = names;
  $("#muni-list").innerHTML = names
    .map((n) => `<label data-name="${esc(n.toLowerCase())}"><input type="checkbox" value="${esc(n)}" checked><span class="nm">${esc(n)}</span><span class="n">${counts.get(n)}</span></label>`)
    .join("");
}

function buildPortalFilter() {
  const counts = new Map();
  for (const l of state.listings) for (const p of new Set(sourcesOf(l).map((s) => portalName(s.portal)))) counts.set(p, (counts.get(p) || 0) + 1);
  const box = $("#portal-filter");
  if (!box) return;
  box.hidden = counts.size < 2;
  $("#portal-list").innerHTML = [...counts.keys()]
    .sort()
    .map((p) => `<label class="pill"><input type="checkbox" value="${esc(p)}" checked><span>${esc(p)} <i>${counts.get(p)}</i></span></label>`)
    .join("");
}

function renderMeta() {
  const d = state.data;
  const susp = state.listings.filter((l) => l.suspicious).length;
  const portals = new Set(state.listings.flatMap((l) => sourcesOf(l).map((s) => portalName(s.portal))));
  const multi = state.listings.filter((l) => new Set(sourcesOf(l).map((s) => portalName(s.portal))).size > 1).length;
  $("#meta").textContent =
    `${t("Updated {date}", { date: fmtDateTime(d.generated_at) })} · ${nf0.format(state.listings.length)} ${ot("noun")}` +
    (portals.size ? ` ${t(portals.size > 1 ? "from {n} portals" : "from {n} portal", { n: portals.size })}` : "") +
    (multi ? ` (${t("{n} on several", { n: nf0.format(multi) })})` : "") +
    (susp ? ` · ${t("{n} flagged", { n: susp })}` : "") +
    qualityNote(d.stats && d.stats.quality);
  $("#meta").title = $("#meta").textContent; // phones show one truncated line
}
// Data-quality note: prices corrected because homegate served manipulated values.
function qualityNote(q) {
  if (!q) return "";
  const fixed = (q.corrected_flatfox || 0) + (q.corrected_history || 0);
  const parts = [];
  if (fixed)
    parts.push(
      t(fixed > 1 ? "{n} homegate prices corrected" : "{n} homegate price corrected", { n: nf0.format(fixed) }) +
        (q.corrected_flatfox ? ` ${t("using flatfox")}` : ""),
    );
  if (q.data_suspect) parts.push(t("{n} with data that may be wrong", { n: nf0.format(q.data_suspect) }));
  return parts.length ? ` · ${parts.join(" · ")}` : "";
}

/* ---------- wiring ---------- */
function debounce(fn, ms) {
  let timer;
  return (...a) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...a), ms);
  };
}

function wire() {
  const refilter = debounce(() => {
    state.cap = capStep();
    renderTable();
  }, 150);
  $("#filters").addEventListener("input", (e) => {
    if (e.target.id === "sort-select") return;
    if (e.target.id === "muni-q") {
      const q = e.target.value.trim().toLowerCase();
      for (const lab of document.querySelectorAll("#muni-list label")) lab.hidden = !!q && !lab.dataset.name.includes(q);
      return;
    }
    if (e.target.name === "show_munis") {
      if (muniLayer) e.target.checked ? muniLayer.addTo(map) : muniLayer.remove();
      return;
    }
    if (e.target.closest("#muni-list")) {
      e.target.checked ? state.excludedMunis.delete(e.target.value) : state.excludedMunis.add(e.target.value);
    }
    if (e.target.closest("#portal-list")) {
      e.target.checked ? state.excludedPortals.delete(e.target.value) : state.excludedPortals.add(e.target.value);
    }
    refilter();
  });
  $("#filters").addEventListener("submit", (e) => e.preventDefault());
  $("#sort-select").addEventListener("change", (e) => setSort(e.target.value));
  // All / None / Invert act on the municipalities the search box shows
  const munis = (keep) => {
    setMunis(keep, true);
    refilter();
  };
  $("#munis-all").addEventListener("click", () => munis(() => true));
  $("#munis-none").addEventListener("click", () => munis(() => false));
  $("#munis-invert").addEventListener("click", () => munis((_, on) => !on));
  $("#sort-dir").addEventListener("click", () => setSort(state.sort.key, true));
  $("#filter-btn").addEventListener("click", () => setFilterPanel($("#filter-panel").hidden));
  $("#filter-done").addEventListener("click", () => {
    setFilterPanel(false);
    $("#filter-btn").focus({ preventScroll: true });
    $(".table-head").scrollIntoView({ block: "start", behavior: "smooth" });
  });
  $("#clear-filters").addEventListener("click", () => clearFilter("*"));
  $("#active-chips").addEventListener("click", (e) => {
    const b = e.target.closest("[data-clear]");
    if (b) clearFilter(b.dataset.clear);
  });

  $("#settings").addEventListener("input", debounce(onSettingsChange, 120));
  $("#settings").addEventListener("submit", (e) => e.preventDefault());
  $("#reset-settings").addEventListener("click", () => {
    state.profile = { ...state.defaults.tax_profile };
    state.weights = { ...state.defaults.weights };
    state.breakeven = { ...state.defaults.breakeven };
    fillSettingsForm();
    onSettingsChange();
  });
  $("#share").addEventListener("click", async (e) => {
    writeHash();
    try {
      await navigator.clipboard.writeText(window.location.href);
      e.target.textContent = t("Link copied");
    } catch {
      e.target.textContent = t("Copy from address bar");
    }
    setTimeout(() => (e.target.textContent = t("Copy share link")), 2000);
  });

  $("#thead-row").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-sort]");
    if (b) setSort(b.dataset.sort, true);
  });
  $("#tbody").addEventListener("click", (e) => {
    if (e.target.closest("a")) return;
    const tr = e.target.closest("tr[data-key]");
    if (tr) selectListing(tr.dataset.key);
  });
  $("#more").addEventListener("click", () => {
    state.cap += capStep();
    renderTable();
  });
  $("#sheet-close").addEventListener("click", closeSheet);
  $("#sheet-backdrop").addEventListener("click", closeSheet);
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (sheetOpen()) closeSheet();
    else if (!$("#filter-panel").hidden && $("#filter-panel").contains(document.activeElement) && document.activeElement.type !== "search") {
      setFilterPanel(false);
      $("#filter-btn").focus();
    }
    else if (mapFull()) setMapFull(false);
  });
  $("#map-full").addEventListener("click", () => setMapFull(!mapFull()));
  PHONE_MQ.addEventListener("change", () => {
    if (!isPhone()) closeSheet();
  });
}

const DEFAULTS = {
  tax_profile: { canton: "TI", filing: "single", taxable_income: 120000, taxable_wealth: 200000, reference_bfs: 5192 },
  weights: OFFER.defaultWeights,
  breakeven: BREAKEVEN_DEFAULTS,
};

// Offer-type labels in the static HTML.
function applyModeText() {
  document.body.classList.toggle("buy", OFFER.buy);
  if (OFFER.text.title) document.title = ot("title");
  for (const el of document.querySelectorAll(".t-price")) el.textContent = PRICE;
  for (const name of ["price_min", "price_max"]) $("#filters").elements[name].step = String(OFFER.priceStep);
  for (const el of document.querySelectorAll(".t-per")) el.textContent = PER;
  $("#deal-note").textContent = ot("dealNote");
  updateModeLinks();
}

async function main() {
  initPage();
  applyModeText();
  let data;
  try {
    const r = await fetch(OFFER.dataFile, { cache: "no-cache" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    data = await r.json();
  } catch (err) {
    $("#meta").textContent = t("Could not load {file} ({error}).", { file: OFFER.dataFile, error: err.message });
    if (!OFFER.buy) {
      // A build with flats for sale only has no data.json.
      const other = await fetch(OFFERS.buy.dataFile, { method: "HEAD" }).catch(() => null);
      if (other && other.ok) window.location.replace(offerHref("buy", window.location.hash.slice(1)));
    }
    return;
  }
  state.data = data;
  data.tax = data.tax || {};
  state.defaults = {
    tax_profile: { ...DEFAULTS.tax_profile, ...(data.defaults?.tax_profile || {}) },
    weights: { ...DEFAULTS.weights, ...(data.defaults?.weights || {}) },
    breakeven: { ...DEFAULTS.breakeven, ...(data.defaults?.breakeven || {}) },
  };
  state.listings = (data.listings || []).filter((l) => l && l.key != null);
  for (const l of state.listings) {
    l.key = String(l.key);
    l._tdm0 = l.tax_delta_month ?? null;
    l._search = `${l.title || ""} ${l.street || ""} ${l.locality || ""}`.toLowerCase();
    state.byKey.set(l.key, l);
  }
  const stored = loadStored() || {};
  const fromHash = parseHash();
  state.profile = { ...state.defaults.tax_profile, ...(stored.profile || {}), ...(fromHash.profile || {}) };
  state.weights = { ...state.defaults.weights, ...(stored.weights || {}), ...(fromHash.weights || {}) };
  state.breakeven = { ...state.defaults.breakeven, ...(stored.breakeven || {}), ...(fromHash.breakeven || {}) };

  state.few = fromHash.few;
  $("#filters").elements.few_checks.checked = state.few;

  state.cap = capStep();
  renderMeta();
  updateModeLinks();
  buildReferenceSelect();
  fillSettingsForm();
  buildMuniFilter();
  buildPortalFilter();
  buildSortSelect();
  syncSortDir();
  buildHeader();
  rescore();
  initMap();
  renderTable();
  wire();
  loadMunicipalities();
}

main();
