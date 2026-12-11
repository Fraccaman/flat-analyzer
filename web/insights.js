// Market overview (insights.html): the rent and buy data summed up side by side.
// The figures come from insights-stats.js (pure); this file draws them as HTML
// and wires the page (header, tooltip, loading).

import { OFFERS, offerHref } from "./offers.js";
import { VERDICTS } from "./deal.js";
import { initThemeButton } from "./theme.js";
import { $, isNum, nf0, nf1, esc, loadJson } from "./ui.js";
import {
  MIN_AREA_N,
  PREMIUMS,
  share,
  yearsOfRent,
  summarize,
  rentVsBuy,
  areaPrices,
  databaseFlow,
  databasePortals,
  premiums,
  premiumLabel,
  taxByMunicipality,
} from "./insights-stats.js";

/* ---------- formatting ---------- */
const pct0 = (v) => (isNum(v) ? `${nf0.format(v)}%` : "–");
const pct1 = (v) => (isNum(v) ? `${nf1.format(v)}%` : "–");
const sign = (v) => (v > 0 ? "+" : v < 0 ? "−" : "");
const signedPct = (v) => (isNum(v) ? `${sign(v)}${nf0.format(Math.abs(v))}%` : "–");
const signedChf = (v) => (isNum(v) ? `${sign(v)}CHF ${nf0.format(Math.abs(v))}` : "–");
/** Price to the precision the model can tell apart: CHF 10 for rents, CHF 1'000 for sales. */
const priceText = (v, offer) => {
  const step = OFFERS[offer].buy ? 1000 : 10;
  return isNum(v) ? `CHF ${nf0.format(Math.round(v / step) * step)}` : "–";
};
/** Short price for big headline numbers: CHF 1.2 M. */
const shortPrice = (v, offer) =>
  OFFERS[offer].buy && isNum(v) && v >= 1e6 ? `CHF ${nf1.format(v / 1e6).replace(/0$/, "")} M` : priceText(v, offer);
const m2Text = (v, offer) => (isNum(v) ? (OFFERS[offer].buy ? nf0 : nf1).format(v) : "–");
const titleOf = (offer) => (OFFERS[offer].buy ? "Buy" : "Rent");
const wordOf = (offer) => titleOf(offer).toLowerCase();

/* ---------- building blocks (HTML strings) ---------- */
const join = (xs) => xs.join("");
/** ` data-tip="…"` attribute for the shared tooltip. */
const tipAttr = (text) => ` data-tip="${esc(text)}"`;
const hint = (text) => `<p class="hint">${text}</p>`;
const TOO_FEW = hint("Too few listings.");

/** Bar filling `frac` (0..1) of its track. */
const bar = (frac, cls = "") =>
  `<span class="ins-bar-track"><span class="ins-bar ${cls}" style="width:${Math.max(0, frac) * 100}%"></span></span>`;

/** Bar from a centre line: left for negative `v`, right for positive, scaled by `maxAbs`. */
function divBar(v, maxAbs, { neg = "", pos = "" } = {}) {
  const w = isNum(v) && maxAbs > 0 ? (Math.abs(v) / maxAbs) * 100 : 0;
  const half = (on, cls) => `<span class="ins-div-half">${on ? `<span class="ins-bar ${cls}" style="width:${w}%"></span>` : ""}</span>`;
  return `<span class="ins-div">${half(v < 0, `ins-bar-neg ${neg}`)}${half(v > 0, pos)}</span>`;
}

const tile = (label, value, sub = "", cls = "") =>
  `<div class="ins-tile ${cls}"><dt>${esc(label)}</dt><dd>${value}${sub ? ` <small>${esc(sub)}</small>` : ""}</dd></div>`;

/** Card with an h2 title; `aside` is HTML shown next to the title (a hint or a link). */
const section = (id, title, aside, body, cls = "") =>
  `<section class="ins-card ${cls}" aria-labelledby="ins-${id}-h">
    <div class="section-h"><h2 id="ins-${id}-h">${esc(title)}</h2>${aside}</div>
    ${body}
  </section>`;
const asideHint = (text) => `<span class="hint">${esc(text)}</span>`;

