// Run: node --test tests/js/
// Break-even premium: web/tax.js mirrors flatprice/tax/engine.py premium_for_saving.
// Expected numbers computed by the Python engine (tests/test_tax.py pins the formula).
import { test } from "node:test";
import assert from "node:assert/strict";
import { annuityFactor, premiumForSaving, premiumForDelta, BREAKEVEN_DEFAULTS } from "../../web/tax.js";

const close = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("annuity factor", () => {
  assert.equal(annuityFactor(10, 0), 10);
  close(annuityFactor(10, 0.025), 8.752063, 1e-6);
});

test("premium matches the Python engine", () => {
  close(premiumForSaving(3000, { years: 10, rate: 0.025, resale: 0 }), 3000 * annuityFactor(10, 0.025));
  close(premiumForSaving(3000, { years: 7, rate: 0.025, resale: 1 }), 3000 / 0.025);
  const d = premiumForSaving(3000, BREAKEVEN_DEFAULTS);
  close(d, (3000 * annuityFactor(10, 0.025)) / (1 - 0.5 * Math.pow(1.025, -10)));
  close(premiumForSaving(-3000, BREAKEVEN_DEFAULTS), -d);
  const costly = premiumForSaving(3000, { ...BREAKEVEN_DEFAULTS, buy_cost: 0.03, holding: 0.002 });
  assert.ok(costly > 0 && costly < d);
  assert.equal(premiumForSaving(100, { years: 5, rate: 0, resale: 1 }), Infinity);
});

test("monthly delta: negative = saving = positive premium; bad input -> null", () => {
  close(premiumForDelta(-250, BREAKEVEN_DEFAULTS), premiumForSaving(3000, BREAKEVEN_DEFAULTS));
  assert.equal(premiumForDelta(null, BREAKEVEN_DEFAULTS), null);
  assert.equal(premiumForSaving(3000, { years: 0 }), null);
  assert.equal(premiumForSaving(3000, { resale: 2 }), null);
});
