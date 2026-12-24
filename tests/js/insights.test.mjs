// web/insights-stats.js: figures behind the market overview (insights.html).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  quantile,
  histogram,
  banded,
  marketListings,
  summarize,
  rentVsBuy,
  areaPrices,
  databaseFlow,
  databasePortals,
  premiums,
  premiumLabel,
  PREMIUMS,
  PREMIUM_M2,
  verdictCounts,
  taxByMunicipality,
  yearsOfRent,
  ROOM_BANDS,
} from "../../web/insights-stats.js";

const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);
const flat = (o) => ({ listing_kind: "regular", price: 1000, chf_per_m2: 20, living_space_m2: 50, rooms: 2.5, ...o });

test("quantile interpolates and ignores non-numbers", () => {
  assert.equal(quantile([], 0.5), null);
  close(quantile([1, 2, 3, 4], 0.5), 2.5);
  close(quantile([4, null, 1, NaN, 3, 2], 0.25), 1.75);
});

test("histogram folds tails into the end bins and counts every value", () => {
  const xs = [...Array(100).keys()].map((i) => i + 1).concat([10000]);
  const h = histogram(xs, 10);
  assert.equal(h.counts.reduce((a, b) => a + b, 0), xs.length);
  assert.equal(h.n, xs.length);
  assert.ok(h.hi < 10000, "outlier does not set the range");
  assert.equal(histogram([5, 5, 5]), null, "no spread, no histogram");
});

test("marketListings drops takeovers, flagged ads and missing prices", () => {
  const ls = [flat({}), flat({ listing_kind: "takeover" }), flat({ suspicious: true }), flat({ data_suspect: true }), flat({ price: 0 }), flat({ listing_kind: null })];
  assert.equal(marketListings(ls).length, 2);
});

test("banded hides medians below the minimum count but keeps n", () => {
  const ls = [...Array(5)].map((_, i) => flat({ rooms: 2, price: 1000 + i * 100 })).concat([flat({ rooms: 3 })]);
  const [one, two, three] = banded(ls, ROOM_BANDS, (l) => l.rooms);
  assert.equal(one.n, 0);
  assert.equal(two.n, 5);
  assert.equal(two.price, 1200);
  assert.equal(three.n, 1);
  assert.equal(three.price, null);
});

test("verdictCounts lists every verdict and ignores unknown ones", () => {
  const { counts, judged } = verdictCounts([{ verdict: "great" }, { verdict: "great" }, { verdict: "nope" }, {}]);
  assert.equal(counts.great, 2);
  assert.equal(counts.over, 0);
  assert.equal(judged, 2);
});

test("summarize counts verdicts and good-deal share", () => {
  const ls = [flat({ verdict: "great" }), flat({ verdict: "good" }), flat({ verdict: "over" }), flat({ verdict: "fair" }), flat({})];
  const s = summarize({ listings: ls });
  assert.equal(s.n, 5);
  assert.equal(s.judged, 4);
  close(s.goodShare, 50);
  assert.equal(s.center, null, "no estimator card, no distance bands");
});

test("rentVsBuy keeps quarters with enough listings on both sides, cheapest first", () => {
  const rent = { areas: new Map([["A", { n: 5, m2price: 25 }], ["B", { n: 9, m2price: 20 }], ["C", { n: 2, m2price: 30 }]]) };
  const buy = { areas: new Map([["A", { n: 6, m2price: 9000 }], ["B", { n: 5, m2price: 9600 }], ["C", { n: 9, m2price: 9000 }]]) };
  const rows = rentVsBuy(rent, buy);
  assert.deepEqual(rows.map((r) => r.area), ["A", "B"]);
  close(rows[0].years, yearsOfRent(25, 9000));
  close(rows[0].years, 30);
  close(rows[1].yieldPct, 100 / 40);
});