/** Header cell; `cls` "num" right-aligns, an empty `label` becomes a screen-reader-only one. */
const th = (label, { cls = "", span = 1, sr = "" } = {}) =>
  `<th scope="col"${cls ? ` class="${cls}"` : ""}${span > 1 ? ` colspan="${span}"` : ""}>${label ? esc(label) : `<span class="sr-only">${esc(sr)}</span>`}</th>`;

/** Scrollable table: `head` and `rows` are arrays of HTML strings (cells / <tr>s). */
const table = ({ cls = "", caption, head, rows }) =>
  `<div class="ins-table-wrap"><table class="ins-table ${cls}">
    <caption class="sr-only">${esc(caption)}</caption>
    <thead><tr>${join(head)}</tr></thead>
    <tbody>${join(rows)}</tbody>
  </table></div>`;

/* ---------- headline band ---------- */
function renderBanner(s) {
  const items = [];
  if (s.rent) items.push([nf0.format(s.rent.n), "rentals tracked"], [priceText(s.rent.price, "rent"), "median rent a month"]);
  if (s.buy) items.push([nf0.format(s.buy.n), "flats for sale"], [shortPrice(s.buy.price, "buy"), "median asking price"]);
  const years = s.rent && s.buy ? yearsOfRent(s.rent.m2price, s.buy.m2price) : null;
  if (isNum(years)) items.push([nf0.format(years), "years of rent buy a flat"]);
  return `<dl class="ins-banner">${join(items.map(([v, l]) => `<div><dd>${v}</dd><dt>${esc(l)}</dt></div>`))}</dl>`;
}

/* ---------- per offer column ---------- */
function renderKpis(s, offer) {
  const o = OFFERS[offer];
  return `<dl class="ins-tiles">
    ${tile("Listings", nf0.format(s.n))}
    ${tile(o.buy ? "Median price" : "Median rent", priceText(s.price, offer), o.per)}
    ${tile("Median CHF/m²", m2Text(s.m2price, offer), o.per)}
    ${tile("Median size", isNum(s.size) ? nf0.format(s.size) : "–", "m²")}
    ${tile("Good or great deals", pct0(s.goodShare), "", "ins-tile-great")}
    ${o.buy && isNum(s.yieldPct) ? tile("Median gross yield", pct1(s.yieldPct)) : ""}
  </dl>`;
}

function renderVerdicts(s) {
  if (!s.judged) return hint("No verdicts in this data.");
  const pctOf = (v) => share(s.verdicts[v.id], s.judged);
  const segs = VERDICTS.filter((v) => s.verdicts[v.id]).map(
    (v) =>
      `<span class="ins-seg v-${v.id}" style="flex-grow:${pctOf(v)}"${tipAttr(`${v.label}: ${nf0.format(s.verdicts[v.id])} listings (${pct1(pctOf(v))})`)}></span>`,
  );
  const legend = VERDICTS.map((v) => `<li><span class="ins-key v-${v.id}" aria-hidden="true"></span>${esc(v.short)} <b>${pct0(pctOf(v))}</b></li>`);
  return `<div class="ins-stack" role="img" aria-label="Deal verdicts">${join(segs)}</div><ul class="ins-legend">${join(legend)}</ul>`;
}

function renderRooms(s, offer) {
  const rows = s.rooms.filter((r) => isNum(r.price));
  if (!rows.length) return TOO_FEW;
  const max = Math.max(...rows.map((r) => r.price));
  const items = rows.map((r) => {
    const value = priceText(r.price, offer);
    const size = isNum(r.size) ? ` · median ${nf0.format(r.size)} m²` : "";
    return `<li${tipAttr(`${r.label}: median ${value}${OFFERS[offer].per} · ${nf0.format(r.n)} listings${size}`)}>
      <span class="ins-bar-label">${esc(r.label)}</span>${bar(r.price / max)}<span class="ins-bar-val">${value}</span><span class="ins-bar-n">${nf0.format(r.n)}</span></li>`;
  });
  return `<ul class="ins-bars ins-bars-n">${join(items)}</ul>`;
}

