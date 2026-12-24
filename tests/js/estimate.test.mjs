// Run: node --test tests/js/
// web/estimate.js <-> flatprice/analysis/estimate.py (+ geo.py) parity on
// tests/fixtures/estimate_parity.json (regenerate: uv run python scripts/make_estimate_fixture.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { estimate, municipalityAt, areaFor, distCenterKm, distLakeKm, walkTrees, yearBucket } from "../../web/estimate.js";

const fx = JSON.parse(readFileSync(new URL("../fixtures/estimate_parity.json", import.meta.url)));
const fc = JSON.parse(readFileSync(new URL("../../data/geo/ti_municipalities.geojson", import.meta.url)));
const close = (a, b, rel = 1e-9) => assert.ok(Math.abs(a - b) <= rel * Math.max(1, Math.abs(b)), `${a} != ${b}`);

test("estimates match Python (class, method, fair price, ranges, comparables)", () => {
  for (const [offer, { card, pool, results }] of Object.entries(fx.models)) {
    fx.props.forEach((prop, i) => {
      const want = results[i];
      const got = estimate(card, prop, pool);
      assert.equal(got.class, want.class, `${offer} ${i}`);
      assert.equal(got.method, want.method, `${offer} ${i}`);
      for (const k of ["fair", "hedonic", "sigma", "sigma_pred"]) close(got[k], want[k]);
      for (const k of ["model_range", "range50", "range80"]) got[k].forEach((v, j) => close(v, want[k][j]));
      assert.deepEqual(got.comps.map((c) => c.key), want.comps.map((c) => c.key));
      got.comps.forEach((c, j) => close(c.adjusted, want.comps[j].adjusted));
      if (want.comps_price === null) assert.equal(got.comps_price, null);
      else close(got.comps_price, want.comps_price);
    });
  }
  assert.ok(fx.models.buy.results.some((r) => r.method === "hedonic+trees"), "the boosted trees are covered");
});

test("an unknown input goes left in every tree", () => {
  const b = { depth: 1, base: 1, unit: 0.5, edges: [[-1e9, 10]], feat: [0, 0], cut: [0, 1], leaf: [2, 4, 6, 8] };
  assert.equal(walkTrees(b, [NaN]), 1 + 0.5 * (2 + 6));
  assert.equal(walkTrees(b, [10]), 1 + 0.5 * (4 + 6)); // a known value passes the "only missing" cut; 10 is not > 10
  assert.equal(walkTrees(b, [11]), 1 + 0.5 * (4 + 8));
});

test("geography matches geo.py (municipality, area, distances)", () => {
  for (const [name, p] of Object.entries(fx.places)) {
    const muni = municipalityAt(fc, p.lat, p.lon);
    assert.equal(muni ? muni.bfs : null, p.bfs, name);
    assert.equal(areaFor(fx.models.rent.card, muni, p.lat, p.lon), p.area, name);
    close(distCenterKm(fx.models.rent.card, p.lat, p.lon), p.dist_center_km, 1e-9);
    close(distLakeKm(fc.lakes, p.lat, p.lon), p.dist_lake_km, 1e-6);
  }
});

test("year buckets", () => {
  assert.deepEqual([null, 1960, 1985, 2005, 2020, 1700].map(yearBucket), ["unknown", "<1970", "1970-1999", "2000-2014", "2015+", "unknown"]);
});
