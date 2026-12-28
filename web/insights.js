// Market overview (insights.html): the rent and buy data summed up side by side.
// The figures come from insights-stats.js (pure); this file draws them as HTML
// and wires the page (header, tooltip, loading).

import { OFFERS, offerHref } from "./offers.js";
import { VERDICTS } from "./deal.js";
import { t, tc } from "./i18n.js";
import { $, isNum, nf0, nf1, esc, loadJson, initPage, offerText, fmtDate, fmtDateTime } from "./ui.js";
import {
  MIN_AREA_N,
  PREMIUMS,
  PREMIUM_M2,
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
const titleOf = (offer) => offerText(offer, "tab");
const wordOf = (offer) => titleOf(offer).toLowerCase();
const perOf = (offer) => offerText(offer, "per"); // "/mo" for rents, "" for sales

/* ---------- building blocks (HTML strings) ---------- */
const join = (xs) => xs.join("");
/** ` data-tip="…"` attribute for the shared tooltip. */
const tipAttr = (text) => ` data-tip="${esc(text)}"`;
const hint = (text) => `<p class="hint">${text}</p>`;
const TOO_FEW = hint(t("Too few listings."));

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
  if (s.rent) items.push([nf0.format(s.rent.n), t("rentals tracked")], [priceText(s.rent.price, "rent"), t("median rent a month")]);
  if (s.buy) items.push([nf0.format(s.buy.n), t("flats for sale")], [shortPrice(s.buy.price, "buy"), t("median asking price")]);
  const years = s.rent && s.buy ? yearsOfRent(s.rent.m2price, s.buy.m2price) : null;
  if (isNum(years)) items.push([nf0.format(years), t("years of rent buy a flat")]);
  return `<dl class="ins-banner">${join(items.map(([v, l]) => `<div><dd>${v}</dd><dt>${esc(l)}</dt></div>`))}</dl>`;
}

/* ---------- per offer column ---------- */
function renderKpis(s, offer) {
  const o = OFFERS[offer];
  return `<dl class="ins-tiles">
    ${tile(t("Listings"), nf0.format(s.n))}
    ${tile(offerText(offer, "median"), priceText(s.price, offer), perOf(offer))}
    ${tile(t("Median CHF/m²"), m2Text(s.m2price, offer), perOf(offer))}
    ${tile(t("Median size"), isNum(s.size) ? nf0.format(s.size) : "–", "m²")}
    ${tile(t("Low or very low prices"), pct0(s.goodShare), "", "ins-tile-great")}
    ${o.buy && isNum(s.yieldPct) ? tile(t("Median gross yield, utilities included"), pct1(s.yieldPct)) : ""}
  </dl>`;
}

function renderVerdicts(s) {
  if (!s.judged) return hint(t("No verdicts in this data."));
  const pctOf = (v) => share(s.verdicts[v.id], s.judged);
  const segs = VERDICTS.filter((v) => s.verdicts[v.id]).map(
    (v) =>
      `<span class="ins-seg v-${v.id}" style="flex-grow:${pctOf(v)}"${tipAttr(`${tc("verdict", v.label)}: ${t("{n} listings", { n: nf0.format(s.verdicts[v.id]) })} (${pct1(pctOf(v))})`)}></span>`,
  );
  const legend = VERDICTS.map((v) => `<li><span class="ins-key v-${v.id}" aria-hidden="true"></span>${esc(tc("verdict", v.short))} <b>${pct0(pctOf(v))}</b></li>`);
  return `<div class="ins-stack" role="img" aria-label="${t("Price verdicts")}">${join(segs)}</div><ul class="ins-legend">${join(legend)}</ul>`;
}

function renderRooms(s, offer) {
  const rows = s.rooms.filter((r) => isNum(r.price));
  if (!rows.length) return TOO_FEW;
  const max = Math.max(...rows.map((r) => r.price));
  const items = rows.map((r) => {
    const value = priceText(r.price, offer);
    const size = isNum(r.size) ? ` · ${t("median {v} m²", { v: nf0.format(r.size) })}` : "";
    return `<li${tipAttr(`${t(r.label)}: ${t("median {v}", { v: value + perOf(offer) })} · ${t("{n} listings", { n: nf0.format(r.n) })}${size}`)}>
      <span class="ins-bar-label">${esc(t(r.label))}</span>${bar(r.price / max)}<span class="ins-bar-val">${value}</span><span class="ins-bar-n">${nf0.format(r.n)}</span></li>`;
  });
  return `<ul class="ins-bars ins-bars-n">${join(items)}</ul>`;
}

