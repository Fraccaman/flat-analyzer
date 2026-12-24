// Run: node --test tests/js/
import { test } from "node:test";
import assert from "node:assert/strict";
import { verdictFor, rawSaving, annotate, meetsVerdict, divergingBar, median, summarize, fairRange, isScorable, isReference, hasFewChecks, likelySaving } from "../../web/deal.js";
import { recompute } from "../../web/score.js";

test("verdict thresholds", () => {
  const id = (z) => verdictFor(z)?.id ?? null;
  assert.equal(id(-9), "great");
  assert.equal(id(-1.2816), "great");
  assert.equal(id(-1.2815), "good");
  assert.equal(id(-0.6745), "good");
  assert.equal(id(-0.6744), "fair");
  assert.equal(id(0), "fair");
  assert.equal(id(0.6744), "fair");
  assert.equal(id(0.6745), "pricey");
  assert.equal(id(1.2815), "pricey");
  assert.equal(id(1.2816), "over");
  assert.equal(id(null), null);
  assert.equal(id(NaN), null);
});

test("fair range: shipped, or 80% of the price spread around the fair price", () => {
  assert.deepEqual(fairRange({ fair_price: 2000, price_sigma_log: 0.2, price_lo: 1500, price_hi: 2600 }), { lo: 1500, hi: 2600 });
  const r = fairRange({ fair_price: 2000, price_sigma_log: 0.25 });
  assert.ok(Math.abs(r.lo - 1451.72) < 0.01 && Math.abs(r.hi - 2755.36) < 0.01); // 2000 * exp(-/+ 0.3204)
  assert.equal(fairRange({ fair_price: 2000 }), null);
  assert.equal(fairRange({ fair_price: null, price_lo: null, price_hi: null, price_sigma_log: 0.2 }), null);
});

test("who is scored: the shipped flag, else anything not suspicious", () => {
  assert.equal(isScorable({ scorable: true }), true);
  assert.equal(isScorable({ scorable: false, suspicious: false }), false);
  assert.equal(isScorable({ suspicious: false }), true);
  assert.equal(isScorable({ suspicious: true }), false);
  assert.equal(isReference({ scorable: true, listing_kind: "takeover" }), false);
  assert.equal(isReference({ scorable: true, listing_kind: null }), true);
});

test("saving uses effective rent", () => {
  assert.equal(rawSaving({ fair_price: 2000, effective_price: 1700, price: 1800 }), 300);
  assert.equal(rawSaving({ fair_price: 2000, effective_price: null, price: 2230 }), -230);
  assert.equal(rawSaving({ fair_price: null, effective_price: 1700 }), null);
  assert.equal(rawSaving({ fair_price: 0, effective_price: 1700 }), null);
});

test("tax moves the saving, never the verdict", () => {
  // shrink_k = 1 (no shrinkage) keeps the arithmetic readable; z(A) = ln(1000/1100) / 0.1 = -0.95
  const ls = [
    { key: "A", price: 1000, fair_price: 1100, tax_delta_month: 0, municipality_bfs: 1, price_sigma_log: 0.1, shrink_k: 1 },
    { key: "B", price: 1000, fair_price: 1000, tax_delta_month: 0, municipality_bfs: 2, price_sigma_log: 0.1, shrink_k: 1 },
  ];
  const W = { value: 1, tax: 1 };
  annotate(recompute(ls, W));
  assert.equal(ls[0].verdict, "good");
  assert.equal(ls[0].saving, 100);
  assert.ok(Math.abs(ls[0].saving_adj - 100) < 1e-9);
  assert.equal(ls[1].verdict, "fair");
  // a much higher tax in A's municipality eats the saving; the rent is still a good one
  annotate(recompute(ls, W, { taxDelta: (bfs) => (bfs === 1 ? 200 : 0) }));
  assert.equal(ls[0].effective_price, 1200);
  assert.equal(ls[0].saving, -100);
  assert.ok(Math.abs(ls[0].saving_adj + 100) < 1e-9);
  assert.ok(Math.abs(ls[0].deal_pct_adj_eff - 100 / 11) < 1e-9);
  assert.equal(ls[0].verdict, "good");
  assert.ok(Math.abs(ls[0].deal_z - -0.9531017980432493) < 1e-12);
  assert.ok(meetsVerdict(ls[0], "good"));
  assert.ok(!meetsVerdict(ls[1], "good"));
  assert.ok(meetsVerdict(ls[1], ""));
  assert.ok(!meetsVerdict({ verdict_rank: null }, "over"));
});

