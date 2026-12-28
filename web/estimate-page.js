// "Estimate" tab (estimate.html): describe a flat, get the price range the model
// expects for it. The model math lives in estimate.js (mirrors
// flatprice/analysis/estimate.py); this file is the page: form, map, address
// search, rendering. All inputs are in the URL, so an estimate can be shared.

import { estimate, compsPool, municipalityAt, areaFor, distCenterKm, distLakeKm } from "./estimate.js";
import { OFFERS, offerHref } from "./offers.js";
import { makeTaxCalculator, tablesUsable } from "./tax.js";
import { t } from "./i18n.js";
import { $, isNum, nf0, nf1, esc, safeUrl, osmMap, storedTaxProfile, loadJson, initPage, offerText, fmtDate } from "./ui.js";

/* global L */
const NOMINATIM = "https://nominatim.openstreetmap.org/search";
const TICINO_VIEWBOX = "8.38,46.65,9.25,45.80"; // west, north, east, south
const FLAGS = ["has_balcony", "has_parking", "has_elevator", "is_furnished", "lake_view", "terrace", "attic", "renovated", "garden", "luxury", "lakefront", "pool"];
const NUMS = { living_space_m2: "m2", rooms: "r", floor: "f", year_built: "y" }; // form field -> URL key

const state = {
  offer: new URLSearchParams(location.search).get("mode") === "buy" ? "buy" : "rent",
  modes: [], // offer types this build has a model for
  data: {}, // offer -> promise of its data file (data.json / data_buy.json)
  pools: {}, // offer -> comparables pool
  geoCard: null, // any loaded model card: the geography (quarters, centre) is the same in all
  fc: null, // municipalities.geojson (municipalities + lakes)
  place: null, // {lat, lon, label, muni, area, dist_center_km, dist_lake_km}
  map: null,
  pin: null,
  compLayer: null,
};

/* ---------- formatting ---------- */
const unit = (offer) => offerText(offer, "per");
// Prices to the precision the model can tell apart: CHF 10 for rents, CHF 1'000 for sales.
const roundPrice = (v, offer) => (offer === "buy" ? Math.round(v / 1000) * 1000 : Math.round(v / 10) * 10);
const money = (v, offer) => (isNum(v) ? `CHF ${nf0.format(roundPrice(v, offer))}` : "–");
const plain = (v) => (isNum(v) ? `CHF ${nf0.format(Math.round(v))}` : "–"); // an ad's own price

/* ---------- data ---------- */
/** The data file of `offer` (fetched once). */
function dataFor(offer) {
  state.data[offer] ??= loadJson(OFFERS[offer].dataFile).then((d) => {
    state.pools[offer] = compsPool(d.listings || []);
    state.geoCard ??= d.estimator;
    return d;
  });
  return state.data[offer];
}
/** Load the requested offer type, or the other one when this build has no model for it. */
async function loadFirst() {
  for (const offer of [state.offer, state.offer === "buy" ? "rent" : "buy"]) {
    const d = await dataFor(offer).catch(() => null);
    if (d?.estimator) {
      state.offer = offer;
      state.modes = d.modes || [offer];
      return d;
    }
  }
  return null;
}

