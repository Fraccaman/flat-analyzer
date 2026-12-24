// Page of one flat (flat/<offer>/<key>.html), made to be shared. The build
// (flatprice/site/flat_pages.py) embeds the flat and its comparables in #flat-data.
// Figures use the site's default tax profile, not the viewer's, so everyone who opens
// the link reads the same page; the tax card says which profile that is.

import { multiplierPct } from "./tax.js";
import { isScorable } from "./deal.js";
import { adjustedLabel, standingText, whyHtml } from "./explain.js";
import { rentCosts, buyCosts } from "./costs.js";
import { haversineKm } from "./estimate.js";
import { flatHref } from "./offers.js";
import { t } from "./i18n.js";
import { $, isNum, nf0, nf1, chf, approx, esc, signed, osmMap, initPage, fmtDate, fmtDateTime } from "./ui.js";
import {
  OFFER,
  ot,
  PER,
  m2Rate,
  signClass,
  placeLabel,
  listingTitle,
  kvHtml,
  adLink,
  MARKER,
  vClass,
  badge,
  badgesHtml,
  dealPctText,
  savingText,
  savingTitle,
  scoreRing,
  photo,
  priceScale,
  scoreBars,
  yieldFacts,
  premiumRow,
  chartPoints,
  historyHtml,
  restHistory,
  wireHistory,
  sourcesHtml,
} from "./listing-view.js";

/* global L */
const data = JSON.parse($("#flat-data").textContent);
const l = data.listing;
const scored = isScorable(l) && isNum(l.fair_price);
const hasPoint = (x) => isNum(x.latitude) && isNum(x.longitude);

/** The position is a town or postcode centre, or may be. */
const vague = l.loc_approx || !l.street;

const section = (title, body, cls = "") => `<section class="ins-card ${cls}"><div class="section-h"><h2>${title}</h2></div>${body}</section>`;

/* ---------- top: photo, price, verdict, key facts ---------- */
const floorText = (f) => (f === 0 ? t("Ground") : String(f));
function facts() {
  const tiles = [
    [t("Rooms"), isNum(l.rooms) ? String(l.rooms) : null],
    [t("Living space"), isNum(l.living_space_m2) ? `${chf(l.living_space_m2)} m²` : null],
    ["CHF/m²", isNum(l.chf_per_m2) ? m2Rate(l.chf_per_m2) : null],
    // a "floor" of 1005 is a flat number
    [t("Floor"), isNum(l.floor) && Math.abs(l.floor) < 60 ? floorText(l.floor) : null],
    [t("Year built"), isNum(l.year_built) ? String(l.year_built) : null],
  ].filter(([, v]) => v != null);
  const features = [
    l.has_balcony && t("Balcony"),
    l.has_parking && t("Parking"),
    l.has_elevator && t("Elevator"),
    l.is_furnished && t("Furnished"),
    l.pets_allowed && t("Pets allowed"),
  ].filter(Boolean);
  return (
    `<dl class="flat-facts">${tiles.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>` +
    (features.length ? `<ul class="flat-features">${features.map((f) => `<li>${f}</li>`).join("")}</ul>` : "")
  );
}
/** The verdict in words, next to the score. */
function verdictBox() {
  if (!scored) return "";
  const sv = savingText(l, { gap: true });
  return (
    `<div class="flat-verdict ${vClass(l)}"><div>` +
    `<p class="flat-save" title="${esc(savingTitle(l))}"><b>${sv.amt}</b> ${sv.sub}</p>` +
    `<p class="standing">${esc(standingText(l) || "")}</p></div>` +
    (isNum(l.score) ? `<div class="flat-score">${scoreRing(l)}<span>${t("Score")}</span></div>` : "") +
    `</div>`
  );
}
function hero() {
  // the town only when the place label does not already name it
  const town = [l.municipality, l.area].includes(l.locality) ? null : l.locality;
  const address = [l.street, town].filter(Boolean).join(", ");
  const place = `${esc(placeLabel(l))}${address ? ` · ${esc(address)}` : ""}`;
  return (
    `<section class="ins-card flat-hero">${photo(l, "flat-photo")}<div class="flat-main">` +
    `<div class="flat-badges">${badgesHtml(l)}</div>` +
    `<h2>${esc(listingTitle(l))}</h2>` +
    `<p class="flat-addr">${hasPoint(l) ? `<a href="#where">${place}</a>` : place}</p>` +
    `<p class="est-fair">CHF ${chf(l.price)}<small>${PER}</small></p>` +
    verdictBox() +
    facts() +
    `<div class="flat-actions">` +
    adLink(l, "flat-go") +
    `<button type="button" id="flat-share">${t("Share")}</button></div>` +
    `</div></section>`
  );
}