/** CHF/m² histogram with the interquartile range shaded and the median marked. */
function renderHistogram(s, offer) {
  const h = s.m2hist;
  if (!h) return TOO_FEW;
  const max = Math.max(...h.counts);
  const per = perOf(offer);
  const m2 = (v) => m2Text(v, offer);
  const pos = (v) => `${((v - h.lo) / (h.hi - h.lo)) * 100}%`;
  const cols = h.counts.map((c, i) => {
    const from = h.lo + i * h.step;
    return `<span class="ins-hcol"${tipAttr(`CHF ${m2(from)}–${m2(from + h.step)}/m²${per}: ${t("{n} listings", { n: nf0.format(c) })}`)}><span class="ins-hbar" style="height:${(c / max) * 100}%"></span></span>`;
  });
  const label = t("Distribution of CHF per m²: median {m}, half of listings between {q1} and {q3}", { m: m2(h.median), q1: m2(h.q1), q3: m2(h.q3) });
  return `<div class="ins-hist" role="img" aria-label="${esc(label)}">
      <span class="ins-iqr" style="left:${pos(h.q1)};width:calc(${pos(h.q3)} - ${pos(h.q1)})"></span>
      ${join(cols)}
      <span class="ins-median" style="left:${pos(h.median)}"><span>${t("median {v}", { v: m2(h.median) })}</span></span>
    </div>
    <div class="ins-hist-axis"><span>${m2(h.lo)}</span><span>CHF/m²${per}</span><span>${m2(h.hi)}</span></div>
    ${hint(t("Shaded: the middle half of listings, {q1}–{q3}.", { q1: m2(h.q1), q3: m2(h.q3) }))}`;
}

function renderColumn(offer, s) {
  const link = `<a class="hint" href="${offerHref(offer)}">${esc(offerText(offer, "seeAll"))} →</a>`;
  return section(
    offer,
    titleOf(offer),
    link,
    `${renderKpis(s, offer)}
    <h3>${t("How listings price against the model")}</h3>
    ${renderVerdicts(s)}
    <h3>${offerText(offer, "medianBySize")} <span class="ins-h3-n">${t("listings")}</span></h3>
    ${renderRooms(s, offer)}
    <h3>${t("Price per m²")}</h3>
    ${renderHistogram(s, offer)}`,
    "ins-col",
  );
}

/* ---------- rent vs buy ---------- */
function renderHero(rent, buy) {
  const years = yearsOfRent(rent.m2price, buy.m2price);
  if (!isNum(years)) return "";
  return `<div class="ins-hero">
    <div><span class="ins-hero-num">${nf0.format(years)}</span><span class="ins-hero-unit">${t("years of rent")}</span></div>
    <p>${t(
      "is what a flat costs to buy, at the median: CHF {buy}/m² for sale against CHF {rent}/m² a month to rent. That is a gross rental yield of about <b>{y}</b>, with utilities counted in the rent and before costs, taxes and vacancy.",
      { buy: nf0.format(buy.m2price), rent: nf1.format(rent.m2price), y: pct1(100 / years) },
    )}</p>
  </div>`;
}

function renderAreaTable(rows) {
  if (!rows.length) return "";
  const max = Math.max(...rows.map((r) => r.years));
  return (
    table({
      caption: t("Years of rent to buy, by quarter"),
      head: [
        th(t("Quarter")),
        th(t("Years of rent"), { cls: "num" }),
        th("", { sr: t("bar") }),
        th(t("Gross yield"), { cls: "num" }),
        th(t("Rent CHF/m²/mo"), { cls: "num ins-sec" }),
        th(t("Sale CHF/m²"), { cls: "num ins-sec" }),
      ],
      rows: rows.map(
        (r) => `<tr${tipAttr(
          `${r.area}: ${t("{v} years of rent · yield {y} · {r} rentals, {b} sales", { v: nf1.format(r.years), y: pct1(r.yieldPct), r: r.rent.n, b: r.buy.n })}`,
        )}>
        <th scope="row">${esc(r.area)}</th>
        <td class="num"><b>${nf1.format(r.years)}</b></td>
        <td class="ins-cell-bar">${bar(r.years / max)}</td>
        <td class="num">${pct1(r.yieldPct)}</td>
        <td class="num ins-sec">${nf1.format(r.rent.m2price)}</td>
        <td class="num ins-sec">${nf0.format(r.buy.m2price)}</td>
      </tr>`,
      ),
    }) +
    hint(t("Medians per quarter with at least {n} rentals and {n} sales. Fewer years of rent = cheaper to buy relative to renting.", { n: MIN_AREA_N }))
  );
}

