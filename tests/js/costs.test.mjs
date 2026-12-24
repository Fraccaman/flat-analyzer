// web/costs.js: rules of thumb on the page of one flat.
import { test } from "node:test";
import assert from "node:assert/strict";
import { rentCosts, buyCosts } from "../../web/costs.js";

const round = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Math.round(v)]));

test("rent: year, deposit of three months, income of three times the rent", () => {
  assert.deepEqual(round(rentCosts(1500)), { year: 18000, deposit: 4500, income: 54000 });
});

test("purchase: the banks' test counts 6% of the price a year, within a third of the income", () => {
  assert.deepEqual(round(buyCosts(1_000_000)), { ownFunds: 200000, mortgage: 800000, month: 5000, income: 180000 });
});