/** CHF/m² histogram with the interquartile range shaded and the median marked. */
function renderHistogram(s, offer) {
  const h = s.m2hist;
  if (!h) return TOO_FEW;
  const max = Math.max(...h.counts);
  const per = OFFERS[offer].per;
  const m2 = (v) => m2Text(v, offer);
  const pos = (v) => `${((v - h.lo) / (h.hi - h.lo)) * 100}%`;
  const cols = h.counts.map((c, i) => {
    const from = h.lo + i * h.step;
    return `<span class="ins-hcol"${tipAttr(`CHF ${m2(from)}–${m2(from + h.step)}/m²${per}: ${nf0.format(c)} listings`)}><span class="ins-hbar" style="height:${(c / max) * 100}%"></span></span>`;
  });
  const label = `Distribution of CHF per m²: median ${m2(h.median)}, half of listings between ${m2(h.q1)} and ${m2(h.q3)}`;
  return `<div class="ins-hist" role="img" aria-label="${esc(label)}">
      <span class="ins-iqr" style="left:${pos(h.q1)};width:calc(${pos(h.q3)} - ${pos(h.q1)})"></span>
      ${join(cols)}
      <span class="ins-median" style="left:${pos(h.median)}"><span>median ${m2(h.median)}</span></span>
    </div>
    <div class="ins-hist-axis"><span>${m2(h.lo)}</span><span>CHF/m²${per}</span><span>${m2(h.hi)}</span></div>
    ${hint(`Shaded: the middle half of listings, ${m2(h.q1)}–${m2(h.q3)}.`)}`;
}

function renderColumn(offer, s) {
  const o = OFFERS[offer];
  const link = `<a class="hint" href="${offerHref(offer)}">See the ${esc(o.noun)} →</a>`;
  return section(
    offer,
    titleOf(offer),
    link,
    `${renderKpis(s, offer)}
    <h3>How listings price against the model</h3>
    ${renderVerdicts(s)}
    <h3>Median ${o.buy ? "price" : "rent"} by size <span class="ins-h3-n">listings</span></h3>
    ${renderRooms(s, offer)}
    <h3>Price per m²</h3>
    ${renderHistogram(s, offer)}`,
    "ins-col",
  );
}

/* ---------- rent vs buy ---------- */
function renderHero(rent, buy) {
  const years = yearsOfRent(rent.m2price, buy.m2price);
  if (!isNum(years)) return "";
  return `<div class="ins-hero">
    <div><span class="ins-hero-num">${nf0.format(years)}</span><span class="ins-hero-unit">years of rent</span></div>
    <p>is what a flat costs to buy, at the median: CHF ${nf0.format(buy.m2price)}/m² for sale against CHF ${nf1.format(rent.m2price)}/m² a month to rent.
    That is a gross rental yield of about <b>${pct1(100 / years)}</b>, before costs, taxes and vacancy.</p>
  </div>`;
}

function renderAreaTable(rows) {
  if (!rows.length) return "";
  const max = Math.max(...rows.map((r) => r.years));
  return (
    table({
      caption: "Years of rent to buy, by quarter",
      head: [
        th("Quarter"),
        th("Years of rent", { cls: "num" }),
        th("", { sr: "bar" }),
        th("Gross yield", { cls: "num" }),
        th("Rent CHF/m²/mo", { cls: "num ins-sec" }),
        th("Sale CHF/m²", { cls: "num ins-sec" }),
      ],
      rows: rows.map(
        (r) => `<tr${tipAttr(`${r.area}: ${nf1.format(r.years)} years of rent · yield ${pct1(r.yieldPct)} · ${r.rent.n} rentals, ${r.buy.n} sales`)}>
        <th scope="row">${esc(r.area)}</th>
        <td class="num"><b>${nf1.format(r.years)}</b></td>
        <td class="ins-cell-bar">${bar(r.years / max)}</td>
        <td class="num">${pct1(r.yieldPct)}</td>
        <td class="num ins-sec">${nf1.format(r.rent.m2price)}</td>
        <td class="num ins-sec">${nf0.format(r.buy.m2price)}</td>
      </tr>`,
      ),
    }) +
    hint(`Medians per quarter with at least ${MIN_AREA_N} rentals and ${MIN_AREA_N} sales. Fewer years of rent = cheaper to buy relative to renting.`)
  );
}

const renderRentVsBuy = (rent, buy) =>
  section("rvb", "Rent or buy?", asideHint("price-to-rent by quarter"), renderHero(rent, buy) + renderAreaTable(rentVsBuy(rent, buy)), "ins-rvb");