const renderRentVsBuy = (rent, buy) =>
  section("rvb", t("Rent or buy?"), asideHint(t("price-to-rent by quarter")), renderHero(rent, buy) + renderAreaTable(rentVsBuy(rent, buy)), "ins-rvb");

/* ---------- prices by area ---------- */
function renderAreaPrices(s) {
  const rows = areaPrices(s);
  if (!rows.length) return "";
  const offers = ["rent", "buy"].filter((o) => s[o]);
  const cells = (r, o) => {
    const x = r[o];
    return x
      ? `<td class="num ins-sec">${nf0.format(x.n)}</td><td class="num"><b>${shortPrice(x.price, o)}</b></td><td class="num">${m2Text(x.m2price, o)}</td>`
      : `<td class="num ins-sec">–</td><td class="num ins-sec" colspan="2">${t("too few")}</td>`;
  };
  const tip = (r) =>
    `${r.area}: ` +
    offers
      .filter((o) => r[o])
      .map(
        (o) =>
          `${wordOf(o)} ${t("{n} listings", { n: nf0.format(r[o].n) })}, ${t("median {v}", { v: priceText(r[o].price, o) + perOf(o) })}, CHF ${m2Text(r[o].m2price, o)}/m²${perOf(o)}`,
      )
      .join(" · ");
  return section(
    "areas",
    t("Prices by area"),
    asideHint(t("median of the listings now online")),
    table({
      cls: "ins-areas",
      caption: t("Listings and median prices by quarter or municipality"),
      head: [
        th(t("Area")),
        ...offers.flatMap((o) => [
          th(offerText(o, "plural"), { cls: "num ins-sec" }),
          th(offerText(o, "priceColumn"), { cls: "num" }),
          th(`CHF/m²${perOf(o)}`, { cls: "num" }),
        ]),
      ],
      rows: rows.map((r) => `<tr${tipAttr(tip(r))}><th scope="row">${esc(r.area)}</th>${join(offers.map((o) => cells(r, o)))}</tr>`),
    }) + hint(t("Quarters of Lugano and nearby municipalities with at least {n} listings of a kind. Tax by municipality is below.", { n: MIN_AREA_N })),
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
  const labelOf = (p) => (p.id === "high" && isNum(card?.high_floor) ? t("Floor {n}+", { n: card.high_floor }) : t(premiumLabel(p, card)));
  const cells = (p) =>
    offers.map((o) => {
      const v = value(o, p);
      return `<td class="ins-cell-div"${tipAttr(`${labelOf(p)}, ${wordOf(o)}: ${t("{v} on the price", { v: signedPct(v) })}`)}>${divBar(v, maxAbs)}</td><td class="num"><b>${signedPct(v)}</b></td>`;
    });
  return section(
    "prem",
    t("What adds value"),
    asideHint(t("effect on the price of an {m2} m² flat, everything else equal", { m2: PREMIUM_M2 })),
    table({
      cls: "ins-prem",
      caption: t("Price premium per feature, from the pricing model"),
      head: [th(t("Feature")), ...offers.map((o) => th(titleOf(o), { cls: "ins-th-center", span: 2 }))],
      rows: rows.map((p) => `<tr><th scope="row">${esc(labelOf(p))}</th>${join(cells(p))}</tr>`),
    }) +
      hint(
        t(
          "From the pricing model behind the fair prices: the same {m2} m² flat (rooms, place, age) with and without the feature. Ads are not always complete, so small effects are noisy.",
          { m2: PREMIUM_M2 },
        ),
      ),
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
      const what = isNum(b.m2price) ? t("median {v}", { v: `CHF ${m2Text(b.m2price, o)}/m²${perOf(o)}` }) : t("too few listings");
      return `<td class="ins-cell-bar"${tipAttr(`${t(b.label)}, ${wordOf(o)}: ${what} · ${t("{n} listings", { n: nf0.format(b.n) })}`)}>${isNum(b.m2price) ? bar(b.m2price / max[o]) : ""}</td><td class="num">${m2Text(b.m2price, o)}</td>`;
    });
  return `<div class="ins-loc"><h3>${esc(caption)}</h3>${table({
    cls: "ins-bands",
    caption: `${caption}: ${t("median CHF per m²")}`,
    head: [th(t("Distance")), ...offers.map((o) => th(`${titleOf(o)} CHF/m²${perOf(o)}`, { cls: "ins-th-center", span: 2 }))],
    rows: s[offers[0]][key].map((b, i) => `<tr><th scope="row">${esc(t(b.label))}</th>${join(cells(i))}</tr>`),
  })}</div>`;
}

