// Run: node --test tests/js/
// JS <-> Python parity for the deal fields and the score.
// 1. A few listings with expected numbers worked out by hand; tests/test_analysis.py
//    (test_deal_fields_by_hand) pins the Python side to the same ones.
// 2. tests/fixtures/score_parity.json (scripts/make_score_fixture.py): listings as the
//    site ships them, incl. takeovers, rooms, suspicious ads and rows with missing
//    columns, and what Python gives for three tax profiles and two sets of weights.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { recompute } from "../../web/score.js";
import { annotate, fairRange } from "../../web/deal.js";

const close = (a, b, eps = 1e-9, msg = "") => assert.ok(Math.abs(a - b) < eps, `${msg} ${a} != ${b}`);
const by = (ls) => Object.fromEntries(ls.map((l) => [l.key, l]));

const HAND = [
  // key, price, tax_delta_month, fair_price, fair_sigma_log
  ["A", 1500, -60, 2000, 0.11],
  ["B", 2000, 0, 2000, 0.25],
  ["C", 2600, 25, 2000, 0.11],
  ["D", 1300, null, 1800, 0.25],
  ["E", 1550, -20, 2000, 0.4],
  ["F", 1580, 0, 2000, 0.4],
].map(([key, price, tax_delta_month, fair_price, fair_sigma_log]) => ({ key, price, tax_delta_month, fair_price, fair_sigma_log }));

// tau2 = 0.05: k = tau2 / (tau2 + s^2), price_sigma = sqrt(s^2 + tau2), lo = fair * exp(-1.2816 * price_sigma)
const EXPECTED = {
  A: { shrink_k: 0.8051529790660226, price_sigma_log: 0.24919871588754225, deal_z: -1.1544283903196568, saving_adj: 473.5178149299625, deal_pct_adj_eff: -23.675890746498126, lo: 1453.2088426232906, verdict: "good" },
  B: { shrink_k: 0.4444444444444445, price_sigma_log: 0.33541019662496846, deal_z: 0, saving_adj: 0, deal_pct_adj_eff: 0, lo: 1301.198122302517, verdict: "fair" },
  C: { shrink_k: 0.8051529790660226, price_sigma_log: 0.24919871588754225, deal_z: 1.052831526571309, saving_adj: -495.4258623777, deal_pct_adj_eff: 24.771293118885, lo: 1453.2088426232906, verdict: "pricey" },
  D: { shrink_k: 0.4444444444444445, price_sigma_log: 0.33541019662496846, deal_z: -0.9702221450306471, saving_adj: 242.38705340034795, deal_pct_adj_eff: -13.465947411130442, lo: 1171.0783100722654, verdict: "good" },
  E: { shrink_k: 0.23809523809523808, price_sigma_log: 0.45825756949558405, deal_z: -0.5562204895150047, saving_adj: 137.76754258640443, deal_pct_adj_eff: -6.8883771293202205, lo: 1111.6487565213051, verdict: "fair" },
  F: { shrink_k: 0.23809523809523808, price_sigma_log: 0.45825756949558405, deal_z: -0.5143883030247279, saving_adj: 109.15689777934378, deal_pct_adj_eff: -5.4578448889671884, lo: 1111.6487565213051, verdict: "fair" },
};

test("deal fields by hand (data without the shipped ones)", () => {
  const m = by(annotate(recompute(HAND.map((l) => ({ ...l })), { value: 1 }, { tau2: 0.05 })));
  for (const [k, { lo, verdict, ...e }] of Object.entries(EXPECTED)) {
    for (const f of Object.keys(e)) close(m[k][f], e[f], 1e-9, `${k}.${f}`);
    close(fairRange(m[k]).lo, lo, 1e-9, k);
    assert.equal(m[k].verdict, verdict, k);
  }
});

const FIXTURE = JSON.parse(readFileSync(new URL("../fixtures/score_parity.json", import.meta.url), "utf8"));
const taxOf = (name) => (bfs) => FIXTURE.tax[name][bfs] ?? null;
// Savings follow shipped, rounded inputs: to the rappen for rents, to 10 rappen for sales.
const EPS = { rent: 0.011, buy: 0.1 };
const VIEWER = { deal_z: 1e-4, deal_pct_adj_eff: 0.006, comp_tax: 1e-9 };

function check(ls, expected, offer, what) {
  const m = by(ls);
  assert.equal(Object.keys(m).length, Object.keys(expected).length);
  for (const [key, e] of Object.entries(expected)) {
    const where = `${what} ${key}`;
    assert.equal(m[key].score, e.score, `${where} score`);
    assert.equal(m[key].verdict, e.verdict, `${where} verdict`);
    for (const f of ["deal_z", "effective_price", "saving", "saving_adj", "deal_pct_adj_eff", "comp_tax"]) {
      if (e[f] === null) assert.equal(m[key][f], null, `${where}.${f}`);
      else close(m[key][f], e[f], VIEWER[f] ?? EPS[offer], `${where}.${f}`);
    }
  }
}

for (const offer of ["rent", "buy"]) {
  const { listings, scoring, cases } = FIXTURE[offer];
  const opts = { tau2: scoring.tau2, taxInPrice: scoring.tax_in_price };

  test(`${offer}: shipped listings give Python's numbers for every profile and weights`, () => {
    const ls = structuredClone(listings); // one page visit: every change in a row, then back to the start
    for (const c of [...cases, cases[0]])
      check(annotate(recompute(ls, c.weights, { ...opts, taxDelta: taxOf(c.tax) })), c.expected, offer, `${c.tax} ${JSON.stringify(c.weights)}`);
  });

  test(`${offer}: the default view changes nothing that was shipped`, () => {
    const ls = annotate(recompute(structuredClone(listings), cases[0].weights, opts));
    ls.forEach((l, i) => {
      for (const f of ["score", "verdict", "deal_z", "cheaper_than", "checks", "comp_value", "comp_evidence", "comp_tax", "price_lo", "scorable"])
        assert.deepEqual(l[f], listings[i][f], `${l.key}.${f}`);
    });
  });

  test(`${offer}: components computed in the browser equal the shipped ones`, () => {
    const bare = listings.map((l) => Object.fromEntries(Object.entries(l).filter(([k]) => !/^comp_|^deal_z$|^verdict$/.test(k))));
    const ls = annotate(recompute(bare, cases[0].weights, opts));
    ls.forEach((l, i) => {
      for (const f of ["comp_value", "comp_evidence", "comp_tax", "comp_price_drop", "comp_market_time", "score", "verdict"])
        assert.equal(l[f], listings[i][f] ?? null, `${l.key}.${f}`);
    });
  });
}

test("the fixture covers what it is for", () => {
  const rent = by(FIXTURE.rent.listings);
  for (const k of ["room", "abroad", "wanted", "suspicious", "no_fair"]) assert.equal(rent[k].score, null, k);
  assert.ok(rent.takeover.score > 0 && rent.takeover.verdict === "good");
  const score = (offer, tax, key) => FIXTURE[offer].cases.find((c) => c.tax === tax && c.weights.tax > 0).expected[key].score;
  assert.notEqual(score("rent", "default", "fair_low_tax"), score("rent", "no_tax", "fair_low_tax"));
});