/* ---------- location ---------- */
/** Place the flat at (lat, lon): municipality, Lugano quarter and distances as the model sees them. */
function setPlace(lat, lon, label = null, { pan = true } = {}) {
  const card = state.geoCard;
  const muni = state.fc ? municipalityAt(state.fc, lat, lon) : null;
  state.place = {
    lat,
    lon,
    label,
    muni,
    area: areaFor(card, muni, lat, lon),
    dist_center_km: distCenterKm(card, lat, lon),
    dist_lake_km: state.fc ? distLakeKm(state.fc.lakes, lat, lon) : null,
  };
  placePin(pan);
  renderPlace();
  update();
}
function renderPlace() {
  const p = state.place;
  const el = $("#est-place");
  el.classList.toggle("warn", !!p && !p.muni);
  if (!p) {
    el.textContent = t("No location yet.");
    return;
  }
  const where = p.muni
    ? [p.muni.name, p.area && p.area !== p.muni.name ? p.area : null].filter(Boolean).join(" · ")
    : t("Outside the Ticino municipalities the model knows");
  const bits = [
    isNum(p.dist_center_km) ? t("{km} km from Lugano centre", { km: nf1.format(p.dist_center_km) }) : null,
    isNum(p.dist_lake_km) ? (p.dist_lake_km < 0.05 ? t("on the lake shore") : t("{km} km from the lake", { km: nf1.format(p.dist_lake_km) })) : null,
  ].filter(Boolean);
  el.innerHTML = `${p.label ? `<span class="est-addr">${esc(p.label)}</span>` : ""}<b>${esc(where)}</b>${bits.length ? ` · ${esc(bits.join(" · "))}` : ""}`;
}
/** Address search (OpenStreetMap Nominatim, only on Find / Enter); results are buttons that place the flat. */
async function search(q) {
  q = q.trim();
  if (!q) return;
  const list = $("#est-results");
  const say = (html) => {
    list.hidden = false;
    list.innerHTML = `<li class="hint">${html}</li>`;
  };
  say(esc(t("Searching…")));
  let hits;
  try {
    const r = await fetch(`${NOMINATIM}?format=jsonv2&limit=5&countrycodes=ch&viewbox=${TICINO_VIEWBOX}&bounded=1&q=${encodeURIComponent(q)}`, {
      headers: { Accept: "application/json" },
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    hits = await r.json();
  } catch (err) {
    return say(esc(t("Address search failed ({error}). Tap the map instead.", { error: err.message })));
  }
  if (!hits.length) return say(esc(t('No address found in Ticino. Try "street number, town", or tap the map.')));
  list.innerHTML = hits.map((h, i) => `<li><button type="button" data-i="${i}">${esc(h.display_name)}</button></li>`).join("");
  list.onclick = (e) => {
    const b = e.target.closest("button[data-i]");
    if (!b) return;
    const h = hits[Number(b.dataset.i)];
    list.hidden = true;
    setPlace(Number(h.lat), Number(h.lon), h.display_name.split(",").slice(0, 3).join(","));
  };
}

/* ---------- map ---------- */
function initMap() {
  if (typeof L === "undefined") {
    $("#est-map").innerHTML = `<p class="hint" style="padding:12px">${t("Map library failed to load.")}</p>`;
    return;
  }
  // phones: one finger scrolls the page, a tap places the flat, pinch zooms (ui.osmMap)
  ({ map: state.map } = osmMap("est-map", { center: [46.005, 8.95], zoom: 13 }));
  state.compLayer = L.layerGroup().addTo(state.map);
  state.map.on("click", (e) => setPlace(e.latlng.lat, e.latlng.lng, null, { pan: false }));
}
function placePin(pan) {
  const { map, place } = state;
  if (!map || !place) return;
  const ll = [place.lat, place.lon];
  if (!state.pin) {
    const icon = L.divIcon({ className: "est-pin", html: "<span></span>", iconSize: [26, 26], iconAnchor: [13, 26] });
    state.pin = L.marker(ll, { icon, draggable: true, keyboard: true, title: t("The flat (drag to move)") }).addTo(map);
    state.pin.on("dragend", () => {
      const p = state.pin.getLatLng();
      setPlace(p.lat, p.lng, null, { pan: false });
    });
  } else {
    state.pin.setLatLng(ll);
  }
  if (pan) map.setView(ll, Math.max(map.getZoom(), 16));
}
function showComps(comps, byKey) {
  if (!state.compLayer) return;
  state.compLayer.clearLayers();
  comps.forEach((c, i) => {
    const l = byKey.get(c.key);
    if (!l || !isNum(l.latitude)) return;
    L.circleMarker([l.latitude, l.longitude], { radius: 7, weight: 2, color: "#ffffff", fillColor: "#0b6bcb", fillOpacity: 0.9 })
      .bindTooltip(`${i + 1}. ${esc(l.title || l.street || t("Listing"))} · ${plain(l.price)}`)
      .addTo(state.compLayer);
  });
}

/* ---------- form <-> URL ---------- */
function readProp() {
  const f = $("#est-form").elements;
  const prop = {};
  for (const n of Object.keys(NUMS)) prop[n] = f[n].value === "" ? null : Number(f[n].value);
  for (const n of FLAGS) prop[n] = f[n].checked;
  if (state.offer === "buy") prop.is_furnished = false;
  const p = state.place;
  if (p) Object.assign(prop, { latitude: p.lat, longitude: p.lon, area: p.area, dist_center_km: p.dist_center_km, dist_lake_km: p.dist_lake_km });
  return prop;
}
function writeUrl() {
  const f = $("#est-form").elements;
  const h = new URLSearchParams();
  for (const [n, k] of Object.entries(NUMS)) if (f[n].value !== "") h.set(k, f[n].value);
  const on = FLAGS.filter((n) => f[n].checked);
  if (on.length) h.set("x", on.join(","));
  if (state.place) {
    h.set("lat", state.place.lat.toFixed(5));
    h.set("lon", state.place.lon.toFixed(5));
    if (state.place.label) h.set("at", state.place.label);
  }
  history.replaceState(null, "", `?mode=${state.offer}#${h}`);
}
/** Fill the form from the URL; returns the saved place, if any. */
function readUrl() {
  const h = new URLSearchParams(location.hash.replace(/^#/, ""));
  const f = $("#est-form").elements;
  for (const [n, k] of Object.entries(NUMS)) if (h.has(k) && isFinite(+h.get(k))) f[n].value = h.get(k);
  for (const n of (h.get("x") || "").split(",")) if (FLAGS.includes(n)) f[n].checked = true;
  const lat = Number(h.get("lat"));
  const lon = Number(h.get("lon"));
  return h.has("lat") && isFinite(lat) && isFinite(lon) ? { lat, lon, label: h.get("at") } : null;
}

/* ---------- estimate ---------- */
/** Everything the result shows, or {est: null} when the flat cannot be priced. */
async function computeEstimate(offer) {
  const d = await dataFor(offer);
  const prop = readProp();
  const est = d.estimator ? estimate(d.estimator, prop, state.pools[offer]) : null;
  if (!est) return { d, est: null };
  let rent = null; // a flat for sale: what it would rent for, from the rent model
  if (offer === "buy") {
    const rd = await dataFor("rent").catch(() => null);
    if (rd?.estimator) rent = estimate(rd.estimator, { ...prop, is_furnished: false }, state.pools.rent);
  }
  return { d, est, prop, rent };
}

function taxLine(d, bfs) {
  if (!bfs || !tablesUsable(d.tax || {}, "TI")) return "";
  const profile = storedTaxProfile(d.defaults?.tax_profile);
  const calc = makeTaxCalculator(d.tax, profile);
  const delta = calc.delta(bfs);
  if (!isNum(delta)) return "";
  const ref = esc(calc.municipalities.get(Number(profile.reference_bfs))?.name || t("the reference municipality"));
  const text =
    Math.abs(delta) < 0.5
      ? t("Your income + wealth tax here: the same as {ref} (tax profile from the main page).", { ref })
      : t("Your income + wealth tax here: {d}/mo vs {ref} (tax profile from the main page).", {
          d: `${delta < 0 ? "−" : "+"}CHF ${nf0.format(Math.abs(delta))}`,
          ref,
        });
  return `<p class="est-note">${text}</p>`;
}

/** Range figure: 80% and 50% bands on a log axis, the fair price, comparables resized to the flat. */
function rangeFigure(est, offer) {
  const [lo80, hi80] = est.range80;
  const [lo50, hi50] = est.range50;
  const vals = [lo80, hi80, ...est.comps.map((c) => c.adjusted)];
  const lo = Math.min(...vals) * 0.97;
  const hi = Math.max(...vals) * 1.03;
  const pc = (v) => ((Math.log(v) - Math.log(lo)) / (Math.log(hi) - Math.log(lo))) * 100; // ranges are multiplicative
  const m = (v) => money(v, offer);
  const band = (cls, a, b, title) => `<span class="est-band ${cls}" style="left:${pc(a)}%;width:${pc(b) - pc(a)}%" title="${esc(title)}: ${m(a)}–${m(b)}"></span>`;
  const ticks = est.comps
    .map((c, i) => `<span class="est-tick" style="left:${pc(c.adjusted)}%" title="${esc(t("Comparable {i}: {p} for your size", { i: i + 1, p: m(c.adjusted) }))}"></span>`)
    .join("");
  return (
    `<div class="est-fig" role="img" aria-label="${esc(
      t("Market range: half of similar flats between {lo50} and {hi50}, 8 in 10 between {lo80} and {hi80}; fair {fair}", {
        lo50: m(lo50),
        hi50: m(hi50),
        lo80: m(lo80),
        hi80: m(hi80),
        fair: m(est.fair),
      }),
    )}">` +
    `<div class="est-track">${band("b80", lo80, hi80, t("8 in 10"))}${band("b50", lo50, hi50, t("Half"))}${ticks}` +
    `<span class="est-mark" style="left:${pc(est.fair)}%" title="${esc(t("Fair"))}: ${m(est.fair)}"></span></div>` +
    `<div class="est-axis"><span style="left:${pc(lo80)}%">${m(lo80)}</span><span style="left:${pc(hi80)}%">${m(hi80)}</span></div>` +
    `<ul class="est-key"><li><i class="k80"></i>${t("8 in 10 similar flats")}</li><li><i class="k50"></i>${t("half of them")}</li>` +
    `${est.comps.length ? `<li><i class="kt"></i>${t("comparable listings, resized to yours")}</li>` : ""}</ul>` +
    `</div>`
  );
}

function compsHtml(est, byKey, offer) {
  if (!est.comps.length) return "";
  const rows = est.comps
    .map((c, i) => {
      const l = byKey.get(c.key) || {};
      const url = safeUrl(l.url);
      const size = [isNum(l.rooms) ? t("{n} rm", { n: l.rooms }) : null, isNum(l.living_space_m2) ? `${nf0.format(l.living_space_m2)} m²` : null].filter(Boolean).join(" · ");
      const name = esc(l.title || l.street || t("Listing"));
      return (
        `<li><span class="n">${i + 1}</span><span class="t">${url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${name}</a>` : name}` +
        `<small>${esc([l.municipality || l.locality, size].filter(Boolean).join(" · "))}</small></span>` +
        `<span class="p">${plain(l.price)}${unit(offer)}<small>${t("≈ {p} for yours", { p: money(c.adjusted, offer) })}</small></span></li>`
      );
    })
    .join("");
  const intro = t("What similar flats nearby are listed for: about <b>{p}</b> at your size. They are a cross-check and do not change the estimate.", {
    p: money(est.comps_price, offer),
  });
  return `<h3>${t("Comparable listings")}</h3><p class="est-note">${intro}</p><ol class="est-comps">${rows}</ol>`;
}

function renderEmpty(html) {
  $("#est-out").hidden = true;
  $("#est-bar").hidden = true;
  $("#est-empty").hidden = false;
  $("#est-empty").innerHTML = html;
  showComps([], new Map());
}

function renderResult({ d, est, prop, rent }, offer) {
  const byKey = new Map((d.listings || []).map((l) => [l.key, l]));
  const how = isNum(prop.latitude) ? t("from the pricing model") : t("from the pricing model (no location: area effects unknown)");
  const notes = [];
  if (isNum(prop.latitude) && !est.comps.length) notes.push(t("Fewer than 3 similar listings nearby to compare with."));
  if (est.class === "low") notes.push(t("Without the living space this is a rough estimate (rooms only)."));
  if (!state.place) notes.push(t("Place the flat on the map: location is one of the biggest price factors."));
  else if (!state.place.muni) notes.push(t("This location is outside the municipalities the model was fitted on: treat the estimate with caution."));
  const yieldHtml = rent
    ? `<p class="est-note">${t("It would rent for about <b>{rent}/mo</b> including utilities (range {lo}–{hi}), a gross yield of <b>{y}%</b>. Without utilities the yield is about one eighth lower.", {
        rent: money(rent.fair, "rent"),
        lo: money(rent.range50[0], "rent"),
        hi: money(rent.range50[1], "rent"),
        y: nf1.format(((rent.fair * 12) / est.fair) * 100),
      })}</p>`
    : "";
  const modelErr = (est.fair * (Math.exp(est.sigma) - Math.exp(-est.sigma))) / 2;
  const perM2 = isNum(est.per_m2) ? `CHF ${(offer === "buy" ? nf0 : nf1).format(est.per_m2)}/m²${unit(offer)} · ` : "";
  const [lo50, hi50] = est.range50;
  const [lo80, hi80] = est.range80;

  $("#est-empty").hidden = true;
  const out = $("#est-out");
  out.hidden = false;
  out.innerHTML =
    `<div class="est-card">` +
    `<p class="est-kicker">${offerText(offer, "fair")} · ${esc(how)}</p>` +
    `<p class="est-fair">${money(est.fair, offer)}<small>${unit(offer)}</small></p>` +
    `<p class="est-sub">${perM2}${t("typical error of the estimate ±{e}", { e: money(modelErr, offer) })}</p>` +
    rangeFigure(est, offer) +
    `<p class="est-note">${t(
      "Half of the flats like this one are listed between <b>{lo50}</b> and <b>{hi50}</b>{unit}, 8 in 10 between {lo80} and {hi80}. The spread is the difference between flats the model cannot see: condition, light, view, the exact building.",
      { lo50: money(lo50, offer), hi50: money(hi50, offer), unit: unit(offer), lo80: money(lo80, offer), hi80: money(hi80, offer) },
    )}</p>` +
    yieldHtml +
    taxLine(d, state.place?.muni?.bfs) +
    notes.map((n) => `<p class="est-note warn">${esc(n)}</p>`).join("") +
    `</div>` +
    compsHtml(est, byKey, offer);
  showComps(est.comps, byKey);
  // phones: keep the estimate in view while editing the form
  $("#est-bar-v").textContent = `${money(est.fair, offer)}${unit(offer)}`;
  $("#est-bar-r").textContent = `${offerText(offer, "fair")} · ${t("half between {lo}–{hi}", { lo: money(lo50, offer), hi: money(hi50, offer) })}`;
  $("#est-bar").hidden = false;
}

async function update() {
  writeUrl();
  const offer = state.offer;
  document.body.classList.toggle("buy", offer === "buy");
  let res;
  try {
    res = await computeEstimate(offer);
  } catch (err) {
    return renderEmpty(`<p>${esc(t(offer === "buy" ? "Could not load the sales data ({error})." : "Could not load the rentals data ({error}).", { error: err.message }))}</p>`);
  }
  if (offer !== state.offer) return; // switched while loading
  if (!res.est) {
    return renderEmpty(
      res.d.estimator
        ? `<p>${t("<b>Enter the living space or the rooms</b> to get an estimate. A location makes it much more precise.")}</p>`
        : `<p>${t("This build has no fitted model for this offer type.")}</p>`,
    );
  }
  renderResult(res, offer);
}

/* ---------- wiring ---------- */
function setOffer(offer) {
  state.offer = offer;
  for (const r of document.querySelectorAll("#est-offer input")) r.checked = r.value === offer;
  update();
}
/** Header links and the rent / sale switch: only the offer types this build has. */
function renderNav() {
  for (const a of document.querySelectorAll("#mode-switch a[data-mode]")) {
    a.hidden = !state.modes.includes(a.dataset.mode);
    a.href = offerHref(a.dataset.mode);
  }
  for (const l of document.querySelectorAll("#est-offer label")) l.hidden = !state.modes.includes(l.querySelector("input").value);
  $("#est-offer").hidden = state.modes.length < 2;
}

function wire() {
  let timer;
  const later = () => {
    clearTimeout(timer);
    timer = setTimeout(update, 120);
  };
  const form = $("#est-form");
  form.addEventListener("input", (e) => {
    if (e.target.name === "offer") setOffer(e.target.value);
    else if (e.target.name !== "q") later();
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    search(form.elements.q.value);
  });
  $("#est-find").addEventListener("click", () => search(form.elements.q.value));
  $("#est-bar-go").addEventListener("click", () => $("#est-result").scrollIntoView({ behavior: "smooth" }));
  // the bar is hidden once the full result is on screen
  new IntersectionObserver(([e]) => document.body.classList.toggle("est-result-visible", e.isIntersecting), { threshold: 0.25 }).observe($("#est-result"));
}

async function main() {
  initPage();
  const saved = readUrl();
  const [first, fc] = await Promise.all([loadFirst(), loadJson("municipalities.geojson").catch(() => null)]);
  state.fc = fc;
  if (!first) {
    $("#meta").textContent = t("No fitted model in this build.");
    return;
  }
  const what = state.modes.map((m) => offerText(m, "modelOn")).join(` ${t("and")} `);
  $("#meta").textContent = t("Model fitted on {what} · updated {date}", {
    what,
    date: fmtDate(first.generated_at),
  });
  renderNav();
  initMap(); // after the model: a tap on the map can always be priced
  wire();
  if (saved) setPlace(saved.lat, saved.lon, saved.label);
  setOffer(state.offer);
}

main();