function renderLocation(s) {
  const tables = renderBandTable(t("Distance to the lake"), s, "lake") + renderBandTable(t("Distance to Lugano centre"), s, "center");
  return tables ? section("loc", t("Location"), asideHint(t("median price per m² by distance")), `<div class="ins-loc-grid">${tables}</div>`) : "";
}

/* ---------- tax ---------- */
/** "single, taxable income CHF 120'000, wealth CHF 200'000" (empty when unknown). */
const profileText = (p = {}) =>
  [
    p.filing && t(p.filing),
    isNum(p.taxable_income) && t("taxable income CHF {n}", { n: nf0.format(p.taxable_income) }),
    isNum(p.taxable_wealth) && t("wealth CHF {n}", { n: nf0.format(p.taxable_wealth) }),
  ]
    .filter(Boolean)
    .join(", ");

function renderTax(datas) {
  const rows = taxByMunicipality(datas);
  if (rows.length < 2) return "";
  const ref = rows.find((r) => r.delta === 0)?.name || t("the reference municipality");
  const maxAbs = Math.max(...rows.map((r) => Math.abs(r.delta)));
  const who = profileText(datas.find((d) => d?.defaults?.tax_profile)?.defaults.tax_profile);
  const row = (r) => {
    const mult = isNum(r.multiplier) ? `${nf0.format(r.multiplier * 100)}%` : "–";
    const tip = t("{name}: {d} a month vs {ref} · tax multiplier {m} · {n} listings", {
      name: r.name,
      d: signedChf(r.delta),
      ref,
      m: mult,
      n: nf0.format(r.listings),
    });
    return `<tr${tipAttr(tip)}>
      <th scope="row">${esc(r.name)}</th>
      <td class="ins-cell-div">${divBar(r.delta, maxAbs, { neg: "ins-bar-save", pos: "ins-bar-cost" })}</td>
      <td class="num"><b>${r.delta === 0 ? t("reference") : `${signedChf(r.delta)}${t("/mo")}`}</b></td>
      <td class="num ins-sec">${nf0.format(r.listings)}</td>
    </tr>`;
  };
  return section(
    "tax",
    t("Where tax is lower"),
    asideHint(t("income + wealth tax a month vs {ref}", { ref })),
    table({
      cls: "ins-tax",
      caption: t("Monthly tax difference by municipality"),
      head: [th(t("Municipality")), th("", { sr: t("bar") }), th(t("Tax Δ"), { cls: "num" }), th(t("Listings"), { cls: "num ins-sec" })],
      rows: rows.map(row),
    }) + hint(`${t("Default profile")}${who ? ` (${esc(who)})` : ""}. ${t("Set your own on the Rent or Buy page: every listing there shows your tax difference next to the price.")}`),
  );
}

/* ---------- our database ---------- */
const dateText = (iso) => fmtDate(iso) || "–";
const daysText = (v) => (isNum(v) ? t("{n} d", { n: (v < 10 ? nf1 : nf0).format(v) }) : "–");
const countText = (v) => (isNum(v) ? nf0.format(v) : "–");
/** Secondary detail after a figure, muted; `opt` ones are dropped on phones. */
const detail = (text, opt = true) => ` <span class="ins-db-muted${opt ? " ins-db-opt" : ""}">${text}</span>`;

