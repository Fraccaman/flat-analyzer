// Run: node --test tests/js/
// web/estimate.js <-> flatprice/analysis/estimate.py (+ geo.py) parity on
// tests/fixtures/estimate_parity.json (regenerate: uv run python scripts/make_estimate_fixture.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { estimate, municipalityAt, areaFor, distCenterKm, distLakeKm, yearBucket } from "../../web/estimate.js";

const fx = JSON.parse(readFileSync(new URL("../fixtures/estimate_parity.json", import.meta.url)));
const fc = JSON.parse(readFileSync(new URL("../../data/geo/ti_municipalities.geojson", import.meta.url)));
const close = (a, b, rel = 1e-9) => assert.ok(Math.abs(a - b) <= rel * Math.max(1, Math.abs(b)), `${a} != ${b}`);

test("estimates match Python (class, method, fair price, ranges, comparables)", () => {
  fx.props.forEach((prop, i) => {
    const want = fx.results[i];
    const got = estimate(fx.card, prop, fx.pool);
    if (want === null) return assert.equal(got, null);
    assert.equal(got.class, want.class, `prop ${i}`);
    assert.equal(got.method, want.method, `prop ${i}`);
    for (const k of ["fair", "hedonic", "sigma", "sigma_pred"]) close(got[k], want[k]);
    for (const k of ["model_range", "range50", "range80"]) got[k].forEach((v, j) => close(v, want[k][j]));
    assert.deepEqual(got.comps.map((c) => c.key), want.comps.map((c) => c.key));
    got.comps.forEach((c, j) => close(c.adjusted, want.comps[j].adjusted));
  });
});

test("geography matches geo.py (municipality, area, distances)", () => {
  for (const [name, p] of Object.entries(fx.places)) {
    const muni = municipalityAt(fc, p.lat, p.lon);
    assert.equal(muni ? muni.bfs : null, p.bfs, name);
    assert.equal(areaFor(fx.card, muni, p.lat, p.lon), p.area, name);
    close(distCenterKm(fx.card, p.lat, p.lon), p.dist_center_km, 1e-9);
    close(distLakeKm(fc.lakes, p.lat, p.lon), p.dist_lake_km, 1e-6);
  }
});

test("year buckets", () => {
  assert.deepEqual([null, 1960, 1985, 2005, 2020, 1700].map(yearBucket), ["unknown", "<1970", "1970-1999", "2000-2014", "2015+", "unknown"]);
});