test("annotate: the shipped verdict stands; none for listings that are not scored", () => {
  const ls = annotate([
    { scorable: true, verdict: "good", deal_z: -1.28161 }, // rounding must not flip it
    { scorable: false, verdict: null, deal_z: -3, listing_kind: "room" },
    { suspicious: true, deal_z: -3 }, // older data
    { suspicious: false, verdict: "good", deal_z: -3 }, // older data: verdict of another rule
  ]);
  assert.deepEqual(ls.map((l) => l.verdict), ["good", null, null, "great"]);
  assert.deepEqual(ls.map((l) => l.verdict_rank), [3, null, null, 4]);
});

test("diverging bar geometry", () => {
  assert.deepEqual(divergingBar(-20), { left: 25, width: 25, side: "left", clamped: false });
  assert.deepEqual(divergingBar(40), { left: 50, width: 50, side: "right", clamped: false });
  assert.equal(divergingBar(-90).left, 0);
  assert.equal(divergingBar(-90).clamped, true);
  assert.equal(divergingBar(0).width, 0);
  assert.equal(divergingBar(null), null);
});

test("median and summary", () => {
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(median([4, 1, 2, 3]), 2.5);
  assert.equal(median([null]), null);
  const great = { verdict: "great", verdict_rank: 4, scorable: true, chf_per_m2: 20 };
  const s = summarize([
    { ...great, n_checks: 1 },
    { ...great, n_checks: 2 },
    { ...great }, // unknown number of open questions: not "few"
    { ...great, n_checks: 0, listing_kind: "takeover" }, // counted apart
    { ...great, n_checks: 0, scorable: false, suspicious: true, chf_per_m2: 5 },
    { verdict: "good", verdict_rank: 3, scorable: true, n_checks: 0, chf_per_m2: 30 },
    { verdict: "fair", verdict_rank: 2, scorable: true, n_checks: 0, chf_per_m2: 40 },
  ]);
  assert.deepEqual(s, { count: 7, great: 3, greatFewChecks: 1, goodOrBetter: 4, medianChfM2: 20 });
  assert.deepEqual(summarize([]), { count: 0, great: 0, greatFewChecks: 0, goodOrBetter: 0, medianChfM2: null });
});

test("few open questions: scored, and at most FEW_CHECKS of them", () => {
  assert.deepEqual([0, 1, 2, null].map((n) => hasFewChecks({ scorable: true, n_checks: n })), [true, true, false, false]);
  assert.equal(hasFewChecks({ scorable: false, n_checks: 0 }), false);
});

test("likely saving: the shrunk gap, whatever the tax", () => {
  const l = { price: 1500, fair_price: 2000, shrink_k: 0.5, fair_sigma_log: 0.1, tax_delta_month: 100, municipality_bfs: 1 };
  const plain = likelySaving(l);
  assert.ok(Math.abs(plain - 2000 * (1 - Math.sqrt(0.75))) < 1e-9);
  recompute([l], { value: 1 });
  assert.equal(likelySaving(l), plain);
  assert.ok(Math.abs(l.saving_adj - (plain - 100)) < 1e-9);
  assert.equal(likelySaving({ price: 1500, fair_price: null, shrink_k: 0.5 }), null);
  assert.equal(likelySaving({ price: 1500, fair_price: 2000 }), null);
});