/* ---------- prices by area ---------- */
function renderAreaPrices(s) {
  const rows = areaPrices(s);
  if (!rows.length) return "";
  const offers = ["rent", "buy"].filter((o) => s[o]);
  const cells = (r, o) => {
    const x = r[o];
    return x
      ? `<td class="num ins-sec">${nf0.format(x.n)}</td><td class="num"><b>${shortPrice(x.price, o)}</b></td><td class="num">${m2Text(x.m2price, o)}</td>`
      : `<td class="num ins-sec">–</td><td class="num ins-sec" colspan="2">too few</td>`;
  };
  const tip = (r) =>
    `${r.area}: ` +
    offers
      .filter((o) => r[o])
      .map((o) => `${wordOf(o)} ${nf0.format(r[o].n)} listings, median ${priceText(r[o].price, o)}${OFFERS[o].per}, CHF ${m2Text(r[o].m2price, o)}/m²${OFFERS[o].per}`)
      .join(" · ");
  return section(
    "areas",
    "Prices by area",
    asideHint("median of the listings now online"),
    table({
      cls: "ins-areas",
      caption: "Listings and median prices by quarter or municipality",
      head: [
        th("Area"),
        ...offers.flatMap((o) => [
          th(OFFERS[o].buy ? "Sales" : "Rentals", { cls: "num ins-sec" }),
          th(OFFERS[o].buy ? "Price" : "Rent / mo", { cls: "num" }),
          th(`CHF/m²${OFFERS[o].per}`, { cls: "num" }),
        ]),
      ],
      rows: rows.map((r) => `<tr${tipAttr(tip(r))}><th scope="row">${esc(r.area)}</th>${join(offers.map((o) => cells(r, o)))}</tr>`),
    }) + hint(`Quarters of Lugano and nearby municipalities with at least ${MIN_AREA_N} listings of a kind. Tax by municipality is below.`),
  );
}

/* ---------- what adds value ---------- */
/** `cards`: offer id -> estimator card, for the offer types that have one. */
function renderPremiums(cards) {
  const offers = Object.keys(cards);
  const prem = Object.fromEntries(offers.map((o) => [o, premiums(cards[o]) || {}]));
  const value = (o, p) => prem[o][p.id];
  const rows = PREMIUMS.filter((p) => offers.some((o) => isNum(value(o, p))));
  if (!rows.length) return "";
  const first = offers[0];
  rows.sort((a, b) => (value(first, b) ?? -Infinity) - (value(first, a) ?? -Infinity));
  const maxAbs = Math.max(...rows.flatMap((p) => offers.map((o) => Math.abs(value(o, p) ?? 0))));
  const card = cards[first];
  const cells = (p) =>
    offers.map((o) => {
      const v = value(o, p);
      return `<td class="ins-cell-div"${tipAttr(`${premiumLabel(p, card)}, ${wordOf(o)}: ${signedPct(v)} on the price`)}>${divBar(v, maxAbs)}</td><td class="num"><b>${signedPct(v)}</b></td>`;
    });
  return section(
    "prem",
    "What adds value",
    asideHint("model premium on the price, everything else equal"),
    table({
      cls: "ins-prem",
      caption: "Price premium per feature, from the pricing model",
      head: [th("Feature"), ...offers.map((o) => th(titleOf(o), { cls: "ins-th-center", span: 2 }))],
      rows: rows.map((p) => `<tr><th scope="row">${esc(premiumLabel(p, card))}</th>${join(cells(p))}</tr>`),
    }) +
      hint("From the hedonic model behind the fair prices: the same flat (size, rooms, place, age) with and without the feature. Ads are not always complete, so small effects are noisy."),
  );
}

/* ---------- location ---------- */
/** Small multiples: one bar column per offer type, each on its own scale (CHF/m²). */
function renderBandTable(caption, s, key) {
  const offers = Object.keys(s).filter((o) => s[o][key]);
  if (!offers.length) return "";
  const max = Object.fromEntries(offers.map((o) => [o, Math.max(...s[o][key].map((b) => b.m2price ?? 0))]));
  const cells = (i) =>
    offers.map((o) => {
      const b = s[o][key][i];
      const what = isNum(b.m2price) ? `median CHF ${m2Text(b.m2price, o)}/m²${OFFERS[o].per}` : "too few listings";
      return `<td class="ins-cell-bar"${tipAttr(`${b.label}, ${wordOf(o)}: ${what} · ${nf0.format(b.n)} listings`)}>${isNum(b.m2price) ? bar(b.m2price / max[o]) : ""}</td><td class="num">${m2Text(b.m2price, o)}</td>`;
    });
  return `<div class="ins-loc"><h3>${esc(caption)}</h3>${table({
    cls: "ins-bands",
    caption: `${caption}: median CHF per m²`,
    head: [th("Distance"), ...offers.map((o) => th(`${titleOf(o)} CHF/m²${OFFERS[o].per}`, { cls: "ins-th-center", span: 2 }))],
    rows: s[offers[0]][key].map((b, i) => `<tr><th scope="row">${esc(b.label)}</th>${join(cells(i))}</tr>`),
  })}</div>`;
}