/* ---------- cards ---------- */
const online = new Set(data.comps.map((c) => c.key));
function priceCard() {
  const scale = priceScale(l, (key) => (online.has(key) ? flatHref(OFFER.id, key) : null));
  return section(t("Price check"), scale + whyHtml(l, { buy: OFFER.buy }), "o1");
}
/** What the flat takes besides its price; not for ads whose price we do not trust. */
function costsCard() {
  if (!scored) return "";
  const money = (v) => `CHF ${approx(v)}`;
  if (OFFER.buy) {
    const c = buyCosts(l.price);
    const rows = [
      [t("Own funds, 20%"), money(c.ownFunds)],
      [t("Mortgage, 80%"), money(c.mortgage)],
      [t("Monthly cost the bank counts"), money(c.month)],
      [t("Income needed / year"), money(c.income)],
      ...yieldFacts(l),
    ];
    return section(
      t("What it takes to buy"),
      kvHtml(rows) + `<p class="hint">${t("Usual test of Swiss banks: 5% interest, 1% upkeep and repayment to 65% in 15 years must fit in a third of the gross income. It is a stress test, not today's monthly cost. Notary and land register fees come on top.")}</p>`,
      "o2",
    );
  }
  const c = rentCosts(l.price);
  const split = isNum(l.price_net) && l.price_net < l.price;
  const rows = [
    ...(split ? [[t("Net rent"), `CHF ${chf(l.price_net)}`], [t("Utilities"), `CHF ${chf(l.price - l.price_net)}`]] : []),
    [t("Rent / year"), money(c.year)],
    [t("Deposit, up to"), money(c.deposit)],
    [t("Income needed / year"), money(c.income)],
  ];
  return section(
    t("What it takes to rent"),
    kvHtml(rows) + `<p class="hint">${t("The deposit is three months' rent at most, by law. Income: many landlords want the rent to stay within a third of the gross income.")}</p>`,
    "o2",
  );
}
/** CHF/m² against the asking prices around it. */
function marketCard() {
  const { per_m2: levels, same_rooms: same } = data.market;
  const showM2 = scored && isNum(l.chf_per_m2) && levels.length > 0;
  const showSame = scored && same;
  if (!showM2 && !showSame) return "";
  let body = "";
  if (showM2) {
    const local = levels[0];
    const d = (l.chf_per_m2 / local.median - 1) * 100;
    const place = local.name || t("all the listings");
    const said = Math.abs(d) < 0.5 ? t("At the median of {place}.", { place }) : t(d < 0 ? "{p}% below the median of {place}." : "{p}% above the median of {place}.", { p: nf0.format(Math.abs(d)), place });
    const max = Math.max(l.chf_per_m2, ...levels.map((x) => x.median));
    const bar = (label, v, cls = "") =>
      `<span>${label}</span><span class="bar ${cls}"><span style="width:${(v / max) * 100}%"></span></span><span class="v">${m2Rate(v)}</span>`;
    body +=
      `<p class="flat-text">CHF/m²: ${esc(said)}</p><div class="bars flat-market">` +
      bar(`<b>${t("This flat")}</b>`, l.chf_per_m2, "here") +
      levels.map((x) => bar(`${esc(x.name || t("All listings"))} <small>(${nf0.format(x.n)})</small>`, x.median)).join("") +
      `</div>`;
  }
  if (showSame) {
    const place = same.name || t("all the listings");
    body += kvHtml([[esc(t("Median price, {rooms} rooms, {place} ({n})", { rooms: l.rooms, place, n: same.n })), `CHF ${chf(same.median)}`]]);
  }
  return section(t("Local market"), body + `<p class="hint">${t("Medians of the asking prices listed now. Small flats usually cost more per m².")}</p>`, "o3");
}
function taxCard() {
  const p = data.defaults.tax_profile;
  const pct = (row) => (row && isNum(row.multiplier) ? `${nf0.format(multiplierPct(row.multiplier))}%` : "–");
  const ref = data.tax_reference;
  const rows = [
    [t("Tax multiplier, {place}", { place: esc(data.tax_here?.name || l.municipality || t("Unknown")) }), pct(data.tax_here)],
    ...(ref && ref.name !== data.tax_here?.name ? [[t("Tax multiplier, {place}", { place: esc(ref.name) }), pct(ref)]] : []),
    [t("Tax Δ / month"), isNum(l.tax_delta_month) ? `<span class="${signClass(l.tax_delta_month)}">${signed(l.tax_delta_month)} CHF</span>` : "–"],
    [t("Income + wealth tax / year"), isNum(l.tax_annual) ? `CHF ${chf(l.tax_annual)}` : "–"],
  ];
  if (OFFER.buy) rows.push(premiumRow(l, data.defaults.breakeven));
  const note = t("Example taxpayer: {filing}, taxable income CHF {income}, wealth CHF {wealth}. Tax Δ compares with living in {place}.", {
    filing: t(p.filing),
    income: chf(p.taxable_income),
    wealth: chf(p.taxable_wealth),
    place: ref?.name || t("the reference municipality"),
  });
  return section(t("Municipal tax"), kvHtml(rows) + `<p class="hint">${esc(note)}</p>`, "o7");
}
function scoreCard() {
  const bars = scoreBars(l, data.defaults.weights);
  return bars && section(`${t("Score")} <small>${nf0.format(l.score)} / 100</small>`, bars + `<p class="hint">${t("Each bar ranks the flat against all the others listed: 100 is the best.")}</p>`, "o6");
}
/** The ad over time, and the portals it is on. */
function adCard() {
  const change = l.price_change_pct;
  const rows = [
    [t("First seen"), fmtDate(l.first_seen)],
    [t("Last seen online"), fmtDate(l.last_seen)],
    [t("Days listed"), isNum(l.days_on_market) ? nf0.format(l.days_on_market) : null],
    [ot("change"), !isNum(change) ? null : Math.abs(change) < 0.05 ? t("none") : `<span class="${signClass(change)}">${signed(change, 1, "%")}</span>`],
    [t("Advertised before"), l.n_relists > 0 ? `${nf0.format(l.n_relists)}×` : null],
  ].filter(([, v]) => v);
  return section(t("The ad"), kvHtml(rows) + sourcesHtml(l), "o5");
}
function historyCard() {
  const pts = chartPoints(l);
  return pts ? section(ot("history"), historyHtml(l, pts), "o4") : "";
}