test("premiums turn log coefficients into % on the price", () => {
  const names = ["lake_view", "log1p_dist_lake_km", "year_2015+", "year_1970-1999", "high"];
  const card = { high_floor: 4, classes: { high: { names, beta: [0.1, -0.5, 0.2, -0.05, 0] } } };
  const p = premiums(card);
  close(p.lake_view, (Math.exp(0.1) - 1) * 100);
  close(p.lakefront, (Math.exp(0.5 * Math.log(2)) - 1) * 100);
  close(p.new_build, (Math.exp(0.25) - 1) * 100);
  close(p.high, 0);
  assert.equal(p.parking, null, "missing regressor");
  assert.equal(premiums({}), null);
  const high = PREMIUMS.find((x) => x.id === "high");
  assert.equal(premiumLabel(high, card), "Floor 4+");
  assert.equal(premiumLabel(high, {}), "High floor");
});

test("premiums are stated for a flat of PREMIUM_M2 whatever size the model is centred on", () => {
  const names = ["lake_view", "log_m2:lake_view", "log1p_dist_lake_km", "log_m2:log1p_dist_lake_km"];
  const card = (ref, beta) => ({ size: { ref }, classes: { high: { names, beta } } });
  // the same model written around 80 m2 and around 40 m2
  const k = Math.log(80 / 40);
  const at80 = premiums(card(80, [0.1, 0.3, -0.2, -0.1]));
  const at40 = premiums(card(40, [0.1 - 0.3 * k, 0.3, -0.2 + 0.1 * k, -0.1]));
  assert.equal(PREMIUM_M2, 80);
  close(at80.lake_view, (Math.exp(0.1) - 1) * 100);
  close(at40.lake_view, at80.lake_view);
  close(at40.lakefront, at80.lakefront);
});

test("taxByMunicipality merges offer types and sorts cheapest first", () => {
  const a = { stats: { municipalities: [{ municipality: "L", municipality_bfs: 1, listings: 10, tax_delta_month: 0 }, { municipality: "P", municipality_bfs: 2, listings: 3, tax_delta_month: -180 }] } };
  const b = { stats: { municipalities: [{ municipality: "P", municipality_bfs: 2, listings: 4, tax_delta_month: -180 }, { municipality: "C", municipality_bfs: 3, listings: 1, tax_delta_month: 160 }] } };
  const rows = taxByMunicipality([a, b]);
  assert.deepEqual(rows.map((r) => r.name), ["P", "L", "C"]);
  assert.equal(rows[0].listings, 7);
});

test("areaPrices lists areas with enough listings of either kind, busiest first", () => {
  const rent = { areas: new Map([["A", { n: 5, price: 1800, m2price: 25 }], ["B", { n: 2, price: 900, m2price: 20 }], ["C", { n: 9, price: 2000, m2price: 22 }]]) };
  const buy = { areas: new Map([["A", { n: 6, price: 9e5, m2price: 9000 }], ["B", { n: 7, price: 8e5, m2price: 8000 }], ["D", { n: 1, price: 1e6, m2price: 9e3 }]]) };
  const rows = areaPrices({ rent, buy });
  assert.deepEqual(rows.map((r) => r.area), ["A", "C", "B"]);
  assert.equal(rows[2].rent, null, "B: too few rentals");
  assert.equal(rows[1].buy, null, "C: no sales");
  assert.deepEqual(areaPrices({ rent }).map((r) => r.area), ["C", "A"]);
});

test("databaseFlow merges the weeks of every offer type and scales past the start week", () => {
  const dbs = {
    rent: { weeks: [{ week: "2026-11-16", new: 600, gone: 0, first: true }, { week: "2026-11-23", new: 70, gone: 50 }] },
    buy: { weeks: [{ week: "2026-11-23", new: 800, gone: 0, first: true }, { week: "2026-11-30", new: 5, gone: 9 }] },
  };
  const { weeks, max } = databaseFlow(dbs);
  assert.deepEqual(weeks.map((w) => w.week), ["2026-11-16", "2026-11-23", "2026-11-30"]);
  assert.deepEqual(Object.keys(weeks[1].by), ["rent", "buy"]);
  assert.equal(weeks[0].by.buy, undefined);
  assert.equal(max, 70);
  assert.deepEqual(databaseFlow({ rent: undefined }), { weeks: [], max: 1 });
});

test("databasePortals lists each portal once", () => {
  const dbs = { rent: { portals: [{ portal: "homegate" }, { portal: "flatfox" }] }, buy: { portals: [{ portal: "flatfox" }, { portal: "tutti" }] } };
  assert.deepEqual(databasePortals(dbs), ["homegate", "flatfox", "tutti"]);
});