/** Figure rows: [label, cell(db) -> HTML, tooltip]. */
function databaseRows(portals) {
  const portalCell = (name) => (d) => {
    const p = (d.portals || []).find((x) => x.portal === name);
    return p ? nf0.format(p.n) + detail(`· ${t("{n} online", { n: nf0.format(p.active) })}`) : "–";
  };
  const cut = (d) => (isNum(d.cut_share) ? pct1(d.cut_share) + (isNum(d.cut_median_pct) ? detail(`· ${t("median {v}", { v: signedPct(d.cut_median_pct) })}`) : "") : "–");
  return [
    [t("Ads seen"), (d) => `<b>${countText(d.n)}</b>`, t("Every distinct ad ever found, online or not. The same flat on two portals counts once.")],
    [t("Online now"), (d) => countText(d.active), t("Found by the latest scrape of its search.")],
    [t("Gone"), (d) => countText(d.gone), t("No longer found: let or sold, withdrawn, or dropped out of the search.")],
    [t("Tracked since"), (d) => dateText(d.since), t("First time an ad of this kind was found.")],
    [t("Sightings"), (d) => countText(d.sightings), t("Times an ad was found, over all scrapes: each one stores its price.")],
    ...portals.map((name) => [
      t("On {portal}", { portal: name }),
      portalCell(name),
      t("Ads found on {portal} (also those merged with another portal's copy).", { portal: name }),
    ]),
    [t("On 2+ portals"), (d) => countText(d.multi_portal), t("Same flat advertised on more than one portal, merged into one ad.")],
    [t("New, last 7 days"), (d) => countText(d.added_7d), t("First found in the 7 days before the latest scrape.")],
    [t("Gone, last 7 days"), (d) => countText(d.gone_7d), t("Last found in the 7 days before the latest scrape.")],
    [t("Median days online"), (d) => daysText(d.days_online_median), t("Ads that appeared after tracking started and are gone now: days between first and last sighting.")],
    [t("Median age, online ads"), (d) => daysText(d.active_age_median), t("Days since we first found the ads still online.")],
    [t("Price changed"), (d) => (isNum(d.changed_share) ? pct1(d.changed_share) : "–"), t("Share of ads seen at least twice whose price moved.")],
    [t("Price cut"), cut, t("Share of ads seen at least twice now cheaper than when first found, and the median cut.")],
  ];
}

const renderDatabaseTable = (dbs, offers) =>
  table({
    cls: "ins-db",
    caption: t("Database figures by kind of listing"),
    head: [th("", { sr: t("figure") }), ...offers.map((o) => th(titleOf(o), { cls: "num" }))],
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
    if (w.first)
      return `<td class="num ins-db-muted" colspan="2"${tipAttr(
        `${titleOf(offer)}: ${t("tracking started this week, {n} ads found", { n: nf0.format(w.new) })}`,
      )}>${t("start")} · ${nf0.format(w.new)}</td>`;
    return `<td class="ins-cell-div"${tipAttr(`${titleOf(offer)}, ${t("week of {date}: {a} new, {g} gone", { date: dateText(week), a: w.new, g: w.gone })}`)}>${flowBars(w.gone, w.new, max)}</td>
      <td class="num">+${nf0.format(w.new)}${detail(`−${nf0.format(w.gone)}`, false)}</td>`;
  };
  return (
    table({
      cls: "ins-flow",
      caption: t("Ads found and gone per week"),
      head: [th(t("Week of")), ...offers.map((o) => th(titleOf(o), { span: 2 }))],
      rows: weeks.map((w) => `<tr><th scope="row">${dateText(w.week)}</th>${join(offers.map((o) => cells(o, w.week, w.by[o])))}</tr>`),
    }) + hint(t("Bars: ads gone (left) and newly found (right) per week. The first week of each kind counts every ad already online."))
  );
}

/** "18 scrapes from … to … · 5 complete, 13 partial · …" */
const runsText = (r = {}) =>
  [
    t("<b>{n}</b> scrapes from {from} to {to}", { n: countText(r.n), from: dateText(r.first), to: dateText(r.last) }),
    isNum(r.ok) &&
      t("{ok} complete, {partial} partial", { ok: nf0.format(r.ok), partial: nf0.format(r.partial || 0) }) +
        (r.failed ? `, ${t("{n} failed", { n: nf0.format(r.failed) })}` : ""),
    isNum(r.minutes_median) && t("median {n} min each", { n: nf0.format(r.minutes_median) }),
    isNum(r.flagged_obs) && t("{n} suspect readings set aside", { n: nf0.format(r.flagged_obs) }),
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
    t("Our database"),
    asideHint(t("every ad we have ever found")),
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
    `<p class="hint ins-foot">${t("Regular flats only (no takeovers, short stays or flagged ads). Verdicts compare the price with the fair price; tax does not count.")}</p>`,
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
    ? t("Updated {date}", { date: fmtDateTime(latest) })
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
  initPage();
  wireTooltip();
  const [data, fc] = await Promise.all([loadAll(), loadJson("municipalities.geojson").catch(() => null)]);
  if (!Object.keys(data).length) {
    $("#meta").textContent = t("No data");
    $("#ins").innerHTML = `<p class="hint">${t("No data could be loaded.")}</p>`;
    return;
  }
  renderHeader(data);
  render(data, fc?.lakes || null);
}

main().catch((e) => {
  console.error(e);
  $("#ins").innerHTML = `<p class="hint">${esc(t("Could not build the overview: {error}", { error: e.message }))}</p>`;
});