/* ---------- location and comparables ---------- */
const SHOWN_COMPS = 5;
/** " · 450 m away", only between two exact positions. */
function away(c) {
  if (!hasPoint(l) || !hasPoint(c) || l.loc_approx || c.loc_approx) return null;
  const km = haversineKm(c.latitude, c.longitude, l.latitude, l.longitude);
  if (km < 0.03) return t("same place");
  return t("{d} away", { d: km < 1 ? `${Math.round(km * 100) * 10} m` : `${nf1.format(km)} km` });
}
const sizeBits = (c) => [isNum(c.rooms) ? t("{n} rm", { n: c.rooms }) : null, isNum(c.living_space_m2) ? `${chf(c.living_space_m2)} m²` : null];
function compsHtml() {
  const adjustedTo = adjustedLabel(l);
  const rows = data.comps.map((c, i) => {
    // what it would cost at the size of this flat: the figure the estimate is checked against
    const adjusted = isNum(c.adjusted) ? `<small title="${esc(t("Price of the comparable, adjusted to the size of this flat"))}">${adjustedTo}: ${approx(c.adjusted)}</small>` : "";
    return (
      `<li data-comp="${i}"><span class="n">${i + 1}</span>` +
      `<span class="t"><a href="${esc(flatHref(OFFER.id, c.key))}">${esc(listingTitle(c))}</a>` +
      `<small>${[esc(placeLabel(c)), ...sizeBits(c), away(c)].filter(Boolean).join(" · ")}</small></span>` +
      `<span class="p">CHF ${chf(c.price)}${adjusted}</span></li>`
    );
  });
  const list = (part, from = 0) => `<ol class="est-comps" start="${from + 1}">${part.join("")}</ol>`;
  const rest = rows.slice(SHOWN_COMPS);
  return list(rows.slice(0, SHOWN_COMPS)) + (rest.length ? `<details class="flat-more"><summary>${t("Show {n} more", { n: rest.length })}</summary>${list(rest, SHOWN_COMPS)}</details>` : "");
}
function whereCard() {
  const comps = data.comps.length ? compsHtml() : "";
  if (!hasPoint(l)) return comps && section(t("Comparable listings"), comps, "o4");
  const point = `${l.latitude},${l.longitude}`;
  const note = [
    data.comps.some(hasPoint) ? t("Numbered dots are the comparable listings.") : null,
    vague ? t("The ad gives no exact address: the flat is somewhere around the marked point.") : null,
  ].filter(Boolean);
  const maps = `https://www.google.com/maps/search/?api=1&amp;query=${point}`;
  return (
    `<section class="ins-card o4" id="where"><div class="section-h"><h2>${t("Where")}</h2><a href="${maps}" target="_blank" rel="noopener">${t("Open in Google Maps")} ↗</a></div>` +
    `<div id="flat-map"></div>${note.length ? `<p class="hint">${note.join(" ")}</p>` : ""}` +
    (comps ? `<h3>${t("Comparable listings")}</h3>${comps}` : "") +
    `</section>`
  );
}
function alternativesCard() {
  if (!data.alternatives.length) return "";
  const cards = data.alternatives.map(
    (a) =>
      `<li><a href="${esc(flatHref(OFFER.id, a.key))}">${photo(a)}<span class="b">` +
      `<span class="flat-badges">${badge(a)}<b class="deal-pct ${vClass(a)}-t">${dealPctText(a)}</b></span>` +
      `<strong>CHF ${chf(a.price)}<small>${PER}</small></strong>` +
      `<small>${[...sizeBits(a), esc(placeLabel(a)), away(a)].filter(Boolean).join(" · ")}</small></span></a></li>`,
  );
  return section(t("Other good deals nearby"), `<ul class="flat-alts">${cards.join("")}</ul><p class="hint">${t("Up to one room more or less, up to 5 km away, no more than 15% dearer and with a higher score than this flat.")}</p>`);
}