function renderLocation(s) {
  const tables = renderBandTable("Distance to the lake", s, "lake") + renderBandTable("Distance to Lugano centre", s, "center");
  return tables ? section("loc", "Location", asideHint("median price per m² by distance"), `<div class="ins-loc-grid">${tables}</div>`) : "";
}

/* ---------- tax ---------- */
/** "single, taxable income CHF 120'000, wealth CHF 200'000" (empty when unknown). */
const profileText = (p = {}) =>
  [
    p.filing,
    isNum(p.taxable_income) && `taxable income CHF ${nf0.format(p.taxable_income)}`,
    isNum(p.taxable_wealth) && `wealth CHF ${nf0.format(p.taxable_wealth)}`,
  ]
    .filter(Boolean)
    .join(", ");

function renderTax(datas) {
  const rows = taxByMunicipality(datas);
  if (rows.length < 2) return "";
  const ref = rows.find((r) => r.delta === 0)?.name || "the reference municipality";
  const maxAbs = Math.max(...rows.map((r) => Math.abs(r.delta)));
  const who = profileText(datas.find((d) => d?.defaults?.tax_profile)?.defaults.tax_profile);
  const row = (r) => {
    const mult = isNum(r.multiplier) ? `${nf0.format(r.multiplier * 100)}%` : "–";
    return `<tr${tipAttr(`${r.name}: ${signedChf(r.delta)} a month vs ${ref} · tax multiplier ${mult} · ${nf0.format(r.listings)} listings`)}>
      <th scope="row">${esc(r.name)}</th>
      <td class="ins-cell-div">${divBar(r.delta, maxAbs, { neg: "ins-bar-save", pos: "ins-bar-cost" })}</td>
      <td class="num"><b>${r.delta === 0 ? "reference" : `${signedChf(r.delta)}/mo`}</b></td>
      <td class="num ins-sec">${nf0.format(r.listings)}</td>
    </tr>`;
  };
  return section(
    "tax",
    "Where tax is lower",
    asideHint(`income + wealth tax a month vs ${ref}`),
    table({
      cls: "ins-tax",
      caption: "Monthly tax difference by municipality",
      head: [th("Municipality"), th("", { sr: "bar" }), th("Tax Δ", { cls: "num" }), th("Listings", { cls: "num ins-sec" })],
      rows: rows.map(row),
    }) + hint(`Default profile${who ? ` (${esc(who)})` : ""}. Set your own on the Rent or Buy page: the deals there use it.`),
  );
}

/* ---------- our database ---------- */
const dateText = (iso) => (iso ? new Date(iso).toLocaleDateString("de-CH", { dateStyle: "medium" }) : "–");
const daysText = (v) => (isNum(v) ? `${(v < 10 ? nf1 : nf0).format(v)} d` : "–");
const countText = (v) => (isNum(v) ? nf0.format(v) : "–");
/** Secondary detail after a figure, muted; `opt` ones are dropped on phones. */
const detail = (text, opt = true) => ` <span class="ins-db-muted${opt ? " ins-db-opt" : ""}">${text}</span>`;

