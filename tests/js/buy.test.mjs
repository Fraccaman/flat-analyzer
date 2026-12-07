// Run: node --test tests/js/
// Flats for sale (data_buy.json): the tax delta is not added to the price and the
// gross yield is a score component (mirrors flatprice/analysis/score.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { recompute } from "../../web/score.js";
import { annotate } from "../../web/deal.js";

const sales = () =>
  [
    ["A", 800000, 1000000, 5.0, -200],
    ["B", 1000000, 1000000, 4.0, 0],
    ["C", 1200000, 1000000, 3.0, 100],
  ].map(([key, price, fair_price, gross_yield_pct, tax_delta_month]) => ({
    key, price, fair_price, gross_yield_pct, tax_delta_month, fair_sigma_log: 0.1, shrink_k: 0.8,
    price_drop_pct: 0, days_on_market: 10,
  }));

test("taxInPrice=false keeps the effective price equal to the asking price", () => {
  const ls = annotate(recompute(sales(), { value: 1 }, { taxInPrice: false }));
  for (const l of ls) assert.equal(l.effective_price, l.price);
  assert.equal(ls[0].saving, 200000);
  const withTax = recompute(sales(), { value: 1 });
  assert.equal(withTax[0].effective_price, 799800);
});

test("yield component: higher gross yield ranks higher, only when weighted", () => {
  const ls = recompute(sales(), { yield: 1 }, { taxInPrice: false });
  assert.deepEqual(ls.map((l) => l.comp_yield), [100, 50, 0]);
  assert.deepEqual(ls.map((l) => l.score), [100, 50, 0]);
  const rent = recompute(sales().map(({ gross_yield_pct, ...l }) => l), { value: 1, yield: 1 });
  assert.ok(rent.every((l) => l.comp_yield === null));
  assert.deepEqual(rent.map((l) => l.score), rent.map((l) => l.comp_value));
});