/* ---------- map ---------- */
function drawMap() {
  const el = $("#flat-map");
  if (!el) return;
  if (typeof L === "undefined") {
    el.textContent = t("Map library failed to load.");
    return;
  }
  const at = [l.latitude, l.longitude];
  const { map } = osmMap("flat-map", { center: at, zoom: 15, scrollWheelZoom: false });
  const near = [at];
  if (vague) L.circle(at, { radius: 400, color: "#1d4ed8", weight: 1, dashArray: "4 4", fillOpacity: 0.08, interactive: false }).addTo(map);
  const dots = [];
  data.comps.forEach((c, i) => {
    if (!hasPoint(c)) return;
    const ll = [c.latitude, c.longitude];
    near.push(ll);
    const icon = L.divIcon({ className: "flat-comp", html: String(i + 1), iconSize: [22, 22] });
    dots[i] = L.marker(ll, { icon, title: `${listingTitle(c)} · CHF ${chf(c.price)}` })
      .on("click", () => (window.location.href = flatHref(OFFER.id, c.key)))
      .addTo(map);
  });
  // pointing at a comparable in the list marks its dot
  const mark = (e, on) => {
    const i = e.target.closest("[data-comp]")?.dataset.comp;
    dots[i]?.getElement()?.classList.toggle("on", on);
    dots[i]?.setZIndexOffset(on ? 2000 : 0);
  };
  for (const [type, on] of [["pointerover", true], ["pointerout", false], ["focusin", true], ["focusout", false]]) $("#where").addEventListener(type, (e) => mark(e, on));
  // on top of the comparables: several ads can share one point
  const fill = MARKER[l.verdict || "none"];
  const icon = L.divIcon({ className: "flat-here", html: `<span style="background:${fill}"></span>`, iconSize: [28, 28] });
  L.marker(at, { icon, zIndexOffset: 1000, title: l.title || t("Listing") })
    .bindTooltip(`CHF ${chf(l.price)}${PER}`, { permanent: true, direction: "top", offset: [0, -14] })
    .addTo(map);
  if (near.length > 1) map.fitBounds(L.latLngBounds(near), { padding: [36, 36], maxZoom: 16 });
}

/* ---------- share ---------- */
async function share(button) {
  // without ?lang / #...: the reader gets their own language
  const url = window.location.origin + window.location.pathname;
  if (navigator.share && window.matchMedia("(pointer: coarse)").matches) {
    await navigator.share({ title: document.title, url }).catch(() => {}); // cancelled
    return;
  }
  try {
    await navigator.clipboard.writeText(url);
    button.textContent = t("Link copied");
  } catch {
    button.textContent = t("Copy from address bar");
  }
  setTimeout(() => (button.textContent = t("Share")), 2000);
}

/* ---------- page ---------- */
initPage();
document.body.classList.toggle("buy", OFFER.buy);
$("#meta").textContent = t("Updated {date}", { date: fmtDateTime(data.generated_at) });
for (const a of document.querySelectorAll("#mode-switch a[data-mode]")) a.hidden = !data.modes.includes(a.dataset.mode);
$("#mode-switch a[data-page=estimate]").hidden = !data.has_estimator;
const root = $("#flat");
root.innerHTML =
  `<a class="flat-back" href="${OFFER.buy ? "./?mode=buy" : "./"}">← ${ot("seeAll")}</a>` +
  hero() +
  // two stacks side by side; on a phone one column in the order of the classes o1..o7
  `<div class="flat-cols"><div>${priceCard()}${whereCard()}${historyCard()}</div>` +
  `<div>${costsCard()}${marketCard()}${adCard()}${scoreCard()}${taxCard()}</div></div>` +
  alternativesCard() +
  `<p class="hint">${t("Fair prices are estimates from a statistical model of the ads, not a valuation. Check the ad before you decide.")}</p>`;
restHistory(root);
wireHistory(root);
drawMap();
$("#flat-share").addEventListener("click", (e) => share(e.currentTarget));
// <base href> sends "#where" to the site root: scroll there ourselves
root.querySelector('a[href="#where"]')?.addEventListener("click", (e) => {
  e.preventDefault();
  $("#where").scrollIntoView({ behavior: "smooth" });
});