/** Figure rows: [label, cell(db) -> HTML, tooltip]. */
function databaseRows(portals) {
  const portalCell = (name) => (d) => {
    const p = (d.portals || []).find((x) => x.portal === name);
    return p ? nf0.format(p.n) + detail(`· ${nf0.format(p.active)} online`) : "–";
  };
  const cut = (d) => (isNum(d.cut_share) ? pct1(d.cut_share) + (isNum(d.cut_median_pct) ? detail(`· median ${signedPct(d.cut_median_pct)}`) : "") : "–");
  return [
    ["Ads seen", (d) => `<b>${countText(d.n)}</b>`, "Every distinct ad ever found, online or not. The same flat on two portals counts once."],
    ["Online now", (d) => countText(d.active), "Found by the latest scrape of its search."],
    ["Gone", (d) => countText(d.gone), "No longer found: let or sold, withdrawn, or dropped out of the search."],
    ["Tracked since", (d) => dateText(d.since), "First time an ad of this kind was found."],
    ["Sightings", (d) => countText(d.sightings), "Times an ad was found, over all scrapes: each one stores its price."],
    ...portals.map((name) => [`On ${name}`, portalCell(name), `Ads found on ${name} (also those merged with another portal's copy).`]),
    ["On 2+ portals", (d) => countText(d.multi_portal), "Same flat advertised on more than one portal, merged into one ad."],
    ["New, last 7 days", (d) => countText(d.added_7d), "First found in the 7 days before the latest scrape."],
    ["Gone, last 7 days", (d) => countText(d.gone_7d), "Last found in the 7 days before the latest scrape."],
    ["Median days online", (d) => daysText(d.days_online_median), "Ads that appeared after tracking started and are gone now: days between first and last sighting."],
    ["Median age, online ads", (d) => daysText(d.active_age_median), "Days since we first found the ads still online."],
    ["Price changed", (d) => (isNum(d.changed_share) ? pct1(d.changed_share) : "–"), "Share of ads seen at least twice whose price moved."],
    ["Price cut", cut, "Share of ads seen at least twice now cheaper than when first found, and the median cut."],
  ];
}

const renderDatabaseTable = (dbs, offers) =>
  table({
    cls: "ins-db",
    caption: "Database figures by kind of listing",
    head: [th("", { sr: "figure" }), ...offers.map((o) => th(titleOf(o), { cls: "num" }))],
    rows: databaseRows(databasePortals(dbs)).map(
      ([label, cell, tip]) => `<tr${tipAttr(tip)}><th scope="row">${esc(label)}</th>${join(offers.map((o) => `<td class="num">${cell(dbs[o])}</td>`))}</tr>`,
    ),
  });

/** Gone (left, muted) and new (right) bars around a centre line, scaled by `max`. */
function flowBars(gone, added, max) {
  const half = (v, cls) => `<span class="ins-div-half">${v ? `<span class="ins-bar ${cls}" style="width:${(v / max) * 100}%"></span>` : ""}</span>`;
  return `<span class="ins-div">${half(gone, "ins-bar-neg ins-bar-gone")}${half(added, "")}</span>`;
}

function renderFlowTable(dbs, offers) {
  const { weeks, max } = databaseFlow(dbs);
  if (!weeks.length) return "";
  const cells = (offer, week, w) => {
    if (!w) return `<td class="num ins-db-muted" colspan="2">–</td>`;
    if (w.first) return `<td class="num ins-db-muted" colspan="2"${tipAttr(`${titleOf(offer)}: tracking started this week, ${nf0.format(w.new)} ads found`)}>start · ${nf0.format(w.new)}</td>`;
    return `<td class="ins-cell-div"${tipAttr(`${titleOf(offer)}, week of ${dateText(week)}: ${w.new} new, ${w.gone} gone`)}>${flowBars(w.gone, w.new, max)}</td>
      <td class="num">+${nf0.format(w.new)}${detail(`−${nf0.format(w.gone)}`, false)}</td>`;
  };
  return (
    table({
      cls: "ins-flow",
      caption: "Ads found and gone per week",
      head: [th("Week of"), ...offers.map((o) => th(titleOf(o), { span: 2 }))],
      rows: weeks.map((w) => `<tr><th scope="row">${dateText(w.week)}</th>${join(offers.map((o) => cells(o, w.week, w.by[o])))}</tr>`),
    }) + hint("Bars: ads gone (left) and newly found (right) per week. The first week of each kind counts every ad already online.")
  );
}

/** "18 scrapes from … to … · 5 complete, 13 partial · …" */
const runsText = (r = {}) =>
  [
    `<b>${countText(r.n)}</b> scrapes from ${dateText(r.first)} to ${dateText(r.last)}`,
    isNum(r.ok) && `${nf0.format(r.ok)} complete, ${nf0.format(r.partial || 0)} partial${r.failed ? `, ${nf0.format(r.failed)} failed` : ""}`,
    isNum(r.minutes_median) && `median ${nf0.format(r.minutes_median)} min each`,
    isNum(r.flagged_obs) && `${nf0.format(r.flagged_obs)} suspect readings set aside`,
  ]
    .filter(Boolean)
    .join(" · ");

/** `dbs`: offer id -> stats.database of its data file (each also carries the shared `runs`). */
function renderDatabase(dbs) {
  const offers = Object.keys(dbs).filter((o) => dbs[o]?.n);
  if (!offers.length) return "";
  const runs = Object.values(dbs).find((d) => d?.runs)?.runs;
  return section(
    "db",
    "Our database",
    asideHint("every ad we have ever found"),
    `<p class="ins-db-runs">${runsText(runs)}</p>
    <div class="ins-cols ins-db-cols"><div>${renderDatabaseTable(dbs, offers)}</div><div>${renderFlowTable(dbs, offers)}</div></div>`,
  );
}

/* ---------- page ---------- */
/** `data`: offer id -> its data file; `lakes`: lake polygons (or null). */
function render(data, lakes) {
  const offers = Object.keys(OFFERS).filter((o) => data[o]); // page order: rent, buy
  const card = offers.map((o) => data[o].estimator).find((e) => e?.geo);
  const s = Object.fromEntries(offers.map((o) => [o, summarize(data[o], { card, lakes })]));
  const cards = Object.fromEntries(offers.filter((o) => data[o].estimator).map((o) => [o, data[o].estimator]));
  $("#ins").innerHTML = join([
    renderBanner(s),
    `<div class="ins-cols">${join(offers.map((o) => renderColumn(o, s[o])))}</div>`,
    s.rent && s.buy ? renderRentVsBuy(s.rent, s.buy) : "",
    renderAreaPrices(s),
    `<div class="ins-cols">${renderPremiums(cards)}${renderTax(offers.map((o) => data[o]))}</div>`,
    renderLocation(s),
    renderDatabase(Object.fromEntries(offers.map((o) => [o, data[o].stats?.database]))),
    `<p class="hint ins-foot">Regular flats only (no takeovers, short stays or flagged ads). Verdicts use the default tax profile.</p>`,
  ]);
}

/** One tooltip for every `[data-tip]` element in the overview, following the pointer. */
function wireTooltip() {
  const tip = $("#ins-tip");
  const root = $("#ins");
  root.addEventListener("pointermove", (e) => {
    const el = e.target.closest("[data-tip]");
    tip.hidden = !el;
    if (!el) return;
    tip.textContent = el.dataset.tip;
    const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
    tip.style.transform = `translate(${x}px, ${e.clientY + 16}px)`;
  });
  root.addEventListener("pointerleave", () => (tip.hidden = true));
}

/** Header: tabs for the pages this build has, and when the data was made. */
function renderHeader(data) {
  for (const a of document.querySelectorAll("#mode-switch a[data-mode]")) a.hidden = !(a.dataset.mode in data);
  $("#mode-switch a[data-page=estimate]").hidden = !Object.values(data).some((d) => d.estimator);
  const latest = Object.values(data).map((d) => d.generated_at).filter(Boolean).sort().pop();
  $("#meta").textContent = latest
    ? `Updated ${new Date(latest).toLocaleString("de-CH", { dateStyle: "medium", timeStyle: "short" })}`
    : "";
}

/** Offer id -> data file, for every offer type whose file loads. */
async function loadAll() {
  const entries = await Promise.all(
    Object.values(OFFERS).map((o) => loadJson(o.dataFile).then((d) => [o.id, d], () => null)),
  );
  return Object.fromEntries(entries.filter(Boolean));
}

async function main() {
  initThemeButton($("#theme"));
  wireTooltip();
  const [data, fc] = await Promise.all([loadAll(), loadJson("municipalities.geojson").catch(() => null)]);
  if (!Object.keys(data).length) {
    $("#meta").textContent = "No data";
    $("#ins").innerHTML = `<p class="hint">No data could be loaded.</p>`;
    return;
  }
  renderHeader(data);
  render(data, fc?.lakes || null);
}

main().catch((e) => {
  console.error(e);
  $("#ins").innerHTML = `<p class="hint">Could not build the overview: ${esc(e.message)}</p>`;
});
